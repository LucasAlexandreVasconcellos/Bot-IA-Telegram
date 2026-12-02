"""Normalização de filtros de período e ordenação temporal para projeções."""
from __future__ import annotations
import re
import unicodedata
from datetime import date

MESES = ('Janeiro','Fevereiro','Março','Abril','Maio','Junho','Julho','Agosto','Setembro','Outubro','Novembro','Dezembro')


def normalizar(texto: str) -> str:
    return ''.join(c for c in unicodedata.normalize('NFD', texto.casefold()) if not unicodedata.combining(c))


def corrigir_filtro_periodo(sql: str) -> str:
    """Adiciona equivalência mês completo/abreviado em filtros LIKE positivos e simples.

    Não amplia filtros por ano, métrica ou granularidade; não altera a igualdade mensal.
    O agente revalida todo o SQL depois da transformação.
    """
    if not re.search(r"\btipo_periodo\s*=\s*'Semanal'", sql, re.I):
        return sql
    def trocar(m):
        coluna, inicio, mes, ano, fim = m.groups()
        for nome in MESES:
            curto = nome[:3]
            if normalizar(mes) in (normalizar(nome), normalizar(curto)) and nome != curto:
                # Mantém o recorte de ano e aceita os dois formatos canônicos.
                return f"({coluna} LIKE '{inicio}{curto}{ano or ''}{fim}' OR {coluna} LIKE '{inicio}{nome}{ano or ''}{fim}')"
        return m.group(0)
    return re.sub(r"(?<![\w.])((?:\w+\.)?periodo)\s+LIKE\s+'(%?)([A-Za-zÀ-ÿ]+)(/\d{4})?(%?)'", trocar, sql, flags=re.I)


def chave_periodo(rotulo: str) -> tuple[str, tuple[int, ...]]:
    s = normalizar(str(rotulo).strip())
    if re.fullmatch(r'\d{4}', s):
        return 'Anual', (int(s),)
    m = re.fullmatch(r'(?:semana\s+([1-5])\s*-\s*)?([a-z]+)/(\d{4})', s)
    if m:
        semana, mes, ano = m.groups()
        for i, nome in enumerate(MESES, 1):
            if mes in (normalizar(nome), normalizar(nome[:3])):
                return ('Semanal', (int(ano), i, int(semana))) if semana else ('Mensal', (int(ano), i))
    try:
        d = date.fromisoformat(s)
        return 'Diário', (d.toordinal(),)
    except ValueError:
        raise ValueError('a série precisa de datas ou períodos reconhecíveis, em uma única granularidade') from None


def ordenar_serie(pares: list[tuple[str, float]]) -> tuple[list[tuple[str, float]], str]:
    if len(pares) < 3:
        raise ValueError(f'são necessários pelo menos 3 valores válidos; há {len(pares)}')
    chaves = [(chave_periodo(r), r, v) for r, v in pares]
    tipos = {k[0] for k, _, _ in chaves}
    if len(tipos) != 1:
        raise ValueError('não é possível misturar granularidades em uma projeção')
    tipo = next(iter(tipos))
    chaves.sort(key=lambda item: item[0][1])
    datas = [k[1] for k, _, _ in chaves]
    if len(set(datas)) != len(datas):
        raise ValueError('há mais de um registro por período; filtre uma única série ou agregue os valores corretamente')
    # Impede que uma lacuna de vários meses seja tratada como um só passo de Monte Carlo.
    for a, b in zip(datas, datas[1:]):
        if tipo in ('Anual', 'Diário') and b[0] != a[0] + 1:
            raise ValueError('há lacunas no histórico; a projeção exige períodos consecutivos')
        if tipo == 'Mensal' and b[0]*12+b[1] != a[0]*12+a[1]+1:
            raise ValueError('há lacunas no histórico mensal')
        if tipo == 'Semanal':
            if a[:2] == b[:2] and b[2] != a[2]+1:
                raise ValueError('há lacunas no histórico semanal')
            if a[:2] != b[:2] and (b[0]*12+b[1] != a[0]*12+a[1]+1 or b[2] != 1 or a[2] not in (4,5)):
                raise ValueError('há lacunas no histórico semanal')
    return [(r,v) for _,r,v in chaves], tipo
