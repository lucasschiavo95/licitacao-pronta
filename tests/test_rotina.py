from datetime import date, datetime

import pytest
import requests

from radar import __main__ as cli
from radar import analise, banco, rotina
from radar.pncp import Pncp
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
