"""Cliente das APIs públicas do PNCP. Não exige senha."""
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import requests

CONSULTA = "https://pncp.gov.br/api/consulta/v1/contratacoes/"
ORGAOS = "https://pncp.gov.br/api/pncp/v1/orgaos/"
MODALIDADES = {"pregao": 6, "dispensa": 8, "concorrencia": 4}


class Falha(Exception):
    pass


class Pncp:
    def __init__(self, trabalhadores=6, tentativas=4, espera=1.5, limite=None):
        self.trabalhadores, self.tentativas, self.espera = trabalhadores, tentativas, espera
        self.fim = time.monotonic() + limite if limite else None  # depois disso, para e deixa o resto para a próxima
        self._local = threading.local()
        self._livre = 0.0  # quando o PNCP pede calma (429), todas as buscas esperam juntas até aqui

    def _sessao(self):
        if not hasattr(self._local, "s"):
            self._local.s = requests.Session()
        return self._local.s

    def _calma(self, resposta, t):
        """Espera o que o PNCP pediu; sem pedido claro, 5, 10, 20... segundos."""
        pedido = resposta.headers.get("Retry-After", "")
        s = min(int(pedido) if pedido.isdigit() else 5 * 2 ** t, 60)
        self._livre = max(self._livre, time.monotonic() + s)

    def get(self, url, **params):
        erro, t, recusas = None, 0, 0
        while t < self.tentativas:
            falta = self._livre - time.monotonic()
            if falta > 0:
                if self.fim and time.monotonic() + falta > self.fim:
                    raise Falha("tempo esgotado")
                time.sleep(falta)
            if self.fim and time.monotonic() > self.fim:
                raise Falha("tempo esgotado")
            try:
                r = self._sessao().get(url, params=params, timeout=40)
                if r.status_code in (204, 404):
                    return None
                if r.ok:
                    return r.json()
                erro = f"HTTP {r.status_code}"
                if r.status_code == 429 and recusas < 8:  # recusa por excesso não gasta tentativa
                    self._calma(r, min(recusas, 4))
                    recusas += 1
                    continue
                if r.status_code in (400, 422):
                    break
            except (requests.RequestException, ValueError) as e:
                erro = type(e).__name__
            t += 1
            time.sleep(self.espera * t)
        raise Falha(f"{url}: {erro}")

    def no_ar(self, vezes=5, pausa=20):
        """O PNCP responde? Qualquer resposta abaixo de 500 serve."""
        for t in range(vezes):
            try:
                if self._sessao().get(CONSULTA + "proposta", timeout=10).status_code < 500:
                    return True
            except requests.RequestException:
                pass
            if t < vezes - 1:
                time.sleep(pausa)
        return False

    def mapear(self, f, itens):
        """Executa f em paralelo. Devolve (item, resultado, erro)."""
        def um(x):
            try:
                return x, f(x), None
            except Falha as e:
                return x, None, str(e)

        with ThreadPoolExecutor(self.trabalhadores) as ex:
            yield from ex.map(um, itens)

    def _paginas(self, rota, **p):
        d = self.get(CONSULTA + rota, pagina=1, tamanhoPagina=50, **p)
        if not d:
            return [], []
        saida, falhas = list(d["data"]), []
        for n, r, e in self.mapear(lambda n: self.get(CONSULTA + rota, pagina=n, tamanhoPagina=50, **p),
                                   range(2, d["totalPaginas"] + 1)):
            if e:
                falhas.append(f"página {n} de {rota}: {e}")
            elif r:
                saida += r["data"]
        return saida, falhas

    def abertas(self, uf, modalidade, ate):
        return self._paginas("proposta", dataFinal=f"{ate:%Y%m%d}", uf=uf,
                             codigoModalidadeContratacao=MODALIDADES[modalidade])

    def publicadas(self, uf, modalidade, de, ate):
        return self._paginas("publicacao", dataInicial=f"{de:%Y%m%d}", dataFinal=f"{ate:%Y%m%d}", uf=uf,
                             codigoModalidadeContratacao=MODALIDADES[modalidade])

    @staticmethod
    def base(c):
        return f"{ORGAOS}{c['cnpj']}/compras/{c['ano']}/{c['seq']}"

    def itens(self, c):
        saida, p = [], 1
        while True:
            d = self.get(self.base(c) + "/itens", pagina=p, tamanhoPagina=500) or []
            novos = [i for i in d if i["numeroItem"] not in {x["numeroItem"] for x in saida}]
            saida += novos
            if len(d) < 500 or not novos:
                return saida
            p += 1

    def resultados(self, c, n):
        return self.get(f"{self.base(c)}/itens/{n}/resultados") or []

    def arquivos(self, c):
        return self.get(self.base(c) + "/arquivos") or []

    def baixar(self, url, maximo=40_000_000):
        if self.fim and time.monotonic() > self.fim:
            raise Falha("download: tempo esgotado")
        try:
            with self._sessao().get(url, timeout=(10, 40), stream=True) as r:
                r.raise_for_status()
                partes, n = [], 0
                for b in r.iter_content(1 << 16):
                    partes.append(b)
                    n += len(b)
                    if n > maximo:
                        raise Falha(f"arquivo maior que {maximo // 1_000_000} MB")
                return b"".join(partes)
        except requests.RequestException as e:
            raise Falha(f"download: {type(e).__name__}")


def link(c):
    return f"https://pncp.gov.br/app/editais/{c['cnpj']}/{c['ano']}/{c['seq']}"
