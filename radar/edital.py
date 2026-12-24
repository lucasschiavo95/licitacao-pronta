"""Procura no texto do edital as exigências que mais desclassificam. Sempre devolve trecho, arquivo e página.

Isto localiza cláusulas; não interpreta o edital. "não localizado" nunca quer dizer "não exige".
"""
import re

from .texto import normalizar

EXIGE, NAO_EXIGE, CONDICIONAL, NAO_ACHOU = "exige", "não exige", "depende", "não localizado"

_NEGA = r"(?:nao (?:cabe|cabera|sera[o]? (?:exigid|solicitad|necessari|admitid|permitid)\w*|havera|se aplica|ha exigencia|e (?:exigid|necessari)\w*|requer demonstracao)|(?<!nao sera )(?<!nao )dispensad[ao]|inexigivel|vedad[ao])"
# amostra e garantia: "não será permitida a troca da amostra" ou "vedada a devolução" não dispensam ninguém
_NEGA_PEDIDO = (r"(?:nao (?:cabe|cabera|sera[o]? (?:exigid|solicitad|necessari)\w*|havera(?! devoluc)|se aplica|ha exigencia"
                r"|e (?:exigid|necessari)\w*)|(?<!nao sera )(?<!nao )dispensad[ao]|inexigivel)")
# "não será exigida nas seguintes hipóteses" e "poderá ser dispensada" são exceções: a regra continua sendo exigir
_EXCECAO = (r"nao sera[o]? exigid\w* (?:apenas |somente )?(?:n[ao]s? (?:seguintes? )?(?:hipotese|caso|situac)|quando|se |caso )"
            r"|dispensad\w* d[aeo]s? [^.;]{0,90}(?:licitante|empresa|fornecedor)s? que\b|dispensad\w* d[aeo]s? [^.;:]{0,40}amostras? ?:"  # só alguns ficam livres
            r"|podera[o]? ser dispensad|como regra geral|dispensad\w* (?:apenas |somente )?(?:quando|caso|se |n[ao]s? (?:seguintes? )?(?:hipotese|caso))")
_COND = r"\b(?:caso|quando|se) (?:o |a |houver |for |haja )?(?:termo de referencia\b|edital |exigid|necessari|solicitad|previst|exija)"

# id, título, padrão, padrão do valor destacado, tipo de documento do cliente
REGRAS = [
    ("registro", "Registro na Anvisa", r"(?:registro(?! de precos)|cadastro(?! nacional)|notificacao|regularizacao|isencao)[^.;]{0,90}(?:anvisa|ministerio da saude|vigilancia sanitaria)|(?:anvisa|ministerio da saude)[^.;]{0,60}(?:registro|cadastro(?! nacional))", None, "registro_anvisa"),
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
    ("envio", "Prazo para enviar proposta e documentos", r"(?:prazo|em ate|no minimo)[^.;]{0,40}\bhoras?\b[^.;]{0,160}(?:proposta|document|habilitacao)|(?:proposta|document|habilitacao)[^.;]{0,160}(?:prazo|em ate)[^.;]{0,40}\bhoras?\b", r"\d{1,2} ?(?:\([a-z ]+\) )?horas?|\b(?:uma|duas|tres|quatro|vinte e quatro) horas?", None),
    ("inexequivel", "Preço baixo demais", r"inexequi[a-z]+[^.;]{0,160}\d{2} ?%|\d{2} ?%[^.;]{0,160}inexequi", r"\d{2} ?%", None),
    ("validade", "Validade da proposta", r"validade da(?:s)? propostas?[^.;]{0,80}dias|propostas?[^.;]{0,40}validade[^.;]{0,60}dias", r"\d{2,3} ?(?:\([a-z ]+\) )?dias", None),
    ("entrega", "Prazo de entrega", r"(?:prazo (?:maximo )?(?:de|para) (?:a )?entrega|entreg(?:a|ue|ues)[^.;]{0,50}(?:prazo|em ate|no maximo))[^.;]{0,110}(?:dias|horas)"
     r"|prazo de entrega[^.;]{0,120}localizacao"  # um prazo por região
     r"|fornecimento (?:dar.se.a|sera)[^.;]{0,80}prazo[^.;]{0,60}(?:dias|horas)"
     r"|prazo (?:nao superior a|maximo de|de ate|de)[^.;]{0,30}(?:dias|horas)[^.;]{0,60}(?:solicitacao de entrega|ordem de fornecimento|autorizacao de fornecimento|nota de empenho)",
     r"\d{1,3} ?(?:\([a-z ]+\) ?)?(?:dias(?: uteis| corridos)?|horas)", None),
    ("minimo", "Pedido mínimo", r"(?:pedido|quantidade|lote|quantitativo)s? minim[oa]s?", None, None),
    ("pagamento", "Prazo de pagamento", r"pagamento[^;]{0,160}(?:prazo|em ate|ate)[^.;]{0,60}\bdias|(?:prazo|em ate)[^.;]{0,60}\bdias\b[^.;]{0,60}pagamento|pagamento[^;]{0,200}\bate o \d{1,3}o?\b[^.;]{0,20}\bdia"
     r"|prazo (?:para|de) (?:o )?pagamento[^.;]{0,60}\bdias|pagamentos? sera\w* efetuad[^;]{0,220}\bem \d{1,3} ?(?:\([a-z ]+\) ?)?dias", r"\d{1,3}o? ?(?:\([a-z ]+\) )?dias?(?: uteis| uteil| corridos?)?", None),
]
# frases que usam as mesmas palavras com outro sentido
EVITAR = {"afe": r"estrangeir|no brasil", "minimo": r"atestad|capacidade tecnica|somatorio|maxim|amostra|catmat|estoque|sensibilidade|\bbula\b|unid(?:ade)?\s+medida",
          "licenca": r"estrangeir", "pagamento": r"multa|garantia de execucao",
          "entrega": r"\bxx+\b|inferior a|validade (?:minima|de no minimo)|entrega imediata",
          "laudos": r"reciclad|biodegrad"}
