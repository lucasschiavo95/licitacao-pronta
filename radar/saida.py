"""Gera o painel, a análise de um edital e a planilha de lance."""
import json
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.worksheet.properties import PageSetupProperties

from . import analise, banco, prazos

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


def _dados(cl, es, c=None, **k):
    ano = agora().year  # o painel recalcula os dias úteis quando é aberto
    return dict(feriados=sorted(d.isoformat() for x in (ano, ano + 1) for d in prazos.feriados(x)), cliente=cl.nome, aviso=cl.aviso, margem=cl.margem,
                gerado=c is not None and banco.buscado_em(c, cl.ufs) or agora().strftime("%Y-%m-%dT%H:%M"), fuso="Brasília",
                editais=es, **k)


def painel(cl, es, c=None, pasta="saida"):
    d = Path(pasta) / cl.slug
    d.mkdir(parents=True, exist_ok=True)
    n = {}
    if c is not None:
        # quem marcou "Vou disputar" ainda precisa do edital depois da sessão; os outros a página esconde
        es = es + analise.analisar(c, cl, agora(), passados=60)
        m = ",".join("?" * len(cl.ufs))
        n["abertos"] = c.execute(f"select count(*) from compras where situacao=1 and encerra>? and uf in ({m})",
                                 (agora().isoformat(timespec="seconds"), *cl.ufs)).fetchone()[0]
        n["precos"] = c.execute("select count(*) from resultados").fetchone()[0]
    f = d / "painel.html"
    f.write_text(_html(_dados(cl, es, c, painel=True, totais=n), "Radar de licitações"), encoding="utf-8")
    return f


def _sem_custo(e):
    """A análise pode ser repassada: custo, margem e o que os revela ficam só na planilha."""
    itens = [{k: v for k, v in i.items() if k not in ("custo", "margem", "motivo", "situacao", "vendeu_por")} for i in e["itens"]]
    return {**{k: v for k, v in e.items() if k not in ("motivo", "decisao")}, "itens": itens}


def pasta_do_edital(cl, e, pasta="saida"):
    return Path(pasta) / cl.slug / re.sub(r"\W+", "-", e["id"])


def pacote(cl, e, pasta="saida", c=None):
    """Análise para ler e planilha para calcular o lance."""
    d = pasta_do_edital(cl, e, pasta)
    d.mkdir(parents=True, exist_ok=True)
    a, b = d / "analise.html", d / "lance.xlsx"
    a.write_text(_html({**_dados(cl, [_sem_custo(e)], c, painel=False), "margem": None}, "Análise de edital"), encoding="utf-8")
    if _preenchida(b, e):  # não apaga o trabalho de quem já preencheu
        b = d / "lance-novo.xlsx"
    planilha(cl, e, b)
    return [a, b]


def _preenchida(arquivo, e):
    """Alguém já mexeu nas células amarelas? Na dúvida, conta como preenchida."""
    if not arquivo.exists():
        return False
    try:
        w, por_n = load_workbook(arquivo)["Lance"], {i["n"]: i for i in e["itens"]}
        if any(w.cell(r, 3).value for r in (5, 6, 8)):
            return True
        for r in range(11, w.max_row + 1):
            i = por_n.get(w.cell(r, 1).value)
            if i and (any(w.cell(r, c).value not in (None, "") for c in (12, 15, 16))
                      or (w.cell(r, 5).value, w.cell(r, 7).value) != (i["por_embalagem"], i["custo"])):
                return True
        return False
    except Exception:
        return True


def planilha(cl, e, destino):
    wb = Workbook()
    w = wb.active
    w.title = "Lance"
    F = lambda **k: Font(name="Arial", size=k.pop("size", 10), **k)
    entrada, topo = PatternFill("solid", fgColor="FFF7CC"), PatternFill("solid", fgColor="0B6660")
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
           "Seu lance (R$)", "Total do lance (R$)", "Conferência", "Marca e modelo", "Registro na Anvisa"]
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
        w.cell(r, 13, f'=IF(ISNUMBER(L{r}),L{r}*C{r},"")')
        w.cell(r, 14, f'=IF(L{r}="","Preencha o lance",IF(NOT(ISNUMBER(L{r})),"Digite só o número, sem R$",IF(AND(F{r}<>"",L{r}>F{r}),"Acima do teto",IF(E{r}="","Diga quantas unidades vêm na embalagem",IF(G{r}="","Falta o custo",IF(I{r}="","Confira os percentuais",'
                      f'IF(L{r}<I{r},"Abaixo do seu mínimo",IF(AND(K{r}<>"",L{r}<K{r}),"Terá de provar o custo","Ok"))))))))')
        for c in range(1, 17):
            x = w.cell(r, c)
            x.font, x.border = F(color="0000FF" if c in (5, 7, 12, 15, 16) else "000000"), fio
            x.alignment = Alignment(wrap_text=c in (2, 14, 15, 16), vertical="top")
            x.number_format = {3: "#,##0", 10: "0.0%"}.get(c, "#,##0.00" if c in (6, 7, 8, 9, 11, 12, 13) else "General")
            if c in (5, 7, 12, 15, 16):
                x.fill = entrada
    w.cell(fim + 1, 12, "Total").font = F(bold=True)
    x = w.cell(fim + 1, 13, f"=SUM(M{L+1}:M{fim})")
    x.font, x.number_format = F(bold=True), "#,##0.00"
    w.cell(fim + 3, 1, "O frete é rateado pela quantidade. Lance abaixo de 50% do orçado costuma ser tratado como indício de preço "
                       "inexequível; confirme o percentual no edital.").font = F(color="525C72")
    for c in ("A2", "A3"):
        w[c].font = F(color="525C72")
    for c, t in enumerate([26, 60, 12, 12, 13, 11, 14, 13, 13, 11, 14, 12, 15, 22, 26, 20], 1):
        w.column_dimensions[get_column_letter(c)].width = t
    w.column_dimensions["A"].width = 8  # os rótulos do alto ocupam também a coluna B
    so_numero = DataValidation(type="decimal", operator="greaterThanOrEqual", formula1="0", allow_blank=True, showErrorMessage=True,
                               errorTitle="Só o número", error="Digite só o número, sem R$ e sem texto. Exemplo: 7,50")
    w.add_data_validation(so_numero)
    for faixa in ("C5:C8", f"E{L+1}:E{fim}", f"G{L+1}:G{fim}", f"L{L+1}:L{fim}"):
        so_numero.add(faixa)
    w.row_dimensions[L].height = 44
    w.freeze_panes = w.cell(L + 1, 3)
    w.page_setup.orientation, w.page_setup.fitToHeight, w.sheet_properties.pageSetUpPr = "landscape", 0, PageSetupProperties(fitToPage=True)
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
