<p align="center">
  <img src="docs/banner.svg" alt="ProfitPro MCP: peça ao Claude, ele roda o pregão no Replay e traz o resultado" width="100%">
</p>

<p align="center">
  <a href="https://github.com/RyanGomesTrade/ProfitPro-MCP/actions/workflows/testes.yml"><img src="https://github.com/RyanGomesTrade/ProfitPro-MCP/actions/workflows/testes.yml/badge.svg" alt="Situação dos testes"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/licen%C3%A7a-MIT-f2b84b?style=flat-square&labelColor=141a24" alt="Licença MIT"></a>
  <img src="https://img.shields.io/badge/python-3.12%2B-4f86c6?style=flat-square&labelColor=141a24" alt="Python 3.12 ou mais novo">
  <img src="https://img.shields.io/badge/windows-10-4f86c6?style=flat-square&labelColor=141a24" alt="Windows 10">
  <img src="https://img.shields.io/badge/profit%20pro-5.0.4.44-4f86c6?style=flat-square&labelColor=141a24" alt="Testado no Profit Pro 5.0.4.44">
  <img src="https://img.shields.io/badge/MCP-31%20ferramentas-f2b84b?style=flat-square&labelColor=141a24" alt="31 ferramentas MCP">
</p>

<p align="center">
  <a href="#-instalação">Instalação</a> ·
  <a href="#-primeiro-teste">Primeiro teste</a> ·
  <a href="#-ferramentas">Ferramentas</a> ·
  <a href="#-segurança">Segurança</a> ·
  <a href="#-próximos-passos">Próximos passos</a>
</p>

Testar um robô no Replay do Profit é repetitivo: escolher a data, carregar, ligar a
automação, dar play, esperar, exportar o relatório e começar tudo de novo no dia seguinte.

