"""Leitor de CSV de relatório de operações do Profit (Books e LVL).

Dois layouts, um leitor. Dados pessoais (Conta, Titular) nunca são lidos.
Lógica portada do Hermes Quant Lab (engine/planilhas/leitor.py e
engine/mesa/importador_profit.py).
"""
from __future__ import annotations

import csv
import hashlib
import io
import re
import unicodedata
from dataclasses import dataclass
from datetime import date, datetime, time
from decimal import Decimal, InvalidOperation
from typing import Dict, List, Optional, Sequence, Tuple, Union

MAX_OBSERVACAO = 500

APELIDOS: Dict[str, Tuple[str, ...]] = {
    "data": ("data", "dia", "date", "datapregao", "pregao"),
    "entrada": ("entrada", "abertura", "horaentrada", "datahoraentrada", "horarioentrada",
                "horaabertura", "inicio", "entry", "entrytime"),
    "saida": ("saida", "fechamento", "horasaida", "datahorasaida", "horariosaida",
              "horafechamento", "fim", "exit", "exittime"),
    "ativo": ("ativo", "papel", "simbolo", "symbol", "ticker", "contrato"),
    "lado": ("lado", "side", "direcao", "sentido", "cv", "posicao"),
    "qtd": ("qtd", "quantidade", "contratos", "qtdcompra", "qty", "lote", "lotes"),
    "preco_entrada": ("precoentrada", "precodeentrada", "pentrada", "entryprice"),
    "preco_saida": ("precosaida", "precodesaida", "psaida", "exitprice"),
    "preco_compra": ("precocompra",),
    "preco_venda": ("precovenda",),
    "resultado": ("resultado", "resultadors", "resultadobruto", "resultadoliquido", "res",
                  "resoperacao", "pnl", "lucro", "lucroprejuizo", "financeiro", "liquido",
                  "bruto", "ganho", "profit", "rs", "valor"),
    "custos": ("custos", "custo", "comissoes", "comissao", "taxas", "corretagem",
               "emolumentos", "custosrs", "fees"),
    "observacao": ("observacao", "observacoes", "obs", "nota", "notas", "comentario",
                   "comentarios", "notes"),
    "total": ("total",),
}

_LADO = {
    "c": "C", "compra": "C", "comprado": "C", "buy": "C", "long": "C", "l": "C", "b": "C",
    "v": "V", "venda": "V", "vendido": "V", "sell": "V", "short": "V", "s": "V",
}
_FORMATOS_DATA = ("%d/%m/%Y", "%d/%m/%y", "%Y-%m-%d", "%d-%m-%Y", "%d.%m.%Y")
_FORMATOS_HORA = ("%H:%M:%S", "%H:%M")
_NUMERO = re.compile(r"[+-]?\d+(\.\d+)?")
_PONTO_DECIMAL = re.compile(r"\.\d{1,2}$|\.\d{4,}$")
_CAMPOS_NUMERICOS = ("qtd", "preco_entrada", "preco_saida", "preco_compra", "preco_venda",
                     "resultado", "custos", "total")


class CSVInvalido(ValueError):
    pass


@dataclass(frozen=True)
class Operacao:
    linha: int
    data: date
    entrada: Optional[datetime]
    saida: Optional[datetime]
    ativo: Optional[str]
    lado: Optional[str]
    qtd: Optional[Decimal]
    preco_entrada: Optional[Decimal]
    preco_saida: Optional[Decimal]
    resultado: Decimal
    custos: Decimal
    observacao: str


@dataclass(frozen=True)
class LeituraRelatorio:
    formato: str
    descricao: str
    lote: str
    colunas: Tuple[Tuple[str, str], ...]
    ignoradas: Tuple[str, ...]
    operacoes: Tuple[Operacao, ...]
    erros: Tuple[Tuple[int, str], ...]
    avisos: Tuple[str, ...]


def normalizar(s: str) -> str:
    sem_acento = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]", "", sem_acento.lower())


def decodificar(conteudo: Union[bytes, str]) -> str:
    if isinstance(conteudo, str):
        return conteudo.lstrip("﻿")
    try:
        return conteudo.decode("utf-8-sig")
    except UnicodeDecodeError:
        pass
    try:
        return conteudo.decode("cp1252")
    except UnicodeDecodeError:
        return conteudo.decode("latin-1")


