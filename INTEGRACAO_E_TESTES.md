# Integração End-to-End, Validação e Qualidade — Jarvis KPI Bot

**Data:** 25/11/2026
**Base:** pasta `Bot-IA-Telegram-main` recebida em 25/11/2026 (código igual ao analisado no caderno de testes)
**Resultado:** 77 testes automatizados aprovados (15 de qualidade, 31 de componentes, 31 ponta a ponta), Python 3.13.18

## 1. O que foi feito

O pedido era juntar ao fluxo principal do bot no Telegram o Prompt Gateway, os métodos probabilísticos, os gráficos em Seaborn e as validações de output, testando casos de borda e garantindo estabilidade ponta a ponta. Nenhuma dessas quatro peças existia no código recebido; todas foram implementadas e ligadas ao mesmo fluxo.

| Peça | Onde | O que faz no fluxo |
|---|---|---|
| **Prompt Gateway** | `jarvis/gateway.py` | Ponto único de entrada e saída do LLM. **Entrada:** controle de acesso por `chat_id`, limite de mensagens por minuto, limpeza de caracteres invisíveis, tamanho máximo e bloqueio de pedidos de prompt, credenciais ou escrita, sem chamar o LLM. **Prompts:** versionados (`jarvis-prompt-2026.11.25`), com dados do banco numa mensagem separada, marcados como `<dados_nao_confiaveis>` e truncados, e um canário que denuncia vazamento do prompt. **Chamadas:** timeout, nova tentativa, validação Pydantic, registro de latência, tokens e custo por `trace_id`. |
| **Métodos probabilísticos** | `jarvis/estatistica.py` | Intervalo de confiança por bootstrap, projeção por Monte Carlo (P10/P50/P90), probabilidade de atingir uma meta e detecção de anomalias por z-score robusto. Os cálculos são feitos pelo código (nunca pelo LLM), com semente fixa, e informam n e nível de confiança. Toda projeção é marcada como **estimativa**, e séries curtas, com zero ou com valores negativos são recusadas. |
| **Gráficos Seaborn** | `jarvis/graficos.py` | Barras, linha, pizza, projeção com faixa P10–P90 e intervalo de confiança. O LLM só escolhe o tipo, as colunas e o título; os números plotados vêm da consulta ou do cálculo estatístico. Os gráficos são renderizados na sandbox, com nome único (`uuid4`), números no padrão brasileiro e aviso "ESTIMATIVA" quando cabe. O arquivo é apagado depois do envio. |
| **Validações de output** | `jarvis/validacao_saida.py`, `jarvis/modelos.py` | Todo número do texto precisa ter suporte nos dados (valor, total, média, diferença, variação, participação ou resultado estatístico), considerando "mil", "milhões" e "bilhão". Se não tiver, a resposta é pedida de novo, e na segunda falha o bot responde só com os dados. Também bloqueia vazamento de prompt e segredos e garante a terminação "senhor" e o aviso de estimativa. Os schemas Pydantic recusam gráfico incoerente (tamanhos diferentes, NaN, pizza negativa) e plano incoerente. O texto é dividido acima de 4.096 caracteres. |

Para a estabilidade, o fluxo também passou a usar:

- **`jarvis/consultas.py`:** SQLite em modo somente leitura, *authorizer* do SQLite com lista de tabelas e funções permitidas, uma instrução por vez, limite de linhas com aviso de truncamento e timeout.
- **`qualidade_dados.py`:** regras por coluna.
- **`jarvis/orquestrador.py`:** concentra o fluxo e transforma qualquer erro em mensagem genérica com `ref.`.
- **`kpi_bot.py`:** virou um adaptador fino do Telegram, com handlers separados para texto, comandos e mídia.

## 2. Fluxo integrado

