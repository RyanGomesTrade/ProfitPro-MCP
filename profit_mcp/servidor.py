"""Profit Pro MCP — Servidor Fase 1+2+3 (arquivos + observação + replay).

Uso autônomo:
  testar_estrategia     — testa uma estratégia do começo ao fim com um pedido só
  profit_diagnostico    — confere o ambiente e diz o que falta e quem resolve

Ferramentas Fase 1 (arquivos):
  importar_relatorio    — importa CSV de operações ou candles para um experimento
  listar_experimentos   — lista experimentos no banco
  operacoes             — lista operações de um experimento
  metricas              — calcula métricas de um experimento
  comparar              — compara métricas de dois ou mais experimentos
  analisar              — onde a estratégia ganha e perde
  gerar_excel           — gera relatório Excel de um experimento

Ferramentas Fase 2 (observação):
  profit_conectar       — conecta a uma instância do Profit por PID ou título
  profit_estado         — detecta modo (Replay/Sim/Real), ativo, timeframe
  profit_janelas        — lista janelas MDI do Profit
  profit_screenshot     — captura screenshot da janela do Profit
  profit_cotacao        — lê cotação via DDE

Ferramentas Fase 3 (controle Replay):
  profit_replay            — abre/fecha painel de Replay e mostra estado
  profit_replay_mapear     — mapeia controles do painel de Replay
  profit_replay_requisitar — carrega dados históricos (clica Requisitar)
  profit_replay_finalizar  — encerra Replay e descarrega dados (clica Finalizar)
  profit_replay_play       — inicia Replay (exige modo Replay)
  profit_replay_pausar     — pausa Replay
  profit_replay_parar      — para Replay
  profit_replay_data       — define data do Replay
  profit_replay_velocidade — define velocidade do Replay
  profit_relatorio_exportar — exporta o Relatório de Performance e importa no banco
  profit_replay_dia_iniciar — job: um dia inteiro de Replay + exportação
  job_status / job_cancelar — acompanham/param o job

Transporte: stdio (o Claude Code se conecta direto).
"""
from __future__ import annotations

import logging
import sys
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import List, Optional

try:
    from mcp.server.fastmcp import FastMCP
except (ImportError, ModuleNotFoundError):
    from mcp.server.mcpserver import MCPServer as FastMCP

from . import __version__
from .banco.repositorio import Repositorio
from .relatorios import analise as mod_analise
from .relatorios import metricas as mod_metricas
from .relatorios.excel import gerar as gerar_excel
from .relatorios.leitor_candles import CandleCSVInvalido, ler as ler_candles
from .relatorios.leitor_operacoes import CSVInvalido, ler as ler_relatorio

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.StreamHandler(sys.stderr)]
)
log = logging.getLogger("profit_mcp")

INSTRUCOES = """\
Controla o Replay do Profit Pro (Nelogica) para testar estratégias em conta Simulador e
analisar os resultados. Nunca opera conta real.

Para testar uma estratégia:
1. testar_estrategia(estrategia, inicio, fim). Ela conecta ao Profit, confere tudo, abre as
   janelas, escolhe pregões e contrato, cria o experimento e começa. Não é preciso chamar
   profit_conectar, profit_replay_* nem profit_estrategia_* antes.
2. Se algo faltar, ela devolve a lista com ❌ e a frase "Peça ao usuário". Repasse só esses
   passos, espere a confirmação e chame de novo. Não tente contornar.
3. Acompanhe com job_status(esperar=50): a chamada espera uma novidade e informa a previsão.
   Um pregão leva cerca de 1 h a 10x. O teste roda num processo próprio e continua mesmo que
   a conversa termine; job_status sem id acha o último.
4. No fim: analisar(experimento_id) para mostrar onde a estratégia ganha e perde, e
   gerar_relatorio_excel se o usuário quiser a planilha.

Estratégia de dólar ou com mais de um ativo: passe ativo='WDO' ou 'WIN'; o contrato de cada
data é escolhido sozinho. Sem período informado, use o padrão (último pregão). Vários dias: diga ao usuário quanto tempo
vai levar. Pedido só sobre resultados já importados: listar_experimentos, metricas, comparar e
analisar, sem tocar no Profit. Algo estranho na tela: profit_diagnostico e profit_screenshot.

Decisões do usuário, nunca suas: aceitar_aviso=True (aviso do Profit sobre o código da
estratégia), descartar_replay=True e criar_automacoes=True (cria as automações [R] que faltam
copiando a que já existe). Zerar posição, trocar de conta, criar a primeira automação [R] e
cadastrar conta permitida são feitos por ele no Profit ou no terminal. A carteira do relatório
não precisa ser escolhida: o teste abre o relatório pela própria automação.

Ao comentar resultados, descreva o que aconteceu no período testado, cite quantos dias e
operações são e não prometa que se repete nem recomende operar em conta real.
"""

mcp = FastMCP(
    "Profit Pro MCP",
    version=__version__,
    instructions=INSTRUCOES,
)


@mcp.prompt()
def testar(estrategia: str, inicio: str = "", fim: str = "") -> str:
    """Testa uma estratégia no Replay e explica o resultado."""
    quando = f" de {inicio} a {fim or inicio}" if inicio else " no último pregão"
    return (f"Teste a estratégia '{estrategia}' no Replay do Profit{quando} com "
            "testar_estrategia, acompanhe até o fim com job_status e depois me mostre, com "
            "analisar, onde ela ganha e onde perde.")

_repo: Optional[Repositorio] = None


def repo() -> Repositorio:
    global _repo
    if _repo is None:
        _repo = Repositorio()
        log.info("Banco aberto em %s", _repo.caminho)
    return _repo


@mcp.tool()
def importar_relatorio(
    caminho: str,
    experimento: Optional[str] = None,
    experimento_id: Optional[int] = None,
    tipo: str = "auto",
) -> str:
    """Importa um CSV do Profit (relatório de operações ou candles) para o banco.

    Args:
        caminho: Caminho absoluto do arquivo CSV.
        experimento: Nome do experimento (cria um novo se não existir).
        experimento_id: ID de um experimento existente (alternativa ao nome).
        tipo: 'operacoes', 'candles' ou 'auto' (tenta detectar).
    """
    p = Path(caminho)
    if not p.exists():
        return f"❌ Arquivo não encontrado: {caminho}"
    conteudo = p.read_bytes()
    r = repo()

    if experimento_id:
        exp = r.obter_experimento(experimento_id)
        if not exp:
            return f"❌ Experimento {experimento_id} não encontrado"
        exp_id = experimento_id
        exp_nome = exp["nome"]
    elif experimento:
        exp_id, exp_nome = _experimento(r, experimento), experimento
    else:
        exp_nome = f"import_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
        exp_id = r.criar_experimento(nome=exp_nome)

    if tipo == "candles":
        return _importar_candles(r, conteudo, exp_id, exp_nome, p.name)
    elif tipo == "operacoes":
        return _importar_operacoes(r, conteudo, exp_id, exp_nome, p.name)

    try:
        return _importar_operacoes(r, conteudo, exp_id, exp_nome, p.name)
    except CSVInvalido:
        pass
    try:
        return _importar_candles(r, conteudo, exp_id, exp_nome, p.name)
    except CandleCSVInvalido:
        pass
    return f"❌ Não consegui ler {p.name} como relatório de operações nem como candles"


