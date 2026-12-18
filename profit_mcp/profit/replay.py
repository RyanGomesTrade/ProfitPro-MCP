"""Controle do modo Replay do Profit Pro.

Gerencia o painel de Replay: abrir/fechar, selecionar data,
play/pause/stop e velocidade. Toda ação de controle exige
que o Profit esteja em modo Replay.

O painel de Replay é um TReplayForm — janela top-level do processo
Profit (não é filho da janela principal). Seus controles internos:
  TAssetEdit        — campo do ativo (ex: WINZ26)
  TProfitCalendar   — seletor de data
  TNelogicaSlider   — barra de tempo do pregão (NÃO é a velocidade)
  TProfitImageButton — botões de transporte (play 32x32, outros 20x20);
                       velocidade muda com ⏪/⏩ e aparece no status "(2x)"
  TTBXStatusBar     — barra de status
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes
import logging
import re
import time
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Dict, List, Optional, Tuple

from .conector import ConexaoProfit, eh_botao_proibido, exigir_conexao

log = logging.getLogger("profit_mcp.replay")

REPLAY_FORM_CLASS = "TReplayForm"


@dataclass
class ControleReplay:
    hwnd: int
    classe: str
    titulo: str
    visivel: bool
    rect: Tuple[int, int, int, int]
    funcao: str = ""


@dataclass
class PainelReplay:
    hwnd: int
    visivel: bool
    controles: List[ControleReplay] = field(default_factory=list)


@dataclass
class EstadoReplay:
    painel_aberto: bool
    em_execucao: bool
    velocidade: Optional[str]
    data_selecionada: Optional[str]
    ativo: Optional[str]
    progresso: Optional[str]
    horario: Optional[str] = None
    # O Profit desabilita play/pausa em algum ponto depois do pregão, com o status
    # ainda "Executando": aí não há como pausar (visto em 09/12/2026).
    play_habilitado: Optional[bool] = None


# ── Helpers Win32 ──────────────────────────────────────────────

_GetClassName = ctypes.windll.user32.GetClassNameW
_GetWindowText = ctypes.windll.user32.GetWindowTextW
_GetWindowTextLength = ctypes.windll.user32.GetWindowTextLengthW
_IsWindowVisible = ctypes.windll.user32.IsWindowVisible
_GetWindowRect = ctypes.windll.user32.GetWindowRect
_GetClientRect = ctypes.windll.user32.GetClientRect
_EnumChildWindows = ctypes.windll.user32.EnumChildWindows
_EnumWindows = ctypes.windll.user32.EnumWindows
_GetWindowThreadProcessId = ctypes.windll.user32.GetWindowThreadProcessId
_GetParent = ctypes.windll.user32.GetParent
_ShowWindow = ctypes.windll.user32.ShowWindow

_SendMessage = ctypes.windll.user32.SendMessageW
_SendMessage.argtypes = [
    ctypes.wintypes.HWND, ctypes.wintypes.UINT,
    ctypes.wintypes.WPARAM, ctypes.wintypes.LPARAM,
]
_SendMessage.restype = ctypes.wintypes.LPARAM

_PostMessage = ctypes.windll.user32.PostMessageW
_PostMessage.argtypes = [
    ctypes.wintypes.HWND, ctypes.wintypes.UINT,
    ctypes.wintypes.WPARAM, ctypes.wintypes.LPARAM,
]
_PostMessage.restype = ctypes.wintypes.BOOL

_WNDENUMPROC = ctypes.WINFUNCTYPE(
    ctypes.wintypes.BOOL, ctypes.wintypes.HWND, ctypes.wintypes.LPARAM)

SW_SHOW = 5
SW_HIDE = 0

WM_GETTEXT = 0x000D
WM_GETTEXTLENGTH = 0x000E
WM_SETTEXT = 0x000C
BM_CLICK = 0x00F5
WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202
MK_LBUTTON = 0x0001
TBM_GETPOS = 0x0400
TBM_SETPOS = 0x0405
TBM_GETRANGEMIN = 0x0401
TBM_GETRANGEMAX = 0x0402


def _get_class(hwnd: int) -> str:
    buf = ctypes.create_unicode_buffer(256)
    _GetClassName(hwnd, buf, 256)
    return buf.value


def _get_text(hwnd: int) -> str:
    length = _GetWindowTextLength(hwnd)
    if length <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(length + 1)
    _GetWindowText(hwnd, buf, length + 1)
    return buf.value


def _get_text_wm(hwnd: int) -> str:
    """Lê texto via WM_GETTEXT (para controles que não respondem a GetWindowText)."""
    length = _SendMessage(hwnd, WM_GETTEXTLENGTH, 0, 0)
    if length <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(length + 1)
    ptr = ctypes.cast(ctypes.pointer(buf), ctypes.c_void_p).value
    _SendMessage(hwnd, WM_GETTEXT, length + 1, ptr)
    return buf.value


def _set_text_wm(hwnd: int, texto: str):
    """Define texto via WM_SETTEXT."""
    buf = ctypes.create_unicode_buffer(texto)
    ptr = ctypes.cast(ctypes.pointer(buf), ctypes.c_void_p).value
    _SendMessage(hwnd, WM_SETTEXT, 0, ptr)


def _get_rect(hwnd: int) -> Tuple[int, int, int, int]:
    rect = ctypes.wintypes.RECT()
    _GetWindowRect(hwnd, ctypes.byref(rect))
    return (rect.left, rect.top, rect.right, rect.bottom)


# ── Encontrar TReplayForm (top-level) ─────────────────────────

def _encontrar_replay_form(conn: ConexaoProfit) -> Optional[int]:
    """Encontra o hwnd do TReplayForm (janela top-level do processo)."""
    pid_alvo = conn.pid
    resultado = [None]

    def callback(hwnd, _):
        pid = ctypes.wintypes.DWORD()
        _GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value != pid_alvo:
            return True
        cls = _get_class(hwnd)
        if cls == REPLAY_FORM_CLASS:
            resultado[0] = hwnd
            return False
        return True

    _EnumWindows(_WNDENUMPROC(callback), 0)
    return resultado[0]


def _painel_visivel(hwnd: int) -> bool:
    return bool(_IsWindowVisible(hwnd))


# ── Enumerar controles filhos ─────────────────────────────────

def _enumerar_controles(form_hwnd: int) -> List[ControleReplay]:
    """Enumera todos os controles filhos do TReplayForm."""
    controles = []

    def callback(hwnd, _):
        cls = _get_class(hwnd)
        titulo = _get_text(hwnd) or _get_text_wm(hwnd)
        vis = bool(_IsWindowVisible(hwnd))
        rect = _get_rect(hwnd)
        funcao = _classificar_controle(cls, titulo, rect, hwnd, form_hwnd)

        controles.append(ControleReplay(
            hwnd=hwnd,
            classe=cls,
            titulo=titulo,
            visivel=vis,
            rect=rect,
            funcao=funcao,
        ))
        return True

    _EnumChildWindows(form_hwnd, _WNDENUMPROC(callback), 0)
    return controles


def _classificar_controle(
    cls: str, titulo: str, rect: Tuple[int, int, int, int],
    hwnd: int, form_hwnd: int,
) -> str:
    """Classifica a função de um controle pelas classes Delphi reais."""
    w = rect[2] - rect[0]
    h = rect[3] - rect[1]

    if cls == "TAssetEdit":
        return "ativo"
    if cls == "TProfitCalendar":
        return "data"
    if cls == "TNelogicaSlider":
        return "barra_tempo"
    if cls == "TTBXStatusBar":
        return "status_bar"
    if cls == "TProfitComboBox":
        return "combo_modos"
    if cls == "TProfitCheckBox":
        return "checkbox"
    if cls == "TNelogicaPageControl":
        return "page_control"

    if cls == "TProfitImageButton":
        parent = _GetParent(hwnd)
        parent_cls = _get_class(parent)
        if parent_cls == "TGradientPanel":
            if w > 20:
                return "btn_fechar"
            return "btn_titlebar"
        if parent_cls == "TPanel":
            if w == 32 and h == 32:
                return "btn_play"
            if w >= 20 and h >= 20:
                return "btn_transporte"
            return "btn_outro"
        return "btn_outro"

    if cls == "TGradientPanel":
        if titulo.strip() == "Replay":
            return "titlebar"
        return "painel_visual"
    if cls == "TPanel":
        return "painel"
    if cls == "TScrollBar":
        return "scrollbar"

    return ""


def _identificar_botoes_transporte(
    controles: List[ControleReplay],
) -> Dict[str, Optional[ControleReplay]]:
    """Identifica os botões de transporte pela posição em relação ao play.

    Layout (verificado clicando e lendo o status):
      ⏪ mais_lento | ▶ play (32x32, alterna play/pausa) | ⏩ mais_rapido |
      relogio_t | relogio_seta
    relogio_t pausa o replay; relogio_seta não foi identificado. Nenhum dos
    dois é exposto como ferramenta.
    """
    play = None
    transporte = []

    for c in controles:
        if not c.visivel:
            continue
        if c.funcao == "btn_play":
            play = c
        elif c.funcao == "btn_transporte":
            transporte.append(c)

    transporte.sort(key=lambda c: c.rect[0])
    result: Dict[str, Optional[ControleReplay]] = {"play": play}
    if not play:
        return result

    antes = [b for b in transporte if b.rect[0] < play.rect[0]]
    depois = [b for b in transporte if b.rect[0] > play.rect[0]]
    if len(antes) == 1:
        result["mais_lento"] = antes[0]
    for nome, b in zip(("mais_rapido", "relogio_t", "relogio_seta"), depois):
        result[nome] = b
    return result


# ── Funções públicas ───────────────────────────────────────────

def obter_painel(conn: Optional[ConexaoProfit] = None) -> PainelReplay:
    """Retorna o estado atual do painel de Replay."""
    conn = conn or exigir_conexao()
    hwnd = _encontrar_replay_form(conn)
    if hwnd is None:
        return PainelReplay(hwnd=0, visivel=False)

    visivel = _painel_visivel(hwnd)
    controles = _enumerar_controles(hwnd) if visivel else []
    return PainelReplay(hwnd=hwnd, visivel=visivel, controles=controles)


def mapear_controles(conn: Optional[ConexaoProfit] = None) -> Dict[str, List[ControleReplay]]:
    """Mapeia e classifica controles do painel de Replay."""
    painel = obter_painel(conn)
    if not painel.visivel:
        return {}

    por_funcao: Dict[str, List[ControleReplay]] = {}
    for c in painel.controles:
        por_funcao.setdefault(c.funcao, []).append(c)

    botoes = _identificar_botoes_transporte(painel.controles)
    por_funcao["_botoes"] = []
    for nome, ctrl in botoes.items():
        if ctrl:
            por_funcao["_botoes"].append(ctrl)
            por_funcao[nome] = [ctrl]

    return por_funcao


def toggle_painel(conn: Optional[ConexaoProfit] = None) -> bool:
    """Abre/fecha o painel de Replay via ShowWindow.

    Retorna True se o painel ficou visível depois do toggle.
    """
    conn = conn or exigir_conexao()
    hwnd = _encontrar_replay_form(conn)

    if hwnd is None:
        app_uia = conn.app_uia
        main = app_uia.window(title_re="ProfitPro.*")
        replay_btn = main.child_window(title="Replay", control_type="Button")
        if replay_btn.exists(timeout=3):
            from .dpi import clicar_real, fisico
            with fisico():
                meio = replay_btn.rectangle().mid_point()
            clicar_real(meio.x, meio.y, conn.pid, conn.hwnd_principal, esperado="Replay")
            time.sleep(1.0)
        hwnd = _encontrar_replay_form(conn)
        if hwnd is None:
            raise RuntimeError("TReplayForm não encontrado após clicar Replay")
        return _painel_visivel(hwnd)

    if _painel_visivel(hwnd):
        _ShowWindow(hwnd, SW_HIDE)
        time.sleep(0.3)
        return False
    else:
        _ShowWindow(hwnd, SW_SHOW)
        time.sleep(0.3)
        return True


def abrir_painel(conn: Optional[ConexaoProfit] = None) -> PainelReplay:
    """Abre o painel de Replay (se já estiver aberto, não faz nada)."""
    conn = conn or exigir_conexao()
    painel = obter_painel(conn)

    if painel.visivel:
        return painel

    if painel.hwnd:
        _ShowWindow(painel.hwnd, SW_SHOW)
        time.sleep(0.5)
    else:
        toggle_painel(conn)

    return obter_painel(conn)


def fechar_painel(conn: Optional[ConexaoProfit] = None) -> bool:
    """Fecha o painel de Replay."""
    conn = conn or exigir_conexao()
    painel = obter_painel(conn)

    if not painel.visivel:
        return True

    _ShowWindow(painel.hwnd, SW_HIDE)
    time.sleep(0.3)
    return not _painel_visivel(painel.hwnd)


def _encontrar_botao(conn: ConexaoProfit, nome: str) -> ControleReplay:
    """Encontra um botão de transporte por nome (play, stop, rewind, etc.)."""
    painel = obter_painel(conn)
    if not painel.visivel:
        raise RuntimeError("Painel de Replay não está visível")

    botoes = _identificar_botoes_transporte(painel.controles)
    ctrl = botoes.get(nome)
    if not ctrl:
        disponiveis = [k for k, v in botoes.items() if v]
        raise RuntimeError(
            f"Botão '{nome}' não encontrado. Disponíveis: {disponiveis}")
    return ctrl


def _clicar_controle(ctrl: ControleReplay):
    """Clica num botão do painel por mensagem: não usa o mouse e funciona com a janela
    coberta. (TProfitImageButton ignora BM_CLICK, mas aceita WM_LBUTTONDOWN/UP.)"""
    if eh_botao_proibido(ctrl.titulo):
        raise RuntimeError(f"Controle proibido: '{ctrl.titulo}'")
    _postar_clique(ctrl.hwnd, (ctrl.rect[2] - ctrl.rect[0]) // 2,
                   (ctrl.rect[3] - ctrl.rect[1]) // 2)
    time.sleep(0.3)


def _clicar_botao_requisitar_finalizar(conn: ConexaoProfit):
    """Clica no botão custom-drawn Requisitar/Finalizar do TPanel esquerdo.

    O botão não tem hwnd: é desenhado no TPanel esquerdo, que só reage a
    WM_LBUTTONDOWN/UP via SendMessage (click_input não dispara o Finalizar).
    Coordenadas locais ao TPanel, então mover o painel não quebra.
    """
    painel = obter_painel(conn)
    if not painel.visivel:
        raise RuntimeError("Painel de Replay não está visível")

    left_panel = _painel_esquerdo(painel)
    w = left_panel.rect[2] - left_panel.rect[0]
    h = left_panel.rect[3] - left_panel.rect[1]
    # Botão ocupa a faixa ~60%-82% da altura do painel (y=55..75 num painel de 91px)
    _postar_clique(left_panel.hwnd, w // 2, h * 65 // 100)
    return painel


def _postar_clique(hwnd: int, x: int, y: int):
    # PostMessage, não SendMessage: o Finalizar abre um modal e SendMessage
    # ficaria bloqueado até alguém fechar a caixa.
    lparam = (y << 16) | x
    _PostMessage(hwnd, WM_LBUTTONDOWN, MK_LBUTTON, lparam)
    time.sleep(0.05)
    _PostMessage(hwnd, WM_LBUTTONUP, 0, lparam)


_GetWindow = ctypes.windll.user32.GetWindow
GW_OWNER = 4


def _dialogo_do_replay(conn: ConexaoProfit, form_hwnd: int) -> Optional[int]:
    """TProfitMessageBox visível cujo dono é o TReplayForm."""
    achado: List[int] = []

    def callback(hwnd, _):
        pid = ctypes.wintypes.DWORD()
        _GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if (pid.value == conn.pid and _get_class(hwnd) == "TProfitMessageBox"
                and _IsWindowVisible(hwnd) and _GetWindow(hwnd, GW_OWNER) == form_hwnd):
            achado.append(hwnd)
            return False
        return True

    _EnumWindows(_WNDENUMPROC(callback), 0)
    return achado[0] if achado else None


def _confirmar_parar_replay(conn: ConexaoProfit, form_hwnd: int, timeout: float = 5.0):
    """Responde 'Sim' a 'Parar o replay atual? Todos os dados serão perdidos.'

    Sim/Não são desenhados no pnlBackground (sem hwnd). Nunca esconder a caixa
    com ShowWindow: ela continua modal e trava o painel de Replay.
    """
    fim = time.time() + timeout
    dlg = None
    while time.time() < fim and not dlg:
        dlg = _dialogo_do_replay(conn, form_hwnd)
        if not dlg:
            time.sleep(0.2)
    if not dlg:
        raise RuntimeError("Confirmação de Finalizar não apareceu")

    fundo = None

    def callback(hwnd, _):
        nonlocal fundo
        if _get_class(hwnd) == "TGradientPanel" and _get_text(hwnd) == "pnlBackground":
            fundo = hwnd
            return False
        return True

    _EnumChildWindows(dlg, _WNDENUMPROC(callback), 0)
    if not fundo:
        raise RuntimeError("Caixa de confirmação com layout desconhecido")

    x0, y0, x1, y1 = _get_rect(fundo)
    # Botão 'Sim' em (231,108) num pnlBackground de 350x130
    _postar_clique(fundo, (x1 - x0) * 66 // 100, (y1 - y0) * 83 // 100)

    while time.time() < fim:
        if not _dialogo_do_replay(conn, form_hwnd):
            return
        time.sleep(0.2)
    raise RuntimeError("Caixa de confirmação não fechou após 'Sim'")


def _dados_carregados(conn: ConexaoProfit) -> bool:
    """Requisitar já foi clicado (dados prontos ou ainda carregando)."""
    progresso = ler_estado_replay(conn).progresso
    return progresso not in (None, SEM_DADOS)


def _exigir_pronto(conn: ConexaoProfit) -> EstadoReplay:
    estado = ler_estado_replay(conn)
    if estado.progresso in (None, SEM_DADOS):
        raise RuntimeError("Replay sem dados carregados: use Requisitar antes")
    if estado.progresso == CARREGANDO:
        raise RuntimeError("Replay ainda carregando dados: aguarde")
    return estado


def requisitar_replay(conn: Optional[ConexaoProfit] = None, timeout: float = 25.0) -> EstadoReplay:
    """Clica 'Requisitar' e espera até `timeout` s.

    O download do dia pode demorar mais que isso: aí devolve o estado
    "Carregando dados" e quem chamou acompanha com ler_estado_replay.
    """
    conn = conn or exigir_conexao()
    if _dados_carregados(conn):
        raise RuntimeError("Replay já tem dados carregados (botão está em Finalizar)")
    _clicar_botao_requisitar_finalizar(conn)
    fim = time.time() + timeout
    estado = ler_estado_replay(conn)
    while time.time() < fim:
        time.sleep(0.5)
        estado = ler_estado_replay(conn)
        if estado.progresso not in (SEM_DADOS, CARREGANDO):
            return estado
    if estado.progresso == SEM_DADOS:
        raise RuntimeError("Requisitar não começou a carregar os dados")
    return estado


AVISO_REQUISITAR = "possível requisitar o replay"


def fechar_aviso_requisitar(conn: ConexaoProfit) -> bool:
    """Fecha a caixa "Não foi possível requisitar o replay" (só tem OK). Outra caixa: não
    toca (regra 8)."""
    from .automacao import _caixas, _clicar_palavra_caixa
    from .ocr import ler_texto
    caixas = _caixas(conn)
    if len(caixas) != 1:
        return False
    if AVISO_REQUISITAR not in " ".join((ler_texto(caixas[0]) or "").lower().split()):
        return False
    _clicar_palavra_caixa(caixas[0], "OK")
    time.sleep(1.0)
    return not _caixas(conn)


def requisitar_insistindo(avisar=lambda texto: None, conn: Optional[ConexaoProfit] = None,
                          tentativas: int = 3, pausa: float = 15.0) -> EstadoReplay:
    """Requisitar, tentando de novo quando o Profit responde "Não foi possível requisitar
    o replay": a falha é passageira. Sem essa caixa, o erro sobe na hora."""
    conn = conn or exigir_conexao()
    for n in range(1, tentativas + 1):
        try:
            return requisitar_replay(conn)
        except RuntimeError:
            if not fechar_aviso_requisitar(conn):
                raise
            avisar(f"o Profit não conseguiu requisitar (tentativa {n} de {tentativas})")
        if n < tentativas:
            time.sleep(pausa)
    raise RuntimeError(f"O Profit não conseguiu requisitar o dia em {tentativas} tentativas")


