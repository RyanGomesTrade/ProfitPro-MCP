"""Testes da Fase 1 — leitores CSV, banco, métricas, Excel."""
from __future__ import annotations

import os
import sys
import tempfile
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from profit_mcp.relatorios.leitor_operacoes import ler as ler_ops, CSVInvalido
from profit_mcp.relatorios.leitor_candles import ler as ler_candles, CandleCSVInvalido
from openpyxl import load_workbook
from profit_mcp.relatorios.analise import analisar, texto as texto_analise
from profit_mcp.relatorios.metricas import calcular
from profit_mcp.banco.repositorio import Repositorio
from profit_mcp.relatorios.excel import gerar


def test_leitor_operacoes_profit():
    csv_bytes = (
        "Conta: 000000\n"
        "Titular: Teste\n"
        "Data: 10/12/2026\n"
        "\n"
        "Ativo;Abertura;Fechamento;Tempo Operação;Qtd Compra;Qtd Venda;Lado;"
        "Preço Compra;Preço Venda;Preço de Mercado;Médio;"
        "Res. Intervalo Bruto;Res. Intervalo (%);Res. Operação;Res. Operação (%);Drawdown;TET;Total\n"
        "[R] WINZ26;09/12/2026 09:05:54;09/12/2026 09:10:03;4min;4;4;C;"
        "167.925,00;168.103,75;167.990,00;Não;143,00;178,75;143,00;178,75;-73,00; - ;143,00\n"
        "[R] WINZ26;09/12/2026 09:11:33;09/12/2026 09:12:02;28s;2;2;V;"
        "168.107,50;168.170,00;167.990,00;Não;25,00;62,50;25,00;62,50;-33,00;5min39s;168,00\n"
    ).encode("latin-1")

    leitura = ler_ops(csv_bytes)
    assert leitura.formato == "profit"
    assert len(leitura.operacoes) == 2
    assert leitura.operacoes[0].ativo == "WINZ26"
    assert leitura.operacoes[0].lado == "C"
    assert leitura.operacoes[0].resultado == Decimal("143")
    assert leitura.operacoes[1].resultado == Decimal("25")
    assert leitura.operacoes[0].preco_entrada == Decimal("167925.00")
    assert leitura.operacoes[0].preco_saida == Decimal("168103.75")
    assert len(leitura.lote) == 16
    assert leitura.erros == ()
    print("  ✓ leitor operações Profit (Books)")


def test_leitor_operacoes_planilha():
    csv_txt = (
        "Data;Resultado;Obs\n"
        "01/12/2026;150,00;bom\n"
        "02/12/2026;-80,50;ruim\n"
        "03/12/2026;200,00;excelente\n"
    )
    leitura = ler_ops(csv_txt)
    assert leitura.formato == "planilha"
    assert len(leitura.operacoes) == 3
    assert leitura.operacoes[0].resultado == Decimal("150.00")
    assert leitura.operacoes[1].resultado == Decimal("-80.50")
    print("  ✓ leitor operações planilha livre")


def test_leitor_candles():
    csv_txt = (
        "WINFUT;03/01/2025;18:20:00;143.559;143.589;143.451;143.475;868.495.737,21;30257\n"
        "WINFUT;03/01/2025;18:10:00;143.607;143.637;143.451;143.565;1.995.353.917,23;69502\n"
        "WINFUT;03/01/2025;18:00:00;143.547;143.697;143.541;143.601;2.178.950.610,21;75858\n"
    ).encode("latin-1")
    leitura = ler_candles(csv_txt)
    assert leitura.ativo == "WINFUT"
    assert leitura.total == 3
    assert leitura.candles[0].timestamp < leitura.candles[-1].timestamp
    assert leitura.candles[0].abertura == Decimal("143547")
    print("  ✓ leitor candles")


def test_metricas():
    dados = [
        ("2026-12-01", Decimal("150")),
        ("2026-12-01", Decimal("-80")),
        ("2026-12-02", Decimal("200")),
        ("2026-12-02", Decimal("-50")),
        ("2026-12-03", Decimal("100")),
    ]
    m = calcular(dados)
    assert m["total_operacoes"] == 5
    assert m["ganhos"] == 3
    assert m["perdas"] == 2
    assert Decimal(m["resultado_liquido"]) == Decimal("320.00")
    assert int(Decimal(m["taxa_acerto_%"])) == 60
    assert m["expectativa_por_op"] == m["media_por_operacao"] == "64.00"
    print("  ✓ métricas")


def test_metricas_empate_e_drawdown():
    dados = [("2026-12-01", Decimal(v)) for v in ("100", "0", "0", "-300")]
    m = calcular(dados)
    assert m["expectativa_por_op"] == m["media_por_operacao"] == "-50.00"  # empate não é perda
    assert m["max_drawdown_R$"] == "300.00"
    assert "capital" in m["max_drawdown_%"]
    assert calcular(dados, Decimal("900"))["max_drawdown_%"] == "30.00"   # 300 / (900 + 100)
    try:
        calcular(dados, Decimal("0"))
    except ValueError:
        pass
    else:
        raise AssertionError("capital zero aceito")
    print("  ✓ métricas: empate e drawdown em %")


def _op(data, ent, sai, res, lado="C", qtd="2"):
    return {"data": data, "entrada": f"{data}T{ent}" if ent else None,
            "saida": f"{data}T{sai}" if sai else None, "lado": lado, "qtd": qtd,
            "resultado": res}