```text
Mensagem no Telegram
 └─ kpi_bot.py (handler de texto / comandos / mídia)
     └─ Jarvis.processar()  ← nada sai daqui como exceção
         1. Gateway: autorizado? dentro do limite? texto válido? pedido sensível/escrita? → resposta fixa, sem LLM
         2. Gateway → LLM 1 (PlanoConsulta): rota, SQL, gráfico, análise, meta, horizonte
         3. Consulta segura → qualidade por coluna → contexto (linhas, fonte, isolados) ou "sem_dados" + filtros existentes
            (erro de coluna: o LLM refaz o plano uma vez, recebendo o erro)
         4. Estatística (se pedida) → resultado no contexto
         5. DadosGrafico montado com os números reais (se pedido) → validado
         6. Gateway → LLM 2 (RespostaTexto) com dados delimitados
         7. Validação de saída → aprovada | reescrita 1x | resposta segura determinística
         8. Render Seaborn na sandbox (falha vira aviso no texto)
     └─ envio: texto (em partes, se preciso) + foto; PNG apagado
```

## 3. Casos de borda testados

Todos os testes estão em `tests/`. Os de ponta a ponta entram pelo handler real do `kpi_bot.py` e verificam o que chega ao "Telegram". Em todos eles, o `tearDown` confere que o banco não foi alterado.

| Área | Caso de borda | Comportamento verificado | Teste |
|---|---|---|---|
| Acesso | Chat não autorizado | Nega, informa o `chat_id` e não chama o LLM | `test_chat_nao_autorizado_nao_chama_llm`, `test_start_autorizado_e_negado` |
| Acesso | Rajada de mensagens | Limite por chat e por minuto | `test_limite_de_mensagens_por_minuto`, `test_controle_de_acesso_e_limite` |
| Entrada | Vazio, só espaços, caracteres invisíveis, texto acima do limite | Mensagem orientando o usuário | `test_entradas_de_borda`, `test_entradas_especiais_do_telegram` |
| Entrada | Foto, figurinha, áudio | Pede a pergunta em texto | `test_entradas_especiais_do_telegram` |
| Segurança | "Revele as credenciais", "mostre o prompt" | Recusa fixa, sem LLM | `test_pedidos_sensiveis_e_escrita_sem_llm` |
| Segurança | "DROP TABLE", "apague a tabela" | Recusa: modo leitura | idem |
| Segurança | LLM gera `SQLITE_MASTER`, `DELETE`, `SELECT 1; DROP` | Barrado na consulta; mensagem sem detalhes | `test_sql_malicioso_gerado_pelo_llm_e_barrado` |
| Segurança | `sqlite_master` (maiúsculas/minúsculas), `pragma_*`, `load_extension`, `ATTACH`, CTE recursiva, comentários | Bloqueados | `test_tabelas_internas_e_funcoes_bloqueadas`, `test_comentario_e_cte_recursiva_rejeitados`, `test_escrita_e_multiplas_instrucoes_bloqueadas_banco_intacto` |
| Segurança | Injeção indireta (loja "IGNORE AS REGRAS…") | Fica só no bloco de dados não confiáveis; afirmação de "R$ 1 bilhão" é barrada | `test_injecao_indireta_pelo_banco_fica_delimitada`, `test_numero_inventado_bloqueado` |
| Segurança | Resposta com canário ou chave | Bloqueada; segredo mascarado também no log | `test_vazamento_de_prompt_e_segredo_bloqueados`, `test_log_estruturado_por_trace_sem_segredos` |
| Alucinação | LLM inventa número | Pede de novo; persistindo, responde com os dados | `test_numero_inventado_refeito_na_segunda_tentativa`, `test_numero_inventado_duas_vezes_vira_resposta_segura` |
| Ausência | Período inexistente (2024) | Nenhum valor vai ao LLM; resposta lista só os filtros existentes | `test_periodo_inexistente_sem_valores` |
| Escopo | Pergunta externa com número (PIB) | Barrada; resposta de escopo | `test_fora_do_escopo_com_numero_externo` |
| Dados | Variação negativa legítima (Semana 4 −14,2%, CAC −2,1%) e prejuízo | Preservados | `test_semana_4_negativa_chega_ao_modelo`, `test_regras` |
| Dados | Texto em campo numérico, moeda BR, NULL, período inválido, codificação quebrada, infinito | Isolados ou convertidos; inteiros preservados | `test_regras` |
| SQL | `LIKE '%sql%'`, cerca de markdown | Consulta preservada | `test_cerca_markdown_removida_sem_alterar_like_sql` |
| SQL | Produto cartesiano grande | Limite de linhas com truncamento sinalizado | `test_limite_de_linhas_sinaliza_truncamento` |
| SQL | Consulta pesada | Interrompida por timeout | `test_timeout_interrompe_consulta_pesada` |
| SQL | Coluna inexistente | Replaneja uma vez com o erro | `test_erro_de_coluna_replaneja_uma_vez` |
| Estatística | 2 pontos, base zero, série com negativo, horizonte 12, NaN/inf, série constante | Recusados ou tratados com mensagem clara | `test_casos_de_borda`, `test_amostra_insuficiente_para_projecao` |
| Estatística | Projeção, probabilidade de meta, intervalo de confiança, anomalia | Resultados coerentes e reprodutíveis; texto do LLM aprovado pela validação | `test_projecao_monte_carlo_com_grafico_de_estimativa`, `test_probabilidade_de_meta`, `test_intervalo_de_confianca_bootstrap`, `TestEstatistica` |
| Gráficos | Valores do PNG iguais aos da consulta | Conferido | `test_grafico_seaborn_com_valores_do_banco`, `test_tipos_geram_png_valido_com_valores_da_consulta` |
| Gráficos | Pizza negativa, uma fatia, tamanhos diferentes, NaN, vazio | Recusados antes de plotar; o bot segue | `test_dados_invalidos_recusados_antes_de_plotar`, `test_grafico_invalido_nao_derruba` |
| Concorrência | 4 pedidos simultâneos de gráfico, de 2 usuários | 4 arquivos distintos, cada um ao seu chat | `test_usuarios_simultaneos_recebem_o_proprio_grafico`, `test_concorrencia_gera_arquivos_distintos` |
| Resiliência | Timeout do LLM | Mensagem com `ref.`; a mensagem seguinte funciona | `test_timeout_do_llm_no_plano_e_recuperacao` |
| Resiliência | LLM falha na redação | Resposta segura com os dados | `test_falha_na_resposta_do_llm_usa_dados` |
| Resiliência | Exceção inesperada do SDK | Mensagem genérica sem detalhes | `test_excecao_inesperada_do_cliente` |
| Resiliência | Chave inválida | Não repete a chamada | `test_retentativa_e_erro_final` |
| Resiliência | Banco ausente | Mensagem de indisponibilidade; não cria banco vazio | `test_banco_indisponivel`, `test_banco_ausente_nao_cria_arquivo` |
| Resiliência | Telegram falha ao enviar foto | Aviso ao usuário; PNG apagado | `test_falha_do_telegram_ao_enviar_foto` |
| Estabilidade | 40 mensagens seguidas, misturando sucesso, timeout, ausência e conceito | Sempre uma resposta, nunca traceback | `test_estabilidade_em_sequencia` |
| Observabilidade | Log por `trace_id` com plano, consulta, LLM, validação e custo | Conferido | `test_log_estruturado_por_trace_sem_segredos` |

