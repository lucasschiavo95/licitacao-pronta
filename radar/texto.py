"""Normalização de textos, medidas e embalagens dos itens de licitação."""
import re
import unicodedata

EMBALAGENS = r"pacotes?|pcts?|pct|caixas?|cxs?|cx|fardos?|rolos?|kits?|embalage(?:m|ns)|envelopes?"
_MEDIDA = r"(?:m|cm|mm|ml|l|g|gr|kg|mg|m2|x|metros?|litros?|gramas?|micras?)\b"
_PACK = re.compile(
    rf"\b(?:{EMBALAGENS})\b\.?\s*(?:c/|com|contendo|de)?\s*(\d{{1,3}}(?:\.\d{{3}})+|\d{{1,5}})(?:,0+)?"
    rf"(?=\s*$|\s*[;.)]|\s*,(?!\d)|\s+(?!{_MEDIDA})[a-z])")
_UNIDADES = re.compile(r"^(un|und|unid|unidades?|folhas?|pecas?|pc|par|pares)\b")
_DIM = re.compile(r"(\d+(?:[.,]\d+)?)\s*(cm|mm|m)?\s*x\s*(\d+(?:[.,]\d+)?)\s*(cm|mm|m)?(?![a-z0-9])")


def normalizar(s):
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"\s+", " ", s).strip()


def _num(s):
    return float(s.replace(",", "."))


def medidas(texto):
    """Pares de medidas em centímetros, do menor para o maior lado."""
    saida = []
    for a, ua, b, ub in _DIM.findall(normalizar(texto)):
        a, b, u = _num(a), _num(b), ub or ua
        if not a or not b:
            continue
        if not u:
            u = "m" if max(a, b) <= 3 else "cm"
        f = {"m": 100, "cm": 1, "mm": 0.1}
        par = sorted((a * f[ua or u], b * f[ub or u]))
        saida.append((round(par[0], 1), round(par[1], 1)))
    return saida


def medida_compativel(a, b, tolerancia=0.10):
    """True se algum par coincide; None se falta medida em um dos lados."""
    if not a or not b:
        return None
    return any(all(abs(x - y) <= tolerancia * max(x, y) for x, y in zip(p, q)) for p in a for q in b)


def por_embalagem(unidade, descricao):
    """Quantas unidades há em cada unidade de fornecimento. None = não dá para saber."""
    u = normalizar(unidade)
    if _UNIDADES.match(u):
        return 1
    if not re.match(rf"^(?:{EMBALAGENS})\b", u):
        return None
    m = _PACK.search(u)
    if not m:
        m = _PACK.search(normalizar(descricao))
    if not m:
        return None
    n = int(m.group(1).replace(".", ""))
    return n or None


def numero(v):
    """Número de planilha ou digitado como texto: 7.5, "7,50", "R$ 1.234,56"."""
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = re.sub(r"[R$\s]", "", str(v))
    if re.fullmatch(r"\d{1,3}(\.\d{3})+(,\d+)?|\d+,\d+", s):
        s = s.replace(".", "").replace(",", ".")
    return float(s) if re.fullmatch(r"\d+(\.\d+)?", s) else None


def reais(v):
    if v is None:
        return "sem valor"
    return "R$ " + f"{v:,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")
