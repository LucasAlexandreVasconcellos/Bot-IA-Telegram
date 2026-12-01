"""
Renderização isolada e validada de gráficos em Seaborn na Sandbox Python.
- Valida `EstruturaGrafico` antes de executar (sem truncar tamanhos divergentes em silêncio — DEF-009).
- Gera nomes únicos com `uuid4` evitando colisão concorrente.
- Não copia arquivos `.db` desnecessários durante a plotagem.
"""
from __future__ import annotations

import json
import logging
import uuid
from pathlib import Path

from jarvis_bot.config import obter_config
from jarvis_bot.schemas import EstruturaGrafico
from sandbox_ambiente.executor_sandbox import executar_codigo_sandbox

logger = logging.getLogger("jarvis.charts")


# Script executado na sandbox. Recebe os dados validados como JSON literal (nunca código vindo da IA).
_MODELO_SEABORN = r'''
import json
import numpy as np
import seaborn as sns
from matplotlib.ticker import FuncFormatter

d = json.loads(__DADOS__)

def br(v, casas=2):
    s = f"{v:,.{casas}f}"
    return s.replace(",", "X").replace(".", ",").replace("X", ".")

sns.set_theme(style="whitegrid", context="talk", font_scale=0.8)
n = len(d["valores_y"])
paleta = sns.color_palette("crest", n_colors=max(n, 3))
fig, ax = plt.subplots(figsize=(9, 5.2))
x = list(range(n))
faixa = d.get("faixa_inferior") is not None

if d["tipo"] == "barra":
    sns.barplot(x=d["rotulos_x"], y=d["valores_y"], hue=d["rotulos_x"], palette=paleta, legend=False, ax=ax)
    if faixa:
        erros = np.array([[v - lo for v, lo in zip(d["valores_y"], d["faixa_inferior"])],
                          [hi - v for v, hi in zip(d["valores_y"], d["faixa_superior"])]])
        ax.errorbar(x, d["valores_y"], yerr=erros, fmt="none", ecolor="#333333", capsize=8, linewidth=2)
    for i, v in enumerate(d["valores_y"]):
        ax.annotate(br(v, 0) if abs(v) >= 1000 else br(v, 2), (i, v), ha="center", va="bottom",
                    fontsize=9, xytext=(0, 3), textcoords="offset points")
    ax.tick_params(axis="x", rotation=20)
elif d["tipo"] == "linha":
    sns.lineplot(x=x, y=d["valores_y"], marker="o", linewidth=2.4, color=paleta[-1], ax=ax,
                 label="P50 (mediana simulada)" if faixa else None)
    if faixa:
        ax.fill_between(x, d["faixa_inferior"], d["faixa_superior"], alpha=0.25, color=paleta[n // 2],
                        label="faixa P10–P90")
        ax.legend(loc="best", fontsize=9)
    ax.set_xticks(x)
    ax.set_xticklabels(d["rotulos_x"], rotation=20, ha="right")
else:
    ax.pie(d["valores_y"], labels=d["rotulos_x"], autopct=lambda p: br(p, 1) + "%", startangle=140,
           colors=paleta, wedgeprops={"edgecolor": "white", "linewidth": 1.5})
    ax.axis("equal")

if d["tipo"] != "pizza":
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: br(v, 0) if abs(v) >= 1000 else br(v, 2)))
    ax.set_xlabel(d.get("label_eixo_x") or "")
    ax.set_ylabel(d.get("label_eixo_y") or "")
ax.set_title(d["titulo"], fontsize=13, fontweight="bold", pad=12)
if d.get("estimativa"):
    fig.text(0.99, 0.01, "ESTIMATIVA — não é dado real", fontsize=9, color="#B03A2E", ha="right", fontweight="bold")
fig.tight_layout(rect=(0, 0.04, 1, 1))
fig.savefig(__ARQUIVO__, dpi=150)
plt.close(fig)
'''


class ErroRenderizacaoGrafico(RuntimeError):
    """Exceção controlada para falhas na geração de gráficos."""


def criar_grafico_sandbox(
    dados: EstruturaGrafico,
    pasta_saida: Path | str | None = None,
    timeout_segundos: int = 15,
) -> str:
    """
    Valida `dados` via `EstruturaGrafico` e renderiza o PNG em subprocesso isolado na Sandbox.
    Retorna o caminho absoluto do arquivo `.png` gerado.
    """
    dados_validados = (
        dados
        if isinstance(dados, EstruturaGrafico)
        else EstruturaGrafico.model_validate(dados)
    )

    destino_dir = Path(pasta_saida) if pasta_saida else obter_config().pasta_charts
    nome_arquivo = f"grafico_jarvis_{uuid.uuid4().hex[:12]}.png"

    dados_json = json.dumps(dados_validados.model_dump(), ensure_ascii=False)
    codigo_grafico = _MODELO_SEABORN.replace("__DADOS__", repr(dados_json)).replace("__ARQUIVO__", repr(nome_arquivo))
    logger.info("Renderizando gráfico '%s' (%s) na Sandbox...", dados_validados.titulo, dados_validados.tipo)
    res_sandbox = executar_codigo_sandbox(
        codigo_python=codigo_grafico,
        caminho_banco=None,
        pasta_saida_graficos=str(destino_dir),
        timeout_segundos=timeout_segundos,
    )

    if not res_sandbox["sucesso"] or not res_sandbox["grafico_gerado"]:
        logger.error(
            "Falha ao renderizar gráfico na Sandbox: erro=%s | detalhe=%s",
            res_sandbox.get("erro"),
            res_sandbox.get("erro_interno", ""),
        )
        raise ErroRenderizacaoGrafico(
            "Não foi possível gerar a visualização gráfica solicitada no momento."
        )

    return str(res_sandbox["grafico_gerado"])


def remover_grafico_seguro(caminho_imagem: str | Path | None) -> None:
    """Remove o arquivo `.png` temporário após o envio ao Telegram (DEF-016)."""
    if not caminho_imagem:
        return
    try:
        p = Path(caminho_imagem)
        if p.exists() and p.is_file():
            p.unlink()
    except OSError as exc:
        logger.warning("Não foi possível remover gráfico temporário %s: %s", caminho_imagem, exc)
