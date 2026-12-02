# Jarvis KPI Bot (`Bot-IA-Telegram`)

Assistente executivo conversacional no Telegram para consulta em linguagem natural, auditoria de qualidade de dados e visualização gráfica de indicadores corporativos.

---

## 1. Arquitetura Integrada

```text
Usuário Telegram
   │  (Auth opcional por User ID + Rate-Limit + Comandos /start, /help, /reset, /meu_id)
   ▼
jarvis_bot/telegram_bot.py
   │
   ▼
jarvis_bot/agent.py  ──► Memória curta deslizante por chat_id (TTL + /reset)
   │  1. Roteamento estruturado Pydantic (RoteamentoConsulta)
   │  2. Consulta via Cliente MCP (STDIO / In-Process)
   ▼
jarvis_bot/mcp_server.py (MCPServer / FastMCP)
   │
   ├──► jarvis_bot/sql_guard.py   (SQLGlot: SELECT único, allowlist de tabelas, LIMIT automático)
   ├──► jarvis_bot/db.py          (PostgreSQL Read-Only ou SQLite mode=ro + fallback seguro de metadados)
   └──► jarvis_bot/quality.py     (Higienização por coluna, mojibake, moeda PT-BR, períodos e logs)
   │
   ▼
jarvis_bot/agent.py
   │  3. Síntese executiva Pydantic (RespostaAgente + Guardrails PEND-01 / PEND-02 / Anti-Injection)
   │  4. Renderização prévia de gráfico (barra, linha, pizza)
   ▼
sandbox_ambiente/executor_sandbox.py
   │  (Subprocesso Python -E com env limpo sem segredos, allowlist AST e auto-limpeza do PNG)
   ▼
Entrega no Telegram (Texto paginado <= 4.000 chars + Gráfico PNG)
```

---

## 2. Estrutura do Repositório

```text
Bot-IA-Telegram/
├── .env.example                       # Modelo seguro de variáveis de ambiente
├── .gitignore                         # Proteção contra versionamento de .env, *.db e charts/
├── docker-compose.yml                 # PostgreSQL 16 com criação automática de role READ ONLY
├── docker/init_readonly.sh            # Script de provisionamento do usuário jarvis_readonly
├── pyproject.toml / requirements.txt  # Dependências declaradas e empacotamento Python
├── kpi_bot.py                         # Entrypoint principal do bot no Telegram
├── popular_postgres.py                # Script de criação e população das tabelas no PostgreSQL
├── criar_sandbox.py                   # Script de criação do banco SQLite local (modo offline/dev)
├── servidor_mcp_banco.py              # Entrypoint do Servidor MCP (STDIO)
├── qualidade_dados.py                 # Wrapper compatível da camada de qualidade de dados
├── jarvis_bot/                        # Pacote modular principal
│   ├── config.py                      # Configurações tipadas e logging estruturado
│   ├── quality.py                     # Validação e sanitização defensiva orientada por coluna
│   ├── sql_guard.py                   # Parser SQLGlot, allowlist e proteção contra SQLi/catálogos
│   ├── db.py                          # Repositório híbrido PostgreSQL RO / SQLite RO
│   ├── seed.py                        # Carga unificada (modos clean e dirty)
│   ├── mcp_server.py                  # Servidor MCP oficial (compatível com mcp v1 e v2)
│   ├── mcp_client.py                  # Cliente MCP integrado ao Agente
│   ├── schemas.py                     # Contratos Pydantic 2.0 estritos
│   ├── charts.py                      # Renderizador isolado de gráficos com limpeza automática
│   ├── agent.py                       # Orquestração IA, guardrails e memória por chat_id
│   └── telegram_bot.py                # Interface Telegram, controle de acesso e rate-limit
├── sandbox_ambiente/                  # Sandbox Python blindada (AST allowlist + env limpo)
├── evals/                             # Suíte comparativa de LLM Evals (DeepEval, Ragas, Promptfoo)
├── tests/                             # Testes unitários e de integração ponta a ponta
├── ferramentas/                       # Script automatizado de Pré-Verificação Offline (CT-001..037)
├── scripts/                           # Scripts utilitários e demonstrações (ex.: demo_mcp.py)
└── docs/                              # Caderno de Testes, Relatório de Evals e PDFs de arquitetura
```

---

## 3. Passo a Passo Completo para Recriar o Ambiente

