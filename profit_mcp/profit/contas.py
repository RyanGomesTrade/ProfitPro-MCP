"""Contas permitidas (regra 3) e instalações bloqueadas.

A configuração fica em `profit_mcp/config/local.json`, fora do git:

    {"contas": [{"apelido": "sim-replay", "impressao": "..."}],
     "sal": "...",
     "pastas_bloqueadas": ["Profit_MinhaMesa"]}

O número da conta nunca é gravado nem mostrado: só uma impressão (scrypt com sal).
O cadastro é um passo humano, feito no terminal e sem ferramenta MCP, para o modelo
não poder liberar uma conta sozinho:

    python -X utf8 -m profit_mcp.profit.contas cadastrar sim-replay
    python -X utf8 -m profit_mcp.profit.contas listar

Lista vazia: vale só a checagem de tipo (Simulador/Replay). Com contas cadastradas, a
conta da boleta tem de ser uma delas.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
import sys
from pathlib import Path
from typing import List, Optional

ARQUIVO = Path(__file__).resolve().parent.parent / "config" / "local.json"


def carregar(arquivo: Optional[Path] = None) -> dict:
    """Configuração local. Arquivo ilegível é erro: não vira "sem restrição"."""
    arquivo = arquivo or ARQUIVO
    if not arquivo.exists():
        return {}
    try:
        cfg = json.loads(arquivo.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise RuntimeError(f"Config {arquivo.name} ilegível ({type(e).__name__}): corrija antes")
    if not isinstance(cfg, dict):
        raise RuntimeError(f"Config {arquivo.name} inválida: esperado um objeto JSON")
    return cfg


def _normalizar(texto: str) -> str:
    digitos = re.sub(r"\D", "", texto)
    return digitos if len(digitos) >= 3 else re.sub(r"[\W_]", "", texto).lower()


def impressao(texto: str, sal: str) -> str:
    return hashlib.scrypt(_normalizar(texto).encode(), salt=bytes.fromhex(sal),
                          n=2 ** 14, r=8, p=1, dklen=32).hex()


def ha_lista(cfg: dict) -> bool:
    return bool(cfg.get("contas"))


def apelido_de(texto: str, cfg: dict) -> Optional[str]:
    """Apelido da conta cadastrada que bate com o texto, ou None."""
    if not ha_lista(cfg) or not cfg.get("sal") or not _normalizar(texto):
        return None
    imp = impressao(texto, cfg["sal"])
    return next((c["apelido"] for c in cfg["contas"]
                 if hmac.compare_digest(c.get("impressao", ""), imp)), None)


def adicionar(texto: str, apelido: str, arquivo: Optional[Path] = None):
    if not re.fullmatch(r"[\w\-]{1,30}", apelido) or re.search(r"\d{5,}", apelido):
        raise RuntimeError("Apelido: até 30 letras, números, - ou _, sem o número da conta")
    if not _normalizar(texto):
        raise RuntimeError("Conta sem texto legível")
    arquivo = arquivo or ARQUIVO
    cfg = carregar(arquivo)
    cfg.setdefault("sal", secrets.token_hex(16))
    contas = [c for c in cfg.get("contas", []) if c["apelido"] != apelido]
    contas.append({"apelido": apelido, "impressao": impressao(texto, cfg["sal"])})
    cfg["contas"] = contas
    arquivo.parent.mkdir(parents=True, exist_ok=True)
    arquivo.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")


def pasta_bloqueada(executavel: str, cfg: dict) -> Optional[str]:
    """Pasta bloqueada que faz parte do caminho do executável, ou None."""
    partes = {p.lower() for p in re.split(r"[\\/]", executavel)}
    return next((p for p in cfg.get("pastas_bloqueadas", []) if p.lower() in partes), None)


def _main(args: List[str]) -> int:
    if args == ["listar"]:
        contas = carregar().get("contas", [])
        print("\n".join(c["apelido"] for c in contas) or "Nenhuma conta cadastrada")
        return 0
    if len(args) == 2 and args[0] == "cadastrar":
        from .conector import conectar
        from .estado import _classificar_texto_conta, _texto_conta_boleta
        conn = conectar()
        leituras = [_texto_conta_boleta(conn) for _ in range(3)]
        if not all(leituras) or len({_normalizar(t) for t in leituras}) != 1:
            print("❌ A conta da boleta não foi lida igual 3 vezes; tente de novo")
            return 1
        if _classificar_texto_conta(leituras[0]) not in ("Simulador", "Replay"):
            print("❌ A conta da boleta não é Simulador nem Replay: não cadastrada")
            return 1
        adicionar(leituras[0], args[1])
        print(f"✅ Conta da boleta cadastrada como '{args[1]}'")
        return 0
    print("Uso: python -X utf8 -m profit_mcp.profit.contas listar | cadastrar APELIDO")
    return 2


if __name__ == "__main__":
    try:
        sys.exit(_main(sys.argv[1:]))
    except RuntimeError as e:
        print(f"❌ {e}")
        sys.exit(1)
