"""Massa SINTÉTICA para demonstração, adaptada da contribuição do integrante.
Não substitui o banco de referência nem dados de produção. Valores financeiros
seguem a convenção do esquema (milhões de reais); não são valores observados.
"""
from __future__ import annotations

import argparse
import random
import sqlite3
from pathlib import Path
from typing import List, Tuple

from jarvis_bot.config import RAIZ_PROJETO
from jarvis_bot.seed import DADOS_INDICADORES_REFERENCIA, popular_sqlite

RegistroIndicador = Tuple[str, str, str, str, float | None, float | None]

def gerar_massa_dados(
    ano_inicio: int = 2016,
    ano_fim: int = 2026,
    incluir_casos_borda: bool = False,
    seed: int = 2026,
) -> List[RegistroIndicador]:
    """
    Gera um conjunto extenso de registros anuais e mensais entre `ano_inicio` e `ano_fim`.
    """
    if not 2000 <= ano_inicio <= ano_fim <= 2100:
        raise ValueError("Intervalo de anos inválido.")
    rng = random.Random(seed)
    registros: List[RegistroIndicador] = []

    meses = [
        "Janeiro", "Fevereiro", "Março", "Abril", "Maio", "Junho",
        "Julho", "Agosto", "Setembro", "Outubro", "Novembro", "Dezembro",
    ]

    # (departamento, metrica, base_anual_2016, base_mensal_2016, taxa_cresc_anual, variacao_base)
    catalogo_metricas = [
        ("Financeiro", "Faturamento Líquido", 5000.00, 416.67, 0.085, 8.2),
        ("Financeiro", "Receita Bruta", 5850.00, 487.50, 0.088, 8.6),
        ("Financeiro", "EBITDA", 1420.00, 118.33, 0.075, 7.1),
        ("Financeiro", "Lucro Líquido", 890.00, 74.17, 0.070, 6.4),
        ("Financeiro", "Fluxo de Caixa Operacional", 1120.00, 93.33, 0.068, 6.0),
        ("Comercial", "Receita Recorrente (MRR)", 640.00, 53.33, 0.110, 10.5),
        ("Comercial", "Ticket Médio", 125.00, 125.00, 0.045, 4.2),
        ("Marketing", "Investimento em Aquisição", 390.00, 32.50, 0.060, 5.5),
        ("Marketing", "Receita Atribuída a Campanhas", 1350.00, 112.50, 0.095, 8.9),
        ("Operações", "Custo Operacional", 2150.00, 179.17, 0.055, 5.1),
        ("Operações", "Custo Logístico", 540.00, 45.00, 0.050, 4.7),
        ("Produto", "Receita por Usuário Ativo (ARPU)", 88.00, 88.00, 0.040, 3.8),
    ]

    for idx_ano, ano in enumerate(range(ano_inicio, ano_fim + 1)):
        for depto, metrica, base_anual, base_mensal, taxa_cresc, var_base in catalogo_metricas:
            fator_ano = (1.0 + taxa_cresc) ** idx_ano

            # Ajuste específico para manter referência clara em 2016 no Faturamento Líquido anual
            if ano == 2016 and metrica == "Faturamento Líquido":
                valor_anual = round(base_anual, 2)
            else:
                ruido_anual = rng.uniform(-0.10, 0.12)
                valor_anual = round(base_anual * fator_ano * (1.0 + ruido_anual), 2)

            variacao_anual = round(var_base + rng.uniform(-5.5, 7.5), 2)
            registros.append((
                depto,
                metrica,
                "Anual",
                str(ano),
                valor_anual,
                variacao_anual,
            ))

            # Soma mensal calibrada para ter consistência com o ritmo anual
            soma_mensal_bruta = 0.0
            linhas_mes: List[RegistroIndicador] = []

            for mes in meses:
                if mes in ("Novembro", "Dezembro"):
                    sazonalidade = 1.14
                elif mes in ("Janeiro", "Fevereiro"):
                    sazonalidade = 0.91
                elif mes in ("Junho", "Julho"):
                    sazonalidade = 1.04
                else:
                    sazonalidade = 1.00

                ruido_mes = rng.uniform(-0.12, 0.12)

                # Para métricas unitárias (Ticket Médio / ARPU), o valor mensal representa o período
                valor_mes = round(base_mensal * fator_ano * sazonalidade * (1.0 + ruido_mes), 2)

                variacao_mes = round(rng.uniform(-8.5, 10.5), 2)
                soma_mensal_bruta += valor_mes

                linhas_mes.append((
                    depto,
                    metrica,
                    "Mensal",
                    f"{mes}/{ano}",
                    valor_mes,
                    variacao_mes,
                ))

            if metrica not in ("Ticket Médio", "Receita por Usuário Ativo (ARPU)", "Receita Recorrente (MRR)"):
                ajustadas = []
                for linha in linhas_mes:
                    ajustadas.append((*linha[:4], round(linha[4] * valor_anual / soma_mensal_bruta, 2), linha[5]))
                ultima = ajustadas[-1]
                ajustadas[-1] = (*ultima[:4], round(valor_anual - sum(l[4] for l in ajustadas[:-1]), 2), ultima[5])
                linhas_mes = ajustadas
            registros.extend(linhas_mes)

    if incluir_casos_borda:
        casos_borda: List[RegistroIndicador] = [
            # Valor negativo anômalo
            ("Financeiro", "Lucro Líquido", "Mensal", "Março/2020", -640.50, -28.40),
            ("Comercial", "Receita Recorrente (MRR)", "Mensal", "Abril/2020", -115.20, -14.80),
            # Valor nulo (ausência de informação no banco)
            ("Operações", "Custo Operacional", "Mensal", "Maio/2021", None, 2.15),
            ("Marketing", "Investimento em Aquisição", "Anual", "2022", None, None),
            # Problema de codificação de caracteres (mojibake)
            ("OperaÃ§Ãµes", "Custo Logístico", "Mensal", "Agosto/2023", 780.40, 6.20),
            ("Comercial", "Receita Recorrente (MRR)", "Mensal", "Setembro/2024", 1420.00, 99.99),
        ]
        chaves = {(r[1], r[2], r[3]) for r in casos_borda}
        registros = [r for r in registros if (r[1], r[2], r[3]) not in chaves]
        registros.extend(casos_borda)

    return registros


