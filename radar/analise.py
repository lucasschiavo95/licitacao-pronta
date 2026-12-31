"""Cruza editais abertos com o cliente e sugere o que fazer, dizendo por quê."""
import json
from datetime import datetime, timedelta, timezone

from . import documentos, edital, precos, prazos
from .pncp import link
from .texto import medida_compativel, medidas, normalizar, por_embalagem, reais

DISPUTAR, AVALIAR, DESCARTAR = "Disputar", "Avaliar", "Descartar"


ESTRANHO = 5  # teto muito acima do custo costuma ser caixa cadastrada como unidade, ou outro produto


def _sem_custo(teto, v):
    """Sem o custo, o que dá para dizer é como o teto se compara à última venda pública da empresa."""
    if not v:
        return "Falta o custo deste produto no perfil do cliente."
    d = teto / v["preco"] - 1
    como = (f"{d:.0%} acima" if d >= 0.01 else f"{-d:.0%} abaixo" if d <= -0.01 else "igual")
    onde = f"{v['municipio']}, {v['data'][5:7]}/{v['data'][:4]}" if v.get("municipio") and v.get("data") else "última venda"
    s = f"Teto {como} {'ao' if como == 'igual' else 'do'} preço que a empresa já praticou: {reais(v['preco'])} ({onde})."
    return s + (" A diferença é grande: confira se é o mesmo produto." if d > ESTRANHO - 1 or d < -0.8 else " Falta o custo para decidir.")


def _item(x, cliente, base, compra):
    p = cliente.produto_de(normalizar(x["descricao"]))
    if not p:
        return None
    sigiloso = bool(x["sigiloso"]) or not x["unitario"]
    n = por_embalagem(x["unidade"], x["descricao"])
    teto = None if sigiloso or not n else x["unitario"] / n
    exclusivo_fora = x["beneficio"] in (1, 3) and cliente.porte != "ME/EPP"
    margem = (teto - p.custo) / teto if teto and p.custo else None
    ref = precos.resumo(base[p.nome], x["descricao"], compra)
    if exclusivo_fora:
        s, motivo = "fora", "Reservado a ME e EPP."
    elif sigiloso:
        s, motivo = "conferir", "O orçamento é sigiloso ou não foi informado."
    elif not n:
        s, motivo = "conferir", f"O PNCP não diz quantas unidades há em cada {normalizar(x['unidade']).removesuffix(' un') or 'embalagem'}."
    elif margem is None:
        s, motivo = "conferir", _sem_custo(teto, p.vendeu_por)
    elif teto > ESTRANHO * p.custo:
        s, motivo = "conferir", (f"O teto é {teto / p.custo:.0f} vezes o seu custo. Confira se a unidade é mesmo "
                                 "uma peça e se o produto é o mesmo.")
    elif round(margem, 9) < cliente.margem:  # sobra exata não é recusada por arredondamento
        s, motivo = "fora", (f"O teto fica abaixo do custo de {reais(p.custo)}." if margem < 0 else
                             f"Sobram {margem:.0%} no teto, menos que o mínimo de {cliente.margem:.0%}.")
    else:
        s, motivo = "cabe", f"Sobram até {margem:.0%} entre o custo e o teto."
        if ref and ref["mediana"] <= p.custo:
            s, motivo = "conferir", f"O teto cabe, mas outros venceram perto de {reais(ref['mediana'])}, abaixo do seu custo."
    return dict(n=x["n"], produto=p.nome, descricao=x["descricao"], qtd=x["qtd"], unidade=x["unidade"],
                por_embalagem=n, unitario=x["unitario"] if not sigiloso else None, teto=teto, custo=p.custo,
                margem=margem, total=(x["qtd"] or 0) * x["unitario"] if not sigiloso else None,
                beneficio={1: "exclusivo ME/EPP", 3: "cota ME/EPP"}.get(x["beneficio"], ""),
                situacao=s, motivo=motivo, ref=ref, vendeu_por=(p.vendeu_por or {}).get("preco"))


def _tentativas(c, cliente):
    """Itens que o mesmo órgão tentou comprar e não conseguiu: {(cnpj, unidade, produto): [tentativa]}.
    A unidade conta porque, no Ministério da Saúde, vários hospitais usam o mesmo CNPJ."""
    saida = {}
    for x in c.execute("""select i.descricao, i.unidade, i.unitario, i.situacao, c.id, c.unidade setor, c.cnpj, c.ano, c.seq,
            coalesce(c.encerra, c.publicada) data from itens i join compras c on c.id=i.compra where i.situacao in (4,5)"""):
        p = cliente.produto_de(normalizar(x["descricao"]))
        if p:
            n = por_embalagem(x["unidade"], x["descricao"])
            saida.setdefault((x["cnpj"], normalizar(x["setor"] or ""), p.nome), []).append(dict(
                compra=x["id"], data=(x["data"] or "")[:10], como="deserto" if x["situacao"] == 4 else "fracassado",
                teto=x["unitario"] / n if n and x["unitario"] else None, link=link(x), medidas=medidas(x["descricao"])))
    return saida


