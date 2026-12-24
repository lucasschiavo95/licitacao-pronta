import json
from datetime import datetime
from decimal import Decimal

import pytest
from docx import Document
from openpyxl import load_workbook

from radar import __main__ as cli
from radar import cadastro, proposta, saida
from radar.cliente import Cliente, PerfilInvalido, Produto, carregar
from radar.texto import normalizar
from tests.test_radar import AGORA, item, montar, perfil

EMPRESA = {"Nome da empresa": "Saúde & Cia", "Razão social": "Saúde e Cia Ltda", "CNPJ": "11.222.333/0001-81",
           "Quem assina": "Ana Teste", "Cargo de quem assina": "Sócia"}


def preencher(tmp_path, empresa=None, produtos=None, documentos=None):
    f = cadastro.ficha(tmp_path / "ficha.xlsx")
    wb = load_workbook(f)
    for r in range(5, 5 + len(cadastro.EMPRESA)):
        k = wb["Empresa"].cell(r, 1).value
        d = {**EMPRESA, **(empresa or {})}
        if k in d:
            wb["Empresa"].cell(r, 2, d[k])
            wb["Empresa"].cell(r, 2).value = d[k]
    for r, linha in enumerate(produtos if produtos is not None else [("Lençol de TNT", "lencol tnt; lencol nao tecido", "rolo", None, 1.15)], 6):
        for c, v in enumerate(linha, 1):
            wb["Produtos"].cell(r, c, v)
    for r in range(5, 5 + len(cadastro.NOMES)):
        for c, v in enumerate((documentos or {}).get(wb["Documentos"].cell(r, 1).value, ()), 2):
            wb["Documentos"].cell(r, c, v)
    wb.save(f)
    return f


def test_ficha_vira_perfil(tmp_path):
    f = preencher(tmp_path, {"Estados onde entrega": "rj; es", "Sobra mínima sobre a venda": 0.3},
                  [("Lençol de TNT", "lencol tnt", "rolo", None, "1,15"), ("Manta SMS 75 x 75 cm", None, None, None, None)],
                  {"Contrato social": ("Sim", None), "SICAF": ("sim", datetime(2027, 6, 30)), "AFE da Anvisa": ("Não", None),
                   "Certidão federal": (None, "10/04/2027")})
    slug, p = cadastro.cadastrar(f, tmp_path / "clientes")
    d, cl = json.loads(p.read_text(encoding="utf-8")), carregar(slug, tmp_path / "clientes")
    assert slug == "saude-cia" and cl.ufs == ["RJ", "ES"] and cl.margem == 0.3 and cl.empresa["cnpj"] == "11.222.333/0001-81"
    assert len(d["produtos"]) == 2 and d["produtos"][0]["custo"] == 1.15  # a linha de exemplo não entra
    assert d["produtos"][1]["termos"] == ["manta sms"] and cl.produtos[1].medidas == [(75, 75)]
    assert d["documentos"] == [{"tipo": "contrato_social"}, {"tipo": "cnd_federal", "validade": "2027-04-10"},
                               {"tipo": "sicaf", "validade": "2027-06-30"}]


def test_ficha_sem_documentos_fica_nao_informado(tmp_path):
    assert "documentos" not in cadastro.ler(preencher(tmp_path))[1]


def test_ficha_junta_todos_os_erros(tmp_path):
    f = preencher(tmp_path, {"CNPJ": "11.222.333/0001-82", "Estados onde entrega": "Rio", "É ME ou EPP?": "talvez"},
                  [("Luva", None, None, "grande", 1), ("luva", None, None, None, -2), (None, "algo", None, None, None)],
                  {"SICAF": ("Sim", "ano que vem")})
    with pytest.raises(PerfilInvalido) as e:
        cadastro.ler(f)
    for parte in ("CNPJ não confere", "siglas", "ME ou EPP", "linha 6: não entendi a medida", "linha 7: luva está repetido",
                  "linha 7: o custo", "linha 8: falta o nome", "validade de SICAF"):
        assert parte in str(e.value)


@pytest.mark.parametrize("s,ok", [("11222333000181", True), ("12.ABC.345/01DE-35", True), ("12.ABC.345/01DE-34", False),
                                  ("00000000000000", False), ("123", False)])
def test_cnpj(s, ok):
    assert bool(cadastro.cnpj_valido(s)) is ok


@pytest.mark.parametrize("v,n", [("R$ 1.234,56", 1234.56), ("0,95", 0.95), ("1.234", 1234), ("1.25", 1.25), (2, 2), ("x", None), (None, None)])
def test_numero_brasileiro(v, n):
    assert cadastro.numero(v) == n


