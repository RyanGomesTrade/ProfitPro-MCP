"""Cálculo de métricas de trading a partir de uma lista de resultados."""
from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import Decimal
from typing import Dict, List, Optional, Sequence, Tuple

ZERO = Decimal("0")


def calcular(dados: Sequence[Tuple[str, Decimal]],
             capital: Optional[Decimal] = None) -> Dict[str, object]:
    """capital: saldo inicial. Sem ele não há drawdown em %: sobre o lucro acumulado o
    número passa de 100% e não diz nada."""
    if capital is not None and capital <= ZERO:
        raise ValueError("capital deve ser maior que zero")
    if not dados:
        return {"erro": "sem dados"}

    resultados = [r for _, r in dados]
    total = sum(resultados)
    n = len(resultados)
    ganhos = [r for r in resultados if r > ZERO]
    perdas = [r for r in resultados if r < ZERO]

    por_dia: Dict[str, List[Decimal]] = defaultdict(list)
    for d, r in dados:
        por_dia[d].append(r)
    dias_resultado = {d: sum(rs) for d, rs in por_dia.items()}

    dias_positivos = [v for v in dias_resultado.values() if v > ZERO]
    dias_negativos = [v for v in dias_resultado.values() if v < ZERO]

    curva = []
    acum = ZERO
    pico = ZERO
    max_dd = ZERO
    max_dd_pct = ZERO
    for r in resultados:
        acum += r
        curva.append(acum)
        if acum > pico:
            pico = acum
        dd = pico - acum
        if dd > max_dd:
            max_dd = dd
        if capital is not None:
            dd_pct = dd / (capital + pico) * 100
            if dd_pct > max_dd_pct:
                max_dd_pct = dd_pct

    seqs_ganho, seqs_perda = _sequencias(resultados)

    media_ganho = sum(ganhos) / len(ganhos) if ganhos else ZERO
    media_perda = sum(perdas) / len(perdas) if perdas else ZERO
    payoff = abs(media_ganho / media_perda) if media_perda != ZERO else ZERO
    taxa_acerto = Decimal(len(ganhos)) / Decimal(n) * 100

    # empate não é perda: usar 1 - taxa_acerto inflava o peso da perda média
    expectativa = (Decimal(len(ganhos)) / n * media_ganho +
                   Decimal(len(perdas)) / n * media_perda)

    fator_lucro = abs(sum(ganhos) / sum(perdas)) if perdas else Decimal("inf")

    return {
        "total_operacoes": n,
        "resultado_liquido": _fmt(total),
        "media_por_operacao": _fmt(total / n),
        "ganhos": len(ganhos),
        "perdas": len(perdas),
        "empates": n - len(ganhos) - len(perdas),
        "taxa_acerto_%": _fmt(taxa_acerto),
        "media_ganho": _fmt(media_ganho),
        "media_perda": _fmt(media_perda),
        "maior_ganho": _fmt(max(ganhos)) if ganhos else "0",
        "maior_perda": _fmt(min(perdas)) if perdas else "0",
        "payoff": _fmt(payoff),
        "fator_lucro": _fmt(fator_lucro) if fator_lucro != Decimal("inf") else "∞",
        "expectativa_por_op": _fmt(expectativa),
        "max_drawdown_R$": _fmt(max_dd),
        "max_drawdown_%": _fmt(max_dd_pct) if capital is not None else "informe o capital",
        "max_sequencia_ganhos": seqs_ganho,
        "max_sequencia_perdas": seqs_perda,
        "total_dias": len(dias_resultado),
        "dias_positivos": len(dias_positivos),
        "dias_negativos": len(dias_negativos),
        "melhor_dia": _fmt(max(dias_resultado.values())),
        "pior_dia": _fmt(min(dias_resultado.values())),
        "curva_acumulada": [str(v) for v in curva],
    }


def comparar(lista_metricas: List[Dict[str, object]],
             nomes: List[str]) -> List[Dict[str, object]]:
    campos = ["resultado_liquido", "total_operacoes", "taxa_acerto_%",
              "payoff", "fator_lucro", "max_drawdown_R$", "expectativa_por_op",
              "total_dias", "melhor_dia", "pior_dia"]
    tabela = []
    for campo in campos:
        linha = {"metrica": campo}
        for nome, m in zip(nomes, lista_metricas):
            linha[nome] = m.get(campo, "—")
        tabela.append(linha)
    return tabela


def _sequencias(resultados: Sequence[Decimal]) -> Tuple[int, int]:
    max_g = max_p = g = p = 0
    for r in resultados:
        if r > ZERO:
            g += 1
            p = 0
        elif r < ZERO:
            p += 1
            g = 0
        else:
            g = p = 0
        max_g = max(max_g, g)
        max_p = max(max_p, p)
    return max_g, max_p


def _fmt(v: Decimal) -> str:
    return str(v.quantize(Decimal("0.01")))
