"""Perfil do cliente: o que ele vende, por quanto, onde entrega e que documentos tem."""
import json
import re
from datetime import date
from pathlib import Path

from .texto import medida_compativel, medidas, normalizar


INICIO = 60  # caracteres


def _palavras(termo):
    """"10 ml" e "nº 16" viram uma palavra só, porque o número sozinho apareceria em qualquer lugar do texto."""
    t = re.sub(r"\b(\d+(?:[.,]\d+)?) ?(ml|litros?|l)\b", r"\1\2", normalizar(termo))
    return re.sub(r"\b(?:numero|no|nr|n)[.:]? ?(\d+)\b", r"no\1", t).split()


def _padrao(p):
    """Como procurar cada palavra. O PNCP escreve "10 ml" e também "capacidade: 10"; "nº 16" e também "nr 16" ou "calibre 16"."""
    if m := re.fullmatch(r"(\d+(?:[.,]\d+)?)(ml|l|litros?)", p):
        n, ml = float(m[1].replace(",", ".")), m[2] == "ml"
        v = [f"{re.escape(m[1])} ?" + ("ml" if ml else r"l(?:itros?)?")]
        if not ml:
            v.append(rf"{n * 1000:g} ?ml")
        elif n >= 1000:
            v.append(rf"{n / 1000:g}".replace(".", "[.,]") + r" ?l(?:itros?)?")
        return re.compile(rf"(?<![\d.,])(?:{'|'.join(v)})\b" + (rf"|\bcapacidade\D{{0,12}}{re.escape(m[1])}(?![\d.,]*\d)(?! ?l)" if ml else ""))
    if m := re.fullmatch(r"no(\d+)", p):
        return re.compile(rf"\b(?:numero|no|nr|n|calibre|fr)[.:]?\s?0?{m[1]}\b|(?<![\d.,])0?{m[1]} ?(?:fr|ch|g)\b")
    return re.compile(r"\b" + re.escape(p) + (r"(?![.,]?\d)" if p[-1].isdigit() else ""))  # 10 não é 100 nem 10,5


class PerfilInvalido(ValueError):
    pass


class Produto:
    def __init__(self, d):
        self.nome = d["nome"]
        self.custo = d.get("custo")
        self.vendeu_por = d.get("vendeu_por")  # preço por unidade da última venda pública conhecida: {preco, data, municipio}
        self.medidas = medidas(" ; ".join(d.get("medidas", [])))
        self._termos = [[_padrao(p) for p in _palavras(t)] for t in d["termos"]]
        # "não estéril" não pode acionar a exclusão de "estéril"
        # "excluir" compara palavras inteiras; termine com * para aceitar qualquer final (plumbifer*)
        self._excluir = [re.compile(r"(?<!nao )(?<!sem )\b" + re.escape(t.rstrip("*")) + ("" if t.endswith("*") else r"(?:e?s)?\b"))
                         for t in map(normalizar, d.get("excluir", []))]

    def perto(self, texto):
        """Quantas palavras do melhor termo aparecem, para mostrar o que quase combinou. Zero se nem a primeira aparece."""
        return max((sum(bool(r.search(texto)) for r in t) for t in self._termos if t[0].search(texto[:INICIO])), default=0)

    def casa(self, texto):
        """texto já normalizado. Todas as palavras de um termo precisam aparecer, e a primeira logo no começo,
        porque é ali que o PNCP diz o que é o item; o resto costuma ser característica ou acessório."""
        if any(r.search(texto) for r in self._excluir):
            return False
        if not any(t[0].search(texto[:INICIO]) and all(r.search(texto) for r in t) for t in self._termos):
            return False
        return not self.medidas or medida_compativel(self.medidas, medidas(texto)) is True


class Cliente:
    def __init__(self, d, slug):
        faltam = [k for k in ("nome", "ufs", "produtos") if not d.get(k)]
        if faltam:
            raise PerfilInvalido(f"{slug}: falta preencher {', '.join(faltam)}")
        for p in d["produtos"]:
            if not p.get("nome") or not p.get("termos"):
                raise PerfilInvalido(f"{slug}: cada produto precisa de nome e termos")
            v = p.get("vendeu_por")
            if v is not None and not (v.get("preco") or 0) > 0:
                raise PerfilInvalido(f"{slug}: vendeu_por de {p['nome']} precisa de um preço maior que zero")
            if p.get("custo") is not None and not p["custo"] > 0:
                raise PerfilInvalido(f"{slug}: custo de {p['nome']} precisa ser maior que zero")
        self.slug, self.nome, self.ufs = slug, d["nome"], d["ufs"]
        self.ficticio = bool(d.get("ficticio"))
        self.aviso = d.get("aviso") or ("Cliente de demonstração: custos e documentos são inventados." if self.ficticio else "")
        self.empresa = d.get("empresa") or {}  # razão social, CNPJ e contatos, só para a proposta
        self.porte = d.get("porte", "ME/EPP")
        self.margem = d.get("margem_minima", 0.2)
        if not 0 <= self.margem < 1:
            raise PerfilInvalido(f"{slug}: margem_minima deve ficar entre 0 e 1 (0.2 = 20%)")
        self.ignorar = {normalizar(m) for m in d.get("municipios_ignorados", [])}
        self.produtos = [Produto(p) for p in d["produtos"]]
        self.objeto = [normalizar(t) for t in d.get("termos_objeto", [])]
        self.documentos = d.get("documentos")  # None = ainda não perguntamos, diferente de "não tem"
        for x in self.documentos or []:
            if x.get("validade"):
                try:
                    date.fromisoformat(x["validade"])
                except ValueError:
                    raise PerfilInvalido(f"{slug}: validade de {x.get('tipo')} deve ser AAAA-MM-DD")

    def produto_de(self, texto):
        servem = [p for p in self.produtos if p.casa(texto)]
        if len(servem) > 1 and all(p.medidas for p in servem):  # 90 x 90 e 100 x 100 cabem na mesma tolerância
            for x, y in medidas(texto):  # a primeira medida citada é a do item; as seguintes costumam ser sobra de outro texto
                d = {id(p): min(abs(a - x) + abs(b - y) for a, b in p.medidas) for p in servem}
                perto = [p for p in servem if medida_compativel(p.medidas, [(x, y)])]
                if perto:
                    return min(perto, key=lambda p: d[id(p)])
        return servem[0] if servem else None

    def objeto_interessa(self, objeto):
        o = normalizar(objeto)
        return not self.objeto or any(t in o for t in self.objeto)


def carregar(slug, pasta="clientes"):
    p = Path(pasta) / f"{slug}.json"
    if not p.exists():
        raise PerfilInvalido(f"não achei {p}")
    try:
        return Cliente(json.loads(p.read_text(encoding="utf-8")), slug)
    except json.JSONDecodeError as e:
        raise PerfilInvalido(f"{p}: erro de JSON na linha {e.lineno}")