def numero(texto: str, modo: str) -> Optional[Decimal]:
    s = texto.strip().replace("R$", "").replace("\xa0", "").replace(" ", "")
    if s in ("", "-", "–"):
        return None
    negativo = s.startswith("(") and s.endswith(")")
    if negativo:
        s = s[1:-1]
    s = s.replace(".", "").replace(",", ".") if modo == "br" else s.replace(",", "")
    if not _NUMERO.fullmatch(s):
        raise ValueError(f"número inválido: {texto.strip()!r}")
    try:
        d = Decimal(s)
    except InvalidOperation:
        raise ValueError(f"número inválido: {texto.strip()!r}") from None
    return -d if negativo else d


def _data(s: str) -> date:
    for f in _FORMATOS_DATA:
        try:
            return datetime.strptime(s, f).date()
        except ValueError:
            continue
    raise ValueError(f"data inválida: {s!r}")


def _hora(s: str) -> time:
    s = s.split(".")[0] if s.count(":") >= 1 else s
    for f in _FORMATOS_HORA:
        try:
            return datetime.strptime(s, f).time()
        except ValueError:
            continue
    raise ValueError(f"hora inválida: {s!r}")


def _data_hora(s: str) -> Tuple[Optional[date], Optional[time]]:
    s = s.strip()
    if not s:
        return None, None
    partes = s.replace("T", " ").split()
    if len(partes) == 1:
        return (None, _hora(partes[0])) if ":" in partes[0] else (_data(partes[0]), None)
    if len(partes) == 2:
        return _data(partes[0]), _hora(partes[1])
    raise ValueError(f"data/hora inválida: {s!r}")


def _separador(linha: str) -> Optional[str]:
    contagem = {sep: linha.count(sep) for sep in ("\t", ";", ",")}
    sep = max(contagem, key=lambda k: contagem[k])
    return sep if contagem[sep] > 0 else None


def _celulas(linha: str, sep: str) -> List[str]:
    return next(csv.reader([linha], delimiter=sep), [])


def _mapear(cabecalho: Sequence[str]) -> Dict[str, int]:
    mapa: Dict[str, int] = {}
    for i, c in enumerate(cabecalho):
        if "%" in c:
            continue
        n = normalizar(c)
        for campo, nomes in APELIDOS.items():
            if n in nomes and campo not in mapa:
                mapa[campo] = i
                break
    return mapa


def _achar_cabecalho(linhas: Sequence[str]) -> Tuple[int, str, List[str], Dict[str, int]]:
    for i, l in enumerate(linhas[:40]):
        sep = _separador(l)
        if sep is None:
            continue
        cab = [c.strip() for c in _celulas(l, sep)]
        mapa = _mapear(cab)
        if "resultado" in mapa and {"data", "entrada", "saida"} & mapa.keys():
            return i, sep, cab, mapa
    raise CSVInvalido(
        "não achei o cabeçalho: o CSV precisa de uma coluna de resultado "
        "e uma de data/entrada/saída")


def _modo_decimal(sep: str, linhas_dados: Sequence[List[str]], mapa: Dict[str, int]) -> str:
    if sep == ",":
        return "us"
    idx = [mapa[c] for c in _CAMPOS_NUMERICOS if c in mapa]
    celulas = [row[i].strip() for row in linhas_dados for i in idx if i < len(row)]
    if any("," in c for c in celulas):
        return "br"
    if any(_PONTO_DECIMAL.search(c) for c in celulas):
        return "us"
    return "br"


def _lado(s: str) -> Optional[str]:
    if not s.strip():
        return None
    lado = _LADO.get(normalizar(s))
    if lado is None:
        raise ValueError(f"lado desconhecido: {s.strip()!r}")
    return lado


class OperacaoAberta(ValueError):
    """Posição ainda aberta no fim do export (Fechamento "-"): não é operação fechada."""


