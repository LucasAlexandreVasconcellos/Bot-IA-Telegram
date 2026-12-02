"""Cenários ilustrativos da contribuição do integrante, sem confundi-los com Monte Carlo."""
from __future__ import annotations

import math
from statistics import mean, stdev
from typing import Sequence


def extrair_valores(dados: Sequence[dict], coluna: str) -> list[tuple[dict, float]]:
    """Mantém valores finitos e seus registros juntos, sem perder os rótulos."""
    validos = []
    for linha in dados:
        valor = linha.get(coluna)
        if valor is None or isinstance(valor, bool):
            continue
        try:
            numero = float(valor)
        except (ValueError, TypeError, OverflowError):
            continue
        if math.isfinite(numero):
            validos.append((linha, numero))
    return validos


def calcular_intervalo_confianca(valores: Sequence[float], confianca: float = 0.95) -> dict:
    """Reutiliza o bootstrap já validado no projeto, em vez da aproximação normal."""
    from jarvis_bot.estatistica import intervalo_bootstrap
    resultado = intervalo_bootstrap(valores, nivel=confianca)
    r = resultado.resumo
    return {"n": resultado.n, "media": r["estimativa_pontual"],
            "desvio_padrao": resultado.detalhes["desvio_padrao_amostral"],
            "intervalo_confianca": [r["limite_inferior"], r["limite_superior"]],
            "confianca": confianca, "metodo": resultado.metodo, "avisos": resultado.avisos}


def simular_cenarios(valores: Sequence[float], multiplicador_choque: float = 1.0) -> dict:
    """Média ± desvio amostral; pesos heurísticos, não probabilidades calibradas."""
    arr = [n for _, n in extrair_valores([{"v": v} for v in valores], "v")]
    if len(arr) < 3:
        raise ValueError(f"são necessários pelo menos 3 valores válidos; há {len(arr)}")
    if not math.isfinite(multiplicador_choque) or multiplicador_choque < 0:
        raise ValueError("multiplicador de choque inválido")
    media, dp = mean(arr), stdev(arr)
    score = min(1.0, dp / abs(media)) if media else 1.0
    # Mesma ideia da contribuição: repartir pesos ilustrativos de forma simétrica.
    peso_base = round(max(0.25, 0.70 - score * 0.35), 4)
    peso_lateral = round((1.0 - peso_base) / 2.0, 4)
    return {
        "cenarios": {
            "pessimista": {"valor_estimado": round(media - dp * multiplicador_choque, 4), "peso_heuristico": peso_lateral},
            "base": {"valor_estimado": round(media, 4), "peso_heuristico": peso_base},
            "otimista": {"valor_estimado": round(media + dp * multiplicador_choque, 4), "peso_heuristico": round(1 - peso_base - peso_lateral, 4)},
        },
        "score_dispersao": round(score, 4),
        "intervalo_confianca_95": calcular_intervalo_confianca(arr)["intervalo_confianca"],
    }
