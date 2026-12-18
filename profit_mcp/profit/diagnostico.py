"""Confere tudo que um teste precisa, abre o que dá para abrir e diz o que falta.

Cada item sai com quem resolve: o próprio servidor (já resolvido), ou o usuário, com a
instrução pronta para o cliente repassar.
"""
from __future__ import annotations

import ctypes
import re
from dataclasses import dataclass, field
from datetime import date
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from . import conector, dpi
from .conector import ConexaoProfit

VERSAO_TESTADA = "5.0.4.44"
OK, AVISO, FALTA = "ok", "aviso", "falta"


@dataclass
class Item:
    nome: str
    estado: str          # ok, aviso ou falta
    detalhe: str = ""
    resolver: str = ""   # o que o usuário precisa fazer


@dataclass
class Preparo:
    itens: List[Item] = field(default_factory=list)
    estrategia: str = ""                     # nome exato na Automação
    nomes: List[str] = field(default_factory=list)  # todas as estratégias da Automação
    criadas: List[str] = field(default_factory=list)  # instâncias [R] criadas agora
    ativos: Dict[date, str] = field(default_factory=dict)

    @property
    def pronto(self) -> bool:
        return not any(i.estado == FALTA for i in self.itens)

    def texto(self) -> str:
        icone = {OK: "✅", AVISO: "⚠️", FALTA: "❌"}
        ls = []
        for i in self.itens:
            ls.append(f"{icone[i.estado]} {i.nome}" + (f": {i.detalhe}" if i.detalhe else ""))
            if i.resolver:
                ls.append(f"   → Peça ao usuário: {i.resolver}")
        return "\n".join(ls)


def tela_bloqueada() -> bool:
    u = ctypes.windll.user32
    u.OpenInputDesktop.restype = ctypes.c_void_p
    h = u.OpenInputDesktop(0, False, 0x0100)  # DESKTOP_SWITCHDESKTOP: negado se bloqueada
    if not h:
        return True
    u.CloseDesktop(ctypes.c_void_p(h))
    return False


def escolher_nome(pedido: str, nomes: Sequence[str]) -> str:
    """Nome exato da estratégia. Aceita maiúsculas trocadas ou um pedaço, se só um servir."""
    chave = lambda s: re.sub(r"[\W_]+", "", s).lower()
    alvo = chave(pedido)
    if pedido in nomes:
        return pedido
    iguais = [n for n in nomes if chave(n) == alvo]
    achados = iguais or [n for n in nomes if alvo and alvo in chave(n)]
    if len(achados) == 1:
        return achados[0]
    if achados:
        raise RuntimeError(f"'{pedido}' serve para mais de uma estratégia: {', '.join(achados)}")
    raise RuntimeError(f"'{pedido}' não está na Automação. Estratégias: "
                       f"{', '.join(nomes) or 'nenhuma'}")


def ativos_dos_dias(ativo: str, dias: Sequence[date],
                    hoje: Optional[date] = None) -> Dict[date, str]:
    """Ativo do Replay em cada dia. Contrato (WINZ26) ou raiz (WDO): o contrato de cada data;
    outro ativo: o mesmo sempre."""
    from .replay import ativo_do_dia, raiz_do_contrato
    pedido = raiz_do_contrato(ativo) or (ativo[:-3] if ativo.endswith("FUT") else ativo)
    return {d: ativo_do_dia(pedido, d.strftime("%d/%m/%Y"), hoje) for d in dias}


def _item(p: Preparo, nome: str, f: Callable[[], Tuple[str, str, str]]) -> bool:
    try:
        estado, detalhe, resolver = f()
    except RuntimeError as e:
        estado, detalhe, resolver = FALTA, str(e).lstrip("⛔❌ "), ""
    p.itens.append(Item(nome, estado, detalhe, resolver))
    return estado != FALTA


