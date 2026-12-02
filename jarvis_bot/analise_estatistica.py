"""Estatística descritiva e painel Seaborn do Jarvis.

O cálculo roda no processo do bot. O gráfico é gerado por um código fixo
(TEMPLATE_PAINEL) em que apenas os dados entram, como literais via repr(),
e que é executado na sandbox. O código do painel só depende de
seaborn, numpy e matplotlib.
"""
import re
import textwrap
from uuid import uuid4

import numpy as np
import pandas as pd

ROTULOS = {'valor_venda': 'Valor de venda (R$)',
           'valor_monetario': 'Valor informado (milhões de R$)',
           'variacao': 'Variação (%)'}

# --------------------------------------------------------------------------
# Cálculo
# --------------------------------------------------------------------------


def calcular_estatisticas(dados, coluna):
    """Calcula estatísticas dos registros válidos, sem excluir outliers."""
    df = pd.DataFrame(dados)
    if df.empty or coluna not in df:
        raise ValueError('Dados insuficientes para análise.')
    s = (pd.to_numeric(df[coluna].map(lambda v: None if isinstance(v, (bool, np.bool_)) else v), errors='coerce')
         .replace([np.inf, -np.inf], np.nan).dropna().astype(float))
    if s.empty:
        raise ValueError('Nenhum valor numérico válido encontrado.')

    n = len(s)
    media, mediana, dp = float(s.mean()), float(s.median()), float(s.std(ddof=0))
    p10, q1, q3, p90 = map(float, s.quantile([.1, .25, .75, .9]))
    iqr = q3 - q1
    inferior, superior = q1 - 1.5 * iqr, q3 + 1.5 * iqr
    outliers = int(((s < inferior) | (s > superior)).sum())
    assimetria = float(s.skew()) if n >= 3 and dp > 0 else None
    cv = 100 * dp / media if media > 0 and s.min() >= 0 and coluna != 'variacao' else None

    r = dict(quantidade=n, media=media, mediana=mediana, desvio_padrao=dp,
             variancia=dp ** 2, minimo=float(s.min()), maximo=float(s.max()),
             amplitude=float(s.max() - s.min()), q1=q1, q3=q3, p10=p10, p90=p90,
             iqr=iqr, limite_inferior=inferior, limite_superior=superior,
             outliers=outliers, percentual_outliers=100 * outliers / n,
             coeficiente_variacao=cv, assimetria=assimetria, descartados=len(df) - n)

    if n < 4:
        interpretacao = 'Poucos registros: interprete a distribuição com cautela.'
    elif dp == 0:
        interpretacao = 'Todos os valores válidos são iguais.'
    elif assimetria is not None and abs(assimetria) >= 0.5:
        interpretacao = 'Distribuição com assimetria à ' + ('direita.' if assimetria > 0 else 'esquerda.')
    else:
        interpretacao = 'Assimetria descritiva pouco pronunciada; isso não comprova normalidade.'
    if outliers:
        interpretacao += f' Há {outliers} valor(es) atípico(s) pelo critério IQR, mantidos na análise.'
    r['interpretacao'] = interpretacao
    if any(isinstance(v, float) and not np.isfinite(v) for v in r.values()):
        raise ValueError('Estatísticas fora do intervalo numérico suportado.')
    return r, s.tolist()


def formatar_numero(valor, casas=2):
    """Formata no padrão brasileiro (1.234,56)."""
    if valor is None:
        return 'Não aplicável'
    return f'{valor:,.{casas}f}'.translate(str.maketrans(',.', '.,'))


def formatar_resumo(r, titulo, isolados=0):
    f = formatar_numero
    cv = f(r['coeficiente_variacao']) + '%' if r['coeficiente_variacao'] is not None else 'Não aplicável'
    linhas = [
        f'📊 {titulo}', '',
        f"Registros válidos: {r['quantidade']}",
        f"Média: {f(r['media'])}",
        f"Mediana: {f(r['mediana'])}",
        f"Desvio padrão populacional: {f(r['desvio_padrao'])}",
        f"Variância: {f(r['variancia'])}",
        f"Mínimo: {f(r['minimo'])}",
        f"Máximo: {f(r['maximo'])}",
        f"Amplitude: {f(r['amplitude'])}",
        f"P10: {f(r['p10'])} | P90: {f(r['p90'])}",
        f"Q1: {f(r['q1'])} | Q3: {f(r['q3'])}",
        f"Intervalo interquartil: {f(r['iqr'])}",
        f'Coeficiente de variação: {cv}',
        f"Assimetria: {f(r['assimetria'])}",
        f"Outliers: {r['outliers']} ({f(r['percentual_outliers'])}%)",
        f"Valores descartados: {r['descartados']}",
        f'Registros isolados: {isolados}', '',
        f"Interpretação: {r['interpretacao']}", '',
        'Análise descritiva dos registros consultados, senhor.',
    ]
    return '\n'.join(linhas)


