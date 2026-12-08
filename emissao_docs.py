"""
emissao_docs.py - aba CONSULTAS > EMISSÃO DE DOCUMENTOS (CRLV-e em PDF).

Cada estado usa a API mais barata que emite NA HORA (decidido com o Diego em 03/12/2026).
Estados que só emitem depois (DF) e os sem emissão própria (ES, PB, RN, RS, SC, SE, AM) ficam de fora.
A tela mostra o PREÇO DE CUSTO de cada documento, para o escritório saber quanto cobrar.

Rotas:
  GET  /api/emissao/estados          -> estados disponíveis, custo e campos que cada um pede
  POST /api/emissao/crlv             {uf, placa, renavam, documento}  -> começa a emissão
  GET  /api/emissao/<id>             -> situação
  GET  /api/emissao                  -> lista (?dia=AAAA-MM-DD | ?mes=AAAA-MM | ?placa=...; sem filtro = hoje)
  GET  /emissao/<id>.pdf             -> o PDF emitido (fica guardado)

Tokens só no Render: APIFULL_TOKEN, APIBRASIL_TOKEN e CONSULTASVEICULOS_TOKEN (DataCube / consultasdeveiculos.com).
"""
import base64
import json
import os
import re
import threading
import urllib.error
import urllib.request
from datetime import timedelta

from flask import jsonify, request, session, Response

from laudo_leilao import _agora, _post_json, _s, _valor_brl, PLACA_RE, _so_admin, _por_usuario

APIFULL_URL = "https://api.apifull.com.br/api/"
APIBRASIL_URL = "https://gateway.apibrasil.io/api/v2/consulta/veiculos/credits"
DATACUBE_URL = "https://api.consultasdeveiculos.com"   # POST form-urlencoded, auth_token no corpo

# DataCube (consultasdeveiculos.com) — endpoints de CRLV-e da collection Postman V2.10.2.119.
# Só entra em ESTADOS quando o Diego aprovar o preço da conta dele (datacube_ativar abaixo).
DATACUBE_CRLV = {
    "AC": ("/veiculos/documentos-crlve-ac", []), "AL": ("/veiculos/documentos-crlve-al", []),
    "AM": ("/veiculos/documentos-crlve-am", []), "AP": ("/veiculos/documentos-crlve-ap", ["documento", "renavam"]),
    "BA": ("/veiculos/documentos-crlve-ba-v2", []), "CE": ("/veiculos/documentos-crlve-ce", []),
    "DF": ("/veiculos/documentos-crlve-df", []), "ES": ("/veiculos/documentos-crlve-es", ["renavam", "documento"]),
    "GO": ("/veiculos/documentos-crlve-go-v2", []), "MA": ("/veiculos/documentos-crlve-ma", ["documento", "renavam"]),
    "MT": ("/veiculos/documentos-crlve-mt", ["documento", "renavam"]), "MG": ("/veiculos/documentos-crlve-mg-v2", ["documento"]),
    "MS": ("/veiculos/documentos-crlve-ms", []), "PA": ("/veiculos/documentos-crlve-pa-v2", []),
    "PB": ("/veiculos/documentos-crlve-pb", []), "PE": ("/veiculos/documentos-crlve-pe-v3", []),
    "PR": ("/veiculos/documentos-crlve-pr-v2", ["renavam"]), "PI": ("/veiculos/documentos-crlve-pi", ["renavam"]),
    "RN": ("/veiculos/documentos-crlve-rn-v2", []), "RJ": ("/veiculos/documentos-crlve-rj-v2", []),
    "RR": ("/veiculos/documentos-crlve-rr", []), "RS": ("/veiculos/documentos-crlve-rs-v2", []),
    "SC": ("/veiculos/documentos-crlve-sc-v2", []), "SE": ("/veiculos/documentos-crlve-se", []),
    "SP": ("/veiculos/documentos-crlve-sp-v4", ["documento", "renavam"]), "TO": ("/veiculos/documentos-crlve-to", ["renavam", "documento"]),
}

