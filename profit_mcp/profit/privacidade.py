"""Screenshot sem conta nem titular (regra 6).

Tapa de preto, antes de gravar ou devolver a imagem:
  - todo TAccComboBox (seletor de conta);
  - a coluna Conta das grades da Automação (a grade inteira se o cabeçalho não for lido);
  - o que o OCR achar: números longos, pedaços do número e o nome do titular lidos nos
    seletores (o gráfico também escreve a conta) e tudo ao lado/abaixo de Conta, Titular...
O OCR de uma passada só deixa escapar texto: lê em duas escalas e repete até nada mais
aparecer. Se ele falhar ou a imagem não ficar limpa, não há screenshot.
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes
import io
import re
from pathlib import Path
from typing import Iterable, List, Optional, Set, Tuple

from .ocr import Palavra, ler_palavras_imagem, ler_texto

Rect = Tuple[int, int, int, int]

# 5+ dígitos, com ou sem - . / no meio (preço "171.407,50" e data têm grupos menores)
_NUMERO_LONGO = re.compile(r"\d{5,}|\d{3,}-\w{1,2}$")
_ROTULOS = {"conta", "contas", "subconta", "subcontas", "titular", "cliente", "cpf", "usuário",
            "usuario"}
_PARECIDOS = str.maketrans("OoQDIl|iSsBZz", "0000111155822")
_MAX_PASSADAS = 5
_user32 = ctypes.windll.user32


def _rect(h: int) -> Rect:
    r = ctypes.wintypes.RECT()
    _user32.GetWindowRect(h, ctypes.byref(r))
    return r.left, r.top, r.right, r.bottom


def _classe(h: int) -> str:
    buf = ctypes.create_unicode_buffer(128)
    _user32.GetClassNameW(h, buf, 128)
    return buf.value


def _descendentes(h: int) -> List[int]:
    res: List[int] = []
    proc = ctypes.WINFUNCTYPE(ctypes.wintypes.BOOL, ctypes.wintypes.HWND, ctypes.wintypes.LPARAM)
    _user32.EnumChildWindows(h, proc(lambda f, _: res.append(f) or True), 0)
    return res


def _em_automacao(h: int) -> bool:
    while h:
        if _classe(h) in ("TAutomationList", "TAutomationTable", "TStrategyStoreForm"):
            return True
        h = _user32.GetParent(h)
    return False


def pedacos(texto: str, n: int = 4) -> Set[str]:
    """Todos os trechos de n dígitos seguidos do texto (para achar a conta cortada)."""
    d = re.sub(r"\D", "", texto)
    return {d[i:i + n] for i in range(len(d) - n + 1)}


def parece_conta(texto: str, segredos: Iterable[str] = ()) -> bool:
    t = texto.strip(":;,()[]")
    if sum(c.isdigit() for c in t) >= 3:  # OCR troca 0/O, 1/l, 5/S...
        t = t.translate(_PARECIDOS)
    if _NUMERO_LONGO.search(t):
        return True
    so_digitos = re.sub(r"\D", "", t)
    return any(s in so_digitos for s in segredos)


def nomes_do_titular(texto: str) -> Set[str]:
    """Palavras depois do " - " do seletor ("<carteira> - <titular>")."""
    res: Set[str] = set()
    for linha in texto.splitlines():
        partes = re.split(r"\s+[-–—]\s*|\s*[-–—]\s+", linha, maxsplit=1)
        if len(partes) == 2:
            res |= {w.lower() for w in re.findall(r"[^\W\d_]{3,}", partes[1])}
    return res - {"simulador", "simulado", "replay", "conta"}


def areas_por_texto(palavras: List[Palavra], largura: int, altura: int,
                    segredos: Iterable[str] = (), nomes: Iterable[str] = ()) -> List[Rect]:
    """Áreas a tapar segundo o OCR da imagem."""
    areas: List[Rect] = []
    for p in palavras:
        limpo = p.texto.strip(":;.,()[]").lower()
        if parece_conta(p.texto, segredos) or any(
                w in nomes for w in re.findall(r"[^\W\d_]{3,}", p.texto.lower())):
            areas.append((p.x - 40, p.y - 4, p.x + p.w + 40, p.y + p.h + 4))
        if limpo in _ROTULOS:
            areas.append((p.x - 4, p.y - 4, p.x + p.w + 320, p.y + p.h + 4))    # ao lado
            areas.append((p.x - 60, p.y, p.x + p.w + 60, altura))               # coluna
    return [(max(0, a), max(0, b), min(largura, c), min(altura, d)) for a, b, c, d in areas]


def areas_por_controle(hwnd: int) -> List[Rect]:
    """Áreas (relativas à janela) dos controles que sempre mostram a conta."""
    x0, y0, _, _ = _rect(hwnd)
    areas: List[Rect] = []
    for h in [hwnd] + _descendentes(hwnd):
        if not _user32.IsWindowVisible(h):
            continue
        cls = _classe(h)
        l, t, r, b = _rect(h)
        if cls == "TAccComboBox":
            areas.append((l - x0, t - y0, r - x0, b - y0))
        elif cls == "TGridView" and _em_automacao(h):
            col = _coluna_conta(h)
            if col:
                l, r = l + col[0], min(r, l + col[1])
            areas.append((l - x0, t - y0, r - x0, b - y0))
    return areas


def _coluna_conta(grade: int) -> Optional[Tuple[int, int]]:
    from .automacao import _colunas
    from .ocr import ler_palavras
    try:
        ini, fim = _colunas(ler_palavras(grade, 2))["Conta"]
        return max(0, ini - 15), fim + 15
    except Exception:
        return None


def _segredos(hwnd: int) -> Tuple[Set[str], Set[str]]:
    """(pedaços dos números, nomes do titular) dos seletores visíveis. Só para comparar:
    nunca sai daqui."""
    numeros: Set[str] = set()
    nomes: Set[str] = set()
    raiz = _user32.GetAncestor(hwnd, 2)  # GA_ROOT: o seletor pode estar fora da janela pedida
    for h in _descendentes(raiz or hwnd):
        if _classe(h) == "TAccComboBox" and _user32.IsWindowVisible(h):
            texto = ler_texto(h) or ""
            numeros |= pedacos(texto)
            nomes |= nomes_do_titular(texto)
    return numeros, nomes


def tapar(img, areas: List[Rect]):
    from PIL import ImageDraw
    d = ImageDraw.Draw(img)
    for a, b, c, e in areas:
        if c > a and e > b:
            d.rectangle((a, b, c, e), fill=(0, 0, 0))
    return img


def screenshot_seguro(hwnd: int, caminho: Optional[Path] = None) -> bytes:
    """Captura a janela já sem conta/titular. Erro se não der para conferir o texto."""
    from PIL import Image

    from .captura import capturar_janela

    png = capturar_janela(hwnd)
    if not png:
        raise RuntimeError("Não foi possível capturar a janela")
    img = Image.open(io.BytesIO(png)).convert("RGB")
    segredos, nomes = _segredos(hwnd)
    tapar(img, areas_por_controle(hwnd))
    for passada in range(_MAX_PASSADAS):
        leituras = [ler_palavras_imagem(img, escala) for escala in (2, 3)]
        if passada == 0 and not any(leituras):
            raise RuntimeError("OCR indisponível: screenshot recusado para não expor a conta")
        areas = [a for ps in leituras for a in areas_por_texto(ps or [], *img.size, segredos, nomes)]
        if not areas:
            break
        tapar(img, areas)
    else:
        raise RuntimeError("Não consegui tapar todo dado de conta: screenshot recusado")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    if caminho:
        caminho.parent.mkdir(parents=True, exist_ok=True)
        caminho.write_bytes(buf.getvalue())
    return buf.getvalue()
