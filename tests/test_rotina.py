from datetime import date, datetime

import pytest
import requests

from radar import __main__ as cli
from radar import analise, banco, cliente, rotina, saida
from radar.pncp import Falha, Pncp
from test_radar import AGORA, compra, item, montar, perfil

HOJE = AGORA.date()


@pytest.fixture(autouse=True)
def pncp_no_ar(monkeypatch):
    monkeypatch.setattr(cli.Pncp, "no_ar", lambda self: True)


def passo(c, cl, hoje=HOJE):
    es = analise.analisar(c, cl, datetime(hoje.year, hoje.month, hoje.day, 7))
    m = rotina.comparar(c, cl, es, hoje)
    rotina.confirmar(c, cl, es, m, hoje)
    return m


def test_novo_so_uma_vez():
    cl = perfil()
    c, _ = montar([item()], cl)
    assert len(passo(c, cl)["novos"]) == 1
    m = passo(c, cl)
    assert not any(m[k] for k in ("novos", "mudaram", "prazo", "fora")) and rotina.texto(cl, m) == ""


def test_mudanca_de_data_e_de_edital():
    cl = perfil()
    c, _ = montar([item()], cl)
    passo(c, cl)
    banco.salvar_compra(c, compra(encerra="2027-01-08T09:00:00", dataAtualizacaoGlobal="v2"))
    assert "05/01 às 10h para 08/01 às 09h" in passo(c, cl)["mudaram"][0][1]
    banco.salvar_compra(c, compra(encerra="2027-01-08T09:00:00", dataAtualizacaoGlobal="v3"))
    assert "atualização" in passo(c, cl)["mudaram"][0][1]


def test_suspenso_aparece_como_saida_mas_encerrado_nao():
    cl = perfil()
    c, _ = montar([item()], cl)
    passo(c, cl)
    banco.salvar_compra(c, compra(situacaoCompraId=4))
    m = passo(c, cl)
    assert len(m["fora"]) == 1 and "Saíram" in rotina.texto(cl, m)
    c, _ = montar([item()], cl)
    passo(c, cl)
    assert passo(c, cl, date(2027, 1, 6))["fora"] == []


def test_prazos_avisam_na_vespera_util_e_no_dia():
    cl = perfil()
    c, _ = montar([item()], cl)
    passo(c, cl)
    avisos = {d: [x[1] for x in passo(c, cl, d)["prazo"]] for d in
              (date(2026, 12, 28), date(2026, 12, 29), date(2026, 12, 30), date(2026, 12, 31), date(2027, 1, 4), date(2027, 1, 5))}
    assert [bool(v) for v in avisos.values()] == [False, True, True, False, True, True]
    assert "perguntas" in avisos[date(2026, 12, 29)][0] and "propostas" in avisos[date(2027, 1, 4)][0]


def test_segunda_execucao_do_dia_nao_repete_prazo():
    cl = perfil()
    c, _ = montar([item()], cl)
    passo(c, cl)
    assert len(passo(c, cl, date(2027, 1, 4))["prazo"]) == 1 and passo(c, cl, date(2027, 1, 4))["prazo"] == []


def test_edital_descoberto_na_vespera_nao_vira_novidade():
    cl = perfil()
    c, _ = montar([item()], cl)
    m = passo(c, cl, date(2027, 1, 4))
    assert not m["novos"] and not m["prazo"]


def test_clientes_nao_se_misturam():
    a, b = perfil(), perfil()
    b.slug = "outro"
    c, _ = montar([item()], a)
    passo(c, a)
    assert len(passo(c, b)["novos"]) == 1


def test_resumo_neutraliza_texto_do_edital():
    cl = perfil()
    c, _ = montar([item()], cl, unidadeOrgao=dict(ufSigla="RJ", municipioNome="X](http://mal) @alguem <b>", nomeUnidade="u"))
    t = rotina.texto(cl, passo(c, cl))
    assert "@alguem" not in t and "<b>" not in t and "X](http" not in t


def test_titulo():
    assert rotina.titulo([dict(novos=[1], mudaram=[1, 2], prazo=[], fora=[])], HOJE) == "22/12: 1 edital novo, 2 mudaram"


