"""Ficha em Excel que a empresa preenche, e a conversão dela no perfil do cliente."""
import json
import re
from datetime import date, datetime
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.worksheet.properties import PageSetupProperties

from . import precos
from .cliente import Cliente, PerfilInvalido
from .documentos import NOMES
from .texto import _DIM, medidas, normalizar, numero

UFS = set("AC AL AM AP BA CE DF ES GO MA MG MS MT PA PB PE PI PR RJ RN RO RR RS SC SE SP TO".split())
ESTADOS = {"acre": "AC", "alagoas": "AL", "amazonas": "AM", "amapa": "AP", "bahia": "BA", "ceara": "CE", "distrito federal": "DF",
           "espirito santo": "ES", "goias": "GO", "maranhao": "MA", "minas gerais": "MG", "mato grosso do sul": "MS", "mato grosso": "MT",
           "para": "PA", "paraiba": "PB", "pernambuco": "PE", "piaui": "PI", "parana": "PR", "rio de janeiro": "RJ",
           "rio grande do norte": "RN", "rondonia": "RO", "roraima": "RR", "rio grande do sul": "RS", "santa catarina": "SC",
           "sergipe": "SE", "sao paulo": "SP", "tocantins": "TO"}
RAMO = "hospitalar; medic; saude; enfermag; insumo; penso; correlato; cirurg; descartav; esteriliz"
LIGACAO = {"de", "da", "do", "das", "dos", "para", "p", "com", "e", "em", "a", "o", "x", "cm", "mm", "m", "un"}
# (chave, pergunta, valor inicial, ajuda)
EMPRESA = [
    ("nome", "Nome da empresa", None, "Como você a chama no dia a dia."),
    ("razao_social", "Razão social", None, "Vai na proposta."),
    ("cnpj", "CNPJ", None, "Vai na proposta."),
    ("endereco", "Endereço completo", None, "Rua, número, bairro, cidade, UF e CEP."),
    ("email", "E-mail", None, "Para o órgão responder."),
    ("telefone", "Telefone", None, "Com DDD."),
    ("representante", "Quem assina", None, "Nome completo do representante legal."),
    ("cargo", "Cargo de quem assina", None, "Sócio, gerente, procurador."),
    ("porte", "É ME ou EPP?", "Sim", "Sim ou Não. Muda os itens reservados a pequenas empresas."),
    ("ufs", "Estados onde entrega", "RJ", "Siglas separadas por ponto e vírgula: RJ; ES."),
    ("margem", "Sobra mínima sobre a venda", 0.25, "Precisa pagar imposto, frete e lucro. 25% é só um ponto de partida."),
    ("ramo", "Palavras do ramo", RAMO, "Filtram o histórico de preços. As que já estão aqui servem para saúde."),
]
PRODUTOS = ["Produto", "Como aparece nos editais", "Não pode conter", "Medidas", "Custo de UMA unidade (R$)"]
EXEMPLO = ["EXEMPLO: Manta SMS 75 x 75", "manta sms; esteriliza sms; wrap", "campo; avental", "75 x 75 cm", 0.95]