def test_nao_troca_cliente_sem_pedir_e_guarda_o_que_a_ficha_nao_pergunta(tmp_path):
    f, pasta = preencher(tmp_path), tmp_path / "c"
    _, p = cadastro.cadastrar(f, pasta)
    d = json.loads(p.read_text(encoding="utf-8"))
    d["aviso"], d["produtos"][0]["vendeu_por"] = "cuidado", {"preco": 2.0}
    p.write_text(json.dumps(d), encoding="utf-8")
    with pytest.raises(PerfilInvalido, match="--atualizar"):
        cadastro.cadastrar(f, pasta)
    cadastro.cadastrar(f, pasta, atualizar=True)
    n = json.loads(p.read_text(encoding="utf-8"))
    assert n["aviso"] == "cuidado" and n["produtos"][0]["vendeu_por"] == {"preco": 2.0} and p.with_suffix(".json.bak").exists()


@pytest.mark.parametrize("v,t", [
    ("0.01", "um centavo"), ("1", "um real"), ("2.50", "dois reais e cinquenta centavos"), ("100", "cem reais"),
    ("1000", "mil reais"), ("1100", "mil e cem reais"), ("1120.10", "mil cento e vinte reais e dez centavos"),
    ("27555.66", "vinte e sete mil quinhentos e cinquenta e cinco reais e sessenta e seis centavos"),
    ("1000000", "um milhão de reais"), ("2000001", "dois milhões e um reais")])
def test_extenso(v, t):
    assert proposta.extenso(Decimal(v)) == t


def lances(tmp_path, itens, preenche, **k):
    cl = perfil(empresa={"razao_social": "Saúde e Cia Ltda", "representante": "Ana Teste"}, **k)
    e = montar(itens, cl)[1][0]
    f = saida.pacote(cl, e, tmp_path)[1]
    wb = load_workbook(f)
    for cel, v in preenche.items():
        wb["Lance"][cel] = v
    wb.save(f)
    return cl, e, f


def texto(f):
    d = Document(f)
    return "\n".join([p.text for p in d.paragraphs] + [c.text for t in d.tables for r in t.rows for c in r.cells])


def test_proposta_so_com_os_itens_que_tem_lance(tmp_path):
    cl, e, f = lances(tmp_path, [item(), item(2)], {"L11": 2.5, "O11": "Marca Z", "P11": "80000000001"})
    doc, total, avisos = proposta.gerar(cl, e, f, tmp_path / "p.docx", datetime(2027, 1, 4))
    t = texto(doc)
    assert total == Decimal("2500.00") and avisos == []
    for parte in ("Saúde e Cia Ltda", "Marca Z", "Anvisa 80000000001", "R$ 2,50", "R$ 2.500,00", "dois mil e quinhentos reais",
                  "4 de janeiro de 2027", "Ana Teste", "[preencher]", "MINUTA", "1-1-000001/2026"):
        assert parte in t
    assert len(Document(doc).tables[0].rows) == 2


@pytest.mark.parametrize("preenche,erro", [({}, "nenhum lance"), ({"L11": 3.17}, "passa do teto"), ({"L11": -1}, "maior que zero"),
                                           ({"L11": "a combinar"}, "maior que zero"), ({"C5": 8, "L11": 2.5}, "somam"), ({"L11": 2.12345}, "4 casas")])
def test_proposta_recusa_lance_errado(tmp_path, preenche, erro):
    cl, e, f = lances(tmp_path, [item()], preenche)
    with pytest.raises(proposta.LanceInvalido, match=erro):
        proposta.gerar(cl, e, f, tmp_path / "p.docx")
    assert not (tmp_path / "p.docx").exists()


def test_proposta_avisa_prejuizo_inexequivel_e_marca(tmp_path):
    cl, e, f = lances(tmp_path, [item()], {"L11": 1.5, "C5": 0.1})
    avisos = " ".join(proposta.gerar(cl, e, f, tmp_path / "p.docx")[2])
    assert "abaixo do seu mínimo (R$ 1,77)" in avisos and "50% do teto" in avisos and "falta a marca" in avisos


def test_refazer_a_analise_nao_apaga_lances(tmp_path):
    cl, e, f = lances(tmp_path, [item()], {"L11": 2.5})
    novo = saida.pacote(cl, e, tmp_path)[1]
    assert novo.name == "lance-novo.xlsx" and load_workbook(f)["Lance"]["L11"].value == 2.5


def test_planilha_intacta_e_refeita(tmp_path):
    cl, e, f = lances(tmp_path, [item()], {})
    assert saida.pacote(cl, e, tmp_path)[1] == f
    cl, e, f = lances(tmp_path / "b", [item()], {"G11": 1.3})
    assert saida.pacote(cl, e, tmp_path / "b")[1].name == "lance-novo.xlsx"


def test_comandos_da_ficha_ao_cadastro(tmp_path, monkeypatch, capsys):
    f = preencher(tmp_path)
    monkeypatch.chdir(tmp_path)
    assert cli.main(["cadastrar", str(f)]) == 0 and (tmp_path / "clientes/saude-cia.json").exists()
    assert cli.main(["cadastrar", str(f)]) == 2 and cli.main(["ficha", str(f)]) == 2 and cli.main(["ficha"]) == 0
    assert "já existe" in capsys.readouterr().err