def _experimento(r: Repositorio, nome: str) -> int:
    """Id do experimento com esse nome, criando se não existir."""
    existente = next((e for e in r.listar_experimentos() if e["nome"] == nome), None)
    return existente["id"] if existente else r.criar_experimento(nome=nome)


def _importar_operacoes(r: Repositorio, conteudo: bytes, exp_id: int,
                        exp_nome: str, arquivo: str) -> str:
    leitura = ler_relatorio(conteudo)
    if r.lote_existe(exp_id, leitura.lote):
        return (f"⚠️ Lote {leitura.lote} já importado no experimento '{exp_nome}'. "
                "Mesmo arquivo — nada a fazer.")
    imp_id = r.registrar_importacao(
        experimento_id=exp_id, arquivo=arquivo, lote=leitura.lote,
        formato=leitura.formato, descricao=leitura.descricao,
        total_operacoes=len(leitura.operacoes), total_erros=len(leitura.erros))

    ops = []
    for op in leitura.operacoes:
        ops.append({
            "linha": op.linha,
            "data": op.data.isoformat(),
            "entrada": op.entrada.isoformat() if op.entrada else None,
            "saida": op.saida.isoformat() if op.saida else None,
            "ativo": op.ativo,
            "lado": op.lado,
            "qtd": str(op.qtd) if op.qtd is not None else None,
            "preco_entrada": str(op.preco_entrada) if op.preco_entrada is not None else None,
            "preco_saida": str(op.preco_saida) if op.preco_saida is not None else None,
            "resultado": str(op.resultado),
            "custos": str(op.custos),
            "observacao": op.observacao,
        })
    r.inserir_operacoes(imp_id, ops)

    partes = [
        f"✅ Importado '{arquivo}' → experimento '{exp_nome}' (id={exp_id})",
        f"   Formato: {leitura.descricao}",
        f"   Lote: {leitura.lote}",
        f"   Operações: {len(leitura.operacoes)} ok, {len(leitura.erros)} erros",
    ]
    if leitura.erros:
        for n, motivo in leitura.erros[:5]:
            partes.append(f"   ⚠️ Linha {n}: {motivo}")
        if len(leitura.erros) > 5:
            partes.append(f"   ... e mais {len(leitura.erros) - 5} erros")
    if leitura.avisos:
        for a in leitura.avisos:
            partes.append(f"   ⚠️ {a}")
    return "\n".join(partes)


def _importar_candles(r: Repositorio, conteudo: bytes, exp_id: int,
                      exp_nome: str, arquivo: str) -> str:
    leitura = ler_candles(conteudo)
    candles = []
    for c in leitura.candles:
        candles.append({
            "ativo": c.ativo,
            "timestamp": c.timestamp.isoformat(),
            "abertura": str(c.abertura),
            "maxima": str(c.maxima),
            "minima": str(c.minima),
            "fechamento": str(c.fechamento),
            "volume": str(c.volume),
            "negocios": c.negocios,
        })
    inseridos = r.inserir_candles(exp_id, leitura.lote, candles)
    return (
        f"✅ Candles importados → experimento '{exp_nome}' (id={exp_id})\n"
        f"   Ativo: {leitura.ativo} | Timeframe: {leitura.timeframe}\n"
        f"   Período: {leitura.inicio} a {leitura.fim}\n"
        f"   Total: {leitura.total} candles ({inseridos} novos)")


@mcp.tool()
def listar_experimentos() -> str:
    """Lista todos os experimentos no banco."""
    exps = repo().listar_experimentos()
    if not exps:
        return "Nenhum experimento ainda. Use importar_relatorio para criar."
    linhas = ["Experimentos:"]
    for e in exps:
        linhas.append(
            f"  [{e['id']}] {e['nome']} — {e['total_ops']} ops, "
            f"{e['total_candles']} candles ({e['criado_em']})"
            + (f" tags={e['tags']}" if e['tags'] else ""))
    return "\n".join(linhas)


@mcp.tool()
def operacoes(experimento_id: int, limite: int = 50, offset: int = 0) -> str:
    """Lista operações de um experimento.

    Args:
        experimento_id: ID do experimento.
        limite: Máximo de operações a retornar (padrão 50).
        offset: Pular as primeiras N operações.
    """
    r = repo()
    exp = r.obter_experimento(experimento_id)
    if not exp:
        return f"❌ Experimento {experimento_id} não encontrado"
    total = r.contar_operacoes(experimento_id)
    ops = r.listar_operacoes(experimento_id, limite, offset)
    if not ops:
        return f"Nenhuma operação no experimento '{exp['nome']}'"
    linhas = [f"Operações de '{exp['nome']}' ({offset+1}-{offset+len(ops)} de {total}):"]
    for op in ops:
        sinal = "+" if Decimal(op["resultado"]) >= 0 else ""
        linhas.append(
            f"  {op['data']} {op.get('ativo') or '?'} {op.get('lado') or '?'} "
            f"x{op.get('qtd') or '?'} → {sinal}{op['resultado']}")
    return "\n".join(linhas)


def _capital(capital: Optional[float]) -> Optional[Decimal]:
    return None if capital is None else Decimal(str(capital))


@mcp.tool()
def analisar(experimento_id: int, custo_contrato: float = 0,
             minutos_longa: float = 60) -> str:
    """Mostra onde a estratégia ganha e perde: por horário, dia da semana, lado,
    quantidade e duração; operações longas; peso dos piores dias; efeito dos custos.

    Só descreve o histórico. Grupos marcados com * têm poucas operações ou poucos dias.

    Args:
        experimento_id: ID do experimento.
        custo_contrato: Custo de ida e volta por contrato, em R$ (padrão 0).
        minutos_longa: A partir de quantos minutos a operação conta como longa.
    """
    r = repo()
    exp = r.obter_experimento(experimento_id)
    if not exp:
        return f"❌ Experimento {experimento_id} não encontrado"
    try:
        a = mod_analise.analisar(r.listar_operacoes(experimento_id, limite=-1),
                                 Decimal(str(custo_contrato)), minutos_longa)
    except ValueError as e:
        return f"❌ {e}"
    return mod_analise.texto(a, exp["nome"])


