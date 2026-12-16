"""Captura de screenshot da janela do Profit Pro via Win32 PrintWindow.

Uso interno (OCR e leitura de cores): a imagem sai crua, com a conta à vista.
Para gravar ou devolver um screenshot use `privacidade.screenshot_seguro`.
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes
import io
import logging
from pathlib import Path
from typing import Optional

log = logging.getLogger("profit_mcp.captura")

try:
    from PIL import Image
    _PIL_OK = True
except ImportError:
    _PIL_OK = False


def capturar_janela(hwnd: int) -> Optional[bytes]:
    """Captura a janela pelo hwnd usando PrintWindow. Retorna PNG em bytes (cru)."""
    user32 = ctypes.windll.user32
    gdi32 = ctypes.windll.gdi32

    rect = ctypes.wintypes.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(rect))
    w = rect.right - rect.left
    h = rect.bottom - rect.top
    if w <= 0 or h <= 0:
        log.warning("Janela %d tem dimensões inválidas: %dx%d", hwnd, w, h)
        return None

    hdc_window = user32.GetDC(hwnd)
    hdc_mem = gdi32.CreateCompatibleDC(hdc_window)
    hbmp = gdi32.CreateCompatibleBitmap(hdc_window, w, h)
    old = gdi32.SelectObject(hdc_mem, hbmp)

    PW_RENDERFULLCONTENT = 0x00000002
    result = user32.PrintWindow(hwnd, hdc_mem, PW_RENDERFULLCONTENT)
    if not result:
        user32.PrintWindow(hwnd, hdc_mem, 0)

    gdi32.SelectObject(hdc_mem, old)

    if _PIL_OK:
        bmi = ctypes.create_string_buffer(40)
        ctypes.memmove(bmi, ctypes.c_uint32(40).value.to_bytes(4, 'little'), 4)
        ctypes.memmove(ctypes.addressof(bmi) + 4, ctypes.c_int32(w).value.to_bytes(4, 'little', signed=True), 4)
        ctypes.memmove(ctypes.addressof(bmi) + 8, ctypes.c_int32(-h).value.to_bytes(4, 'little', signed=True), 4)
        ctypes.memmove(ctypes.addressof(bmi) + 12, ctypes.c_uint16(1).value.to_bytes(2, 'little'), 2)
        ctypes.memmove(ctypes.addressof(bmi) + 14, ctypes.c_uint16(32).value.to_bytes(2, 'little'), 2)

        pixels = ctypes.create_string_buffer(w * h * 4)
        gdi32.GetDIBits(hdc_mem, hbmp, 0, h, pixels, bmi, 0)

        img = Image.frombuffer("RGBA", (w, h), pixels.raw, "raw", "BGRA", 0, 1)
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        png_bytes = buf.getvalue()
    else:
        png_bytes = None

    gdi32.DeleteObject(hbmp)
    gdi32.DeleteDC(hdc_mem)
    user32.ReleaseDC(hwnd, hdc_window)

    return png_bytes


def capturar_profit(caminho: Optional[Path] = None) -> Optional[bytes]:
    """Janela principal do Profit conectado, com conta e titular tapados."""
    from .conector import exigir_conexao
    from .privacidade import screenshot_seguro
    return screenshot_seguro(exigir_conexao().hwnd_principal, caminho)
