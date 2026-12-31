"""Uso: python -m radar   (sem mais nada, mostra a situação e o próximo passo)"""
import argparse
import json
import re
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

from . import analise, banco, cadastro, cliente, coleta, proposta, rotina, saida
from .pncp import Pncp
from .texto import reais


def _mostrar(nome, r, t):
    todas = r.pop("falhas")
    falhas = [f for f in todas if "tempo esgotado" not in f]
    print(f"{nome}: " + ", ".join(f"{k.replace('_', ' ')} {v}" for k, v in r.items()) + f" ({time.monotonic() - t:.0f} s)")
    for f in falhas[:5]:
        print("  falhou:", f[:200])
    if len(falhas) > 5:
        print(f"  e mais {len(falhas) - 5} falhas")
    if len(todas) > len(falhas):
        print(f"  O tempo acabou com {len(todas) - len(falhas)} buscas pendentes.")
    if todas:
        print("  Rode de novo: só o que faltou será buscado.")
    return len(todas)


def _diaria(a):
    """Todos os clientes. Devolve 1 se algum não pôde ser atualizado, para a rotina avisar."""
    c, hoje, textos, ms, erros = banco.abrir(a.banco), saida.agora().date(), [], [], 0
    insiste = dict(tentativas=6, espera=4)  # o PNCP cai por alguns instantes com frequência
    d = Path("saida")
    d.mkdir(exist_ok=True)
    for f in ("resumo.md", "titulo.txt"):  # se algo falhar no meio, não sobra o aviso de ontem
        (d / f).write_text("", encoding="utf-8")
    if not Pncp().no_ar():
        print("O PNCP não respondeu. Nada foi atualizado; a próxima execução tenta de novo.", file=sys.stderr)
        return 1
    perfis = sorted(Path("clientes").glob("*.json"))
    if len(perfis) > 1:  # com clientes reais, o de exemplo sai da rotina
        perfis = [p for p in perfis if p.stem != "exemplo"]
    for p in perfis:
        try:
            cl = cliente.carregar(p.stem)
        except cliente.PerfilInvalido as e:
            print("Perfil com problema:", e, file=sys.stderr)
            textos.append(f"## {p.stem}\n\nO perfil tem um problema e não foi atualizado: {e}")
            erros += 1
            continue
        print(f"== {cl.nome}")
        t = time.monotonic()
        _mostrar("Histórico", coleta.historico(c, Pncp(limite=a.limite, **insiste), cl, hoje - timedelta(days=a.dias), hoje), t)
        api, t = Pncp(limite=a.limite, **insiste), time.monotonic()
        r = coleta.abertas(c, api, cl.ufs, hoje)
        lista_ok = r["editais"] and not any(" em " in f or f.startswith("página") for f in r["falhas"])
        _mostrar("Editais abertos", r, t)
        alvo = [e["id"] for e in analise.analisar(c, cl) if e["decisao"] != analise.DESCARTAR][:a.ler]
        _mostrar("Leitura dos editais", coleta.editais(c, api, alvo), t)
        es = analise.analisar(c, cl)
        saida.painel(cl, es, c)
        for e in es:
            if e["decisao"] == analise.DISPUTAR:
                saida.pacote(cl, e, c=c)
        if not lista_ok:  # lista incompleta: não compara, senão edital aberto pareceria ter saído
            print("  A lista veio incompleta; a comparação fica para a próxima vez.", file=sys.stderr)
            erros += 1
            continue
        m = rotina.comparar(c, cl, es, hoje)
        x = rotina.texto(cl, m)
        if x:
            textos.append(x)
            ms.append(m)
        rotina.confirmar(c, cl, es, m, hoje)
        print(f"  Novos {len(m['novos'])}, mudaram {len(m['mudaram'])}, prazo acabando {len(m['prazo'])}")
    rotina.limpar(c, hoje)
    (d / "resumo.md").write_text("\n\n".join(textos), encoding="utf-8")
    (d / "titulo.txt").write_text(rotina.titulo(ms, hoje) if ms else f"{hoje:%d/%m}: perfil com problema" if textos else "", encoding="utf-8")
    return 1 if erros else 0


