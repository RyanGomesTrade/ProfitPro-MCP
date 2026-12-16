"""Relatório de Performance do Profit: abrir e exportar operações em CSV.

A janela é um TFinancialReportForm (MDI). O botão "Exportar" abre o diálogo
padrão do Windows "Escolha o arquivo a salvar" (só CSV). O combo de conta da
janela mostra o titular: nunca é lido aqui (regra 6).
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes
import logging
import time
from pathlib import Path
from typing import List, Optional

from .conector import ConexaoProfit, exigir_conexao, listar_janelas_mdi
from .replay import (
    _EnumChildWindows, _EnumWindows, _GetWindowThreadProcessId, _PostMessage,
    _SendMessage, _WNDENUMPROC, _get_class, _get_rect, _get_text, _IsWindowVisible,
    _postar_clique,
)

log = logging.getLogger("profit_mcp.relatorio")

WM_SETTEXT = 0x000C
BM_CLICK = 0x00F5
TITULO_SALVAR = "Escolha o arquivo a salvar"


def _uia(hwnd: int):
    from pywinauto.controls.uiawrapper import UIAWrapper
    from pywinauto.uia_element_info import UIAElementInfo
    return UIAWrapper(UIAElementInfo(hwnd))


def _janela_relatorio(conn: ConexaoProfit) -> Optional[int]:
    for j in listar_janelas_mdi(conn):
        if j.classe == "TFinancialReportForm" and j.visivel:
            return j.hwnd
    return None


def abrir_relatorio(conn: Optional[ConexaoProfit] = None, timeout: float = 10.0) -> int:
    """Devolve o hwnd do Relatório de Performance visível, abrindo um se preciso."""
    conn = conn or exigir_conexao()
    hwnd = _janela_relatorio(conn)
    if hwnd:
        return hwnd
    # Botão da barra superior: abre um relatório novo (o da barra inferior só alterna janelas)
    botao = next((b for b in _uia(conn.hwnd_principal).descendants(control_type="Button")
                  if b.element_info.name == "Relatório de Performance"), None)
    if not botao:
        raise RuntimeError("Botão 'Relatório de Performance' não encontrado na barra")
    botao.invoke()
    fim = time.time() + timeout
    while time.time() < fim:
        time.sleep(0.5)
        hwnd = _janela_relatorio(conn)
        if hwnd:
            return hwnd
    raise RuntimeError("Relatório de Performance não abriu")


def _dialogos(conn: ConexaoProfit) -> List[int]:
    achados: List[int] = []

    def cb(h, _):
        pid = ctypes.wintypes.DWORD()
        _GetWindowThreadProcessId(h, ctypes.byref(pid))
        if pid.value == conn.pid and _get_class(h) == "#32770" and _IsWindowVisible(h):
            achados.append(h)
        return True

    _EnumWindows(_WNDENUMPROC(cb), 0)
    return achados


def _filho(dlg: int, classe: str, texto: Optional[str] = None) -> Optional[int]:
    achado: List[int] = []

    def cb(h, _):
        if _get_class(h) == classe and _IsWindowVisible(h) and (
                texto is None or _get_text(h).replace("&", "") == texto):
            achado.append(h)
            return False
        return True

    _EnumChildWindows(dlg, _WNDENUMPROC(cb), 0)
    return achado[0] if achado else None


def _esperar(cond, timeout: float, passo: float = 0.3):
    fim = time.time() + timeout
    while time.time() < fim:
        r = cond()
        if r:
            return r
        time.sleep(passo)
    return None


def exportar_operacoes(destino: Path, conn: Optional[ConexaoProfit] = None) -> Path:
    """Exporta a aba aberta do Relatório de Performance para `destino` (.csv).

    Nunca sobrescreve: se o arquivo existir, recusa. Qualquer diálogo inesperado
    é cancelado e a função para.
    """
    conn = conn or exigir_conexao()
    destino = Path(destino).resolve()
    if destino.suffix.lower() != ".csv":
        raise RuntimeError("O destino precisa terminar em .csv")
    if destino.exists():
        raise RuntimeError(f"Arquivo já existe, não sobrescrevo: {destino}")
    destino.parent.mkdir(parents=True, exist_ok=True)
    if _dialogos(conn):
        raise RuntimeError("Já há um diálogo aberto no Profit: feche antes de exportar")

    rel = abrir_relatorio(conn)
    botao = next((b for b in _uia(rel).descendants(control_type="Button")
                  if b.element_info.name == "Exportar"), None)
    if not botao:
        raise RuntimeError("Botão 'Exportar' não encontrado no relatório")
    botao.invoke()

    dlg = _esperar(lambda: next((d for d in _dialogos(conn)
                                 if _get_text(d) == TITULO_SALVAR), None), 10)
    if not dlg:
        raise RuntimeError("Diálogo de salvar não apareceu")

    edit = _filho(dlg, "Edit")
    salvar = _filho(dlg, "Button", "Salvar")
    cancelar = _filho(dlg, "Button", "Cancelar")
    if not (edit and salvar):
        if cancelar:
            _PostMessage(cancelar, BM_CLICK, 0, 0)
        raise RuntimeError("Diálogo de salvar com layout desconhecido (cancelado)")

    buf = ctypes.create_unicode_buffer(str(destino))
    _SendMessage(edit, WM_SETTEXT, 0, ctypes.addressof(buf))
    time.sleep(0.2)
    _PostMessage(salvar, BM_CLICK, 0, 0)

    if not _esperar(lambda: not _IsWindowVisible(dlg), 10):
        if cancelar:
            _PostMessage(cancelar, BM_CLICK, 0, 0)
        raise RuntimeError("Diálogo de salvar não fechou (cancelado)")

    # Diálogo extra (confirmação/erro) = estado desconhecido: cancela e para
    extra = _esperar(lambda: _dialogos(conn), 1.5)
    if extra:
        for d in extra:
            botao_cancelar = _filho(d, "Button", "Cancelar") or _filho(d, "Button", "Não")
            if botao_cancelar:
                _PostMessage(botao_cancelar, BM_CLICK, 0, 0)
        raise RuntimeError(f"Diálogo inesperado após salvar: '{_get_text(extra[0])}' (cancelado)")

    def pronto():
        if not destino.exists():
            return False
        t1 = destino.stat().st_size
        time.sleep(0.5)
        return destino.stat().st_size == t1

    _confirmar_sucesso(conn)
    if not _esperar(pronto, 30):
        raise RuntimeError(f"Arquivo exportado não apareceu: {destino}")
    _remover_dados_pessoais(destino)
    log.info("Relatório exportado: %s (%d bytes)", destino, destino.stat().st_size)
    return destino


def _caixas_profit(conn: ConexaoProfit) -> List[int]:
    achados: List[int] = []

    def cb(h, _):
        pid = ctypes.wintypes.DWORD()
        _GetWindowThreadProcessId(h, ctypes.byref(pid))
        if pid.value == conn.pid and _get_class(h) == "TProfitMessageBox" and _IsWindowVisible(h):
            achados.append(h)
        return True

    _EnumWindows(_WNDENUMPROC(cb), 0)
    return achados


def _confirmar_sucesso(conn: ConexaoProfit, timeout: float = 10.0):
    """Fecha 'Operações exportadas com sucesso!' (OK). Outro texto: para sem clicar.

    A caixa é modal e trava o Profit inteiro até alguém responder.
    """
    from .ocr import ler_texto

    caixa = _esperar(lambda: next(iter(_caixas_profit(conn)), None), timeout)
    if not caixa:
        raise RuntimeError("Profit não confirmou a exportação (sem mensagem de sucesso)")
    texto = ler_texto(caixa) or ""
    if "sucesso" not in texto.lower():
        raise RuntimeError(
            f"Mensagem inesperada do Profit após exportar: '{texto[:120]}' (deixada aberta)")
    fundo = _filho(caixa, "TGradientPanel", "pnlBackground")
    if not fundo:
        raise RuntimeError("Caixa de sucesso com layout desconhecido (deixada aberta)")
    x0, y0, x1, y1 = _get_rect(fundo)
    # Botão OK no canto inferior direito do pnlBackground (350x130)
    _postar_clique(fundo, (x1 - x0) * 84 // 100, (y1 - y0) * 84 // 100)
    if not _esperar(lambda: not _IsWindowVisible(caixa), 5):
        raise RuntimeError("Caixa de sucesso não fechou após OK")


def _remover_dados_pessoais(arquivo: Path):
    """Tira as linhas 'Conta:' e 'Titular:' do CSV recém-exportado (regra 6)."""
    bruto = arquivo.read_bytes()
    linhas = bruto.splitlines(keepends=True)
    limpas = [l for l in linhas
              if not l.lstrip().lower().startswith((b"conta:", b"titular:"))]
    if len(limpas) != len(linhas):
        arquivo.write_bytes(b"".join(limpas))
