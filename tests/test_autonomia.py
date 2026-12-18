"""Testes do uso autônomo. Não precisam do Profit aberto (só Windows)."""
from __future__ import annotations

import asyncio
import re
import sys
import tempfile
from datetime import date, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from profit_mcp import servidor
from profit_mcp.banco.repositorio import Repositorio
from profit_mcp.calendario import feriados, periodo, pregoes
from profit_mcp.jobs import replay_dia as jobs
from profit_mcp.profit.relatorio import CERTA, INCERTA, OUTRA, comparar_carteira
from profit_mcp.profit.diagnostico import (
    AVISO, FALTA, OK, Item, Preparo, ativos_dos_dias, escolher_nome)


def _recusa(f, *args, **kw):
    try:
        f(*args, **kw)
    except RuntimeError:
        return True
    return False


def test_calendario():
    assert len(pregoes(date(2025, 1, 1), date(2025, 12, 31))) == 250
    assert len(pregoes(date(2024, 1, 1), date(2024, 12, 31))) == 251
    assert date(2025, 3, 4) in feriados(2025) and date(2025, 6, 19) in feriados(2025)
    assert date(2026, 11, 20) in feriados(2026) and date(2023, 11, 20) not in feriados(2023)
    assert date(2023, 12, 29) in feriados(2023) and date(2023, 12, 28) not in feriados(2023)
    assert date(2022, 12, 30) in feriados(2022) and date(2024, 12, 31) in feriados(2024)
    assert date(2024, 12, 30) not in feriados(2024)


def test_lista_de_datas():
    from profit_mcp.calendario import lista
    hoje = date(2026, 12, 17)
    dias = lista("15/12/2023..31/12/2023, 15/12/2024..31/12/2024", hoje)
    assert len(dias) == 18 and dias[0] == date(2023, 12, 15) and dias[-1] == date(2024, 12, 30)
    assert date(2023, 12, 29) not in dias and date(2024, 12, 24) not in dias
    assert lista("11/12/2026, 2026-12-10, 11/12/2026", hoje) == [date(2026, 12, 10),
                                                                date(2026, 12, 11)]
    for ruim in ("", "13/12/2026", "17/12/2026", "x"):
        assert _recusa(lista, ruim, hoje), ruim


def test_periodo():
    hoje = date(2026, 12, 14)  # segunda
    assert periodo(hoje=hoje) == [date(2026, 12, 11)]
    assert periodo("11/12/2026", hoje=hoje) == [date(2026, 12, 11)]
    assert periodo("2026-12-04", "2026-12-08", hoje) == [
        date(2026, 12, 4), date(2026, 12, 7), date(2026, 12, 8)]
    for args in (("12/12/2026", ""), ("14/12/2026", ""), ("08/12/2026", "04/12/2026"),
                 ("31/02/2026", "")):
        assert _recusa(periodo, *args, hoje), args


def test_escolher_estrategia():
    nomes = ["iv_market_maker_v2", "iv_market_maker_v3", "Canal"]
    assert escolher_nome("iv_market_maker_v2", nomes) == "iv_market_maker_v2"
    assert escolher_nome("Market Maker V3", nomes) == "iv_market_maker_v3"
    assert escolher_nome("canal", nomes) == "Canal"
    for ruim in ("market maker", "inexistente", "", "  "):
        assert _recusa(escolher_nome, ruim, nomes), ruim


def test_carteira_do_relatorio():
    nomes = ["iv_market_maker_v2", "iv_market_maker_v3", "Canal"]
    ve = lambda t, e="iv_market_maker_v2": comparar_carteira(t, e, nomes)
    assert ve("• iv_market_maker_v2 - Fulano Sicrano\nlixo") == (CERTA, "iv_market_maker_v2")
    assert ve("iv market maker v2 -Fulano")[0] == CERTA
    assert ve("iv_market_maker_v3 - Fulano") == (OUTRA, "iv_market_maker_v3")
    assert ve("lv_market_maker_v2 - Fulano")[0] == CERTA          # I lido como l
    assert ve("iv_market_mak...") == (INCERTA, "")                # cortado: v2 ou v3?
    assert ve("Can...", "Canal") == (CERTA, "Canal")
    for texto in ("S Sim 9876543210123... v", "Fulano Sicrano", "Outra - Fulano", "", "- x"):
        assert ve(texto) == (INCERTA, ""), texto                  # e nada do texto vaza


