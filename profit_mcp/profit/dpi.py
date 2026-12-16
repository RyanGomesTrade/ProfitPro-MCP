"""Escala do Windows (125%, 150%...).

O Profit 5.0.4.44 não trata DPI ("unaware"): desenha sempre em 100% e o Windows estica a
imagem. Com o nosso processo também em "unaware", GetWindowRect, PrintWindow e PostMessage
usam as mesmas coordenadas do Profit e as medidas do código valem em qualquer escala.

Sobra o clique com o mouse de verdade, que precisa da coordenada física. Ler retângulo do UI
Automation para clicar ou comparar também é dentro de `fisico()`: ele responde no modo da
thread, e misturar os dois modos só aparece fora de 100% (visto em 125%).
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes
import time
from contextlib import contextmanager
from typing import Optional, Tuple

_user32 = ctypes.windll.user32
_UNAWARE, _POR_MONITOR, _POR_MONITOR_V2 = (ctypes.c_void_p(n) for n in (-1, -3, -4))
_TEM_CONTEXTO = hasattr(_user32, "SetThreadDpiAwarenessContext")  # Windows 10 1607+
if _TEM_CONTEXTO:
    _user32.SetThreadDpiAwarenessContext.restype = ctypes.c_void_p
    _user32.GetThreadDpiAwarenessContext.restype = ctypes.c_void_p
    _user32.GetWindowDpiAwarenessContext.restype = ctypes.c_void_p
_user32.MonitorFromWindow.restype = ctypes.c_void_p


def fixar_processo():
    """Põe o processo em "unaware". Precisa rodar antes de importar o pywinauto, que troca
    para "per-monitor" ao carregar; depois da primeira escolha o Windows não deixa mudar."""
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(0)
    except (AttributeError, OSError):
        pass


def _nivel(contexto) -> int:
    """0 = unaware, 1 = system, 2 = per-monitor."""
    return _user32.GetAwarenessFromDpiAwarenessContext(ctypes.c_void_p(contexto))


def nivel_atual() -> int:
    return _nivel(_user32.GetThreadDpiAwarenessContext()) if _TEM_CONTEXTO else 0


def nivel_janela(hwnd: int) -> int:
    return _nivel(_user32.GetWindowDpiAwarenessContext(hwnd)) if _TEM_CONTEXTO else 0


@contextmanager
def fisico():
    """Coordenadas reais da tela nesta thread, dentro do bloco."""
    if not _TEM_CONTEXTO:
        yield
        return
    antes = (_user32.SetThreadDpiAwarenessContext(_POR_MONITOR_V2)
             or _user32.SetThreadDpiAwarenessContext(_POR_MONITOR))
    try:
        yield
    finally:
        _user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(antes))


def retangulo(hwnd: int) -> Tuple[int, int, int, int]:
    r = ctypes.wintypes.RECT()
    _user32.GetWindowRect(hwnd, ctypes.byref(r))
    return r.left, r.top, r.right, r.bottom


def escala(hwnd: int) -> int:
    """Escala do monitor onde a janela está, em %. (GetDpiForWindow não serve: para uma
    janela "unaware" responde sempre 96.)"""
    x, y = ctypes.c_uint(), ctypes.c_uint()
    with fisico():
        monitor = ctypes.c_void_p(_user32.MonitorFromWindow(hwnd, 2))
        try:
            erro = ctypes.windll.shcore.GetDpiForMonitor(
                monitor, 0, ctypes.byref(x), ctypes.byref(y))
        except (AttributeError, OSError):
            return 100
    return round(x.value * 100 / 96) if not erro and x.value else 100


def _nome_no_ponto(x: int, y: int) -> str:
    from pywinauto.uia_element_info import UIAElementInfo
    try:
        return UIAElementInfo.from_point(x, y).name or ""
    except Exception:
        return ""


def clicar_real(x: int, y: int, pid: int, trazer: Optional[int] = None, *, esperado: str):
    """Clique com o mouse de verdade no ponto físico (x, y), só se ele cair no processo `pid`
    e em cima do controle chamado `esperado`: um erro de coordenada não pode virar clique em
    outro botão do Profit (regra 4).

    Com outra janela por cima, o clique iria para ela: traz `trazer` para a frente e, se
    não adiantar, recusa.
    """
    with fisico():
        def no_alvo() -> bool:
            h = _user32.WindowFromPoint(ctypes.wintypes.POINT(x, y))
            dono = ctypes.wintypes.DWORD()
            _user32.GetWindowThreadProcessId(h, ctypes.byref(dono))
            return bool(h) and dono.value == pid

        if not no_alvo() and trazer:
            _user32.SetForegroundWindow(trazer)
            time.sleep(0.4)
        if not no_alvo():
            raise RuntimeError("Há outra janela por cima do Profit: deixe o Profit à vista e "
                               "tente de novo")
        nome = _nome_no_ponto(x, y)
        if nome != esperado:
            raise RuntimeError(f"O ponto calculado não está sobre '{esperado}': não cliquei")
        _user32.SetCursorPos(x, y)
        time.sleep(0.05)
        _user32.mouse_event(0x0002, 0, 0, 0, 0)  # LEFTDOWN
        time.sleep(0.05)
        _user32.mouse_event(0x0004, 0, 0, 0, 0)  # LEFTUP
