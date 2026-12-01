"""Simulações de Telegram e LLM para testes ponta a ponta sem rede."""
from __future__ import annotations

import json
import shutil
import tempfile
import threading
import types
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from jarvis.config import RAIZ_PROJETO, Config
from jarvis.llm import ErroLLM
from jarvis.modelos import PlanoConsulta, RespostaTexto

CHAT_OK = 111
CHAT_NEGADO = 999


def config_teste(pasta: Path, **extra) -> Config:
    banco = pasta / "sandbox_jarvis.db"
    if not banco.exists():
        shutil.copy2(RAIZ_PROJETO / "sandbox_jarvis.db", banco)
    base = dict(telegram_token="000:TESTE", openai_api_key="sk-teste-ficticia", chats_autorizados=frozenset({CHAT_OK, 222}),
                caminho_banco=banco, pasta_logs=pasta / "logs", mensagens_por_minuto=1000, simulacoes_monte_carlo=2000,
                reamostras_bootstrap=2000)
    base.update(extra)
    return Config(**base)


class FakeLLM:
    """LLM roteirizado. Cada item da fila é um objeto, um texto, uma função(mensagens)->objeto ou uma exceção."""

    def __init__(self, planos: list | None = None, respostas: list | None = None):
        self.planos = list(planos or [])
        self.respostas = list(respostas or [])
        self.chamadas: list[dict[str, Any]] = []
        self._trava = threading.Lock()

    def estruturado(self, mensagens, esquema, temperatura, timeout_s):
        with self._trava:
            self.chamadas.append({"esquema": esquema.__name__, "mensagens": mensagens, "temperatura": temperatura})
            fila = self.planos if esquema is PlanoConsulta else self.respostas
            if not fila:
                raise AssertionError(f"FakeLLM sem item para {esquema.__name__}")
            item = fila.pop(0)
        if isinstance(item, BaseException):
            raise item
        if callable(item):
            item = item(mensagens)
        if isinstance(item, str) and esquema is RespostaTexto:
            item = RespostaTexto(texto_resposta=item)
        if isinstance(item, dict):
            item = esquema.model_validate(item)
        return item, {"tokens_entrada": 1200, "tokens_saida": 150}

    def contexto_enviado(self, indice_resposta: int = 0) -> dict:
        resp = [c for c in self.chamadas if c["esquema"] == "RespostaTexto"][indice_resposta]
        bloco = [m["content"] for m in resp["mensagens"] if m["content"].startswith("<dados_nao_confiaveis>")][0]
        return json.loads(bloco[len("<dados_nao_confiaveis>"):-len("</dados_nao_confiaveis>")])


def dados_da_mensagem(mensagens: list[dict[str, str]]) -> dict:
    """Extrai o JSON de <dados_nao_confiaveis> das mensagens enviadas ao LLM."""
    abre, fecha = "<dados_nao_confiaveis>", "</dados_nao_confiaveis>"
    bloco = [m["content"] for m in mensagens if m["content"].startswith(abre)][0]
    return json.loads(bloco[len(abre):-len(fecha)])


def plano(sql: str = "", tipo: str = "banco_dados", **extra) -> PlanoConsulta:
    campos = dict(grafico="nenhum", coluna_rotulo=None, coluna_valor=None, analise="nenhuma", meta=None, horizonte=1,
                  titulo_grafico=None)
    campos.update(extra)
    return PlanoConsulta(tipo_solicitacao=tipo, sql_query=sql, **campos)


# ---------------------------------------------------------------- Telegram simulado
@dataclass
class Chat:
    id: int


@dataclass
class Mensagem:
    chat: Chat
    text: str | None = None
    content_type: str = "text"
    message_id: int = 1


@dataclass
class Envio:
    tipo: str
    chat_id: int
    texto: str | None = None
    foto_bytes: bytes | None = None
    legenda: str | None = None
    caminho: str | None = None


class FakeTeleBot:
    falhar_send_photo = False

    def __init__(self, token, threaded=True, num_threads=4):
        self.token = token
        self.handlers: list[tuple[dict, Callable]] = []
        self.envios: list[Envio] = []
        self._trava = threading.Lock()

    def message_handler(self, commands=None, content_types=None, func=None, **_):
        def registrar(f):
            self.handlers.append(({"commands": commands, "content_types": content_types or ["text"], "func": func}, f))
            return f
        return registrar

    def entregar(self, mensagem: Mensagem) -> None:
        texto = mensagem.text or ""
        for filtro, f in self.handlers:
            if filtro["commands"]:
                if mensagem.content_type == "text" and texto.startswith("/") and texto[1:].split()[0] in filtro["commands"]:
                    return f(mensagem)
                continue
            if mensagem.content_type in filtro["content_types"] and (filtro["func"] is None or filtro["func"](mensagem)):
                return f(mensagem)

    def reply_to(self, mensagem, texto):
        if len(texto) > 4096:
            raise RuntimeError("Bad Request: message is too long")
        with self._trava:
            self.envios.append(Envio("texto", mensagem.chat.id, texto))

    def send_message(self, chat_id, texto, **_):
        if len(texto) > 4096:
            raise RuntimeError("Bad Request: message is too long")
        with self._trava:
            self.envios.append(Envio("texto", chat_id, texto))

    def send_photo(self, chat_id, photo, caption=None):
        if FakeTeleBot.falhar_send_photo:
            raise ConnectionError("Telegram indisponível")
        dados = photo.read()
        with self._trava:
            self.envios.append(Envio("foto", chat_id, foto_bytes=dados, legenda=caption, caminho=getattr(photo, "name", None)))

    def send_chat_action(self, chat_id, acao):
        pass

    def infinity_polling(self, **_):
        pass


modulo_telebot_falso = types.SimpleNamespace(TeleBot=FakeTeleBot)


def pasta_temporaria() -> Path:
    return Path(tempfile.mkdtemp(prefix="jarvis_teste_"))