def test_ativo_de_cada_dia():
    antes = date(2024, 1, 1)                       # todos ainda vigentes
    dias = [date(2025, 12, 17), date(2025, 12, 18)]
    assert list(ativos_dos_dias("WINZ26", dias, antes).values()) == ["WINZ25", "WING26"]
    virada = [date(2026, 11, 30), date(2026, 12, 1), date(2026, 12, 30), date(2027, 1, 4)]
    assert list(ativos_dos_dias("WDOF27", virada, antes).values()) == [
        "WDOZ26", "WDOF27", "WDOF27", "WDOG27"]
    assert list(ativos_dos_dias("WDO", [date(2025, 12, 12)], antes).values()) == ["WDOF26"]
    assert set(ativos_dos_dias("PETR4", dias).values()) == {"PETR4"}
    # contrato vencido: série contínua (o servidor não manda a série do vencido)
    hoje = date(2026, 12, 17)
    assert list(ativos_dos_dias("WIN", [date(2023, 12, 15), date(2026, 12, 16),
                                        date(2026, 12, 17)], hoje).values()) == [
        "WINFUT", "WINFUT", "WING27"]                # WINZ26 venceu em 16/12/2026
    assert list(ativos_dos_dias("WDOF27", [date(2026, 11, 30), date(2026, 12, 1)],
                                hoje).values()) == ["WDOFUT", "WDOF27"]
    assert set(ativos_dos_dias("WINFUT", dias, hoje).values()) == {"WINFUT"}


def test_contrato_de_cada_mes():
    from profit_mcp.profit.replay import ativo_do_dia, contrato_da_data, raiz_do_contrato
    assert [contrato_da_data("WDO", f"15/{m:02d}/2026")[3:] for m in range(1, 13)] == [
        "G26", "H26", "J26", "K26", "M26", "N26", "Q26", "U26", "V26", "X26", "Z26", "F27"]
    assert contrato_da_data("DOL", "12/12/2025") == "DOLF26"
    assert contrato_da_data("IND", "12/12/2025") == "INDZ25"
    assert ativo_do_dia("auto", "12/12/2024", date(2024, 1, 1)) == "WINZ24"  # forma antiga
    assert ativo_do_dia("WDOF27", "12/12/2024") == "WDOF27"   # código completo não muda
    assert raiz_do_contrato("WDOF27") == "WDO" and raiz_do_contrato("PETR4") is None
    from profit_mcp.profit.automacao import _normalizar_ativo
    assert _normalizar_ativo("[R)WD0F27") == "[R]WDOF27"
    assert _normalizar_ativo("[R]WINFIJT") == "[R]WINFUT"
    assert _recusa(contrato_da_data, "BGI", "12/12/2025")


def test_preparo():
    p = Preparo([Item("a", OK), Item("b", AVISO, "x")])
    assert p.pronto
    p.itens.append(Item("c", FALTA, "y", "abrir o Profit"))
    assert not p.pronto and "Peça ao usuário: abrir o Profit" in p.texto()


def _job(**kw):
    return jobs.EstadoJob(**{**dict(id="0123abcd", data="15/12/2026", experimento="e",
                                    velocidade=10, horario_fim="18:30:00", exportar=True,
                                    dias=[jobs.ResultadoDia("15/12/2026")]), **kw})


def test_job_em_arquivo():
    original = jobs.PASTA_JOBS
    with tempfile.TemporaryDirectory() as tmp:
        jobs.PASTA_JOBS = Path(tmp)
        try:
            assert jobs.ultimo() is None and jobs.job_ativo() is None
            assert jobs.obter("../x") is None and jobs.obter("ffffffff") is None
            j = _job()
            jobs.registrar(j)
            assert jobs.obter(j.id).dias[0].data == "15/12/2026"
            assert jobs.job_ativo().id == j.id               # nascendo: ainda conta
            j.inicio = (datetime.now() - timedelta(hours=1)).isoformat(timespec="seconds")
            jobs.registrar(j)
            assert jobs.obter(j.id).status == "interrompido"  # processo morreu
            assert jobs.job_ativo() is None and not jobs.cancelar(j.id)
            import os
            j.pid, j.status = os.getpid(), "rodando"
            jobs.registrar(j)
            assert jobs.obter(j.id).status == "rodando"
            assert not jobs._cancelar[j.id].is_set()
            assert jobs.cancelar(j.id) and jobs._cancelar[j.id].is_set()
            j.status = "erro"
            jobs.registrar(j)
            assert jobs.ultimo().id == j.id and jobs.ultimo(com_horario=True) is None
        finally:
            jobs.PASTA_JOBS = original


