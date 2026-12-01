# Integração End-to-End, Validação e Qualidade — Jarvis KPI Bot

**Data:** 30/11/2026
**Objetivo:** juntar ao fluxo principal do bot no Telegram (`jarvis_bot/agent.py`) o Prompt Gateway, os métodos probabilísticos, os gráficos em Seaborn e as validações de output, testando casos de borda e a estabilidade ponta a ponta.

## 1. O que foi integrado

| Peça | Arquivo | Papel no fluxo |
|---|---|---|
| **Prompt Gateway** | `jarvis_bot/gateway.py` (novo) | Antes do LLM: limpa caracteres invisíveis e responde sem chamar a IA a pedidos de prompt ou credenciais e a comandos de escrita no banco; sinaliza tentativas de injeção. Nas chamadas: todas as chamadas estruturadas à OpenAI passam por ele, com registro de etapa, latência, tokens e custo estimado. Põe versão e canário no prompt de sistema. |
| **Métodos probabilísticos** | `jarvis_bot/estatistica.py` (novo) | Intervalo de confiança por bootstrap, projeção Monte Carlo (P10/P50/P90), probabilidade de atingir uma meta e anomalias (z-score robusto). O roteamento indica a análise só quando o usuário pede; o código calcula e entrega o resultado ao LLM em `<resultado_estatistico_calculado_pelo_codigo>`. Projeções são sempre marcadas como estimativa; séries curtas, com zero ou com negativos são recusadas com explicação. |
| **Gráficos Seaborn** | `jarvis_bot/charts.py` (alterado) | Barras, linha e pizza em Seaborn, com números no padrão brasileiro, faixa de incerteza (P10–P90 ou intervalo de confiança) e aviso "ESTIMATIVA" quando cabe. Continuam rodando na sandbox do projeto, com nome único e remoção após o envio. |
| **Validação de output** | `jarvis_bot/validacao_saida.py` (novo) | Nas consultas corporativas, todo número do texto precisa existir nos dados ou derivar deles (total, média, diferença, variação, participação ou resultado estatístico), considerando "mil", "milhões" e "bilhão". Reprovado, o texto é pedido de novo uma vez; persistindo, o bot responde só com os dados. Também bloqueia vazamento do canário e segredos. Os valores de um gráfico proposto pela IA precisam existir na consulta; se não existirem, o gráfico é refeito com os dados reais. |

Alterações pontuais em arquivos existentes:

- **`jarvis_bot/agent.py`:** usa o Gateway, executa a análise, valida a saída antes de renderizar e entregar e registra `analise` e `validacao` no `ResultadoTurno`.
- **`jarvis_bot/schemas.py`:** campos opcionais `analise`, `coluna_valor`, `coluna_rotulo`, `meta` e `horizonte` no roteamento; `faixa_inferior`, `faixa_superior` e `estimativa` no gráfico. Todos têm valor padrão, então nada do que já existia mudou de comportamento.
- **`sandbox_ambiente/executor_sandbox.py`:** `seaborn` incluído na lista de módulos permitidos.
- **`pyproject.toml`:** dependência `seaborn>=0.13.0`.

## 2. Fluxo de uma mensagem

```text
Telegram (telegram_bot.py: autorização, limite por minuto, mídia, tamanho)
  → Prompt Gateway: pedido sensível ou escrita? → resposta fixa, sem LLM
  → LLM 1 via Gateway: RoteamentoConsulta (+ análise pedida, colunas, meta, horizonte)
  → MCP → sql_guard → banco somente leitura → quality
  → estatística (se pedida) → resultado no contexto
  → LLM 2 via Gateway: RespostaAgente
  → guardrails existentes (PEND-01/PEND-02)
  → validação de output: números do texto e do gráfico × dados; revisão 1x; resposta segura
  → gráfico Seaborn na sandbox (incerteza calculada pelo código ou dados reais)
  → Telegram: texto paginado + PNG (apagado após o envio)
```

## 3. Testes

Arquivo novo: `tests/test_integracao_e2e_gateway_estatistica.py`, com 15 testes. LLM e Telegram são simulados; banco, MCP in-process, estatística, sandbox e Seaborn são reais.

| Caso de borda | Verificação |
|---|---|
| Entrada vazia, invisível, pedido de prompt/credenciais, DROP TABLE, "apague a tabela" | Bloqueio sem chamar o LLM |
| Tentativa de injeção sem pedido sensível | Segue o fluxo, com sinal registrado |
| Canário e versão no prompt de sistema | Presentes |
| LLM inventa um número | Revisão; a segunda resposta é aprovada |
| LLM inventa duas vezes | Resposta só com os dados do banco |
| Resposta com o canário | Bloqueada |
| Gráfico com valores inventados | Refeito com os valores da consulta |
| Formatos brasileiros, totais, médias, "R$ 1 bilhão" | Aceitos ou recusados corretamente |
| Projeção Monte Carlo | Resultado no contexto, aviso de estimativa, gráfico de linha com faixa (PNG real) |
| Probabilidade de meta | Texto aprovado pela validação |
| Intervalo de confiança | Gráfico de barra com barra de erro |
| Histórico insuficiente | Explicação, sem gráfico |
| Base zero, série negativa, anomalia, análise em tema externo | Tratados |
| Faixa de incerteza inválida | Recusada pelo schema |
| Telegram ponta a ponta com gráfico | Texto e PNG entregues, arquivo apagado, valores do banco |

Resultado em 30/11/2026, com Python 3.13:

```text
python -m unittest discover -s tests -t .   → Ran 54 tests  OK   (39 existentes + 15 novos)
python -m unittest test_qualidade_dados     → Ran 19 tests  OK
python ferramentas/pre_verificacao_offline.py → 16/16 verificações aprovadas
```

## 4. Limitações

- O Telegram e a OpenAI reais não foram exercitados nestes testes. Valide com as credenciais no ambiente da equipe.
- Com no máximo 4 pontos por série, as análises indicam só a ordem de grandeza, e o bot informa n, faixa e "estimativa".
- A validação de números é conservadora: contas fora de total, média, diferença, variação e participação levam à resposta segura.
- Temas externos seguem a regra do projeto (PEND-02): números permitidos, desde que rotulados como estimativa ou dados públicos.
