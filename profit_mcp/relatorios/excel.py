"""Geração de relatório Excel com operações, métricas e gráfico de curva."""
from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from typing import Any, Dict, List

from openpyxl import Workbook
from openpyxl.chart import LineChart, Reference
from openpyxl.styles import Alignment, Font, PatternFill, numbers
from openpyxl.utils import get_column_letter

HEADER_FILL = PatternFill("solid", fgColor="2F5496")
HEADER_FONT = Font(color="FFFFFF", bold=True, size=10)
VERDE = PatternFill("solid", fgColor="E2EFDA")
VERMELHO = PatternFill("solid", fgColor="FCE4EC")


def gerar(caminho: Path, operacoes: List[Dict[str, Any]],
          metricas: Dict[str, Any], nome_experimento: str = "") -> Path:
    wb = Workbook()

    ws_ops = wb.active
    ws_ops.title = "Operações"
    _aba_operacoes(ws_ops, operacoes)

    ws_met = wb.create_sheet("Métricas")
    _aba_metricas(ws_met, metricas, nome_experimento)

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
        ws.cell(row=row, column=2, value=str(v))
        row += 1
    ws.column_dimensions["A"].width = 28
    ws.column_dimensions["B"].width = 20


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
    ws.add_chart(chart, "D2")