def test_lista_incompleta_nao_grava_nem_acusa_saida(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "clientes").mkdir()
    (tmp_path / "clientes/a.json").write_text('{"nome":"A","ufs":["RJ"],"produtos":[{"nome":"L","termos":["lencol"]}]}')
    monkeypatch.setattr(cli.coleta, "historico", lambda *a: {"falhas": []})
    monkeypatch.setattr(cli.coleta, "editais", lambda *a: {"falhas": []})
    monkeypatch.setattr(cli.coleta, "abertas", lambda *a: {"editais": 50, "falhas": ["página 3 de proposta: HTTP 500"]})
    assert cli.main(["diaria"]) == 1
    assert (tmp_path / "saida/titulo.txt").read_text() == ""


def test_perfil_quebrado_nao_para_os_outros(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "clientes").mkdir()
    (tmp_path / "clientes/a.json").write_text("{")
    (tmp_path / "clientes/b.json").write_text('{"nome":"B","ufs":["RJ"],"produtos":[{"nome":"L","termos":["lencol"]}]}')
    feito = []
    monkeypatch.setattr(cli.coleta, "historico", lambda *a: feito.append(1) or {"falhas": []})
    monkeypatch.setattr(cli.coleta, "editais", lambda *a: {"falhas": []})
    monkeypatch.setattr(cli.coleta, "abertas", lambda *a: {"editais": 1, "falhas": []})
    assert cli.main(["diaria"]) == 1 and feito == [1]
    assert "problema" in (tmp_path / "saida/resumo.md").read_text()


def test_comandos_atualizar_historico_e_painel(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "clientes").mkdir()
    (tmp_path / "clientes/b.json").write_text('{"nome":"B","ufs":["RJ"],"produtos":[{"nome":"L","termos":["lencol"]}]}')
    monkeypatch.setattr(cli.coleta, "historico", lambda *a: {"falhas": []})
    monkeypatch.setattr(cli.coleta, "editais", lambda *a: {"falhas": []})
    monkeypatch.setattr(cli.coleta, "abertas", lambda *a: {"editais": 1, "falhas": []})
    assert [cli.main([x, "b"]) for x in ("historico", "atualizar", "painel")] == [0, 0, 0]
    assert (tmp_path / "saida/b/painel.html").exists()


def test_pncp_fora_do_ar_desiste_logo(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cli.Pncp, "no_ar", lambda self: False)
    monkeypatch.setattr(cli.coleta, "historico", lambda *a: pytest.fail("não devia buscar"))
    assert cli.main(["diaria"]) == 1 and (tmp_path / "saida/titulo.txt").read_text() == ""


def test_no_ar(monkeypatch):
    monkeypatch.undo()
    api = Pncp()
    respostas = iter([requests.ConnectTimeout(), 503, 400])

    def get(url, timeout):
        r = next(respostas)
        if isinstance(r, Exception):
            raise r
        return type("R", (), {"status_code": r})
    monkeypatch.setattr(api, "_sessao", lambda: type("S", (), {"get": staticmethod(get)}))
    assert api.no_ar(vezes=2, pausa=0) is False and api.no_ar(vezes=1) is True


def test_sem_custo_compara_com_a_ultima_venda():
    d = {"nome": "B", "ufs": ["RJ"], "produtos": [{"nome": "Lençol", "termos": ["lencol"],
         "vendeu_por": {"preco": 2.0, "data": "2026-10-14", "municipio": "Resende"}}]}
    cl = cliente.Cliente(d, "b")
    c, _ = montar([item(v=3.0)], cl)
    e = analise.analisar(c, cl, AGORA)[0]
    assert e["decisao"] == analise.AVALIAR and "50% acima" in e["motivo"] and "Resende, 10/2026" in e["motivo"]
    assert {x["situacao"] for x in e["documentos"]} == {"não informado"}
    assert "R$ 2,00" not in saida._html(saida._sem_custo(e), "x") and "vendeu_por" not in saida._html(saida._sem_custo(e), "x")
    assert "falta" not in rotina._linha(e).replace("Falta o custo", "")


def test_teto_muito_acima_da_ultima_venda_pede_conferencia():
    assert "mesmo produto" in analise._sem_custo(20, {"preco": 2.0}) and "abaixo" in analise._sem_custo(1, {"preco": 2.0})


def test_medida_mais_proxima_ganha():
    p = [{"nome": t, "termos": ["manta sms"], "medidas": [f"{t} x {t} cm"]} for t in ("90", "100")]
    cl = cliente.Cliente({"nome": "B", "ufs": ["RJ"], "produtos": p}, "b")
    assert [cl.produto_de(f"manta sms {t} x {t} cm").nome for t in (100, 90, 97, 92)] == ["100", "90", "100", "90"]
    assert cl.produto_de("manta sms 100 x 100 cm medida 90x90 cm").nome == "100"