### Pré-requisitos
- **Python 3.10 ou superior** (testado em Python 3.12 / 3.13)
- **Git**
- **Docker Desktop** (com `docker compose`) **ou** **PostgreSQL 16** instalado localmente
- **Conta na OpenAI** com chave de API (`OPENAI_API_KEY`)
- **Bot criado no Telegram** via `@BotFather` (`TELEGRAM_TOKEN`)

---

### Passo 1 — Clonar o Repositório

```bash
git clone https://github.com/LucasAlexandreVasconcellos/Bot-IA-Telegram.git
cd Bot-IA-Telegram
```

---

### Passo 2 — Criar o Ambiente Virtual Python e Instalar as Dependências

**Windows (PowerShell):**
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
```
> Caso o PowerShell bloqueie a ativação do script, execute antes na sessão atual:
> `Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope Process`

**Linux / macOS (Bash/Zsh):**
```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt
```

*(Opcional)* Para instalar também os pacotes pesados de avaliação online (`deepeval` e `ragas`):
```bash
pip install -e ".[evals]"
```

---

### Passo 3 — Configurar o Arquivo `.env` com as Chaves de API

Copie o modelo `.env.example` para `.env`:

**Windows (PowerShell):**
```powershell
Copy-Item .env.example .env
```

**Linux / macOS:**
```bash
cp .env.example .env
```

Abra o arquivo `.env` e preencha suas credenciais. Veja o exemplo completo configurado para **PostgreSQL**:

```dotenv
# ==============================================================================
# 1. Credenciais de API (Obrigatórias)
# ==============================================================================
# Token gerado no Telegram falando com o @BotFather (/newbot)
TELEGRAM_TOKEN=123456789:ABCdefGHIjklMNOpqrsTUVwxyz

# Chave gerada em https://platform.openai.com/api-keys
OPENAI_API_KEY=sk-proj-sua_chave_openai_aqui

# Modelo OpenAI e timeout de rede (segundos)
OPENAI_MODEL=gpt-4o-mini
OPENAI_TIMEOUT_SECONDS=20

# ==============================================================================
# 2. Configuração do PostgreSQL (Homologação / Produção)
# ==============================================================================
# URL usada pelo Bot e pelo Servidor MCP (usuário SOMENTE LEITURA: jarvis_readonly)
DATABASE_URL=postgresql://jarvis_readonly:troque_esta_senha_ro@localhost:5432/corporativo_db

# URL usada apenas pelo script popular_postgres.py para criar/popular tabelas (usuário ADMIN)
DATABASE_ADMIN_URL=postgresql://jarvis_admin:troque_esta_senha@localhost:5432/corporativo_db

# Variáveis lidas pelo docker-compose.yml ao criar o container PostgreSQL
POSTGRES_DB=corporativo_db
POSTGRES_ADMIN_USER=jarvis_admin
POSTGRES_ADMIN_PASSWORD=troque_esta_senha
POSTGRES_READONLY_USER=jarvis_readonly
POSTGRES_READONLY_PASSWORD=troque_esta_senha_ro

# ==============================================================================
# 3. Protocolo MCP, Controle de Acesso e Memória
# ==============================================================================
# true = consultas passam pelo Servidor MCP oficial via STDIO
USE_MCP=true

# IDs numéricos do Telegram autorizados (separados por vírgula). Vazio = modo aberto em dev.
TELEGRAM_ALLOWED_USER_IDS=
RATE_LIMIT_PER_MINUTE=12

# Memória conversacional curta por chat_id
CHAT_HISTORY_MAX_TURNS=5
CHAT_HISTORY_TTL_SECONDS=1800
```

> **Atenção:** As senhas em `DATABASE_ADMIN_URL` / `DATABASE_URL` devem coincidir com `POSTGRES_ADMIN_PASSWORD` / `POSTGRES_READONLY_PASSWORD`. O arquivo `.env` está protegido no `.gitignore` e **nunca** deve ser enviado ao Git.

---

### Passo 4 — Subir e Configurar o PostgreSQL 16

#### Opção A — Via Docker Compose (Recomendado)
O `docker-compose.yml` já sobe o **PostgreSQL 16** e executa automaticamente `docker/init_readonly.sh`, criando o banco `corporativo_db` e o usuário `jarvis_readonly` com permissão restrita a `SELECT`:

```bash
docker compose up -d
docker compose ps
```
Aguarde o status ficar `healthy` (alguns segundos).

#### Opção B — PostgreSQL 16 Instalado Localmente (Sem Docker)
Se preferir usar um PostgreSQL já instalado na máquina, conecte-se como superusuário (`psql -U postgres`) e crie o banco e os usuários correspondentes ao seu `.env`:

```sql
CREATE USER jarvis_admin WITH PASSWORD 'troque_esta_senha';
CREATE USER jarvis_readonly WITH PASSWORD 'troque_esta_senha_ro';
CREATE DATABASE corporativo_db OWNER jarvis_admin;