def test_instancia_nao_passa_para_a_estrategia_de_cima():
    from profit_mcp.profit.automacao import Automacao, Instancia, _seguidas
    inst = lambda y: Instancia("[R]WINZ26", "10 seg", True, True, "Pausado", y)
    ys = lambda pai, *linhas: [i.y for i in _seguidas(
        Automacao("a", pai, None, [inst(y) for y in linhas]))]
    assert ys(398, 442, 473) == [442, 473]
    assert ys(398, 442, 473, 546, 578) == [442, 473]   # nome da seguinte não lido
    assert ys(398, 473) == [473]                       # 1ª instância não lida
    assert ys(398, 482) == []                          # linha fechada; instância é de outra


def test_alerta_quando_nao_pausa():
    from profit_mcp.profit import automacao
    original, pasta = automacao.pausar_estrategia, jobs.PASTA_JOBS
    def falha(*a, **k):
        raise RuntimeError("x")
    with tempfile.TemporaryDirectory() as tmp:
        jobs.PASTA_JOBS = Path(tmp)
        try:
            j = _job(estrategias=["robo"], status="concluido")
            automacao.pausar_estrategia = falha
            jobs._pausar_estrategia(j, tentativas=1)
            assert len(j.alertas) == 1 and "LIGADA" in j.alertas[0]
            t = servidor._texto_job(jobs.ler(j.id))
            assert "concluido com alerta" in t and "ATENÇÃO" in t
            automacao.pausar_estrategia = lambda *a, **k: automacao.ResultadoAcao(
                "robo", "WINZ26", "", "Pausado")
            jobs._pausar_estrategia(j)
            assert j.alertas == []                     # conseguiu depois: some
        finally:
            automacao.pausar_estrategia, jobs.PASTA_JOBS = original, pasta


def test_escala_do_windows():
    from profit_mcp.profit import conector, dpi  # noqa: F401  (carrega o pywinauto)
    assert dpi.nivel_atual() == 0               # o pywinauto não trocou o modo
    with dpi.fisico():
        assert dpi.nivel_atual() == 2
    assert dpi.nivel_atual() == 0
    try:
        with dpi.fisico():
            raise ValueError
    except ValueError:
        pass
    assert dpi.nivel_atual() == 0               # volta mesmo com erro


def test_clique_real_so_no_profit():
    from profit_mcp.profit.dpi import clicar_real
    assert _recusa(clicar_real, 5, 5, pid=0, esperado="x")    # nenhum processo tem pid 0: recusa sem clicar


def test_previsao():
    dias = [jobs.ResultadoDia("a", "rodando"), jobs.ResultadoDia("b")]
    j = _job(status="rodando", horario="17:30:00", dias=dias)
    assert servidor._previsao(j) == "cerca de 64 min"       # 6 min do dia + 57,5 + 1
    j.dias = [jobs.ResultadoDia("a")]
    j.status, j.horario = "iniciando", None
    assert servidor._previsao(j) == "cerca de 58 min"       # não conta o dia duas vezes


def test_experimento_novo_nao_soma_com_antigo():
    antigo = servidor._repo
    with tempfile.TemporaryDirectory() as tmp:
        r = servidor._repo = Repositorio(Path(tmp) / "t.db")
        try:
            assert servidor._nome_livre("x") == "x"
            imp = r.registrar_importacao(r.criar_experimento("x"), "a", "l", "f", "", 1, 0)
            r.inserir_operacoes(imp, [dict(
                linha=1, data="2026-12-01", entrada=None, saida=None, ativo=None, lado=None,
                qtd=None, preco_entrada=None, preco_saida=None, resultado="1", custos="0",
                observacao="")])
            assert servidor._nome_livre("x") == "x_2"
        finally:
            r.close()
            servidor._repo = antigo


def test_instrucoes_citam_ferramentas_que_existem():
    nomes = {t.name for t in asyncio.run(servidor.mcp.list_tools())}
    citadas = set(re.findall(r"\b(?:testar|job|listar|gerar|profit)_[a-z_]*[a-z]\b",
                             servidor.INSTRUCOES))
    assert {"testar_estrategia", "job_status", "analisar"} <= nomes
    soltas = {c for c in citadas if c not in nomes and not any(n.startswith(c) for n in nomes)}
    assert not soltas, soltas


if __name__ == "__main__":
    for nome, f in list(globals().items()):
        if nome.startswith("test_"):
            f()
            print(f"  OK {nome[5:]}")
    print("Autonomia: todos os testes passaram.")