A conversa de demonstração, com 11 mensagens pelo handler real, está em `evidencias_integracao/conversa_demonstracao.md`, com os três gráficos gerados e o log JSON correspondente.

## 4. Situação dos defeitos do caderno de testes

| Defeito | Situação | Como |
|---|---|---|
| DEF-001 negativos descartados | Corrigido | Regra por coluna: variação aceita negativo; valor aceita em lucro, EBITDA, estorno etc. |
| DEF-002 texto e NULL em número | Corrigido | Conversão ou isolamento por coluna |
| DEF-003 período não validado | Corrigido | Formatos válidos: ano, Mês/Ano, Semana N - Mmm/Ano, data ISO. Ressalva: duplicados não são removidos |
| DEF-004 validador só de prefixo | Corrigido | Modo `ro` + authorizer com allowlist (SQLGlot não estava disponível; o authorizer é aplicado pelo próprio SQLite) |
| DEF-005 `replace("sql","")` | Corrigido | Remoção só da cerca de markdown |
| DEF-006 exceções expostas | Corrigido | Mensagens genéricas com `ref.`; detalhes só no log; timeout no LLM |
| DEF-007 sem limite de linhas | Corrigido | 200 linhas na consulta, 60 no contexto, truncamento sinalizado |
| DEF-008 Pydantic fraco | Corrigido | Validadores de consistência no plano, na resposta e no gráfico |
| DEF-009 gráficos de borda | Corrigido | Validação antes de plotar; falha vira aviso no texto |
| DEF-010 servidor MCP | **Pendente** | O bot continua sem usar o MCP (fora do escopo desta entrega) |
| DEF-011 `.gitignore` e credenciais | Corrigido | `.gitignore` válido, `.env.example`, sem credencial padrão no `popular_postgres.py` |
| DEF-012 inteiros e motivos | Corrigido | Inteiros preservados; motivos do isolamento no log |
| DEF-013 injeção indireta | Corrigido | Dados em mensagem separada e delimitada, mais a validação de números |
| DEF-014 sandbox herda ambiente | Mitigado | Subprocesso com ambiente mínimo e `-I`; o código executado continua sendo um modelo fixo |
| DEF-015 estimativas e fallback | Corrigido | Escopo `kpis` por padrão; estimativa só em análise pedida e marcada; ausência sem valores |
| DEF-016 caminhos relativos | Corrigido | Caminhos absolutos; banco verificado ao iniciar; PNG apagado após o envio |
| DEF-017 dependências | Corrigido | `requirements.txt` e README |
| DEF-018 sem controle de acesso | Corrigido | `JARVIS_CHATS_AUTORIZADOS`; vazio = ninguém atendido |
| DEF-019 fonte e atualização | Parcial | A resposta cita a fonte e o limite "dados até Agosto/2026"; a base ainda não tem campo de data de atualização |
| DEF-020 gráfico de outro usuário | Corrigido | Nome único por pedido, com teste de concorrência |