@mcp.tool()
def metricas(experimento_id: int, capital: Optional[float] = None) -> str:
    """Calcula métricas de trading de um experimento.

    Args:
        experimento_id: ID do experimento.
        capital: Saldo inicial em R$, para o drawdown em % (opcional).
    """
    r = repo()
    exp = r.obter_experimento(experimento_id)
    if not exp:
        return f"❌ Experimento {experimento_id} não encontrado"
    dados = r.dados_metricas(experimento_id)
    if not dados:
        return f"Sem operações no experimento '{exp['nome']}'"
    try:
        m = mod_metricas.calcular(dados, _capital(capital))
    except ValueError as e:
        return f"❌ {e}"
    linhas = [f"Métricas — {exp['nome']}:"]
    excluir = {"curva_acumulada", "erro"}
    for k, v in m.items():
        if k in excluir:
            continue
        label = k.replace("_", " ").replace("%", "%").title()
        linhas.append(f"  {label}: {v}")
    return "\n".join(linhas)


@mcp.tool()
def comparar(ids: str) -> str:
    """Compara métricas de dois ou mais experimentos lado a lado.

    Args:
        ids: IDs separados por vírgula (ex.: '1,2,3').
    """
    r = repo()
    lista_ids = [int(x.strip()) for x in ids.split(",")]
    nomes = []
    lista_m = []
    for eid in lista_ids:
        exp = r.obter_experimento(eid)
        if not exp:
            return f"❌ Experimento {eid} não encontrado"
        dados = r.dados_metricas(eid)
        if not dados:
            return f"Sem operações no experimento '{exp['nome']}'"
        nomes.append(exp["nome"])
        lista_m.append(mod_metricas.calcular(dados))
    tabela = mod_metricas.comparar(lista_m, nomes)
    linhas = ["Comparação:"]
    header = "  {:30s}".format("Métrica") + "".join(f"  {n:>18s}" for n in nomes)
    linhas.append(header)
    linhas.append("  " + "-" * len(header.strip()))
    for row in tabela:
        l = "  {:30s}".format(row["metrica"])
        for n in nomes:
            l += f"  {str(row[n]):>18s}"
        linhas.append(l)
    return "\n".join(linhas)


@mcp.tool()
def gerar_relatorio_excel(
    experimento_id: int,
    caminho: Optional[str] = None,
    capital: Optional[float] = None,
    custo_contrato: float = 0,
) -> str:
    """Gera um relatório Excel (.xlsx) com operações, métricas, análise e curva de capital.

    Args:
        experimento_id: ID do experimento.
        caminho: Caminho de saída (opcional, padrão: experimentos/<nome>.xlsx).
        capital: Saldo inicial em R$, para o drawdown em % (opcional).
        custo_contrato: Custo de ida e volta por contrato, em R$ (padrão 0).
    """
    r = repo()
    exp = r.obter_experimento(experimento_id)
    if not exp:
        return f"❌ Experimento {experimento_id} não encontrado"
    dados = r.dados_metricas(experimento_id)
    if not dados:
        return f"Sem operações no experimento '{exp['nome']}'"
    ops = r.listar_operacoes(experimento_id, limite=-1)
    try:
        m = mod_metricas.calcular(dados, _capital(capital))
        a = mod_analise.analisar(ops, Decimal(str(custo_contrato)))
    except ValueError as e:
        return f"❌ {e}"

    if caminho:
        saida = Path(caminho)
    else:
        saida = Path(__file__).resolve().parent.parent / "experimentos" / f"{exp['nome']}.xlsx"

    gerar_excel(saida, ops, m, exp["nome"], a)
    return f"✅ Excel gerado: {saida}"


##############################################################################
# Fase 2 — Observação
##############################################################################

@mcp.tool()
def profit_conectar(
    pid: Optional[int] = None,
    titulo: Optional[str] = None,
) -> str:
    """Conecta a uma instância do Profit Pro.

    Se nem pid nem titulo forem dados, conecta à única instância rodando.
    Com dois Profits abertos, especifique pid ou titulo.

    Args:
        pid: PID do processo profitchart.exe (opcional).
        titulo: Texto no título da janela para buscar (opcional).
    """
    from .profit.conector import conectar, listar_instancias

    instancias = listar_instancias()
    if not instancias:
        return "❌ Nenhuma instância do Profit Pro encontrada"

    try:
        conn = conectar(pid=pid, titulo=titulo)
    except RuntimeError as e:
        linhas = [f"❌ {e}", "", "Instâncias encontradas:"]
        for inst in instancias:
            linhas.append(f"  PID {inst['pid']}: {inst['titulo']}")
        return "\n".join(linhas)

    return (
        f"✅ Conectado ao Profit Pro\n"
        f"   PID: {conn.pid}\n"
        f"   Título: {conn.titulo}")


@mcp.tool()
def profit_estado() -> str:
    """Detecta o estado atual do Profit: modo (Replay/Simulador/Real), ativo, timeframe, conta.

    Requer profit_conectar primeiro.
    """
    from .profit.estado import detectar_modo

    try:
        estado = detectar_modo()
    except RuntimeError as e:
        return f"❌ {e}"

    linhas = [
        f"Estado do Profit:",
        f"  Modo: {estado.modo} (confiança: {estado.confianca})",
    ]
    if estado.ativo:
        linhas.append(f"  Ativo: {estado.ativo}")
    if estado.timeframe:
        linhas.append(f"  Timeframe: {estado.timeframe}")
    if estado.data_grafico:
        linhas.append(f"  Data gráfico: {estado.data_grafico}")
    if estado.conta_apelido:
        linhas.append(f"  Conta: {estado.conta_apelido}")
    linhas.append(f"  Janelas MDI: {estado.janelas_mdi} ({estado.graficos} gráficos)")
    if estado.replay_indicadores:
        linhas.append(f"  Indicadores de Replay:")
        for ind in estado.replay_indicadores:
            linhas.append(f"    • {ind}")
    return "\n".join(linhas)


@mcp.tool()
def profit_janelas(todas: bool = False) -> str:
    """Lista janelas MDI do Profit (gráficos, automações, relatórios, etc.).

    Por padrão mostra só janelas relevantes (gráficos, automações, relatórios, editor).
    Com todas=True mostra inclusive painéis internos.

    Args:
        todas: Se True, lista todas as 300+ janelas internas. Padrão: False.
    """
    import re as _re

    from .profit.conector import CLASSES_MDI_RELEVANTES, exigir_conexao, listar_janelas_mdi

    try:
        conn = exigir_conexao()
    except RuntimeError as e:
        return f"❌ {e}"

    janelas = listar_janelas_mdi(conn)
    if not janelas:
        return "Nenhuma janela MDI encontrada"

    if not todas:
        relevantes = [j for j in janelas if j.classe in CLASSES_MDI_RELEVANTES]
    else:
        relevantes = janelas

    linhas = [f"Janelas MDI ({len(relevantes)} de {len(janelas)} total):"]
    for j in relevantes:
        vis = "V" if j.visivel else " "
        titulo = _re.sub(r"\d{5,}", "<número>", j.titulo) or "(sem título)"
        linhas.append(f"  [{vis}] {j.classe}: {titulo} (hwnd={j.hwnd})")
    return "\n".join(linhas)