def ficha(destino, d=None):
    """Cria a ficha em branco ou, com o perfil `d`, já preenchida para atualizar custos e validades."""
    d = d or {}
    tem = {**d.get("empresa", {}), "nome": d.get("nome"), "ufs": "; ".join(d.get("ufs", [])), "margem": d.get("margem_minima"),
           "porte": {"ME/EPP": "Sim", "Demais": "Não"}.get(d.get("porte")), "ramo": "; ".join(d.get("termos_objeto", []))}
    wb = Workbook()
    f = lambda **k: Font(name="Arial", size=k.pop("size", 10), **k)
    amarelo, azul = PatternFill("solid", fgColor="FFF7CC"), PatternFill("solid", fgColor="0B1F4B")

    def cabeca(w, linha, textos, larguras):
        for c, (t, l) in enumerate(zip(textos, larguras), 1):
            x = w.cell(linha, c, t)
            x.font, x.fill, x.alignment = f(bold=True, color="FFFFFF"), azul, Alignment(wrap_text=True, vertical="center")
            w.column_dimensions[x.column_letter].width = l

    def entrada(x, formato=None):
        x.fill, x.font, x.alignment = amarelo, f(color="0000FF"), Alignment(wrap_text=True, vertical="top")
        if formato:
            x.number_format = formato

    w = wb.active
    w.title = "Empresa"
    w["A1"], w["A1"].font = "Ficha da empresa", f(size=14, bold=True)
    w["A2"], w["A2"].font = "Preencha só as células amarelas das três abas: Empresa, Produtos e Documentos.", f(color="525C72")
    cabeca(w, 4, ["Pergunta", "Resposta", "Ajuda"], [30, 52, 62])
    for r, (k, pergunta, valor, ajuda) in enumerate(EMPRESA, 5):
        w.cell(r, 1, pergunta).font = f(bold=True)
        entrada(w.cell(r, 2, tem.get(k) or valor), "0%" if pergunta.startswith("Sobra") else "@" if valor is None else None)
        w.cell(r, 3, ajuda).font = f(color="525C72")
    sim = DataValidation(type="list", formula1='"Sim,Não"', allow_blank=True)
    w.add_data_validation(sim)
    sim.add(f"B{5 + [k for k, *_ in EMPRESA].index('porte')}")

    w = wb.create_sheet("Produtos")
    w["A1"], w["A1"].font = "O que a empresa vende", f(size=14, bold=True)
    w["A2"] = ("Um produto por linha. Separe as opções com ponto e vírgula. Só o nome é obrigatório; "
               "o custo é de uma unidade (uma luva, não a caixa).")
    w["A2"].font = f(color="525C72")
    cabeca(w, 4, PRODUTOS, [34, 44, 34, 20, 20])
    for c, v in enumerate(EXEMPLO, 1):
        w.cell(5, c, v).font = f(italic=True, color="8A93A6")
    w.cell(5, 5).number_format = "#,##0.0000"
    for r, p in zip(range(6, 206 + len(d.get("produtos", []))), [*d.get("produtos", []), *[{}] * 200]):
        for c, v in enumerate([p.get("nome"), *("; ".join(p.get(k, [])) or None for k in ("termos", "excluir", "medidas")), p.get("custo")], 1):
            entrada(w.cell(r, c, v), "#,##0.0000" if c == 5 else None)
    w.freeze_panes = "A5"

    w = wb.create_sheet("Documentos")
    w["A1"], w["A1"].font = "Documentos da empresa", f(size=14, bold=True)
    w["A2"] = "Escreva Sim ou Não. A validade só é necessária quando o documento vence. Não precisa mandar os arquivos."
    w["A2"].font = f(color="525C72")
    cabeca(w, 4, ["Documento", "Tem?", "Validade (dd/mm/aaaa)"], [40, 12, 24])
    sim = DataValidation(type="list", formula1='"Sim,Não"', allow_blank=True)
    w.add_data_validation(sim)
    docs = {x["tipo"]: x for x in d.get("documentos") or []}
    for r, (tipo, nome) in enumerate(NOMES.items(), 5):
        x = docs.get(tipo)
        w.cell(r, 1, nome).font = f()
        entrada(w.cell(r, 2, None if d.get("documentos") is None else "Sim" if x and x.get("situacao") != "falta" else "Não"))
        entrada(w.cell(r, 3, date.fromisoformat(x["validade"]) if x and x.get("validade") else None), "dd/mm/yyyy")
        sim.add(f"B{r}")
    for w in wb:  # para quem for imprimir
        w.page_setup.orientation, w.page_setup.fitToHeight, w.sheet_properties.pageSetUpPr = "landscape", 0, PageSetupProperties(fitToPage=True)
    Path(destino).parent.mkdir(parents=True, exist_ok=True)
    wb.save(destino)
    return Path(destino)


def cnpj_valido(s):
    """Aceita o CNPJ só com números e o com letras, em uso desde julho de 2026."""
    s = re.sub(r"[^0-9A-Z]", "", str(s).upper())
    if not re.fullmatch(r"[0-9A-Z]{12}\d{2}", s) or len(set(s)) == 1:
        return None
    for n in (12, 13):
        soma = sum((ord(ch) - 48) * (2 + (n - 1 - i) % 8) for i, ch in enumerate(s[:n]))
        if int(s[n]) != (0 if soma % 11 < 2 else 11 - soma % 11):
            return None
    return f"{s[:2]}.{s[2:5]}.{s[5:8]}/{s[8:12]}-{s[12:]}"


def _data(v):
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    m = re.fullmatch(r"(\d{1,2})[/.-](\d{1,2})[/.-](\d{4}|\d{2})", str(v).strip())
    try:
        return date(int(m[3]) + (2000 if len(m[3]) == 2 else 0), int(m[2]), int(m[1])) if m else None
    except ValueError:
        return None


def _lista(v):
    return [x.strip() for x in re.split(r"[;\n]", str(v or "")) if x.strip()]


def _sim(v):
    m = re.match(r"(sim|s|nao|n)\b", normalizar(str(v or "")))  # "sim, tenho" e "não possui" também valem
    return m[1][0] == "s" if m else None