def _cadastrar(a):
    try:
        slug, p = cadastro.cadastrar(a.arquivo, atualizar=a.atualizar)
    except cliente.PerfilInvalido as e:
        print("Não cadastrei:", e, file=sys.stderr)
        return 2
    cl = cliente.carregar(slug)
    print(f"Cadastrado: {p}")
    sem = [x.nome for x in cl.produtos if x.custo is None]
    if sem:
        print(f"  Sem custo: {', '.join(sem)}. A sugestão desses itens será sempre Avaliar.")
    if cl.documentos is None:
        print("  Documentos não informados.")
    c, curto = banco.abrir(a.banco), lambda t: t if len(t) <= 150 else t[:150].rsplit(" ", 1)[0] + " …"
    if c.execute("select 1 from itens limit 1").fetchone():
        print("\nItens abertos que combinam, no que já foi baixado:")
        for n, x in cadastro.encontrados(c, cl, saida.agora()).items():
            print(f"  {x['n']:4d}  {n}" + (f"\n        exemplo: {curto(x['exemplo'])}" if x["n"] else ""))
            for t in x["quase"]:
                print(f"        ficou de fora: {curto(t)}")
        print("  Se algo que ficou de fora é da empresa, copie as palavras dele para \"Como aparece nos editais\" na ficha.")
    for n, custo, meio in cadastro.custos_estranhos(c, cl):
        print(f"  Atenção: o custo de {n} é {reais(custo)}, e o mercado vende perto de {reais(meio)}. Confira se é o de uma unidade.")
    falta = "" if c.execute("select 1 from resultados limit 1").fetchone() else f"  {RODE} historico {slug}\n"
    print(f"\nPróximo passo:\n{falta}  {RODE} atualizar {slug}")
    return 0


RODE = "python -m radar"
PORTUGUES = {"usage: ": "uso: ", "positional arguments": "o que informar", "options": "opções", "show this help message and exit": "mostra esta ajuda",
             "the following arguments are required: %s": "faltou informar: %s", "unrecognized arguments: %s": "não entendi: %s",
             "argument %(argument_name)s: %(message)s": "%(argument_name)s: %(message)s",
             "invalid choice: %(value)r (choose from %(choices)s)": "não conheço %(value)r. Use um destes: %(choices)s",
             "invalid %(type)s value: %(value)r": "esperava um número, veio %(value)r", "expected one argument": "faltou o valor",
             "%(prog)s: error: %(message)s\n": "%(message)s\nRode python -m radar para ver o que fazer.\n"}


def _clientes():
    """Os clientes reais; o de exemplo só aparece quando está sozinho."""
    nomes = sorted(p.stem for p in Path("clientes").glob("*.json"))
    return [n for n in nomes if n != "exemplo"] or nomes


def _id_do_edital(t):
    """Aceita o número de controle ou o endereço da página do PNCP."""
    m = re.search(r"editais/(\d{14})/(\d{4})/(\d+)", t)
    if m:
        return f"{m[1]}-1-{int(m[3]):06d}/{m[2]}"
    return t if re.fullmatch(r"\d{14}-\d-\d{6}/\d{4}", t) else None


def _situacao(arquivo):
    """O que alguém que acabou de chegar precisa ver: como está e qual é o próximo passo."""
    nomes = _clientes()
    print("Radar de licitações\n")
    if not nomes:
        print(f"Nenhum cliente cadastrado. Comece pela ficha:\n  {RODE} ficha saida/ficha.xlsx")
        return 0
    c = banco.abrir(arquivo) if Path(arquivo).exists() else None
    tem = {t: c.execute(f"select count(*) from {t}").fetchone()[0] if c else 0 for t in ("compras", "resultados")}
    for n in nomes:
        f = Path("saida") / n / "painel.html"
        print(f"  {n}: " + (f"painel de {datetime.fromtimestamp(f.stat().st_mtime, saida.BRASILIA):%d/%m às %Hh%M}, em {f}" if f.exists() else "ainda sem painel"))
    n = nomes[0]
    if not tem["compras"]:
        print(f"\nPróximo passo: buscar os editais abertos e gerar o painel.\n  {RODE} atualizar {n}")
    elif not tem["resultados"]:
        print(f"\nPróximo passo: trazer os preços já homologados, para comparar. Leva alguns minutos.\n  {RODE} historico {n}")
    else:
        print(f"\nPróximo passo: atualizar tudo e ver o que mudou.\n  {RODE} diaria")
    print(f"""
Outros comandos:
  {RODE} analise EDITAL        análise e planilha de lance; aceita o número ou o link do PNCP
  {RODE} proposta EDITAL       proposta em Word, com os lances da planilha
  {RODE} ficha                 ficha em Excel para cadastrar uma empresa; com --cliente NOME, já preenchida
  {RODE} cadastrar FICHA.xlsx  cadastra a empresa a partir da ficha
  {RODE} -h                    todos os comandos""")
    return 0