def test_respeita_o_limite_do_pncp(monkeypatch):
    agora, dormiu = [100.0], []
    monkeypatch.setattr("radar.pncp.time.monotonic", lambda: agora[0])
    monkeypatch.setattr("radar.pncp.time.sleep", lambda s: (dormiu.append(s), agora.__setitem__(0, agora[0] + s)))

    def resposta(cod, **h):
        return type("R", (), {"status_code": cod, "ok": cod == 200, "headers": h, "json": lambda self: {"ok": 1}})()
    fila = [resposta(429, **{"Retry-After": "7"}), resposta(429), resposta(429), resposta(200)]
    api = Pncp(tentativas=1)
    monkeypatch.setattr(api, "_sessao", lambda: type("S", (), {"get": lambda self, *a, **k: fila.pop(0)})())
    assert api.get("u") == {"ok": 1} and dormiu == [7, 10, 20]
    fila[:] = [resposta(429, **{"Retry-After": "50"})]
    curto = Pncp(tentativas=1, limite=10)
    monkeypatch.setattr(curto, "_sessao", api._sessao)
    with pytest.raises(Falha, match="tempo esgotado"):
        curto.get("u")


class PncpFalso:
    """Lista um dia por vez; `cai` são os dias em que o PNCP não responde."""
    fim = None

    def __init__(self, cai=()):
        self.cai, self.listados, self.itens_de = set(cai), [], []

    def mapear(self, f, xs):
        for x in xs:
            try:
                yield x, f(x), None
            except Falha as e:
                yield x, None, str(e)

    def publicadas(self, uf, modalidade, de, ate):
        assert de == ate
        if de in self.cai:
            raise Falha("tempo esgotado")
        self.listados.append(de)
        return [compra(f"1-1-{de:%m%d}00/2026", "2026-12-20T10:00:00", dataPublicacaoPncp=f"{de}T08:00:00")], []

    def itens(self, x):
        self.itens_de.append(x["id"])
        return [item(1, "Lençol TNT", 2, temResultado=True)]

    def resultados(self, x, n):
        return [dict(sequencialResultado=1, niFornecedor="1", nomeRazaoSocialFornecedor="F", quantidadeHomologada=1,
                     valorUnitarioHomologado=1.5, dataResultado="2026-12-10")]


def test_historico_continua_de_onde_parou():
    c, cl = banco.abrir(":memory:"), perfil()
    d = [date(2026, 12, n) for n in (1, 2, 3, 4)]
    a = PncpFalso(cai=[d[0], d[1]])
    r = cli.coleta.historico(c, a, cl, d[0], d[3])
    assert a.listados == [d[3], d[2]] and len(r["falhas"]) == 2 and r["itens_com_preco"] == 2
    b = PncpFalso()
    r = cli.coleta.historico(c, b, cl, d[0], d[3])
    assert b.listados == [d[1], d[0]] and not r["falhas"] and len(b.itens_de) == 2
    e = PncpFalso()
    assert cli.coleta.historico(c, e, cl, d[0], d[3])["compras"] == 0 and e.listados == []


def test_historico_aproveita_o_que_ja_foi_listado_mesmo_sem_lista_nova():
    c, cl = banco.abrir(":memory:"), perfil()
    banco.salvar_compra(c, compra("1-1-000009/2026", "2026-12-20T10:00:00", dataPublicacaoPncp="2026-12-02T08:00:00"))
    todos = [date(2026, 12, n) for n in (1, 2, 3)]
    r = cli.coleta.historico(c, PncpFalso(cai=todos), cl, todos[0], todos[-1])
    assert r["itens_com_preco"] == 1 and c.execute("select count(*) from resultados").fetchone()[0] == 1


def test_dia_da_busca_e_dias_velhos_sao_buscados_de_novo():
    c = banco.abrir(":memory:")
    for dia, b in (("2026-12-01", "2026-12-02"), ("2026-12-02", "2026-12-02"), ("2026-12-03", "2026-12-09")):
        c.execute("insert into dias values('RJ',?,?)", (dia, b))
    v = cli.coleta._dias_a_buscar(c, "RJ", date(2026, 12, 1), date(2026, 12, 4), 7)
    assert v == [date(2026, 12, 4), date(2026, 12, 2)]
    v = cli.coleta._dias_a_buscar(c, "RJ", date(2026, 12, 1), date(2026, 12, 3), 1)
    assert v[:2] == [date(2026, 12, 1), date(2026, 12, 2)]