# só na própria frase, porque a cláusula vizinha pode falar do outro assunto
PERTO = {"entrega": r"amostra|previsao de entrega|urgencia|emergencia|que antecede|vencimento|assinar|para assinatura|substitui",
         # a lista padrão de infrações cita amostra e garantia mesmo quando o edital não pede nenhuma das duas
         "amostra": r"deixar de apresentar (?:a )?amostras?(?:,? (?:quando|se) [a-z ]{3,25})?(?:;|\.| ou\b|$)|amostra em desacordo|amostras?[^.;]{0,40}(?:recolhid|retirad|devolvid|descartad)|"
                    r"amostras? falsificad|vistoria previa amostra|amostras? (?:ou prova de conceito, salvo|por segundo)|taxa de amostra|\ba nao exigencia de amostra",
         "garantia": r"execucao da garantia contratual para|perda da garantia|liberacao da garantia|garantia contratual \d{1,3} \d",
         "envio": r"inexequi|exequibilidade|justificativa|viabilidade",
         "pagamento": r"valor da garantia|regulariza|parcelamento|recebidos? provisoriamente|vigencia"}
_FIRME = re.compile(r"\bexigira|sera[o]? exigid|dever\w+ apresentar (?:as? )?amostra")
# só escolhe qual trecho mostrar; não decide se exige
_PEDE = re.compile(_FIRME.pattern + r"|sera[o]? solicitad|dever\w+ (?:entregar|enviar) (?:as? )?amostra|(?<!exigencia de )amostras? (?:dever|poderao ser entregue)")
_DIZ = re.compile(r"\b(?:nao|sera|serao|dever|deve|exig|apresent|solicit|havera|podera|entreg)")


def _so_titulo(norm, m):
    """"7.1.5. Amostra e/ou demonstração" ou "13 DA GARANTIA DA EXECUÇÃO": nome de seção, sem dizer se exige."""
    if len(norm) < 70 and not _DIZ.search(norm):
        return True
    if re.search(r"\bda exigencia d[ae] $", norm[:m.start()]) and not _DIZ.search(norm[m.end():m.end() + 80]):
        return True
    return not norm[m.end():].strip(" .:-–") and bool(re.search(r"(?:\d[.)]? ?[–-]? ?(?:d[aeo]s? )?|\bda exigencia d[ae] )$", norm[:m.start()]))


FATOS = {"envio", "validade", "entrega", "pagamento", "inexequivel"}  # são prazos e regras: nunca "depende"
_POR_EXTENSO = r"\b(?:dois|tres|quatro|cinco|sete|oito|dez|quinze|vinte|trinta|quarenta e cinco|quarenta|sessenta|noventa) dias(?: uteis| corridos)?"
OPCIONAIS = ("amostra", "garantia")  # o órgão escolhe se pede
_COMP = [(i, t, re.compile(p), re.compile(v + "|" + _POR_EXTENSO if i in ("entrega", "pagamento") else v) if v else None, d) for i, t, p, v, d in REGRAS]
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
                # alguns PDFs perdem o til e deixam um espaço no lugar: "Na o havera", "contrataça o"
                limpo = re.sub(r"\b([Nn])a o\b|(ç)a o\b", lambda m: (m[1] or m[2]) + "ão", " ".join(pedaco.split()))
                if limpo:
                    onde = ini + max(0, k - 200) + len(pedaco) - len(pedaco.lstrip())
                    m = _NUM.match(parte)
                    saida.append((a, [n for p, n in marcas if p <= onde][-1], m.group(1) if m else "", limpo))
    return saida


