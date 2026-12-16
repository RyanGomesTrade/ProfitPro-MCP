"""Detector de estado do Profit Pro.

Detecta:
- Modo: Real, Simulador, Replay ou Desconhecido
- Ativo e timeframe do gráfico ativo
- Conta selecionada (só apelido, nunca número real)
- Janelas abertas e seus estados
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes
import logging
import re
import time
from dataclasses import dataclass
from typing import List, Optional

from .conector import (
    CLASSES_AUTOMACAO,
    CLASSES_GRAFICO,
    CLASSES_RELATORIO,
    ConexaoProfit,
    InfoJanela,
    exigir_conexao,
    listar_janelas_mdi,
)

log = logging.getLogger("profit_mcp.estado")

_RE_REPLAY_TITULO = re.compile(r"\[R\]|\bReplay\b", re.IGNORECASE)
_RE_SIMULADOR_TITULO = re.compile(r"\bSimulador\b|\bSimulado\b|\bSIM\b", re.IGNORECASE)
_RE_ATIVO_TF = re.compile(
    r"^(.+?)\s+-\s+(\d+\s*(?:Segundo|Minuto|Hora|Di[aá]|Semana|M[eê]s)\(?s?\)?)\s+-\s+(.+)$",
    re.IGNORECASE)
_RE_ATIVO_REPLAY = re.compile(r"^\[R\]\s*")


@dataclass
class EstadoProfit:
    modo: str
    confianca: str
    ativo: Optional[str]
    timeframe: Optional[str]
    data_grafico: Optional[str]
    conta_apelido: Optional[str]
    janelas_mdi: int
    graficos: int
    replay_indicadores: List[str]
    # classificação da boleta: Simulador, Replay, Outro ou None (não lida)
    tipo_conta: Optional[str] = None
    # None = não há lista de contas; senão, se a conta da boleta está nela
    conta_permitida: Optional[bool] = None


def detectar_modo(conn: Optional[ConexaoProfit] = None) -> EstadoProfit:
    """Detecta o modo atual do Profit (Real, Simulador, Replay, Desconhecido)."""
    conn = conn or exigir_conexao()
    janelas = listar_janelas_mdi(conn)

    indicadores = []
    modo = "Desconhecido"
    confianca = "baixa"
    ativo = None
    timeframe = None
    data_grafico = None

    titulo_principal = conn.titulo
    if _RE_REPLAY_TITULO.search(titulo_principal):
        indicadores.append(f"título principal contém Replay: '{titulo_principal}'")
    if _RE_SIMULADOR_TITULO.search(titulo_principal):
        indicadores.append(f"título principal contém Simulador: '{titulo_principal}'")

    graficos = [j for j in janelas if j.classe in CLASSES_GRAFICO]

    for g in graficos:
        if _RE_REPLAY_TITULO.search(g.titulo):
            indicadores.append(f"gráfico com [R]: '{g.titulo}'")

        m = _RE_ATIVO_TF.match(g.titulo)
        if m and g.visivel:
            raw_ativo = m.group(1).strip()
            ativo = _RE_ATIVO_REPLAY.sub("", raw_ativo).strip()
            timeframe = m.group(2).strip()
            data_grafico = m.group(3).strip()
            if "[R]" in raw_ativo or "Replay" in raw_ativo:
                indicadores.append(f"ativo com prefixo [R]: '{raw_ativo}'")

    _RE_TICKER = re.compile(r"^((?:\[R\]\s*)?[A-Z]{3,6}\w*)\s+\d+", re.IGNORECASE)
    for j in janelas:
        if j.classe == "TGradientPanel" and j.titulo:
            tm = _RE_TICKER.match(j.titulo.strip())
            if tm:
                ticker = _RE_ATIVO_REPLAY.sub("", tm.group(1)).strip()
                if ticker and ativo and ativo != ticker:
                    ativo = f"{ativo} ({ticker})"
                elif ticker and not ativo:
                    ativo = ticker
                if "[R]" in j.titulo:
                    indicadores.append(f"painel com [R]: '{j.titulo}'")
                break

    tipo_conta, apelido, conta_permitida = _conta_boleta(conn)
    if tipo_conta in ("Simulador", "Replay"):
        indicadores.append(f"conta da boleta é {tipo_conta} (OCR)")

    replay_no_titulo = any("[R]" in g.titulo for g in graficos)

    if replay_no_titulo or any("Replay" in i for i in indicadores):
        modo = "Replay"
        confianca = "alta" if len([i for i in indicadores if "Replay" in i or "[R]" in i]) >= 2 else "média"
    elif any("Simulador" in i for i in indicadores):
        modo = "Simulador"
        confianca = "alta"
    elif graficos and not indicadores:
        modo = "Real"
        confianca = "média"

    conta_apelido = apelido or (tipo_conta if tipo_conta in ("Simulador", "Replay") else None)

    return EstadoProfit(
        modo=modo,
        confianca=confianca,
        ativo=ativo,
        timeframe=timeframe,
        data_grafico=data_grafico,
        conta_apelido=conta_apelido,
        janelas_mdi=len(janelas),
        graficos=len(graficos),
        replay_indicadores=indicadores,
        tipo_conta=tipo_conta,
        conta_permitida=conta_permitida,
    )


def exigir_modo_seguro(conn: Optional[ConexaoProfit] = None) -> EstadoProfit:
    """Detecta o modo e recusa se não for Replay ou Simulador (regra 1) ou se a conta
    da boleta estiver fora da lista (regra 3)."""
    estado = detectar_modo(conn)
    for _ in range(2):  # a boleta às vezes é capturada no meio de um redesenho
        if estado.tipo_conta and estado.conta_permitida is not False:
            break
        time.sleep(0.7)
        estado = detectar_modo(conn)
    motivo = motivo_recusa(estado)
    if motivo:
        raise RuntimeError(f"⛔ {motivo}")
    return estado


def motivo_recusa(estado: EstadoProfit) -> Optional[str]:
    """Por que o estado não permite agir, ou None se permite."""
    if estado.tipo_conta == "Outro":  # um gráfico [R] aberto não libera conta real
        return "A conta da boleta não é Simulador nem Replay: ação recusada"
    if estado.modo not in ("Replay", "Simulador"):
        return (f"Modo detectado: {estado.modo} (confiança: {estado.confianca}). "
                "Ação permitida apenas em Replay ou Simulador. "
                f"Indicadores: {estado.replay_indicadores or 'nenhum'}")
    if estado.conta_permitida is False:
        return ("A conta da boleta não está na lista de contas permitidas: ação recusada. "
                "Cadastro é passo humano (python -X utf8 -m profit_mcp.profit.contas)")
    return None


def _classificar_texto_conta(texto: str) -> str:
    """'Simulador', 'Replay' ou 'Outro'. Só olha palavras inteiras, nunca devolve o texto."""
    palavras = {re.sub(r"[^\w]", "", p).lower() for p in texto.split()}
    if "replay" in palavras:
        return "Replay"
    if "sim" in palavras or "simulador" in palavras:
        return "Simulador"
    return "Outro"


def _conta_boleta(conn: ConexaoProfit):
    """(tipo, apelido, permitida) da conta da boleta. O texto nunca sai daqui (regra 6)."""
    from . import contas
    cfg = contas.carregar()
    texto = _texto_conta_boleta(conn)
    tipo = _classificar_texto_conta(texto) if texto else None
    if not contas.ha_lista(cfg):
        return tipo, None, None
    apelido = contas.apelido_de(texto, cfg) if texto else None
    return tipo, apelido, apelido is not None


def _texto_conta_boleta(conn: ConexaoProfit) -> Optional[str]:
    """Texto da conta da boleta via OCR local do Windows. SÓ para uso interno.

    O TAccComboBox é desenhado à mão (WM_GETTEXT e UIA vêm vazios), então o texto só sai
    por OCR. Quem chama nunca pode mandar o texto para log, banco ou retorno (regra 6).
    None = não foi possível ler.
    """
    try:
        from .ocr import ler_texto

        user32 = ctypes.windll.user32
        combos: List[int] = []
        proc = ctypes.WINFUNCTYPE(
            ctypes.wintypes.BOOL, ctypes.wintypes.HWND, ctypes.wintypes.LPARAM)

        def classe(hwnd) -> str:
            buf = ctypes.create_unicode_buffer(64)
            user32.GetClassNameW(hwnd, buf, 64)
            return buf.value

        def em_relatorio(hwnd) -> bool:
            while hwnd:
                if classe(hwnd) in CLASSES_RELATORIO or classe(hwnd) in CLASSES_AUTOMACAO:
                    return True
                hwnd = user32.GetParent(hwnd)
            return False

        def achar(hwnd, _):
            if classe(hwnd) == "TAccComboBox" and user32.IsWindowVisible(hwnd):
                combos.append(hwnd)
            return True

        user32.EnumChildWindows(conn.hwnd_principal, proc(achar), 0)
        # Relatório e Automação de Estratégias têm combo de conta próprio; vale o da boleta
        combos = [h for h in combos if not em_relatorio(h)]
        if len(combos) != 1:
            return None

        return ler_texto(combos[0])
    except Exception as e:
        log.warning("Não foi possível classificar a conta da boleta: %s", type(e).__name__)
        return None
