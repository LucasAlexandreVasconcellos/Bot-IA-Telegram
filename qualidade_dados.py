"""
Camada defensiva de qualidade de dados do Jarvis.
Python 3.10+ | SQLite / Postgres | sem dependências externas.
"""
from __future__ import annotations

import logging
import math
import re
import unicodedata
from collections.abc import Mapping
from datetime import date, datetime
from typing import Any

logger = logging.getLogger("jarvis.qualidade")

METRICAS_COM_NEGATIVO_PERMITIDO = {
    "estorno", "ajuste", "devolução", "devolucao", "reembolso", "desconto",
}
TIPOS_PERIODO_VALIDOS = {
    "diario", "diário", "semanal", "mensal", "trimestral", "semestral", "anual"
}
ANO_MINIMO, ANO_MAXIMO = 2000, 2100
VALOR_MAXIMO_PLAUSIVEL = 1e12
CAMPOS_OBRIGATORIOS = ("departamento", "metrica", "tipo_periodo", "periodo")
LIMITE_LINHAS_CONTEXTO_IA = 200

_MARCADORES_MOJIBAKE = ("Ã", "Â", "â€", "ï»¿")
_CONTROLE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def corrigir_texto(valor: Any) -> tuple[str | None, list[str]]:
    problemas: list[str] = []
    if valor is None:
        return None, ["texto_nulo"]

    if isinstance(valor, (bytes, bytearray, memoryview)):
        bruto = bytes(valor)
        try:
            texto = bruto.decode("utf-8")
        except UnicodeDecodeError:
            try:
                texto = bruto.decode("cp1252")
                problemas.append("bytes_decodificados_cp1252")
            except UnicodeDecodeError:
                texto = bruto.decode("utf-8", errors="replace")
                problemas.append("bytes_utf8_invalidos")
    else:
        texto = str(valor)

    for _ in range(2):
        if not any(m in texto for m in _MARCADORES_MOJIBAKE):
            break
        corrigido = None
        for codec in ("latin-1", "cp1252"):
            try:
                corrigido = texto.encode(codec).decode("utf-8")
                break
            except (UnicodeEncodeError, UnicodeDecodeError):
                continue
        if corrigido is None or corrigido == texto:
            break
        texto = corrigido
        if "codificacao_corrigida" not in problemas:
            problemas.append("codificacao_corrigida")

    texto = texto.lstrip("\ufeff")
    if _CONTROLE.search(texto):
        texto = _CONTROLE.sub("", texto)
        problemas.append("caracteres_controle_removidos")
    texto = re.sub(r"\s+", " ", unicodedata.normalize("NFC", texto)).strip()

    if "\ufffd" in texto:
        problemas.append("caracteres_substituicao_presentes")
    if not texto:
        return None, problemas + ["texto_vazio"]
    return texto, problemas


_RE_ISO = re.compile(r"(\d{4})-(\d{2})-(\d{2})")
_RE_ISO_HORA = re.compile(r"(\d{4})-(\d{2})-(\d{2})[T ]\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:?\d{2})?")
_RE_BR = re.compile(r"(\d{2})[/.-](\d{2})[/.-](\d{4})")
_RE_AAAA_BARRA = re.compile(r"(\d{4})/(\d{2})/(\d{2})")


def validar_data(valor: Any) -> tuple[str | None, list[str]]:
    if isinstance(valor, datetime):
        valor = valor.date()
    if isinstance(valor, date):
        valor = valor.isoformat()

    if valor is None or str(valor).strip() == "":
        return None, ["data_ausente"]

    texto = str(valor).strip()
    avisos: list[str] = []

    if _RE_ISO.fullmatch(texto):
        ano, mes, dia = map(int, texto.split("-"))
    elif (m := _RE_ISO_HORA.fullmatch(texto)):
        ano, mes, dia = int(m[1]), int(m[2]), int(m[3])
        avisos.append("data_formato_convertido")
    elif (m := _RE_BR.fullmatch(texto)):
        dia, mes, ano = int(m[1]), int(m[2]), int(m[3])
        avisos.append("data_formato_convertido")
    elif (m := _RE_AAAA_BARRA.fullmatch(texto)):
        ano, mes, dia = int(m[1]), int(m[2]), int(m[3])
        avisos.append("data_formato_convertido")
    else:
        return None, ["data_formato_invalido"]

    try:
        data = date(ano, mes, dia)
    except ValueError:
        return None, ["data_invalida"]

    if not (ANO_MINIMO <= data.year <= ANO_MAXIMO):
        return None, ["data_fora_do_intervalo"]
    return data.isoformat(), avisos