# --------------------------------------------------------------------------
# Painel Seaborn
# --------------------------------------------------------------------------

TEMPLATE_PAINEL = r'''
import seaborn as sns
import numpy as np
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch
from matplotlib.ticker import FuncFormatter, PercentFormatter

valores = np.asarray(__VALORES__, dtype=float)
r = __RESUMO__
rotulo = __ROTULO__
titulo = __TITULO__
n = len(valores)

COR = dict(fundo="#f3f6fa", tinta="#142b45", suave="#52677d", grade="#e3e9f0",
           azul="#3578b8", media="#b45309", mediana="#087f75", atipico="#c0392b",
           cartao="#ffffff", borda="#d5dde7")


def fmt(v, casas=2):
    """Número no padrão brasileiro (1.234,56)."""
    return format(v, ",." + str(casas) + "f").translate(str.maketrans(",.", ".,"))


sns.set_theme(style="ticks", font_scale=1.0, rc={
    "axes.facecolor": "white", "axes.edgecolor": COR["borda"],
    "axes.labelcolor": COR["suave"], "xtick.color": COR["suave"],
    "ytick.color": COR["suave"], "text.color": COR["tinta"]})

fig = plt.figure(figsize=(11, 12.6), facecolor=COR["fundo"])
gs = fig.add_gridspec(4, 1, height_ratios=[0.62, 2.5, 1.45, 2.2], hspace=0.5,
                      top=0.885, bottom=0.135, left=0.085, right=0.955)
linhas_titulo = __LINHAS_TITULO__
fig.suptitle("\n".join(linhas_titulo), fontsize=20, fontweight="bold",
             y=0.985, color=COR["tinta"], va="top")
fig.text(.5, .945 if len(linhas_titulo) == 1 else .915, "JARVIS  |  INTELIGÊNCIA ANALÍTICA", ha="center",
         color=COR["suave"], fontsize=10.5)

# ---------- cartões de indicadores ----------
ax = fig.add_subplot(gs[0])
ax.axis("off")
cv = r["coeficiente_variacao"]
cartoes = [
    ("REGISTROS", str(r["quantidade"]), None),
    ("MÉDIA", fmt(r["media"]), None),
    ("MEDIANA", fmt(r["mediana"]), None),
    ("DESVIO PADRÃO", fmt(r["desvio_padrao"]), "CV " + (fmt(cv, 1) + "%" if cv is not None else "n/a")),
    ("ASSIMETRIA", fmt(r["assimetria"]) if r["assimetria"] is not None else "n/a", None),
    ("OUTLIERS", str(r["outliers"]), fmt(r["percentual_outliers"], 1) + "% dos registros"),
]
k, folga = len(cartoes), 0.014
largura = (1 - folga * (k - 1)) / k
for i, (rot, val, sub) in enumerate(cartoes):
    x0 = i * (largura + folga)
    destaque = rot == "OUTLIERS" and r["outliers"] > 0
    ax.add_patch(FancyBboxPatch((x0, 0.02), largura, 0.96, boxstyle="round,pad=0,rounding_size=0.012",
                                transform=ax.transAxes, mutation_aspect=12,
                                facecolor=COR["cartao"], edgecolor=COR["atipico"] if destaque else COR["borda"],
                                linewidth=1.4 if destaque else 1))
    cx = x0 + largura / 2
    ax.text(cx, 0.78, rot, ha="center", va="center", fontsize=8.5, color=COR["suave"], transform=ax.transAxes)
    tam = 16 if len(val) <= 9 else 13 if len(val) <= 12 else 10.5
    ax.text(cx, 0.46 if sub else 0.36, val, ha="center", va="center", fontsize=tam, fontweight="bold",
            color=COR["atipico"] if destaque else COR["tinta"], transform=ax.transAxes)
    if sub:
        ax.text(cx, 0.17, sub, ha="center", va="center", fontsize=8, color=COR["suave"], transform=ax.transAxes)
ax.set_xlim(0, 1)
ax.set_ylim(0, 1)

# ---------- eixos compartilhados ----------
a = fig.add_subplot(gs[1])
b = fig.add_subplot(gs[2], sharex=a)
c = fig.add_subplot(gs[3], sharex=a)

vmin, vmax = float(valores.min()), float(valores.max())
pad = 0.04 * (vmax - vmin) if vmax > vmin else max(abs(vmax) * 0.1, 1.0)
xmin, xmax = vmin - pad, vmax + pad
a.set_xlim(xmin, xmax)

inf, sup = r["limite_inferior"], r["limite_superior"]
tem_outlier = r["outliers"] > 0
mask_out = (valores < inf) | (valores > sup)

# ---------- 01 histograma + densidade ----------
auto = int(np.ceil(np.sqrt(n)))
bins = int(min(40, max(auto, min(12, int(np.ceil(np.sqrt(n)))), 1)))
usar_kde = n >= 30 and np.ptp(valores) > 0  # densidade só com amostra razoável
sns.histplot(x=valores, bins=bins, kde=usar_kde, ax=a, color=COR["azul"], edgecolor="white",
             linewidth=1, alpha=0.85, line_kws={"linewidth": 2})
a.axvline(r["media"], color=COR["media"], linestyle="--", linewidth=2, label="Média: " + fmt(r["media"]))
a.axvline(r["mediana"], color=COR["mediana"], linestyle=":", linewidth=2.4, label="Mediana: " + fmt(r["mediana"]))
a.set_title("01  |  Distribuição de frequência", loc="left", fontsize=12, fontweight="bold", pad=10)
a.set_ylabel("Registros")
a.yaxis.get_major_locator().set_params(integer=True)

# ---------- 02 boxplot + pontos reais ----------
sns.boxplot(x=valores, ax=b, color="#cfe0f1", whis=1.5, width=0.5, fliersize=0,
            linewidth=1.3, medianprops={"color": COR["mediana"], "linewidth": 2.4})
rng = np.random.default_rng(42)
jit = rng.uniform(-0.17, 0.17, n)
tam_pt = 22 if n <= 150 else 9
alfa = 0.7 if n <= 150 else 0.35
b.scatter(valores[~mask_out], jit[~mask_out], s=tam_pt, color=COR["azul"], alpha=alfa,
          edgecolor="white", linewidth=0.4, zorder=3)
if tem_outlier:
    b.scatter(valores[mask_out], jit[mask_out], s=46, color=COR["atipico"], edgecolor="white",
              linewidth=0.8, zorder=4)
    if r["outliers"] <= 3:  # com muitos outliers os rótulos se sobrepõem
        for v in np.unique(valores[mask_out]):
            rel = (v - xmin) / (xmax - xmin)
            b.annotate(fmt(v), (v, 0), xytext=(0, 14), textcoords="offset points",
                       ha="right" if rel > 0.85 else "left" if rel < 0.15 else "center",
                       fontsize=9, fontweight="bold", color=COR["atipico"])
b.axvline(r["media"], color=COR["media"], linestyle="--", linewidth=1.6, zorder=2)
b.set_ylim(-0.7, 0.7)
b.set_yticks([])
b.set_ylabel("")
b.set_title("02  |  Dispersão e valores atípicos (IQR)", loc="left", fontsize=12, fontweight="bold", pad=10)
b.text(1, 1.06, "Q1 " + fmt(r["q1"]) + "  |  Q3 " + fmt(r["q3"]) + "  |  IQR " + fmt(r["iqr"]),
       transform=b.transAxes, ha="right", fontsize=9, color=COR["suave"])

# ---------- 03 distribuição acumulada ----------
sns.ecdfplot(x=valores, ax=c, color=COR["azul"], linewidth=2.5)
marcas = [(r["p10"], .10, "P10"), (r["q1"], .25, "Q1"), (r["mediana"], .50, "Mediana"),
          (r["q3"], .75, "Q3"), (r["p90"], .90, "P90")]
for v, p, nome in marcas:
    p = float(np.mean(valores <= v))
    c.scatter([v], [p], s=42, color="white", edgecolor=COR["azul"], linewidth=2, zorder=5)
    c.annotate(nome + " " + fmt(v), (v, p), xytext=(8, -4), textcoords="offset points",
               va="top", fontsize=8.5, color=COR["suave"])
c.yaxis.set_major_formatter(PercentFormatter(1, decimals=0))
c.set_yticks([0, .25, .5, .75, 1])
c.set_ylim(0, 1.04)
c.set_title("03  |  Distribuição acumulada", loc="left", fontsize=12, fontweight="bold", pad=10)
c.set_ylabel("Proporção acumulada")

# ---------- zona atípica e fences em todos os painéis ----------
zona_rotulada = False
for eixo in (a, b, c):
    if tem_outlier:
        for ini, fim in ((xmin, inf), (sup, xmax)):
            ini, fim = max(ini, xmin), min(fim, xmax)
            if fim > ini:
                eixo.axvspan(ini, fim, color=COR["atipico"], alpha=0.07, linewidth=0, zorder=0,
                             label="Zona atípica (1,5 × IQR)" if eixo is a and not zona_rotulada else None)
                if eixo is a:
                    zona_rotulada = True
        for lim in (inf, sup):
            if xmin < lim < xmax:
                eixo.axvline(lim, color=COR["atipico"], linewidth=1, linestyle=(0, (2, 3)), alpha=0.75, zorder=1)
    eixo.grid(axis="x", color=COR["grade"], linewidth=0.8, zorder=0)
    eixo.set_axisbelow(True)
    sns.despine(ax=eixo, left=(eixo is b))
a.grid(axis="y", color=COR["grade"], linewidth=0.8)
c.grid(axis="y", color=COR["grade"], linewidth=0.8)
a.legend(loc="upper right", frameon=True, framealpha=0.95, edgecolor=COR["borda"], fontsize=9)

# ---------- eixo x: casas decimais conforme o passo dos ticks ----------
ticks = np.asarray(c.get_xticks(), dtype=float)
ticks = ticks[(ticks >= xmin) & (ticks <= xmax)]
casas = 0
for casas in range(0, 5):
    if all(abs(t - round(t, casas)) < 1e-9 * max(1.0, abs(t)) for t in ticks):
        break
c.xaxis.set_major_formatter(FuncFormatter(lambda x, pos: fmt(x, casas)))
a.tick_params(labelbottom=False)
b.tick_params(labelbottom=False)
c.set_xlabel(rotulo, fontsize=10.5)
c.tick_params(axis="x", labelsize=9)

# ---------- rodapé ----------
interp = __INTERP__
fig.text(.085, .082, interp, fontsize=10, color=COR["tinta"], va="top", linespacing=1.4)
fonte = "Fonte: registros consultados  |  DP populacional  |  Outliers: 1,5 × IQR (mantidos na análise)"
if r["descartados"]:
    fonte += "  |  " + str(r["descartados"]) + " valor(es) descartado(s)"
fig.text(.085, .022, fonte, fontsize=8.5, color=COR["suave"])
fig.savefig(__NOME__, dpi=160, facecolor=fig.get_facecolor())
plt.close(fig)
'''


