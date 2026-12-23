"""Procura no texto do edital as exigências que mais desclassificam. Sempre devolve trecho, arquivo e página.

Isto localiza cláusulas; não interpreta o edital. "não localizado" nunca quer dizer "não exige".
"""
import re

from .texto import normalizar

EXIGE, NAO_EXIGE, CONDICIONAL, NAO_ACHOU = "exige", "não exige", "depende", "não localizado"

_NEGA = r"(?:nao (?:cabe|cabera|sera[o]? (?:exigid|necessari|admitid|permitid)\w*|havera|se aplica|ha exigencia|e (?:exigid|necessari)\w*)|dispensad[ao]|inexigivel|vedad[ao])"
# "não será exigida nas seguintes hipóteses" e "poderá ser dispensada" são exceções: a regra continua sendo exigir
_EXCECAO = (r"nao sera[o]? exigid\w* (?:apenas |somente )?(?:n[ao]s? (?:seguintes? )?(?:hipotese|caso|situac)|quando|se |caso )"
            r"|podera[o]? ser dispensad|como regra geral|dispensad\w* (?:apenas |somente )?(?:quando|caso|se |n[ao]s? (?:seguintes? )?(?:hipotese|caso))")
_COND = r"\b(?:caso|quando|se) (?:o |a |houver |for |haja )?(?:termo de referencia |edital |exigid|necessari|solicitad|previst|exija)"

# id, título, padrão, padrão do valor destacado, tipo de documento do cliente
REGRAS = [
    ("registro", "Registro na Anvisa", r"(?:registro(?! de precos)|cadastro|notificacao|regularizacao|isencao)[^.;]{0,90}(?:anvisa|ministerio da saude|vigilancia sanitaria)|(?:anvisa|ministerio da saude)[^.;]{0,60}(?:registro|cadastro)", None, "registro_anvisa"),
    ("afe", "Autorização de funcionamento (AFE)", r"autorizacao de funcionamento|\bafe\b", None, "afe"),
    ("licenca", "Licença sanitária", r"(?:licenca|alvara)(?: de funcionamento)?(?: da)?(?: vigilancia)? sanitari[ao]|licenca (?:de funcionamento )?(?:emitida |expedida )?(?:pel[ao]|da) (?:vigilancia|orgao) sanitari[ao]", None, "licenca_sanitaria"),
    ("laudos", "Laudos e normas técnicas", r"\b(?:nbr|iso|astm|abnt)\s*(?:nbr|iso|/|-)*\s*(?:iso )?\d{3,5}|laudos? (?:tecnic|laborator|de ensaio)|certificado de boas praticas", r"\b(?:abnt|nbr|iso|astm)[ /-]*(?:nbr|iso)?[ -]*\d{3,5}(?:-\d+)?", "laudos"),
    ("atestado", "Atestado de capacidade técnica", r"atestados?[^.;]{0,80}(?:capacidade|fornecimento|aptidao|tecnic)|(?:capacidade|aptidao)[^.;]{0,60}atestad", r"\d{1,3}(?:,\d{1,2})? ?%", "atestado"),
    ("amostra", "Amostra", r"\bamostras?\b", r"\d{1,2} ?(?:\([a-z ]+\) )?(?:dias?(?: uteis| corridos)?|horas)", None),
    ("balanco", "Balanço e índices contábeis", r"balanco patrimonial|liquidez geral|solvencia geral", None, "balanco"),
    ("patrimonio", "Capital ou patrimônio mínimo", r"(?:capital|patrimonio liquido)[^.;]{0,40}minim[oa]|patrimonio liquido[^.;]{0,60}\d{1,2} ?%", r"\d{1,3}(?:,\d{1,2})? ?%", None),
    ("falencia", "Certidão de falência", r"certidao[^.;]{0,40}falencia", r"\d{2,3} ?(?:\([a-z ]+\) )?dias", "cnd_falencia"),
    ("federal", "Certidão federal (Receita e PGFN)", r"fazenda (?:nacional|federal)|procuradoria.geral da fazenda nacional|\bpgfn\b|tributos federais", None, "cnd_federal"),
    ("estadual", "Certidão estadual", r"fazenda (?:publica )?(?:municipal,? )?estadual|fazenda (?:publica )?(?:do estado|estadual)|debitos estaduais", None, "cnd_estadual"),
    ("municipal", "Certidão municipal", r"fazenda (?:publica )?(?:estadual[^.;]{0,25})?municipal|tributos municipais|\biss(?:qn)?\b", None, "cnd_municipal"),
    ("fgts", "Certidão do FGTS", r"\bfgts\b|fundo de garantia (?:por|do) tempo", None, "fgts"),
    ("trabalhista", "Certidão trabalhista (CNDT)", r"\bcndt\b|debitos trabalhistas|justica do trabalho", None, "cndt"),
    ("sicaf", "Cadastro no SICAF", r"\bsicaf\b", None, "sicaf"),
    ("garantia", "Garantia de proposta ou de contrato", r"garantia (?:da |de |do )?(?:proposta|contratacao|contratual|execucao|contrato)", r"\d{1,3}(?:,\d{1,2})? ?%", None),
    ("envio", "Prazo para enviar proposta e documentos", r"(?:prazo|em ate|no minimo)[^.;]{0,40}\bhoras?\b[^.;]{0,160}(?:proposta|document|habilitacao)|(?:proposta|document|habilitacao)[^.;]{0,160}(?:prazo|em ate)[^.;]{0,40}\bhoras?\b", r"\d{1,2} ?(?:\([a-z ]+\) )?horas?", None),
    ("inexequivel", "Preço baixo demais", r"inexequi[a-z]+[^.;]{0,160}\d{2} ?%|\d{2} ?%[^.;]{0,160}inexequi", r"\d{2} ?%", None),
    ("validade", "Validade da proposta", r"validade da(?:s)? propostas?[^.;]{0,80}dias|propostas?[^.;]{0,40}validade[^.;]{0,60}dias", r"\d{2,3} ?(?:\([a-z ]+\) )?dias", None),
    ("entrega", "Prazo de entrega", r"(?:prazo (?:maximo )?(?:de|para) (?:a )?entrega|entreg(?:a|ue|ues)[^.;]{0,50}(?:prazo|em ate|no maximo))[^.;]{0,110}(?:dias|horas)", r"\d{1,3} ?(?:\([a-z ]+\) )?(?:dias(?: uteis| corridos)?|horas)", None),
    ("minimo", "Pedido mínimo", r"(?:pedido|quantidade|lote|quantitativo)s? minim[oa]s?", None, None),
    ("pagamento", "Prazo de pagamento", r"pagamento[^;]{0,160}(?:prazo|em ate|ate)[^.;]{0,60}\bdias|(?:prazo|em ate)[^.;]{0,60}\bdias\b[^.;]{0,60}pagamento|pagamento[^;]{0,200}\bate o \d{1,3}o?\b[^.;]{0,20}\bdia", r"\d{1,3}o? ?(?:\([a-z ]+\) )?dias?(?: uteis| uteil| corridos?)?", None),
]
# frases que usam as mesmas palavras com outro sentido
EVITAR = {"afe": r"estrangeir|no brasil", "minimo": r"atestad|capacidade tecnica|somatorio|maxim|amostra|catmat|unid(?:ade)?\s+medida",
          "licenca": r"estrangeir", "pagamento": r"multa|garantia de execucao",
          "entrega": r"inferior a|validade (?:minima|de no minimo)|entrega imediata",
          "laudos": r"reciclad|biodegrad"}
