"""Banco local em SQLite. Guarda tudo o que veio do PNCP, para não baixar de novo."""
import sqlite3
from pathlib import Path

ESQUEMA = """
create table if not exists compras(
  id text primary key, cnpj text, ano int, seq int, uf text, municipio text, orgao text, unidade text,
  modalidade text, numero text, objeto text, publicada text, encerra text, valor real, srp int,
  situacao int, atualizada text, link_origem text, itens_de text, resultados_de text);
create table if not exists itens(
  compra text, n int, descricao text, qtd real, unidade text, unitario real, sigiloso int,
  beneficio int, situacao int, tem_resultado int, primary key(compra, n));
create table if not exists resultados(
  compra text, n int, seq int, fornecedor text, cnpj text, qtd real, unitario real, data text,
  primary key(compra, n, seq));
create table if not exists textos(
  compra text, arquivo text, pagina int, texto text, primary key(compra, arquivo, pagina));
create table if not exists leituras(compra text primary key, versao text, avisos text);
create table if not exists dias(uf text, dia text, buscado text, primary key(uf, dia));
create table if not exists buscas(uf text primary key, quando text);
create table if not exists sem_resultado(compra text, n int, buscado text, primary key(compra, n));
create index if not exists i_encerra on compras(encerra);
"""


def abrir(caminho="dados/radar.db"):
    if caminho != ":memory:":
        Path(caminho).parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(caminho)
    c.row_factory = sqlite3.Row
    c.executescript(ESQUEMA)
    return c


def buscado_em(c, ufs):
    """Hora da busca de editais mais antiga entre os estados do cliente; None se algum nunca foi buscado por inteiro."""
    ja = dict(c.execute("select uf, quando from buscas").fetchall())
    return min((ja.get(u) or "" for u in ufs), default="") or None


def salvar_compra(c, x):
    o, u = x["orgaoEntidade"], x["unidadeOrgao"]
    c.execute("""insert into compras values(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,null,null)
      on conflict(id) do update set objeto=excluded.objeto, encerra=excluded.encerra, valor=excluded.valor,
      situacao=excluded.situacao, atualizada=excluded.atualizada, numero=excluded.numero""",
      (x["numeroControlePNCP"], o["cnpj"], x["anoCompra"], x["sequencialCompra"], u.get("ufSigla"),
       u.get("municipioNome"), o["razaoSocial"], u.get("nomeUnidade"), x["modalidadeNome"], x.get("numeroCompra"),
       x.get("objetoCompra") or "", x.get("dataPublicacaoPncp"), x.get("dataEncerramentoProposta"),
       x.get("valorTotalEstimado"), int(bool(x.get("srp"))), x.get("situacaoCompraId"),
       x.get("dataAtualizacaoGlobal") or x.get("dataAtualizacao"), x.get("linkSistemaOrigem")))


def salvar_itens(c, compra, itens, versao):
    c.execute("delete from itens where compra=?", (compra,))
    c.executemany("insert or replace into itens values(?,?,?,?,?,?,?,?,?,?)", [
        (compra, i["numeroItem"], " ".join((i.get("descricao") or "").split()), i.get("quantidade"),
         i.get("unidadeMedida"), i.get("valorUnitarioEstimado"), int(bool(i.get("orcamentoSigiloso"))),
         i.get("tipoBeneficio"), i.get("situacaoCompraItem"), int(bool(i.get("temResultado")))) for i in itens])
    c.execute("update compras set itens_de=? where id=?", (versao, compra))


def salvar_resultados(c, compra, n, rs):
    c.execute("delete from resultados where compra=? and n=?", (compra, n))
    c.executemany("insert or replace into resultados values(?,?,?,?,?,?,?,?)", [
        (compra, n, r["sequencialResultado"], r.get("nomeRazaoSocialFornecedor"), r.get("niFornecedor"),
         r.get("quantidadeHomologada"), r.get("valorUnitarioHomologado"), r.get("dataResultado"))
        for r in rs if not r.get("dataCancelamento")])
