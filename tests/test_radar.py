import io
import json
import zipfile
from datetime import date, datetime

import pytest
from openpyxl import load_workbook

from radar import analise, banco, coleta, documentos, edital, precos, prazos, saida
from radar.cliente import Cliente, PerfilInvalido, carregar
from radar.pncp import Falha, Pncp
from radar.texto import medida_compativel, medidas, por_embalagem, reais

AGORA = datetime(2026, 12, 22, 12)


# ---------- texto ----------
@pytest.mark.parametrize("t,esperado", [
    ("tamanho 75 x 75", (75, 75)), ("0,75 x 0,75", (75, 75)), ("2,20x1,10 m", (110, 220)), ("180 X 220 cm", (180, 220)),
    ("1,20X1,20 M -", (120, 120)), ("7,5 x 7,5", (7.5, 7.5)), ("300 x 110 mm", (11, 30))])
def test_medidas(t, esperado):
    assert medidas(t) == [esperado]


def test_medidas_compativeis():
    assert medida_compativel(medidas("70 x 70"), medidas("75x75 cm")) is True
    assert medida_compativel(medidas("100x100"), medidas("120x120")) is False
    assert medida_compativel([], medidas("120x120")) is None


@pytest.mark.parametrize("u,d,n", [
    ("Unidade", "caixa com 100", 1), ("UND", "", 1), ("Pacote", "Lençol TNT, pacote com 10 unidades.", 10),
    ("Caixa 100 UN", "luva", 100), ("Embalagem 10 UN", "", 10), ("Caixa 100,00 UN", "", 100), ("Caixa UN", "luva", None),
    ("CX", "luva, embalagem com 100.", 100), ("Pacotes", "avental tamanho 140cm", None), ("Rolo 300 M", "pano", None),
    ("Metro", "", None), ("Caixa 1.000 UN", "", 1000), ("Caixas", "luva tam. g espessura 0,16mm", None),
    ("Caixa", "luva p, caixa com 100 luvas", 100), ("Pacote", "avental, pacote 40 g", None)])
def test_embalagem(u, d, n):
    assert por_embalagem(u, d) == n


def test_reais():
    assert reais(1234.5) == "R$ 1.234,50" and reais(None) == "sem valor"


# ---------- prazos ----------
def test_prazo_de_perguntas_pula_feriado_e_fim_de_semana():
    assert prazos.limite_perguntas(date(2027, 1, 5)) == date(2026, 12, 30)


def test_feriados_moveis():
    assert date(2026, 4, 3) in prazos.feriados(2026) and date(2027, 3, 26) in prazos.feriados(2027)


def test_uteis_entre_exclui_as_pontas():
    assert prazos.uteis_entre(date(2026, 12, 22), date(2027, 1, 5)) == 7
    assert prazos.uteis_entre(date(2026, 12, 22), date(2026, 12, 23)) == 0


# ---------- perfil ----------
def perfil(**k):
    d = dict(nome="X", ufs=["RJ"], margem_minima=0.25, produtos=[
        dict(nome="Lençol", termos=["lencol tnt"], excluir=["rolo"], custo=1.15),
        dict(nome="Luva", termos=["luva procedimento"], excluir=["esteril", "nitril*"], custo=0.16),
        dict(nome="Wrap 100", termos=["esteriliza sms"], medidas=["100 x 100 cm"], custo=1.6)])
    d.update(k)
    return Cliente(d, "x")


@pytest.mark.parametrize("t,nome", [
    ("lencol descartavel nao tecido tnt", "Lençol"), ("lencol tnt em rolo", None), ("lencois de algodao", None),
    ("luva p/ procedimento de saude esterilidade: nao esteril", "Luva"), ("luva procedimento esteril", None),
    ("luvas de latex para procedimentos; nao esteril", "Luva"), ("luva procedimento nitrilica", None),
    ("embalagem p/ esterilizacao sms cerca de 100 x 100", "Wrap 100"), ("embalagem p/ esterilizacao sms 150 x 150", None),
    ("dispensador de plastico com suporte de parede e bico dispensador para guardar luva procedimento", None)])
def test_cruzamento(t, nome):
    p = perfil().produto_de(t)
    assert (p and p.nome) == nome


@pytest.mark.parametrize("k", [dict(produtos=[]), dict(ufs=[]), dict(margem_minima=25),
                               dict(produtos=[dict(nome="a", termos=["a"], custo=0)]),
                               dict(documentos=[dict(tipo="fgts", validade="31/12/2026")])])
def test_perfil_invalido_avisa(k):
    with pytest.raises(PerfilInvalido):
        perfil(**k)


def test_exemplo_carrega():
    assert carregar("exemplo").ficticio


# ---------- leitor de edital ----------
def le(t, arquivo="EDITAL.pdf"):
    return {r["id"]: r for r in edital.ler([(arquivo, 1, t)])}


