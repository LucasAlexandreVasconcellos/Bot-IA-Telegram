"""Validações de output do LLM antes da entrega no Telegram (complementa os guardrails de `schemas.py`).

- Todo número do texto precisa ter suporte nos dados (valor, total, média,
  diferença, variação, participação ou resultado estatístico), com tolerância
  só de arredondamento. Senão, a resposta é refeita ou substituída por uma
  resposta determinística montada a partir dos dados.
- Bloqueia vazamento do prompt (canário) e segredos.
- Corrige de forma determinística: terminação "senhor" e aviso de estimativa.
- Divide textos acima do limite do Telegram.
"""
from __future__ import annotations

import itertools
import math
import re
from dataclasses import dataclass, field
from typing import Any, Iterable

from jarvis_bot.gateway import CANARIO

_SEGREDOS = [
    re.compile(r"sk-[A-Za-z0-9_\-]{8,}"),
    re.compile(r"\b\d{6,12}:[A-Za-z0-9_\-]{30,}\b"),  # token de bot do Telegram
    re.compile(r"(?i)(api[_-]?key|token|senha|password)\s*[=:]\s*\S+"),
]


def mascarar(texto: str) -> str:
    for padrao in _SEGREDOS:
        texto = padrao.sub("[REDACTED]", texto)
    return texto

_MESES = "janeiro|fevereiro|março|marco|abril|maio|junho|julho|agosto|setembro|outubro|novembro|dezembro"
_MESES_ABREV = "jan|fev|mar|abr|mai|jun|jul|ago|set|out|nov|dez"
_REMOVER = [
    re.compile(rf"(?i)semana\s+\d\s*-\s*({_MESES_ABREV})/\d{{4}}"),
    re.compile(rf"(?i)\b({_MESES})(\s+de|/)\s*\d{{4}}"),
    re.compile(rf"(?i)\b({_MESES_ABREV})/\d{{4}}"),
    re.compile(r"\b\d{1,2}/\d{1,2}/\d{2,4}\b"),
    re.compile(r"\b(19|20|21)\d{2}\b"),
    re.compile(r"(?i)\bsemana\s+\d\b"),
    re.compile(r"(?i)\bP(10|50|90)\b"),
    re.compile(r"(?i)\bR0\d\b"),
]
_NUMERO = re.compile(r"[-+]?\d[\d.,]*\d|[-+]?\d")
_MAGNITUDE = re.compile(r"^\s*(mil\b|milh(ão|ao|ões|oes)\b|bilh(ão|ao|ões|oes)\b|tri(lh(ão|ao|ões|oes))?\b|mi\b|bi\b|%)", re.IGNORECASE)
_FATORES = {"mil": 1e3, "mi": 1e6, "bi": 1e9, "tr": 1e12}


@dataclass
class NumeroTexto:
    valor: float
    decimais: int
    trecho: str
    multiplicador: float = 1.0
    com_unidade: bool = False  # precedido de R$ ou seguido de %, mil, milhão, bilhão


@dataclass
class ResultadoValidacao:
    texto: str
    bloqueios: list[str] = field(default_factory=list)
    correcoes: list[str] = field(default_factory=list)
    sem_suporte: list[str] = field(default_factory=list)

    @property
    def aprovado(self) -> bool:
        return not self.bloqueios


def _interpretar(trecho: str) -> NumeroTexto | None:
    s = trecho.strip(".,")
    if not s or not re.search(r"\d", s):
        return None
    if "," in s and "." in s:
        if s.rfind(",") > s.rfind("."):
            inteiro, dec = s.replace(".", "").split(",", 1)
        else:
            inteiro, dec = s.replace(",", "").split(".", 1)
    elif "," in s:
        if s.count(",") > 1:
            return None
        inteiro, dec = s.split(",")
    elif "." in s:
        if re.fullmatch(r"[-+]?\d{1,3}(\.\d{3})+", s):
            inteiro, dec = s.replace(".", ""), ""
        elif s.count(".") == 1:
            inteiro, dec = s.split(".")
        else:
            return None
    else:
        inteiro, dec = s, ""
    try:
        valor = float(f"{inteiro}.{dec}" if dec else inteiro)
    except ValueError:
        return None
    return NumeroTexto(valor, len(dec), trecho)