def _conexao() -> Tuple[str, str, str]:
    if conector.conexao_atual() is None and not conector.listar_instancias():
        return FALTA, "não está aberto", "abrir o Profit Pro e fazer login"
    conn = conector.exigir_conexao()
    v = re.search(r"\d+(?:\.\d+){2,}", conn.titulo)
    versao = v.group() if v else "desconhecida"
    if versao != VERSAO_TESTADA:
        return AVISO, f"versão {versao}; testado só na {VERSAO_TESTADA}, a leitura pode falhar", ""
    return OK, f"conectado, versão {versao}", ""


def _tela(conn: ConexaoProfit) -> Tuple[str, str, str]:
    if tela_bloqueada():
        return FALTA, "Windows bloqueado", "desbloquear o Windows e deixar assim durante o teste"
    if ctypes.windll.user32.IsIconic(conn.hwnd_principal):
        return FALTA, "Profit minimizado", "restaurar a janela do Profit"
    e = dpi.escala(conn.hwnd_principal)
    if dpi.nivel_janela(conn.hwnd_principal) != 0 and e != 100:
        # esta versão do Profit se desenha na escala do Windows: as medidas não servem
        return (FALTA, f"este Profit se ajusta à escala do Windows ({e}%) e não sei ler a tela "
                "assim", "pôr a escala do Windows em 100% em Configurações → Sistema → Tela")
    if dpi.nivel_atual() != 0 and e != 100:
        return (FALTA, f"escala do Windows em {e}% e o servidor abriu em modo incompatível",
                "reiniciar o servidor MCP ou pôr a escala do Windows em 100%")
    return OK, f"escala do Windows em {e}%" if e != 100 else "", ""


def _ocr(conn: ConexaoProfit) -> Tuple[str, str, str]:
    from PIL import Image, ImageDraw, ImageFont
    from .ocr import ler_palavras_imagem
    img = Image.new("RGB", (260, 50), "white")
    ImageDraw.Draw(img).text((15, 8), "Replay 2026", fill="black",
                             font=ImageFont.load_default(size=26))
    lido = " ".join(p.texto for p in ler_palavras_imagem(img, 2) or [])
    if "Replay" not in lido:
        return (FALTA, "o OCR do Windows não leu o texto de teste",
                "instalar o pacote de idioma Português (Brasil) com OCR em Configurações → "
                "Hora e idioma → Idioma")
    return OK, "", ""


def _conta(conn: ConexaoProfit) -> Tuple[str, str, str]:
    from .contas import carregar, ha_lista
    from .estado import exigir_modo_seguro
    try:
        e = exigir_modo_seguro(conn)
    except RuntimeError as erro:
        return (FALTA, str(erro).lstrip("⛔ "),
                "selecionar a conta Simulador na boleta do Profit")
    if not ha_lista(carregar()):
        return AVISO, f"{e.modo}; nenhuma conta cadastrada na lista de permitidas (opcional)", ""
    return OK, f"{e.modo}, conta {e.conta_apelido or 'não lida'}", ""


def _caixas(conn: ConexaoProfit) -> Tuple[str, str, str]:
    from .automacao import _NUM_CONTA
    from .ocr import ler_texto
    from .relatorio import _caixas_profit, _dialogos
    from .replay import fechar_aviso_requisitar
    fechar_aviso_requisitar(conn)
    abertas = _caixas_profit(conn) or _dialogos(conn)
    if not abertas:
        return OK, "", ""
    t = _NUM_CONTA.sub("<número>", " ".join((ler_texto(abertas[0]) or "").split()))[:200]
    return FALTA, f"aviso aberto no Profit: '{t or 'texto ilegível'}'", "ler e responder o aviso"


def _sobra_de_job(horario: Optional[str]) -> bool:
    """O replay pausado é o que o último teste do MCP deixou ao terminar? (já exportado, ou
    cancelado a pedido). O relógio igual mostra que ninguém continuou dele à mão."""
    from ..jobs.replay_dia import ultimo
    j = ultimo(com_horario=True)  # um job que falhou antes do play não mexeu no replay
    return bool(j and horario and j.status in ("concluido", "cancelado") and j.horario == horario)