O **ProfitPro MCP** faz essa parte. É um servidor [MCP](https://modelcontextprotocol.io) que
roda no seu PC e deixa o Claude operar o **Replay** do Profit Pro por você:

> **Você:** Rode a minha estratégia no replay de 08/12 a 10/12 e gere o Excel.
>
> **Claude:** *confere se está tudo pronto, abre as janelas, roda os três pregões em conta
> Simulador, importa o relatório de cada um e mostra onde a estratégia ganha e onde perde.*

> [!IMPORTANT]
> Só funciona em **Replay e Simulador**. O servidor não envia ordens e recusa agir se a conta
> da boleta não for de simulação.

## ✨ O que ele faz

| | |
|---|---|
| 🧭 **Um pedido basta** | O servidor ensina o fluxo ao Claude, conecta sozinho, escolhe pregões e contrato e só chama você para o que é seu |
| 🩺 **Diagnóstico** | Confere versão, tela, OCR, conta, estratégia e relatório antes de começar e diz exatamente o que falta |
| 🔌 **Continua sem a conversa** | O teste roda num processo próprio: dá para fechar o Claude e perguntar o resultado depois |
| 📅 **Vários pregões em sequência** | Você passa as datas e ele roda uma a uma, até 10x, importando o resultado de cada dia |
| 🤖 **Liga e pausa a automação** | Inicia a instância `[R]` da estratégia antes do play e pausa no fim do dia |
| 📊 **Métricas e Excel** | Taxa de acerto, payoff, fator de lucro, drawdown, sequências e curva de capital |
| 🔬 **Raio-X da estratégia** | Resultado por horário, dia, lado, quantidade e duração, peso dos piores dias e efeito dos custos |
| 🕰️ **Contrato certo em cada data** | Mini índice e mini dólar: em 12/12/2025 usa WINZ25 ou WDOF26, inclusive em anos anteriores |
| 🔍 **Várias estratégias juntas** | Roda mais de uma no mesmo replay e exporta cada carteira no seu experimento |
| 🧩 **Automações de Replay** | Copia a automação `[R]` que você já tem para o ativo de cada data, na mesma conta e com os mesmos parâmetros |
| 🛑 **Para quando estranha** | Caixa desconhecida, posição herdada ou relatório em outra conta interrompem o lote |

## ⚙️ Como funciona

```mermaid
flowchart LR
    V([Você]) -->|pede| C[Claude]
    C <-->|MCP| S[ProfitPro MCP]
    S --> T{Simulador<br/>ou Replay?}
    T -->|não| X[Recusa]
    T -->|sim| J[Teste em<br/>processo próprio]
    J --> P[Profit Pro<br/>Replay + Automação]
    P -->|CSV de cada dia| B[(SQLite local)]
    B --> R[Métricas e Excel]
```

O Profit não tem uma API para controlar o Replay. Por isso o servidor usa a própria interface
do programa: mensagens do Windows para os botões e o OCR do sistema para ler o que só existe
desenhado na tela.

## 🚀 Instalação

**Você precisa de:**

- Windows com o idioma em português (o OCR usa o idioma do sistema)
- Python 3.12 ou mais novo (testado no 3.14)
- Profit Pro aberto e logado, com acesso ao Replay
- [Claude Code](https://claude.com/claude-code) ou outro cliente MCP

```powershell
git clone https://github.com/RyanGomesTrade/ProfitPro-MCP.git
cd ProfitPro-MCP
python -m pip install -e .
claude mcp add profit-mcp -- python -X utf8 -m profit_mcp
```

<details>
<summary>Configurar pelo <code>.mcp.json</code></summary>

```json
{
  "mcpServers": {
    "profit-mcp": {
      "type": "stdio",
      "command": "python",
      "args": ["-X", "utf8", "-m", "profit_mcp"]
    }
  }
}
```

</details>

## 🎬 Primeiro teste

1. No Profit, crie a automação da sua estratégia no ativo do Replay, como `[R]WINZ26`, em
   conta **Simulador**.
2. No **Relatório de Performance**, escolha a carteira com o nome da estratégia. Na boleta, deixe
   o Simulador selecionado.
3. Peça ao Claude:

```text
Está tudo pronto para testar a minha_estrategia no Profit?
```
```text
Teste a minha_estrategia no último pregão e me diga onde ela ganha e onde perde.
```
```text
Teste a estrategia_a e a estrategia_b juntas em dezembro de 2023 e de 2024.
```
```text
Analise o experimento 1: onde a estratégia perde mais?
```

Um pregão inteiro leva cerca de **1 hora** em 10x. Deixe o Profit aberto e o Windows
desbloqueado; o servidor impede o PC de dormir durante o teste. Pode fechar o Claude: para parar
antes, peça *"cancele o teste"*. Os relatórios ficam em `experimentos/`, só no seu computador.

Os comandos vão direto para o Profit, sem usar seu mouse. A exceção é abrir a janela de Automação
quando ela está fechada. Só não mexa no Replay nem na Automação durante o teste.

## 🧰 Ferramentas

<details open>
<summary><b>Teste num pedido só</b> (4)</summary>

| Ferramenta | O que faz |
|---|---|
| `testar_estrategia` | Confere tudo e testa a estratégia do começo ao fim |
| `profit_diagnostico` | Diz se está pronto, o que falta e quem resolve |
| `job_status` | Acompanha, com previsão de término, e resume o resultado |
| `job_cancelar` | Para o teste com segurança |

</details>

<details>
<summary><b>Replay passo a passo</b> (3)</summary>

| Ferramenta | O que faz |
|---|---|
| `profit_replay_lote_iniciar` | Roda vários pregões em sequência |
| `profit_replay_dia_iniciar` | Roda um pregão do começo ao fim |
| `profit_relatorio_exportar` | Exporta e importa o Relatório de Performance aberto |

</details>

<details>
<summary><b>Estratégias</b> (3)</summary>

| Ferramenta | O que faz |
|---|---|
| `profit_estrategias` | Lista estratégias, instâncias e status |
| `profit_estrategia_iniciar` | Liga a instância `[R]` em conta Simulador |
| `profit_estrategia_pausar` | Pausa a instância, sem zerar posição |

</details>

<details>
<summary><b>Controle manual do Replay</b> (9)</summary>

| Ferramenta | O que faz |
|---|---|
| `profit_replay` | Abre ou fecha o painel e mostra o estado |
| `profit_replay_data` | Escolhe a data |
| `profit_replay_requisitar` | Carrega os dados |
| `profit_replay_play` / `profit_replay_pausar` | Play e pausa |
| `profit_replay_velocidade` | Ajusta a velocidade, até 10x |
| `profit_replay_parar` | Pausa mantendo os dados |
| `profit_replay_finalizar` | Encerra o replay carregado |
| `profit_replay_mapear` | Lista os controles do painel (diagnóstico) |

</details>

<details>
<summary><b>Análise</b> (7)</summary>

| Ferramenta | O que faz |
|---|---|
| `importar_relatorio` | Importa CSV de operações ou candles |
| `listar_experimentos` | Lista os experimentos |
| `operacoes` | Lista as operações |
| `metricas` | Calcula as métricas; com o capital inicial, também o drawdown em % |
| `analisar` | Mostra onde a estratégia ganha e perde, com custo por contrato opcional |
| `comparar` | Compara experimentos |
| `gerar_relatorio_excel` | Gera a planilha com operações, métricas, análise e curva de capital |

</details>

<details>
<summary><b>Observação</b> (5)</summary>

| Ferramenta | O que faz |
|---|---|
| `profit_conectar` | Conecta a uma instância do Profit |
| `profit_estado` | Mostra modo, ativo e timeframe |
| `profit_janelas` | Lista as janelas abertas |
| `profit_screenshot` | Captura a tela com a conta tapada |
| `profit_cotacao` | Lê cotação por DDE, se estiver ativo no Profit |

</details>

## 🔒 Segurança

- **Conta de simulação obrigatória.** Ações de Replay e de estratégia exigem Simulador ou
  Replay na boleta. Se a leitura falhar e nada mais indicar Replay, ele recusa.
- **Botões proibidos.** Comprar, Vender, Zerar, Inverter, Cancelar e Enviar não são clicados.
- **Dados no seu PC.** O servidor não faz chamadas externas. O que as ferramentas respondem vai
  para o Claude, como em qualquer servidor MCP.
- **Número da conta protegido.** Conta e titular saem dos relatórios e são tapados nos
  screenshots. Como a leitura é por OCR, confira a imagem antes de compartilhar.

**Recomendado:** limite o uso às suas contas de simulação. Com a conta selecionada na boleta,
rode:

```powershell
python -X utf8 -m profit_mcp.profit.contas cadastrar meu-simulador
```

O número não é gravado, só uma impressão com sal em `profit_mcp/config/local.json`. No mesmo
arquivo, `pastas_bloqueadas` recusa uma instalação inteira do Profit, como a de uma mesa
proprietária ([exemplo](profit_mcp/config/local.exemplo.json)).

## ⚠️ Limites conhecidos

- Testado só no Profit Pro **5.0.4.44**, em Windows 10, tela 1920x1080, com a escala do Windows
  em 100% e 125%. Outras escalas devem funcionar, mas não foram testadas. Outras versões do
  Profit podem precisar de ajuste.
- A troca automática de contrato conhece **WIN, WDO, IND e DOL**. Contrato já vencido não
  recebe a série de candles do servidor, então o teste usa a série contínua (WINFUT...).
  Para outros ativos, o teste usa sempre o mesmo.
- Criar a primeira automação `[R]` da estratégia e zerar posição continuam com você. O
  diagnóstico avisa quando falta algo disso.
- Resultado em Replay não garante resultado em conta real.

## 🧭 Próximos passos

- [ ] Contratos de outros futuros
- [ ] Testar no Windows 11 e em outras versões do Profit

Ideias e problemas são bem-vindos nas
[issues](https://github.com/RyanGomesTrade/ProfitPro-MCP/issues). Antes de anexar uma imagem ou
CSV, confira se não aparece nada da sua conta.

## 🧪 Desenvolvimento

```powershell
python -X utf8 tests/test_seguranca.py   # não precisa do Profit
python -X utf8 tests/test_autonomia.py   # não precisa do Profit
python -X utf8 tests/test_fase1.py       # não precisa do Profit
python -X utf8 tests/test_fase2.py       # Profit aberto
python -X utf8 tests/test_fase3.py       # Profit aberto
```

Os três que não precisam do Profit rodam no GitHub a cada mudança e em cada pull request. Se
você mexer em algo que controla o Profit, rode também as Fases 2 e 3 no seu PC.

As regras do projeto e os detalhes da interface do Profit estão no [CLAUDE.md](CLAUDE.md).

## 📄 Licença e aviso

Código sob licença [MIT](LICENSE). Projeto independente, sem vínculo com a Nelogica nem com a
Anthropic; Profit e Claude são marcas de seus donos. Não é recomendação de investimento. Confira
os termos de uso do Profit antes de automatizar e use por sua conta e risco.
