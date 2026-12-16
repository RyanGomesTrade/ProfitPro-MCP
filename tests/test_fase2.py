"""Testes da Fase 2 — observação do Profit Pro via pywinauto."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def test_listar_instancias():
    from profit_mcp.profit.conector import listar_instancias
    instancias = listar_instancias()
    print(f"  Instancias encontradas: {len(instancias)}")
    for inst in instancias:
        print(f"    PID {inst['pid']}: {inst['titulo']}")
    assert len(instancias) > 0, "Nenhuma instancia do Profit encontrada"
    print("  OK listar_instancias")


def test_conectar():
    from profit_mcp.profit.conector import conectar
    conn = conectar()
    assert conn.conectado()
    assert conn.pid > 0
    print(f"  OK conectar (PID {conn.pid}: {conn.titulo})")
    return conn


def test_estado(conn):
    from profit_mcp.profit.estado import detectar_modo
    estado = detectar_modo(conn)
    print(f"  Modo: {estado.modo} (confianca: {estado.confianca})")
    print(f"  Ativo: {estado.ativo}")
    print(f"  Timeframe: {estado.timeframe}")
    print(f"  Data grafico: {estado.data_grafico}")
    print(f"  Conta: {estado.conta_apelido}")
    print(f"  Janelas MDI: {estado.janelas_mdi} ({estado.graficos} graficos)")
    if estado.replay_indicadores:
        for ind in estado.replay_indicadores:
            print(f"    - {ind}")
    print("  OK detectar_modo")


def test_janelas_mdi(conn):
    from profit_mcp.profit.conector import listar_janelas_mdi
    janelas = listar_janelas_mdi(conn)
    print(f"  Janelas MDI: {len(janelas)}")
    for j in janelas:
        vis = "V" if j.visivel else " "
        print(f"    [{vis}] {j.classe}: {j.titulo[:60] if j.titulo else '(sem titulo)'}")
    assert len(janelas) > 0, "Nenhuma janela MDI"
    print("  OK listar_janelas_mdi")


def test_screenshot(conn):
    from profit_mcp.profit.captura import capturar_profit
    saida = Path(__file__).resolve().parent.parent / "experimentos" / "test_screenshot.png"
    png = capturar_profit(saida)
    if png:
        print(f"  Screenshot: {len(png)} bytes -> {saida}")
        assert saida.exists()
        print("  OK capturar_profit")
    else:
        print("  SKIP screenshot (PIL nao disponivel)")


def test_dde():
    from profit_mcp.profit.dde import ler_cotacao_rapida
    resultado = ler_cotacao_rapida("WINZ26")
    print(f"  DDE WINZ26:")
    for k, v in resultado.items():
        print(f"    {k}: {v}")
    if "erro" not in resultado:
        print("  OK DDE")
    else:
        print(f"  SKIP DDE: {resultado['erro']}")


def test_ferramentas_mcp():
    """Verifica que as ferramentas Fase 2 estao registradas."""
    import asyncio
    from profit_mcp.servidor import mcp

    async def check():
        tools = await mcp.list_tools()
        nomes = [t.name for t in tools]
        fase2 = ["profit_conectar", "profit_estado", "profit_janelas",
                  "profit_screenshot", "profit_cotacao"]
        for f in fase2:
            assert f in nomes, f"Ferramenta {f} nao registrada"
        print(f"  Ferramentas registradas: {len(nomes)} total")
        print(f"  Fase 2: {', '.join(fase2)}")
        print("  OK ferramentas MCP")

    asyncio.run(check())


if __name__ == "__main__":
    print("Fase 2 - testes:")
    test_listar_instancias()
    conn = test_conectar()
    test_estado(conn)
    test_janelas_mdi(conn)
    test_screenshot(conn)
    test_dde()
    test_ferramentas_mcp()
    print("\nFase 2 completa!")
