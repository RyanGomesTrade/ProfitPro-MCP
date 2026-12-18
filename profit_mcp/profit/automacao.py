"""Automação de Estratégias do Profit: abrir, listar, iniciar e pausar instâncias.

Janela: TStrategyStoreForm (MDI). A página inicial tem o link "Todas Automações",
que mostra a TAutomationList com uma TGridView desenhada à mão (sem texto Win32/UIA):
tudo aqui é lido por OCR local com posição (ocr.ler_palavras) e clicado por
PostMessage em coordenadas locais da grade.

Cada linha-pai é uma estratégia; expandida, mostra as instâncias (conta, ativo,
período) com o botão de status ("Pausado") na coluna Status.

Segurança:
- só instâncias de ativo do Replay ("[R]WINZ26") e conta com o ícone "S" do Simulador;
- a coluna Conta nunca sai daqui (números da conta são descartados no OCR);
- nunca clica Zerar / "Pausar + Zerar posições" / "Pausar Todas": só o botão de
  status da instância, a seta de expandir e Sim/Não do aviso da estratégia;
- caixa de diálogo desconhecida: fica aberta e a função para (regra 8).
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes
import io
import logging
import re
import time
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

from .conector import ConexaoProfit, exigir_conexao
from .dpi import clicar_real, fisico
from .ocr import Palavra, ler_palavras, ler_texto
from .replay import _postar_clique

log = logging.getLogger("profit_mcp.automacao")

_user32 = ctypes.windll.user32
_ENUM = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.wintypes.HWND, ctypes.wintypes.LPARAM)
WM_MOUSEWHEEL = 0x020A
_NUM_CONTA = re.compile(r"\d{5,}")


@dataclass
class Instancia:
    ativo: str
    periodo: str
    replay: bool          # ativo alimentado pelo Replay ("[R]...")
    conta_simulador: bool  # ícone vermelho "S" na coluna Conta
    status: str           # Pausado, Iniciando, Executando ou Desconhecido
    y: int                # centro da linha na grade (px locais)


@dataclass
class Automacao:
    nome: str
    y: int
    total_instancias: Optional[int] = None
    instancias: List[Instancia] = field(default_factory=list)


# ── janelas ────────────────────────────────────────────────────

def _classe(h: int) -> str:
    buf = ctypes.create_unicode_buffer(64)
    _user32.GetClassNameW(h, buf, 64)
    return buf.value


def _descendentes(h: int) -> List[int]:
    achados: List[int] = []
    _user32.EnumChildWindows(h, _ENUM(lambda x, _: achados.append(x) or True), 0)
    return achados


def _visivel(conn: ConexaoProfit, classe: str) -> Optional[int]:
    for h in _descendentes(conn.hwnd_principal):
        if _classe(h) == classe and _user32.IsWindowVisible(h):
            return h
    return None


def _grade(conn: ConexaoProfit) -> Optional[int]:
    lista = _visivel(conn, "TAutomationList")
    if not lista:
        return None
    for h in _descendentes(lista):
        if _classe(h) == "TGridView" and _user32.IsWindowVisible(h):
            return h
    return None


def _trazer(conn: ConexaoProfit, h: int):
    """Ativa, dentro do Profit, a janela MDI que contém `h`. O Profit não desenha o que está
    coberto por outra janela dele, e a captura sairia preta. Não mexe no foco do Windows."""
    while h and _classe(_user32.GetParent(h)) != "MDIClient":
        h = _user32.GetParent(h)
    if not h:
        return
    mdi = _user32.GetParent(h)
    if _user32.IsIconic(h):
        _user32.SendMessageW(mdi, 0x0223, h, 0)       # WM_MDIRESTORE
    if _user32.SendMessageW(mdi, 0x0229, 0, 0) != h:  # WM_MDIGETACTIVE
        _user32.SendMessageW(mdi, 0x0222, h, 0)       # WM_MDIACTIVATE
        time.sleep(0.6)


def _esperar(cond, timeout: float, passo: float = 0.4):
    fim = time.time() + timeout
    while True:
        v = cond()
        if v or time.time() > fim:
            return v
        time.sleep(passo)


def _clicar_tela(x: int, y: int):
    """Clique por mensagem no controle que estiver no ponto de tela (x, y)."""
    h = _user32.WindowFromPoint(ctypes.wintypes.POINT(x, y))
    r = ctypes.wintypes.RECT()
    _user32.GetWindowRect(h, ctypes.byref(r))
    _postar_clique(h, x - r.left, y - r.top)


def _clicar_grade(grade: int, x: int, y: int):
    """A TGridView só aceita o clique depois de "ver" o mouse em cima (WM_MOUSEMOVE)."""
    lp = ((y & 0xFFFF) << 16) | (x & 0xFFFF)
    _user32.PostMessageW(grade, 0x0200, 0, lp)
    time.sleep(0.15)
    _postar_clique(grade, x, y)


def _origem(h: int) -> Tuple[int, int]:
    r = ctypes.wintypes.RECT()
    _user32.GetWindowRect(h, ctypes.byref(r))
    return r.left, r.top


def abrir_automacoes(conn: Optional[ConexaoProfit] = None) -> int:
    """Deixa visível a lista "Todas Automações" e devolve o hwnd da grade.

    Se a janela não existe, abre pelo menu Estratégias → Automação de Estratégias.
    O menu da barra (TTBX) só abre com clique real do mouse: é o único passo que
    move o cursor.
    """
    conn = conn or exigir_conexao()
    grade = _grade(conn)
    if grade:
        _trazer(conn, grade)
        return grade

    if not _visivel(conn, "TStrategyStoreForm"):
        _abrir_pelo_menu(conn)
        if not _esperar(lambda: _visivel(conn, "TStrategyStoreForm"), 10):
            raise RuntimeError("A janela Automação de Estratégias não abriu")

    if not _grade(conn):
        pagina = _esperar(lambda: _visivel(conn, "TAutomationStartPage"), 5)
        if not pagina:
            raise RuntimeError("Automação de Estratégias aberta, mas sem a lista nem a "
                               "página inicial: estado desconhecido")
        _trazer(conn, pagina)
        _esperar(lambda: any(p.texto.startswith("Todas") for p in ler_palavras(pagina, 2)),
                 8, 1.0)
        palavra = next((p for p in ler_palavras(pagina, 2) if p.texto.startswith("Todas")),
                       None)
        if not palavra:
            raise RuntimeError("Link 'Todas Automações' não encontrado na página inicial")
        ox, oy = _origem(pagina)
        _clicar_tela(ox + palavra.cx, oy + palavra.cy)

    grade = _esperar(lambda: _grade(conn), 8)
    if not grade:
        raise RuntimeError("A lista 'Todas Automações' não apareceu")
    return grade


def _abrir_pelo_menu(conn: ConexaoProfit):
    from pywinauto.controls.uiawrapper import UIAWrapper
    from pywinauto.uia_element_info import UIAElementInfo

    principal = UIAWrapper(UIAElementInfo(conn.hwnd_principal))
    menu = next((e for e in principal.descendants(control_type="MenuItem")
                 if e.window_text() == "Estratégias"), None)
    if not menu:
        raise RuntimeError("Menu 'Estratégias' não encontrado na barra do Profit")
    # TTBX: o popup não abre por mensagem nem por UIA expand, e às vezes o primeiro
    # clique só ativa a barra
    popup = _popup_menu(conn)
    for _ in range(3):
        if popup:
            break
        with fisico():  # UIA: coordenada física
            meio = menu.rectangle().mid_point()
        clicar_real(meio.x, meio.y, conn.pid, conn.hwnd_principal, esperado="Estratégias")
        popup = _esperar(lambda: _popup_menu(conn), 1.5, 0.2)
    if not popup:
        raise RuntimeError("O menu 'Estratégias' não abriu")

    with fisico():
        px, py, pr, pb = _retangulo(popup)

    def item():
        # só dentro do popup: a barra inferior tem um botão com o mesmo nome
        for raiz in (UIAWrapper(UIAElementInfo(popup)), principal):
            for e in raiz.descendants(control_type="MenuItem"):
                if e.window_text() == "Automação de Estratégias":
                    with fisico():  # o UIA responde no modo da thread: tem de ser o do popup
                        c = e.rectangle().mid_point()
                    if px <= c.x < pr and py <= c.y < pb:
                        return e
        return None
    alvo = _esperar(item, 4)
    if not alvo:
        raise RuntimeError("Item 'Automação de Estratégias' não apareceu no menu")
    alvo.invoke()


def _retangulo(h: int) -> Tuple[int, int, int, int]:
    from .dpi import retangulo
    return retangulo(h)


def _popup_menu(conn: ConexaoProfit) -> Optional[int]:
    """Menu suspenso aberto do Profit (janela de topo TTBXPopupWindow)."""
    from .conector import pid_da_janela
    achados: List[int] = []

    def cb(h, _):
        if (_classe(h) == "TTBXPopupWindow" and _user32.IsWindowVisible(h)
                and pid_da_janela(h) == conn.pid):
            achados.append(h)
        return True
    _user32.EnumWindows(_ENUM(cb), 0)
    return achados[0] if achados else None


# ── leitura da grade ──────────────────────────────────────────

def _colunas(palavras: List[Palavra]) -> dict:
    """Limites x de cada coluna, a partir dos títulos (centrados) da 1ª linha."""
    cab = {p.texto: p.cx for p in palavras if p.y < 15}
    ordem = [c for c in ("Status", "Conta", "Carteira", "Ativo", "Período", "Posição")
             if c in cab]
    if ordem[:4] != ["Status", "Conta", "Carteira", "Ativo"] or "Período" not in ordem:
        raise RuntimeError("Cabeçalho da lista de automações não reconhecido")
    xs = [cab[c] for c in ordem]
    limites = {"centro_status": cab["Status"]}  # o botão de status fica sob o título
    for i, c in enumerate(ordem):
        ini = 0 if i == 0 else (xs[i - 1] + xs[i]) // 2
        fim = 10_000 if i == len(ordem) - 1 else (xs[i] + xs[i + 1]) // 2
        limites[c] = (ini, fim)
    return limites


def _na(col: Tuple[int, int], p: Palavra) -> bool:
    return col[0] <= p.cx < col[1]


def _imagem(grade: int):
    from PIL import Image

    from .captura import capturar_janela
    png = capturar_janela(grade)
    if not png:
        raise RuntimeError("Não consegui capturar a lista de automações")
    return Image.open(io.BytesIO(png)).convert("RGB")


def _status_botao(img, col_status: Tuple[int, int], y: int) -> str:
    x0, x1 = col_status[0] + 35, col_status[1] - 15
    px = list(img.crop((x0, y - 7, x1, y + 7)).get_flattened_data())
    return classificar_cor_status(tuple(sum(p[i] for p in px) / len(px) for i in range(3)))


def classificar_cor_status(rgb) -> str:
    """Cor média do botão de status: cinza = Pausado, azul = Executando,
    roxo = Iniciando (carregando, ~10 s). Medido no Profit 5.0.4.44."""
    r, g, b = rgb
    if max(rgb) - min(rgb) < 12:
        return "Pausado"
    if b > g + 25 and r > g + 15:
        return "Iniciando"
    if b > r + 50 and b > g + 25:
        return "Executando"
    return "Desconhecido"


def _icone_simulador(img, col_conta: Tuple[int, int], y: int) -> bool:
    x0 = col_conta[0]
    regiao = img.crop((x0, y - 8, x0 + 35, y + 8)).get_flattened_data()
    vermelhos = sum(1 for r, g, b in regiao if r > 170 and g < 90 and b < 90)
    return vermelhos >= 100


def ler_grade(grade: int) -> List[Automacao]:
    """Estratégias visíveis na grade (e as instâncias das expandidas)."""
    palavras = [p for p in ler_palavras(grade, 2) if not _NUM_CONTA.search(p.texto)]
    col = _colunas(palavras)
    img = _imagem(grade)

    pais: List[Automacao] = []
    for p in palavras:
        if 15 <= p.y and p.x < 45 and p.texto.lower() not in ("última", "ultima") \
                and _na(col["Status"], p) \
                and re.fullmatch(r"[\w.\-]+", p.texto):
            # linha-pai de verdade tem "Última atualização ..." logo abaixo do nome
            if any(q.texto.lower().startswith("atualiza") and 6 < q.cy - p.cy < 22
                   for q in palavras):
                pais.append(Automacao(nome=p.texto, y=p.cy))
    for a in pais:
        # contador "N ⏸" no fim da coluna Conta (a data "às hh:mm" fica mais à esquerda)
        badge = sorted((p for p in palavras if _na(col["Conta"], p)
                        and p.x >= col["Conta"][1] - 40
                        and abs(p.cy - (a.y + 8)) <= 7), key=lambda p: p.x)
        if badge:
            t = badge[0].texto
            if re.fullmatch(r"\d{1,2}", t):
                a.total_instancias = int(t)
            elif re.match(r"[(\[]?[iIl1|]", t):  # "1 ⏸" às vezes vira "(ill"
                a.total_instancias = 1

    for p in palavras:
        if not (_na(col["Ativo"], p) and p.y >= 15):
            continue
        if any(abs(p.cy - a.y) < 14 for a in pais):
            continue
        dono = max((a for a in pais if a.y < p.cy), key=lambda a: a.y, default=None)
        if not dono:
            continue
        periodo = " ".join(q.texto for q in sorted(palavras, key=lambda q: q.x)
                           if _na(col["Período"], q) and abs(q.cy - p.cy) <= 5)
        dono.instancias.append(Instancia(
            ativo=_normalizar_ativo(p.texto),
            periodo=periodo,
            replay=p.texto.startswith("[R"),
            conta_simulador=_icone_simulador(img, col["Conta"], p.cy),
            status=_status_botao(img, col["Status"], p.cy),
            y=p.cy,
        ))
    for a in pais:
        a.instancias = _seguidas(a)
    return pais


def _seguidas(a: Automacao) -> List[Instancia]:
    """Só as instâncias coladas na linha-pai. Um vão maior quer dizer que há no meio o nome de
    outra estratégia que o OCR não leu: dali para baixo as instâncias são dela.

    Medidas a 100%: pai → 1ª instância 44 px, entre instâncias 32, instância → pai 29. Os
    limites aceitam uma instância não lida (76 e 64) e recusam um pai não lido (84 e 73).
    """
    res: List[Instancia] = []
    anterior, limite = a.y, 80
    for i in sorted(a.instancias, key=lambda i: i.y):
        if i.y - anterior > limite:
            break
        res.append(i)
        anterior, limite = i.y, 68
    return res


def _normalizar_ativo(texto: str) -> str:
    t = texto.strip()
    if t.startswith("[R"):  # OCR lê "[R]" como "[R)", "[RI", "[R1"...
        resto = re.sub(r"^\[R[\])Il1|]?", "", t)
        resto = resto.replace("w1N", "WIN").replace("1N", "IN")
        resto = re.sub(r"^[Ww][Dd][0Oo]", "WDO", resto)  # O lido como zero
        resto = resto.replace("IJ", "U")                   # WINFUT lido WINFIJT
        return "[R]" + resto
    return t


def _rolar(grade: int, cliques: int):
    """Rola a grade (positivo = para baixo)."""
    r = ctypes.wintypes.RECT()
    _user32.GetWindowRect(grade, ctypes.byref(r))
    cx, cy = (r.left + r.right) // 2, (r.top + r.bottom) // 2
    passo = -120 if cliques > 0 else 120  # um "dente" por mensagem: deltas grandes são ignorados
    for _ in range(abs(cliques)):
        _user32.PostMessageW(grade, WM_MOUSEWHEEL, (passo & 0xFFFF) << 16,
                             ((cy & 0xFFFF) << 16) | (cx & 0xFFFF))
        time.sleep(0.05)
    time.sleep(0.6)
    _esperar_parada(grade)


def _esperar_parada(grade: int, timeout: float = 5.0):
    """A grade rola com animação: ler no meio dela dá linhas meio desenhadas
    ("[R]WIM", status Desconhecido). Espera duas capturas iguais seguidas."""
    from .captura import capturar_janela
    anterior = capturar_janela(grade)
    fim = time.time() + timeout
    while time.time() < fim:
        time.sleep(0.3)
        atual = capturar_janela(grade)
        if atual and atual == anterior:
            return
        anterior = atual


def listar_automacoes(conn: Optional[ConexaoProfit] = None) -> List[Automacao]:
    """Todas as estratégias da lista (rola do topo até o fim)."""
    conn = conn or exigir_conexao()
    grade = abrir_automacoes(conn)
    _rolar(grade, -30)
    vistos: dict = {}
    for _ in range(15):
        antes = len(vistos)
        for a in ler_grade(grade):
            if a.nome not in vistos or (a.instancias and not vistos[a.nome].instancias):
                vistos[a.nome] = a
        if len(vistos) == antes:
            break
        _rolar(grade, 6)
    _rolar(grade, -30)
    return list(vistos.values())


def _achar(conn: ConexaoProfit, grade: int, nome: str) -> Automacao:
    _rolar(grade, -30)
    ultimo = None
    for _ in range(15):
        lidas = ler_grade(grade)
        for a in lidas:
            if a.nome == nome:
                return a
        nomes = [a.nome for a in lidas]
        if nomes == ultimo:
            break
        ultimo = nomes
        _rolar(grade, 3)
    raise RuntimeError(f"Estratégia '{nome}' não está na lista de automações")


ESPACO_INSTANCIAS = 180  # px abaixo da linha-pai para caber umas 4 instâncias


def _subir_linha(grade: int, a: Automacao) -> Automacao:
    """Rola até haver espaço para ver as instâncias da linha (ou a lista acabar)."""
    r = ctypes.wintypes.RECT()
    _user32.GetWindowRect(grade, ctypes.byref(r))
    altura = r.bottom - r.top
    for _ in range(12):
        if a.y + ESPACO_INSTANCIAS <= altura:
            break
        _rolar(grade, 1)
        vista = next((x for x in ler_grade(grade) if x.nome == a.nome), None)
        if vista is None:  # passou do topo: volta um dente
            _rolar(grade, -1)
            return next((x for x in ler_grade(grade) if x.nome == a.nome), a)
        parou = vista.y == a.y
        a = vista
        if parou:  # fim da lista
            break
    return a


def _instancia(conn: ConexaoProfit, nome: str, ativo: str) -> Tuple[int, Automacao, Instancia]:
    """Acha a estratégia, expande se preciso e escolhe a instância do Replay."""
    grade = abrir_automacoes(conn)
    a = _achar(conn, grade, nome)
    # Linha no pé da grade: as instâncias podem estar abertas abaixo da área visível, e
    # clicar na seta as fecharia. O contador de instâncias não serve para saber: ele muda
    # quando alguma está executando. Primeiro sobe a linha, depois decide.
    a = _subir_linha(grade, a)
    if not a.instancias:
        _clicar_grade(grade, 10, a.y + 6)  # seta ▸ da linha
        time.sleep(1.0)
        a = _subir_linha(grade, _achar(conn, grade, nome))
        if not a.instancias:
            raise RuntimeError(f"'{nome}' não mostrou instâncias ao expandir")

    def _candidatas(a: Automacao) -> List[Instancia]:
        c = [i for i in a.instancias if i.replay]
        if ativo:
            alvo = ativo.upper().replace("[R]", "")
            c = [i for i in c if i.ativo.upper().replace("[R]", "") == alvo]
        return c

    candidatas = _candidatas(a)
    # instância do Replay fora da área visível (só parte das instâncias na tela) ou
    # lida mal pelo OCR: rola um pouco para baixo e para cima e relê antes de recusar
    # (_achar volta ao topo; aqui rola de 1 em 1 enquanto a linha-pai seguir visível)
    for passo in (0, 1, 1, 1):
        if candidatas:
            break
        if passo:
            _rolar(grade, passo)
        time.sleep(0.8)
        vista = next((x for x in ler_grade(grade) if x.nome == nome), None)
        if not vista:
            break
        a = vista
        candidatas = _candidatas(a)
    if not candidatas:
        vistas = ", ".join(f"{i.ativo} {i.periodo}" for i in a.instancias) or "nenhuma"
        raise RuntimeError(
            f"'{nome}' não tem instância no ativo do Replay ([R]...). Instâncias: {vistas}. "
            "Crie a automação no ativo do Replay no Profit (passo humano).")
    if len(candidatas) > 1:
        raise RuntimeError(
            f"'{nome}' tem mais de uma instância do Replay: "
            + ", ".join(f"{i.ativo} {i.periodo}" for i in candidatas) + ". Informe o ativo.")
    inst = candidatas[0]
    if not inst.conta_simulador:
        raise RuntimeError(
            f"A instância {inst.ativo} de '{nome}' não está numa conta do Simulador "
            "(ícone S): recusado (regra 3)")
    return grade, a, inst


# ── caixas de diálogo ─────────────────────────────────────────

def _caixas(conn: ConexaoProfit) -> List[int]:
    from .relatorio import _caixas_profit
    return _caixas_profit(conn)


def _clicar_palavra_caixa(caixa: int, palavra: str) -> bool:
    fundo = next((h for h in _descendentes(caixa)
                  if _classe(h) == "TGradientPanel" and _texto(h) == "pnlBackground"), None)
    if not fundo:
        return False
    alvo = next((p for p in ler_palavras(fundo, 3) if p.texto.strip(".") == palavra), None)
    if not alvo:
        return False
    _postar_clique(fundo, alvo.cx, alvo.cy)
    return True


def _texto(h: int) -> str:
    buf = ctypes.create_unicode_buffer(128)
    _user32.GetWindowTextW(h, buf, 128)
    return buf.value


def _tratar_caixa(conn: ConexaoProfit, aceitar_aviso: bool) -> Optional[str]:
    """Trata a caixa que o Profit abre ao iniciar. Devolve o aviso recusado (se houve)."""
    caixas = _esperar(lambda: _caixas(conn), 3)
    if not caixas:
        return None
    texto = _NUM_CONTA.sub("<número>", ler_texto(caixas[0]) or "")
    baixo = texto.lower()
    aviso_codigo = "prosseguir" in baixo and ("contexto" in baixo or "comportamento" in baixo)
    if not aviso_codigo:
        raise RuntimeError(f"Diálogo desconhecido do Profit, deixado aberto (regra 8): "
                           f"'{' '.join(texto.split())[:300]}'")
    botao = "Sim" if aceitar_aviso else "Não"
    if not _clicar_palavra_caixa(caixas[0], botao):
        raise RuntimeError(f"Não achei o botão '{botao}' no aviso, deixado aberto")
    if not _esperar(lambda: not _caixas(conn), 5):
        raise RuntimeError("O aviso não fechou depois do clique")
    return None if aceitar_aviso else " ".join(texto.split())


# ── ações ─────────────────────────────────────────────────────

@dataclass
class ResultadoAcao:
    nome: str
    ativo: str
    periodo: str
    status: str
    aviso_recusado: Optional[str] = None


INICIO_MAXIMO = 300  # s


def _esperar_assentar(conn: ConexaoProfit, nome: str, ativo: str) -> Instancia:
    """Se a instância está "Iniciando", espera ela terminar (ligar ou desistir)."""
    inst = _instancia(conn, nome, ativo)[2]
    fim = time.time() + INICIO_MAXIMO
    while inst.status == "Iniciando" and time.time() < fim:
        time.sleep(3)
        inst = _instancia(conn, nome, ativo)[2]
    return inst


def iniciar_estrategia(nome: str, ativo: str = "", aceitar_aviso: bool = False,
                       conn: Optional[ConexaoProfit] = None) -> ResultadoAcao:
    """Inicia a instância do Replay de uma estratégia (botão de status da linha).

    Se o Profit avisar sobre o código da estratégia ("contextos posicionais... Deseja
    prosseguir?"), responde Não e devolve o aviso, a menos que aceitar_aviso=True.
    """
    from .estado import exigir_modo_seguro
    conn = conn or exigir_conexao()
    exigir_modo_seguro(conn)
    if _caixas(conn):
        raise RuntimeError("Há um diálogo do Profit aberto: resolva antes (regra 8)")

    grade, a, inst = _instancia(conn, nome, ativo)
    if inst.status == "Executando":
        return ResultadoAcao(nome, inst.ativo, inst.periodo, inst.status)
    if inst.status != "Pausado":
        raise RuntimeError(f"Instância {inst.ativo} de '{nome}' está '{inst.status}': "
                           "não clico em estado desconhecido (regra 8)")

    col = _colunas([p for p in ler_palavras(grade, 2) if p.y < 15])
    _clicar_grade(grade, col["centro_status"], inst.y)
    recusado = _tratar_caixa(conn, aceitar_aviso)
    if recusado:
        return ResultadoAcao(nome, inst.ativo, inst.periodo, "Pausado", aviso_recusado=recusado)

    ultimo = {}

    def iniciou():
        _, _, i = _instancia(conn, nome, inst.ativo)
        ultimo["s"] = i.status
        return i if i.status == "Executando" else None
    # "Iniciando NN%" leva uns 10 s no contrato vigente e minutos na série contínua de
    # anos atrás (carrega o histórico): visto mais de 60 s no WINFUT de 2023
    depois = _esperar(iniciou, INICIO_MAXIMO, 2.0)
    if not depois:
        raise RuntimeError(f"Cliquei para iniciar '{nome}' ({inst.ativo}) e ficou "
                           f"'{ultimo.get('s')}' (esperado Executando)")
    log.info("Estratégia iniciada: %s %s %s", nome, depois.ativo, depois.periodo)
    return ResultadoAcao(nome, depois.ativo, depois.periodo, depois.status)


def pausar_estrategia(nome: str, ativo: str = "",
                      conn: Optional[ConexaoProfit] = None) -> ResultadoAcao:
    """Pausa a instância do Replay (não zera posição: isso é da estratégia/usuário)."""
    from .estado import exigir_modo_seguro
    conn = conn or exigir_conexao()
    exigir_modo_seguro(conn)
    if _caixas(conn):
        raise RuntimeError("Há um diálogo do Profit aberto: resolva antes (regra 8)")

    _esperar_assentar(conn, nome, ativo)  # "Iniciando" ainda não aceita o clique
    grade, a, inst = _instancia(conn, nome, ativo)
    if inst.status == "Pausado":
        return ResultadoAcao(nome, inst.ativo, inst.periodo, inst.status)
    if inst.status != "Executando":
        raise RuntimeError(f"Instância {inst.ativo} de '{nome}' está '{inst.status}': "
                           "não clico em estado desconhecido (regra 8)")

    col = _colunas([p for p in ler_palavras(grade, 2) if p.y < 15])
    _clicar_grade(grade, col["centro_status"], inst.y)
    caixas = _esperar(lambda: _caixas(conn), 2)
    if caixas:
        texto = _NUM_CONTA.sub("<número>", ler_texto(caixas[0]) or "")
        raise RuntimeError(f"Diálogo ao pausar, deixado aberto (regra 8): "
                           f"'{' '.join(texto.split())[:300]}'")

    def pausou():
        _, _, i = _instancia(conn, nome, inst.ativo)
        return i if i.status == "Pausado" else None
    depois = _esperar(pausou, 6, 1.0)
    if not depois:
        raise RuntimeError(f"Cliquei para pausar '{nome}' ({inst.ativo}) mas não pausou")
    return ResultadoAcao(nome, depois.ativo, depois.periodo, depois.status)


# ── resultado mostrado na grade ───────────────────────────────

_VALOR = re.compile(r"^-?[\d.]+,\d{2}$")


def valores_nao_zero(palavras: List[str]) -> List[str]:
    """Valores "1.234,56" diferentes de zero entre as palavras (Res. Aberto/Dia, pts)."""
    return [p for p in palavras if _VALOR.match(p) and p.lstrip("-").strip("0.,")]


def resultado_instancia(nome: str, ativo: str = "",
                        conn: Optional[ConexaoProfit] = None) -> List[str]:
    """Palavras da linha da instância [R] da coluna Posição em diante (sem a Conta).

    Ex.: ['R$', '0,00', '0,00', 'pts', 'R$', '881,00', '67,77', 'pts']. Só lê, não clica
    no status (pode expandir/rolar a grade para achar a linha).
    """
    conn = conn or exigir_conexao()
    grade, _, inst = _instancia(conn, nome, ativo)
    palavras = [p for p in ler_palavras(grade, 2) if not _NUM_CONTA.search(p.texto)]
    col = _colunas([p for p in palavras if p.y < 15])
    return [p.texto for p in sorted(palavras, key=lambda p: p.x)
            if abs(p.cy - inst.y) <= 5 and p.cx >= col["Posição"][0]]


def tem_posicao(palavras: List[str]) -> bool:
    """Palavras de resultado_instancia: posição aberta aparece como "2 C" / "1 V"
    e o botão "Zerar" (que nunca é clicado, regra 4)."""
    return any(p in ("C", "V", "Zerar") or re.fullmatch(r"\d+[CV]", p) for p in palavras)


# ── criar instância de Replay ─────────────────────────────────
# "⋯" da linha da instância → "Duplicar com outro ativo" abre a busca de ativos
# (TNewTickerForm). Nela, o contrato que está carregado no Replay aparece com a bolsa
# "Replay"; contrato vencido só aparece assim. A cópia leva a conta e os parâmetros da
# instância de origem. O menu também tem Zerar e Excluir: só se aciona item pelo nome.

DUPLICAR = "Duplicar com outro ativo"


def _menu_da_instancia(conn: ConexaoProfit, grade: int, inst: Instancia) -> int:
    r = ctypes.wintypes.RECT()
    _user32.GetWindowRect(grade, ctypes.byref(r))
    _clicar_grade(grade, r.right - r.left - 28, inst.y)  # "⋯" da linha
    popup = _esperar(lambda: _popup_menu(conn), 3, 0.2)
    if not popup:
        raise RuntimeError("O menu da instância não abriu")
    return popup


def _acionar_item(popup: int, nome: str):
    from pywinauto.controls.uiawrapper import UIAWrapper
    from pywinauto.uia_element_info import UIAElementInfo
    item = next((e for e in UIAWrapper(UIAElementInfo(popup)).descendants(
        control_type="MenuItem") if e.window_text() == nome), None)
    if not item:
        raise RuntimeError(f"Item '{nome}' não está no menu da instância")
    item.invoke()


def _busca_de_ativo(conn: ConexaoProfit) -> Optional[int]:
    from .conector import pid_da_janela
    achados: List[int] = []
    _user32.EnumWindows(_ENUM(lambda h, _: (achados.append(h) if (
        _classe(h) == "TNewTickerForm" and _user32.IsWindowVisible(h)
        and pid_da_janela(h) == conn.pid) else None) or True), 0)
    return achados[0] if achados else None


def criar_instancia_replay(nome: str, contrato: str, data: str,
                           conn: Optional[ConexaoProfit] = None) -> Instancia:
    """Cria a instância [R]<contrato> de uma estratégia duplicando uma instância [R] dela
    que já esteja em conta Simulador (mesma conta e mesmos parâmetros).

    `data` é um pregão do contrato: o Replay precisa estar com ele carregado para o
    contrato aparecer na busca. Deixa o Replay assim, sem dar play.
    """
    from .estado import exigir_modo_seguro
    from .replay import (CARREGANDO, SEM_DADOS, definir_ativo, definir_data,
                         fechar_aviso_requisitar, finalizar_replay, ler_estado_replay,
                         requisitar_insistindo)
    conn = conn or exigir_conexao()
    exigir_modo_seguro(conn)
    contrato = contrato.upper().replace("[R]", "")
    try:
        return _instancia(conn, nome, contrato)[2]  # já existe
    except RuntimeError as e:
        if "não tem instância" not in str(e):
            raise
    grade = abrir_automacoes(conn)
    a = _achar(conn, grade, nome)
    origem = next((i for i in _seguidas(_subir_linha(grade, a)) if i.replay), None)
    if origem is None:
        origem = _instancia(conn, nome, "")[2]  # erro claro se não houver nenhuma [R]
    if not origem.conta_simulador:
        raise RuntimeError(f"A instância de origem {origem.ativo} não está no Simulador")

    estado = ler_estado_replay(conn)
    if estado.em_execucao:
        raise RuntimeError("O Replay está rodando: não mexo nele para criar a automação")
    if not (estado.progresso == "Pronto" and (estado.ativo or "").upper() == contrato):
        if estado.progresso not in (None, SEM_DADOS):
            finalizar_replay(conn)
        definir_ativo(contrato, conn)
        definir_data(data, conn)
        estado = requisitar_insistindo(conn=conn)
        while estado.progresso == CARREGANDO:
            time.sleep(1)
            estado = ler_estado_replay(conn)
        fechar_aviso_requisitar(conn)
        if (estado.ativo or "").upper() != contrato:
            raise RuntimeError(f"O Replay não carregou {contrato} em {data}")

    grade, a, origem = _instancia(conn, nome, origem.ativo)  # posição atual da linha
    _acionar_item(_menu_da_instancia(conn, grade, origem), DUPLICAR)
    busca = _esperar(lambda: _busca_de_ativo(conn), 5)
    if not busca:
        raise RuntimeError("A busca de ativo não abriu")
    lista = next((h for h in _descendentes(busca) if _classe(h) == "TGridView"), None)
    primeira = ""
    for _ in range(6):
        time.sleep(0.5)
        primeira = " ".join(p.texto for p in sorted(ler_palavras(lista, 2), key=lambda p: p.x)
                            if p.cy < 24) if lista else ""
        if primeira:
            break
    from .replay import _foco, _postar_tecla
    if not (primeira.split()[:1] == [contrato] and "Replay" in primeira):
        _postar_tecla(_foco(conn) or busca, 0x1B)  # Esc: fecha sem escolher
        raise RuntimeError(f"A busca não ofereceu {contrato} do Replay (1ª linha: "
                           f"'{primeira[:60]}'): nada criado")
    _postar_tecla(_foco(conn) or busca, 0x0D)  # Enter na 1ª linha
    nova = _esperar(lambda: _tentar(lambda: _instancia(conn, nome, contrato)[2]), 15, 1.0)
    if not nova:
        raise RuntimeError(f"Confirmei {contrato}, mas a instância nova não apareceu")
    log.info("Instância criada: %s [R]%s", nome, contrato)
    return nova


def _tentar(f):
    try:
        return f()
    except RuntimeError:
        return None


def abrir_relatorio_da_instancia(nome: str, ativo: str,
                                 conn: Optional[ConexaoProfit] = None) -> int:
    """Abre, pelo menu da instância, um Relatório de Performance já na carteira dela e
    devolve a janela. Quem abriu fecha (fechar_janela)."""
    conn = conn or exigir_conexao()
    antes = set(_relatorios(conn))
    grade, _, inst = _instancia(conn, nome, ativo)
    _acionar_item(_menu_da_instancia(conn, grade, inst), "Relatório de Performance")
    novo = _esperar(lambda: next((h for h in _relatorios(conn) if h not in antes), None), 10)
    if not novo:
        raise RuntimeError(f"O relatório de {nome} [R]{ativo} não abriu")
    time.sleep(2)  # carrega as operações
    return novo


def _relatorios(conn: ConexaoProfit) -> List[int]:
    return [h for h in _descendentes(conn.hwnd_principal)
            if _classe(h) == "TFinancialReportForm" and _user32.IsWindowVisible(h)]


def fechar_janela(h: int):
    """Fecha uma janela MDI que o próprio MCP abriu."""
    _user32.PostMessageW(h, 0x0010, 0, 0)  # WM_CLOSE
    _esperar(lambda: not _user32.IsWindowVisible(h), 5)
