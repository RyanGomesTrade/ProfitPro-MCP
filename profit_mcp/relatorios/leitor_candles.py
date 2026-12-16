"""Leitor de CSV de candles exportados pelo Profit.

Formato: ativo;dd/mm/aaaa;hh:mm:ss;Abertura;Máximo;Mínimo;Fechamento;Volume;Quantidade
Decimal com vírgula, latin-1, mais recente primeiro.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import List, Tuple, Union

from .leitor_operacoes import decodificar


class CandleCSVInvalido(ValueError):
    pass


@dataclass(frozen=True)
class Candle:
    ativo: str
    timestamp: datetime
    abertura: Decimal
    maxima: Decimal
    minima: Decimal
    fechamento: Decimal
    volume: Decimal
    negocios: int


@dataclass(frozen=True)
class LeituraCandles:
    ativo: str
    timeframe: str
    total: int
    inicio: datetime
    fim: datetime
    lote: str
    candles: Tuple[Candle, ...]


def _numero_br(s: str) -> Decimal:
    return Decimal(s.strip().replace(".", "").replace(",", "."))


def ler(conteudo: Union[bytes, str, Path]) -> LeituraCandles:
    if isinstance(conteudo, Path):
        conteudo = conteudo.read_bytes()
    texto = decodificar(conteudo)
    linhas = texto.splitlines()

    velas: List[Candle] = []
    for linha in linhas:
        c = linha.split(";")
        if len(c) < 7 or "/" not in c[1]:
            continue
        try:
            ts = datetime.strptime(c[1].strip() + " " + c[2].strip(), "%d/%m/%Y %H:%M:%S")
            o = _numero_br(c[3])
            h = _numero_br(c[4])
            l = _numero_br(c[5])
            f = _numero_br(c[6])
            vol = _numero_br(c[7]) if len(c) > 7 and c[7].strip() else Decimal(0)
            neg = int(c[8].replace(".", "").replace(",", "").strip()) if len(c) > 8 and c[8].strip() else 0
        except (ValueError, IndexError):
            continue
        velas.append(Candle(
            ativo=c[0].strip(),
            timestamp=ts, abertura=o, maxima=h, minima=l, fechamento=f,
            volume=vol, negocios=neg))

    if not velas:
        raise CandleCSVInvalido("nenhum candle válido no arquivo")

    velas.sort(key=lambda v: v.timestamp)
    ativo = velas[0].ativo

    if len(velas) >= 2:
        deltas = [(velas[i].timestamp - velas[i - 1].timestamp).total_seconds()
                  for i in range(1, min(len(velas), 20))]
        mediana = sorted(deltas)[len(deltas) // 2]
        tf_map = {10: "10s", 60: "1min", 300: "5min", 600: "10min", 900: "15min",
                  1200: "20min", 1800: "30min", 3600: "60min", 86400: "diário"}
        mais_perto = min(tf_map, key=lambda k: abs(k - mediana))
        timeframe = tf_map[mais_perto]
    else:
        timeframe = "desconhecido"

    lote = hashlib.sha256(texto.encode("utf-8")).hexdigest()[:16]
    return LeituraCandles(
        ativo=ativo, timeframe=timeframe, total=len(velas),
        inicio=velas[0].timestamp, fim=velas[-1].timestamp,
        lote=lote, candles=tuple(velas))
