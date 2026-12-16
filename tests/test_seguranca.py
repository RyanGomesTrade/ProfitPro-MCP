"""Testes de segurança e privacidade. Não precisam do Profit aberto (só Windows)."""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from profit_mcp.profit import contas
from profit_mcp.profit.conector import eh_executavel_profit
from profit_mcp.profit.estado import EstadoProfit, _classificar_texto_conta, motivo_recusa
from profit_mcp.profit.ocr import Palavra
from profit_mcp.profit.privacidade import (
    areas_por_texto, nomes_do_titular, parece_conta, pedacos)

FICTICIA = "SIM 9876543210123"  # número inventado


def _estado(modo="Simulador", tipo="Simulador", permitida=None):
    return EstadoProfit(modo, "alta", None, None, None, None, 1, 1, [], tipo, permitida)


def test_so_o_executavel_do_profit():
    assert eh_executavel_profit(r"C:\x\Nelogica\Profit\profitchart.exe")
    assert not eh_executavel_profit(r"C:\Program Files\Mozilla Firefox\firefox.exe")
    assert not eh_executavel_profit(r"C:\profitchart.exe\outro.exe")
    assert not eh_executavel_profit("")


def test_modo_seguro():
    assert motivo_recusa(_estado()) is None
    assert motivo_recusa(_estado("Replay", "Replay")) is None
    assert motivo_recusa(_estado("Replay", None)) is None      # sem boleta, gráfico [R]
    assert motivo_recusa(_estado("Replay", "Outro"))           # [R] aberto, conta real
    assert motivo_recusa(_estado("Real", None))
    assert motivo_recusa(_estado("Desconhecido", None))
    assert motivo_recusa(_estado(permitida=True)) is None
    assert motivo_recusa(_estado(permitida=False))             # fora da lista


def test_classificacao_da_conta():
    assert _classificar_texto_conta(FICTICIA) == "Simulador"
    assert _classificar_texto_conta("Simples 123") == "Outro"


def test_contas_permitidas():
    with tempfile.TemporaryDirectory() as tmp:
        arq = Path(tmp) / "local.json"
        assert contas.carregar(arq) == {}
        contas.adicionar(FICTICIA, "sim-teste", arq)
        cfg = contas.carregar(arq)
        assert contas.apelido_de(FICTICIA, cfg) == "sim-teste"
        assert contas.apelido_de("SIM 9876543210124", cfg) is None
        assert contas.apelido_de("", cfg) is None
        assert "9876543210123" not in arq.read_text(encoding="utf-8")
        try:
            contas.adicionar(FICTICIA, "9876543210123", arq)
        except RuntimeError:
            pass
        else:
            raise AssertionError("apelido com o número da conta foi aceito")
        arq.write_text("{quebrado", encoding="utf-8")
        try:
            contas.carregar(arq)
        except RuntimeError:
            pass
        else:
            raise AssertionError("config ilegível virou 'sem restrição'")


def test_instalacao_bloqueada():
    cfg = {"pastas_bloqueadas": ["Profit_Mesa"]}
    assert contas.pasta_bloqueada(r"C:\Nelogica\profit_mesa\profitchart.exe", cfg)
    assert not contas.pasta_bloqueada(r"C:\Nelogica\Profit\profitchart.exe", cfg)


def test_texto_que_parece_conta():
    segredos = pedacos("9876543210123")
    for t in ("9876543210123", "98765", "(123456)", "9876S43", "1234-5"):
        assert parece_conta(t), t
    assert parece_conta("..6543", segredos)   # conta cortada
    for t in ("171.407,50", "12/12/2025", "18:30:00", "WINZ26", "-1.225,00", "85,07"):
        assert not parece_conta(t), t


def test_areas_tapadas():
    ps = [Palavra(0, 100, 10, 40, 12, "Conta"), Palavra(0, 300, 50, 60, 12, "WINZ26")]
    areas = areas_por_texto(ps, 800, 600)
    cobre = lambda x, y: any(a <= x < c and b <= y < d for a, b, c, d in areas)
    assert cobre(250, 15) and cobre(120, 500) and not cobre(320, 55)


def test_nome_do_titular_tapado():
    nomes = nomes_do_titular("• minha_estrategia_v2 - Fulano Sicrano\nlixo")
    assert nomes == {"fulano", "sicrano"}
    assert nomes_do_titular("S Sim 987654321... v") == set()
    ps = [Palavra(0, 100, 10, 40, 12, "FULANO,"), Palavra(0, 300, 50, 60, 12, "minha_estrategia")]
    areas = areas_por_texto(ps, 800, 600, (), nomes)
    assert len(areas) == 1 and areas[0][0] <= 100 <= areas[0][2]


def test_exemplo_de_config_e_json():
    arq = contas.ARQUIVO.with_name("local.exemplo.json")
    assert isinstance(json.loads(arq.read_text(encoding="utf-8")), dict)


if __name__ == "__main__":
    for nome, f in list(globals().items()):
        if nome.startswith("test_"):
            f()
            print(f"  OK {nome[5:]}")
    print("Segurança: todos os testes passaram.")
