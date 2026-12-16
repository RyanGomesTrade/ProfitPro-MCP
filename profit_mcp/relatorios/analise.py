"""Onde a estratégia ganha e perde: horário, dia, lado, quantidade, duração, concentração.

Só descreve o que está no banco. Grupo com poucas operações ou poucos dias sai marcado:
a diferença pode ser acaso.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Callable, Dict, List, Optional, Sequence

ZERO = Decimal("0")
MIN_OPS = 20
MIN_DIAS = 5
SEMANA = ("Segunda", "Terça", "Quarta", "Quinta", "Sexta", "Sábado", "Domingo")
FAIXAS = ((1, "até 1 min"), (5, "1 a 5 min"), (15, "5 a 15 min"), (60, "15 a 60 min"),
          (240, "1 a 4 h"), (float("inf"), "mais de 4 h"))
SEM_DADO = "sem horário"


def minutos(op: Dict[str, Any]) -> Optional[float]:
    """Duração em minutos, ou None se faltar entrada ou saída."""
    try:
        d = datetime.fromisoformat(op["saida"]) - datetime.fromisoformat(op["entrada"])
    except (KeyError, TypeError, ValueError):
        return None
    return d.total_seconds() / 60 if d.total_seconds() >= 0 else None


def _faixa(m: Optional[float]) -> str:
    return SEM_DADO if m is None else next(nome for lim, nome in FAIXAS if m <= lim)


def _hora(op: Dict[str, Any]) -> str:
    try:
        return f"{datetime.fromisoformat(op['entrada']).hour:02d}h"
    except (KeyError, TypeError, ValueError):
        return SEM_DADO


def _qtd(op: Dict[str, Any]) -> Optional[Decimal]:
    return Decimal(op["qtd"]) if op.get("qtd") else None


def agrupar(ops: Sequence[Dict[str, Any]], chave: Callable[[Dict[str, Any]], Any],
            ordem: Optional[Sequence[Any]] = None) -> List[Dict[str, Any]]:
    grupos: Dict[Any, List[Dict[str, Any]]] = defaultdict(list)
    for op in ops:
        grupos[chave(op)].append(op)
    if ordem is None:
        chaves = sorted(grupos)
    else:
        chaves = [k for k in ordem if k in grupos] + [k for k in grupos if k not in ordem]
    linhas = []
    for k in chaves:
        rs = [Decimal(o["resultado"]) for o in grupos[k]]
        dias = len({o["data"] for o in grupos[k]})
        linhas.append({
            "grupo": str(k), "operacoes": len(rs), "dias": dias, "resultado": sum(rs, ZERO),
            "media": sum(rs, ZERO) / len(rs),
            "acerto": Decimal(sum(r > ZERO for r in rs)) / len(rs) * 100,
            "pior": min(rs),
            "pouca_amostra": len(rs) < MIN_OPS or dias < MIN_DIAS,
        })
    return linhas


def analisar(ops: Sequence[Dict[str, Any]], custo_contrato: Decimal = ZERO,
             minutos_longa: float = 60) -> Dict[str, Any]:
    """
    Args:
        ops: Operações do banco (data, entrada, saida, lado, qtd, resultado).
        custo_contrato: Custo de ida e volta por contrato, em R$.
        minutos_longa: A partir de quantos minutos a operação conta como longa.
    """
    if not ops:
        return {"erro": "sem dados"}
    if custo_contrato < ZERO or minutos_longa <= 0:
        raise ValueError("custo_contrato não pode ser negativo e minutos_longa deve ser > 0")
    total = sum((Decimal(o["resultado"]) for o in ops), ZERO)
    ganho_bruto = sum((Decimal(o["resultado"]) for o in ops if Decimal(o["resultado"]) > 0), ZERO)
    perda_bruta = sum((Decimal(o["resultado"]) for o in ops if Decimal(o["resultado"]) < 0), ZERO)

    por_dia: Dict[str, Decimal] = defaultdict(lambda: ZERO)
    for o in ops:
        por_dia[o["data"]] += Decimal(o["resultado"])
    dias = sorted(por_dia.items(), key=lambda x: x[1])
    piores = sorted((o for o in ops if Decimal(o["resultado"]) < 0),
                    key=lambda o: Decimal(o["resultado"]))[:5]
    soma_piores = sum((Decimal(o["resultado"]) for o in piores), ZERO)

    longas = [o for o in ops if (minutos(o) or 0) >= minutos_longa]
    curtas = [o for o in ops if minutos(o) is not None and minutos(o) < minutos_longa]
    soma = lambda xs: sum((Decimal(o["resultado"]) for o in xs), ZERO)

    qtds = [_qtd(o) for o in ops]
    contratos = sum((q for q in qtds if q), ZERO)

    return {
        "operacoes": len(ops), "dias": len(por_dia), "resultado": total,
        "ganho_bruto": ganho_bruto, "perda_bruta": perda_bruta,
        "por_hora": agrupar(ops, _hora),
        "por_semana": agrupar(
            ops, lambda o: SEMANA[date.fromisoformat(o["data"]).weekday()], SEMANA),
        "por_lado": agrupar(ops, lambda o: {"C": "Compra", "V": "Venda"}.get(o.get("lado"), "?")),
        "por_quantidade": agrupar(
            ops, lambda o: f"{_qtd(o).normalize():f}" if _qtd(o) else "?",
            [f"{q.normalize():f}" for q in sorted({q for q in qtds if q})]),
        "por_duracao": agrupar(ops, lambda o: _faixa(minutos(o)),
                               [nome for _, nome in FAIXAS] + [SEM_DADO]),
        "longas": {
            "minutos": minutos_longa, "operacoes": len(longas), "resultado": soma(longas),
            "demais_operacoes": len(curtas), "demais_resultado": soma(curtas),
            "sem_horario": len(ops) - len(longas) - len(curtas)},
        "concentracao": {
            "piores_dias": dias[:3], "melhores_dias": dias[::-1][:3],
            "sem_2_piores_dias": total - sum((v for _, v in dias[:2]), ZERO),
            "sem_2_melhores_dias": total - sum((v for _, v in dias[-2:]), ZERO),
            "piores_operacoes": [
                {"data": o["data"], "entrada": o.get("entrada"), "lado": o.get("lado"),
                 "qtd": o.get("qtd"), "minutos": minutos(o),
                 "resultado": Decimal(o["resultado"])} for o in piores],
            "piores_%_da_perda": soma_piores / perda_bruta * 100 if perda_bruta else ZERO},
        "custo": {
            "por_contrato": custo_contrato, "contratos": contratos,
            "sem_quantidade": sum(q is None for q in qtds),
            "total": custo_contrato * contratos,
            "resultado_com_custo": total - custo_contrato * contratos,
            "empate_por_contrato": total / contratos if contratos and total > 0 else None},
    }


def reais(v: Decimal) -> str:
    t = f"{v:,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")
    return t


def _duracao(m: Optional[float]) -> str:
    if m is None:
        return "?"
    return f"{int(m // 60)}h{int(m % 60):02d}" if m >= 60 else f"{m:.0f} min"


TABELAS = (("por_hora", "Por horário de entrada"), ("por_semana", "Por dia da semana"),
           ("por_lado", "Por lado"), ("por_quantidade", "Por quantidade de contratos"),
           ("por_duracao", "Por duração"))


def texto(a: Dict[str, Any], nome: str) -> str:
    """Relatório em texto para o cliente MCP."""
    if "erro" in a:
        return f"Sem operações no experimento '{nome}'"
    ls = [f"Análise de '{nome}': {a['operacoes']} operações em {a['dias']} dias, "
          f"resultado R$ {reais(a['resultado'])}"]
    for chave, titulo in TABELAS:
        ls += ["", titulo, f"  {'':<13}{'Ops':>5} {'Dias':>4} {'Resultado':>12} {'Média':>10} "
                           f"{'Acerto':>7} {'Pior':>12}"]
        for g in a[chave]:
            ls.append(f"  {g['grupo']:<13}{g['operacoes']:>5} {g['dias']:>4} "
                      f"{reais(g['resultado']):>12} {reais(g['media']):>10} "
                      f"{g['acerto']:>6.1f}% {reais(g['pior']):>12}"
                      + (" *" if g["pouca_amostra"] else ""))
    ls.append(f"  * menos de {MIN_OPS} operações ou {MIN_DIAS} dias: pode ser acaso")

    lo, c = a["longas"], a["concentracao"]
    ls += ["", f"Operações longas ({lo['minutos']:g} min ou mais)",
           f"  {lo['operacoes']} longas: R$ {reais(lo['resultado'])} | "
           f"{lo['demais_operacoes']} demais: R$ {reais(lo['demais_resultado'])}"]
    if lo["sem_horario"]:
        ls.append(f"  {lo['sem_horario']} sem horário completo, fora da conta")
    br = lambda d: date.fromisoformat(d).strftime("%d/%m/%Y")
    ls += ["", "Concentração",
           "  Piores dias: " + ", ".join(f"{br(d)} ({reais(v)})" for d, v in c["piores_dias"]),
           "  Melhores dias: " + ", ".join(f"{br(d)} ({reais(v)})" for d, v in c["melhores_dias"]),
           f"  Resultado sem os 2 piores dias: R$ {reais(c['sem_2_piores_dias'])} | "
           f"sem os 2 melhores: R$ {reais(c['sem_2_melhores_dias'])}"]
    if c["piores_operacoes"]:
        ls.append(f"  As {len(c['piores_operacoes'])} piores operações são "
                  f"{c['piores_%_da_perda']:.0f}% de toda a perda:")
        for o in c["piores_operacoes"]:
            hora = o["entrada"][11:16] if o["entrada"] else "?"
            ls.append(f"    {br(o['data'])} {hora} {o['lado'] or '?'} x{o['qtd'] or '?'} "
                      f"por {_duracao(o['minutos'])}: R$ {reais(o['resultado'])}")
    k = a["custo"]
    ls += ["", "Custos"]
    if k["por_contrato"]:
        ls.append(f"  R$ {reais(k['por_contrato'])} x {k['contratos']:f} contratos = "
                  f"R$ {reais(k['total'])} | resultado com custo: "
                  f"R$ {reais(k['resultado_com_custo'])}")
    else:
        ls.append(f"  {k['contratos']:f} contratos, sem custo informado (custo_contrato)")
    if k["empate_por_contrato"] is not None:
        ls.append(f"  Custo que zera o resultado: R$ {reais(k['empate_por_contrato'])} por contrato")
    if k["sem_quantidade"]:
        ls.append(f"  {k['sem_quantidade']} operações sem quantidade ficaram fora do custo")
    return "\n".join(ls)