OPS_ANALISE = [
    _op("2026-12-07", "09:10:00", "09:10:40", "20"),              # segunda
    _op("2026-12-07", "09:59:59", "10:02:00", "30", "V"),
    _op("2026-12-08", "10:00:00", "17:30:00", "-500", "V", "10"),
    _op("2026-12-09", None, None, "10", "C", None),
]


def test_analise():
    a = analisar(OPS_ANALISE, Decimal("1.5"))
    assert a["resultado"] == Decimal("-440")
    assert [(g["grupo"], g["operacoes"]) for g in a["por_hora"]] == [
        ("09h", 2), ("10h", 1), ("sem horário", 1)]
    assert [g["grupo"] for g in a["por_semana"]] == ["Segunda", "Terça", "Quarta"]
    assert [g["grupo"] for g in a["por_quantidade"]] == ["2", "10", "?"]
    assert [g["grupo"] for g in a["por_duracao"]] == [
        "até 1 min", "1 a 5 min", "mais de 4 h", "sem horário"]
    for tabela in ("por_hora", "por_semana", "por_lado", "por_quantidade", "por_duracao"):
        assert sum(g["resultado"] for g in a[tabela]) == a["resultado"], tabela
        assert sum(g["operacoes"] for g in a[tabela]) == 4, tabela
    lo = a["longas"]
    assert (lo["operacoes"], lo["resultado"], lo["demais_operacoes"], lo["sem_horario"]) == (
        1, Decimal("-500"), 2, 1)
    assert a["concentracao"]["piores_%_da_perda"] == 100
    assert a["custo"]["contratos"] == 14 and a["custo"]["resultado_com_custo"] == Decimal("-461")
    assert all(g["pouca_amostra"] for g in a["por_hora"])
    t = texto_analise(a, "x")
    assert "-440,00" in t and "7h30" in t
    assert analisar([]) == {"erro": "sem dados"}
    texto_analise(analisar([OPS_ANALISE[3]]), "uma op sem horário")
    print("  ✓ análise")


def test_banco():
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "test.db"
        r = Repositorio(db)
        eid = r.criar_experimento("teste", estrategia="robo1")
        assert eid == 1
        exps = r.listar_experimentos()
        assert len(exps) == 1
        assert exps[0]["nome"] == "teste"

        iid = r.registrar_importacao(eid, "arq.csv", "abc123", "profit", "desc", 2, 0)
        assert not r.lote_existe(eid, "xyz")
        assert r.lote_existe(eid, "abc123")

        r.inserir_operacoes(iid, [
            {"linha": 1, "data": "2026-12-01", "entrada": None, "saida": None,
             "ativo": "WIN", "lado": "C", "qtd": "2", "preco_entrada": "100",
             "preco_saida": "105", "resultado": "50", "custos": "0", "observacao": ""},
        ])
        ops = r.listar_operacoes(eid)
        assert len(ops) == 1
        assert ops[0]["resultado"] == "50"
        r.close()
        print("  ✓ banco SQLite")


def test_excel():
    with tempfile.TemporaryDirectory() as tmp:
        ops = [
            {"data": "2026-12-01", "entrada": "09:00", "saida": "09:05",
             "ativo": "WIN", "lado": "C", "qtd": "2", "preco_entrada": "100",
             "preco_saida": "105", "resultado": "50", "custos": "0", "observacao": ""},
            {"data": "2026-12-01", "entrada": "09:10", "saida": "09:15",
             "ativo": "WIN", "lado": "V", "qtd": "2", "preco_entrada": "106",
             "preco_saida": "104", "resultado": "-30", "custos": "0", "observacao": ""},
        ]
        m = calcular([("2026-12-01", Decimal("50")), ("2026-12-01", Decimal("-30"))])
        saida = Path(tmp) / "teste.xlsx"
        gerar(saida, ops, m, "teste", analisar(OPS_ANALISE))
        assert saida.exists()
        wb = load_workbook(saida)
        assert wb.sheetnames == ["Operações", "Métricas", "Análise", "Curva"]
        assert wb["Análise"]["D3"].value == 50
        wb.close()
        print("  ✓ Excel gerado")


def test_csv_real():
    """Importa um CSV real do Profit, se PROFIT_MCP_CSV apontar para um."""
    csv_path = Path(os.environ.get("PROFIT_MCP_CSV", ""))
    if not csv_path.is_file():
        print("  ⚠ PROFIT_MCP_CSV não definido, skip")
        return
    leitura = ler_ops(csv_path.read_bytes())
    assert leitura.formato == "profit"
    assert len(leitura.operacoes) > 0
    print(f"  ✓ CSV real: {len(leitura.operacoes)} operações, lote={leitura.lote}")

    dados = [(op.data.isoformat(), op.resultado) for op in leitura.operacoes]
    m = calcular(dados)
    print(f"    PnL: {m['resultado_liquido']} | Acerto: {m['taxa_acerto_%']}% "
          f"| Payoff: {m['payoff']} | DD: {m['max_drawdown_R$']}")


if __name__ == "__main__":
    print("Fase 1 — testes:")
    test_leitor_operacoes_profit()
    test_leitor_operacoes_planilha()
    test_leitor_candles()
    test_metricas()
    test_metricas_empate_e_drawdown()
    test_analise()
    test_banco()
    test_excel()
    test_csv_real()
    print("\nTodos os testes passaram! ✅")