def _estado(norm, m, nega=_NEGA):
    antes, depois = norm[max(0, m.start() - 190):m.start()], norm[m.end():m.end() + 130]
    antes, depois = re.split(r"[.;:]\s", antes)[-1], re.split(r"[.;]\s", depois)[0]
    if re.search(_EXCECAO, antes[-60:] + " " + m.group(0) + " " + depois):
        return CONDICIONAL
    if re.match(r" ?\([^)]{0,50}\) nao\b", norm[m.end():]):  # quadro-resumo: "Garantia de proposta (art. 58) Não"
        return NAO_EXIGE
    # "não será exigida, em nenhuma hipótese ou fase do julgamento, a apresentação de amostra"
    longe = re.search(r"nao sera[o]? (?:exigid|solicitad)\w*\b([^:]*)$", antes)
    if longe and not re.search(r"\bdever|\bsera|\bmas\b|\bporem\b|exceto|salvo", longe[1]):
        return NAO_EXIGE
    antes = antes[-110:]
    perto = re.search(nega + r"(.*)$", antes[-60:])
    if perto and not re.search(r"\bmas\b|\bporem\b|\bdever", perto[perto.lastindex]) or re.search(nega, depois[:60]):
        return NAO_EXIGE
    depois = depois[:90]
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
            estados = set()
            for m in padrao.finditer(norm):
                if rid in EVITAR and re.search(EVITAR[rid], norm[max(0, m.start() - 160):m.end() + 160]):
                    continue
                if rid in PERTO and re.search(PERTO[rid], norm[max(0, m.start() - 40):m.end() + 45]):
                    continue
                if rid in OPCIONAIS and _so_titulo(norm, m):
                    continue
                e = EXIGE if rid in FATOS else _estado(norm, m, _NEGA_PEDIDO if rid in OPCIONAIS else _NEGA)
                if e in estados:
                    continue
                estados.add(e)
                v = valor.findall(re.split(r"[.;]\s", norm[max(0, m.start() - 60):m.start()])[-1] + norm[m.start():m.end() + 200]) if valor else []
                if rid == "entrega" and "localizacao" in m.group(0):
                    v = []
                achados.append((_peso(a) + (0 if v or not valor else .5), e, v, a, p or None, _rotulo(t, m.start() + 12, i), _trecho(t, m.start(), m.end())))
                if rid not in OPCIONAIS:  # nas opcionais, o título "Garantia" vem logo antes do "não haverá"
                    break
        if not achados:
            saida.append(dict(id=rid, titulo=titulo, estado=NAO_ACHOU, valor="", provas=[], documento=doc))
            continue
        firmes = [x for x in achados if x[1] != CONDICIONAL] or achados
        # uma negativa expressa no termo ou edital vale mais que citações soltas
        neg = [x for x in firmes if x[1] == NAO_EXIGE and x[0] < 2]
        exige = [x for x in firmes if x[1] == EXIGE and x[0] < 1]
        estado = firmes[0][1]
        if rid in OPCIONAIS and any(x[2] for x in exige):  # pede com prazo ou percentual: vale mais que uma negativa solta
            nega = [x for x in neg if x[0] < 1]
            if nega:  # o edital pede e o termo dispensa, ou o contrário: mostra os dois trechos
                firmes, estado = [max(exige, key=lambda x: bool(x[2])), nega[0]], CONDICIONAL
            else:
                estado = EXIGE
        elif neg and rid in OPCIONAIS:
            firmes, estado = neg + firmes, NAO_EXIGE
        elif rid in OPCIONAIS and any(x[1] == CONDICIONAL for x in achados) and not any(
                x[1] == EXIGE and (x[2] or _FIRME.search(_mesmo_tamanho(x[6]))) for x in achados):
            # "caso o termo de referência exija amostra", seguido de como ela será avaliada: o modelo padrão, sem pedir de fato
            firmes, estado = achados, CONDICIONAL
        elif exige:
            estado = EXIGE
        if estado != CONDICIONAL or rid not in OPCIONAIS or not any(x[1] == NAO_EXIGE for x in firmes):
            # como prova, prefere quem pede ("deverá apresentar amostra") a quem só descreve a avaliação
            firmes = sorted(firmes, key=lambda x: (x[1] != estado, x[0] + (
                .25 if rid == "amostra" and estado == EXIGE and not _PEDE.search(_mesmo_tamanho(x[6])) else 0)))
        vs = []
        if estado != NAO_EXIGE:
            fonte = firmes if rid == "laudos" else firmes[:1]
            for x in fonte:
                for v in x[2]:
                    v = " ".join(re.sub(r" ?\([a-z ]+\)", " ", v).split())
                    v = v.upper() if rid == "laudos" else v.replace("uteis", "úteis").replace("o dia", "º dia")
                    if v not in vs:
                        vs.append(v)
        limite = 8 if rid == "laudos" else 1
        saida.append(dict(id=rid, titulo=titulo, estado=estado, valor=", ".join(vs[:limite]), documento=doc,
                          provas=[dict(arquivo=x[3], pagina=x[4], item=x[5], trecho=x[6]) for x in firmes[:2]]))
    return saida