def _antes(tentativas, item, x):
    """A tentativa mais recente anterior a este edital, do mesmo produto e sem medida incompatível."""
    v = [t for t in tentativas.get((x["cnpj"], normalizar(x["unidade"] or ""), item["produto"]), []) if t["compra"] != x["id"] and t["data"] < x["encerra"][:10]
         and medida_compativel(medidas(item["descricao"]), t["medidas"]) is not False]
    if not v:
        return None
    t = max(v, key=lambda t: t["data"])
    alta = item["teto"] / t["teto"] - 1 if item["teto"] and t["teto"] else None
    return {**{k: t[k] for k in ("data", "como", "teto", "link")}, "alta": alta}


def _decidir(itens, uteis):
    cabe = [i for i in itens if i["situacao"] == "cabe"]
    conferir = [i for i in itens if i["situacao"] == "conferir"]
    if uteis < 1:
        return DESCARTAR, "Não há dia útil livre antes da sessão."
    if cabe:
        s = f"{len(cabe)} {'item cabe' if len(cabe) == 1 else 'itens cabem'} no seu preço."
        return (AVALIAR, s + " Mas faltam menos de 3 dias úteis.") if uteis < 3 else (DISPUTAR, s)
    acima = [i for i in conferir if not i["custo"] and i["teto"] and i["vendeu_por"] and i["teto"] >= i["vendeu_por"]]
    if acima and len(conferir) > 1:
        return AVALIAR, (f"{len(acima)} de {len(itens)} itens têm teto igual ou acima do preço que a empresa já praticou. "
                         "Falta o custo para decidir.")
    if conferir:
        return AVALIAR, (conferir[0]["motivo"] if len(conferir) == 1 or len({i["motivo"] for i in conferir}) == 1
                         else f"{len(conferir)} itens precisam de conferência.")
    motivos = {i["motivo"] for i in itens}
    return DESCARTAR, itens[0]["motivo"] if len(motivos) == 1 else "Nenhum item cabe na margem mínima."


def analisar(c, cliente, agora=None, passados=0):
    """Editais abertos que combinam com o cliente. Com passados=N, traz só os que tiveram sessão nos últimos N dias."""
    agora = agora or datetime.now(timezone(timedelta(hours=-3))).replace(tzinfo=None)  # hora do PNCP
    base, tentativas, hoje, saida = precos.base(c, cliente), _tentativas(c, cliente), agora.date(), []
    marcas = ",".join("?" * len(cliente.ufs))
    ja = agora.isoformat(timespec="seconds")
    de, ate = ((agora - timedelta(days=passados)).isoformat(timespec="seconds"), ja) if passados else (ja, "9999")
    for x in c.execute(f"""select * from compras where situacao=1 and encerra>? and encerra<=? and uf in ({marcas})
            order by encerra""", (de, ate, *cliente.ufs)).fetchall():
        if normalizar(x["municipio"]) in cliente.ignorar:
            continue
        itens = [i for i in (_item(i, cliente, base, x["id"]) for i in
                             c.execute("select * from itens where compra=? order by n", (x["id"],))) if i]
        if not itens:
            continue
        for i in itens:
            i["antes"] = _antes(tentativas, i, x)
        sessao = datetime.fromisoformat(x["encerra"])
        locais = prazos.locais(x["uf"], x["municipio"], sessao.year) | prazos.locais(x["uf"], x["municipio"], hoje.year)
        uteis = prazos.uteis_entre(hoje, sessao.date(), locais)
        decisao, motivo = _decidir(itens, uteis)
        lido = c.execute("select * from leituras where compra=?", (x["id"],)).fetchone()
        pags = [tuple(t) for t in c.execute("select arquivo,pagina,texto from textos where compra=?", (x["id"],))]
        exig = edital.ler(pags) if pags else []
        perg = prazos.limite_perguntas(sessao.date(), locais)
        uteis_itens = [i for i in itens if i["situacao"] != "fora"]
        saida.append(dict(
            id=x["id"], orgao=x["orgao"], unidade=x["unidade"], municipio=x["municipio"], uf=x["uf"],
            modalidade=x["modalidade"], numero=x["numero"], objeto=" ".join(x["objeto"].split()), srp=bool(x["srp"]),
            sessao=x["encerra"], uteis=uteis, perguntas=perg.isoformat(), perguntas_abertas=perg >= hoje,
            feriados=sorted(d.isoformat() for d in locais),
            valor=x["valor"], link=link(x), origem=x["link_origem"], decisao=decisao, motivo=motivo, itens=itens,
            potencial=sum(i["total"] or 0 for i in uteis_itens), exigencias=exig,
            leitura="lido" if pags else ("não lido" if lido is None else "sem texto"),
            avisos=json.loads(lido["avisos"]) if lido else [],
            documentos=documentos.conferir(cliente, sessao.date(), exig)))
    ordem = {DISPUTAR: 0, AVALIAR: 1, DESCARTAR: 2}
    return sorted(saida, key=lambda e: (ordem[e["decisao"]], -e["potencial"]))
