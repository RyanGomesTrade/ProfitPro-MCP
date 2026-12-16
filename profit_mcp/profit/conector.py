"""Conexão com uma instância do Profit Pro via pywinauto.

O conector mantém referências UIA e Win32 para a janela principal,
e só age na instância escolhida pelo usuário (por PID ou título).
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes
import logging
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

import pywinauto
from pywinauto import Application

log = logging.getLogger("profit_mcp.conector")

BOTOES_PROIBIDOS = frozenset({
    "comprar", "vender", "zerar", "inverter", "cancelar",
    "enviar", "buy", "sell", "close", "reverse", "cancel", "send",
    "compra a mercado", "venda a mercado",
})

CLASSES_GRAFICO = ("TKoTMDIForm",)
CLASSES_AUTOMACAO = ("TStrategyStoreForm",)
CLASSES_RELATORIO = ("TFinancialReportForm",)
CLASSES_TT = ("TTimesTradesForm",)
CLASSES_EDITOR = ("TLanguageEditorForm",)

CLASSES_MDI_RELEVANTES = frozenset({
    "TKoTMDIForm", "TStrategyStoreForm", "TFinancialReportForm",
    "TTimesTradesForm", "TLanguageEditorForm", "TBookMDIForm",
    "TPowerMetersForm", "TLanguageParametersForm",
})


@dataclass
class InfoJanela:
    hwnd: int
    titulo: str
    classe: str
    visivel: bool
    rect: Optional[Tuple[int, int, int, int]] = None


@dataclass
class ConexaoProfit:
    pid: int
    titulo: str
    app_uia: Application
    app_win32: Application
    janela_principal: object = None
    _conectado: bool = False
    # TProfitChartForm. Não usar app.top_window(): com o Replay aberto ele devolve o TReplayForm.
    hwnd_principal: int = 0

    def conectado(self) -> bool:
        if not self._conectado:
            return False
        try:
            import psutil
            return psutil.pid_exists(self.pid)
        except ImportError:
            try:
                self.app_win32.top_window()
                return True
            except Exception:
                return False

    def desconectar(self):
        self._conectado = False
        self.janela_principal = None


_conexao_ativa: Optional[ConexaoProfit] = None


def _executavel(pid: int) -> str:
    """Caminho do executável do processo ("" se não der para ler)."""
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.OpenProcess.restype = ctypes.wintypes.HANDLE
    h = k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        tam = ctypes.wintypes.DWORD(1024)
        ok = k32.QueryFullProcessImageNameW(
            ctypes.wintypes.HANDLE(h), 0, buf, ctypes.byref(tam))
        return buf.value if ok else ""
    finally:
        k32.CloseHandle(ctypes.wintypes.HANDLE(h))


def eh_executavel_profit(caminho: str) -> bool:
    """O título não basta: uma aba de navegador com "ProfitPro" no nome também casa."""
    return re.split(r"[\\/]", caminho)[-1].lower() == "profitchart.exe"


def pid_da_janela(hwnd: int) -> int:
    pid = ctypes.wintypes.DWORD()
    ctypes.windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def listar_instancias() -> List[Dict[str, object]]:
    """Lista todas as instâncias do Profit Pro em execução."""
    EnumWindows = ctypes.windll.user32.EnumWindows
    EnumWindowsProc = ctypes.WINFUNCTYPE(
        ctypes.wintypes.BOOL, ctypes.wintypes.HWND, ctypes.wintypes.LPARAM)
    GetWindowText = ctypes.windll.user32.GetWindowTextW
    GetWindowTextLength = ctypes.windll.user32.GetWindowTextLengthW
    GetWindowThreadProcessId = ctypes.windll.user32.GetWindowThreadProcessId
    IsWindowVisible = ctypes.windll.user32.IsWindowVisible

    resultados = []
    pids_vistos = set()

    def callback(hwnd, _):
        pid = ctypes.wintypes.DWORD()
        GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        pid_val = pid.value
        if pid_val in pids_vistos:
            return True
        length = GetWindowTextLength(hwnd)
        if length == 0:
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        GetWindowText(hwnd, buf, length + 1)
        titulo = buf.value
        if (("ProfitPro" in titulo or "profitchart" in titulo.lower())
                and eh_executavel_profit(_executavel(pid_val))):
            pids_vistos.add(pid_val)
            resultados.append({
                "pid": pid_val,
                "titulo": titulo,
                "hwnd": hwnd,
                "visivel": bool(IsWindowVisible(hwnd)),
            })
        return True

    EnumWindows(EnumWindowsProc(callback), 0)
    return resultados


def _sem_bloqueadas(instancias: List[Dict[str, object]]) -> List[Dict[str, object]]:
    from .contas import carregar, pasta_bloqueada
    cfg = carregar()
    return [i for i in instancias if not pasta_bloqueada(_executavel(i["pid"]), cfg)] \
        or instancias  # todas bloqueadas: conectar() recusa com o motivo


def conectar(pid: Optional[int] = None, titulo: Optional[str] = None) -> ConexaoProfit:
    """Conecta a uma instância do Profit Pro.

    Se nem pid nem titulo forem dados, conecta à única instância rodando
    (ou falha se houver mais de uma).
    """
    global _conexao_ativa

    instancias = listar_instancias()
    if not instancias:
        raise RuntimeError("Nenhuma instância do Profit Pro encontrada")

    if pid:
        alvo = next((i for i in instancias if i["pid"] == pid), None)
        if not alvo:
            raise RuntimeError(f"Profit com PID {pid} não encontrado")
    elif titulo:
        alvo = next((i for i in instancias if titulo.lower() in i["titulo"].lower()), None)
        if not alvo:
            raise RuntimeError(f"Profit com título contendo '{titulo}' não encontrado")
    elif len(livres := _sem_bloqueadas(instancias)) == 1:
        alvo = livres[0]
    else:
        nomes = ", ".join(f"PID {i['pid']}: {i['titulo']}" for i in instancias)
        raise RuntimeError(
            f"Mais de uma instância encontrada ({nomes}). "
            "Especifique pid= ou titulo= para escolher.")

    target_pid = alvo["pid"]
    from .contas import carregar, pasta_bloqueada
    bloqueada = pasta_bloqueada(_executavel(target_pid), carregar())
    if bloqueada:
        raise RuntimeError(f"Instalação '{bloqueada}' bloqueada na config local: recusado")
    log.info("Conectando ao Profit PID %d: %s", target_pid, alvo["titulo"])

    app_uia = Application(backend="uia").connect(process=target_pid)
    app_win32 = Application(backend="win32").connect(process=target_pid)
    # top_window() varre o desktop inteiro via UIA e pode travar ou pegar o TReplayForm
    janela = app_uia.window(handle=alvo["hwnd"])

    conn = ConexaoProfit(
        pid=target_pid,
        titulo=alvo["titulo"],
        app_uia=app_uia,
        app_win32=app_win32,
        janela_principal=janela,
        _conectado=True,
        hwnd_principal=alvo["hwnd"],
    )
    _conexao_ativa = conn
    log.info("Conectado ao Profit PID %d", target_pid)
    return conn


def conexao_atual() -> Optional[ConexaoProfit]:
    return _conexao_ativa


def exigir_conexao() -> ConexaoProfit:
    """Conexão atual. Na primeira vez conecta sozinho, se só houver um Profit possível.

    Se a instância em uso fechou, não troca por outra sozinho (regra 2).
    """
    if _conexao_ativa is None:
        return conectar()
    if not _conexao_ativa.conectado():
        raise RuntimeError("O Profit conectado foi fechado. Use profit_conectar para "
                           "escolher a instância de novo.")
    return _conexao_ativa


def listar_janelas_mdi(conn: Optional[ConexaoProfit] = None) -> List[InfoJanela]:
    """Lista todas as janelas MDI filhas do Profit."""
    conn = conn or exigir_conexao()

    GetClassName = ctypes.windll.user32.GetClassNameW
    GetWindowText = ctypes.windll.user32.GetWindowTextW
    GetWindowTextLength = ctypes.windll.user32.GetWindowTextLengthW
    IsWindowVisible = ctypes.windll.user32.IsWindowVisible
    GetWindowRect = ctypes.windll.user32.GetWindowRect
    EnumChildWindows = ctypes.windll.user32.EnumChildWindows
    EnumWindowsProc = ctypes.WINFUNCTYPE(
        ctypes.wintypes.BOOL, ctypes.wintypes.HWND, ctypes.wintypes.LPARAM)

    main_hwnd = conn.hwnd_principal
    janelas: List[InfoJanela] = []

    mdi_client = None

    def find_mdi(hwnd, _):
        nonlocal mdi_client
        buf = ctypes.create_unicode_buffer(256)
        GetClassName(hwnd, buf, 256)
        if buf.value == "MDIClient":
            mdi_client = hwnd
            return False
        return True

    EnumChildWindows(main_hwnd, EnumWindowsProc(find_mdi), 0)

    if not mdi_client:
        return janelas

    def enum_mdi_children(hwnd, _):
        cls_buf = ctypes.create_unicode_buffer(256)
        GetClassName(hwnd, cls_buf, 256)
        length = GetWindowTextLength(hwnd)
        titulo = ""
        if length > 0:
            txt_buf = ctypes.create_unicode_buffer(length + 1)
            GetWindowText(hwnd, txt_buf, length + 1)
            titulo = txt_buf.value

        rect = ctypes.wintypes.RECT()
        GetWindowRect(hwnd, ctypes.byref(rect))

        janelas.append(InfoJanela(
            hwnd=hwnd,
            titulo=titulo,
            classe=cls_buf.value,
            visivel=bool(IsWindowVisible(hwnd)),
            rect=(rect.left, rect.top, rect.right, rect.bottom),
        ))
        return True

    EnumChildWindows(mdi_client, EnumWindowsProc(enum_mdi_children), 0)
    return janelas


def eh_botao_proibido(nome: str) -> bool:
    """Verifica se um nome de controle corresponde a um botão proibido."""
    n = nome.strip().lower()
    return any(p in n for p in BOTOES_PROIBIDOS)
