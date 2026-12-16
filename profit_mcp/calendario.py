"""Pregões da B3: dias úteis menos os feriados em que não há negociação."""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from typing import List, Optional, Set


def _pascoa(ano: int) -> date:
    a, b, c = ano % 19, ano // 100, ano % 100
    d, e = divmod(b, 4)
    g = (8 * b + 13) // 25
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    m = (32 + 2 * e + 2 * i - h - k) % 7
    n = (a + 11 * h + 22 * m) // 451
    mes, dia = divmod(h + m - 7 * n + 114, 31)
    return date(ano, mes, dia + 1)


def feriados(ano: int) -> Set[date]:
    """Dias sem pregão. Não cobre fechamentos extraordinários."""
    fixos = [(1, 1), (4, 21), (5, 1), (9, 7), (10, 12), (11, 2), (11, 15),
             (12, 24), (12, 25), (12, 31)]
    if ano >= 2024:  # Consciência Negra virou feriado nacional
        fixos.append((11, 20))
    p = _pascoa(ano)
    moveis = [p + timedelta(days=n) for n in (-48, -47, -2, 60)]  # Carnaval, Paixão, Corpus
    return {date(ano, m, d) for m, d in fixos} | set(moveis)


def eh_pregao(d: date) -> bool:
    return d.weekday() < 5 and d not in feriados(d.year)


def pregoes(inicio: date, fim: date) -> List[date]:
    return [d for n in range((fim - inicio).days + 1)
            if eh_pregao(d := inicio + timedelta(days=n))]


def ultimo_pregao(antes_de: date) -> date:
    d = antes_de - timedelta(days=1)
    while not eh_pregao(d):
        d -= timedelta(days=1)
    return d


def ler_data(texto: str) -> date:
    """dd/mm/aaaa ou aaaa-mm-dd."""
    t = texto.strip()
    formato = "%Y-%m-%d" if re.fullmatch(r"\d{4}-\d{2}-\d{2}", t) else "%d/%m/%Y"
    try:
        return datetime.strptime(t, formato).date()
    except ValueError:
        raise RuntimeError(f"Data inválida '{texto}': use dd/mm/aaaa")


def periodo(inicio: str = "", fim: str = "", hoje: Optional[date] = None) -> List[date]:
    """Pregões pedidos. Vazio = o último pregão encerrado; só início = um dia."""
    hoje = hoje or date.today()
    if not inicio and not fim:
        return [ultimo_pregao(hoje)]
    d0 = ler_data(inicio or fim)
    d1 = ler_data(fim) if fim else d0
    if d0 > d1:
        raise RuntimeError("O início é depois do fim")
    if d1 >= hoje:
        raise RuntimeError("O período precisa terminar antes de hoje (pregão já encerrado)")
    dias = pregoes(d0, d1)
    if not dias:
        raise RuntimeError("Não há pregão da B3 nesse período (fim de semana ou feriado)")
    return dias