@mcp.tool()
def profit_screenshot(
    caminho: Optional[str] = None,
    hwnd: Optional[int] = None,
) -> str:
    """Captura screenshot da janela do Profit, com conta e titular tapados de preto.

    Args:
        caminho: Caminho para salvar o PNG (opcional, padrão: experimentos/screenshot.png).
            Não sobrescreve um arquivo existente que não seja o padrão.
        hwnd: Handle de uma janela do Profit conectado (opcional, padrão: janela principal).
    """
    from .profit.conector import exigir_conexao, pid_da_janela
    from .profit.privacidade import screenshot_seguro

    try:
        conn = exigir_conexao()
    except RuntimeError as e:
        return f"❌ {e}"

    if caminho:
        saida = Path(caminho)
        if saida.suffix.lower() != ".png":
            return "❌ O caminho precisa terminar em .png"
        if saida.exists():
            return f"❌ {saida} já existe: escolha outro nome"
    else:
        saida = Path(__file__).resolve().parent.parent / "experimentos" / "screenshot.png"
    if hwnd and pid_da_janela(hwnd) != conn.pid:
        return "❌ Essa janela não é do Profit conectado: recusado"

    try:
        png = screenshot_seguro(hwnd or conn.hwnd_principal, saida)
    except Exception as e:
        return f"❌ Erro ao capturar: {e}"

    return f"✅ Screenshot salva: {saida} ({len(png)} bytes)"


@mcp.tool()
def profit_cotacao(
    ativo: str,
    campos: str = "ULT,ABE,MAX,MIN,FEC,VOL,NEG,VAR",
) -> str:
    """Lê cotação de um ativo via DDE do Profit.

    O Profit precisa estar rodando com DDE habilitado.

    Args:
        ativo: Código do ativo (ex.: 'WINZ26', 'WINFUT').
        campos: Campos separados por vírgula (padrão: ULT,ABE,MAX,MIN,FEC,VOL,NEG,VAR).
    """
    from .profit.dde import ler_cotacao_rapida

    campos_tuple = tuple(c.strip() for c in campos.split(","))
    resultado = ler_cotacao_rapida(ativo, campos_tuple)

    if "erro" in resultado:
        return f"❌ {resultado['erro']}"

    linhas = [f"Cotação {ativo}:"]
    for k, v in resultado.items():
        if k == "ativo":
            continue
        linhas.append(f"  {k}: {v or '—'}")
    return "\n".join(linhas)


##############################################################################
# Fase 3 — Controle Replay
##############################################################################

@mcp.tool()
def profit_replay(acao: str = "estado") -> str:
    """Abre/fecha o painel de Replay e mostra seu estado.

    Args:
        acao: 'abrir', 'fechar' ou 'estado' (padrão).
    """
    from .profit.conector import exigir_conexao
    from .profit.replay import abrir_painel, fechar_painel, ler_estado_replay, obter_painel

    try:
        conn = exigir_conexao()
    except RuntimeError as e:
        return f"❌ {e}"

    if acao == "abrir":
        try:
            painel = abrir_painel(conn)
        except RuntimeError as e:
            return f"❌ {e}"
        return (f"✅ Painel de Replay aberto\n"
                f"   Controles: {len(painel.controles)}")
    elif acao == "fechar":
        ok = fechar_painel(conn)
        return "✅ Painel de Replay fechado" if ok else "❌ Não foi possível fechar"
    else:
        estado = ler_estado_replay(conn, com_ocr=True)
        linhas = [f"Replay:"]
        linhas.append(f"  Painel: {'aberto' if estado.painel_aberto else 'fechado'}")
        if estado.painel_aberto:
            linhas.append(f"  Em execução: {'sim' if estado.em_execucao else 'não'}")
            if estado.ativo:
                linhas.append(f"  Ativo: {estado.ativo}")
            if estado.data_selecionada:
                linhas.append(f"  Data: {estado.data_selecionada}")
            if estado.horario:
                linhas.append(f"  Horário do replay: {estado.horario}")
            if estado.velocidade:
                linhas.append(f"  Velocidade: {estado.velocidade}")
            if estado.progresso:
                linhas.append(f"  Progresso: {estado.progresso}")
        return "\n".join(linhas)


@mcp.tool()
def profit_replay_mapear() -> str:
    """Mapeia e classifica os controles dentro do painel de Replay.

    Requer que o painel de Replay esteja aberto (use profit_replay acao='abrir').
    Útil para debug e para verificar que controles estão disponíveis.
    """
    from .profit.conector import exigir_conexao
    from .profit.replay import mapear_controles

    try:
        conn = exigir_conexao()
    except RuntimeError as e:
        return f"❌ {e}"

    mapa = mapear_controles(conn)
    if not mapa:
        return "❌ Painel de Replay não está aberto ou não tem controles visíveis"

    linhas = ["Controles do painel de Replay:"]
    for funcao, ctrls in sorted(mapa.items()):
        label = funcao or "(não classificado)"
        linhas.append(f"\n  [{label}]:")
        for c in ctrls:
            vis = "V" if c.visivel else " "
            linhas.append(
                f"    [{vis}] hwnd={c.hwnd} {c.classe}: '{c.titulo}' "
                f"({c.rect[2]-c.rect[0]}x{c.rect[3]-c.rect[1]})")
    return "\n".join(linhas)


@mcp.tool()
def profit_replay_requisitar() -> str:
    """Carrega dados históricos no Replay (clica 'Requisitar').

    Requer painel de Replay aberto com ativo e data configurados.
    Após carregar, o Replay fica em estado 'Pronto' para Play.
    EXIGE modo Replay ou Simulador confirmado.
    """
    from .profit.estado import exigir_modo_seguro
    from .profit.replay import CARREGANDO, requisitar_replay

    if recusa := _sem_job():
        return recusa
    try:
        exigir_modo_seguro()
        er = requisitar_replay()
    except RuntimeError as e:
        return f"❌ {e}"
    if er.progresso == CARREGANDO:
        return "⏳ Ainda carregando os dados do dia: acompanhe com profit_replay"
    return f"✅ Dados do Replay carregados ({er.ativo}, status: {er.progresso}, {er.horario})"


@mcp.tool()
def profit_replay_finalizar() -> str:
    """Encerra o Replay e descarrega os dados (clica 'Finalizar').

    Responde 'Sim' à confirmação 'Parar o replay atual?' do Profit; o painel
    volta ao estado inicial com o botão Requisitar.
    EXIGE modo Replay ou Simulador confirmado.
    """
    from .profit.estado import exigir_modo_seguro
    from .profit.replay import finalizar_replay

    if recusa := _sem_job():
        return recusa
    try:
        exigir_modo_seguro()
        er = finalizar_replay()
        return f"✅ Replay finalizado (dados descarregados, status: {er.progresso})"
    except RuntimeError as e:
        return f"❌ {e}"


