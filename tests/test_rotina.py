from datetime import date, datetime, timedelta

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
    assert "05/01 às 10h para 08/01 às 9h" in passo(c, cl)["mudaram"][0][1]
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
    monkeypatch.setattr(cli.coleta, "abertas", lambda c, *a: c.execute("insert or ignore into compras(id) values('x')") and c.commit() or {"editais": 1, "falhas": []})
    assert cli.main(["painel", "b"]) == 2 and not (tmp_path / "saida/b").exists()  # sem editais baixados, não gera painel vazio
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
    dados = saida._html(saida._sem_custo(e), "x").split('id="d" type="application/json">')[1].split("</script>")[0]
    assert '"itens"' in dados and "R$ 2,00" not in dados and "vendeu_por" not in dados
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


def _perfis(tmp_path, monkeypatch, *nomes):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "clientes").mkdir()
    for n in nomes:
        (tmp_path / f"clientes/{n}.json").write_text('{"nome":"B","ufs":["RJ"],"produtos":[{"nome":"L","termos":["lencol"]}]}')


def test_sem_comando_mostra_o_proximo_passo(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert cli.main([]) == 0 and "ficha saida/ficha.xlsx" in capsys.readouterr().out
    _perfis(tmp_path, monkeypatch, "exemplo", "acme")
    assert cli.main([]) == 0
    t = capsys.readouterr().out
    assert "atualizar acme" in t and "exemplo" not in t


def test_cliente_unico_nao_precisa_ser_dito(tmp_path, monkeypatch, capsys):
    _perfis(tmp_path, monkeypatch, "exemplo", "acme")
    assert cli.main(["painel"]) == 2 and "atualizar acme" in capsys.readouterr().err
    (tmp_path / "clientes/beta.json").write_text((tmp_path / "clientes/acme.json").read_text())
    with pytest.raises(SystemExit):
        cli.main(["painel"])
    assert "acme, beta" in capsys.readouterr().err
    assert cli.main(["painel", "nao-existe"]) == 2 and "acme, beta" in capsys.readouterr().err


def test_edital_aceita_numero_ou_link():
    x = "28606630000123-1-000135/2026"
    assert cli._id_do_edital(x) == x == cli._id_do_edital("https://pncp.gov.br/app/editais/28606630000123/2026/135")
    assert cli._id_do_edital("135/2026") is None


def test_erros_de_digitacao_em_portugues(tmp_path, monkeypatch, capsys):
    _perfis(tmp_path, monkeypatch, "acme")
    for args, diz in ((["atualiza"], "não conheço"), (["cadastrar"], "faltou informar"), (["analise"], "faltou o edital"),
                      (["analise", "acme", "135"], "não reconheci"), (["atualizar", "--limite", "x"], "esperava um número")):
        with pytest.raises(SystemExit):
            cli.main(args)
        e = capsys.readouterr().err
        assert diz in e and "error" not in e and "usage" not in e
    assert cli.main(["cadastrar", "nada.xlsx"]) == 2 and "não achei o arquivo" in capsys.readouterr().err


def test_painel_refaz_a_sugestao_com_os_custos_digitados(tmp_path):
    """A tela repete em JavaScript as regras de analise.py. Só roda onde houver Node com Playwright."""
    import json, shutil, subprocess
    from pathlib import Path
    from radar import cliente
    if not shutil.which("node") or subprocess.run(["node", "-e", "require('playwright')"], capture_output=True).returncode:
        pytest.skip("sem Node com Playwright")
    hoje = saida.agora()
    casos = [("Luva", 1, .5), ("Lençol", 10, 1), ("Gaze", 10, 9), ("Máscara", 10, 12), ("Touca", 10, None)]
    c = banco.abrir(tmp_path / "r.db")
    for n, (nome, teto, _) in enumerate(casos, 1):
        c.execute("insert into compras(id,cnpj,ano,seq,orgao,unidade,municipio,uf,objeto,situacao,encerra) values(?,?,?,?,?,?,?,?,?,1,?)",
                  (f"c{n}", str(n), 2026, n, f"ÓRGÃO {n}", "", "Resende", "RJ", nome, (hoje + timedelta(days=30)).isoformat(timespec="seconds")))
        c.execute("insert into itens(compra,n,descricao,qtd,unidade,unitario,situacao) values(?,1,?,100,'UNIDADE',?,1)", (f"c{n}", nome, teto))
    perfil = lambda com: cliente.Cliente(dict(nome="Teste", ufs=["RJ"], margem_minima=.25, produtos=[
        dict(nome=n, termos=[n], custo=x if com else None) for n, _, x in casos]), "teste")
    html = saida.painel(perfil(False), analise.analisar(c, perfil(False)), c, pasta=tmp_path)
    g = tmp_path / "g.json"
    es = analise.analisar(c, perfil(True))
    assert sorted(e["decisao"] for e in es) == ["Avaliar", "Avaliar", "Descartar", "Descartar", "Disputar"]
    g.write_text(json.dumps(dict(custos={n: x for n, _, x in casos if x}, editais=[{k: e[k] for k in ("id", "decisao", "motivo")} for e in es])))
    folha = saida.pacote(perfil(True), es[0], pasta=tmp_path)[0]
    r = subprocess.run(["node", str(Path(__file__).with_name("painel.js")), str(html), str(g), str(folha)], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr


def test_aviso_diz_orgao_cidade_e_dia_da_semana():
    e = dict(orgao="MUNICIPIO DE NOVA FRIBURGO", unidade="FUNDO MUNICIPAL DE SAUDE", municipio="Nova Friburgo", itens=[dict(produto="Lençol")],
             documentos=[], decisao="Disputar", motivo="Cabe.", sessao="2027-01-04T09:30:00", link="https://x", id="1-1-000001/2026")
    assert "Disputar: [Municipio de Nova Friburgo, seg., 04/01 às 9h30](https://x)" in rotina._linha(e)
    assert "[HOSPITAL X, Niterói, seg." in rotina._linha(dict(e, unidade="HOSPITAL X", municipio="Niterói")).replace("Hospital", "HOSPITAL")
