# Profit Pro MCP

Servidor MCP local que conecta o Claude ao Profit Pro (Nelogica) para backtest e replay.
**NUNCA opera em conta real ou prop firm — apenas Replay e Simulador.**

## Python

Testado no Python 3.14 (Windows). O caminho do interpretador de cada máquina fica em
`CLAUDE.local.md`, fora do git.

Para rodar o servidor: `python -X utf8 -m profit_mcp`

## Regras de segurança (invioláveis)

1. Toda ação que clica/digita/ativa exige confirmar Replay ou Simulador na janela-alvo
2. Instância fixa por PID/título — nunca trocar sozinho
3. Contas permitidas em config — fora da lista: recusa
4. NUNCA clicar Comprar, Vender, Zerar, Inverter, Cancelar, Enviar
5. Nada destrutivo — não apagar estratégia, export, config ou layout
6. Conta/Titular nunca voltam para o Claude, logs ou banco — só apelido
7. Sem chamadas de rede externas
8. Estado desconhecido → parar, screenshot, devolver o que viu

## Estrutura

- `profit_mcp/servidor.py` — servidor MCP (stdio), ferramentas listadas abaixo
- `profit_mcp/profit/automacao.py` — Automação de Estratégias (listar/iniciar/pausar)
- `profit_mcp/relatorios/` — leitores CSV, métricas e Excel
- `profit_mcp/banco/` — SQLite
- `profit_mcp/profit/` — conector, estado, captura, DDE, replay
- `profit_mcp/config/local.json` — contas permitidas e pastas bloqueadas (fora do git)
- `tests/` — testes Fase 1, 2 e 3 ; `test_seguranca.py` e `test_autonomia.py` rodam sem o Profit
- `.github/workflows/testes.yml` — roda no GitHub os testes que dispensam o Profit (3.12 e 3.14)
- `experimentos/` — banco, screenshots e exports Excel

## Uso autônomo

- `testar_estrategia` — ferramenta principal: confere tudo, abre janelas, escolhe pregões
  (`calendario.py`) e contrato, cria o experimento e roda. `so_planejar` não inicia
- `profit_diagnostico` — as mesmas checagens sem iniciar (`profit/diagnostico.py`); cada ❌ que
  depende do usuário sai com "Peça ao usuário: ..."
- `INSTRUCOES` em `servidor.py` vão para qualquer cliente MCP: mudou o fluxo, mude lá também
- `exigir_conexao` conecta sozinho na 1ª vez se só houver um Profit; se ele fechar, não troca
- `aceitar_aviso` e `descartar_replay` são decisões do usuário

## Ferramentas MCP (Fase 1 — Arquivos)

- `importar_relatorio` — importa CSV (operações ou candles)
- `listar_experimentos` — lista experimentos
- `operacoes` — lista operações de um experimento
- `metricas` — calcula métricas de trading (`capital` opcional: sem ele não há drawdown em %)
- `analisar` — onde ganha e perde: horário, dia, lado, quantidade, duração, concentração, custos
- `comparar` — compara dois ou mais experimentos
- `gerar_relatorio_excel` — gera Excel com operações, métricas, análise e curva de capital

## Ferramentas MCP (Fase 2 — Observação)

- `profit_conectar` — conecta a uma instância do Profit por PID ou título
- `profit_estado` — detecta modo (Replay/Sim/Real), ativo, timeframe, conta
- `profit_janelas` — lista janelas MDI (gráficos, automações, relatórios)
- `profit_screenshot` — captura screenshot da janela do Profit, com conta/titular tapados
- `profit_cotacao` — lê cotação via DDE (requer DDE ativo no Profit)

## Ferramentas MCP (Fase 3 — Controle Replay)

- `profit_replay` — abre/fecha painel de Replay e mostra estado
- `profit_replay_mapear` — mapeia controles do painel (debug)
- `profit_replay_requisitar` — carrega dados históricos (clica Requisitar e espera)
- `profit_replay_finalizar` — clica Finalizar e responde "Sim" em "Parar o replay atual?"
- `profit_replay_play` — inicia Replay (só clica se estiver pausado)
- `profit_replay_pausar` — pausa Replay (só clica se estiver executando)
- `profit_replay_parar` — o painel não tem stop: pausa mantendo os dados
- `profit_replay_data` — define data (↑/↓ no calendário) e confere por OCR; recusa datas futuras
- `profit_replay_velocidade` — `valor` (multiplicador alvo, máx. 10x) ou `passos` (±cliques em ⏩/⏪)
- `profit_relatorio_exportar` — exporta a aba aberta do Relatório de Performance para
  `experimentos/<exp>/`, tira as linhas Conta/Titular e importa no banco
- `profit_replay_dia_iniciar` — job: data → Requisitar → Play → acompanha o
  relógio até o fim → pausa → exporta/importa. Devolve `job_id` na hora