@mcp.tool()
def profit_replay_play() -> str:
    """Inicia/retoma o Replay (não faz nada se já estiver executando).

    Exige dados carregados (profit_replay_requisitar).
    EXIGE modo Replay ou Simulador confirmado.
    """
    from .profit.estado import exigir_modo_seguro
    from .profit.replay import replay_play

    if recusa := _sem_job():
        return recusa
    try:
        exigir_modo_seguro()
        er = replay_play()
    except RuntimeError as e:
        return f"❌ {e}"

    return f"▶️ Replay: {er.progresso} ({er.ativo})"


@mcp.tool()
def profit_replay_pausar() -> str:
    """Pausa o Replay (não faz nada se já estiver pausado).

    EXIGE modo Replay ou Simulador confirmado.
    """
    from .profit.estado import exigir_modo_seguro
    from .profit.replay import replay_pause

    if recusa := _sem_job():
        return recusa
    try:
        exigir_modo_seguro()
        er = replay_pause()
    except RuntimeError as e:
        return f"❌ {e}"

    return f"⏸️ Replay: {er.progresso} ({er.ativo})"


@mcp.tool()
def profit_replay_parar() -> str:
    """Para o Replay mantendo os dados carregados.

    O painel do Profit não tem botão de stop: equivale a pausar. Para
    descarregar os dados use profit_replay_finalizar.
    EXIGE modo Replay ou Simulador confirmado.
    """
    from .profit.estado import exigir_modo_seguro
    from .profit.replay import replay_stop

    if recusa := _sem_job():
        return recusa
    try:
        exigir_modo_seguro()
        er = replay_stop()
    except RuntimeError as e:
        return f"❌ {e}"

    return f"⏹️ Replay: {er.progresso} ({er.ativo})"


@mcp.tool()
def profit_replay_data(data: str) -> str:
    """Define a data do Replay e confere a data mostrada no painel.

    Só com o replay sem dados (use profit_replay_finalizar antes). Datas futuras
    são recusadas; no máximo 800 dias de distância da data atual do painel.

    Args:
        data: Data no formato dd/mm/aaaa (ex.: '11/12/2026').
    """
    from .profit.conector import exigir_conexao
    from .profit.estado import exigir_modo_seguro
    from .profit.replay import definir_data, obter_painel

    if recusa := _sem_job():
        return recusa
    try:
        conn = exigir_conexao()
        exigir_modo_seguro(conn)
    except RuntimeError as e:
        return f"❌ {e}"

    painel = obter_painel(conn)
    if not painel.visivel:
        return "❌ Painel de Replay não está aberto. Use profit_replay acao='abrir' primeiro."

    try:
        lida = definir_data(data, conn)
    except RuntimeError as e:
        return f"❌ {e}"

    return f"📅 Data do Replay definida e conferida: {lida}"


@mcp.tool()
def profit_replay_velocidade(valor: float = 0, passos: int = 0) -> str:
    """Muda a velocidade do Replay clicando ⏩ (mais rápido) / ⏪ (mais lento).

    A velocidade só aparece no status depois do Play.

    Args:
        valor: Multiplicador alvo (ex.: 2 para 2x, 0.5 para 0,5x). Ignorado se passos != 0.
        passos: Cliques relativos: positivo acelera, negativo desacelera (ex.: 1, -2).
    """
    from .profit.estado import exigir_modo_seguro
    from .profit.replay import definir_velocidade, ler_estado_replay, mudar_velocidade

    if not passos and valor <= 0:
        return "❌ Informe valor > 0 (multiplicador) ou passos != 0"
    if recusa := _sem_job():
        return recusa

    try:
        exigir_modo_seguro()
        if passos:
            for _ in range(min(abs(passos), 40)):
                mudar_velocidade(passos)
        else:
            definir_velocidade(valor)
        er = ler_estado_replay()
    except RuntimeError as e:
        return f"❌ {e}"

    return f"⚡ Velocidade do Replay: {er.velocidade} ({er.progresso})"


PASTA_EXPERIMENTOS = Path(__file__).resolve().parent.parent / "experimentos"


@mcp.tool()
def profit_relatorio_exportar(experimento: str) -> str:
    """Exporta a aba aberta do Relatório de Performance e importa no banco.

    Abre o relatório se não houver um visível. Salva em
    experimentos/<experimento>/operacoes_<data_hora>.csv (nunca sobrescreve),
    remove as linhas Conta/Titular do arquivo e importa as operações no
    experimento (criado se não existir). Conta e período do relatório ficam
    como estão na tela.
    EXIGE modo Replay ou Simulador confirmado.

    Args:
        experimento: Nome do experimento (também nome da pasta).
    """
    from .profit.estado import exigir_modo_seguro
    from .profit.relatorio import exportar_operacoes

    if recusa := _sem_job():
        return recusa
    try:
        pasta = _pasta_experimento(experimento)
        destino = pasta / f"operacoes_{datetime.now():%Y%m%d_%H%M%S}.csv"
        exigir_modo_seguro()
        arquivo = exportar_operacoes(destino)
    except RuntimeError as e:
        return f"❌ {e}"
    return f"📄 Exportado {arquivo}\n{_importar_export(experimento, arquivo)}"


def _pasta_experimento(experimento: str) -> Path:
    import re as _re
    nome = _re.sub(r"[^\w\-]+", "_", experimento).strip("_")
    if not nome:
        raise RuntimeError("Nome de experimento inválido")
    return PASTA_EXPERIMENTOS / nome


def _importar_export(experimento: str, arquivo: Path) -> str:
    r = repo()
    exp_id = _experimento(r, experimento)
    try:
        return _importar_operacoes(r, arquivo.read_bytes(), exp_id, experimento, arquivo.name)
    except CSVInvalido as e:
        return f"⚠️ Nada importado: {e} (relatório sem operações na conta/período da tela?)"


def _sem_job() -> Optional[str]:
    """Mensagem de recusa se um job de replay estiver controlando o painel."""
    from .jobs.replay_dia import job_ativo
    j = job_ativo()
    return f"❌ Job de replay {j.id} em andamento: use job_status / job_cancelar" if j else None


# ── Teste num pedido só ───────────────────────────────────────

@mcp.tool()
def profit_diagnostico(estrategia: str = "") -> str:
    """Confere se está tudo pronto para um teste e diz o que falta e quem resolve.

    Conecta ao Profit se preciso, abre o painel de Replay e o Relatório de Performance e
    confere tela, OCR, conta de simulação e avisos abertos. Com `estrategia`, confere também
    se ela existe na Automação, com instância [R] em conta Simulador e sem posição.
    Não inicia nada.

    Args:
        estrategia: Nome, ou parte do nome, da estratégia (opcional).
    """
    from .profit.diagnostico import preparar
    if recusa := _sem_job():
        return recusa
    p = preparar(estrategia)
    fim = "Pronto para testar." if p.pronto else "Ainda não dá para testar: resolva os itens com ❌."
    return f"{p.texto()}\n\n{fim}"