PERTO = {"entrega": r"amostra"}  # só na própria frase: a cláusula vizinha pode falar de amostra
FATOS = {"envio", "validade", "entrega", "pagamento", "inexequivel"}  # são prazos e regras: nunca "depende"
_COMP = [(i, t, re.compile(p), re.compile(v) if v else None, d) for i, t, p, v, d in REGRAS]
_CLAUSULA = re.compile(r"\n(?=[ \t]*\d{1,2}(?:\.\d{1,3})+\.?[ \t)–-])"
                       r"|(?<=[.;:])[ \t]+(?=\d{1,2}(?:\.\d{1,3})+\.?[ \t]*[–-]?[ \t]*[A-ZÀ-Ú][a-zà-ú])")
_NUM = re.compile(r"^\s*(\d{1,2}(?:\.\d{1,3})+)")


_ROTULO = re.compile(r"(?<![\w/])(?<!art\. )(?<!item )(?<!itens )(?<!lei )(\d{1,2}(?:\.\d{1,3})+)\.?\s*[–-]?\s+(?=[A-ZÀ-Ú])")


def _rotulo(texto, pos, padrao):
    """Número da cláusula mais próxima antes do achado."""
    v = [m.group(1) for m in _ROTULO.finditer(texto, 0, min(len(texto), pos + 1))]
    return v[-1] if v else padrao


def _peso(arquivo):
    """Edital e termo de referência valem mais que minuta de contrato, ata e modelos."""
    a = normalizar(arquivo)
    if re.search(r"contrato|minuta|\bata\b|declarac|recibo|proposta de preco|mapa", a):
        return 2
    if re.search(r"estudo|etp|preliminar|risco", a):
        return 1
    return 0


