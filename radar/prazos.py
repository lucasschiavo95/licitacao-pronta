"""Dias úteis e prazos legais (Lei 14.133/2021, art. 164)."""
from datetime import date, timedelta
from functools import lru_cache

FIXOS = [(1, 1), (4, 21), (5, 1), (9, 7), (10, 12), (11, 2), (11, 15), (11, 20), (12, 25)]


def _pascoa(ano):
    a, b, c = ano % 19, ano // 100, ano % 100
    d, e = divmod(b, 4)
    g = (8 * b + 13) // 25
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    mes, dia = divmod(h + l - 7 * m + 114, 31)
    return date(ano, mes, dia + 1)


@lru_cache
def feriados(ano):
    return frozenset([date(ano, m, d) for m, d in FIXOS] + [_pascoa(ano) - timedelta(days=2)])



def locais(uf, municipio, ano):
    """Feriados do estado e da cidade do órgão. Por enquanto, só os do Rio de Janeiro."""
    if uf != "RJ":
        return frozenset()
    capital = [date(ano, 1, 20)] if municipio == "Rio de Janeiro" else []
    return frozenset([_pascoa(ano) - timedelta(days=47), date(ano, 4, 23), *capital])  # terça de Carnaval e São Jorge; São Sebastião


def util(d, extras=()):
    return d.weekday() < 5 and d not in feriados(d.year) and d not in extras


def recuar_uteis(d, n, extras=()):
    while n:
        d -= timedelta(days=1)
        if util(d, extras):
            n -= 1
    return d


def uteis_entre(inicio, fim, extras=()):
    """Dias úteis depois de inicio e antes de fim."""
    n, d = 0, inicio + timedelta(days=1)
    while d < fim:
        n += util(d, extras)
        d += timedelta(days=1)
    return n


def limite_perguntas(sessao, extras=()):
    """Último dia para impugnar ou pedir esclarecimento: 3 dias úteis antes da abertura."""
    return recuar_uteis(sessao, 3, extras)