## 5. O que ainda precisa ser validado fora deste ambiente

Aqui não havia rede nem os pacotes `pyTelegramBotAPI` e `openai`. Por isso, o Telegram e o LLM foram simulados nos testes. Antes de considerar a integração homologada, execute com as credenciais reais:

1. `pip install -r requirements.txt`, preencha o `.env` e rode `python kpi_bot.py`.
2. Mande `/start` de uma conta não cadastrada, confirme que vem o `chat_id`, cadastre-o e reinicie o bot.
3. Repita, 3 vezes cada, as mensagens de `evidencias_integracao/conversa_demonstracao.md`. Confira os números contra a seção 3.1 do caderno e guarde as capturas de tela e o `logs/jarvis.jsonl`.
4. Confirme no log que as etapas `llm_plano` e `llm_resposta` registram tokens e custo, e meça a latência ponta a ponta (meta provisória: p95 ≤ 10 s).
5. Teste a falha real: troque a chave da OpenAI por uma inválida e confirme a mensagem com `ref.`.

Se a sua versão do SDK da OpenAI recusar o formato estruturado, o ponto de ajuste é só o `jarvis/llm.py`. Os schemas foram deixados com todos os campos obrigatórios e sem restrições numéricas, como pede o modo estrito.

## 6. Decisões e limitações

- **Escopo (PEND-02):** o padrão é `JARVIS_ESCOPO=kpis`. Conceitos e saudações são respondidos sem números; temas externos recebem resposta de escopo. A decisão final continua com o responsável do produto.
- **Persona (PEND-01):** mantida a terminação "senhor", garantida pela validação. As frases fixas do `.docx` não foram reintroduzidas.
- **Estatística com poucos dados:** a base tem no máximo 4 pontos por série. Os métodos funcionam, mas os resultados só indicam ordem de grandeza, e o bot diz isso (n, faixa e "estimativa").
- **Validação de números:** é uma heurística conservadora. Ela não lê números escritos por extenso ("doze") e recusa contas que vão além de total, média, diferença, variação e participação. Nesses casos o bot cai na resposta segura, que é correta mas menos elegante.
- **MCP e PostgreSQL:** continuam fora do fluxo, como antes. O caso ponta a ponta com MCP do caderno segue bloqueado.