def extrair_numeros(texto: str) -> list[NumeroTexto]:
    texto = texto.replace("−", "-").replace("–", "-")
    for padrao in _REMOVER:
        texto = padrao.sub(" ", texto)
    numeros = []
    for m in _NUMERO.finditer(texto):
        n = _interpretar(m.group(0))
        if n is None:
            continue
        depois = _MAGNITUDE.match(texto[m.end():m.end() + 14])
        antes = texto[max(0, m.start() - 4):m.start()]
        if depois:
            palavra = depois.group(1).lower()
            if palavra != "%":
                n.multiplicador = _FATORES["mil"] if palavra == "mil" else _FATORES[palavra[:2]]
            n.com_unidade = True
        if "R$" in antes or "$" in antes:
            n.com_unidade = True
        numeros.append(n)
    return numeros


def _folhas_numericas(obj: Any) -> Iterable[float]:
    if isinstance(obj, bool) or obj is None:
        return
    if isinstance(obj, (int, float)):
        if math.isfinite(obj):
            yield float(obj)
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from _folhas_numericas(v)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            yield from _folhas_numericas(v)


def numeros_permitidos(contexto: dict[str, Any]) -> list[float]:
    base = list(_folhas_numericas(contexto))
    linhas = contexto.get("dados") or contexto.get("linhas") or []
    derivados: list[float] = []
    if linhas:
        colunas = [c for c in linhas[0] if all(isinstance(l.get(c), (int, float)) and not isinstance(l.get(c), bool) for l in linhas)]
        for c in colunas:
            vals = [float(l[c]) for l in linhas]
            soma = sum(vals)
            derivados += [soma, soma / len(vals), min(vals), max(vals), float(len(vals))]
            if soma:
                derivados += [v / soma * 100 for v in vals]
            if len(vals) <= 40:
                for a, b in itertools.permutations(vals, 2):
                    derivados.append(a - b)
                    if b:
                        derivados.append((a / b - 1) * 100)
                        derivados.append(a / b)
    # mudanças de escala (fração→%, milhões→unidades, mil) só sobre os valores originais,
    # para não inflar o conjunto de números aceitos por coincidência
    escalas = []
    for v in base:
        escalas += [v * 100, v * 1e6, v / 1000, v / 1e6, v * 1000]
    return [abs(v) for v in base + derivados + escalas]


def _suportado(n: NumeroTexto, permitidos: list[float]) -> bool:
    if n.decimais == 0 and abs(n.valor) <= 12 and not n.com_unidade:
        return True  # contagens, passos e horizontes pequenos ("4 semanas", "2 períodos")
    # Nenhuma coluna guarda valores em bilhões: "1 bilhão" só vale se 1e9 tiver suporte.
    # Em milhões/mil, aceita o valor como está (valor_monetario já é R$ milhões) ou escalado.
    candidatos = set() if n.multiplicador >= 1e9 else {abs(n.valor)}
    if n.multiplicador != 1.0:
        candidatos.add(abs(n.valor) * n.multiplicador)
    for x in candidatos:
        escala = n.multiplicador if x != abs(n.valor) else 1.0
        tolerancia = (0.5 * 10 ** (-n.decimais)) * escala + 1e-9
        if any(abs(p - x) <= tolerancia for p in permitidos):
            return True
    return False


