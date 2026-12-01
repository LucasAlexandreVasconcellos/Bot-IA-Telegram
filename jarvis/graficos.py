"""Gráficos em Seaborn, renderizados na sandbox a partir dos dados validados.

O LLM só escolhe o tipo e as colunas; os números plotados saem do resultado da
consulta (ou do cálculo estatístico), o que garante gráfico = dados.
Cada gráfico recebe um nome único (uuid4), evitando que usuários simultâneos
recebam o arquivo um do outro.
"""
from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any

from sandbox_ambiente.executor_sandbox import executar_codigo_sandbox

from .modelos import DadosGrafico

PNG_ASSINATURA = b"\x89PNG\r\n\x1a\n"


class ErroGrafico(Exception):
    def __init__(self, codigo: str, detalhe_interno: str = ""):
        super().__init__(codigo)
        self.codigo = codigo
        self.detalhe_interno = detalhe_interno


_MODELO_SCRIPT = r'''
import json
import numpy as np
import seaborn as sns

from matplotlib.ticker import FuncFormatter

def br(v, casas=2):
    s = f"{v:,.{casas}f}"
    return s.replace(",", "X").replace(".", ",").replace("X", ".")

eixo_br = FuncFormatter(lambda v, _: br(v, 0) if abs(v) >= 1000 else br(v, 2).rstrip("0").rstrip(","))
d = json.loads(DADOS_JSON)
sns.set_theme(style="whitegrid", context="talk", font_scale=0.8)
paleta = sns.color_palette("crest", n_colors=max(len(d["rotulos"]), 3))
fig, ax = plt.subplots(figsize=(9, 5.2))
x = list(range(len(d["rotulos"])))

if d["tipo"] == "barra":
    sns.barplot(x=d["rotulos"], y=d["valores"], hue=d["rotulos"], palette=paleta, legend=False, ax=ax)
    for i, v in enumerate(d["valores"]):
        ax.annotate(br(v, 0) if abs(v) >= 1000 else br(v, 2), (i, v),
                    ha="center", va="bottom", fontsize=9, xytext=(0, 3), textcoords="offset points")
    ax.set_ylabel(d["rotulo_eixo_y"])
    ax.tick_params(axis="x", rotation=20)
elif d["tipo"] in ("linha", "projecao"):
    sns.lineplot(x=x, y=d["valores"], marker="o", linewidth=2.4, color=paleta[-1], ax=ax,
                 label="P50 (mediana simulada)" if d["tipo"] == "projecao" else None)
    if d.get("inferior") is not None:
        ax.fill_between(x, d["inferior"], d["superior"], alpha=0.25, color=paleta[len(paleta) // 2],
                        label="faixa P10–P90" if d["tipo"] == "projecao" else "intervalo")
        ax.legend(loc="best", fontsize=9)
    ax.set_xticks(x)
    ax.set_xticklabels(d["rotulos"], rotation=20, ha="right")
    ax.set_ylabel(d["rotulo_eixo_y"])
elif d["tipo"] == "intervalo":
    sns.pointplot(x=d["rotulos"], y=d["valores"], linestyle="none", color=paleta[-1], ax=ax)
    erros = np.array([[v - lo for v, lo in zip(d["valores"], d["inferior"])],
                      [hi - v for v, hi in zip(d["valores"], d["superior"])]])
    ax.errorbar(x, d["valores"], yerr=erros, fmt="none", ecolor=paleta[len(paleta) // 2], capsize=6, linewidth=2)
    ax.set_ylabel(d["rotulo_eixo_y"])
elif d["tipo"] == "pizza":
    ax.pie(d["valores"], labels=d["rotulos"], autopct=lambda p: br(p, 1) + "%", startangle=140, colors=paleta,
           wedgeprops={"edgecolor": "white", "linewidth": 1.5})
    ax.axis("equal")
else:
    raise ValueError("tipo de gráfico desconhecido")

ax.set_xlabel("")
if d["tipo"] != "pizza":
    ax.yaxis.set_major_formatter(eixo_br)
ax.set_title(d["titulo"], fontsize=13, fontweight="bold", pad=12)
fig.text(0.01, 0.01, d["rodape"], fontsize=8, color="#555555")
if d["estimativa"]:
    fig.text(0.99, 0.01, "ESTIMATIVA — não é dado real", fontsize=9, color="#B03A2E", ha="right", fontweight="bold")
fig.tight_layout(rect=(0, 0.04, 1, 1))
fig.savefig(NOME_ARQUIVO, dpi=150)
plt.close(fig)
print("ok")
'''


def renderizar(dados: DadosGrafico, pasta_saida: Path, timeout_s: int = 20) -> Path:
    nome = f"grafico_{uuid.uuid4().hex}.png"
    script = _MODELO_SCRIPT.replace("DADOS_JSON", repr(json.dumps(dados.model_dump(), ensure_ascii=False))).replace(
        "NOME_ARQUIVO", repr(nome))
    pasta_saida = Path(pasta_saida)
    pasta_saida.mkdir(parents=True, exist_ok=True)
    res = executar_codigo_sandbox(codigo_python=script, caminho_banco="", pasta_saida_graficos=str(pasta_saida),
                                  timeout_segundos=timeout_s)
    if not res["sucesso"] or not res["grafico_gerado"]:
        raise ErroGrafico("falha_renderizacao", res.get("erro", "")[-500:])
    caminho = Path(res["grafico_gerado"])
    if caminho.name != nome:
        raise ErroGrafico("arquivo_inesperado", caminho.name)
    with open(caminho, "rb") as f:
        if f.read(8) != PNG_ASSINATURA:
            raise ErroGrafico("png_invalido")
    return caminho


def _numero(v: Any) -> float | None:
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    return None


def montar_do_resultado(linhas: list[dict[str, Any]], tipo: str, coluna_rotulo: str | None, coluna_valor: str | None,
                        titulo: str, rotulo_eixo_y: str = "Valor") -> DadosGrafico:
    """Monta o gráfico com os valores reais das linhas; lança ErroGrafico se as colunas não servirem."""
    if not linhas:
        raise ErroGrafico("sem_dados")
    colunas = list(linhas[0].keys())
    if coluna_valor not in colunas:
        numericas = [c for c in colunas if all(_numero(l.get(c)) is not None for l in linhas)]
        numericas = [c for c in numericas if c.lower() not in ("id", "ano")]
        if len(numericas) != 1:
            raise ErroGrafico("coluna_valor_indefinida", f"pedida={coluna_valor}; numéricas={numericas}")
        coluna_valor = numericas[0]
    if coluna_rotulo not in colunas:
        textos = [c for c in colunas if c != coluna_valor and all(isinstance(l.get(c), str) for l in linhas)]
        if not textos:
            raise ErroGrafico("coluna_rotulo_indefinida", f"pedida={coluna_rotulo}")
        # prefere a coluna que distingue as linhas
        textos.sort(key=lambda c: -len({l.get(c) for l in linhas}))
        coluna_rotulo = textos[0]
    rotulos, valores = [], []
    for linha in linhas:
        v = _numero(linha.get(coluna_valor))
        if v is None:
            raise ErroGrafico("valor_nao_numerico", f"{coluna_valor}={linha.get(coluna_valor)!r}")
        rotulos.append(str(linha.get(coluna_rotulo)))
        valores.append(v)
    try:
        return DadosGrafico(tipo=tipo, titulo=titulo, rotulos=rotulos, valores=valores, rotulo_eixo_y=rotulo_eixo_y)
    except ValueError as exc:
        raise ErroGrafico("dados_invalidos_para_grafico", str(exc)) from exc
