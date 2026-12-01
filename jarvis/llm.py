"""Adaptador do provedor de LLM. O resto do sistema só conhece a interface `estruturado`.

Isso permite trocar o provedor (OpenAI, outro) e testar o fluxo completo com um
cliente simulado, sem rede.
"""
from __future__ import annotations

from typing import Any, Protocol, Type, TypeVar

from pydantic import BaseModel

M = TypeVar("M", bound=BaseModel)


class ErroLLM(Exception):
    def __init__(self, codigo: str, detalhe_interno: str = ""):
        super().__init__(codigo)
        self.codigo = codigo
        self.detalhe_interno = detalhe_interno


class ClienteLLM(Protocol):
    def estruturado(self, mensagens: list[dict[str, str]], esquema: Type[M], temperatura: float,
                    timeout_s: float) -> tuple[M, dict[str, Any]]:
        """Devolve (objeto validado, uso) ou lança ErroLLM."""
        ...


class ClienteOpenAI:
    """Implementação com o SDK oficial da OpenAI (structured outputs)."""

    def __init__(self, api_key: str, modelo: str = "gpt-4o-mini"):
        from openai import OpenAI  # import tardio: os testes não precisam do pacote

        self._cliente = OpenAI(api_key=api_key)
        self.modelo = modelo

    def estruturado(self, mensagens, esquema, temperatura, timeout_s):
        import openai

        cliente = self._cliente.with_options(timeout=timeout_s, max_retries=0)
        parse = getattr(getattr(cliente, "chat").completions, "parse", None)
        if parse is None:  # versões antigas do SDK
            parse = cliente.beta.chat.completions.parse
        try:
            conclusao = parse(model=self.modelo, messages=mensagens, response_format=esquema, temperature=temperatura)
        except openai.APITimeoutError as exc:
            raise ErroLLM("timeout", str(exc)) from exc
        except openai.RateLimitError as exc:
            raise ErroLLM("limite_provedor", str(exc)) from exc
        except openai.AuthenticationError as exc:
            raise ErroLLM("autenticacao", "chave inválida ou expirada") from exc
        except openai.APIConnectionError as exc:
            raise ErroLLM("conexao", str(exc)) from exc
        except openai.APIStatusError as exc:
            raise ErroLLM("erro_provedor", f"HTTP {exc.status_code}") from exc
        except Exception as exc:  # inclui erro de validação do schema
            raise ErroLLM("resposta_invalida", f"{type(exc).__name__}: {exc}") from exc
        mensagem = conclusao.choices[0].message
        if getattr(mensagem, "refusal", None) or mensagem.parsed is None:
            raise ErroLLM("recusa_modelo", str(getattr(mensagem, "refusal", "")))
        uso = getattr(conclusao, "usage", None)
        return mensagem.parsed, {
            "tokens_entrada": getattr(uso, "prompt_tokens", None),
            "tokens_saida": getattr(uso, "completion_tokens", None),
        }