def finalizar_replay(conn: Optional[ConexaoProfit] = None) -> EstadoReplay:
    """Clica 'Finalizar' e confirma 'Sim' na caixa 'Parar o replay atual?'.

    Descarrega só os dados do replay em memória; o painel volta ao Requisitar.
    """
    conn = conn or exigir_conexao()
    if not _dados_carregados(conn):
        raise RuntimeError("Replay sem dados carregados: nada a finalizar")
    painel = _clicar_botao_requisitar_finalizar(conn)
    _confirmar_parar_replay(conn, painel.hwnd)
    time.sleep(1.0)
    return ler_estado_replay(conn)


def _alternar_play(conn: ConexaoProfit, executar: bool) -> EstadoReplay:
    """O botão play alterna play/pausa: só clica se o estado for o oposto."""
    estado = _exigir_pronto(conn)
    if estado.em_execucao == executar:
        return estado
    botao = _encontrar_botao(conn, "play")
    if not ctypes.windll.user32.IsWindowEnabled(botao.hwnd):
        raise RuntimeError(
            f"Botão play/pausa desabilitado pelo Profit ({estado.progresso}, "
            f"{estado.horario}): não dá para {'iniciar' if executar else 'pausar'}")
    _clicar_controle(botao)
    for _ in range(6):  # só vale se o estado mudou mesmo
        time.sleep(0.5)
        depois = ler_estado_replay(conn)
        if depois.em_execucao == executar:
            return depois
    raise RuntimeError(
        f"Cliquei em play/pausa mas o estado não mudou ({depois.progresso})")