def codigo_painel(valores, resumo, coluna, titulo, nome):
    """Gera código fixo de visualização; dados são inseridos como literais."""
    campos = {"VALORES": valores, "RESUMO": resumo, "ROTULO": ROTULOS.get(coluna, coluna),
              "TITULO": titulo, "NOME": nome, "LINHAS_TITULO": textwrap.wrap(titulo, 52) or [titulo],
              "INTERP": "\n".join(textwrap.wrap("Leitura: " + resumo["interpretacao"], 120))}
    return re.sub(r"__([A-Z_]+)__", lambda m: repr(campos[m.group(1)]), TEMPLATE_PAINEL)


def gerar_analise_estatistica(dados, coluna, titulo='Análise Estatística', pasta_saida=None):
    """Calcula as estatísticas e gera o painel na sandbox. Retorna (resumo, caminho_png)."""
    from sandbox_ambiente.executor_sandbox import executar_codigo_sandbox
    resumo, valores = calcular_estatisticas(dados, coluna)
    nome = f'estatistica_{uuid4().hex}.png'
    resultado = executar_codigo_sandbox(codigo_python=codigo_painel(valores, resumo, coluna, titulo, nome),
                                        pasta_saida_graficos=str(pasta_saida) if pasta_saida else 'charts', timeout_segundos=30)
    if not resultado.get('sucesso') or not resultado.get('grafico_gerado'):
        raise RuntimeError(f"Erro ao gerar gráfico: {resultado.get('erro')}")
    return resumo, resultado['grafico_gerado']