def test_exigencias_com_valor_item_e_pagina():
    r = le("Texto.\n13.6 - O pregoeiro solicitará que, no prazo de 2 (duas) horas, envie a proposta adequada.\n"
           "14.4 - É indício de inexequibilidade valores inferiores a 50% (cinquenta por cento) do orçado.")
    assert (r["envio"]["estado"], r["envio"]["valor"], r["envio"]["provas"][0]["item"]) == ("exige", "2 horas", "13.6")
    assert r["inexequivel"]["valor"] == "50%" and r["inexequivel"]["provas"][0]["item"] == "14.4"


@pytest.mark.parametrize("t,estado", [
    ("4.7. Exigência de amostra, não cabe para o objeto do presente;", "não exige"),
    ("4.7. Não será exigida amostra dos produtos.", "não exige"),
    ("14.10 - Caso o Termo de Referência exija a apresentação de amostra, o licitante será avisado.", "depende"),
    ("8.1. O licitante deverá apresentar amostra em até 5 (cinco) dias úteis.", "exige"),
    ("8.1. Nada sobre isso.", "não localizado")])
def test_amostra(t, estado):
    assert le(t)["amostra"]["estado"] == estado


def test_negativa_do_termo_vence_citacao_generica():
    r = edital.ler([("EDITAL.pdf", 1, "14.13 A entrega de amostra fora das especificações desclassifica."),
                    ("Termo.pdf", 5, "4.7. Exigência de amostra, não cabe para o objeto.")])
    a = next(x for x in r if x["id"] == "amostra")
    assert a["estado"] == "não exige" and a["provas"][0]["arquivo"] == "Termo.pdf" and a["provas"][0]["pagina"] == 5


def test_falsos_positivos_conhecidos():
    r = le("16.5 - Sociedade estrangeira: portaria de autorização de funcionamento no Brasil.\n"
           "19.3 - Para comprovação de quantitativo mínimo, o somatório de atestados.")
    assert r["afe"]["estado"] == r["minimo"]["estado"] == "não localizado"


def test_validade_minima_nao_e_prazo_de_entrega():
    assert le("5.4 Validade de 75%, nunca se admitindo entrega com prazo inferior a 120 dias;")["entrega"]["estado"] == "não localizado"


def test_pagina_certa_quando_a_clausula_atravessa():
    r = edital.ler([("E.pdf", 1, "1.1 Início sem nada."), ("E.pdf", 2, "2.1 Exige-se registro na ANVISA do produto.")])
    assert next(x for x in r if x["id"] == "registro")["provas"][0]["pagina"] == 2


# ---------- fluxo completo com banco em memória ----------
def compra(id_="1-1-000001/2026", encerra="2027-01-05T10:00:00", **k):
    d = dict(numeroControlePNCP=id_, orgaoEntidade=dict(cnpj="1", razaoSocial="PREFEITURA"), anoCompra=2026,
             sequencialCompra=int(id_.split("-")[2][:6]), unidadeOrgao=dict(ufSigla="RJ", municipioNome="Friburgo", nomeUnidade="FMS"),
             modalidadeNome="Pregão", objetoCompra="material hospitalar", dataPublicacaoPncp="2026-12-01T00:00:00",
             dataEncerramentoProposta=encerra, situacaoCompraId=1, dataAtualizacaoGlobal="v1")
    d.update(k)
    return d


def item(n=1, desc="Lençol TNT 2,20 x 1,10 m", v=3.16, un="Unidade", q=1000, **k):
    return dict(numeroItem=n, descricao=desc, quantidade=q, unidadeMedida=un, valorUnitarioEstimado=v, tipoBeneficio=4, **k)


def montar(itens, cl=None, refs=(), **k):
    c = banco.abrir(":memory:")
    banco.salvar_compra(c, compra(**k))
    banco.salvar_itens(c, "1-1-000001/2026", itens, "v1")
    for j, (desc, v, un) in enumerate(refs, 2):
        i = f"1-1-{j:06d}/2026"
        banco.salvar_compra(c, compra(i, "2026-08-01T10:00:00"))
        banco.salvar_itens(c, i, [item(1, desc, v, un)], "v1")
        banco.salvar_resultados(c, i, 1, [dict(sequencialResultado=1, valorUnitarioHomologado=v, dataResultado="2026-08-02",
                                               nomeRazaoSocialFornecedor="F", quantidadeHomologada=5)])
    return c, analise.analisar(c, cl or perfil(), AGORA)


def test_disputar_quando_cabe():
    _, es = montar([item()])
    assert es[0]["decisao"] == "Disputar" and es[0]["potencial"] == 3160 and es[0]["perguntas"] == "2026-12-30"