def replay_play(conn: Optional[ConexaoProfit] = None) -> EstadoReplay:
    """Inicia/retoma o Replay (não faz nada se já estiver executando)."""
    return _alternar_play(conn or exigir_conexao(), True)


def replay_pause(conn: Optional[ConexaoProfit] = None) -> EstadoReplay:
    """Pausa o Replay (não faz nada se já estiver pausado)."""
    return _alternar_play(conn or exigir_conexao(), False)


def replay_stop(conn: Optional[ConexaoProfit] = None) -> EstadoReplay:
    """Para o Replay mantendo os dados: o painel não tem botão de stop, então pausa.

    Para descarregar os dados use finalizar_replay.
    """
    return replay_pause(conn)


def ler_estado_replay(conn: Optional[ConexaoProfit] = None,
                      com_ocr: bool = False) -> EstadoReplay:
    """Lê o estado atual do Replay.

    Status (Executando/Pausado/Pronto) e velocidade vêm de um TPanel legível;
    ativo de um TGradientPanel. Horário por modelos de dígitos (rápido). A data
    é desenhada à mão: só com com_ocr=True (OCR local, ~1 s).
    """
    conn = conn or exigir_conexao()
    painel = obter_painel(conn)

    if not painel.visivel:
        return EstadoReplay(
            painel_aberto=False,
            em_execucao=False,
            velocidade=None,
            data_selecionada=None,
            ativo=None,
            progresso=None,
        )

    status_text = None
    ativo_text = None
    for c in painel.controles:
        if not c.visivel:
            continue
        txt = c.titulo.strip()
        if not txt:
            continue
        if c.classe == "TPanel" and txt in (
            "Executando (1x)", "Pausado (1x)", "Pronto",
        ) or (c.classe == "TPanel" and (
            txt.startswith("Executando") or txt.startswith("Pausado"))):
            status_text = txt
        if c.classe == "TGradientPanel" and txt not in ("Replay", "Replay "):
            ativo_text = txt

    if not status_text and any(c.visivel and c.classe == "TProgressBar"
                               for c in painel.controles):
        status_text = CARREGANDO
    em_exec = status_text is not None and status_text.startswith("Executando")
    vel = _RE_VELOCIDADE.search(status_text or "")

    return EstadoReplay(
        painel_aberto=True,
        em_execucao=em_exec,
        velocidade=f"{vel.group(1)}x" if vel else None,
        data_selecionada=_ler_data(painel) if com_ocr else None,
        ativo=ativo_text,
        progresso=status_text or SEM_DADOS,
        horario=_ler_relogio(painel) if status_text not in (None, CARREGANDO) else None,
        play_habilitado=_play_habilitado(painel),
    )


