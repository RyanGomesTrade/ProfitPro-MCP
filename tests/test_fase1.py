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
    print("  ✓ métricas")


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
        gerar(saida, ops, m, "teste")
        assert saida.exists()
        assert saida.stat().st_size > 0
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
    test_banco()
    test_excel()
    test_csv_real()
    print("\nTodos os testes passaram! ✅")