def _numero_de_texto(texto: str) -> tuple[float | None, bool]:
    s = re.sub(r"^(R\$|\$)\s*", "", texto.strip(), flags=re.IGNORECASE)
    s = re.sub(r"[\s\u00a0]", "", s)
    if not s or "_" in s:
        return None, False
    try:
        return float(s), False
    except ValueError:
        pass

    if "," in s and "." in s:
        if s.rfind(",") > s.rfind("."):
            s = s.replace(".", "").replace(",", ".")
        else:
            s = s.replace(",", "")
    elif "," in s:
        if s.count(",") != 1:
            return None, False
        s = s.replace(",", ".")
    elif s.count(".") > 1:
        if not re.fullmatch(r"[+-]?\d{1,3}(\.\d{3})+", s):
            return None, False
        s = s.replace(".", "")

    if not re.fullmatch(r"[+-]?\d+(\.\d+)?", s):
        return None, False
    return float(s), True


def validar_numero(valor: Any) -> tuple[float | None, list[str]]:
    if valor is None or (isinstance(valor, (str, bytes)) and not valor.strip()):
        return None, ["valor_ausente"]
    if isinstance(valor, bool):
        return None, ["valor_nao_numerico"]

    avisos: list[str] = []
    if isinstance(valor, (int, float)):
        numero = float(valor)
    else:
        if isinstance(valor, (bytes, bytearray)):
            valor = bytes(valor).decode("utf-8", errors="replace")
        numero, convertido = _numero_de_texto(str(valor))
        if numero is None:
            return None, ["valor_nao_numerico"]
        if convertido:
            avisos.append("valor_formato_convertido")

    if not math.isfinite(numero):
        return None, ["valor_nao_finito"]
    return numero, avisos


def tratar_registro(registro: Mapping[str, Any]) -> dict[str, Any]:
    resultado = dict(registro)
    problemas: list[str] = []

    for campo in ("departamento", "metrica", "tipo_periodo"):
        texto, erros = corrigir_texto(resultado.get(campo))
        resultado[campo] = texto
        problemas.extend(f"{campo}:{e}" for e in erros)

    if resultado.get("tipo_periodo"):
        resultado["tipo_periodo"] = resultado["tipo_periodo"].lower()
        if resultado["tipo_periodo"] not in TIPOS_PERIODO_VALIDOS:
            problemas.append("tipo_periodo:valor_desconhecido")

    periodo_bruto = resultado.get("periodo")
    if isinstance(periodo_bruto, (bytes, bytearray)):
        periodo_bruto, _ = corrigir_texto(periodo_bruto)
    periodo, erros = validar_data(periodo_bruto)
    resultado["periodo"] = periodo
    problemas.extend(f"periodo:{e}" for e in erros)

    valor, erros = validar_numero(resultado.get("valor_monetario"))
    resultado["valor_monetario"] = valor
    problemas.extend(f"valor_monetario:{e}" for e in erros)

    variacao, erros = validar_numero(resultado.get("variacao"))
    resultado["variacao"] = variacao
    problemas.extend(f"variacao:{e}" for e in erros)

    bloqueios: list[str] = []
    if any("caracteres_substituicao_presentes" in p or "bytes_utf8_invalidos" in p for p in problemas):
        bloqueios.append("texto_irrecuperavel")
    if valor is not None:
        if abs(valor) > VALOR_MAXIMO_PLAUSIVEL:
            problemas.append("valor_monetario:fora_do_intervalo_plausivel")
            bloqueios.append("valor_fora_do_intervalo")
        elif valor < 0:
            metrica = (resultado.get("metrica") or "").casefold()
            if metrica in METRICAS_COM_NEGATIVO_PERMITIDO:
                problemas.append("valor_monetario:negativo_permitido_pela_metrica")
            else:
                problemas.append("valor_monetario:negativo_anomalo")
                bloqueios.append("valor_negativo")

    faltantes = [c for c in CAMPOS_OBRIGATORIOS if not resultado.get(c)]
    if faltantes:
        problemas.append("campos_obrigatorios_ausentes:" + ",".join(faltantes))

    resultado["problemas_qualidade"] = problemas
    resultado["utilizavel"] = not faltantes and not bloqueios and valor is not None
    return resultado


# ---------------------------------------------------------------------------
# Sanitização de resultados de consulta, ciente das colunas (usada pelo bot)
# ---------------------------------------------------------------------------
COLUNAS_NUMERICAS = {"valor_monetario", "valor_venda", "valor", "variacao", "ano", "id"}
COLUNAS_VARIACAO = {"variacao"}  # variação pode ser negativa
COLUNAS_INTEIRAS = {"ano", "id"}
COLUNAS_TEXTO_OBRIGATORIAS = {"departamento", "metrica", "periodo", "tipo_periodo", "loja", "linha_produto", "mes"}
COLUNAS_VALOR_OBRIGATORIAS = {"valor_monetario", "valor_venda", "valor"}
# Métricas em que valor negativo é legítimo (prejuízo, estorno etc.)
PALAVRAS_NEGATIVO_PERMITIDO = (
    "estorno", "devolu", "ajuste", "reembolso", "desconto", "lucro", "ebitda", "resultado", "margem", "prejuizo", "prejuízo",
)
VARIACAO_MAXIMA_PLAUSIVEL = 10_000.0  # em %

