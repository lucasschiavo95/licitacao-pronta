"""Gera o painel, a análise de um edital e a planilha de lance."""
import json
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

BRASILIA = timezone(timedelta(hours=-3))
MODELO = Path(__file__).with_name("modelo.html")


def agora():
    """Hora de Brasília, a mesma do PNCP, qualquer que seja o relógio do computador."""
    return datetime.now(BRASILIA).replace(tzinfo=None)


def _html(dados, titulo):
    # "<" escapado: nenhum texto vindo de um edital consegue fechar o script
    js = json.dumps(dados, ensure_ascii=False).replace("<", "\\u003c").replace("\u2028", " ").replace("\u2029", " ")
    t = titulo.replace("&", "&amp;").replace("<", "&lt;")
    return MODELO.read_text(encoding="utf-8").replace("__TITULO__", t).replace("__DADOS__", js)


def _dados(cl, es, **k):
    return dict(cliente=cl.nome, aviso=cl.aviso, margem=cl.margem, gerado=datetime.now(BRASILIA).strftime("%Y-%m-%dT%H:%M"), fuso="Brasília",
                editais=es, **k)


def painel(cl, es, c=None, pasta="saida"):
    d = Path(pasta) / cl.slug
    d.mkdir(parents=True, exist_ok=True)
    n = {}
    if c is not None:
        m = ",".join("?" * len(cl.ufs))
        n["abertos"] = c.execute(f"select count(*) from compras where situacao=1 and encerra>? and uf in ({m})",
                                 (agora().isoformat(timespec="seconds"), *cl.ufs)).fetchone()[0]
        n["precos"] = c.execute("select count(*) from resultados").fetchone()[0]
    f = d / "painel.html"
    f.write_text(_html(_dados(cl, es, painel=True, totais=n), "Radar de licitações"), encoding="utf-8")
    return f


def _sem_custo(e):
    """A análise pode ser repassada: custo, margem e o que os revela ficam só na planilha."""
    itens = [{k: v for k, v in i.items() if k not in ("custo", "margem", "motivo", "situacao", "vendeu_por")} for i in e["itens"]]
    return {**{k: v for k, v in e.items() if k not in ("motivo", "decisao")}, "itens": itens}


def pacote(cl, e, pasta="saida"):
    """Análise para ler e planilha para calcular o lance."""
    d = Path(pasta) / cl.slug / re.sub(r"\W+", "-", e["id"])
    d.mkdir(parents=True, exist_ok=True)
    a, b = d / "analise.html", d / "lance.xlsx"
    a.write_text(_html({**_dados(cl, [_sem_custo(e)], painel=False), "margem": None}, "Análise de edital"), encoding="utf-8")
    planilha(cl, e, b)
    return [a, b]


