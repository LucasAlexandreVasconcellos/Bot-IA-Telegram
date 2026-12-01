"""Execução segura de consultas de leitura no SQLite.

Camadas de defesa (a validação na aplicação complementa as permissões do banco):
1. Limpeza só das cercas de markdown (sem apagar "sql" de dentro da consulta).
2. Uma única instrução, começando por SELECT ou WITH.
3. Conexão aberta em modo somente leitura (mode=ro).
4. Authorizer do SQLite: só leitura das tabelas permitidas; bloqueia sqlite_*,
   PRAGMA, ATTACH, escrita, CTE recursiva e funções fora da lista.
5. Limite de linhas (com sinalização de truncamento) e timeout por progress handler.
"""
from __future__ import annotations

import re
import sqlite3
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

TABELAS_PERMITIDAS = frozenset({"indicadores_empresa", "vendas_lojas"})
FUNCOES_PERMITIDAS = frozenset({
    "count", "sum", "avg", "min", "max", "total", "round", "abs", "lower", "upper",
    "coalesce", "ifnull", "nullif", "substr", "substring", "length", "trim", "ltrim", "rtrim",
    "replace", "instr", "group_concat", "date", "strftime", "cast", "printf", "like",
})

_CERCA = re.compile(r"^\s*```(?:sql|sqlite)?\s*\n?(.*?)\n?\s*```\s*$", re.IGNORECASE | re.DOTALL)


class ErroConsulta(Exception):
    """Erro com código público (mostrado ao usuário de forma genérica) e detalhe interno (só log)."""

    def __init__(self, codigo: str, detalhe_interno: str = ""):
        super().__init__(codigo)
        self.codigo = codigo
        self.detalhe_interno = detalhe_interno


@dataclass
class ResultadoConsulta:
    sql: str
    colunas: list[str]
    linhas: list[dict[str, Any]]
    truncado: bool
    duracao_s: float
    avisos: list[str] = field(default_factory=list)


def limpar_sql(sql: str) -> str:
    texto = (sql or "").strip()
    m = _CERCA.match(texto)
    if m:
        texto = m.group(1).strip()
    return texto.rstrip().rstrip(";").strip()


def validar_forma_sql(sql: str) -> str:
    texto = limpar_sql(sql)
    if not texto:
        raise ErroConsulta("sql_invalida", "consulta vazia")
    if ";" in texto:
        # ponto e vírgula só seria aceito dentro de literal; por simplicidade e segurança, rejeita
        raise ErroConsulta("sql_invalida", "múltiplas instruções ou ';' na consulta")
    if not re.match(r"(?is)^\s*(select|with)\b", texto):
        raise ErroConsulta("sql_invalida", "apenas SELECT/WITH são permitidos")
    if re.match(r"(?is)^\s*with\s+recursive\b", texto):
        raise ErroConsulta("sql_invalida", "CTE recursiva não é permitida")
    if "--" in texto or "/*" in texto:
        raise ErroConsulta("sql_invalida", "comentários não são permitidos")
    return texto


def _autorizador(acao: int, arg1: str | None, arg2: str | None, _db: str | None, _gatilho: str | None) -> int:
    if acao == sqlite3.SQLITE_SELECT:
        return sqlite3.SQLITE_OK
    if acao == sqlite3.SQLITE_READ:
        tabela = (arg1 or "").lower()
        if tabela in TABELAS_PERMITIDAS:
            return sqlite3.SQLITE_OK
        return sqlite3.SQLITE_DENY
    if acao == sqlite3.SQLITE_FUNCTION:
        return sqlite3.SQLITE_OK if (arg2 or "").lower() in FUNCOES_PERMITIDAS else sqlite3.SQLITE_DENY
    return sqlite3.SQLITE_DENY  # PRAGMA, ATTACH, escrita, recursão, criação de objetos etc.


def verificar_banco(caminho: Path) -> None:
    if not Path(caminho).is_file():
        raise ErroConsulta("banco_indisponivel", f"arquivo não encontrado: {caminho}")


def executar_leitura(sql: str, caminho_banco: Path, max_linhas: int = 200, timeout_s: float = 5.0) -> ResultadoConsulta:
    texto = validar_forma_sql(sql)
    verificar_banco(caminho_banco)
    uri = f"{Path(caminho_banco).resolve().as_uri()}?mode=ro"
    inicio = time.monotonic()
    limite = inicio + timeout_s
    try:
        con = sqlite3.connect(uri, uri=True, timeout=timeout_s, check_same_thread=False)
    except sqlite3.Error as exc:
        raise ErroConsulta("banco_indisponivel", str(exc)) from exc
    try:
        con.text_factory = bytes  # textos com codificação quebrada chegam como bytes à camada de qualidade
        con.set_authorizer(_autorizador)
        con.set_progress_handler(lambda: 1 if time.monotonic() > limite else 0, 2000)
        envelope = f"SELECT * FROM ({texto}) LIMIT {int(max_linhas) + 1}"
        try:
            cursor = con.execute(envelope)
            colunas = [c[0] if isinstance(c[0], str) else c[0].decode("utf-8", "replace") for c in cursor.description]
            brutas = cursor.fetchall()
        except sqlite3.DatabaseError as exc:
            mensagem = str(exc)
            if time.monotonic() > limite or "interrupted" in mensagem.lower():
                raise ErroConsulta("timeout", mensagem) from exc
            if "not authorized" in mensagem.lower() or "prohibited" in mensagem.lower():
                raise ErroConsulta("acesso_negado", mensagem) from exc
            raise ErroConsulta("erro_execucao", mensagem) from exc
    finally:
        con.close()
    truncado = len(brutas) > max_linhas
    brutas = brutas[:max_linhas]
    linhas = [dict(zip(colunas, linha)) for linha in brutas]
    avisos = [f"resultado truncado em {max_linhas} linhas"] if truncado else []
    return ResultadoConsulta(texto, colunas, linhas, truncado, round(time.monotonic() - inicio, 4), avisos)


def filtros_disponiveis(caminho_banco: Path) -> dict[str, list[str]]:
    """Lista períodos, métricas, departamentos e lojas existentes (sem valores), para respostas de ausência."""
    consultas = {
        "metricas": "SELECT DISTINCT metrica FROM indicadores_empresa",
        "departamentos": "SELECT DISTINCT departamento FROM indicadores_empresa",
        "periodos": "SELECT DISTINCT periodo FROM indicadores_empresa",
        "lojas": "SELECT DISTINCT loja FROM vendas_lojas",
        "meses_vendas": "SELECT DISTINCT mes FROM vendas_lojas",
    }
    saida: dict[str, list[str]] = {}
    for chave, sql in consultas.items():
        try:
            res = executar_leitura(sql, caminho_banco, max_linhas=100, timeout_s=3)
        except ErroConsulta:
            saida[chave] = []
            continue
        valores = []
        for linha in res.linhas:
            v = next(iter(linha.values()))
            if isinstance(v, bytes):
                v = v.decode("utf-8", "replace")
            if v and "�" not in str(v):
                valores.append(str(v))
        saida[chave] = sorted(set(valores))
    return saida