def _parse_linha(n: int, row: List[str], mapa: Dict[str, int],
                 modo: str) -> Tuple[Operacao, Optional[Decimal]]:
    def cel(campo: str) -> str:
        i = mapa.get(campo)
        return row[i].strip() if i is not None and i < len(row) else ""

    if "saida" in mapa and cel("entrada") and cel("saida") in ("-", ""):
        raise OperacaoAberta(f"operação aberta em {cel('entrada')} sem fechamento "
                             f"(resultado parcial {cel('resultado') or '?'})")

    dia = _data(cel("data")) if cel("data") else None
    d_ent, h_ent = _data_hora(cel("entrada"))
    d_sai, h_sai = _data_hora(cel("saida"))
    dia = dia or d_sai or d_ent
    if dia is None:
        raise ValueError("sem data")
    entrada = datetime.combine(d_ent or dia, h_ent) if h_ent else None
    saida = datetime.combine(d_sai or dia, h_sai) if h_sai else None
    if entrada and saida and saida < entrada:
        raise ValueError("saída antes da entrada")
    lado = _lado(cel("lado"))
    qtd = numero(cel("qtd"), modo)
    if qtd is not None and qtd <= 0:
        raise ValueError("quantidade tem de ser maior que zero")
    if "preco_compra" in mapa and "preco_venda" in mapa:
        compra = numero(cel("preco_compra"), modo)
        venda = numero(cel("preco_venda"), modo)
        if lado == "C":
            p_ent, p_sai = compra, venda
        elif lado == "V":
            p_ent, p_sai = venda, compra
        else:
            p_ent = p_sai = None
    else:
        p_ent = numero(cel("preco_entrada"), modo)
        p_sai = numero(cel("preco_saida"), modo)
    resultado = numero(cel("resultado"), modo)
    if resultado is None:
        raise ValueError("sem resultado")
    custos = numero(cel("custos"), modo)
    ativo = cel("ativo").removeprefix("[R]").strip() or None
    total = numero(cel("total"), modo) if "total" in mapa else None
    return Operacao(
        linha=n, data=dia, entrada=entrada, saida=saida, ativo=ativo, lado=lado,
        qtd=qtd, preco_entrada=p_ent, preco_saida=p_sai, resultado=resultado,
        custos=abs(custos) if custos is not None else Decimal("0"),
        observacao=cel("observacao")[:MAX_OBSERVACAO]), total


def ler(conteudo: Union[bytes, str]) -> LeituraRelatorio:
    linhas = decodificar(conteudo).splitlines()
    idx, sep, cab, mapa = _achar_cabecalho(linhas)
    profit = ({"ativo", "entrada", "saida", "lado", "preco_compra", "preco_venda"} <= mapa.keys()
              and any(c.startswith("Res. Opera") for c in cab))

    leitor = csv.reader(io.StringIO("\n".join(linhas[idx:])), delimiter=sep)
    next(leitor)
    registros: List[Tuple[int, List[str]]] = []
    for row in leitor:
        if any(c.strip() for c in row):
            registros.append((idx + leitor.line_num, row))
    modo = "br" if profit else _modo_decimal(sep, [r for _, r in registros], mapa)

    ok: List[Operacao] = []
    erros: List[Tuple[int, str]] = []
    avisos: List[str] = []
    acumulado = Decimal("0")
    for n, row in registros:
        try:
            operacao, total = _parse_linha(n, row, mapa, modo)
        except OperacaoAberta as e:
            avisos.append(f"linha {n}: {e} — ignorada")
            continue
        except ValueError as e:
            erros.append((n, str(e)))
            continue
        ok.append(operacao)
        acumulado += operacao.resultado
        if profit and total is not None and total != acumulado \
                and not any("diverge" in a for a in avisos):
            avisos.append(
                f"linha {n}: soma acumulada ({acumulado}) diverge da coluna Total "
                f"({total}) — arquivo pode estar cortado ou editado")
    if not ok and not erros:
        abertas = [a for a in avisos if "operação aberta" in a]
        if abertas:
            raise CSVInvalido(f"só há operação em aberto ({abertas[0]})")
        raise CSVInvalido("nenhuma linha de resultado depois do cabeçalho")

    if profit:
        layout = "LVL" if "Subconta" in cab else "Books"
        descricao = f"Relatório de operações do Profit (layout {layout})"
    else:
        nome_sep = {";": "ponto e vírgula", "\t": "tabulação", ",": "vírgula"}
        descricao = (f"Planilha CSV (separador {nome_sep[sep]}, decimal "
                     f"{'vírgula' if modo == 'br' else 'ponto'})")
    usados = set(mapa.values())
    corpo = "\n".join(l for l in linhas[idx:] if l.strip())
    return LeituraRelatorio(
        formato="profit" if profit else "planilha",
        descricao=descricao,
        lote=hashlib.sha256(corpo.encode("utf-8")).hexdigest()[:16],
        colunas=tuple((campo, cab[i]) for campo, i in sorted(mapa.items(), key=lambda kv: kv[1])),
        ignoradas=tuple(c for i, c in enumerate(cab) if i not in usados and c),
        operacoes=tuple(ok), erros=tuple(erros), avisos=tuple(avisos))
