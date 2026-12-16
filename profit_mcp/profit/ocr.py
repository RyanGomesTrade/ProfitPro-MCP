"""OCR local do Windows (Windows.Media.Ocr) para controles desenhados à mão.

Sem rede: usa o motor de OCR do próprio Windows via PowerShell (ocr.ps1).
"""
from __future__ import annotations

import io
import os
import subprocess
import tempfile
from pathlib import Path
from dataclasses import dataclass
from typing import List, Optional

_PS1 = Path(__file__).with_name("ocr.ps1")


@dataclass
class Palavra:
    linha: int   # índice da linha OCR
    x: int       # em pixels da janela (já divididos pela escala)
    y: int
    w: int
    h: int
    texto: str

    @property
    def cx(self) -> int:
        return self.x + self.w // 2

    @property
    def cy(self) -> int:
        return self.y + self.h // 2


def _rodar_ocr(hwnd: int, escala: int, palavras: bool) -> Optional[str]:
    from PIL import Image

    from .captura import capturar_janela

    png = capturar_janela(hwnd)
    if not png:
        return None
    return _ocr_imagem(Image.open(io.BytesIO(png)).convert("RGB"), escala, palavras)


def _ocr_imagem(img, escala: int, palavras: bool) -> Optional[str]:
    from PIL import Image

    img = img.resize((img.width * escala, img.height * escala), Image.LANCZOS)

    fd, caminho = tempfile.mkstemp(suffix=".png")
    os.close(fd)
    try:
        img.save(caminho)
        cmd = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
               "-File", str(_PS1), caminho]
        if palavras:
            cmd.append("-Palavras")
        r = subprocess.run(
            cmd, capture_output=True, encoding="utf-8", errors="replace", timeout=30,
            creationflags=subprocess.CREATE_NO_WINDOW)
    finally:
        os.remove(caminho)
    texto = r.stdout.strip()
    return texto if r.returncode == 0 and texto else None


def ler_palavras(hwnd: int, escala: int = 2) -> List[Palavra]:
    """Palavras visíveis com posição (pixels da janela). Mesmo cuidado de ler_texto:
    quem chama filtra o que pode sair (conta nunca)."""
    return _separar_palavras(_rodar_ocr(hwnd, escala, palavras=True), escala)


def ler_palavras_imagem(img, escala: int = 2) -> Optional[List[Palavra]]:
    """Como ler_palavras, para uma imagem PIL. None = o OCR não leu nada."""
    saida = _ocr_imagem(img, escala, palavras=True)
    return None if saida is None else _separar_palavras(saida, escala)


def _separar_palavras(saida: Optional[str], escala: int) -> List[Palavra]:
    res: List[Palavra] = []
    for ln in (saida or "").splitlines():
        partes = ln.split("\t", 5)
        if len(partes) != 6:
            continue
        i, x, y, w, h, t = partes
        res.append(Palavra(int(i), int(x) // escala, int(y) // escala,
                           max(1, int(w) // escala), max(1, int(h) // escala), t))
    return res


def ler_texto(hwnd: int, escala: int = 3) -> Optional[str]:
    """Texto visível de uma janela.

    Devolve None se não conseguir capturar ou reconhecer. Quem chama decide o
    que pode sair daqui: texto de conta nunca deve ir para log/retorno.
    Não lê texto em negrito pequeno (ex.: relógio do Replay).
    """
    return _rodar_ocr(hwnd, escala, palavras=False)