_MESES = "janeiro|fevereiro|março|marco|abril|maio|junho|julho|agosto|setembro|outubro|novembro|dezembro"
_MESES_ABREV = "jan|fev|mar|abr|mai|jun|jul|ago|set|out|nov|dez"
_RE_PERIODO = [
    re.compile(r"(19|20|21)\d{2}"),
    re.compile(rf"(?i)({_MESES})/(19|20|21)\d{{2}}"),
    re.compile(rf"(?i)semana [1-5] - ({_MESES_ABREV})/(19|20|21)\d{{2}}"),
    re.compile(r"(?i)(t|q)[1-4]/(19|20|21)\d{2}"),
]


def periodo_valido(texto: str) -> bool:
    texto = texto.strip()
    if any(p.fullmatch(texto) for p in _RE_PERIODO):
        return True
    data, erros = validar_data(texto)
    return data is not None


def _negativo_permitido(registro: Mapping[str, Any], coluna: str) -> bool:
    if coluna in COLUNAS_VARIACAO:
        return True
    metrica = registro.get("metrica") or registro.get("linha_produto") or ""
    if isinstance(metrica, (bytes, bytearray)):
        metrica = bytes(metrica).decode("utf-8", "replace")
    metrica = str(metrica).casefold()
    return any(p in metrica for p in PALAVRAS_NEGATIVO_PERMITIDO)


def sanitizar_com_relatorio(linhas: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Valida cada linha conforme a coluna. Devolve (linhas_limpas, isolados_com_motivos).

    Regras: textos com codificação irrecuperável são isolados; colunas numéricas
    aceitam números ou textos numéricos (inclusive formato brasileiro), que são
    convertidos; valores não numéricos, infinitos ou implausíveis são isolados;
    negativo só é aceito em variação ou em métricas que o admitem; campos
    obrigatórios nulos ou vazios e períodos inválidos são isolados; inteiros
    continuam inteiros.
    """
    limpos: list[dict[str, Any]] = []
    isolados: list[dict[str, Any]] = []
    for indice, registro in enumerate(linhas):
        item: dict[str, Any] = {}
        motivos: list[str] = []
        avisos: list[str] = []
        for coluna, valor in registro.items():
            nome = str(coluna).lower()
            if nome in COLUNAS_NUMERICAS or (isinstance(valor, (int, float)) and not isinstance(valor, bool)):
                if valor is None:
                    if nome in COLUNAS_VALOR_OBRIGATORIAS:
                        motivos.append(f"{nome}:nulo")
                    item[coluna] = None
                    continue
                numero, erros = validar_numero(valor)
                if numero is None:
                    motivos.append(f"{nome}:{erros[0] if erros else 'invalido'}")
                    continue
                if "valor_formato_convertido" in erros:
                    avisos.append(f"{nome}:convertido_de_texto")
                limite = VARIACAO_MAXIMA_PLAUSIVEL if nome in COLUNAS_VARIACAO else VALOR_MAXIMO_PLAUSIVEL
                if abs(numero) > limite:
                    motivos.append(f"{nome}:fora_do_intervalo_plausivel")
                    continue
                if numero < 0 and not _negativo_permitido(registro, nome):
                    motivos.append(f"{nome}:negativo_nao_permitido")
                    continue
                if nome in COLUNAS_INTEIRAS or (isinstance(valor, int) and not isinstance(valor, bool)):
                    item[coluna] = int(numero) if float(numero).is_integer() else numero
                else:
                    item[coluna] = numero
            elif isinstance(valor, (str, bytes, bytearray)) or valor is None:
                texto, erros = corrigir_texto(valor)
                if any(e in ("bytes_utf8_invalidos", "caracteres_substituicao_presentes") for e in erros):
                    motivos.append(f"{nome}:texto_irrecuperavel")
                    continue
                if texto is None:
                    if nome in COLUNAS_TEXTO_OBRIGATORIAS:
                        motivos.append(f"{nome}:obrigatorio_ausente")
                    item[coluna] = None
                    continue
                if "codificacao_corrigida" in erros or "bytes_decodificados_cp1252" in erros:
                    avisos.append(f"{nome}:codificacao_corrigida")
                if nome in ("periodo", "mes") and not periodo_valido(texto):
                    motivos.append(f"{nome}:periodo_invalido")
                    continue
                item[coluna] = texto
            else:
                item[coluna] = valor
        if motivos:
            isolados.append({"indice": indice, "motivos": motivos})
            logger.info("registro isolado: indice=%s motivos=%s", indice, motivos)
        else:
            if avisos:
                logger.info("registro corrigido: indice=%s avisos=%s", indice, avisos)
            limpos.append(item)
    return limpos, isolados


def sanitizar_linhas_consulta(linhas: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], int]:
    """Compatibilidade: devolve (linhas_limpas, quantidade_isolada)."""
    limpos, isolados = sanitizar_com_relatorio(linhas)
    return limpos, len(isolados)