@mcp.tool()
def testar_estrategia(estrategia: str, inicio: str = "", fim: str = "", datas: str = "",
                      experimento: str = "",
                      ativo: str = "", velocidade: float = 10, horario_fim: str = "18:30:00",
                      aceitar_aviso: bool = False, descartar_replay: bool = False,
                      criar_automacoes: bool = False, so_planejar: bool = False) -> str:
    """Testa uma estratégia no Replay do começo ao fim. É a ferramenta principal.

    Confere o ambiente, abre o que faltar, escolhe os pregões (pula fim de semana e feriado)
    e o contrato de cada data (mini índice ou mini dólar), cria o experimento e roda em segundo plano: liga a
    estratégia, dá play, exporta e importa o relatório de cada dia. Se faltar algo que só o
    usuário faz, não começa e devolve a lista. Acompanhe com job_status.
    Só conta de simulação. Cerca de 1 h por pregão a 10x.

    Args:
        estrategia: Nome, ou parte do nome, da estratégia na Automação do Profit. Várias,
            separadas por vírgula, rodam juntas no mesmo replay; cada uma sai no seu
            experimento (o relatório de cada carteira é exportado à parte).
        inicio: Primeiro dia, dd/mm/aaaa. Vazio = último pregão encerrado.
        fim: Último dia, dd/mm/aaaa. Vazio = só o dia de início.
        datas: Em vez de início/fim, várias datas ou períodos separados por vírgula
            (ex.: "15/12/2023..31/12/2023, 15/12/2024..31/12/2024"). Fim de semana e
            feriado dentro de um período são pulados.
        experimento: Nome para guardar o resultado. Vazio = criado a partir da estratégia e datas.
        ativo: WIN ou WDO usa o contrato de cada data; um código completo (WDOF27) vale para
            todos os dias. Vazio = descobre pela instância [R] da estratégia.
        velocidade: Multiplicador, até 10.
        horario_fim: Horário do replay em que cada dia termina (HH:MM:SS).
        aceitar_aviso: Só com o OK do usuário: segue apesar do aviso do Profit sobre o código.
        descartar_replay: Só com o OK do usuário: descarta um replay pausado que esteja aberto.
        criar_automacoes: Só com o OK do usuário: cria as automações [R] que faltarem
            duplicando a instância [R] que a estratégia já tem (mesma conta Simulador e mesmos
            parâmetros), uma por contrato.
        so_planejar: Confere tudo e mostra o plano, sem começar.
    """
    import re as _re

    from .calendario import lista, periodo
    from .jobs.replay_dia import iniciar
    from .profit.diagnostico import preparar
    from .profit.replay import raiz_do_contrato

    if recusa := _sem_job():
        return recusa
    if not _re.fullmatch(r"\d{2}:\d{2}:\d{2}", horario_fim):
        return "❌ horario_fim no formato HH:MM:SS"
    if not 0 < velocidade <= 10:
        return "❌ velocidade entre 0 e 10"
    try:
        dias = lista(datas) if datas else periodo(inicio, fim)
    except RuntimeError as e:
        return f"❌ {e}"

    pedidas = [x.strip() for x in estrategia.split(",") if x.strip()]
    if not pedidas:
        return "❌ Informe a estratégia"
    preparos = []
    for n, pedida in enumerate(pedidas):  # a 1ª confere o ambiente; as outras, só a si
        p = preparar(pedida, dias, ativo, descartar_replay,
                     criar_automacoes and not so_planejar)
        if n:
            p.itens = [i for i in p.itens if i.nome == "Estratégia"]
        preparos.append(p)
    texto = "\n".join(p.texto() for p in preparos)
    if not all(p.pronto for p in preparos):
        return f"{texto}\n\nNão comecei: resolva os itens com ❌ e chame de novo."
    p = preparos[0]
    nomes_estr = list(dict.fromkeys(q.estrategia for q in preparos))
    if any(q.ativos != p.ativos for q in preparos):
        return (f"{texto}\n\n❌ As estratégias usam ativos diferentes nos mesmos dias: "
                "teste uma de cada vez ou informe o ativo")

    datas = [d.strftime("%d/%m/%Y") for d in dias]
    sufixo = f"{dias[0]:%Y%m%d}" + (f"_{dias[-1]:%Y%m%d}" if len(dias) > 1 else "")
    # cada estratégia num experimento: as carteiras são exportadas separadas
    if len(nomes_estr) == 1:
        exps = {nomes_estr[0]: _nome_livre(experimento or f"{nomes_estr[0]}_{sufixo}")}
    else:
        exps = {n: _nome_livre(f"{experimento}_{n}" if experimento else f"{n}_{sufixo}")
                for n in nomes_estr}
    nome = exps[nomes_estr[0]]
    from .jobs.replay_dia import _segundos
    por_dia = max(0, _segundos(horario_fim) - (8 * 3600 + 3300)) / velocidade + 120
    horas = len(dias) * por_dia / 3600
    plano = (f"{len(dias)} pregão(ões): {', '.join(datas)}\n"
             f"Ativos: {', '.join(sorted(set(p.ativos.values())))} | {velocidade:g}x | "
             f"cerca de {f'{horas:.1f} h' if horas >= 1 else f'{horas * 60:.0f} min'} | "
             + ", ".join(f"experimento '{e}'" for e in exps.values()))
    if so_planejar:
        return f"{texto}\n\n📋 Plano (não iniciado)\n{plano}"
    unico = set(p.ativos.values())
    try:
        for e in exps.values():
            _pasta_experimento(e)
        job = iniciar(datas, nome, velocidade, horario_fim, True,
                      estrategias=nomes_estr, aceitar_aviso=aceitar_aviso,
                      ativo_replay=unico.pop() if len(unico) == 1
                      else raiz_do_contrato(next(iter(unico))),
                      experimentos=exps if len(exps) > 1 else None)
    except RuntimeError as e:
        return f"❌ {e}"
    return (f"{texto}\n\n🚀 Teste iniciado (job {job.id})\n{plano}\n"
            f"Acompanhe com job_status('{job.id}', esperar=50). Deixe o Profit aberto, sem usar "
            "o Replay, e o Windows desbloqueado.")


def _nome_livre(nome: str) -> str:
    """Nome de experimento sem operações: repetir o teste no mesmo somaria os dias duas vezes."""
    usados = {e["nome"] for e in repo().listar_experimentos() if e["total_ops"]}
    livre, n = nome, 2
    while livre in usados:
        livre, n = f"{nome}_{n}", n + 1
    return livre