@pytest.mark.parametrize("nome,t", [("Seringa 10 ml", "seringa 10 ml"), ("Manta SMS 75 x 75 cm", "manta sms"),
                                    ("Luva p/ procedimento, tam. M", "luva procedimento"), ("Gaze 7,5 x 7,5 cm", "gaze")])
def test_termo_tirado_do_nome(nome, t):
    assert cadastro._termo(nome) == t


@pytest.mark.parametrize("d,avisa", [("90 x 100 cm", True), ("100 x 100 cm", False)])
def test_proposta_avisa_medida_diferente(tmp_path, d, avisa):
    cl, e, f = lances(tmp_path, [item(1, "Embalagem p/ esterilização SMS " + d, 4)], {"L11": 3, "O11": "Z"})
    assert ("o edital pede 90 x 100 cm" in " ".join(proposta.gerar(cl, e, f, tmp_path / "p.docx")[2])) is avisa


def test_lance_digitado_com_reais_e_aceito(tmp_path):
    cl, e, f = lances(tmp_path, [item()], {"L11": "R$ 2,50", "O11": "Marca Z"})
    assert proposta.gerar(cl, e, f, tmp_path / "p.docx")[1] == Decimal("2500.00")


def test_ficha_aceita_o_jeito_comum_de_preencher(tmp_path):
    f = preencher(tmp_path, {"Estados onde entrega": "Rio de Janeiro e Espírito Santo"})
    assert cadastro.ler(f)[1]["ufs"] == ["RJ", "ES"]
    assert [str(cadastro._data(x)) for x in ("15/01/27", "15-1-2027", "15.01.2027", "31/02/2027", "logo")] == ["2027-01-15"] * 3 + ["None"] * 2
    assert [cadastro._sim(x) for x in ("Sim, tenho", "não possui", "NÃO", "talvez", None)] == [True, False, False, None, None]
    assert "escreva 0,289" in cadastro._da_caixa("28,90 cx 100") and cadastro._da_caixa("caro") == ""


@pytest.mark.parametrize("nome,sim,nao", [
    ("Seringa 10ml", ["Seringa material: polipropileno, capacidade: 10, tipo bico", "SERINGA DESC. 10 ML", "Seringa, Capacidade:Cerca 10 ML"],
     ["Seringa descartável 20 ml, caixa com 10", "Seringa capacidade: 100", "Seringa 1 ml"]),
    ("Sonda foley nº 16", ["Sonda Foley Nº 16 2 vias", "SONDA FOLEY NR 16", "Sonda Foley, calibre: 16"], ["Sonda Foley nº 18, caixa com 16", "Sonda Foley nº 6"]),
    ("Álcool 70% 1 litro", ["Álcool etílico 70% 1000 ml", "ALCOOL 70 1L"], ["Álcool 70% 100 ml", "Álcool 70% 5 litros"]),
    ("Cateter central 3 vias", ["Cateter central 3 vias"], ["Cateter central comprimento cerca 30, todas vias, mono lúmen"])])
def test_numeros_do_produto(nome, sim, nao):
    p = Produto({"nome": nome, "termos": [cadastro._termo(nome)]})
    assert [t for t in sim if not p.casa(normalizar(t))] == [] and [t for t in nao if p.casa(normalizar(t))] == []


def test_ficha_preenchida_volta_igual(tmp_path):
    _, d = cadastro.ler(preencher(tmp_path))
    d["produtos"][0].update(excluir=["campo", "plumb*"], medidas=["75 x 75 cm"], custo=None)
    d["documentos"] = [{"tipo": "cnd_federal", "validade": "2027-03-01"}, {"tipo": "sicaf"}]
    assert cadastro.ler(cadastro.ficha(tmp_path / "volta.xlsx", d))[1] == d


def test_cadastro_mostra_o_que_ficou_de_fora_e_custo_de_caixa():
    cl = Cliente({"nome": "B", "ufs": ["RJ"], "produtos": [{"nome": "Máscara tripla", "termos": ["mascara tripla"], "custo": 15.0}]}, "b")
    c, _ = montar([item(1, "Máscara cirúrgica 3 camadas"), item(2, "Luva")], cl)
    x = cadastro.encontrados(c, cl, AGORA)["Máscara tripla"]
    assert x["n"] == 0 and x["quase"] == ["Máscara cirúrgica 3 camadas"]
    assert cadastro.custos_estranhos(c, cl) == []
    c, _ = montar([item()], cl, refs=[("Máscara tripla", .12, "Unidade")] * 3)
    assert cadastro.custos_estranhos(c, cl) == [("Máscara tripla", 15.0, .12)]
