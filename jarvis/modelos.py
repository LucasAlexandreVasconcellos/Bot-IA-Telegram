"""Contratos Pydantic de entrada/saída do LLM e dos gráficos, com validações de consistência."""
from __future__ import annotations

import math
import re
from typing import List, Literal, Optional

from pydantic import BaseModel, Field, field_validator, model_validator

TipoGrafico = Literal["nenhum", "barra", "linha", "pizza"]
TipoAnalise = Literal["nenhuma", "intervalo_confianca", "projecao", "probabilidade_meta", "anomalias"]


class PlanoConsulta(BaseModel):
    """Saída da 1ª chamada ao LLM (roteamento + plano). O SQL ainda passa pela camada de consultas."""

    tipo_solicitacao: Literal["banco_dados", "conceito_ou_saudacao", "fora_do_escopo"] = Field(
        ..., description="banco_dados: indicadores da empresa; conceito_ou_saudacao: saudações ou explicação de conceitos (ex.: o que é EBITDA) sem números; fora_do_escopo: demais temas."
    )
    sql_query: str = Field(
        ..., description="Um único SELECT em SQLite sobre as tabelas permitidas quando tipo_solicitacao='banco_dados'; caso contrário, string vazia."
    )
    # Todos os campos são obrigatórios (sem valores padrão) para o modo estrito de saída estruturada;
    # campos não aplicáveis vêm como null. Faixas numéricas são validadas abaixo, não no schema.
    grafico: TipoGrafico = Field(..., description="Tipo de gráfico pedido pelo usuário; 'nenhum' se ele não pediu.")
    coluna_rotulo: Optional[str] = Field(..., description="Coluna do resultado SQL usada como rótulo/eixo X do gráfico ou da análise; null se não houver.")
    coluna_valor: Optional[str] = Field(..., description="Coluna numérica do resultado SQL usada como valor do gráfico ou da análise; null se não houver.")
    analise: TipoAnalise = Field(
        ..., description="Método probabilístico pedido explicitamente: intervalo de confiança, projeção, probabilidade de atingir meta ou anomalias; senão 'nenhuma'."
    )
    titulo_grafico: Optional[str] = Field(..., description="Título curto e claro do gráfico em português (até 80 caracteres); null se não houver gráfico.")
    meta: Optional[float] = Field(..., description="Valor-alvo, somente se o usuário informou uma meta (na unidade da coluna); senão null.")
    horizonte: int = Field(..., description="Quantos períodos à frente projetar (1 a 6); use 1 se não se aplicar.")

    @field_validator("sql_query")
    @classmethod
    def _sql_texto(cls, valor: str) -> str:
        return (valor or "").strip()

    @field_validator("titulo_grafico")
    @classmethod
    def _titulo(cls, valor: Optional[str]) -> Optional[str]:
        if valor is None:
            return None
        valor = re.sub(r"\s+", " ", re.sub(r"[\x00-\x1f<>`]", "", valor)).strip()
        return valor[:80] or None

    @field_validator("horizonte")
    @classmethod
    def _horizonte(cls, valor: int) -> int:
        return min(max(int(valor), 1), 6)

    @model_validator(mode="after")
    def _coerencia(self) -> "PlanoConsulta":
        if self.tipo_solicitacao == "banco_dados" and not self.sql_query:
            raise ValueError("consulta ao banco sem SQL")
        if self.tipo_solicitacao != "banco_dados":
            # gráficos e análises só existem sobre dados do banco
            self.grafico = "nenhum"
            self.analise = "nenhuma"
        if self.analise == "probabilidade_meta" and (self.meta is None or not math.isfinite(self.meta)):
            raise ValueError("probabilidade de meta sem meta informada")
        return self


class RespostaTexto(BaseModel):
    """Saída da 2ª chamada ao LLM: só o texto. Números e gráficos vêm do código."""

    texto_resposta: str = Field(..., description="Resposta executiva em tom Jarvis, até 1.200 caracteres, terminando com a palavra 'senhor'.")

    @field_validator("texto_resposta")
    @classmethod
    def _tamanho(cls, valor: str) -> str:
        if not valor or not valor.strip():
            raise ValueError("resposta vazia")
        if len(valor) > 3500:
            raise ValueError("resposta acima de 3.500 caracteres")
        return valor


class DadosGrafico(BaseModel):
    """Dados efetivamente plotados — montados pelo código a partir do resultado da consulta."""

    tipo: Literal["barra", "linha", "pizza", "projecao", "intervalo"]
    titulo: str = Field(..., min_length=1, max_length=120)
    rotulos: List[str] = Field(..., min_length=1, max_length=40)
    valores: List[float] = Field(..., min_length=1, max_length=40)
    inferior: Optional[List[float]] = None
    superior: Optional[List[float]] = None
    rotulo_eixo_y: str = Field("Valor", max_length=60)
    rodape: str = Field("Fonte: banco corporativo (sandbox_jarvis.db)", max_length=160)
    estimativa: bool = False

    @field_validator("rotulos")
    @classmethod
    def _rotulos(cls, valores: List[str]) -> List[str]:
        limpos = [str(v).strip()[:40] or "—" for v in valores]
        return limpos

    @model_validator(mode="after")
    def _consistencia(self) -> "DadosGrafico":
        n = len(self.valores)
        if len(self.rotulos) != n:
            raise ValueError(f"rótulos ({len(self.rotulos)}) e valores ({n}) têm tamanhos diferentes")
        for nome, serie in (("valores", self.valores), ("inferior", self.inferior), ("superior", self.superior)):
            if serie is None:
                continue
            if len(serie) != n:
                raise ValueError(f"{nome} com tamanho diferente dos rótulos")
            if not all(math.isfinite(v) for v in serie):
                raise ValueError(f"{nome} contém NaN ou infinito")
        if self.tipo == "pizza":
            if n < 2:
                raise ValueError("pizza exige pelo menos 2 fatias")
            if any(v < 0 for v in self.valores):
                raise ValueError("pizza não aceita valores negativos")
            if sum(self.valores) <= 0:
                raise ValueError("pizza com soma zero")
        if self.tipo in ("projecao", "intervalo") and (self.inferior is None or self.superior is None):
            raise ValueError("gráfico de incerteza exige limites inferior e superior")
        return self
