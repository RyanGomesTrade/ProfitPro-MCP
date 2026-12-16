"""Geração de relatório Excel com operações, métricas e gráfico de curva."""
from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from typing import Any, Dict, List, Optional

from openpyxl import Workbook
from openpyxl.chart import BarChart, LineChart, Reference
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from .analise import MIN_DIAS, MIN_OPS, TABELAS

HEADER_FILL = PatternFill("solid", fgColor="2F5496")
HEADER_FONT = Font(color="FFFFFF", bold=True, size=10)
VERDE = PatternFill("solid", fgColor="E2EFDA")
VERMELHO = PatternFill("solid", fgColor="FCE4EC")


def gerar(caminho: Path, operacoes: List[Dict[str, Any]],
          metricas: Dict[str, Any], nome_experimento: str = "",
          analise: Optional[Dict[str, Any]] = None) -> Path:
    wb = Workbook()

    ws_ops = wb.active
    ws_ops.title = "Operações"
    _aba_operacoes(ws_ops, operacoes)

    ws_met = wb.create_sheet("Métricas")
    _aba_metricas(ws_met, metricas, nome_experimento)

    if analise and "erro" not in analise:
        _aba_analise(wb.create_sheet("Análise"), analise)

    curva = metricas.get("curva_acumulada")
    if curva:
        ws_curva = wb.create_sheet("Curva")
        _aba_curva(ws_curva, curva)

    caminho.parent.mkdir(parents=True, exist_ok=True)
    wb.save(str(caminho))
    return caminho


def _aba_operacoes(ws, operacoes: List[Dict[str, Any]]):
    colunas = ["data", "entrada", "saida", "ativo", "lado", "qtd",
               "preco_entrada", "preco_saida", "resultado", "custos", "observacao"]
    cabecalhos = ["Data", "Entrada", "Saída", "Ativo", "Lado", "Qtd",
                  "Preço Entrada", "Preço Saída", "Resultado R$", "Custos R$", "Obs"]

    for col, cab in enumerate(cabecalhos, 1):
        c = ws.cell(row=1, column=col, value=cab)
        c.fill = HEADER_FILL
        c.font = HEADER_FONT
        c.alignment = Alignment(horizontal="center")

    for i, op in enumerate(operacoes, 2):
        for j, campo in enumerate(colunas, 1):
            val = op.get(campo, "")
            if campo in ("resultado", "custos", "qtd", "preco_entrada", "preco_saida"):
                try:
                    val = float(Decimal(val)) if val else 0
                except Exception:
                    pass
            c = ws.cell(row=i, column=j, value=val)
            if campo == "resultado" and isinstance(val, (int, float)):
                c.fill = VERDE if val >= 0 else VERMELHO
                c.number_format = '#,##0.00'

    for col in range(1, len(cabecalhos) + 1):
        ws.column_dimensions[get_column_letter(col)].width = 16
    ws.auto_filter.ref = f"A1:{get_column_letter(len(cabecalhos))}{len(operacoes)+1}"


def _aba_metricas(ws, metricas: Dict[str, Any], nome: str):
    ws.cell(row=1, column=1, value=f"Métricas — {nome}").font = Font(bold=True, size=14)
    ws.merge_cells("A1:B1")

    excluir = {"curva_acumulada", "erro"}
    row = 3
    for k, v in metricas.items():
        if k in excluir:
            continue
        label = k.replace("_", " ").title()
        ws.cell(row=row, column=1, value=label).font = Font(bold=True)
        try:
            v = float(v)
        except (TypeError, ValueError):
            pass
        ws.cell(row=row, column=2, value=v).alignment = Alignment(horizontal="right")
        row += 1
    ws.column_dimensions["A"].width = 28
    ws.column_dimensions["B"].width = 20