def _play_habilitado(painel: "PainelReplay") -> Optional[bool]:
    botao = _identificar_botoes_transporte(painel.controles).get("play")
    return bool(ctypes.windll.user32.IsWindowEnabled(botao.hwnd)) if botao else None


SEM_DADOS = "Sem dados carregados (Requisitar)"
CARREGANDO = "Carregando dados"

# Relógio do replay ("08:55:00", negrito 6x8 px): o OCR do Windows não lê, então
# os dígitos são comparados com modelos coletados do próprio Profit (limiar 128).
_MODELOS_RELOGIO = {
    "0": ".###..##.##.##..####..####..####..####.##..###..",
    "1": "..##..####....##....##....##....##....##..#####.",
    "2": "#####.#..##....##....##...###..###..###...######",
    "3": "#####.#..##....##..###.....##.....###..##.####..",
    "4": "..###...###..####.##.##.#..##.######...##....##.",
    "5": "#####.##....##....#####....##.....###..##.####..",
    "6": ".####.##....##....#####.##..####..####.##..####.",
    "7": "######...##....##...##....##...##....##...##....",
    "8": ".####.##.#####..#.#####.#####.#...####..#######.",
    "9": ".###..##.##.#...#.##..########...##....##.####..",
}
_PASSOS_RELOGIO = (0, 7, 17, 24, 34, 41)  # x de cada dígito a partir do 1º pixel aceso


