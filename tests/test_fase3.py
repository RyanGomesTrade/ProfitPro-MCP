"""Testes Fase 3 — Controle do Replay.

Uso: python -X utf8 tests/test_fase3.py

Requer Profit Pro rodando. Testa:
1. Localizar painel DockablePanelReplay
2. Verificar registro das 7 ferramentas Fase 3
3. Se o painel estiver aberto: mapear controles e ler estado
"""
import sys
sys.path.insert(0, ".")

erros = []

def ok(nome):
    print(f"  OK {nome}")

def falha(nome, msg):
    erros.append(f"{nome}: {msg}")
    print(f"  FALHA {nome}: {msg}")


print("Fase 3 - testes:\n")

# 1. Localizar painel de Replay
print("--- Localizar painel DockablePanelReplay ---")
try:
    from profit_mcp.profit.conector import conectar
    from profit_mcp.profit.replay import _encontrar_replay_form, _painel_visivel

    conn = conectar()
    hwnd = _encontrar_replay_form(conn)
    if hwnd:
        vis = _painel_visivel(hwnd)
        print(f"  Painel encontrado: hwnd={hwnd}, visível={vis}")
        ok("encontrar_painel")
    else:
        print("  Painel NÃO encontrado (pode não existir até o Replay ser aberto)")
        ok("encontrar_painel (ausente é aceitável)")
except Exception as e:
    falha("encontrar_painel", str(e))


# 2. obter_painel (read-only)
print("\n--- obter_painel ---")
try:
    from profit_mcp.profit.replay import obter_painel
    painel = obter_painel(conn)
    print(f"  Painel: hwnd={painel.hwnd}, visível={painel.visivel}")
    print(f"  Controles: {len(painel.controles)}")
    ok("obter_painel")
except Exception as e:
    falha("obter_painel", str(e))


# 3. ler_estado_replay (read-only)
print("\n--- ler_estado_replay ---")
try:
    from profit_mcp.profit.replay import ler_estado_replay
    estado = ler_estado_replay(conn)
    print(f"  Painel aberto: {estado.painel_aberto}")
    print(f"  Em execução: {estado.em_execucao}")
    print(f"  Velocidade: {estado.velocidade}")
    print(f"  Data: {estado.data_selecionada}")
    print(f"  Progresso: {estado.progresso}")
    ok("ler_estado_replay")
except Exception as e:
    falha("ler_estado_replay", str(e))


# 4. mapear_controles (read-only, só funciona se painel aberto)
print("\n--- mapear_controles ---")
try:
    from profit_mcp.profit.replay import mapear_controles
    mapa = mapear_controles(conn)
    if mapa:
        for funcao, ctrls in sorted(mapa.items()):
            label = funcao or "(sem classificação)"
            for c in ctrls:
                vis = "V" if c.visivel else " "
                print(f"  [{vis}] {label}: hwnd={c.hwnd} [{c.classe}] '{c.titulo}'")
        ok("mapear_controles")
    else:
        print("  Painel fechado — mapeamento não disponível")
        ok("mapear_controles (painel fechado)")
except Exception as e:
    falha("mapear_controles", str(e))


# 5. Verificar ferramentas MCP registradas
print("\n--- Ferramentas MCP Fase 3 ---")
try:
    import asyncio

    async def check_tools():
        sys.path.insert(0, ".")
        from profit_mcp.servidor import mcp
        tools = await mcp.list_tools()
        return tools

    tools = asyncio.run(check_tools())
    nomes = sorted(t.name for t in tools)

    fase3 = [n for n in nomes if n.startswith("profit_replay")]
    print(f"  Ferramentas registradas: {len(nomes)} total")
    print(f"  Fase 3: {', '.join(fase3)}")

    esperadas = {
        "profit_replay", "profit_replay_mapear", "profit_replay_requisitar",
        "profit_replay_finalizar", "profit_replay_play",
        "profit_replay_pausar", "profit_replay_parar",
        "profit_replay_data", "profit_replay_velocidade",
        "profit_relatorio_exportar", "profit_replay_dia_iniciar",
        "job_status", "job_cancelar",
        "profit_estrategias", "profit_estrategia_iniciar", "profit_estrategia_pausar",
        "profit_replay_lote_iniciar",
    }
    faltando = esperadas - set(nomes)
    if faltando:
        falha("ferramentas_mcp", f"Faltando: {faltando}")
    else:
        ok(f"ferramentas MCP ({len(fase3)} Fase 3)")
except Exception as e:
    falha("ferramentas_mcp", str(e))