def _da_caixa(v):
    """"28,90 cx 100" é o preço da caixa. Não divide sozinho, mas mostra a conta."""
    m = re.fullmatch(r"\D*?(\d[\d.,]*)\D+?(\d{1,5})\D*", str(v))
    p, n = (numero(m[1]), int(m[2])) if m else (None, 0)
    return f". Se {m[1]} é o preço de {n} unidades, escreva {f'{p / n:.4f}'.rstrip('0').replace('.', ',')}" if p and n > 1 else ""


def _termo(nome):
    """Sem as opções preenchidas, procura as palavras do próprio nome. A medida (75 x 75) sai, porque é comparada à parte;
    os outros números ficam: seringa de 10 ml não é a de 20."""
    t = _DIM.sub(" ", normalizar(nome).replace("%", " "))
    t = re.sub(r"\b(?:tamanho|tam)\b\.? ?(?:pp|p|m|g|gg|xg|eg|unico|unica)?\b", " ", t)  # os tamanhos costumam ter o mesmo preço
    t = re.sub(r"[^a-z0-9,./ ]", " ", t)
    return " ".join(p for p in (q.strip(",./") for q in t.split()) if p and p not in LIGACAO)


def ler(arquivo):
    """Devolve (slug, perfil). Junta todos os problemas numa mensagem só, com aba e linha."""
    try:
        wb = load_workbook(arquivo, data_only=True)
    except FileNotFoundError:
        raise PerfilInvalido(f"não achei o arquivo {arquivo}")
    except Exception as e:
        raise PerfilInvalido(f"não consegui abrir {arquivo}: {e}")
    faltam = {"Empresa", "Produtos", "Documentos"} - set(wb.sheetnames)
    if faltam:
        raise PerfilInvalido(f"a ficha está sem a aba {', '.join(sorted(faltam))}")
    erros, por_pergunta = [], {}
    for a, b in wb["Empresa"].iter_rows(min_row=5, max_col=2, values_only=True):
        por_pergunta[a] = b.strip() if isinstance(b, str) else b
    v = {k: por_pergunta.get(pergunta) for k, pergunta, *_ in EMPRESA}

    nome = str(v["nome"] or "").strip()
    if not nome:
        erros.append("Empresa: falta o nome")
    cnpj = None
    if v["cnpj"]:
        bruto = v["cnpj"]
        bruto = f"{int(bruto):014d}" if isinstance(bruto, (int, float)) else bruto  # o Excel come o zero da frente
        cnpj = cnpj_valido(bruto)
        if not cnpj:
            erros.append("Empresa: o CNPJ não confere; veja se algum dígito foi trocado")
    ufs = []
    for t in re.split(r"[;,/\n]+| e ", normalizar(str(v["ufs"] or ""))):  # aceita "RJ; ES", "RJ ES" e "Rio de Janeiro"
        ufs += [ESTADOS[t.strip()]] if t.strip() in ESTADOS else t.upper().split()
    if not ufs or set(ufs) - UFS:
        erros.append("Empresa: não reconheci os estados; use siglas, como RJ; ES")
    porte = _sim(v["porte"])
    if porte is None:
        erros.append("Empresa: responda Sim ou Não se é ME ou EPP")
    m = v["margem"]
    if isinstance(m, str) and m.endswith("%"):
        m = (numero(m[:-1]) or 0) / 100 if numero(m[:-1]) is not None else None
    m = numero(m)
    if m is not None and 1 < m < 100:
        m /= 100
    if m is None or not 0 <= m < 1:
        erros.append("Empresa: a sobra mínima deve ser uma porcentagem, como 25%")

    produtos, vistos = [], set()
    for r, linha in enumerate(wb["Produtos"].iter_rows(min_row=5, max_col=5, values_only=True), 5):
        n, termos, excluir, med, custo = linha
        n = str(n or "").strip()
        if n.upper().startswith("EXEMPLO"):
            continue
        if not n:
            if any(x not in (None, "") for x in linha):
                erros.append(f"Produtos, linha {r}: falta o nome do produto")
            continue
        if normalizar(n) in vistos:
            erros.append(f"Produtos, linha {r}: {n} está repetido")
        vistos.add(normalizar(n))
        p = {"nome": n, "termos": _lista(termos) or [t for t in [_termo(n)] if t]}
        if not p["termos"]:
            erros.append(f"Produtos, linha {r}: diga como {n} aparece nos editais")
        if _lista(excluir):
            p["excluir"] = _lista(excluir)
        ms = _lista(med) or ([n] if medidas(n) else [])
        ruins = [x for x in ms if not medidas(x)]
        if ruins:
            erros.append(f"Produtos, linha {r}: não entendi a medida {ruins[0]}; escreva como 75 x 75 cm")
        elif ms:
            p["medidas"] = ms
        p["custo"] = numero(custo)
        if custo not in (None, "") and not (p["custo"] or 0) > 0:
            erros.append(f"Produtos, linha {r}: o custo de {n} precisa ser só o valor de uma unidade, como 0,38{_da_caixa(custo)}")
        produtos.append(p)
    if not produtos:
        erros.append("Produtos: preencha ao menos um produto")

    documentos, respondeu, tipo_de = [], False, {n: t for t, n in NOMES.items()}
    for r, (n, tem, val) in enumerate(wb["Documentos"].iter_rows(min_row=5, max_col=3, values_only=True), 5):
        if n not in tipo_de or (tem in (None, "") and val in (None, "")):
            continue
        respondeu = True
        s = _sim(tem) if tem not in (None, "") else True
        if s is None:
            erros.append(f"Documentos, linha {r}: responda Sim ou Não em {n}")
        elif s:
            d = {"tipo": tipo_de[n]}
            if val not in (None, ""):
                q = _data(val)
                if q:
                    d["validade"] = q.isoformat()
                else:
                    erros.append(f"Documentos, linha {r}: escreva a validade de {n} como 31/12/2027")
            documentos.append(d)
    slug = re.sub(r"[^a-z0-9]+", "-", normalizar(nome)).strip("-")
    if nome and (not slug or slug == "exemplo"):
        erros.append("Empresa: escolha outro nome")
    if erros:
        raise PerfilInvalido("\n  - ".join(["corrija a ficha:", *erros]))
    d = {"nome": nome, "porte": "ME/EPP" if porte else "Demais", "ufs": list(dict.fromkeys(ufs)), "margem_minima": round(m, 4),
         "termos_objeto": _lista(v["ramo"]),
         "empresa": {k: cnpj if k == "cnpj" else str(v[k]).strip() for k in
                     ("razao_social", "cnpj", "endereco", "email", "telefone", "representante", "cargo") if v[k]},
         "produtos": produtos}
    if respondeu:  # nada respondido é "não informado", que é diferente de "não tem"
        d["documentos"] = documentos
    Cliente(d, slug)
    return slug, d