# uf: (fornecedor, código, custo, campos extras exigidos)
ESTADOS = {
    "GO": ("apifull", "crlv-go", 7.31, ["renavam", "documento"]),
    "TO": ("apifull", "crlv-to", 7.31, []),
    "PI": ("apifull", "crlv-pi", 7.31, []),
    "RR": ("apifull", "crlv-rr", 7.31, []),
    "AP": ("apibrasil", "documento-crlv-ap", 8.00, ["renavam", "documento"]),
    "MA": ("apibrasil", "documento-crlv-ma", 8.00, ["renavam", "documento"]),
    "MT": ("apibrasil", "documento-crlv-mt", 8.00, ["renavam", "documento"]),
    "MG": ("apibrasil", "documento-crlv-mg", 8.00, ["renavam", "documento"]),
    "PA": ("apifull", "crlv-pa", 8.82, []),
    "RO": ("apibrasil", "documento-crlv-ro", 10.00, []),
    "SP": ("apifull", "crlv-sp-v2", 10.08, []),
    "PR": ("apifull", "crlv-pr", 11.25, []),
    "MS": ("apibrasil", "documento-crlv-ms", 14.00, []),
    "AC": ("apibrasil", "documento-crlv-ac", 16.00, ["renavam", "documento"]),
    "BA": ("apibrasil", "documento-crlv-ba", 30.00, ["renavam", "documento"]),
    "RJ": ("apibrasil", "documento-crlv-rj", 40.00, []),
    "AL": ("apibrasil", "documento-crlv-al", 60.00, []),
    "CE": ("apibrasil", "documento-crlv-ce", 79.80, []),
    "PE": ("apibrasil", "documento-crlv-pe", 100.00, []),
}
NOMES_UF = {"GO": "Goiás", "TO": "Tocantins", "PI": "Piauí", "RR": "Roraima", "AP": "Amapá", "MA": "Maranhão",
            "MT": "Mato Grosso", "MG": "Minas Gerais", "PA": "Pará", "RO": "Rondônia", "SP": "São Paulo",
            "PR": "Paraná", "MS": "Mato Grosso do Sul", "AC": "Acre", "BA": "Bahia", "RJ": "Rio de Janeiro",
            "AL": "Alagoas", "CE": "Ceará", "PE": "Pernambuco"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS emissoes_doc (
    id        BIGSERIAL PRIMARY KEY,
    tipo      TEXT DEFAULT 'crlv',
    uf        TEXT NOT NULL,
    placa     TEXT NOT NULL,
    fornecedor TEXT DEFAULT '',
    usuario   TEXT DEFAULT '',
    criado    TEXT DEFAULT '',
    status    TEXT DEFAULT 'processando',
    erro      TEXT DEFAULT '',
    custo     TEXT DEFAULT '',
    bruto     TEXT DEFAULT '',
    pdf_b64   TEXT DEFAULT '',
    r2_chave  TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS emissoes_doc_placa_idx ON emissoes_doc (placa);
"""


def _so_dig(x):
    return re.sub(r"\D", "", _s(x))


def _baixar(url, token=None):
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"} if token else {})
    with urllib.request.urlopen(req, timeout=90) as r:
        return r.read()


def _pdf_de_texto(t):
    """Aceita 'data:application/pdf;base64,...' ou base64 puro; devolve bytes do PDF ou None."""
    t = _s(t)
    if t.startswith("data:"):
        t = t.split(",", 1)[-1]
    try:
        b = base64.b64decode(re.sub(r"\s+", "", t), validate=False)
    except Exception:
        return None
    if b[:4] == b"%PDF":
        return b
    try:  # às vezes vem base64 de 'data:application/pdf;base64,...'
        b2 = b.decode("ascii", "ignore")
        if b2.startswith("data:"):
            return _pdf_de_texto(b2)
    except Exception:
        pass
    return None


def _emitir_datacube(uf, placa, renavam, documento):
    import urllib.parse
    token = os.environ.get("CONSULTASVEICULOS_TOKEN", "").strip()
    if not token:
        raise RuntimeError("CONSULTASVEICULOS_TOKEN não configurado no Render")
    rota, campos = DATACUBE_CRLV[uf]
    corpo = {"auth_token": token, "placa": placa}
    if "renavam" in campos:
        corpo["renavam"] = renavam
    if "documento" in campos:
        corpo["documento"] = documento
    req = urllib.request.Request(DATACUBE_URL + rota, data=urllib.parse.urlencode(corpo).encode(), method="POST",
                                 headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=240) as r:
            j = json.loads(r.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as e:
        try:
            j = json.loads(e.read().decode("utf-8") or "{}")
        except Exception:
            raise RuntimeError(f"A base respondeu HTTP {e.code}")
    if not j.get("status"):
        raise RuntimeError(_s(j.get("msg") or j.get("message") or "a base não emitiu")[:300])
    res = j.get("result") if isinstance(j.get("result"), dict) else {}
    pdf = _pdf_de_texto(res.get("pdf_base64"))
    if not pdf:
        raise RuntimeError("A base respondeu, mas não devolveu o PDF do CRLV-e.")
    bruto = {k: v for k, v in j.items() if k != "result"}
    bruto["ano_exercicio"] = res.get("ano_exercicio")
    return pdf, bruto


def emitir_crlv(uf, placa, renavam, documento):
    """Devolve (pdf_bytes, resposta_crua_sem_pdf). Levanta RuntimeError com a mensagem da base."""
    forn, cod, _, campos = ESTADOS[uf]
    if forn == "datacube":
        return _emitir_datacube(uf, placa, renavam, documento)
    if forn == "apifull":
        token = os.environ.get("APIFULL_TOKEN", "").strip()
        if not token:
            raise RuntimeError("APIFULL_TOKEN não configurado no Render")
        corpo = {"link": cod, "placa": placa, "pdf": True}
        if "renavam" in campos:
            corpo["renavam"] = renavam
            corpo["documento"] = documento
        j = _post_json(APIFULL_URL + cod, corpo, token, timeout=180)
        if _s(j.get("status")).lower() != "sucesso":
            raise RuntimeError(_s(j.get("message") or j.get("mensagem") or j.get("status") or "a base não emitiu")[:300])
        pdf = None
        aux = j.get("aux") if isinstance(j.get("aux"), dict) else {}
        for k in ("pdfBase64", "fileBase64", "link", "pdf"):
            if aux.get(k):
                pdf = _pdf_de_texto(aux[k])
                if not pdf and _s(aux[k]).startswith("http"):
                    pdf = _baixar(_s(aux[k]))
                if pdf:
                    break
        if not pdf:  # procura em qualquer lugar da resposta
            pilha = [j]
            while pilha and not pdf:
                o = pilha.pop()
                if isinstance(o, dict):
                    pilha.extend(o.values())
                elif isinstance(o, list):
                    pilha.extend(o)
                elif isinstance(o, str) and len(o) > 1000:
                    pdf = _pdf_de_texto(o)
        if not pdf:
            raise RuntimeError("A base respondeu, mas não devolveu o PDF do CRLV-e.")
        if isinstance(j.get("aux"), dict):
            j = dict(j, aux={k: (v[:80] + "…") if isinstance(v, str) and len(v) > 200 else v for k, v in j["aux"].items()})
        return pdf, j
    # APIBrasil
    token = os.environ.get("APIBRASIL_TOKEN", "").strip()
    if not token:
        raise RuntimeError("APIBRASIL_TOKEN não configurado no Render")
    corpo = {"tipo": cod, "placa": placa, "homolog": False}
    if "renavam" in campos:
        corpo["renavam"] = renavam
        corpo["cpf"] = documento
    j = _post_json(APIBRASIL_URL, corpo, token, timeout=180)

    try:
        from saldos_api import anotar_apibrasil
        anotar_apibrasil(j)
    except Exception:
        pass
    if j.get("error") or int(j.get("status_code") or 0) != 200:
        raise RuntimeError(_s(j.get("message") or "a base não emitiu")[:300])
    resp = j.get("response") or j.get("data") or {}
    st = (resp.get("status_retorno") or {}) if isinstance(resp, dict) else {}
    if st and _s(st.get("codigo")) not in ("1", ""):
        raise RuntimeError(_s(st.get("descricao") or "a base não emitiu")[:300])
    url = _s(resp.get("pdf") if isinstance(resp, dict) else "")
    if not url:
        raise RuntimeError("A base respondeu, mas não devolveu o PDF do CRLV-e.")
    pdf = _pdf_de_texto(url) if not url.startswith("http") else None
    if not pdf:
        try:
            pdf = _baixar(url)
        except Exception:
            pdf = _baixar(url, token)
        if pdf[:4] != b"%PDF":
            pdf = _baixar(url, token)
    if pdf[:4] != b"%PDF":
        raise RuntimeError("O link do PDF não devolveu um arquivo PDF.")
    return pdf, j


def registrar(app, db, login_required):
    with db(commit=True) as cur:
        cur.execute(SCHEMA)
    try:
        import armazenamento as ARM
    except Exception:
        ARM = None

    def _atualiza(id_, **campos):
        sets = ", ".join(f"{k} = %s" for k in campos)
        with db(commit=True) as cur:
            cur.execute(f"UPDATE emissoes_doc SET {sets} WHERE id = %s", list(campos.values()) + [id_])

    def _processar(id_, uf, placa, renavam, documento):
        try:
            pdf, bruto = emitir_crlv(uf, placa, renavam, documento)
            custo = ESTADOS[uf][2]
            if isinstance(bruto, dict) and bruto.get("valor_consulta"):
                custo = _valor_brl(bruto.get("valor_consulta")) or custo
            chave = ""
            if ARM and ARM.r2_ativo():
                try:
                    chave = ARM.chave_nova(f"CRLV_{uf}_{placa}_{id_}.pdf", pasta="crlv")
                    ARM.r2_gravar(chave, pdf, "application/pdf")
                except Exception as e:
                    print("emissão: R2 falhou, guardando no banco:", e)
                    chave = ""
            _atualiza(id_, status="ok", custo="R$ " + f"{custo:.2f}".replace(".", ","), r2_chave=chave,
                      pdf_b64="" if chave else base64.b64encode(pdf).decode(),
                      bruto=json.dumps(bruto, ensure_ascii=False)[:20000])
        except Exception as e:
            _atualiza(id_, status="erro", erro=str(e)[:400])

    @app.route("/api/datacube/teste-cnh-go", methods=["GET"])
    @login_required
    def dc_teste_cnh_go():
        """Só o admin: consulta de teste da Pontuação CNH Goiás na DataCube (avaliação do fornecedor)."""
        import urllib.parse
        if session.get("perfil") != "admin":
            return jsonify(ok=False, erro="só admin"), 403
        token = os.environ.get("CONSULTASVEICULOS_TOKEN", "").strip()
        cnh = _so_dig(request.args.get("cnh"))
        if not token:
            return jsonify(ok=False, erro="CONSULTASVEICULOS_TOKEN não configurado no Render")
        if len(cnh) < 9:
            return jsonify(ok=False, erro="informe ?cnh=")
        req = urllib.request.Request(DATACUBE_URL + "/cnh/go-completa",
                                     data=urllib.parse.urlencode({"auth_token": token, "cnh": cnh}).encode(), method="POST",
                                     headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=240) as r:
                st, txt = r.status, r.read().decode("utf-8", "ignore")
        except urllib.error.HTTPError as e:
            st, txt = e.code, e.read().decode("utf-8", "ignore")
        except Exception as e:
            return jsonify(ok=False, erro=f"DataCube não respondeu: {str(e)[:200]}")
        try:
            j = json.loads(txt or "{}")
        except Exception:
            j = {"bruto": txt[:2000]}
        return jsonify(ok=True, http=st, resposta=j)

    @app.route("/api/emissao/estados", methods=["GET"])
    @login_required
    def emissao_estados():
        return jsonify(ok=True, estados=[
            {"uf": uf, "nome": NOMES_UF.get(uf, uf), "fornecedor": f, "custo": c, "campos": cp}
            for uf, (f, _, c, cp) in sorted(ESTADOS.items(), key=lambda x: (x[1][2], x[0]))])

    @app.route("/api/emissao/crlv", methods=["POST"])
    @login_required
    def emissao_iniciar():
        b = request.get_json(silent=True) or {}
        uf = _s(b.get("uf")).upper()
        placa = re.sub(r"[^A-Z0-9]", "", _s(b.get("placa")).upper())
        renavam = _so_dig(b.get("renavam"))
        documento = _so_dig(b.get("documento"))
        if uf not in ESTADOS:
            return jsonify(ok=False, erro="Estado não disponível."), 400
        if not PLACA_RE.match(placa):
            return jsonify(ok=False, erro="Placa inválida."), 400
        if "renavam" in ESTADOS[uf][3]:
            if not (9 <= len(renavam) <= 11):
                return jsonify(ok=False, erro="Esse estado exige o Renavam."), 400
            if len(documento) not in (11, 14):
                return jsonify(ok=False, erro="Esse estado exige o CPF/CNPJ do proprietário."), 400
            renavam = renavam.zfill(11)
        limite = (_agora() - timedelta(minutes=15)).strftime("%Y-%m-%d %H:%M:%S")
        with db() as cur:
            cur.execute("""SELECT id FROM emissoes_doc WHERE uf=%s AND placa=%s AND status IN ('processando','ok')
                           AND criado >= %s ORDER BY id DESC LIMIT 1""", (uf, placa, limite))
            ja = cur.fetchone()
        if ja and not b.get("forcar"):
            return jsonify(ok=True, id=ja["id"], repetida=True)
        with db(commit=True) as cur:
            cur.execute("""INSERT INTO emissoes_doc (uf, placa, fornecedor, usuario, criado, status)
                           VALUES (%s,%s,%s,%s,%s,'processando') RETURNING id""",
                        (uf, placa, ESTADOS[uf][0], session.get("user_nome", ""), _agora().strftime("%Y-%m-%d %H:%M:%S")))
            id_ = cur.fetchone()["id"]
        threading.Thread(target=_processar, args=(id_, uf, placa, renavam, documento), daemon=True).start()
        return jsonify(ok=True, id=id_)

    @app.route("/api/emissao/<int:id_>", methods=["GET"])
    @login_required
    def emissao_status(id_):
        with db() as cur:
            cur.execute("SELECT id, uf, placa, status, erro, custo FROM emissoes_doc WHERE id=%s", (id_,))
            r = cur.fetchone()
        if not r:
            return jsonify(ok=False, erro="não encontrado"), 404
        return jsonify(ok=True, **dict(r))

    @app.route("/api/emissao", methods=["GET"])
    @login_required
    def emissao_lista():
        dia = _s(request.args.get("dia"))[:10]
        mes = _s(request.args.get("mes"))[:7]
        placa = re.sub(r"[^A-Z0-9]", "", _s(request.args.get("placa")).upper())
        admin = session.get("perfil") == "admin"
        func = _s(request.args.get("usuario")) if admin else ""
        cond, par = ["1=1"], []
        if func:
            cond.append("usuario = %s"); par.append(func)
        if not (dia or mes or placa or func):
            dia = _agora().strftime("%Y-%m-%d")
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", dia):
            cond.append("criado LIKE %s"); par.append(dia + "%")
        if re.fullmatch(r"\d{4}-\d{2}", mes):
            cond.append("criado LIKE %s"); par.append(mes + "%")
        if placa:
            cond.append("placa LIKE %s"); par.append("%" + placa + "%")
        with db() as cur:
            cur.execute(f"""SELECT id, tipo, uf, placa, usuario, criado, status, erro, custo FROM emissoes_doc
                            WHERE {' AND '.join(cond)} ORDER BY id DESC LIMIT 500""", par)
            itens = [dict(r) for r in cur.fetchall()]
        total = sum(_valor_brl(i["custo"]) or 0 for i in itens if i["status"] == "ok")
        return jsonify(ok=True, itens=_so_admin(itens, admin, None), total_custo=round(total, 2), admin=admin,
                       por_usuario=_por_usuario(itens, lambda i: i["status"] == "ok") if admin else None)

    @app.route("/emissao/<int:id_>.pdf", methods=["GET"])
    @login_required
    def emissao_pdf(id_):
        with db() as cur:
            cur.execute("SELECT uf, placa, status, pdf_b64, r2_chave FROM emissoes_doc WHERE id=%s", (id_,))
            r = cur.fetchone()
        if not r or r["status"] != "ok":
            return Response("Documento não encontrado.", 404, mimetype="text/plain")
        pdf = ARM.r2_ler(r["r2_chave"]) if r["r2_chave"] else base64.b64decode(r["pdf_b64"])
        return Response(pdf, mimetype="application/pdf",
                        headers={"Content-Disposition": f'inline; filename="CRLV_{r["placa"]}_{r["uf"]}.pdf"'})
