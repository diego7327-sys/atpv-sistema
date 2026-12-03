"""
saldos_api.py - saldo de cada API de consulta (só o admin vê, na aba Consultas).

  GET /api/saldos-api  (só admin)  -> saldo da API Full (na hora) e da APIBrasil
                                      (na hora, se a APIBrasil responder; senão o último
                                      saldo que veio junto de uma consulta paga)

A APIBrasil devolve o saldo ("balance") em toda consulta paga: anotar_apibrasil(resposta)
guarda esse valor com data e hora.
"""
import json
import os
import urllib.request

from flask import jsonify, session

from laudo_leilao import _agora, _s, _valor_brl

_DB = {"db": None}

SCHEMA = """
CREATE TABLE IF NOT EXISTS saldos_api (
    fornecedor TEXT PRIMARY KEY,
    saldo      TEXT DEFAULT '',
    quando     TEXT DEFAULT ''
);
"""

URL_APIFULL = "https://api.apifull.com.br/api/get-balance"
URLS_APIBRASIL = ("https://gateway.apibrasil.io/api/v2/profile/me", "https://gateway.apibrasil.io/api/v2/user/balance")

RECARGA = {"apifull": "https://app.apifull.com.br/",
           "apibrasil": "https://app.apibrasil.io/recargas"}


def _num(v):
    if isinstance(v, (int, float)):
        return float(v)
    return _valor_brl(v)


def _achar_saldo(o):
    """Procura um campo de saldo em qualquer nível da resposta."""
    pilha = [o]
    while pilha:
        x = pilha.pop(0)
        if isinstance(x, dict):
            for k, v in x.items():
                if k.lower() in ("balance", "saldo", "saldo_atual", "saldoatual", "credito", "creditos", "credit", "credits"):
                    n = _num(v)
                    if n is not None:
                        return n
            pilha.extend(v for v in x.values() if isinstance(v, (dict, list)))
        elif isinstance(x, list):
            pilha.extend(x)
    return None


def _gravar(fornecedor, saldo):
    db = _DB["db"]
    if db is None or saldo is None:
        return
    try:
        with db(commit=True) as cur:
            cur.execute("""INSERT INTO saldos_api (fornecedor, saldo, quando) VALUES (%s,%s,%s)
                           ON CONFLICT (fornecedor) DO UPDATE SET saldo=EXCLUDED.saldo, quando=EXCLUDED.quando""",
                        (fornecedor, f"{saldo:.2f}", _agora().strftime("%Y-%m-%d %H:%M:%S")))
    except Exception as e:
        print("saldos_api: não gravou", e)


def anotar_apibrasil(j):
    """Chamar com a resposta de qualquer consulta paga da APIBrasil."""
    try:
        if isinstance(j, dict) and not j.get("homolog") and j.get("balance") is not None:
            _gravar("apibrasil", _num(j.get("balance")))
    except Exception:
        pass


def _get(url, token):
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}", "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read().decode("utf-8"))


def registrar(app, db, login_required):
    _DB["db"] = db
    with db(commit=True) as cur:
        cur.execute(SCHEMA)

    def _ultimo(f):
        with db() as cur:
            cur.execute("SELECT saldo, quando FROM saldos_api WHERE fornecedor=%s", (f,))
            r = cur.fetchone()
        return (float(r["saldo"]), r["quando"]) if r and r["saldo"] else (None, "")

    @app.route("/api/saldos-api", methods=["GET"])
    @login_required
    def saldos_api():
        if session.get("perfil") != "admin":
            return jsonify(ok=False, erro="só admin"), 403
        out = []
        # API Full: consulta o saldo na hora (não cobra)
        s, quando, aoVivo, erro = None, "", False, ""
        tk = os.environ.get("APIFULL_TOKEN", "").strip()
        if tk:
            try:
                s = _achar_saldo(_get(URL_APIFULL, tk))
                if s is not None:
                    aoVivo, quando = True, _agora().strftime("%Y-%m-%d %H:%M:%S")
                    _gravar("apifull", s)
            except Exception as e:
                erro = str(e)[:120]
        if s is None:
            s, quando = _ultimo("apifull")
        out.append({"fornecedor": "apifull", "nome": "API Full", "saldo": s, "quando": quando, "ao_vivo": aoVivo,
                    "erro": erro, "recarga": RECARGA["apifull"],
                    "usa": "FIPE, cadastro automático (placa/CPF), situação do veículo, CRLV-e GO/TO/PI/RR/PA/SP/PR"})
        # APIBrasil: tenta na hora; se não der, mostra o último saldo anotado numa consulta paga
        s, quando, aoVivo, erro = None, "", False, ""
        tk = os.environ.get("APIBRASIL_TOKEN", "").strip()
        if tk:
            for url in URLS_APIBRASIL:
                try:
                    s = _achar_saldo(_get(url, tk))
                    if s is not None:
                        aoVivo, quando = True, _agora().strftime("%Y-%m-%d %H:%M:%S")
                        _gravar("apibrasil", s)
                        break
                except Exception as e:
                    erro = str(e)[:120]
        if s is None:
            s, quando = _ultimo("apibrasil")
            erro = ""
        out.append({"fornecedor": "apibrasil", "nome": "APIBrasil", "saldo": s, "quando": quando, "ao_vivo": aoVivo,
                    "erro": erro, "recarga": RECARGA["apibrasil"],
                    "usa": "leilão com score, histórico de proprietários, CRLV-e AP/MA/MT/MG/RO/MS/AC/BA/RJ/AL/CE/PE"})
        return jsonify(ok=True, saldos=out)
