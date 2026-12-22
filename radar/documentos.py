"""Confere os documentos do cliente na data da sessão."""
from datetime import date

NOMES = {
    "contrato_social": "Contrato social", "cnd_federal": "Certidão federal", "cnd_estadual": "Certidão estadual",
    "cnd_municipal": "Certidão municipal", "fgts": "Certidão do FGTS", "cndt": "Certidão trabalhista",
    "cnd_falencia": "Certidão de falência", "balanco": "Balanços e índices", "atestado": "Atestado de capacidade técnica",
    "sicaf": "SICAF", "afe": "AFE da Anvisa", "licenca_sanitaria": "Licença sanitária",
    "registro_anvisa": "Registro ou isenção na Anvisa", "laudos": "Laudos técnicos"}
BASICOS = ("contrato_social", "cnd_federal", "cnd_estadual", "cnd_municipal", "fgts", "cndt")


def conferir(cliente, sessao, exigencias):
    """Une o básico da Lei 14.133 com o que foi localizado no edital."""
    pedidos = {t: "básico" for t in BASICOS}
    for e in exigencias:
        if e["documento"] and e["estado"] in ("exige", "depende"):
            pedidos[e["documento"]] = "edital"
    for t in ("afe", "licenca_sanitaria"):
        pedidos.setdefault(t, "confira se a atividade exige")
    tem = {d["tipo"]: d for d in cliente.documentos or []}
    saida = []
    for t, origem in pedidos.items():
        d = tem.get(t)
        if cliente.documentos is None:
            s, v = "não informado", None
        elif not d or d.get("situacao") == "falta":
            s, v = "falta", None
        else:
            v = d.get("validade")
            if not v:
                s = "ok"
            else:
                s = "ok" if date.fromisoformat(v) >= sessao else "vence antes"
        saida.append(dict(tipo=t, nome=NOMES[t], situacao=s, validade=v, origem=origem))
    return sorted(saida, key=lambda x: {"falta": 0, "não informado": 0, "vence antes": 1, "ok": 2}[x["situacao"]])