def planilha(cl, e, destino):
    wb = Workbook()
    w = wb.active
    w.title = "Lance"
    F = lambda **k: Font(name="Arial", size=k.pop("size", 10), **k)
    entrada, topo = PatternFill("solid", fgColor="FFF7CC"), PatternFill("solid", fgColor="0B1F4B")
    fio = Border(bottom=Side(style="thin", color="D5DAE5"))
    w["A1"], w["A1"].font = f"Cálculo de lance: {e['unidade'] or e['orgao']}", F(size=14, bold=True)
    s = datetime.fromisoformat(e["sessao"])
    w["A2"] = f"Sessão {s:%d/%m/%Y %H:%M}. PNCP {e['id']}. Preencha as células amarelas; o resto é calculado."
    w["A3"] = "Os percentuais e o frete abaixo começam em zero. O cálculo só vale depois de preenchidos com os números da empresa."
    for r, (n, v, f) in enumerate([("Impostos sobre a venda", 0, "0.0%"), ("Outras despesas (% da venda)", 0, "0.0%"),
                                   ("Lucro mínimo (% da venda)", cl.margem, "0.0%"), ("Frete total do pedido (R$)", 0, "#,##0.00")], 5):
        w.cell(r, 1, n).font = F(bold=True)
        x = w.cell(r, 3, v)
        x.number_format, x.fill, x.font = f, entrada, F(color="0000FF")
    cab = ["Item", "Descrição no PNCP", "Quantidade", "Unidade", "Un. por embalagem", "Teto (R$)", "Seu custo por unidade (R$)",
           "Frete por embalagem (R$)", "Lance mínimo (R$)", "Folga até o teto", "Abaixo de 50% do teto (R$)",
           "Seu lance (R$)", "Total do lance (R$)", "Conferência"]
    L = 10
    for c, t in enumerate(cab, 1):
        x = w.cell(L, c, t)
        x.font, x.fill = F(bold=True, color="FFFFFF"), topo
        x.alignment = Alignment(wrap_text=True, vertical="center")
    fim = L + len(e["itens"])
    for r, i in enumerate(e["itens"], L + 1):
        for c, v in enumerate([i["n"], i["descricao"], i["qtd"], i["unidade"], i["por_embalagem"], i["unitario"], i["custo"]], 1):
            w.cell(r, c, v)
        w.cell(r, 8, f'=IF(SUM($C${L+1}:$C${fim})=0,0,$C$8/SUM($C${L+1}:$C${fim}))')
        w.cell(r, 9, f'=IF(OR(G{r}="",E{r}=""),"",IF($C$5+$C$6+$C$7>=1,"",ROUNDUP((G{r}*E{r}+H{r})/(1-$C$5-$C$6-$C$7),2)))')
        w.cell(r, 10, f'=IF(OR(I{r}="",F{r}=""),"",1-I{r}/F{r})')
        w.cell(r, 11, f'=IF(F{r}="","",F{r}*0.5)')
        w.cell(r, 13, f'=IF(L{r}="","",L{r}*C{r})')
        w.cell(r, 14, f'=IF(L{r}="","Preencha o lance",IF(AND(F{r}<>"",L{r}>F{r}),"Acima do teto",IF(I{r}="","Falta o custo",'
                      f'IF(L{r}<I{r},"Abaixo do seu mínimo",IF(AND(K{r}<>"",L{r}<K{r}),"Terá de provar o custo","Ok")))))')
        for c in range(1, 15):
            x = w.cell(r, c)
            x.font, x.border = F(color="0000FF" if c in (5, 7, 12) else "000000"), fio
            x.alignment = Alignment(wrap_text=c in (2, 14), vertical="top")
            x.number_format = {3: "#,##0", 10: "0.0%"}.get(c, "#,##0.00" if c in (6, 7, 8, 9, 11, 12, 13) else "General")
            if c in (5, 7, 12):
                x.fill = entrada
    w.cell(fim + 1, 12, "Total").font = F(bold=True)
    x = w.cell(fim + 1, 13, f"=SUM(M{L+1}:M{fim})")
    x.font, x.number_format = F(bold=True), "#,##0.00"
    w.cell(fim + 3, 1, "O frete é rateado pela quantidade. Lance abaixo de 50% do orçado costuma ser tratado como indício de preço "
                       "inexequível; confirme o percentual no edital.").font = F(color="525C72")
    for c in ("A2", "A3"):
        w[c].font = F(color="525C72")
    for c, t in enumerate([26, 60, 12, 12, 13, 11, 14, 13, 13, 11, 14, 12, 15, 22], 1):
        w.column_dimensions[get_column_letter(c)].width = t
    w.column_dimensions["A"].width = 30
    w.row_dimensions[L].height = 44
    w.freeze_panes = w.cell(L + 1, 3)
    q = wb.create_sheet("Documentos")
    for c, t in enumerate(["Documento", "Situação na sessão", "Validade", "Por que está aqui"], 1):
        x = q.cell(1, c, t)
        x.font, x.fill = F(bold=True, color="FFFFFF"), topo
    for r, d in enumerate(e["documentos"], 2):
        v = date.fromisoformat(d["validade"]) if d["validade"] else None
        for c, t in enumerate([d["nome"], d["situacao"], v, d["origem"]], 1):
            x = q.cell(r, c, t)
            x.font, x.border = F(), fio
            if c == 3:
                x.number_format = "dd/mm/yyyy"
    for c, t in zip("ABCD", (34, 22, 14, 34)):
        q.column_dimensions[c].width = t
    q.freeze_panes = "A2"
    wb.save(destino)