# 6. Teste de segurança: play/pause/stop devem recusar em modo Real
print("\n--- Segurança: recusa em modo Real ---")
try:
    from profit_mcp.profit.estado import detectar_modo
    estado_profit = detectar_modo(conn)
    if estado_profit.modo == "Real":
        from profit_mcp.profit.estado import exigir_modo_seguro
        try:
            exigir_modo_seguro(conn)
            falha("seguranca_modo", "Deveria ter recusado em modo Real!")
        except RuntimeError as e:
            print(f"  Recusou corretamente: {e}")
            ok("seguranca_modo")
    else:
        print(f"  Modo atual: {estado_profit.modo} — teste de recusa não aplicável")
        ok("seguranca_modo (modo seguro)")
except Exception as e:
    falha("seguranca_modo", str(e))


# 7. Classificação da conta da boleta (OCR) — puro, sem Profit
print("\n--- Classificação da conta (OCR) ---")
try:
    from profit_mcp.profit.estado import _classificar_texto_conta as cls
    casos = {
        "S Sim 9876543210... v": "Simulador",
        "Replay 0001 v": "Replay",
        "XP Investimentos 1234567 v": "Outro",
        "Simone 123": "Outro",          # 'Sim' só como palavra inteira
        "": "Outro",
    }
    errados = {t: (cls(t), esp) for t, esp in casos.items() if cls(t) != esp}
    if errados:
        falha("classificar_conta", str(errados))
    else:
        ok("classificar_conta")
except Exception as e:
    falha("classificar_conta", str(e))


# 7b. Relógio por modelos de dígitos — puro
print("\n--- Dígitos do relógio ---")
try:
    from profit_mcp.profit.replay import _MODELOS_RELOGIO, _digito
    ok_exato = all(_digito(m) == d for d, m in _MODELOS_RELOGIO.items())
    ruido = _MODELOS_RELOGIO["7"][:-2] + "##"           # 2 pixels trocados
    if ok_exato and _digito(ruido) == "7" and _digito("#" * 48) is None:
        ok("digitos_relogio")
    else:
        falha("digitos_relogio", f"exato={ok_exato} ruido={_digito(ruido)}")
except Exception as e:
    falha("digitos_relogio", str(e))


# 7c. Export remove Conta/Titular — puro
print("\n--- Export sem dados pessoais ---")
try:
    import tempfile
    from pathlib import Path
    from profit_mcp.profit.relatorio import _remover_dados_pessoais
    tmp = Path(tempfile.mkdtemp()) / "x.csv"
    tmp.write_bytes(b"Conta: 987654321\r\nTitular: Fulano\r\nData: 01/01/2026\r\n\r\nAtivo;Abertura\r\n")
    _remover_dados_pessoais(tmp)
    b = tmp.read_bytes()
    if b"Conta" in b or b"Titular" in b or b"Ativo;Abertura" not in b:
        falha("export_sem_pessoais", repr(b))
    else:
        ok("export_sem_pessoais")
except Exception as e:
    falha("export_sem_pessoais", str(e))


# 8. Conexão usa a janela principal, não o TReplayForm
print("\n--- Janela principal da conexão ---")
try:
    from profit_mcp.profit.replay import _get_class
    classe = _get_class(conn.hwnd_principal)
    if classe == "TProfitChartForm":
        ok("hwnd_principal")
    else:
        falha("hwnd_principal", f"classe {classe}")
except Exception as e:
    falha("hwnd_principal", str(e))


# 9. Automação de Estratégias: leitura da grade (puro)
print("\n--- Automação: parsing da grade ---")
try:
    from profit_mcp.profit.automacao import _colunas, _normalizar_ativo
    from profit_mcp.profit.ocr import Palavra
    casos = {"[R)WINZ26": "[R]WINZ26", "[RIw1NZ26": "[R]WINZ26", "WINZ26": "WINZ26"}
    errados = {k: _normalizar_ativo(k) for k, v in casos.items() if _normalizar_ativo(k) != v}
    if errados:
        falha("normalizar_ativo", str(errados))
    else:
        ok("normalizar_ativo ([R] lido errado pelo OCR)")
    cab = [Palavra(0, x, 4, w, 9, t) for x, w, t in (
        (76, 31, "Status"), (194, 29, "Conta"), (284, 39, "Carteira"),
        (378, 25, "Ativo"), (457, 36, "Período"), (537, 36, "Posição"))]
    col = _colunas(cab)
    if col["centro_status"] == 91 and col["Conta"][0] < 160 < col["Conta"][1] \
            and col["Ativo"][0] < 371 < col["Ativo"][1]:
        ok("colunas da grade (Conta isolada, botão sob 'Status')")
    else:
        falha("colunas", str(col))
