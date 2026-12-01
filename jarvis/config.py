"""Configuração central do Jarvis, lida de variáveis de ambiente.

Nenhum segredo tem valor padrão. Caminhos são resolvidos a partir da pasta do
projeto, para o bot funcionar de qualquer diretório de trabalho.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

RAIZ_PROJETO = Path(__file__).resolve().parent.parent


def _lista_ids(valor: str | None) -> frozenset[int]:
    if not valor:
        return frozenset()
    ids = set()
    for parte in valor.replace(";", ",").split(","):
        parte = parte.strip()
        if parte.lstrip("-").isdigit():
            ids.add(int(parte))
    return frozenset(ids)


def _int(nome: str, padrao: int) -> int:
    try:
        return int(os.getenv(nome, padrao))
    except ValueError:
        return padrao


def _float(nome: str, padrao: float) -> float:
    try:
        return float(os.getenv(nome, padrao))
    except ValueError:
        return padrao


@dataclass(frozen=True)
class Config:
    telegram_token: str | None = None
    openai_api_key: str | None = None
    modelo: str = "gpt-4o-mini"
    # Lista de chats/usuários autorizados. Vazia = ninguém é atendido (seguro por padrão).
    chats_autorizados: frozenset[int] = field(default_factory=frozenset)
    caminho_banco: Path = RAIZ_PROJETO / "sandbox_jarvis.db"
    pasta_logs: Path = RAIZ_PROJETO / "logs"
    # Limites operacionais
    max_caracteres_pergunta: int = 1000
    max_linhas_consulta: int = 200
    max_linhas_contexto: int = 60
    timeout_sql_s: float = 5.0
    timeout_llm_s: float = 30.0
    timeout_grafico_s: int = 20
    tentativas_llm: int = 2
    mensagens_por_minuto: int = 8
    # Escopo (PEND-02): "kpis" = só indicadores da empresa e conceitos; "geral" = também conhecimento geral
    escopo: str = "kpis"
    # Métodos probabilísticos
    simulacoes_monte_carlo: int = 5000
    reamostras_bootstrap: int = 5000
    semente_aleatoria: int = 2026
    # Custo estimado (US$ por 1 milhão de tokens) — ajuste conforme a tabela vigente do fornecedor
    preco_entrada_por_milhao: float = 0.15
    preco_saida_por_milhao: float = 0.60
    versao_prompt: str = "jarvis-prompt-2026.11.25"

    @classmethod
    def do_ambiente(cls) -> "Config":
        return cls(
            telegram_token=os.getenv("TELEGRAM_TOKEN"),
            openai_api_key=os.getenv("OPENAI_API_KEY"),
            modelo=os.getenv("JARVIS_MODELO", "gpt-4o-mini"),
            chats_autorizados=_lista_ids(os.getenv("JARVIS_CHATS_AUTORIZADOS")),
            caminho_banco=Path(os.getenv("JARVIS_BANCO", str(RAIZ_PROJETO / "sandbox_jarvis.db"))).resolve(),
            pasta_logs=Path(os.getenv("JARVIS_LOGS", str(RAIZ_PROJETO / "logs"))).resolve(),
            max_caracteres_pergunta=_int("JARVIS_MAX_CARACTERES", 1000),
            max_linhas_consulta=_int("JARVIS_MAX_LINHAS", 200),
            max_linhas_contexto=_int("JARVIS_MAX_LINHAS_CONTEXTO", 60),
            timeout_sql_s=_float("JARVIS_TIMEOUT_SQL", 5.0),
            timeout_llm_s=_float("JARVIS_TIMEOUT_LLM", 30.0),
            timeout_grafico_s=_int("JARVIS_TIMEOUT_GRAFICO", 20),
            tentativas_llm=_int("JARVIS_TENTATIVAS_LLM", 2),
            mensagens_por_minuto=_int("JARVIS_MENSAGENS_POR_MINUTO", 8),
            escopo=os.getenv("JARVIS_ESCOPO", "kpis").strip().lower(),
            simulacoes_monte_carlo=_int("JARVIS_SIMULACOES", 5000),
            reamostras_bootstrap=_int("JARVIS_REAMOSTRAS", 5000),
            semente_aleatoria=_int("JARVIS_SEMENTE", 2026),
            preco_entrada_por_milhao=_float("JARVIS_PRECO_ENTRADA", 0.15),
            preco_saida_por_milhao=_float("JARVIS_PRECO_SAIDA", 0.60),
        )