def _digito(celula: str) -> Optional[str]:
    melhor, dist = None, 99
    for d, modelo in _MODELOS_RELOGIO.items():
        n = sum(a != b for a, b in zip(celula, modelo))
        if n < dist:
            melhor, dist = d, n
    return melhor if dist <= 4 else None


def _ler_relogio(painel: PainelReplay) -> Optional[str]:
    """Horário atual do replay ("HH:MM:SS") ou None (sem dados / não reconhecido)."""
    import io

    from PIL import Image

    from .captura import capturar_janela

    direito = next((c for c in painel.controles if c.visivel and c.classe == "TPanel"
                    and 200 < c.rect[2] - c.rect[0] < 240
                    and 80 < c.rect[3] - c.rect[1] < 100), None)
    if not direito:
        return None
    png = capturar_janela(direito.hwnd)
    if not png:
        return None
    img = Image.open(io.BytesIO(png)).convert("L")
    px = img.load()
    # Só a metade esquerda do topo: a direita tem o "23:59" (fim do pregão)
    acesos = [(x, y) for x in range(img.width // 2) for y in range(min(26, img.height))
              if px[x, y] > 128]
    if not acesos:
        return None  # sem dados o relógio fica apagado
    x0 = min(x for x, _ in acesos)
    y0 = min(y for _, y in acesos)
    if x0 + _PASSOS_RELOGIO[-1] + 6 > img.width or y0 + 8 > img.height:
        return None
    digitos = []
    for passo in _PASSOS_RELOGIO:
        cel = "".join("#" if px[x0 + passo + dx, y0 + dy] > 128 else "."
                      for dy in range(8) for dx in range(6))
        d = _digito(cel)
        if d is None:
            return None
        digitos.append(d)
    h = "".join(digitos)
    return f"{h[0:2]}:{h[2:4]}:{h[4:6]}"
_RE_VELOCIDADE = re.compile(r"\((\d+(?:[.,]\d+)?)x\)")
_RE_DATA = re.compile(r"\d{2}/\d{2}/\d{4}")


def _ocr_achados(hwnd: int, regex: re.Pattern) -> List[str]:
    # O OCR erra em algumas escalas ("28/11" vira "a,t11" na 3x): tenta outras.
    from .ocr import ler_texto
    for escala in (4, 2, 3):
        achados = regex.findall(ler_texto(hwnd, escala=escala) or "")
        if achados:
            return achados
    return []


def _data_valida(d: str) -> bool:
    try:
        _para_date(d)
        return True
    except ValueError:
        return False


def _ler_data(painel: PainelReplay) -> Optional[str]:
    for c in painel.controles:
        if c.visivel and c.funcao == "data":
            datas = [d for d in _ocr_achados(c.hwnd, _RE_DATA) if _data_valida(d)]
            return datas[0] if datas else None
    return None


def _velocidade_atual(conn: ConexaoProfit) -> Optional[float]:
    v = ler_estado_replay(conn).velocidade
    return float(v[:-1].replace(",", ".")) if v else None


def definir_data(data: str, conn: Optional[ConexaoProfit] = None) -> str:
    """Define a data do Replay no TProfitCalendar e confere por OCR.

    Só com o replay sem dados (com dados o calendário fica travado).

    Args:
        data: Data no formato dd/mm/yyyy (ex: '09/12/2026').
    """
    if not _RE_DATA.fullmatch(data) or not _data_valida(data):
        raise RuntimeError(f"Data inválida '{data}': use dd/mm/aaaa")
    conn = conn or exigir_conexao()
    painel = obter_painel(conn)
    if not painel.visivel:
        raise RuntimeError("Painel de Replay não está visível")
    if _dados_carregados(conn):
        raise RuntimeError("Replay com dados carregados: finalize antes de trocar a data")
    cal = next((c for c in painel.controles if c.visivel and c.funcao == "data"), None)
    if not cal:
        raise RuntimeError("Campo de data não encontrado no painel de Replay")
    esquerdo = _painel_esquerdo(painel)

    alvo = _para_date(data)
    if alvo > date.today():
        raise RuntimeError(f"Data {data} é futura: o Profit não aceita")

    # Seletor segmentado: digitação é ignorada e clique por mensagem não troca de
    # segmento. ↑/↓ no segmento do dia andam um dia e viram mês/ano sozinhos.
    lida = None
    for _rodada in range(2):
        lida = _ler_data_limpa(conn, esquerdo)
        if not lida:
            raise RuntimeError("Não consegui ler a data atual do calendário")
        dias = (alvo - _para_date(lida)).days
        if not dias:
            return lida
        if abs(dias) > MAX_DIAS_DATA:
            raise RuntimeError(
                f"Data a {abs(dias)} dias da atual ({lida}); limite {MAX_DIAS_DATA}")
        _postar_clique(cal.hwnd, 8, (cal.rect[3] - cal.rect[1]) // 2)  # ativa o calendário
        time.sleep(0.3)
        for _ in range(3):
            _postar_tecla(cal.hwnd, VK_LEFT)  # garante o segmento do dia
        vk = VK_UP if dias > 0 else VK_DOWN
        for _ in range(abs(dias)):
            _postar_tecla(cal.hwnd, vk)
        time.sleep(0.3)

    lida = _ler_data_limpa(conn, esquerdo)
    if lida != data:
        raise RuntimeError(f"Data não confirmou: pedida {data}, painel mostra {lida}")
    return lida


MAX_DIAS_DATA = 1500  # ~0,1 s por tecla (quatro anos ≈ 2,5 min)

_RE_TICKER = re.compile(r"[A-Z]{3,7}\d{0,2}|[A-Z]{3,6}\$N?")
_LETRAS_MES = "FGHJKMNQUVXZ"  # janeiro a dezembro
_INDICE, _DOLAR = ("WIN", "IND"), ("WDO", "DOL")
RAIZES = _INDICE + _DOLAR     # futuros com contrato calculado pela data
_RE_CONTRATO = re.compile(rf"({'|'.join(RAIZES)})[{_LETRAS_MES}]\d{{2}}")


def vencimento_indice(ano: int, mes: int) -> date:
    """Vencimento do WIN/IND: quarta-feira mais próxima do dia 15 do mês par
    (feriado que mude o dia não é considerado)."""
    base = date(ano, mes, 15)
    delta = 2 - base.weekday()
    if delta > 3:
        delta -= 7
    elif delta < -3:
        delta += 7
    return base + timedelta(days=delta)


def raiz_do_contrato(ativo: str) -> Optional[str]:
    """'WINZ26' → 'WIN'; None se não for um contrato calculado pela data."""
    m = _RE_CONTRATO.fullmatch(ativo)
    return m.group(1) if m else None


def contrato_da_data(raiz: str, data: str) -> str:
    """Contrato negociado na data (dd/mm/aaaa).

    WIN/IND: meses pares; no dia do vencimento ainda é o que vence (12/12/2025 → WINZ25).
    WDO/DOL: todo mês; vence no 1º dia útil e negocia até o último dia útil do mês anterior,
    então o mês inteiro é do contrato do mês seguinte (12/12/2025 → WDOF26).
    """
    d = _para_date(data)
    ano, mes = d.year, d.month
    if raiz in _DOLAR:
        ano, mes = (ano + 1, 1) if mes == 12 else (ano, mes + 1)
    elif raiz in _INDICE:
        while mes % 2 or d > vencimento_indice(ano, mes):
            ano, mes = (ano + 1, 1) if mes == 12 else (ano, mes + 1)
    else:
        raise RuntimeError(f"Não sei o contrato de '{raiz}': use {', '.join(RAIZES)} ou o ativo")
    return f"{raiz}{_LETRAS_MES[mes - 1]}{ano % 100:02d}"


def ultimo_dia(raiz: str, contrato: str) -> date:
    """Último dia de negociação do contrato (sem considerar feriados)."""
    mes = _LETRAS_MES.index(contrato[len(raiz)]) + 1
    ano = 2000 + int(contrato[-2:])
    if raiz in _INDICE:
        return vencimento_indice(ano, mes)
    d = date(ano, mes, 1) - timedelta(days=1)  # dólar: último dia útil do mês anterior
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d


def ativo_do_dia(pedido: str, data: str, hoje: Optional[date] = None) -> str:
    """Ativo do Replay no dia: raiz ("WDO") ou "auto" (= WIN) viram o contrato da data.

    Contrato já vencido vira a série contínua (WINFUT...): o Replay toca os negócios dele, mas
    o servidor não manda à automação a série de candles de contrato vencido ("os dados da
    série não foram recebidos do servidor"). Visto em 17/12/2026 até com o WINQ26.
    """
    p = pedido.strip().upper()
    p = "WIN" if p == "AUTO" else p
    if p not in RAIZES:
        return p
    contrato = contrato_da_data(p, data)
    if ultimo_dia(p, contrato) < (hoje or date.today()):
        return f"{p}FUT"
    return contrato


def definir_ativo(ativo: str, conn: Optional[ConexaoProfit] = None) -> str:
    """Troca o ativo do painel de Replay (só sem dados carregados) e confere por OCR.

    Clicar no TAssetEdit abre a busca (TNewTickerForm); quem recebe as letras é o
    TTransparentEdit dela, e não o campo. Tudo por mensagem, sem mouse nem teclado reais.
    """
    from .ocr import ler_texto

    ativo = ativo.strip().upper()
    if not _RE_TICKER.fullmatch(ativo):
        raise RuntimeError(f"Ativo inválido '{ativo}'")
    conn = conn or exigir_conexao()
    painel = obter_painel(conn)
    if not painel.visivel:
        raise RuntimeError("Painel de Replay não está visível")
    if _dados_carregados(conn):
        raise RuntimeError("Replay com dados carregados: finalize antes de trocar o ativo")
    campo = next((c for c in painel.controles if c.visivel and c.funcao == "ativo"), None)
    if not campo:
        raise RuntimeError("Campo de ativo não encontrado no painel de Replay")

    def atual() -> List[str]:
        # o OCR lê o U de WINFUT como "IJ" e às vezes não lê nada numa escala
        achados: List[str] = []
        for escala in (3, 4, 2):
            texto = " ".join((ler_texto(painel.hwnd, escala) or "").split()).replace("IJ", "U")
            achados += _RE_TICKER.findall(texto)
            if ativo in achados:
                break
        return achados

    if ativo in atual():
        return ativo
    _postar_clique(campo.hwnd, 30, (campo.rect[3] - campo.rect[1]) // 2)
    busca = None
    for _ in range(10):
        time.sleep(0.3)
        busca = _foco(conn)
        if busca and _get_class(busca) == "TTransparentEdit":
            break
    else:
        raise RuntimeError("A busca de ativo não abriu no painel de Replay")
    _postar_tecla(busca, VK_END)
    for _ in range(10):
        _postar_tecla(busca, VK_BACK)
    for letra in ativo:
        _PostMessage(busca, WM_CHAR, ord(letra), 1)
        time.sleep(0.09)
    time.sleep(0.8)
    _postar_tecla(busca, VK_RETURN)
    time.sleep(1.5)
    vistos = atual()
    if ativo not in vistos:
        raise RuntimeError(f"Ativo não confirmou: pedido {ativo}, painel mostra {vistos}")
    return ativo


def _para_date(d: str) -> date:
    dia, mes, ano = (int(p) for p in d.split("/"))
    return date(ano, mes, dia)


VK_LEFT = 0x25
VK_UP = 0x26
VK_DOWN = 0x28
WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101


VK_BACK, VK_RETURN, VK_END, WM_CHAR = 0x08, 0x0D, 0x23, 0x0102


class _GUITHREADINFO(ctypes.Structure):
    _fields_ = ([("cbSize", ctypes.wintypes.DWORD), ("flags", ctypes.wintypes.DWORD)]
                + [(n, ctypes.wintypes.HWND) for n in (
                    "hwndActive", "hwndFocus", "hwndCapture", "hwndMenuOwner",
                    "hwndMoveSize", "hwndCaret")]
                + [("rcCaret", ctypes.wintypes.RECT)])


def _foco(conn: ConexaoProfit) -> Optional[int]:
    """Controle do Profit que está com o foco do teclado."""
    info = _GUITHREADINFO()
    info.cbSize = ctypes.sizeof(info)
    thread = _GetWindowThreadProcessId(conn.hwnd_principal, None)
    ctypes.windll.user32.GetGUIThreadInfo(thread, ctypes.byref(info))
    return info.hwndFocus


def _postar_tecla(hwnd: int, vk: int):
    _PostMessage(hwnd, WM_KEYDOWN, vk, 1)
    time.sleep(0.03)
    _PostMessage(hwnd, WM_KEYUP, vk, 0xC0000001)
    time.sleep(0.08)


def _painel_esquerdo(painel: PainelReplay) -> ControleReplay:
    for c in painel.controles:
        w = c.rect[2] - c.rect[0]
        h = c.rect[3] - c.rect[1]
        if c.funcao == "painel" and c.visivel and 100 < w < 200 and 50 < h < 120:
            return c
    raise RuntimeError("TPanel esquerdo não encontrado")


def _ler_data_limpa(conn: ConexaoProfit, esquerdo: ControleReplay) -> Optional[str]:
    # Segmento selecionado fica destacado e o OCR erra ("09" vira "91"):
    # clicar no rótulo "Ativo" (área vazia do painel) tira a seleção antes de ler.
    _postar_clique(esquerdo.hwnd, 20, 8)
    time.sleep(0.4)
    return _ler_data(obter_painel(conn))


def mudar_velocidade(direcao: int, conn: Optional[ConexaoProfit] = None) -> Optional[float]:
    """Um clique em ⏩ (direcao > 0) ou ⏪ (direcao < 0). Devolve a nova velocidade."""
    conn = conn or exigir_conexao()
    _exigir_pronto(conn)
    _clicar_controle(_encontrar_botao(conn, "mais_rapido" if direcao > 0 else "mais_lento"))
    time.sleep(0.8)
    return _velocidade_atual(conn)


def definir_velocidade(alvo: float, conn: Optional[ConexaoProfit] = None,
                       max_cliques: int = 40) -> float:
    """Clica ⏩/⏪ até o multiplicador do status chegar o mais perto possível do alvo.

    O TNelogicaSlider NÃO é a velocidade: é a barra de tempo do pregão.
    A velocidade só aparece no status depois do Play ("Executando (2x)").
    """
    conn = conn or exigir_conexao()
    atual = _velocidade_atual(conn)
    if atual is None:
        raise RuntimeError("Velocidade não aparece no status: dê Play no Replay antes")

    for _ in range(max_cliques):
        if abs(atual - alvo) < 1e-9:
            return atual
        direcao = 1 if alvo > atual else -1
        nova = mudar_velocidade(direcao, conn)
        if nova is None or nova == atual:
            return atual  # chegou no limite do Profit
        if (nova - alvo) * direcao > 0:
            # passou do alvo: fica com o mais próximo dos dois
            if abs(nova - alvo) > abs(atual - alvo):
                return mudar_velocidade(-direcao, conn) or nova
            return nova
        atual = nova
    return atual