except Exception as e:
    falha("automacao_parsing", str(e))


# 10. Job: filtro das operações do dia e cor do botão de status (puros)
print("\n--- Job em lote: filtro por data ---")
try:
    import tempfile
    from pathlib import Path
    from profit_mcp.jobs.replay_dia import filtrar_dia
    from profit_mcp.profit.automacao import classificar_cor_status
    d = Path(tempfile.mkdtemp())
    (d / "a.csv").write_text("Data: x\nAtivo;Abertura;Fechamento\n"
                             "[R] WINZ26;09/12/2026 09:05:54;09/12/2026 09:11:04\n"
                             "[R] WINZ26;10/12/2026 09:05:54;10/12/2026 09:11:04\n",
                             encoding="utf-8")
    m, f = filtrar_dia(d / "a.csv", "10/12/2026", d / "b.csv")
    corpo = (d / "b.csv").read_text(encoding="utf-8")
    if (m, f) == (1, 1) and "09/12/2026" not in corpo and corpo.startswith("Data: x"):
        ok("filtrar_dia (só a data do replay)")
    else:
        falha("filtrar_dia", f"{m},{f}: {corpo!r}")
    cores = {(62, 119, 169): "Executando", (111, 111, 113): "Pausado",
             (102, 102, 103): "Pausado", (130, 60, 170): "Iniciando"}
    erradas = {k: classificar_cor_status(k) for k, v in cores.items()
               if classificar_cor_status(k) != v}
    if erradas:
        falha("cor_status", str(erradas))
    else:
        ok("cor do botão de status (Pausado/Executando/Iniciando)")
    from profit_mcp.profit.automacao import valores_nao_zero
    v1 = valores_nao_zero("R$ 0,00 0,00 pts R$ 881,00 67,77 pts".split())
    v2 = valores_nao_zero("R$ 0,00 0,00 pts R$ -0,00 - -".split())
    v3 = valores_nao_zero("R$ -1.234,50 x".split())
    if v1 == ["881,00", "67,77"] and v2 == [] and v3 == ["-1.234,50"]:
        ok("valores não-zero da grade (checagem da conta do relatório)")
    else:
        falha("valores_nao_zero", f"{v1} {v2} {v3}")
    from profit_mcp.profit.replay import contrato_da_data
    esperado = {"12/12/2025": "WINZ25", "17/12/2025": "WINZ25", "18/12/2025": "WING26",
                "12/12/2024": "WINZ24", "17/12/2024": "WINZ24", "19/12/2024": "WING25",
                "03/11/2026": "WINZ26", "15/06/2026": "WINM26"}
    errados = {d: contrato_da_data("WIN", d) for d, c in esperado.items()
               if contrato_da_data("WIN", d) != c}
    if errados:
        falha("contrato_da_data", str(errados))
    else:
        ok("contrato do WIN pela data (vencimento na quarta mais próxima do dia 15)")
    from profit_mcp.profit.automacao import tem_posicao
    com = tem_posicao("2 C Zerar R$ 8,00 20,00 pts R$ 1.225,00 85,07 pts".split())
    sem = tem_posicao("R$ 0,00 0,00 pts".split())
    if com and not sem:
        ok("posição aberta na instância (2 C / Zerar)")
    else:
        falha("tem_posicao", f"{com} {sem}")
    from datetime import datetime as _dt
    from profit_mcp.jobs.replay_dia import (
        RECUO_MEIA_NOITE, _segundos, segundos_ate_meia_noite)
    recuo_curto = _segundos("10:42:10") - _segundos("10:42:00")
    recuo_virada = _segundos("23:59:58") - _segundos("00:00:05")
    falta = segundos_ate_meia_noite(_dt(2026, 12, 12, 23, 9, 0))
    if recuo_curto < RECUO_MEIA_NOITE < recuo_virada and falta == 51 * 60:
        ok("relógio: recuo de segundos ignorado, virada detectada; espera da meia-noite")
    else:
        falha("relogio", f"{recuo_curto} {recuo_virada} {falta}")
except Exception as e:
    falha("job_lote", str(e))


# Resumo
print("\n" + "=" * 50)
if erros:
    print(f"FALHAS ({len(erros)}):")
    for e in erros:
        print(f"  ❌ {e}")
else:
    print("Fase 3 completa! Todos os testes passaram.")

print("\nNOTA: Testes de controle (play/pause/stop/data/velocidade)")
print("só podem ser executados com o Replay aberto no Profit.")