def _aba_analise(ws, a: Dict[str, Any]):
    """Uma tabela embaixo da outra; o gráfico por horário fica ao lado da primeira."""
    cabs = ["Operações", "Dias", "Resultado R$", "Média R$", "Acerto %", "Pior R$", "Aviso"]
    row = 1
    for chave, titulo in TABELAS:
        ws.cell(row=row, column=1, value=titulo).font = Font(bold=True, size=12)
        row += 1
        for col, cab in enumerate(["Grupo"] + cabs, 1):
            c = ws.cell(row=row, column=col, value=cab)
            c.fill, c.font = HEADER_FILL, HEADER_FONT
            c.alignment = Alignment(horizontal="left" if col == 1 else "center")
        ini = row
        for g in a[chave]:
            row += 1
            vals = [g["grupo"], g["operacoes"], g["dias"], float(g["resultado"]),
                    float(g["media"]), float(g["acerto"]), float(g["pior"]),
                    "pouca amostra" if g["pouca_amostra"] else None]
            for col, v in enumerate(vals, 1):
                c = ws.cell(row=row, column=col, value=v)
                if col in (4, 5, 7):
                    c.number_format = "#,##0.00"
                elif col == 6:
                    c.number_format = "0.0"
            ws.cell(row=row, column=4).fill = VERDE if g["resultado"] >= 0 else VERMELHO
        if chave == "por_hora":
            ch = BarChart()
            ch.title, ch.legend = "Resultado por horário de entrada (R$)", None
            ch.width, ch.height, ch.gapWidth = 18, 9, 60
            ch.add_data(Reference(ws, min_col=4, min_row=ini, max_row=row), titles_from_data=True)
            ch.set_categories(Reference(ws, min_col=1, min_row=ini + 1, max_row=row))
            ch.series[0].graphicalProperties.solidFill = "2F5496"
            ch.series[0].invertIfNegative = False
            ch.x_axis.delete = ch.y_axis.delete = False
            ch.x_axis.tickLblPos = "low"
            ch.y_axis.number_format = "#,##0"
            ws.add_chart(ch, "J1")
        row += 2

    lo, co, cu = a["longas"], a["concentracao"], a["custo"]
    resumo = [
        (f"Operações de {lo['minutos']:g} min ou mais", lo["operacoes"]),
        ("Resultado delas R$", lo["resultado"]),
        ("Resultado das demais R$", lo["demais_resultado"]),
        ("Resultado sem os 2 piores dias R$", co["sem_2_piores_dias"]),
        ("Resultado sem os 2 melhores dias R$", co["sem_2_melhores_dias"]),
        ("5 piores operações, % de toda a perda", co["piores_%_da_perda"]),
        ("Contratos negociados", cu["contratos"]),
        ("Custo por contrato R$", cu["por_contrato"]),
        ("Resultado com custo R$", cu["resultado_com_custo"]),
    ]
    ws.cell(row=row, column=1, value="Concentração e custos").font = Font(bold=True, size=12)
    for rotulo, v in resumo:
        row += 1
        ws.cell(row=row, column=1, value=rotulo)
        c = ws.cell(row=row, column=4, value=float(v))
        c.number_format = "#,##0" if isinstance(v, int) or v == v.to_integral() else "#,##0.00"
    ws.cell(row=row + 2, column=1,
            value=f"Pouca amostra: menos de {MIN_OPS} operações ou {MIN_DIAS} dias; "
                  "a diferença pode ser acaso.").font = Font(italic=True)
    ws.column_dimensions["A"].width = 18
    for col in "BCDEFGH":
        ws.column_dimensions[col].width = 14


def _aba_curva(ws, curva: List[str]):
    ws.cell(row=1, column=1, value="#").font = Font(bold=True)
    ws.cell(row=1, column=2, value="Acumulado R$").font = Font(bold=True)
    for i, v in enumerate(curva, 2):
        ws.cell(row=i, column=1, value=i - 1)
        ws.cell(row=i, column=2, value=float(Decimal(v)))

    chart = LineChart()
    chart.title = "Curva de Capital"
    chart.y_axis.title = "R$"
    chart.x_axis.title = "Operação"
    chart.style = 10
    chart.width = 25
    chart.height = 15
    data = Reference(ws, min_col=2, min_row=1, max_row=len(curva) + 1)
    cats = Reference(ws, min_col=1, min_row=2, max_row=len(curva) + 1)
    chart.add_data(data, titles_from_data=True)
    chart.set_categories(cats)
    chart.series[0].graphicalProperties.line.width = 20000
    chart.x_axis.delete = chart.y_axis.delete = False
    ws.add_chart(chart, "D2")