@pytest.mark.parametrize("i,k,decisao,parte", [
    (item(v=1.2), {}, "Descartar", "Sobram 4%"), (item(v=1.0), {}, "Descartar", "abaixo do custo"),
    (item(v=0), {}, "Avaliar", "sigiloso"), (item(v=30.0), {}, "Avaliar", "26 vezes"),
    (item(un="Pacotes"), {}, "Avaliar", "quantas unidades"),
    (item(), dict(encerra="2026-12-28T10:00:00"), "Avaliar", "menos de 3 dias"),
    (item(), dict(encerra="2026-12-23T10:00:00"), "Descartar", "dia útil")])
def test_decisoes(i, k, decisao, parte):
    _, es = montar([i], **k)
    assert es[0]["decisao"] == decisao and parte in es[0]["motivo"]


def test_item_exclusivo_fora_para_empresa_maior():
    i = item()
    i["tipoBeneficio"] = 1
    assert montar([i], perfil(porte="Demais"))[1][0]["decisao"] == "Descartar"
    assert montar([i])[1][0]["decisao"] == "Disputar"


def test_encerrado_suspenso_e_sem_produto_ficam_fora():
    assert montar([item()], encerra="2026-12-21T10:00:00")[1] == []
    assert montar([item()], situacaoCompraId=4)[1] == []
    assert montar([item(desc="caneta azul")])[1] == []


def test_referencia_por_unidade_e_medida():
    _, es = montar([item()], refs=[("Lençol TNT 2,20 x 1,10, pacote com 10 unidades", 12.0, "Pacote"),
                                   ("Lençol TNT 2,00 x 0,60", 0.5, "Unidade"), ("Lençol TNT pacote", 9.0, "Pacote")])
    r = es[0]["itens"][0]["ref"]
    assert r["n"] == 1 and r["mediana"] == 1.2 and r["medida_confere"]


def test_mercado_abaixo_do_custo_pede_conferencia():
    _, es = montar([item()], refs=[("Lençol TNT 2,20 x 1,10", 0.9, "Unidade")])
    assert es[0]["itens"][0]["situacao"] == "conferir" and es[0]["decisao"] == "Avaliar"


def test_tentativa_anterior_que_fracassou():
    c, _ = montar([item(v=3.16)])
    for j, (desc, sit) in enumerate([("Lençol TNT 2,20 x 1,10", 5), ("Lençol TNT 2,00 x 0,60", 5), ("Lençol TNT", 2)], 5):
        i = f"1-1-{j:06d}/2026"
        banco.salvar_compra(c, compra(i, "2026-07-28T10:00:00"))
        banco.salvar_itens(c, i, [item(1, desc, 1.58, situacaoCompraItem=sit)], "v1")
    a = analise.analisar(c, perfil(), AGORA)[0]["itens"][0]["antes"]
    assert a["como"] == "fracassado" and a["data"] == "2026-07-28" and a["alta"] == pytest.approx(1.0) and a["link"].endswith("/5")


def test_resultado_cancelado_nao_vira_preco():
    c = banco.abrir(":memory:")
    banco.salvar_resultados(c, "a", 1, [dict(sequencialResultado=1, valorUnitarioHomologado=1, dataCancelamento="2026-01-01")])
    assert c.execute("select count(*) from resultados").fetchone()[0] == 0


def test_documentos_na_data_da_sessao():
    cl = perfil(documentos=[dict(tipo="fgts", validade="2027-01-05"), dict(tipo="cndt", validade="2027-01-04"),
                            dict(tipo="contrato_social")])
    r = {d["tipo"]: d["situacao"] for d in documentos.conferir(cl, date(2027, 1, 5), [])}
    assert (r["fgts"], r["cndt"], r["contrato_social"], r["cnd_federal"]) == ("ok", "vence antes", "ok", "falta")


# ---------- coleta ----------
class Api:
    def __init__(self, arquivos=None, erro=False):
        self.a, self.erro, self.baixou = arquivos or {}, erro, 0

    def mapear(self, f, xs):
        for x in xs:
            try:
                yield x, f(x), None
            except Falha as e:
                yield x, None, str(e)

    def arquivos(self, c):
        return [dict(titulo=n, url=n) for n in self.a]

    def baixar(self, u):
        self.baixou += 1
        if self.erro:
            raise Falha("download: ConnectionError")
        return self.a[u]


def zipar(**arqs):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for n, t in arqs.items():
            z.writestr(n.replace("__", "/"), t)
    return b.getvalue()


def test_le_docx_dentro_de_zip_e_nao_baixa_de_novo():
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("word/document.xml", "<w:p><w:t>4.7. Não será exigida amostra.</w:t></w:p>")
    c, _ = montar([item()])
    api = Api({"tudo.zip": zipar(**{"termo.docx": b.getvalue(), "foto.png": b"xx"})})
    coleta.editais(c, api, ["1-1-000001/2026"])
    e = analise.analisar(c, perfil(), AGORA)[0]
    assert next(x for x in e["exigencias"] if x["id"] == "amostra")["estado"] == "não exige"
    assert any("foto.png" in a for a in e["avisos"])
    coleta.editais(c, api, ["1-1-000001/2026"])
    assert api.baixou == 1


