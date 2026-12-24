"""Traz do PNCP os editais abertos, o histórico de preços e os textos dos editais."""
import io
import json
import re
import shutil
import subprocess
import tempfile
import threading
import time
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import banco
from .pncp import Falha
from .texto import normalizar


def abertas(c, api, ufs, hoje, modalidades=("pregao", "dispensa"), dias=90):
    falhas, vistos, inicio = [], 0, datetime.now(timezone(timedelta(hours=-3))).strftime("%Y-%m-%dT%H:%M")
    for uf in ufs:
        antes = len(falhas)
        for m in modalidades:
            try:
                ds, f = api.abertas(uf, m, hoje + timedelta(days=dias))
            except Falha as e:
                falhas.append(f"{m} em {uf}: {e}")
                continue
            falhas += f
            vistos += len(ds)
            for d in ds:
                banco.salvar_compra(c, d)
        if len(falhas) == antes:  # com falha, vale a hora da última busca completa
            c.execute("insert or replace into buscas values(?,?)", (uf, inicio))
    c.commit()
    falta = c.execute("""select * from compras where encerra>? and situacao=1
        and (itens_de is null or itens_de<>atualizada)""", (hoje.isoformat(),)).fetchall()
    falhas += _itens(c, api, falta)
    return {"editais": vistos, "itens_buscados": len(falta), "falhas": falhas}


def _itens(c, api, compras):
    falhas = []
    for x, r, e in api.mapear(api.itens, compras):
        if e:
            falhas.append(f"itens de {x['id']}: {e}")
        else:
            banco.salvar_itens(c, x["id"], r, x["atualizada"])
    c.commit()
    return falhas


def _dias_a_buscar(c, uf, de, ate, validade):
    """Primeiro os dias nunca buscados, do mais novo ao mais velho; depois os vencidos, do mais antigo ao mais novo."""
    ja = dict(c.execute("select dia, buscado from dias where uf=?", (uf,)).fetchall())
    todos = [ate - timedelta(days=n) for n in range((ate - de).days + 1)]
    velho = (ate - timedelta(days=validade)).isoformat()
    novos = [d for d in todos if d.isoformat() not in ja]
    # o dia em que a busca foi feita pode ter recebido compras depois dela
    vencidos = [d for d in todos if d.isoformat() in ja
                and (ja[d.isoformat()] <= velho or d.isoformat() == ja[d.isoformat()] < ate.isoformat())]
    return novos + sorted(vencidos, key=lambda d: (ja[d.isoformat()], d))


def _listar(c, api, uf, dias, hoje):
    """Lista as compras dia a dia. Cada dia completo fica guardado, então parar no meio não perde nada."""
    def um(d):
        ds, f = api.publicadas(uf, "pregao", d, d)
        if f:
            raise Falha(f[0])
        return ds
    falhas = []
    for d, ds, e in api.mapear(um, dias):
        if e:
            falhas.append(f"compras de {uf} em {d:%d/%m/%Y}: {e}")
            continue
        for x in ds:
            banco.salvar_compra(c, x)
        c.execute("insert or replace into dias values(?,?,?)", (uf, d.isoformat(), hoje.isoformat()))
        c.commit()
    return falhas


def _precos(c, api, cliente, de, ate, validade):
    marcas = ",".join("?" * len(cliente.ufs))
    velho = (ate - timedelta(days=validade)).isoformat()
    compras = [x for x in c.execute(f"""select * from compras where uf in ({marcas}) and publicada>=? and publicada<?
        and (itens_de is null or itens_de<>atualizada) order by publicada desc""", (*cliente.ufs, de.isoformat(),
        (ate + timedelta(days=1)).isoformat())) if cliente.objeto_interessa(x["objeto"])]
    falhas = _itens(c, api, compras)
    alvo = [x for x in c.execute("""select i.compra id, i.n, i.descricao, c.cnpj, c.ano, c.seq from itens i
        join compras c on c.id=i.compra where i.tem_resultado=1
        and not exists (select 1 from resultados r where r.compra=i.compra and r.n=i.n)
        and not exists (select 1 from sem_resultado s where s.compra=i.compra and s.n=i.n and s.buscado>?)""", (velho,))
        if cliente.produto_de(normalizar(x["descricao"]))]
    n = 0
    for x, r, e in api.mapear(lambda x: api.resultados(x, x["n"]), alvo):
        if e:
            falhas.append(f"resultado de {x['id']} item {x['n']}: {e}")
            continue
        n += 1
        banco.salvar_resultados(c, x["id"], x["n"], r)
        if not any(not z.get("dataCancelamento") for z in r):
            c.execute("insert or replace into sem_resultado values(?,?,?)", (x["id"], x["n"], ate.isoformat()))
    c.commit()
    return len(compras), n, falhas


def historico(c, api, cliente, de, ate, validade=7):
    """Preços homologados: só compras cujo objeto interessa e itens que casam com os produtos.

    As listas do PNCP são lentas. Por isso, primeiro aproveita o que já foi listado, depois lista mais dias com
    até 60% do tempo que sobrou, e por fim busca os preços do que acabou de listar.
    """
    a, b, f1 = _precos(c, api, cliente, de, ate, validade)
    fim, falhas = api.fim, []
    if fim:
        api.fim = time.monotonic() + max(0, fim - time.monotonic()) * 0.6
    try:
        for uf in cliente.ufs:
            falhas += _listar(c, api, uf, _dias_a_buscar(c, uf, de, ate, validade), ate)
    finally:
        api.fim = fim
    a2, b2, f2 = _precos(c, api, cliente, de, ate, validade)
    return {"compras": max(a, a2), "itens_com_preco": b + b2, "falhas": falhas + (f2 if a2 or b2 or f2 else f1)}