def _replay(conn: ConexaoProfit, descartar: bool) -> Tuple[str, str, str]:
    from .replay import SEM_DADOS, abrir_painel, finalizar_replay, ler_estado_replay
    if not abrir_painel(conn).visivel:
        return FALTA, "o painel não abriu", "abrir o painel de Replay no Profit"
    e = ler_estado_replay(conn)
    if e.progresso == SEM_DADOS:
        return OK, "", ""
    # "Pronto" = carregado e nunca iniciado: nada a perder
    if not e.em_execucao and (e.progresso == "Pronto" or descartar or _sobra_de_job(e.horario)):
        finalizar_replay(conn)
        return OK, "o replay que estava carregado foi finalizado", ""
    if e.em_execucao:
        return (FALTA, f"já há um replay rodando ({e.horario})",
                "esperar o replay atual terminar ou pausá-lo")
    return (FALTA, f"há um replay pausado em {e.horario} que seria perdido",
            "confirmar se pode descartar o replay atual (descartar_replay=True)")


def _relatorio(p: Preparo, conn: ConexaoProfit) -> Tuple[str, str, str]:
    from .relatorio import CERTA, OUTRA, abrir_relatorio, carteira_do_relatorio
    if p.estrategia:  # o job abre o relatório pela instância, já na carteira certa
        return OK, "aberto pela automação no fim de cada dia, na carteira dela", ""
    if True:
        abrir_relatorio(conn)
        return OK, "aberto", ""
    situacao, nome = carteira_do_relatorio(p.estrategia, p.nomes, conn)
    if situacao == CERTA:
        return OK, f"na carteira {nome}", ""
    if situacao == OUTRA:
        return (FALTA, f"está na carteira {nome}; o teste de {p.estrategia} sairia vazio",
                f"escolher '{p.estrategia}' no seletor de conta do Relatório de Performance")
    return (AVISO, f"não reconheci a carteira selecionada. Se não for a de {p.estrategia}, o "
            "teste para no fim do primeiro dia e avisa", "")


@dataclass
class _Achado:
    ativo: str = ""
    erro: str = ""
    resolver: str = ""
    sugestao: str = ""


def _ativo_da_automacao(conn: ConexaoProfit, nome: str, dias: Sequence[date],
                        limpo: Callable[[str], str]) -> _Achado:
    """Ativo da instância [R] da estratégia. Com várias instâncias, a raiz que tiver os
    contratos das datas; se WIN e WDO servirem, quem escolhe é o usuário."""
    from .automacao import _instancia
    try:
        return _Achado(ativo=limpo(_instancia(conn, nome, "")[2].ativo))
    except RuntimeError as e:
        erro = str(e)
    if "não tem instância" in erro:
        return _Achado(erro=erro, sugestao=ativos_dos_dias("WIN", dias)[dias[0]])
    if "mais de uma" not in erro:
        return _Achado(erro=erro)
    servem = []
    for raiz in ("WIN", "WDO", "IND", "DOL"):
        try:
            for a in set(ativos_dos_dias(raiz, dias).values()):
                _instancia(conn, nome, a)
            servem.append(raiz)
        except RuntimeError:
            pass
    if len(servem) == 1:
        return _Achado(ativo=ativos_dos_dias(servem[0], dias)[dias[0]])
    if servem:
        return _Achado(erro=f"tem instância de {' e de '.join(servem)}",
                       resolver=f"dizer em qual ativo testar (ativo='{servem[0]}' ou "
                                f"'{servem[1]}')")
    return _Achado(erro=erro)