def test_download_que_falhou_e_tentado_de_novo():
    c, _ = montar([item()])
    for _ in range(2):
        api = Api({"e.pdf": b""}, erro=True)
        coleta.editais(c, api, ["1-1-000001/2026"])
        assert api.baixou == 1


def test_pdf_quebrado_vira_aviso():
    lidos, avisos = coleta._abrir("x.pdf", b"%PDF lixo")
    assert not lidos and "não pôde ser lido" in avisos[0]


def test_word_antigo_sem_libreoffice_avisa(monkeypatch):
    monkeypatch.setattr(coleta.shutil, "which", lambda _: None)
    assert "LibreOffice" in coleta._abrir("e.doc", b"\xd0\xcf\x11\xe0resto")[1][0]


def test_tempo_esgotado_nao_acessa_a_rede():
    with pytest.raises(Falha, match="tempo esgotado"):
        Pncp(limite=-1).get("http://invalido.exemplo")


# ---------- saídas ----------
def test_texto_do_edital_nao_injeta_codigo(tmp_path):
    cl = perfil()
    _, es = montar([item(desc="Lençol TNT </script><img src=x onerror=alert(1)>")], cl)
    t = saida.painel(cl, es, pasta=tmp_path).read_text(encoding="utf-8")
    assert "</script><img" not in t and t.count("</script>") == 2


def test_planilha(tmp_path):
    cl = perfil()
    _, es = montar([item(), item(2, v=0)], cl)
    f = saida.pacote(cl, es[0], tmp_path)[1]
    w = load_workbook(f)["Lance"]
    assert w["F11"].value == 3.16 and w["F12"].value is None and w["C7"].value == 0.25 and w["I11"].value.startswith("=IF")


def test_analise_do_cliente_marca_que_nao_e_painel(tmp_path):
    cl = perfil()
    _, es = montar([item()], cl)
    t = saida.pacote(cl, es[0], tmp_path)[0].read_text(encoding="utf-8")
    d = json.loads(t.split('type="application/json">')[1].split("</script>")[0])
    assert d["painel"] is False
    assert "custo" not in json.dumps(d) and d["margem"] is None and "motivo" not in json.dumps(d)


@pytest.mark.parametrize("texto,estado,valor", [
    ("5.5.1. A HU Brasil exigirá amostra para avaliação técnica. 5.5.1.1. A amostra não será exigida nas seguintes hipóteses: a) quando o catálogo bastar.", "exige", None),
    ("4.6.1. Se a marca já for conhecida, a apresentação de amostras poderá ser dispensada. 4.6.2. As amostras deverão ser entregues ao hospital, no prazo de 05 (cinco) dias úteis.", "exige", "05 dias úteis"),
    ("4.7. Exigência de amostra, não cabe para o objeto do presente;", "não exige", None),
    ("4.7. Não será exigida amostra neste certame.", "não exige", None)])
def test_dispensa_parcial_de_amostra_nao_vira_nao_exige(texto, estado, valor):
    x = next(e for e in edital.ler([("edital.pdf", 1, texto)]) if e["id"] == "amostra")
    assert x["estado"] == estado and (valor is None or x["valor"] == valor)


def test_prazo_de_amostra_nao_e_prazo_de_entrega():
    t = ("4.13. As amostras entregues deverão ser recolhidas pelos fornecedores no prazo de 20 (vinte) dias. "
         "5.1. O prazo de entrega dos bens é de 08 (oito) dias, contados da Nota de Empenho.")
    x = {e["id"]: e for e in edital.ler([("tr.pdf", 1, t)])}
    assert x["entrega"]["valor"] == "08 dias"
    x = {e["id"]: e for e in edital.ler([("tr.pdf", 1, "5.5.4. A entrega das amostras deverá ser realizada no prazo máximo de 3 (três) dias corridos.")])}
    assert x["entrega"]["estado"] == "não localizado"


def test_registro_de_precos_e_tabela_de_quantidades_nao_contam():
    t = "Sistema de Registro de Preços do Ministério da Saúde. Item Quantidade mínima Quantidade máxima Valor"
    x = {e["id"]: e["estado"] for e in edital.ler([("edital.pdf", 1, t)])}
    assert x["registro"] == x["minimo"] == "não localizado"


def test_porcentagem_com_virgula():
    t = "9.25. Deverão comprovar o capital mínimo ou o patrimônio líquido mínimo de 0,75% do valor estimado."
    assert next(e for e in edital.ler([("tr.pdf", 1, t)]) if e["id"] == "patrimonio")["valor"] == "0,75%"
