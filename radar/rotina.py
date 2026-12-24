"""Rotina diária: atualiza todos os clientes e escreve um resumo só com o que mudou ou está vencendo."""
import re
from datetime import date, datetime, timedelta

from . import analise, prazos
from .texto import normalizar

ESQUEMA = """
create table if not exists vistos(cliente text, compra text, encerra text, versao text, decisao text,
  primary key(cliente, compra));
create table if not exists avisos_de_prazo(cliente text, compra text, dia text, primary key(cliente, compra, dia));
"""


def _limpo(s, n=160):
    """Texto de edital é de terceiros: sem marcação, sem menções e sem quebra de linha."""
    s = " ".join((s or "").split())
    s = s if len(s) <= n else s[:n].rsplit(" ", 1)[0] + " …"
    return re.sub(r"([\\`*_\[\]<>#|~!])", r"\\\1", s).replace("@", "@\u200b")


def _quando(iso):
    d = datetime.fromisoformat(iso)
    return f"{d:%d/%m} às {d.hour}h{d:%M}".removesuffix("00")


def _onde(e):
    """Órgão e cidade: dois editais podem ser da mesma cidade."""
    n = e["orgao"] if not e["unidade"] or re.match(r"(?i)prefeitura|munic|fundo|estado|governo", e["unidade"]) else e["unidade"]
    n = re.sub(r"\b(De|Da|Do|Das|Dos|E|Em)\b", lambda m: m[0].lower(), n.title()) if n.isupper() else n
    return n if normalizar(e["municipio"]) in normalizar(n) else f"{n}, {e['municipio']}"


def comparar(c, cliente, editais, hoje):
    """Separa novos, alterados e com prazo perto. Quem grava é `confirmar`."""
    c.executescript(ESQUEMA)
    antes = {x["compra"]: x for x in c.execute("select * from vistos where cliente=?", (cliente.slug,))}
    versoes = {e["id"]: c.execute("select atualizada from compras where id=?", (e["id"],)).fetchone()[0] for e in editais}
    avisados = {x[0] for x in c.execute("select compra from avisos_de_prazo where cliente=? and dia=?",
                                        (cliente.slug, hoje.isoformat()))}
    novos, mudaram, prazo = [], [], []
    for e in editais:
        v = antes.get(e["id"])
        # na véspera a sugestão vira "Descartar" por falta de tempo, mas quem já acompanhava ainda precisa do aviso
        acompanha = v and v["decisao"] != analise.DESCARTAR and e["uteis"] < 1
        if e["decisao"] != analise.DESCARTAR or acompanha:
            if not v or v["decisao"] == analise.DESCARTAR:
                novos.append(e)
            elif v["encerra"] != e["sessao"]:
                mudaram.append((e, f"a sessão mudou de {_quando(v['encerra'])} para {_quando(e['sessao'])}"))
            elif v["versao"] != versoes[e["id"]]:
                mudaram.append((e, "houve atualização no PNCP; confira se o edital mudou"))
            aviso = _prazo(e, hoje)
            if aviso and e not in novos and e["id"] not in avisados:
                prazo.append((e, aviso))
    abertos = {e["id"] for e in editais}
    sumiram = [k for k, v in antes.items() if k not in abertos and v["decisao"] != analise.DESCARTAR
               and v["encerra"][:10] > hoje.isoformat()]
    fora = []
    for k in sumiram:
        x = c.execute("select * from compras where id=?", (k,)).fetchone()
        if x:
            fora.append(x)
    return dict(novos=novos, mudaram=mudaram, prazo=prazo, fora=fora, versoes=versoes)


def _prazo(e, hoje):
    """Avisa um dia útil antes e no próprio dia, para não repetir todo dia."""
    amanha = hoje + timedelta(days=1)
    while not prazos.util(amanha):
        amanha += timedelta(days=1)
    perg, sessao = date.fromisoformat(e["perguntas"]), datetime.fromisoformat(e["sessao"]).date()
    for d, nome in ((sessao, "propostas"), (perg, "perguntas à prefeitura" if "PREFEITURA" in (e["orgao"] or "").upper() else "perguntas ao órgão")):
        if d == hoje:
            return f"{nome}: o prazo acaba hoje"
        if hoje < d <= amanha:
            return f"{nome}: o prazo acaba em {d:%d/%m}"
    return None