def _sem_perfil(nome, e):
    print("Perfil com problema:", e, file=sys.stderr)
    if not (Path("clientes") / f"{nome}.json").exists() and _clientes():
        print("Clientes cadastrados:", ", ".join(_clientes()), file=sys.stderr)
    return 2


def _escolher_cliente(a, p):
    """Com um só cliente, não precisa dizer qual é. Em analise e proposta, o edital pode vir sozinho."""
    if a.cmd in ("analise", "proposta"):
        if a.edital is None and a.cliente:
            a.cliente, a.edital = None, a.cliente
        if a.edital is None:
            p.error("faltou o edital. Use o número de controle ou o link da página dele no PNCP.")
        a.edital = _id_do_edital(a.edital) or p.error(f"não reconheci o edital {a.edital!r}. Use o número de controle, como "
                                                      "28606630000123-1-000135/2026, ou o link da página dele no PNCP.")
    if a.cliente is None:
        nomes = _clientes()
        if len(nomes) != 1:
            p.error(f"diga qual cliente: {', '.join(nomes)}." if nomes else f"nenhum cliente cadastrado. Comece com: {RODE} ficha saida/ficha.xlsx")
        a.cliente = nomes[0]


def main(argv=None):
    argparse._ = lambda t: PORTUGUES.get(t, t)  # as mensagens do argparse são em inglês
    p = argparse.ArgumentParser(prog="radar", description="Encontra e analisa licitações para um cliente.")
    s = p.add_subparsers(dest="cmd")
    for n, h in (("atualizar", "busca editais, lê os melhores e gera o painel"),
                 ("historico", "busca preços homologados para comparação"),
                 ("painel", "gera o painel de novo sem acessar a internet"),
                 ("analise", "gera a análise e a planilha de um edital"),
                 ("proposta", "gera a minuta da proposta em Word com os lances da planilha")):
        q = s.add_parser(n, help=h)
        q.add_argument("cliente", nargs="?", help="nome do arquivo em clientes/; dispensável se só houver um")
        q.add_argument("--banco", default="dados/radar.db")
        if n == "atualizar":
            q.add_argument("--ler", type=int, default=15, help="quantos editais ler por inteiro (padrão 15)")
        if n == "historico":
            q.add_argument("--dias", type=int, default=120)
        if n in ("analise", "proposta"):
            q.add_argument("edital", nargs="?", help="número de controle ou link do PNCP")
        if n == "analise":
            q.add_argument("--nota", action="append", help="ponto de atenção que você achou no edital; sai no começo da análise. Pode repetir")
        if n in ("atualizar", "historico"):
            q.add_argument("--limite", type=int, help="segundos máximos; o que faltar fica para a próxima vez")
    q = s.add_parser("ficha", help="cria a ficha em Excel para a empresa preencher")
    q.add_argument("destino", nargs="?")
    q.add_argument("--cliente", help="traz a ficha já preenchida com os dados deste cliente, para atualizar")
    q = s.add_parser("cadastrar", help="cadastra o cliente a partir da ficha preenchida")
    q.add_argument("arquivo")
    q.add_argument("--atualizar", action="store_true", help="troca os dados de um cliente que já existe")
    q.add_argument("--banco", default="dados/radar.db")
    q = s.add_parser("diaria", help="atualiza todos os clientes e resume o que mudou")
    q.add_argument("--banco", default="dados/radar.db")
    q.add_argument("--dias", type=int, default=150)
    q.add_argument("--ler", type=int, default=15)
    q.add_argument("--limite", type=int, default=480, help="segundos máximos por etapa e cliente")
    a = p.parse_args(argv)
    if a.cmd is None:
        return _situacao("dados/radar.db")
    if a.cmd == "diaria":
        return _diaria(a)
    if a.cmd == "ficha":
        d = None
        if a.cliente:
            try:
                cliente.carregar(a.cliente)
            except cliente.PerfilInvalido as e:
                return _sem_perfil(a.cliente, e)
            d = json.loads((Path("clientes") / f"{a.cliente}.json").read_text(encoding="utf-8"))
        a.destino = a.destino or ("saida/ficha.xlsx" if not d else f"saida/ficha-{a.cliente}.xlsx")
        if Path(a.destino).exists():
            print(f"{a.destino} já existe. Escolha outro nome.", file=sys.stderr)
            return 2
        print("Criado:", cadastro.ficha(a.destino, d))
        print(f"Preencha as células amarelas e depois rode: {RODE} cadastrar {a.destino}" + (" --atualizar" if d else ""))
        return 0
    if a.cmd == "cadastrar":
        return _cadastrar(a)
    _escolher_cliente(a, p)
    try:
        cl = cliente.carregar(a.cliente)
    except cliente.PerfilInvalido as e:
        return _sem_perfil(a.cliente, e)
    c, hoje, falhas = banco.abrir(a.banco), saida.agora().date(), 0
    if a.cmd == "historico":
        t = time.monotonic()
        falhas += _mostrar("Histórico", coleta.historico(c, Pncp(limite=a.limite), cl, hoje - timedelta(days=a.dias), hoje), t)
        return 1 if falhas else 0
    if a.cmd == "atualizar":
        api, t = Pncp(limite=a.limite), time.monotonic()
        falhas += _mostrar("Editais abertos", coleta.abertas(c, api, cl.ufs, hoje), t)
        alvo = [e["id"] for e in analise.analisar(c, cl) if e["decisao"] != analise.DESCARTAR][:a.ler]
        t = time.monotonic()
        falhas += _mostrar("Leitura dos editais", coleta.editais(c, api, alvo), t)
    if not c.execute("select 1 from compras limit 1").fetchone():
        if a.cmd == "atualizar":
            print("Nenhum edital foi baixado. O PNCP pode estar fora do ar; tente de novo em alguns minutos.", file=sys.stderr)
        else:
            print(f"Ainda não há editais baixados. Rode primeiro: {RODE} atualizar {cl.slug}", file=sys.stderr)
        return 2
    es = analise.analisar(c, cl)
    if a.cmd in ("analise", "proposta"):
        e = next((e for e in es if e["id"] == a.edital), None)
        if not e:
            print("Esse edital já encerrou, ainda não foi baixado ou não tem produto deste cliente. "
                  f"Para baixar os novos: {RODE} atualizar {cl.slug}", file=sys.stderr)
            return 2
        if a.cmd == "proposta":
            d = saida.pasta_do_edital(cl, e)
            try:
                f, total, avisos = proposta.gerar(cl, e, d / "lance.xlsx", d / "proposta.docx", saida.agora())
            except proposta.LanceInvalido as x:
                print("Proposta não gerada:", x, file=sys.stderr)
                return 2
            print(f"Criado: {f}\nTotal: R$ {proposta._br(total)}")
            for x in avisos:
                print("  Atenção,", x)
            print("Confira o que está em amarelo. Se o edital tiver modelo de proposta, use o dele.")
            return 0
        for f in saida.pacote(cl, {**e, "notas": a.nota or []}, c=c):
            print("Criado:", f)
        print(f"Preencha as células amarelas da planilha e depois rode: {RODE} proposta {cl.slug} {e['id']}")
        return 0
    print("Painel:", saida.painel(cl, es, c).resolve())
    for d in (analise.DISPUTAR, analise.AVALIAR, analise.DESCARTAR):
        print(f"  {d}: {sum(e['decisao'] == d for e in es)}")
    if not c.execute("select 1 from resultados limit 1").fetchone():
        print(f"Ainda não há preços homologados para comparar. Traga com: {RODE} historico {cl.slug}")
    if es:
        print(f"Para a análise e a planilha de um edital: {RODE} analise {cl.slug} {es[0]['id']}")
    return 1 if falhas else 0


if __name__ == "__main__":
    sys.exit(main())