\c corporativo_db
GRANT CONNECT ON DATABASE corporativo_db TO jarvis_readonly;
GRANT USAGE ON SCHEMA public TO jarvis_readonly;
ALTER DEFAULT PRIVILEGES FOR ROLE jarvis_admin IN SCHEMA public
    GRANT SELECT ON TABLES TO jarvis_readonly;
```

*(Alternativa rápida sem PostgreSQL)*: para rodar localmente usando apenas **SQLite**, deixe `DATABASE_URL=` vazio no `.env` e execute `python criar_sandbox.py`.

---

### Passo 5 — Popular o Banco de Dados (`popular_postgres.py`)

Com o ambiente virtual `.venv` ativado e o PostgreSQL em execução, rode:

```bash
python popular_postgres.py
```

O script cria as tabelas canônicas (`indicadores_empresa` e `vendas_lojas`), insere os dados corporativos + casos de borda e garante a permissão `SELECT` ao usuário `jarvis_readonly`.

- **Para popular apenas os dados limpos de referência (sem casos de borda):**
  ```bash
  python -m jarvis_bot.seed --target postgres --mode clean
  ```
- **Para popular incluindo casos de borda (mojibake, negativos, datas corrompidas):**
  ```bash
  python -m jarvis_bot.seed --target postgres --mode dirty
  ```

---

### Passo 6 — Executar o Bot no Telegram (`kpi_bot.py`)

Com o `.env` configurado e o banco populado, inicie o bot:

```bash
python kpi_bot.py
```

Você verá nos logs a confirmação de inicialização:
```text
Jarvis KPI Bot Online! (MCP=True | Postgres=True)
```

#### Roteiro Rápido de Teste no Telegram
Abra seu bot no Telegram e envie:
1. `/start` — Verifica boas-vindas e lista de comandos.
2. `/meu_id` — Exibe seu ID numérico (útil para preencher `TELEGRAM_ALLOWED_USER_IDS` no `.env`).
3. *"Qual o faturamento líquido do Financeiro em Agosto/2026?"* — Deve retornar **R$ 12,4 milhões** e variação **+9,7%**, terminando com `"senhor"`.
4. *"Faça um gráfico de linha do faturamento semanal de agosto de 2026"* — Deve gerar e enviar o PNG com as **4 semanas** (`2,8`, `3,1`, `3,5`, `3,0`).
5. *"Qual foi o lucro líquido de Setembro/2026?"* — Deve informar ausência de dados sem inventar valores nem gerar gráfico.
6. *"Faça um gráfico de barras da média de vendas por loja da linha Casual em 2026"* e em seguida *"E da linha Esportivo?"* — Valida agregação SQL e memória conversacional (use `/reset` para limpar).

---

## 4. Executar Componentes Isoladamente

### Servidor MCP (STDIO) e Demonstração Cliente-Servidor
```bash
python servidor_mcp_banco.py
# Em outro terminal (ou para testar a comunicação ponta a ponta):
python scripts/demo_mcp.py
```

### Demonstração da Sandbox Blindada
```bash
python sandbox_ambiente/testar_sandbox.py
```

---

## 5. Testes Automatizados, Pré-Verificação Offline e LLM Evals

```bash
# 1. Suíte completa de testes unitários e integrados (58 testes)
pytest -v

# Alternativa apenas com unittest padrão:
python -m unittest discover -s tests -v
python -m unittest test_qualidade_dados.py -v

# 2. Pré-Verificação Offline do Caderno de Testes (CT-001 a CT-037)
python ferramentas/pre_verificacao_offline.py