def confirmar(c, cliente, editais, m, hoje):
    """Grava o que foi visto. A sugestão antiga é mantida quando a nova só caiu por falta de tempo."""
    c.executescript(ESQUEMA)
    antes = dict(c.execute("select compra, decisao from vistos where cliente=?", (cliente.slug,)).fetchall())
    c.executemany("insert or ignore into avisos_de_prazo values(?,?,?)",
                  [(cliente.slug, e["id"], hoje.isoformat()) for e, _ in m["prazo"]])
    c.execute("delete from vistos where cliente=?", (cliente.slug,))
    c.executemany("insert into vistos values(?,?,?,?,?)",
                  [(cliente.slug, e["id"], e["sessao"], m["versoes"][e["id"]],
                    antes.get(e["id"], e["decisao"]) if e["uteis"] < 1 else e["decisao"]) for e in editais])
    c.commit()


def _linha(e, extra=None):
    dia = "seg. ter. qua. qui. sex. sáb. dom.".split()[datetime.fromisoformat(e["sessao"]).weekday()]
    prod = ", ".join(dict.fromkeys(i["produto"] for i in e["itens"]))
    faltam = sum(d["origem"] == "edital" and d["situacao"] in ("falta", "vence antes") for d in e["documentos"])
    partes = [f"- **{e['decisao']}: [{_limpo(_onde(e))}, {dia}, {_quando(e['sessao'])}]({e['link']})**",
              f"  {_limpo(prod)}. {_limpo(extra[0].upper() + extra[1:] if extra else e['motivo'], 260)}"
              + ("" if (extra or e["motivo"]).endswith(".") else ".")]
    if faltam and not extra:
        partes.append(f"  {faltam} {'documento citado falta ou vence' if faltam == 1 else 'documentos citados faltam ou vencem'} antes da sessão.")
    partes.append(f"  Número: `{e['id']}`")
    return "\n".join(partes)


def texto(cliente, m):
    b = []
    for titulo, itens in (("Novos", [(e, None) for e in m["novos"]]), ("Mudaram", m["mudaram"]), ("Prazo acabando", m["prazo"])):
        if itens:
            b.append(f"### {titulo}\n\n" + "\n".join(_linha(e, x) for e, x in itens))
    if m["fora"]:
        b.append("### Saíram da lista\n\nForam suspensos, encerrados ou alterados. Confira no PNCP.\n\n" + "\n".join(
            f"- [{_limpo(x['municipio'])}](https://pncp.gov.br/app/editais/{x['cnpj']}/{x['ano']}/{x['seq']}), `{x['id']}`" for x in m["fora"]))
    if not b:
        return ""
    return f"## {_limpo(cliente.nome)}\n\n" + (f"{_limpo(cliente.aviso, 400)}\n\n" if cliente.aviso else "") + "\n\n".join(b)


def titulo(ms, hoje):
    n, a, p = (sum(len(m[k]) for m in ms) for k in ("novos", "mudaram", "prazo"))
    p1 = [f"{n} {'edital novo' if n == 1 else 'editais novos'}"] if n else []
    p1 += [f"{a} {'mudou' if a == 1 else 'mudaram'}"] if a else []
    p1 += [f"{p} com prazo acabando"] if p else []
    return f"{hoje:%d/%m}: " + (", ".join(p1) or "editais saíram da lista")


def limpar(c, hoje):
    """Apaga os textos de editais encerrados há mais de 30 dias, para o banco não crescer sem fim."""
    v = (hoje - timedelta(days=30)).isoformat()
    for t in ("textos", "leituras"):
        c.execute(f"delete from {t} where compra in (select id from compras where encerra<?)", (v,))
    c.commit()
    c.execute("vacuum")