_OFFICE = threading.Lock()
_PDFIUM = threading.Lock()  # o pdfium não aceita uso simultâneo por várias threads


def _paginas_pdf(dados):
    import pypdfium2
    with _PDFIUM:
        doc = pypdfium2.PdfDocument(dados)
        try:
            return [p.get_textpage().get_text_range().replace("\r\n", "\n") for p in doc]
        finally:
            doc.close()


def _converter(dados):
    """Word e Excel antigos viram PDF pelo LibreOffice, se ele estiver instalado."""
    prog = shutil.which("soffice") or shutil.which("libreoffice")
    if not prog:
        return None
    with _OFFICE, tempfile.TemporaryDirectory() as d:
        f = Path(d) / "entrada.doc"
        f.write_bytes(dados)
        try:
            subprocess.run([prog, "--headless", f"-env:UserInstallation={(Path(d) / 'perfil').as_uri()}", "--convert-to",
                            "pdf", "--outdir", d, str(f)], timeout=60, capture_output=True, check=True)
            return (Path(d) / "entrada.pdf").read_bytes()
        except (subprocess.SubprocessError, OSError):
            return None


def _abrir(nome, dados, nivel=0):
    """Gera (arquivo, [páginas]) e avisos do que não deu para ler."""
    if dados[:4] == b"\xd0\xcf\x11\xe0":
        pdf = _converter(dados)
        if not pdf:
            return [], [f"{nome}: formato antigo do Office. Abra à mão ou instale o LibreOffice."]
        dados = pdf
    if dados[:4] == b"%PDF":
        try:
            pags = _paginas_pdf(dados)
        except Exception as e:  # PDF corrompido ou cifrado não pode parar a coleta
            return [], [f"{nome}: PDF não pôde ser lido ({type(e).__name__})"]
        if sum(len(p.strip()) for p in pags) < 100 * max(1, len(pags) // 4):
            return [], [f"{nome}: PDF digitalizado, sem texto. Leia à mão."]
        return [(nome, pags)], []
    if dados[:4] == b"PK\x03\x04" and zipfile.is_zipfile(io.BytesIO(dados)):
        z = zipfile.ZipFile(io.BytesIO(dados))
        nomes = z.namelist()
        if "word/document.xml" in nomes:
            if z.getinfo("word/document.xml").file_size > 50_000_000:
                return [], [f"{nome}: documento grande demais"]
            x = z.read("word/document.xml").decode("utf8", "ignore")
            t = re.sub(r"<[^>]+>", "", re.sub(r"</w:p>", "\n", x))
            return [(nome, {0: t})], []
        if "xl/workbook.xml" in nomes:
            return [], [f"{nome}: planilha, abra à mão"]
        if nivel < 2:
            lidos, avisos = [], []
            infos = [i for i in z.infolist() if not i.is_dir()]
            pdfs = {i.filename.rsplit(".", 1)[0].lower() for i in infos if i.filename.lower().endswith(".pdf")}
            for i in infos[:60]:
                curto = i.filename.rsplit("/", 1)[-1]
                base, _, ext = i.filename.lower().rpartition(".")
                if ext in ("doc", "docx") and base in pdfs:
                    continue  # mesma peça já existe em PDF
                if i.file_size > 60_000_000:
                    avisos.append(f"{curto}: grande demais")
                    continue
                try:
                    a, b = _abrir(curto, z.read(i), nivel + 1)
                except (RuntimeError, zipfile.BadZipFile, NotImplementedError):
                    a, b = [], [f"{curto}: não foi possível abrir"]
                lidos += a
                avisos += b
            if len(infos) > 60:
                avisos.append(f"{nome}: só os primeiros 60 arquivos foram lidos")
            return lidos, avisos
    return [], [f"{nome}: formato não lido, abra à mão"]


def editais(c, api, ids):
    """Baixa e lê os arquivos dos editais indicados. Relê se o edital mudou."""
    falta = []
    for i in ids:
        x = c.execute("""select c.* from compras c left join leituras l on l.compra=c.id
            where c.id=? and (l.versao is null or l.versao<>c.atualizada)""", (i,)).fetchone()
        if x:
            falta.append(x)

    def um(x):
        lidos, avisos = [], []
        for a in api.arquivos(x):
            nome = a.get("titulo") or "arquivo"
            try:
                l, v = _abrir(nome, api.baixar(a["url"]))
                lidos += l
                avisos += v
            except Falha as e:
                avisos.append(f"{nome}: {e}")
        return lidos, avisos

    falhas = []
    for x, r, e in api.mapear(um, falta):
        if e:
            falhas.append(f"edital {x['id']}: {e}")
            continue
        lidos, avisos = r
        c.execute("delete from textos where compra=?", (x["id"],))
        for nome, pags in lidos:
            c.executemany("insert or replace into textos values(?,?,?,?)",
                          [(x["id"], nome, n, t) for n, t in (pags.items() if isinstance(pags, dict) else enumerate(pags, 1))])
        # se algum download falhou, não marca como lido: tenta de novo na próxima vez
        ok = not any("download" in a for a in avisos)
        c.execute("insert or replace into leituras values(?,?,?)",
                  (x["id"], x["atualizada"] if ok else "", json.dumps(avisos, ensure_ascii=False)))
    c.commit()
    return {"lidos": len(falta) - len(falhas), "falhas": falhas}
