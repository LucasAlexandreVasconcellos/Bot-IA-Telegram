"""Métodos probabilísticos aplicados aos dados da consulta.

Todos os cálculos são feitos pelo código (nunca pelo LLM), com semente fixa
para reprodutibilidade, e devolvem o tamanho da amostra e o nível de confiança.
Projeções são sempre marcadas como ESTIMATIVA e exigem histórico mínimo.

- intervalo_bootstrap: intervalo de confiança da média (ou mediana) por reamostragem.
- projecao_monte_carlo: projeta os próximos períodos simulando taxas de variação
  sorteadas do histórico; devolve percentis P10/P50/P90.
- probabilidade_meta: P(próximo valor ≥ meta) pela mesma simulação.
- detectar_anomalias: z-score robusto (mediana e MAD).
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from typing import Literal, Sequence

import numpy as np

MINIMO_PONTOS = 3
TipoAnalise = Literal["nenhuma", "intervalo_confianca", "projecao", "probabilidade_meta", "anomalias", "cenarios"]


class AmostraInsuficiente(ValueError):
    pass


@dataclass
class ResultadoEstatistico:
    metodo: str
    n: int
    resumo: dict
    detalhes: dict = field(default_factory=dict)
    estimativa: bool = False
    avisos: list[str] = field(default_factory=list)

    def para_contexto(self) -> dict:
        return asdict(self)


def _limpar(valores: Sequence[float]) -> np.ndarray:
    arr = np.asarray([float(v) for v in valores if v is not None], dtype=float)
    return arr[np.isfinite(arr)]


def _exigir(arr: np.ndarray, minimo: int = MINIMO_PONTOS) -> None:
    if arr.size < minimo:
        raise AmostraInsuficiente(f"são necessários pelo menos {minimo} valores válidos; há {arr.size}")


def intervalo_bootstrap(valores: Sequence[float], nivel: float = 0.95, reamostras: int = 5000,
                        estatistica: Literal["media", "mediana"] = "media", semente: int = 2026) -> ResultadoEstatistico:
    arr = _limpar(valores)
    _exigir(arr)
    if not 0.5 < nivel < 1:
        raise ValueError("nível de confiança deve estar entre 0,5 e 1")
    rng = np.random.default_rng(semente)
    func = np.mean if estatistica == "media" else np.median
    amostras = rng.choice(arr, size=(int(reamostras), arr.size), replace=True)
    estimativas = func(amostras, axis=1)
    alfa = (1 - nivel) / 2
    inf, sup = np.quantile(estimativas, [alfa, 1 - alfa])
    avisos = []
    if arr.size < 10:
        avisos.append(f"amostra pequena (n={arr.size}): o intervalo é instável e só indica a ordem de grandeza")
    return ResultadoEstatistico(
        metodo=f"bootstrap percentil da {estatistica} ({int(reamostras)} reamostras, semente {semente})",
        n=int(arr.size),
        resumo={"estimativa_pontual": round(float(func(arr)), 4), "limite_inferior": round(float(inf), 4),
                "limite_superior": round(float(sup), 4), "nivel_confianca": nivel},
        detalhes={"desvio_padrao_amostral": round(float(arr.std(ddof=1)), 4)},
        avisos=avisos,
    )


def _taxas(serie: np.ndarray) -> np.ndarray:
    if np.any(serie[:-1] == 0):
        raise AmostraInsuficiente("há valor zero na série; a taxa de variação não é calculável")
    if np.any(serie <= 0):
        raise AmostraInsuficiente("a série tem valores negativos; a simulação por taxas de variação não se aplica")
    return serie[1:] / serie[:-1] - 1


def _simular(serie: np.ndarray, horizonte: int, simulacoes: int, semente: int) -> np.ndarray:
    taxas = _taxas(serie)
    rng = np.random.default_rng(semente)
    sorteios = rng.choice(taxas, size=(int(simulacoes), int(horizonte)), replace=True)
    caminhos = serie[-1] * np.cumprod(1 + sorteios, axis=1)
    return caminhos


def projecao_monte_carlo(serie: Sequence[float], horizonte: int = 1, simulacoes: int = 5000,
                         semente: int = 2026) -> ResultadoEstatistico:
    arr = _limpar(serie)
    _exigir(arr)
    if not 1 <= int(horizonte) <= 6:
        raise ValueError("horizonte deve ficar entre 1 e 6 períodos")
    caminhos = _simular(arr, horizonte, simulacoes, semente)
    p10, p50, p90 = np.percentile(caminhos, [10, 50, 90], axis=0)
    periodos = [
        {"passo": i + 1, "p10": round(float(a), 4), "p50": round(float(b), 4), "p90": round(float(c), 4)}
        for i, (a, b, c) in enumerate(zip(p10, p50, p90))
    ]
    return ResultadoEstatistico(
        metodo=f"Monte Carlo com reamostragem das taxas de variação históricas ({int(simulacoes)} simulações, semente {semente})",
        n=int(arr.size),
        resumo={"ultimo_valor": round(float(arr[-1]), 4), "projecao": periodos},
        detalhes={"taxas_historicas": [round(float(t), 4) for t in _taxas(arr)]},
        estimativa=True,
        avisos=[f"ESTIMATIVA baseada em apenas {arr.size} pontos históricos; não é dado real nem previsão garantida"],
    )


def probabilidade_meta(serie: Sequence[float], meta: float, simulacoes: int = 5000, semente: int = 2026) -> ResultadoEstatistico:
    arr = _limpar(serie)
    _exigir(arr)
    if meta is None or not math.isfinite(float(meta)):
        raise ValueError("meta inválida")
    caminhos = _simular(arr, 1, simulacoes, semente)[:, 0]
    prob = float(np.mean(caminhos >= float(meta)))
    # erro-padrão da proporção simulada
    ep = math.sqrt(max(prob * (1 - prob), 1e-12) / len(caminhos))
    return ResultadoEstatistico(
        metodo=f"Monte Carlo (taxas históricas reamostradas, {int(simulacoes)} simulações, semente {semente})",
        n=int(arr.size),
        resumo={"meta": float(meta), "probabilidade": round(prob, 4), "probabilidade_percentual": round(prob * 100, 1),
                "erro_padrao_simulacao": round(ep, 4)},
        estimativa=True,
        avisos=[f"ESTIMATIVA baseada em apenas {arr.size} pontos históricos; trate como indicação, não como garantia"],
    )


def detectar_anomalias(valores: Sequence[float], rotulos: Sequence[str] | None = None, limiar: float = 3.5) -> ResultadoEstatistico:
    arr = _limpar(valores)
    _exigir(arr, 4)
    mediana = float(np.median(arr))
    mad = float(np.median(np.abs(arr - mediana)))
    rot = list(rotulos) if rotulos is not None and len(rotulos) == arr.size else [str(i + 1) for i in range(arr.size)]
    if mad == 0:
        escores = np.zeros_like(arr)
    else:
        escores = 0.6745 * (arr - mediana) / mad
    anomalias = [
        {"rotulo": rot[i], "valor": round(float(arr[i]), 4), "escore": round(float(escores[i]), 2)}
        for i in range(arr.size) if abs(escores[i]) > limiar
    ]
    return ResultadoEstatistico(
        metodo=f"z-score robusto (mediana/MAD), limiar {limiar}",
        n=int(arr.size),
        resumo={"mediana": round(mediana, 4), "mad": round(mad, 4), "anomalias": anomalias},
        avisos=[] if mad else ["MAD igual a zero: valores praticamente constantes; nenhuma anomalia avaliável"],
    )


def executar_analise(tipo: TipoAnalise, valores: Sequence[float], rotulos: Sequence[str] | None = None,
                     meta: float | None = None, horizonte: int = 1, simulacoes: int = 5000,
                     reamostras: int = 5000, semente: int = 2026) -> ResultadoEstatistico | None:
    if tipo == "nenhuma":
        return None
    if tipo == "intervalo_confianca":
        return intervalo_bootstrap(valores, reamostras=reamostras, semente=semente)
    if tipo == "projecao":
        return projecao_monte_carlo(valores, horizonte=horizonte, simulacoes=simulacoes, semente=semente)
    if tipo == "probabilidade_meta":
        if meta is None:
            raise ValueError("informe a meta para calcular a probabilidade")
        return probabilidade_meta(valores, meta, simulacoes=simulacoes, semente=semente)
    if tipo == "anomalias":
        return detectar_anomalias(valores, rotulos)
    if tipo == "cenarios":
        from jarvis_bot.metodos_probabilisticos import simular_cenarios
        arr = _limpar(valores)
        _exigir(arr)
        return ResultadoEstatistico(
            metodo="cenários ilustrativos: média histórica ± desvio padrão amostral",
            n=int(arr.size), resumo=simular_cenarios(arr), estimativa=True,
            avisos=["Pesos heurísticos, não probabilidades calibradas; não constitui previsão temporal."],
        )
    raise ValueError(f"análise desconhecida: {tipo}")