# ── Fase 3b — Automação de Estratégias ────────────────────────

@mcp.tool()
def profit_estrategias() -> str:
    """Lista as estratégias da Automação de Estratégias e suas instâncias.

    Abre a janela (menu Estratégias → Automação de Estratégias → Todas
    Automações) se precisar: abrir o menu usa um clique real do mouse.
    Mostra ativo, período, se é do Replay ([R]), se a conta é do Simulador e o
    status das instâncias já expandidas na tela. Conta/titular nunca aparecem.
    """
    from .profit.automacao import listar_automacoes
    try:
        lista = listar_automacoes()
    except RuntimeError as e:
        return f"❌ {e}"
    linhas = [f"🤖 {len(lista)} estratégias na Automação:"]
    for a in lista:
        n = f" ({a.total_instancias} instância(s))" if a.total_instancias else ""
        linhas.append(f"  • {a.nome}{n}")
        for i in a.instancias:
            linhas.append(f"      {i.status:<10} {i.ativo:<12} {i.periodo:<8} "
                          f"{'Replay' if i.replay else 'tempo real'}, "
                          f"{'Simulador' if i.conta_simulador else 'conta NÃO simulador'}")
    linhas.append("Instâncias aparecem ao iniciar/pausar (a linha é expandida).")
    return "\n".join(linhas)


@mcp.tool()
def profit_estrategia_iniciar(nome: str, ativo: str = "", aceitar_aviso: bool = False) -> str:
    """Inicia a instância do Replay ([R]...) de uma estratégia da Automação.

    Só instâncias no ativo do Replay e em conta do Simulador (ícone S).
    A instância precisa existir no Profit (criar a automação é passo humano).
    Se o Profit avisar sobre o código da estratégia ("contextos posicionais...
    Deseja prosseguir?"), responde Não e devolve o aviso; para seguir mesmo
    assim, chame de novo com aceitar_aviso=True (decisão do usuário).
    EXIGE modo Replay ou Simulador confirmado.

    Args:
        nome: Nome da estratégia como aparece na lista (ex.: iv_market_maker_v3).
        ativo: Ativo da instância, se houver mais de uma no Replay (ex.: WINZ26).
        aceitar_aviso: Responder Sim ao aviso de código da estratégia.
    """
    from .profit.automacao import iniciar_estrategia
    if recusa := _sem_job():
        return recusa
    try:
        r = iniciar_estrategia(nome, ativo, aceitar_aviso)
    except RuntimeError as e:
        return f"❌ {e}"
    if r.aviso_recusado:
        return (f"⚠️ '{nome}' NÃO iniciada: o Profit avisou e respondi Não.\n"
                f"Aviso: {r.aviso_recusado}\n"
                "Para iniciar mesmo assim: aceitar_aviso=True (decisão do usuário).")
    return f"▶️ {nome} {r.ativo} {r.periodo}: {r.status}"


@mcp.tool()
def profit_estrategia_pausar(nome: str, ativo: str = "") -> str:
    """Pausa a instância do Replay de uma estratégia (não zera posição).

    EXIGE modo Replay ou Simulador confirmado.

    Args:
        nome: Nome da estratégia.
        ativo: Ativo da instância, se houver mais de uma no Replay.
    """
    from .profit.automacao import pausar_estrategia
    if recusa := _sem_job():
        return recusa
    try:
        r = pausar_estrategia(nome, ativo)
    except RuntimeError as e:
        return f"❌ {e}"
    return f"⏸️ {nome} {r.ativo} {r.periodo}: {r.status}"


@mcp.tool()
def profit_replay_dia_iniciar(data: str, experimento: str, velocidade: float = 10,
                              horario_fim: str = "18:30:00", exportar: bool = True,
                              estrategia: str = "", ativo_estrategia: str = "",
                              aceitar_aviso: bool = False) -> str:
    """Roda um dia inteiro de Replay em segundo plano e devolve um job_id.

    Antes: painel de Replay aberto sem dados. O job define a data, requisita,
    inicia a estratégia (se `estrategia` for dada: instância [R] da Automação),
    dá play na velocidade pedida, acompanha o relógio até o horário de fim
    (o replay não para sozinho no fim do pregão), pausa o replay, pausa a
    estratégia e, se exportar=True, exporta o Relatório de Performance da tela
    e importa no experimento. Qualquer diálogo inesperado para o job sem
    clicar nada. Em 10x um pregão leva ~1 h. Acompanhe com job_status.
    EXIGE modo Replay ou Simulador confirmado.

    Args:
        data: Dia do replay, dd/mm/aaaa.
        experimento: Experimento que recebe as operações.
        velocidade: Multiplicador (máx. 10).
        horario_fim: Para ao chegar neste horário do replay (HH:MM:SS).
        exportar: Exportar e importar o relatório no fim.
        estrategia: Estratégia da Automação a iniciar (vazio = já posta à mão).
        ativo_estrategia: Ativo da instância, se houver mais de uma no Replay.
        aceitar_aviso: Responder Sim ao aviso de código da estratégia.
    """
    import re as _re

    from .jobs.replay_dia import iniciar
    from .profit.estado import exigir_modo_seguro

    if not _re.fullmatch(r"\d{2}:\d{2}:\d{2}", horario_fim):
        return "❌ horario_fim no formato HH:MM:SS"
    if not 0 < velocidade <= 10:
        return "❌ velocidade entre 0 e 10"
    try:
        pasta = _pasta_experimento(experimento)
        exigir_modo_seguro()
        job = iniciar([data], experimento, velocidade, horario_fim, exportar,
                      estrategias=_lista(estrategia), ativo_estrategia=ativo_estrategia,
                      aceitar_aviso=aceitar_aviso)
    except RuntimeError as e:
        return f"❌ {e}"
    extra = f" com {estrategia}" if estrategia else ""
    return f"🚀 Job {job.id} iniciado: replay de {data} a {velocidade}x{extra} → '{experimento}'"


def _lista(texto: str) -> List[str]:
    return [t.strip() for t in texto.split(",") if t.strip()]


