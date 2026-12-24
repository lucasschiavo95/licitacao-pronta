"""Uso: python -m radar atualizar CLIENTE   (veja o README)"""
import argparse
import sys
import time
from datetime import timedelta
from pathlib import Path

from . import analise, banco, cadastro, cliente, coleta, proposta, rotina, saida
from .pncp import Pncp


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
                saida.pacote(cl, e)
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
    achados = cadastro.encontrados(banco.abrir(a.banco), cl, saida.agora())
    if any(achados.values()):
        print("Itens abertos que combinam, no que já foi baixado:")
        for n, q in achados.items():
            print(f"  {q:4d}  {n}" + ("" if q else "  (confira as palavras na ficha)"))
        print("  Confira no painel se são mesmo os produtos da empresa.")
    print(f"Agora rode: python -m radar historico {slug}  e depois  python -m radar atualizar {slug}")
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(prog="radar", description="Encontra e analisa licitações para um cliente.")
    s = p.add_subparsers(dest="cmd", required=True)
    for n, h in (("atualizar", "busca editais, lê os melhores e gera o painel"),
                 ("historico", "busca preços homologados para comparação"),
                 ("painel", "gera o painel de novo sem acessar a internet"),
                 ("analise", "gera a análise e a planilha de um edital"),
                 ("proposta", "gera a minuta da proposta em Word com os lances da planilha")):
        q = s.add_parser(n, help=h)
        q.add_argument("cliente")
        q.add_argument("--banco", default="dados/radar.db")
        if n == "atualizar":
            q.add_argument("--ler", type=int, default=15, help="quantos editais ler por inteiro (padrão 15)")
        if n == "historico":
            q.add_argument("--dias", type=int, default=120)
        if n in ("analise", "proposta"):
            q.add_argument("edital", help="número de controle do PNCP")
        if n in ("atualizar", "historico"):
            q.add_argument("--limite", type=int, help="segundos máximos; o que faltar fica para a próxima vez")
    q = s.add_parser("ficha", help="cria a ficha em Excel para a empresa preencher")
    q.add_argument("destino", nargs="?", default="saida/ficha.xlsx")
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
    if a.cmd == "diaria":
        return _diaria(a)
    if a.cmd == "ficha":
        if Path(a.destino).exists():
            print(f"{a.destino} já existe. Escolha outro nome.", file=sys.stderr)
            return 2
        print("Criado:", cadastro.ficha(a.destino))
        return 0
    if a.cmd == "cadastrar":
        return _cadastrar(a)
    try:
        cl = cliente.carregar(a.cliente)
    except cliente.PerfilInvalido as e:
        print("Perfil com problema:", e, file=sys.stderr)
        return 2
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
    es = analise.analisar(c, cl)
    if a.cmd in ("analise", "proposta"):
        e = next((e for e in es if e["id"] == a.edital), None)
        if not e:
            print("Esse edital não está aberto no banco ou não tem produto do cliente.", file=sys.stderr)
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
        for f in saida.pacote(cl, e):
            print("Criado:", f)
        return 0
    print("Painel:", saida.painel(cl, es, c))
    for d in (analise.DISPUTAR, analise.AVALIAR, analise.DESCARTAR):
        print(f"  {d}: {sum(e['decisao'] == d for e in es)}")
    return 1 if falhas else 0


if __name__ == "__main__":
    sys.exit(main())
