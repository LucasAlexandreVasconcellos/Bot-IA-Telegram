"""Log estruturado (JSON por linha) com trace_id. Nunca registra segredos."""
from __future__ import annotations

import json
import logging
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_SEGREDOS = [
    re.compile(r"sk-[A-Za-z0-9_\-]{8,}"),
    re.compile(r"\b\d{6,12}:[A-Za-z0-9_\-]{30,}\b"),  # token de bot do Telegram
    re.compile(r"(?i)(api[_-]?key|token|senha|password)\s*[=:]\s*\S+"),
]


def mascarar(texto: str) -> str:
    for padrao in _SEGREDOS:
        texto = padrao.sub("[REDACTED]", texto)
    return texto


def novo_trace_id() -> str:
    return uuid.uuid4().hex[:16]


def configurar_log(pasta: Path) -> logging.Logger:
    logger = logging.getLogger("jarvis")
    if logger.handlers:
        return logger
    logger.setLevel(logging.INFO)
    try:
        pasta.mkdir(parents=True, exist_ok=True)
        manipulador: logging.Handler = logging.FileHandler(pasta / "jarvis.jsonl", encoding="utf-8")
    except OSError:
        manipulador = logging.StreamHandler()
    manipulador.setFormatter(logging.Formatter("%(message)s"))
    logger.addHandler(manipulador)
    return logger


def evento(trace_id: str, etapa: str, **dados: Any) -> None:
    registro = {
        "ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
        "trace_id": trace_id,
        "etapa": etapa,
    }
    for chave, valor in dados.items():
        if isinstance(valor, str):
            valor = mascarar(valor)[:2000]
        registro[chave] = valor
    logging.getLogger("jarvis").info(json.dumps(registro, ensure_ascii=False, default=str))