@mcp.tool()
def profit_replay_lote_iniciar(datas: str, experimento: str, estrategias: str = "",
                               velocidade: float = 10, horario_fim: str = "18:30:00",
                               exportar: bool = True, ativo_estrategia: str = "",
                               aceitar_aviso: bool = False, ativo_replay: str = "") -> str:
    """Roda vários dias de Replay em sequência (um job) e devolve o job_id.

    Para cada dia: finaliza o anterior, define a data, requisita, liga as
    estratégias da Automação (instâncias [R] em conta Simulador), dá play,
    para no horário de fim, pausa replay e estratégias, exporta o Relatório de
    Performance e importa no experimento só as operações daquela data.
    Em 10x cada pregão leva ~1 h. Acompanhe com job_status.
    EXIGE modo Replay ou Simulador confirmado; painel de Replay sem dados.

    Args:
        datas: Dias separados por vírgula, dd/mm/aaaa (ex.: "08/12/2026,09/12/2026").
        experimento: Experimento que recebe as operações de todos os dias.
        estrategias: Estratégias da Automação separadas por vírgula (vazio = nenhuma).
        velocidade: Multiplicador (máx. 10).
        horario_fim: Horário do replay em que cada dia termina (HH:MM:SS).
        exportar: Exportar e importar o relatório ao fim de cada dia.
        ativo_estrategia: Ativo das instâncias, se houver mais de uma no Replay.
        aceitar_aviso: Responder Sim ao aviso de código das estratégias.
        ativo_replay: Ativo do painel de Replay em cada dia. WIN, WDO, IND ou DOL = contrato
            negociado na data (12/12/2025 → WINZ25 ou WDOF26); as estratégias usam a
            instância [R] desse contrato. Vazio = não troca.
    """
    import re as _re

    from .jobs.replay_dia import iniciar
    from .profit.estado import exigir_modo_seguro

    dias = _lista(datas)
    if not dias or not all(_re.fullmatch(r"\d{2}/\d{2}/\d{4}", d) for d in dias):
        return "❌ datas no formato dd/mm/aaaa separadas por vírgula"
    if not _re.fullmatch(r"\d{2}:\d{2}:\d{2}", horario_fim):
        return "❌ horario_fim no formato HH:MM:SS"
    if not 0 < velocidade <= 10:
        return "❌ velocidade entre 0 e 10"
    try:
        pasta = _pasta_experimento(experimento)
        exigir_modo_seguro()
        job = iniciar(dias, experimento, velocidade, horario_fim, exportar,
                      estrategias=_lista(estrategias), ativo_estrategia=ativo_estrategia,
                      aceitar_aviso=aceitar_aviso, ativo_replay=ativo_replay)
    except RuntimeError as e:
        return f"❌ {e}"
    return (f"🚀 Job {job.id} iniciado: {len(dias)} dia(s) a {velocidade}x"
            f"{' com ' + estrategias if estrategias else ''} → '{experimento}'")


@mcp.tool()
async def job_status(job_id: str = "", esperar: int = 0) -> str:
    """Andamento de um teste: horário do replay, previsão de término e resultado por dia.

    Quando termina, já traz o resumo do resultado e o id do experimento.

    Args:
        job_id: Id do job. Vazio = o mais recente.
        esperar: Segundos para aguardar uma novidade antes de responder (até 50). Use 50 para
            acompanhar sem repetir chamadas.
    """
    import asyncio
    import time as _time

    from .jobs.replay_dia import ATIVOS, obter, ultimo
    j = obter(job_id) if job_id else ultimo()
    if not j:
        return f"❌ Job {job_id} não encontrado" if job_id else "Nenhum teste rodado ainda"
    limite = _time.monotonic() + min(max(esperar, 0), 50)
    antes = len(j.eventos)
    while j.status in ATIVOS and len(j.eventos) == antes and _time.monotonic() < limite:
        await asyncio.sleep(1)
        j = obter(j.id) or j
    return _texto_job(j)


def _previsao(j) -> Optional[str]:
    """Tempo real que falta, pelo relógio do replay."""
    from .jobs.replay_dia import _segundos
    dia = lambda de: max(0, _segundos(j.horario_fim) - de) / j.velocidade
    pendentes = sum(d.status == "pendente" for d in j.dias)
    if j.horario and j.status == "rodando":
        atual = dia(_segundos(j.horario))
    else:  # o dia ainda não deu play (se nenhum começou, já está entre os pendentes)
        atual = dia(8 * 3600 + 3300) if any(d.status == "rodando" for d in j.dias) else 0
    minutos = (atual + pendentes * (dia(8 * 3600 + 3300) + 60)) / 60
    return f"cerca de {minutos / 60:.1f} h" if minutos >= 90 else f"cerca de {minutos:.0f} min"


def _resumo_experimento(nome: str) -> List[str]:
    r = repo()
    exp = next((e for e in r.listar_experimentos() if e["nome"] == nome), None)
    dados = r.dados_metricas(exp["id"]) if exp else []
    if not dados:
        return ["  Resultado: nenhuma operação no período"]
    m = mod_metricas.calcular(dados)
    return [f"  Resultado: R$ {mod_analise.reais(Decimal(m['resultado_liquido']))} em "
            f"{m['total_operacoes']} operações e {m['total_dias']} dia(s), acerto "
            f"{m['taxa_acerto_%']}%, drawdown R$ {mod_analise.reais(Decimal(m['max_drawdown_R$']))}",
            f"  Próximo passo: analisar({exp['id']}) | gerar_relatorio_excel({exp['id']})"]


def _texto_job(j) -> str:
    from .jobs.replay_dia import ATIVOS
    linhas = [f"Job {j.id}: {j.status}" + (" com alerta" if j.alertas else ""),
              f"  Replay {j.data} a {j.velocidade}x → '{j.experimento}'",
              f"  Horário do replay: {j.horario or '-'} ({j.progresso_replay or '-'})"]
    linhas += [f"  ⚠️ ATENÇÃO, avise o usuário: {a}" for a in j.alertas]
    if j.estrategias:
        linhas.append(f"  Estratégias: {', '.join(j.estrategias)}")
    if len(j.dias) > 1:
        linhas.append("  Dias:")
        for d in j.dias:
            extra = f" — {d.motivo_fim}" if d.motivo_fim else ""
            arq = f" — {Path(d.arquivo).name}" if d.arquivo else ""
            linhas.append(f"    {d.data}: {d.status}{extra}{arq}")
            if d.importacao:
                linhas.append("      " + d.importacao.splitlines()[0])
    for rotulo, valor in (("Fim", j.motivo_fim), ("Erro", j.erro), ("Arquivo", j.arquivo),
                          ("Importação", j.resultado_importacao)):
        if valor:
            linhas.append(f"  {rotulo}: {valor}")
    if j.status in ATIVOS:
        linhas.append(f"  Falta: {_previsao(j)}")
    elif any(d.importacao for d in j.dias):
        linhas += _resumo_experimento(j.experimento)
    linhas.append("  Últimos eventos:")
    linhas += [f"    {e}" for e in j.eventos[-8:]]
    return "\n".join(linhas)


@mcp.tool()
def job_cancelar(job_id: str) -> str:
    """Pede para o teste parar: ele pausa o replay e a estratégia e encerra sem exportar o dia."""
    from .jobs.replay_dia import cancelar
    return (f"🛑 Cancelamento pedido para {job_id}: confira com job_status" if cancelar(job_id)
            else f"❌ Job {job_id} não está rodando")


def main():
    log.info("Profit Pro MCP v%s iniciando (stdio)...", __version__)
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