def cadastrar(arquivo, pasta="clientes", atualizar=False):
    slug, d = ler(arquivo)
    p = Path(pasta) / f"{slug}.json"
    if p.exists():
        if not atualizar:
            raise PerfilInvalido(f"{p} já existe. Para trocar pelos dados da ficha, use --atualizar")
        velho = json.loads(p.read_text(encoding="utf-8"))
        p.with_suffix(".json.bak").write_text(json.dumps(velho, ensure_ascii=False, indent=2), encoding="utf-8")
        for k in ("aviso", "municipios_ignorados"):  # a ficha não pergunta, então não apaga
            if k in velho:
                d[k] = velho[k]
        vendas = {normalizar(x["nome"]): x["vendeu_por"] for x in velho.get("produtos", []) if x.get("vendeu_por")}
        for x in d["produtos"]:
            if normalizar(x["nome"]) in vendas:
                x["vendeu_por"] = vendas[normalizar(x["nome"])]
        if "documentos" not in d and "documentos" in velho:
            d["documentos"] = velho["documentos"]
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(d, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return slug, p


def encontrados(c, cl, agora):
    """O que cada produto acha nos itens abertos: quantos, um exemplo e, se achou pouco, o que ficou de fora por pouco."""
    achou, quase = {p.nome: [] for p in cl.produtos}, {p.nome: {} for p in cl.produtos}
    marcas = ",".join("?" * len(cl.ufs))
    for x in c.execute(f"""select i.descricao from itens i join compras c on c.id=i.compra
            where c.situacao=1 and c.encerra>? and c.uf in ({marcas})""", (agora.isoformat(timespec="seconds"), *cl.ufs)):
        t = normalizar(x["descricao"])
        p = cl.produto_de(t)
        if p:
            achou[p.nome].append(" ".join(x["descricao"].split()))
            continue
        for p in cl.produtos:
            if n := p.perto(t):
                quase[p.nome].setdefault(t[:60], (n, " ".join(x["descricao"].split())))
    return {n: dict(n=len(v), exemplo=v[0] if v else None,
                    quase=[t for _, t in sorted(quase[n].values(), key=lambda q: -q[0])[:3]] if len(v) < 2 else []) for n, v in achou.items()}


def custos_estranhos(c, cl):
    """Custo muito longe do que o mercado cobra costuma ser o preço da caixa no lugar do da unidade."""
    base, saida = precos.base(c, cl), []
    for p in cl.produtos:
        v = sorted(r["preco"] for r in base[p.nome])
        if p.custo and len(v) >= 3:
            meio = v[len(v) // 2]
            if p.custo > 5 * meio or p.custo < meio / 20:
                saida.append((p.nome, p.custo, meio))
    return saida