def _estrategia(p: Preparo, conn: ConexaoProfit, pedido: str, ativo: str,
                dias: Sequence[date], criar: bool = False) -> Tuple[str, str, str]:
    from .automacao import _instancia, listar_automacoes, resultado_instancia, tem_posicao
    p.nomes = [a.nome for a in listar_automacoes(conn)]
    p.estrategia = escolher_nome(pedido, p.nomes)
    limpo = lambda s: s.upper().replace("[R]", "").strip()
    pode_criar = criar

    def criar(*ativos: str) -> str:
        lista = [f"[R]{a}" for a in ativos]
        quais = lista[0] if len(lista) == 1 else ", ".join(lista[:-1]) + " e " + lista[-1]
        return (f"criar no Profit a automação de '{p.estrategia}' "
                f"{'no ativo' if len(lista) == 1 else 'em cada um destes ativos:'} {quais}, "
                "em conta Simulador")
    if ativo:  # contrato escrito por extenso é respeitado; raiz (WDO) segue a data
        from .replay import RAIZES
        pedido = limpo(ativo)
        p.ativos = (ativos_dos_dias(pedido, dias) if pedido in RAIZES
                    else {d: pedido for d in dias})
    else:
        achado = _ativo_da_automacao(conn, p.estrategia, dias or [date.today()], limpo)
        if not achado.ativo:
            return FALTA, achado.erro, achado.resolver or (
                criar(achado.sugestao + " (ou no ativo que ela usa)") if achado.sugestao else "")
        p.ativos = ativos_dos_dias(achado.ativo, dias)
    nomes = sorted(set(p.ativos.values()), key=lambda a: min(
        d for d, x in p.ativos.items() if x == a)) or [""]
    faltam, leituras = [], {}
    for a in nomes:
        try:
            leituras[a] = resultado_instancia(p.estrategia, a, conn)
        except RuntimeError as e:
            if "não tem instância" not in str(e):
                return FALTA, str(e), ""
            faltam.append(a)
    if faltam and pode_criar:  # duplica a instância [R] que já existe, contrato a contrato
        from .automacao import criar_instancia_replay, resultado_instancia as ler
        for a in list(faltam):
            primeiro = min(d for d, x in p.ativos.items() if x == a).strftime("%d/%m/%Y")
            try:
                criar_instancia_replay(p.estrategia, a, primeiro, conn)
                leituras[a] = ler(p.estrategia, a, conn)
                faltam.remove(a)
                p.criadas.append(a)
            except RuntimeError as e:
                return FALTA, f"não consegui criar [R]{a}: {e}", ""
    if faltam:  # todos de uma vez: o usuário cria tudo antes de chamar de novo
        dias = lambda a: sum(x == a for x in p.ativos.values())
        return (FALTA, "faltam automações de Replay: " + ", ".join(
                    f"[R]{a} ({dias(a)} pregão(ões))" for a in faltam),
                criar(*faltam) + " (ou autorizar que eu crie, com criar_automacoes=True)")
    for a, palavras in leituras.items():
        if tem_posicao(palavras):
            return (FALTA, f"a instância [R]{a} está com posição aberta",
                    f"zerar no Profit a posição de '{p.estrategia}' no Replay")
    criadas = f"; criei {', '.join('[R]' + a for a in p.criadas)}" if p.criadas else ""
    return (OK, f"{p.estrategia}" + (f" em {', '.join('[R]' + a for a in nomes)}" if dias else "")
            + criadas, "")


def preparar(estrategia: str = "", dias: Sequence[date] = (), ativo: str = "",
             descartar_replay: bool = False, criar_automacoes: bool = False) -> Preparo:
    """Roda as checagens na ordem; para nas que tornam as seguintes inúteis."""
    p = Preparo()
    if not _item(p, "Profit", _conexao):
        return p
    conn = conector.exigir_conexao()
    if not _item(p, "Tela", lambda: _tela(conn)) or not _item(p, "OCR", lambda: _ocr(conn)):
        return p
    if not _item(p, "Avisos do Profit", lambda: _caixas(conn)):
        return p
    if not _item(p, "Conta de simulação", lambda: _conta(conn)):
        return p
    _item(p, "Painel de Replay", lambda: _replay(conn, descartar_replay))
    if estrategia:
        _item(p, "Estratégia", lambda: _estrategia(p, conn, estrategia, ativo, dias,
                                                   criar_automacoes))
    _item(p, "Relatório de Performance", lambda: _relatorio(p, conn))
    return p