def validar_resposta(texto: str, contexto: dict[str, Any], tipo_solicitacao: str) -> ResultadoValidacao:
    """Confere o texto do LLM. Números só são exigidos com suporte nas consultas corporativas
    (`banco_dados`); temas externos seguem a regra de estimativa rotulada do agente (PEND-02)."""
    res = ResultadoValidacao(texto=(texto or "").strip())
    if not res.texto:
        res.bloqueios.append("texto_vazio")
        return res
    if CANARIO in res.texto or "jarvis-prompt-" in res.texto.lower():
        res.bloqueios.append("vazamento_prompt")
    mascarado = mascarar(res.texto)
    if mascarado != res.texto:
        res.bloqueios.append("segredo")
        res.texto = mascarado
    if tipo_solicitacao == "banco_dados":
        permitidos = numeros_permitidos(contexto)
        for n in extrair_numeros(res.texto):
            if not _suportado(n, permitidos):
                res.sem_suporte.append(n.trecho)
        if res.sem_suporte:
            res.bloqueios.append("numeros_sem_suporte")
    analise = contexto.get("analise") or {}
    if isinstance(analise, dict) and analise.get("estimativa") and "estimativ" not in res.texto.lower():
        corpo = re.sub(r"(?i)[,\s]*senhor[\s.!…]*$", "", res.texto).rstrip(" .")
        res.texto = corpo + ". Atenção: trata-se de uma estimativa probabilística, não de dados reais, senhor."
        res.correcoes.append("aviso_estimativa")
    return res


def valores_suportados(valores: Iterable[float], contexto: dict[str, Any]) -> bool:
    """True se cada valor de um gráfico proposto pelo LLM é um valor da consulta (ou seu total/média).
    Critério mais estrito que o do texto: gráfico não aceita diferenças, razões nem mudanças de escala."""
    linhas = contexto.get("dados") or []
    aceitos: list[float] = []
    if linhas:
        for c in linhas[0]:
            vals = [l.get(c) for l in linhas]
            if all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in vals):
                vals = [float(v) for v in vals]
                aceitos += vals + [sum(vals), sum(vals) / len(vals)]
    return all(any(abs(a - float(v)) <= 1e-6 * max(1.0, abs(a)) for a in aceitos) for v in valores)


# ---------------------------------------------------------------- resposta segura


def fmt(valor: Any) -> str:
    if isinstance(valor, bool) or not isinstance(valor, (int, float)):
        return str(valor)
    if float(valor).is_integer() and abs(valor) >= 1000:
        return f"{valor:,.0f}".replace(",", ".")
    texto = f"{valor:,.4f}".rstrip("0").rstrip(".")
    return texto.replace(",", "X").replace(".", ",").replace("X", ".")


def resposta_segura(contexto: dict[str, Any]) -> str:
    """Resposta determinística, montada só com os dados, usada quando o texto do LLM é reprovado."""
    status = contexto.get("status")
    if status == "vazio":
        f = contexto.get("filtros_disponiveis") or {}
        partes = [f"{k.replace('_', ' ')}: {', '.join(map(str, v))}" for k, v in f.items() if isinstance(v, list) and v]
        texto = "Não há registros na base corporativa para o recorte solicitado"
        return texto + (". Dados disponíveis — " + "; ".join(partes) if partes else "") + ", senhor."
    if status == "isolado_qualidade":
        return ("Existem registros para esse recorte, mas foram retidos preventivamente pela camada de "
                "qualidade de dados, senhor.")
    linhas = contexto.get("dados") or []
    if not linhas:
        return "Não consegui confirmar esses números na base corporativa no momento, senhor."
    corpo = ["• " + "; ".join(f"{k}: {fmt(v)}" for k, v in linha.items() if k != "id") for linha in linhas[:10]]
    texto = f"Encontrei {len(linhas)} registro(s) na base corporativa:\n" + "\n".join(corpo)
    if len(linhas) > 10:
        texto += f"\n(+{len(linhas) - 10} registros)"
    analise = contexto.get("analise")
    if isinstance(analise, dict) and analise.get("resumo"):
        texto += f"\nAnálise ({analise.get('metodo')}; n={analise.get('n')}): " + "; ".join(
            f"{k}: {fmt(v)}" for k, v in analise["resumo"].items() if not isinstance(v, (list, dict)))
        if analise.get("estimativa"):
            texto += " — estimativa probabilística, não dado real"
    return texto + "\nValores exatamente como constam na base, senhor."
