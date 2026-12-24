"""Preços homologados de itens parecidos, sempre por unidade."""
from statistics import median

from .texto import medida_compativel, medidas, normalizar, por_embalagem


def base(c, cliente):
    """{produto: [referência]} a partir dos resultados guardados."""
    saida = {p.nome: [] for p in cliente.produtos}
    for x in c.execute("""select i.descricao, i.unidade, r.*, c.municipio, c.orgao, c.cnpj oc, c.ano, c.seq sc
            from resultados r join itens i on i.compra=r.compra and i.n=r.n join compras c on c.id=r.compra
            where r.unitario>0"""):
        p = cliente.produto_de(normalizar(x["descricao"]))
        if not p:
            continue
        n = por_embalagem(x["unidade"], x["descricao"])
        if not n:
            continue  # sem saber o tamanho da embalagem, o preço unitário seria chute
        saida[p.nome].append(dict(
            preco=round(x["unitario"] / n, 4), municipio=x["municipio"], data=(x["data"] or "")[:10],
            fornecedor=x["fornecedor"], qtd=(x["qtd"] or 0) * n, descricao=x["descricao"][:220],
            medidas=medidas(x["descricao"]), compra=x["compra"],
            link=f"https://pncp.gov.br/app/editais/{x['oc']}/{x['ano']}/{x['sc']}"))
    return saida


def resumo(refs, descricao, compra):
    """Só referências com medida compatível. Se nenhuma tem, usa as sem medida e avisa."""
    alvo = medidas(descricao)
    refs = [r for r in refs if r["compra"] != compra]
    certas = [r for r in refs if medida_compativel(alvo, r["medidas"]) is True]
    soltas = [r for r in refs if medida_compativel(alvo, r["medidas"]) is None]
    usa = certas or soltas
    if not usa:
        return None
    if len(usa) >= 4:  # preço 10 vezes fora do centro costuma ser erro de unidade
        m = median(r["preco"] for r in usa)
        usa = [r for r in usa if m / 10 <= r["preco"] <= m * 10]
    v = [r["preco"] for r in usa]
    m = median(v)
    ha_medida = alvo or any(r["medidas"] for r in usa)  # luva, por exemplo, não tem medida a comparar
    return dict(n=len(usa), minimo=min(v), mediana=m, maximo=max(v), medida_confere=bool(certas) if ha_medida else None,
                disperso=max(v) > 3 * min(v),
                lista=[{k: r[k] for k in ("preco", "municipio", "data", "fornecedor", "descricao", "link", "qtd")}
                       for r in sorted(usa, key=lambda r: r["data"], reverse=True)[:12]])