def registros_demo(incluir_casos_borda: bool = False) -> list[RegistroIndicador]:
    dados = gerar_massa_dados(incluir_casos_borda=incluir_casos_borda)
    metricas = {r[1] for r in dados}
    # Mantém somente métricas de referência não geradas (CAC, churn, ROI).
    dados.extend(r for r in DADOS_INDICADORES_REFERENCIA if r[1] not in metricas)
    # Quatro semanas sintéticas de agosto, coerentes com o total mensal do demo.
    agosto = next(r[4] for r in dados if r[1:4] == ("Faturamento Líquido", "Mensal", "Agosto/2026"))
    pesos = (2.8, 3.1, 3.5, 3.0)
    valores = [round(agosto * p / sum(pesos), 2) for p in pesos]
    valores[-1] = round(agosto - sum(valores[:-1]), 2)
    for i, v in enumerate(valores):
        variacao = round((v / valores[i-1] - 1) * 100, 2) if i else 0.0
        dados.append(("Financeiro", "Faturamento Líquido", "Semanal", f"Semana {i+1} - Ago/2026", v, variacao))
    return dados


def criar_demo(caminho: Path | str = RAIZ_PROJETO / "sandbox_jarvis_demo.db", incluir_casos_borda: bool = False) -> Path:
    destino = Path(caminho).resolve()
    if not destino.name.startswith("sandbox_jarvis_demo") or destino.suffix != ".db":
        raise ValueError("Use um nome sandbox_jarvis_demo*.db para identificar a base sintética no bot.")
    destino.parent.mkdir(parents=True, exist_ok=True)
    # Reserva um arquivo novo: recusa qualquer sobrescrita, mesmo se for SQLite vazio.
    with destino.open("xb"):
        pass
    try:
        popular_sqlite(destino, incluir_casos_borda=False)
        conn = sqlite3.connect(destino)
        try:
            with conn:
                conn.execute("DELETE FROM indicadores_empresa")  # somente a base nova criada acima
                conn.executemany("INSERT INTO indicadores_empresa (departamento, metrica, tipo_periodo, periodo, valor_monetario, variacao) VALUES (?, ?, ?, ?, ?, ?)", registros_demo(incluir_casos_borda))
        finally:
            conn.close()
    except BaseException:
        destino.unlink(missing_ok=True)
        raise
    return destino


def main() -> None:
    parser = argparse.ArgumentParser(description="Cria base SQLite SINTÉTICA separada, sem sobrescrever arquivos existentes.")
    parser.add_argument("--sqlite-path", default=str(RAIZ_PROJETO / "sandbox_jarvis_demo.db"))
    parser.add_argument("--dirty", action="store_true", help="Inclui casos de borda apenas para testes de qualidade.")
    args = parser.parse_args()
    try:
        destino = criar_demo(args.sqlite_path, args.dirty)
    except FileExistsError:
        parser.error("O banco já existe. Escolha outro caminho; nenhum dado foi sobrescrito.")
    except ValueError as exc:
        parser.error(str(exc))
    print(f"Base SINTÉTICA criada: {destino}")
    print("Para usar no bot, configure DATABASE_URL=sqlite:///" + destino.name + " se o arquivo estiver na raiz do projeto.")


if __name__ == "__main__":
    main()