- `job_status` / `job_cancelar` — acompanham e param o job (estado em `experimentos/jobs/`).
  `job_status(esperar=50)` aguarda novidade; sem id, o mais recente

Estratégia que o job não conseguiu pausar (3 tentativas) vira `alertas` no job: o status sai
"com alerta" e o lote não passa para o dia seguinte. O contador de instâncias da linha-pai muda
quando há uma executando: não usar para saber se a linha está aberta (`_subir_linha` rola antes
de clicar na seta). Instância longe demais da linha-pai é de outra estratégia (`_seguidas`).

Escala do Windows (`profit/dpi.py`): o Profit é DPI "unaware" e desenha sempre em 100%. O
processo também fica "unaware" (fixado em `profit/__init__.py`, antes do pywinauto), e por isso
as medidas em px valem em qualquer escala. Retângulo do UI Automation e clique real são físicos:
usar `fisico()` e `clicar_real`, que só clica se o ponto cair no Profit e sobre o controle
esperado. Não usar `click_input`. Testado ao vivo em 125% (16/12/2026), menos ligar estratégia.

Janela MDI coberta por outra do Profit não é desenhada (captura preta): `_trazer` ativa antes
de ler. Cada ida ao menu Estratégias abre uma janela NOVA de Automação: só abrir se não houver.

Job = processo próprio (`jobs/trabalhador.py`), aberto fora do job object do cliente MCP (que
mata os filhos ao fechar): tenta breakaway e, se negado, pede ao Explorer. Comunicação só por
arquivo: `<id>.json` (estado), `<id>.cancelar` (pedido), `<id>.log`. Processo morto no meio vira
status "interrompido". Lá dentro o job roda numa thread: a principal já tem outro modo de COM.

## Ferramentas MCP (Automação de Estratégias)

- `profit_estrategias` — lista estratégias e instâncias (ativo, período, Replay?, Simulador?, status)
- `profit_estrategia_iniciar` — inicia a instância [R] (Replay) em conta Simulador; o aviso
  de código do Profit ("contextos posicionais... prosseguir?") é respondido Não e devolvido,
  salvo `aceitar_aviso=True` (decisão do usuário)
- `profit_estrategia_pausar` — pausa a instância [R] (não zera posição)
- `profit_replay_dia_iniciar(estrategia=...)` — o job inicia a estratégia antes do play e
  pausa no fim (também em erro/cancelamento)
- `profit_replay_lote_iniciar(datas, experimento, estrategias)` — vários dias em sequência
  num job: finaliza o dia anterior, data, Requisitar, liga as estratégias, play até o
  `horario_fim`, pausa tudo, exporta e importa só as operações da data do replay
  (`*_dia.csv`; o export bruto fica ao lado). `job_status` mostra o resultado por dia

Status da instância pela cor do botão: cinza Pausado, azul Executando, roxo Iniciando
(~10 s). Operações do Replay saem no relatório com a data do replay e ativo "[R] WINZ26".
Posição aberta no fim (Fechamento "-") não é importada: vira aviso. CSV do Profit é cp1252.

Janela: menu Estratégias → Automação de Estratégias → "Todas Automações" (TAutomationList,
TGridView desenhada à mão: lida por OCR com posição, `ocr.ler_palavras`). O menu da barra só
abre com clique real do mouse, às vezes no 2º clique; procurar o item só dentro do popup (a
barra inferior tem botão com o mesmo nome). Play, velocidade e ativo vão por
mensagem, sem mouse. A coluna Conta nunca sai do
OCR. Criar a automação no ativo do Replay ([R]WINZ26) é passo humano.

Enquanto um job roda, as ferramentas manuais de replay, estratégia e exportação recusam.

Modo (regra 1): conta da boleta lida por OCR local do Windows (`profit/ocr.ps1`);
só a classificação Simulador/Replay sai da função, nunca o texto da conta.
Conta classificada como "Outro" recusa sempre, mesmo com gráfico [R] aberto.
Contas permitidas (regra 3, `profit/contas.py`): com contas cadastradas, a da boleta tem de
ser uma delas; lista vazia = só a checagem de tipo. O cadastro é passo humano, no terminal
(`python -X utf8 -m profit_mcp.profit.contas cadastrar APELIDO`) — o Claude não roda isso.
Guarda só uma impressão com sal, nunca o número. `pastas_bloqueadas` recusa uma instalação
inteira (ex.: a da mesa). Instância = processo profitchart.exe, não só o título da janela.
Screenshot (regra 6, `profit/privacidade.py`): nunca gravar ou devolver `capturar_janela`
direto (imagem crua, uso interno); usar `screenshot_seguro`. O gráfico também escreve o
número da conta, o titular aparece no seletor do relatório, e uma passada de OCR não basta. Leva ~15 s; sem conseguir limpar, recusa.
Horário do replay: modelos dos dígitos do relógio (o OCR do Windows não lê o negrito).