def clausulas(paginas):
    """paginas: [(arquivo, número, texto)] -> [(arquivo, página, item, texto)]"""
    grupos = {}
    for a, n, t in paginas:
        grupos.setdefault(a, []).append((n, t))
    saida = []
    for a, pags in grupos.items():
        junto, marcas = "", []
        for n, t in sorted(pags):
            marcas.append((len(junto), n))
            junto += "\n" + t
        pos = 0
        for parte in _CLAUSULA.split(junto):
            ini = junto.find(parte, pos)
            pos = ini + len(parte)
            for k in range(0, len(parte), 1800):  # texto sem numeração vira blocos
                pedaco = parte[max(0, k - 200):k + 1800]
                limpo = " ".join(pedaco.split())
                if limpo:
                    onde = ini + max(0, k - 200) + len(pedaco) - len(pedaco.lstrip())
                    m = _NUM.match(parte)
                    saida.append((a, [n for p, n in marcas if p <= onde][-1], m.group(1) if m else "", limpo))
    return saida


def _estado(norm, m):
    antes, depois = norm[max(0, m.start() - 110):m.start()], norm[m.end():m.end() + 90]
    antes, depois = re.split(r"[.;:]\s", antes)[-1], re.split(r"[.;]\s", depois)[0]
    if re.search(_EXCECAO, antes[-60:] + " " + m.group(0) + " " + depois[:80]):
        return CONDICIONAL
    if re.search(_NEGA, antes[-60:]) or re.search(_NEGA, depois[:60]):
        return NAO_EXIGE
    if re.search(_COND, antes + " " + m.group(0) + depois[:30]):
        return CONDICIONAL
    return EXIGE


def _trecho(limpo, ini, fim, alvo=300):
    """Recorte em torno do achado, sem cortar palavra. normalizar() preserva o tamanho na prática do português."""
    a, b = max(0, ini - 90), min(len(limpo), max(fim + 90, ini - 90 + alvo))
    a = limpo.rfind(" ", 0, a) + 1 if a else 0
    b = limpo.find(" ", b) if b < len(limpo) else len(limpo)
    b = len(limpo) if b == -1 else b
    return ("… " if a else "") + limpo[a:b] + (" …" if b < len(limpo) else "")


def _mesmo_tamanho(s):
    """Tira acentos sem mudar o comprimento, para que as posições sirvam no texto original."""
    return "".join((normalizar(c) or " ")[:1] if c != " " else " " for c in s)


def ler(paginas):
    cl = [(a, p, i, t, _mesmo_tamanho(t)) for a, p, i, t in clausulas(paginas)]
    saida = []
    for rid, titulo, padrao, valor, doc in _COMP:
        achados = []
        for a, p, i, t, norm in cl:
            for m in padrao.finditer(norm):
                if rid in EVITAR and re.search(EVITAR[rid], norm[max(0, m.start() - 160):m.end() + 160]):
                    continue
                if rid in PERTO and re.search(PERTO[rid], norm[max(0, m.start() - 40):m.end() + 20]):
                    continue
                e = EXIGE if rid in FATOS else _estado(norm, m)
                v = valor.findall(re.split(r"[.;]\s", norm[max(0, m.start() - 60):m.start()])[-1] + norm[m.start():m.end() + 200]) if valor else []
                achados.append((_peso(a) + (0 if v or not valor else .5), e, v, a, p or None, _rotulo(t, m.start() + 12, i), _trecho(t, m.start(), m.end())))
                break
        if not achados:
            saida.append(dict(id=rid, titulo=titulo, estado=NAO_ACHOU, valor="", provas=[], documento=doc))
            continue
        firmes = [x for x in achados if x[1] != CONDICIONAL] or achados
        # uma negativa expressa no termo ou edital vale mais que citações soltas
        neg = [x for x in firmes if x[1] == NAO_EXIGE and x[0] < 2]
        exige = [x for x in firmes if x[1] == EXIGE and x[0] < 1]
        estado = firmes[0][1]
        if neg and rid in ("amostra", "garantia"):
            firmes, estado = neg + firmes, NAO_EXIGE
        elif exige:
            estado = EXIGE
        firmes = sorted(firmes, key=lambda x: (x[1] != estado, x[0]))
        vs = []
        if estado != NAO_EXIGE:
            fonte = firmes if rid == "laudos" else firmes[:1]
            for x in fonte:
                for v in x[2]:
                    v = re.sub(r" ?\([a-z ]+\)", "", v).strip()
                    v = v.upper() if rid == "laudos" else v.replace("uteis", "úteis").replace("o dia", "º dia")
                    if v not in vs:
                        vs.append(v)
        limite = 8 if rid == "laudos" else 1
        saida.append(dict(id=rid, titulo=titulo, estado=estado, valor=", ".join(vs[:limite]), documento=doc,
                          provas=[dict(arquivo=x[3], pagina=x[4], item=x[5], trecho=x[6]) for x in firmes[:2]]))
    return saida
