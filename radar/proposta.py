"""Minuta da proposta em Word, com os lances preenchidos na planilha."""
import math
import re
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_COLOR_INDEX
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor
from openpyxl import load_workbook

from .texto import medidas, numero

MESES = "janeiro fevereiro março abril maio junho julho agosto setembro outubro novembro dezembro".split()
_U = ("zero um dois três quatro cinco seis sete oito nove dez onze doze treze quatorze quinze dezesseis dezessete dezoito "
      "dezenove").split()
_D = "vinte trinta quarenta cinquenta sessenta setenta oitenta noventa".split()
_C = "cento duzentos trezentos quatrocentos quinhentos seiscentos setecentos oitocentos novecentos".split()


class LanceInvalido(ValueError):
    pass


def _ate_999(n):
    if n == 100:
        return "cem"
    p = []
    if n >= 100:
        p.append(_C[n // 100 - 1])
        n %= 100
    if n >= 20:
        p.append(_D[n // 10 - 2])
        n %= 10
    if n:
        p.append(_U[n])
    return " e ".join(p)


def _inteiro(n):
    grupos, nomes = [], [("", ""), (" mil", " mil"), (" milhão", " milhões"), (" bilhão", " bilhões")]
    for um, varios in nomes:
        n, g = divmod(n, 1000)
        if g:
            grupos.insert(0, (g, "mil" if um == " mil" and g == 1 else _ate_999(g) + (um if g == 1 else varios)))
    if not grupos:
        return "zero"
    *antes, (g, ultimo) = grupos
    if not antes:
        return ultimo
    # "mil e cem", "mil e vinte", mas "mil cento e vinte"
    return ", ".join(t for _, t in antes) + (" e " if g < 100 or g % 100 == 0 else " ") + ultimo


def extenso(v):
    """Valor em reais por extenso, até bilhões."""
    centavos = int((Decimal(str(v)) * 100).to_integral_value(ROUND_HALF_UP))
    r, c = divmod(centavos, 100)
    p = []
    if r:
        p.append(_inteiro(r) + (" de reais" if r >= 10**6 and r % 10**6 == 0 else " real" if r == 1 else " reais"))
    if c or not r:
        p.append(_inteiro(c) + (" centavo" if c == 1 else " centavos"))
    return " e ".join(p)


def _br(v, casas=2):
    return f"{v:,.{casas}f}".translate(str.maketrans(",.", ".,"))


def _unitario(v):
    """Duas casas; até quatro quando o lance tem fração de centavo."""
    casas = max(2, min(4, -v.normalize().as_tuple().exponent))
    return "R$ " + _br(v, casas)


def ler_lances(arquivo, e, cl=None):
    """Lê a planilha preenchida. Devolve (itens com lance, avisos). Erro que invalidaria a proposta interrompe."""
    if not Path(arquivo).exists():
        raise LanceInvalido(f"não achei {arquivo}. Gere com o comando analise e preencha a coluna Seu lance.")
    w = load_workbook(arquivo)["Lance"]
    cab = next((r for r in range(1, 30) if w.cell(r, 1).value == "Item"), None)
    col = {str(x.value): x.column for x in w[cab]} if cab else {}
    if not {"Seu lance (R$)", "Marca e modelo", "Registro na Anvisa"} <= set(col):
        raise LanceInvalido("a planilha é de uma versão antiga; gere outra com o comando analise")
    num = numero
    taxas = sum(num(w.cell(r, 3).value) or 0 for r in (5, 6, 7))
    if taxas >= 1:
        raise LanceInvalido(f"impostos, despesas e lucro somam {taxas:.0%} da venda; confira os percentuais no alto da planilha")
    frete = num(w.cell(8, 3).value) or 0
    por_n, itens, avisos, erros = {i["n"]: i for i in e["itens"]}, [], [], []
    for r in range(cab + 1, w.max_row + 1):
        n = w.cell(r, 1).value
        if not isinstance(n, int):
            break
        v = w.cell(r, col["Seu lance (R$)"]).value
        v = v if num(v) is None else num(v)
        if v in (None, ""):
            continue
        i = por_n.get(n)
        if not i:
            erros.append(f"o item {n} não está mais neste edital")
            continue
        if not num(v) or v <= 0:
            erros.append(f"o lance do item {n} precisa ser um número maior que zero")
            continue
        v = Decimal(str(v))
        if v != round(v, 4):
            erros.append(f"o lance do item {n} tem mais de 4 casas decimais")
            continue
        if i["unitario"] and v > Decimal(str(i["unitario"])):
            erros.append(f"o lance do item {n} ({_unitario(v)}) passa do teto (R$ {_br(i['unitario'])})")
            continue
        custo, emb = num(w.cell(r, col["Seu custo por unidade (R$)"]).value), num(w.cell(r, col["Un. por embalagem"]).value)
        qtds = sum(x["qtd"] for x in e["itens"])
        if custo and emb:
            minimo = math.ceil((custo * emb + (frete / qtds if qtds else 0)) / (1 - taxas) * 100 - 1e-9) / 100
            if v < Decimal(str(minimo)):
                avisos.append(f"item {n}: o lance está abaixo do seu mínimo (R$ {_br(minimo)})")
        else:
            avisos.append(f"item {n}: sem {'a quantidade por embalagem' if custo else 'o custo'}, não dá para saber se o lance dá lucro")
        if i["unitario"] and v < Decimal(str(i["unitario"])) / 2:
            avisos.append(f"item {n}: o lance fica abaixo de 50% do teto e o órgão pode pedir prova de custo")
        pedida, minhas = medidas(i["descricao"]), next((p.medidas for p in cl.produtos if p.nome == i["produto"]), []) if cl else []
        if pedida and minhas and not set(pedida) & set(minhas):
            m = lambda x: " x ".join(f"{y:g}".replace(".", ",") for y in x) + " cm"
            avisos.append(f"item {n}: o edital pede {m(pedida[0])} e o seu produto tem {m(minhas[0])}; veja se ele aceita a diferença")
        marca, reg = (str(w.cell(r, col[k]).value or "").strip() for k in ("Marca e modelo", "Registro na Anvisa"))
        if not marca:
            avisos.append(f"item {n}: falta a marca e o modelo")
        total = (v * Decimal(str(i["qtd"]))).quantize(Decimal("0.01"), ROUND_HALF_UP)
        itens.append(dict(i, lance=v, total_lance=total, marca=marca, registro=reg))
    if erros:
        raise LanceInvalido("\n  - ".join(["corrija a planilha:", *erros]))
    if not itens:
        raise LanceInvalido(f"nenhum lance preenchido. Abra {arquivo} e preencha a coluna Seu lance dos itens que quer disputar.")
    return itens, avisos


def _sombra(cel, cor):
    s = OxmlElement("w:shd")
    for k, v in (("val", "clear"), ("color", "auto"), ("fill", cor)):
        s.set(qn(f"w:{k}"), v)
    cel._tc.get_or_add_tcPr().append(s)


def _marca(p, texto):
    """O que ainda precisa de alguém fica em amarelo."""
    r = p.add_run(texto)
    r.font.highlight_color = WD_COLOR_INDEX.YELLOW
    return r


def gerar(cl, e, planilha, destino, hoje=None):
    itens, avisos = ler_lances(planilha, e, cl)
    hoje, emp = hoje or datetime.now(), cl.empresa
    ex = {x["id"]: x for x in e.get("exigencias") or [] if x["estado"] == "exige"}
    doc = Document()
    s = doc.sections[0]
    s.page_width, s.page_height = Cm(21), Cm(29.7)
    s.left_margin = s.right_margin = Cm(2)
    s.top_margin = s.bottom_margin = Cm(2)
    n = doc.styles["Normal"]
    n.font.name, n.font.size = "Arial", Pt(10)
    n.element.get_or_add_rPr().get_or_add_rFonts().set(qn("w:eastAsia"), "Arial")
    n.paragraph_format.space_after = Pt(6)

    def titulo(t):
        p = doc.add_heading(t, 2)
        p.paragraph_format.space_before, p.paragraph_format.space_after = Pt(12), Pt(4)
        for r in p.runs:
            r.font.name, r.font.size, r.font.color.rgb = "Arial", Pt(11), RGBColor(0x0B, 0x1F, 0x4B)

    def campo(rotulo, valor):
        p = doc.add_paragraph()
        p.paragraph_format.space_after = Pt(2)
        p.add_run(rotulo + ": ").bold = True
        p.add_run(valor) if valor else _marca(p, "[preencher]")

    p = doc.add_paragraph()
    _marca(p, "MINUTA. Se o edital trouxer um modelo de proposta, use o modelo dele. Preencha ou confira tudo o que está em "
              "amarelo e apague esta linha antes de assinar.").bold = True
    if cl.ficticio:
        _marca(doc.add_paragraph(), "Empresa fictícia: documento de demonstração, sem validade.").bold = True
    p = doc.add_heading("Proposta de preços", 1)
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    for r in p.runs:
        r.font.name, r.font.size, r.font.color.rgb = "Arial", Pt(15), RGBColor(0x0B, 0x1F, 0x4B)
    campo("Ao", f"{e['unidade'] or e['orgao']}, {e['municipio']}/{e['uf']}")
    sessao = datetime.fromisoformat(e["sessao"])
    campo("Referência", f"{e['modalidade'].replace(' - ', ' ')} nº {e['numero']}, sessão em {sessao:%d/%m/%Y às %H:%M}")
    campo("Número no PNCP", e["id"])
    campo("Objeto", e["objeto"])

    titulo("Empresa")
    for rotulo, k in (("Razão social", "razao_social"), ("CNPJ", "cnpj"), ("Endereço", "endereco"), ("E-mail", "email"),
                      ("Telefone", "telefone"), ("Dados bancários", "banco")):
        campo(rotulo, emp.get(k))

    titulo("Itens")
    larg = [1.1, 6.6, 3.1, 1.7, 2.1, 2.4]
    t = doc.add_table(1, 6)
    t.style, t.alignment, t.autofit = "Table Grid", WD_TABLE_ALIGNMENT.CENTER, False
    for c, x in enumerate(["Item", "Descrição", "Marca, modelo e registro", "Quant.", "Unitário", "Total"]):
        q = t.rows[0].cells[c]
        q.text = ""
        r = q.paragraphs[0].add_run(x)
        r.bold, r.font.color.rgb = True, RGBColor(0xFF, 0xFF, 0xFF)
        _sombra(q, "0B1F4B")
    h = OxmlElement("w:tblHeader")
    h.set(qn("w:val"), "true")
    t.rows[0]._tr.get_or_add_trPr().append(h)
    for i in itens:
        linha = t.add_row()
        nao_quebra = OxmlElement("w:cantSplit")
        linha._tr.get_or_add_trPr().append(nao_quebra)
        cs = linha.cells
        qtd = _br(i["qtd"], 0 if float(i["qtd"]).is_integer() else 2)
        for c, x in ((0, str(i["n"])), (1, i["descricao"]), (3, f"{qtd} {i['unidade'] or ''}".strip()),
                     (4, _unitario(i["lance"])), (5, "R$ " + _br(i["total_lance"]))):
            cs[c].text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", " ", x)
        m = cs[2].paragraphs[0]
        m.add_run(i["marca"]) if i["marca"] else _marca(m, "[marca e modelo]")
        m.add_run("\n")
        m.add_run("Anvisa " + i["registro"]) if i["registro"] else _marca(m, "[registro ou isenção na Anvisa]")
        for c in (3, 4, 5):
            cs[c].paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.RIGHT
    for c, l in zip(t.columns, larg):  # o Word usa a largura da célula; o LibreOffice, a da coluna
        c.width = Cm(l)
    for linha in t.rows:
        for q, l in zip(linha.cells, larg):
            q.width = Cm(l)
            for p in q.paragraphs:
                p.paragraph_format.space_after = Pt(1)
                for r in p.runs:
                    r.font.size = Pt(8.5)
    total = sum(i["total_lance"] for i in itens)
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(8)
    p.add_run(f"Valor total: R$ {_br(total)}").bold = True
    p.add_run(f" ({extenso(total)}).")

    titulo("Condições")
    for rotulo, k in (("Validade da proposta", "validade"), ("Prazo de entrega", "entrega"), ("Pagamento", "pagamento")):
        p = doc.add_paragraph()
        p.paragraph_format.space_after = Pt(2)
        p.add_run(rotulo + ": ").bold = True
        if k in ex and ex[k]["valor"]:
            pr = (ex[k]["provas"] or [{}])[0]
            onde = f", página {pr['pagina']} de {pr['arquivo']}" if pr.get("pagina") else ""
            _marca(p, f"{ex[k]['valor']} [confira no edital{onde}]")
        else:
            _marca(p, "[copiar do edital]")

    titulo("Declarações")
    doc.add_paragraph("Os preços incluem todos os custos do fornecimento: tributos, frete, embalagem, encargos e demais despesas.")
    doc.add_paragraph("Esta proposta compreende a integralidade dos custos para atendimento dos direitos trabalhistas assegurados na "
                      "Constituição Federal, nas leis trabalhistas, nas normas infralegais, nas convenções coletivas de trabalho e nos "
                      "termos de ajustamento de conduta vigentes na data de sua entrega (art. 63, § 1º, da Lei nº 14.133/2021).")
    doc.add_paragraph("A empresa conhece e aceita as condições do edital e de seus anexos.")
    _marca(doc.add_paragraph(), "[acrescente outras declarações que o edital pedir]")

    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(14)
    _marca(p, "[cidade]")
    p.add_run(f", {hoje.day} de {MESES[hoje.month - 1]} de {hoje.year}.")
    p = doc.add_paragraph("\n______________________________________")
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.keep_with_next = True
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.add_run(emp["representante"]) if emp.get("representante") else _marca(p, "[nome do representante]")
    p.add_run(", " + emp["cargo"]) if emp.get("cargo") else None
    p.add_run("\n")
    _marca(p, "[CPF]")
    doc.save(destino)
    return Path(destino), total, avisos