Fim do dia: o replay não para sozinho — o relógio corre até 23:59 e vira a meia-noite
com status "Executando". Em algum ponto depois do pregão o Profit desabilita play/pausa
(só ⏪ fica ativo); daí em diante só Finalizar para. O job encerra no `horario_fim`
(padrão 18:30), quando o play é desabilitado ou quando o relógio volta; play/pausa
recusa botão desabilitado e confere o estado depois do clique. O relógio às vezes recua
alguns segundos (10:42:10 → 10:42:00): só recuo de mais de 1 h conta como virada.

Relatório × meia-noite real: o Relatório de Performance mostra só a sessão de replay
atual filtrada pela data REAL ("Hoje"). Um dia de replay que atravessa a meia-noite real
exporta vazio (e o filtro de ativos vira "0 Ativos"). O job espera a virada antes de
começar um dia que não caiba até 00:00. Lote: um dia com erro é marcado e o lote segue
(se modo seguro e sem caixa aberta); 3 erros seguidos param. Export vazio com resultado
na grade da automação = relatório em outra conta → o lote para (`LoteInterrompido`).
Carteira do relatório: cada automação tem uma carteira com o nome da estratégia, e o seletor
mostra "<carteira> - <titular>". `relatorio.carteira_do_relatorio` compara com as estratégias
conhecidas antes de começar (diagnóstico e início do job) e só devolve nome de estratégia; o
resto do texto do seletor é dado pessoal. Não reconhecida = aviso, e vale a checagem do fim.
Antes de ligar as estratégias de cada dia o job confere a Posição da instância [R]
(`tem_posicao`): posição herdada ("2 C", botão Zerar) também para o lote — zerar é passo
humano. Com posição aberta a linha é desenhada diferente (ativo cortado, status só "II") e o
OCR pode nem achar a instância [R]. "Não foi possível requisitar o replay" (caixa com OK)
aparece às vezes e é passageiro: `requisitar_insistindo` fecha e tenta 3 vezes.

Contrato vencido (17/12/2026): o Replay toca os negócios dele, mas a automação não liga
("os dados da série não foram recebidos do servidor"), até com o WINQ26. Com a série contínua
([R]WINFUT) liga em 2023 e 2024. `ativo_do_dia` usa <raiz>FUT para contrato vencido e o código
do contrato quando vigente.
Anos anteriores: o Replay só tem dados do contrato que era negociado na data (WINZ26 carrega
de jun/2026 em diante; 12/12/2025 precisa de WINZ25, 12/12/2024 de WINZ24 — testado).
`contrato_da_data(raiz, data)`: WIN/IND vencem na quarta mais próxima do dia 15 do mês par;
WDO/DOL têm contrato todo mês e o mês inteiro é do contrato do mês seguinte (conferido no
Replay: em 30/11/2026 WDOZ26 carrega, em 01/12 não carrega mais e vale o WDOF27),
e `definir_ativo` troca o ativo do painel (o clique abre a busca; as letras vão para o
TTransparentEdit com foco, não para o TAssetEdit).
`profit_replay_lote_iniciar(..., ativo_replay="WIN")` (ou WDO...) troca o contrato a cada dia e usa a
instância [R] desse contrato — criar a automação em [R]WINZ25, [R]WINZ24... é passo humano.
O calendário anda ~0,1 s por dia (limite 800 dias).

Automações de Replay e relatório (17/12/2026): no "⋯" da instância, "Duplicar com outro
ativo" abre a busca de ativos, onde o contrato CARREGADO no Replay aparece com bolsa "Replay"
(vencido só aparece assim): `criar_instancia_replay` carrega o contrato, duplica a instância [R]
existente (mesma conta e parâmetros) e confere. "Relatório de Performance" do mesmo menu abre um
relatório novo já na carteira da instância: o job exporta dele e fecha
(`abrir_relatorio_da_instancia`). Itens do menu só por UIA e pelo nome (o menu tem Zerar e
Excluir); clique por mensagem não aciona. O aviso "Não foi possível requisitar" é modal e
trava esse menu.

Várias estratégias num job (17/12/2026): cada uma tem carteira própria e as posições não se
misturam (15/12/2023: 14 e 1 operações, nenhuma em comum). No fim do dia o job abre o
relatório de cada instância e importa no experimento dela (`EstadoJob.experimentos`).
`testar_estrategia(estrategia="a, b")`. "Iniciando" na série contínua de anos atrás leva mais
de 60 s (`INICIO_MAXIMO`). O cancelamento é conferido também entre os dias.

Passos humanos: criar a primeira automação [R] da estratégia em conta Simulador (as dos outros
contratos o MCP copia com `criar_automacoes=True`). Os botões ↻T e ◔ à direita do ⏩
não foram identificados e não são usados.