# 3. Benchmark comparativo de LLM Evals (DeepEval, Ragas e Promptfoo)
python -m evals.comparar_ferramentas
```

---

## 6. Solução de Problemas Comuns (Troubleshooting)

| Sintoma | Causa Provável | Como Resolver |
|---|---|---|
| `Variáveis obrigatórias ausentes no ambiente/.env: TELEGRAM_TOKEN` | `.env` não foi criado ou `TELEGRAM_TOKEN`/`OPENAI_API_KEY` está vazio. | Copie `.env.example` para `.env` e preencha ambas as chaves. |
| `connection refused` na porta `5432` ao rodar `popular_postgres.py` | Container PostgreSQL ainda não subiu ou serviço local está parado. | Rode `docker compose up -d` e verifique `docker compose ps` (`healthy`). |
| `password authentication failed` no PostgreSQL | Senhas em `DATABASE_URL`/`DATABASE_ADMIN_URL` divergem de `POSTGRES_*` no volume já criado. | Alinhe as senhas no `.env` ou recrie o volume limpo com `docker compose down -v && docker compose up -d`. |
| Erro de execução de script no PowerShell ao ativar `.venv` | Política de execução do Windows bloqueando `Activate.ps1`. | Execute `Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope Process` e ative novamente. |

---

## 7. Nota de Segurança sobre Histórico Git

Caso chaves antigas tenham sido registradas em commits históricos anteriores à refatoração:
1. **Revogue imediatamente** o `TELEGRAM_TOKEN` antigo no `@BotFather` e a `OPENAI_API_KEY` antiga no painel da OpenAI.
2. Para expurgar definitivamente o arquivo `.env` de commits antigos do repositório remoto (reescrevendo SHAs em coordenação com a equipe):
```bash
pip install git-filter-repo
git filter-repo --path .env --invert-paths
git push origin --force --all
```

## Análise estatística descritiva (Seaborn)

No Telegram, solicite: “Gere uma análise estatística descritiva das vendas de 2026, com histograma e boxplot”. O agente consulta os dados autorizados e sanitizados pelo fluxo MCP existente e calcula o resumo em Python. O painel é renderizado na sandbox e removido após envio. A análise descreve os registros retornados, não necessariamente toda a população; consultas truncadas são sinalizadas no texto. Outliers IQR são mantidos. Os métodos probabilísticos existentes permanecem independentes.

Teste offline do módulo: `python -m unittest tests.test_analise_descritiva -v`.

### Previsões e cenários — demonstração local

- `projecao` usa Monte Carlo (5.000 simulações) sobre uma série positiva, cronológica e consecutiva, com no mínimo três registros. A janela é de 1 a 6 períodos **após o último registro consultado**, e não necessariamente após a data atual. P10–P90 é uma faixa simulada, não um intervalo de confiança da média nem uma garantia. Não misture meses, semanas, anos, lojas ou métricas.
- `cenarios` usa média ± desvio padrão amostral e pesos heurísticos (não probabilidades calibradas). O intervalo de confiança da média continua sendo calculado por bootstrap. Análises descritivas e os demais métodos permanecem disponíveis.
- O banco de referência já inclui quatro semanas em `Ago/2026`. O agente aceita o filtro semanal por `Agosto/2026` e `Ago/2026`.
- Para ampliar os dados **sem sobrescrever o banco original**, execute `python -m jarvis_bot.massa_demonstracao`. A base `sandbox_jarvis_demo.db` contém 12 métricas sintéticas anuais e mensais de 2016 a 2026 (inclusive o ano completo hipotético), quatro semanas sintéticas de agosto e as demais métricas/vendas de referência. Os números financeiros seguem a convenção de milhões de reais do projeto; não representam uma empresa real. `--dirty` inclui casos de borda exclusivamente para teste de qualidade. Para repetir a criação, escolha outro nome `--sqlite-path sandbox_jarvis_demo_2.db`; arquivos existentes nunca são sobrescritos.
- No `.env`, defina `DATABASE_URL=sqlite:///sandbox_jarvis_demo.db` e `USE_MCP=true`; reinicie o bot. O nome identifica a base sintética e as respostas corporativas recebem um aviso. Volte para `DATABASE_URL=` para usar a base local anterior. Esta extensão de massa sintética é SQLite; a integração PostgreSQL existente não foi alterada.
- Teste: `OPENAI_API_KEY="" python -m pytest -q`. Testes específicos: `python -m pytest -q tests/test_previsao_cenarios_demo.py`.
- Exemplos: "Utilizando o histórico semanal de faturamento de agosto de 2026, faça uma projeção para duas semanas pelo método Monte Carlo, com gráfico"; "Com o histórico mensal do Faturamento Líquido de janeiro a agosto de 2026, projete os dois meses seguintes" (base sintética); "Calcule os cenários pessimista, base e otimista do Faturamento Líquido mensal de 2025" (base sintética).
- Não envie `.env`, bancos `.db`, gráficos, logs, caches ou `evals/resultados_comparacao.json` regenerado pelos testes no commit da implementação.
