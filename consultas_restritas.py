"""
consultas_restritas.py - aba CONSULTAS > CONSULTAS RESTRITAS (API FetchBrasil).

Usada só quando as outras APIs (API Full, APIBrasil, robô do Detran) não resolverem.
Admin e funcionários (lojas/empresas não têm acesso). Cada consulta pede o motivo e fica registrada
(o "quem" só o admin vê). Token só no Render: FETCHBRASIL_TOKEN.

Formato da FetchBrasil: GET https://api.fetchbrasil.pro/?token=...&api=<chave>&query=<valor>
(parâmetros extras vão dentro do query: "ABC1234&numero_atpve=..." -> codificado como %26 / %3D).

Ficam FORA por decisão do Diego (16/12/2026): bases "PWN", foto/reconhecimento facial, SUS, Exército (EB),
parentes e busca de pessoas (nome, telefone, e-mail, endereço, filiação, nascimento, redes sociais).

Rotas:
  GET  /api/restritas/catalogo          -> lista das consultas liberadas
  POST /api/restritas                   {api, valor, extra, motivo} -> começa a consulta
  GET  /api/restritas/<id>              -> situação + resultado
  GET  /api/restritas                   -> lista (?dia= | ?mes= | ?valor= ; sem filtro = hoje)
  GET  /restritas/<id>.pdf              -> PDF (quando a consulta devolve PDF, ex.: CRLV-e)
  GET  /restritas/<id>.json             -> resposta completa
"""
import base64
import json
import os
import re
import threading
import urllib.error
import urllib.parse
import urllib.request
from datetime import timedelta

from flask import jsonify, request, session, Response

from laudo_leilao import _agora, _s, _valor_brl, _so_admin, _por_usuario

URL = "https://api.fetchbrasil.pro/"
FMT = "%Y-%m-%d %H:%M:%S"

# (chave, nome, grupo, parâmetro, preço)
_UF_CRLV = {"AC": 19.76, "AL": 14.82, "AP": 4.94, "BA": 32.12, "CE": 54.34, "ES": 18.52, "GO": 2.00, "MA": 4.94,
            "MG": 2.00, "MS": 16.06, "MT": 4.94, "PA": 4.94, "PE": 49.16, "PI": 4.94, "PR": 7.42, "RJ": 14.82,
            "RO": 17.30, "RR": 8.14, "SE": 11.12, "SP": 12.10, "TO": 4.94}
CATALOGO = [(f"CRLV-{uf}", f"CRLV-e digital — {uf}", "CRLV-e (documento digital)", "placa", p)
            for uf, p in sorted(_UF_CRLV.items())] + [
    # veículo - Serpro / Senatran / Renavam
    ("placa_serpro", "Veículo por placa (Serpro)", "Veículo", "placa", 0.07),
    ("placa_serpro_debitos", "Veículo + resumo de débitos (Serpro)", "Veículo", "placa", 0.11),
    ("placa_serpro_possuidor", "Veículo, possuidor e situação legal (Serpro)", "Veículo", "placa", 0.11),
    ("chassi_serpro", "Veículo por chassi (Serpro)", "Veículo", "chassi", 0.07),
    ("renavam_serpro", "Veículo por Renavam (Serpro)", "Veículo", "renavam", 0.07),
    ("placa_senatran", "Veículo por placa (Senatran)", "Veículo", "placa", 0.10),
    ("chassi_senatran", "Veículo por chassi (Senatran)", "Veículo", "chassi", 0.10),
    ("motor_senatran", "Veículo por motor (Senatran)", "Veículo", "motor", 0.10),
    ("placa_realtime", "Veículo por placa em tempo real (Detran-DF/Serpro/Senatran)", "Veículo", "placa", 0.10),
    ("renavam_placa", "Veículo por placa (Renavam)", "Veículo", "placa", 0.08),
    ("renavam_placa_completo", "Veículo completo: CRV/CRLV-e, detentor, comunicação/intenção de venda (Renavam)",
     "Veículo", "placa", 0.25),
    ("renavam_chassi", "Veículo por chassi (Renavam)", "Veículo", "chassi", 0.08),
    ("renavam_motor", "Veículo por motor (Renavam)", "Veículo", "motor", 0.08),
    ("renavam_renavam", "Veículo por Renavam (Renavam)", "Veículo", "renavam", 0.08),
    ("renavam_base_estadual", "Base estadual do veículo por placa (Renavam)", "Veículo", "placa", 0.10),
    ("renavam_endereco_proprietario", "Endereço do proprietário atual por placa (Renavam)", "Veículo", "placa", 0.10),
    ("renavam_frota", "Frota (veículos) por CPF/CNPJ (Renavam)", "Veículo", "documento", 0.10),
    # histórico / venda
    ("historico_proprietario", "Cadeia de proprietários (histórico CRV)", "Histórico e venda", "placa", 0.17),
    ("renavam_historico_crv", "Histórico de CRV por placa (Renavam)", "Histórico e venda", "placa", 0.16),
    ("renavam_historico_crlv", "Histórico de CRLV por placa (Renavam)", "Histórico e venda", "placa", 0.15),
    ("renavam_comunicacao_venda", "Comunicação de venda por placa (Renavam)", "Histórico e venda", "placa", 0.10),
    ("renavam_historico_atpve", "Lista de ATPV-e / intenção de venda por placa (Renavam)", "Histórico e venda",
     "placa", 0.15),
    ("renavam_atpve", "Detalhe de uma ATPV-e (extra: numero_atpve=...)", "Histórico e venda", "placa", 0.20),
    # restrições
    ("sng_gravames", "Gravame (SNG) por placa", "Restrições", "placa", 0.15),
    ("sng_gravames_chassi", "Gravame (SNG) por chassi (extra opcional: remarcacao=0|1|2)", "Restrições", "chassi", 0.15),
    ("renajud_senatran", "Restrições Renajud por placa (Senatran)", "Restrições", "placa", 0.10),
    ("renajud_processos", "Processos Renajud do veículo por placa", "Restrições", "placa", 0.15),
    ("renajud_processo", "Detalhe de processo Renajud (extras: codigo_tribunal=, codigo_orgao=, numero_processo=)",
     "Restrições", "placa", 0.15),
    ("ocorrencias_senatran", "Ocorrências de roubo/furto por placa (Senatran)", "Restrições", "placa", 0.10),
    ("renavam_ocorrencia", "Ocorrências por placa (Renavam)", "Restrições", "placa", 0.10),
    ("renavam_ocorrencias_chassi", "Ocorrências por chassi (Renavam)", "Restrições", "chassi", 0.10),
    ("recall_senatran", "Recall por chassi (Senatran)", "Restrições", "chassi", 0.10),
    # multas
    ("multas_senatran", "Multas por placa com CTB (Senatran)", "Multas", "placa", 0.10),
    ("renainf_multas", "Multas Renainf por placa (extras opcionais: uf=, data_inicio=, data_fim=)", "Multas",
     "placa", 0.15),
    ("renainf_infracao", "Detalhe de uma infração (valor = nº do auto; extras: orgao=, cod=)", "Multas", "auto", 0.15),
    ("renainf_multas_condutor", "Multas por CPF/CNPJ do condutor (Renainf)", "Multas", "documento", 0.15),
    # CNH
    ("renach_cnh", "Habilitação (CNH) por CPF (Renach; extra opcional: pgu=)", "CNH", "cpf", 0.10),
    ("renach_prontuario", "Prontuário da CNH por CPF (Renach; extras: renach=, registro=, parte=)", "CNH", "cpf", 0.20),
    ("cnh_senatran", "Condutor/CNH por CPF (Senatran)", "CNH", "cpf", 0.10),
    ("cnh_serpro", "CNH por CPF (Serpro)", "CNH", "cpf", 0.07),
]
POR_CHAVE = {c[0]: c for c in CATALOGO}
PARAM_TXT = {"placa": "Placa", "chassi": "Chassi", "renavam": "Renavam", "motor": "Nº do motor", "cpf": "CPF",
             "documento": "CPF ou CNPJ", "auto": "Nº do auto de infração"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS consultas_restritas (
    id        BIGSERIAL PRIMARY KEY,
    api       TEXT NOT NULL,
    nome      TEXT DEFAULT '',
    valor     TEXT DEFAULT '',
    extra     TEXT DEFAULT '',
    motivo    TEXT DEFAULT '',
    usuario   TEXT DEFAULT '',
    criado    TEXT DEFAULT '',
    status    TEXT DEFAULT 'processando',
    erro      TEXT DEFAULT '',
    custo     TEXT DEFAULT '',
    resultado TEXT DEFAULT '',
    pdf_b64   TEXT DEFAULT '',
    r2_chave  TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS consultas_restritas_valor_idx ON consultas_restritas (valor);
"""


def _limpa_valor(param, v):
    v = _s(v).strip().upper()
    if param in ("cpf", "documento", "renavam"):
        return re.sub(r"\D", "", v)
    return re.sub(r"[^A-Z0-9]", "", v)


def _valida(param, v):
    if param == "placa":
        return bool(re.fullmatch(r"[A-Z]{3}[0-9][A-Z0-9][0-9]{2}", v))
    if param == "chassi":
        return 11 <= len(v) <= 17
    if param == "renavam":
        return 9 <= len(v) <= 11
    if param == "cpf":
        return len(v) == 11
    if param == "documento":
        return len(v) in (11, 14)
    return len(v) >= 3


def _limpa_extra(extra):
    """'numero_atpve=123 & orgao=1' -> 'numero_atpve=123&orgao=1' (só pares nome=valor simples)."""
    pares = []
    for p in re.split(r"[&;\s]+", _s(extra)):
        m = re.fullmatch(r"([a-z_]{2,30})=([A-Za-z0-9/._-]{1,60})", p.strip())
        if m:
            pares.append(f"{m.group(1)}={m.group(2)}")
    return "&".join(pares)


def chamar(api, query, timeout=150):
    token = os.environ.get("FETCHBRASIL_TOKEN", "").strip()
    if not token:
        raise RuntimeError("FETCHBRASIL_TOKEN não configurado no Render")
    url = URL + "?" + urllib.parse.urlencode({"token": token, "api": api, "query": query})
    req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "atpv-sistema"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            corpo = r.read()
    except urllib.error.HTTPError as e:
        corpo = e.read() or b""
        try:
            j = json.loads(corpo.decode("utf-8", "ignore"))
        except Exception:
            raise RuntimeError(f"FetchBrasil respondeu HTTP {e.code}")
        return j
    try:
        return json.loads(corpo.decode("utf-8", "ignore"))
    except Exception:
        raise RuntimeError("A FetchBrasil não devolveu JSON: " + corpo[:150].decode("utf-8", "ignore"))


def _erro_da_resposta(j):
    """Mensagem de erro se a FetchBrasil disse que não deu; vazio se deu certo."""
    if not isinstance(j, dict):
        return "resposta inesperada"
    ac = j.get("api_central") if isinstance(j.get("api_central"), dict) else {}
    if ac and ac.get("success") is False:
        return _s(ac.get("error") or ac.get("message") or "a consulta não deu certo")[:300]
    if j.get("success") is False or _s(j.get("status")).lower() in ("erro", "error", "false"):
        return _s(j.get("error") or j.get("message") or j.get("mensagem") or j.get("msg") or "a consulta não deu certo")[:300]
    if j.get("error") and not ac.get("success"):
        return _s(j.get("error"))[:300]
    return ""


def _achar_pdf(j):
    pilha = [j]
    while pilha:
        o = pilha.pop()
        if isinstance(o, dict):
            for k, v in o.items():
                if isinstance(v, str) and len(v) > 200 and ("pdf" in k.lower() or v.startswith("JVBER")):
                    try:
                        b = base64.b64decode(v.split(",", 1)[-1] if v.startswith("data:") else v)
                        if b[:4] == b"%PDF":
                            return b
                    except Exception:
                        pass
                elif isinstance(v, (dict, list)):
                    pilha.append(v)
        elif isinstance(o, list):
            pilha.extend(o)
    return None


def _sem_pdf(j):
    """Resposta sem os campos de PDF em base64 (para guardar/mostrar)."""
    if isinstance(j, dict):
        return {k: ("(PDF — use o botão Abrir PDF)" if isinstance(v, str) and len(v) > 2000 and
                    ("pdf" in k.lower() or v.startswith("JVBER")) else _sem_pdf(v)) for k, v in j.items()}
    if isinstance(j, list):
        return [_sem_pdf(x) for x in j]
    return j


def registrar(app, db, login_required):
    with db(commit=True) as cur:
        cur.execute(SCHEMA)
    try:
        import armazenamento as ARM
    except Exception:
        ARM = None

    def _sem_acesso():
        return session.get("perfil") == "empresa"

    def _atualiza(id_, **campos):
        sets = ", ".join(f"{k} = %s" for k in campos)
        with db(commit=True) as cur:
            cur.execute(f"UPDATE consultas_restritas SET {sets} WHERE id = %s", list(campos.values()) + [id_])

    def _processar(id_, api, query, preco, valor):
        try:
            j = chamar(api, query)
            erro = _erro_da_resposta(j)
            pdf = _achar_pdf(j)
            if erro and not pdf:
                _atualiza(id_, status="erro", erro=erro, resultado=json.dumps(_sem_pdf(j), ensure_ascii=False)[:200000])
                return
            chave, b64 = "", ""
            if pdf:
                if ARM and ARM.r2_ativo():
                    try:
                        chave = ARM.chave_nova(f"{api}_{valor}_{id_}.pdf", pasta="restritas")
                        ARM.r2_gravar(chave, pdf, "application/pdf")
                    except Exception as e:
                        print("restritas: R2 falhou, guardando no banco:", e)
                        chave = ""
                b64 = "" if chave else base64.b64encode(pdf).decode()
            _atualiza(id_, status="ok", erro="", custo="R$ " + f"{preco:.2f}".replace(".", ","), r2_chave=chave,
                      pdf_b64=b64, resultado=json.dumps(_sem_pdf(j), ensure_ascii=False)[:200000])
        except Exception as e:
            _atualiza(id_, status="erro", erro=str(e)[:400])

    @app.route("/api/restritas/catalogo", methods=["GET"])
    @login_required
    def restritas_catalogo():
        if _sem_acesso():
            return jsonify(ok=False, erro="sem acesso"), 403
        return jsonify(ok=True, configurado=bool(os.environ.get("FETCHBRASIL_TOKEN", "").strip()),
                       itens=[{"api": c[0], "nome": c[1], "grupo": c[2], "param": c[3],
                               "param_txt": PARAM_TXT.get(c[3], c[3]), "preco": c[4]} for c in CATALOGO])

    @app.route("/api/restritas", methods=["POST"])
    @login_required
    def restritas_iniciar():
        if _sem_acesso():
            return jsonify(ok=False, erro="sem acesso"), 403
        b = request.get_json(silent=True) or {}
        c = POR_CHAVE.get(_s(b.get("api")))
        if not c:
            return jsonify(ok=False, erro="Escolha a consulta."), 400
        api, nome, _, param, preco = c
        valor = _limpa_valor(param, b.get("valor"))
        if not _valida(param, valor):
            return jsonify(ok=False, erro=f"{PARAM_TXT.get(param, param)} inválido(a)."), 400
        extra = _limpa_extra(b.get("extra"))
        motivo = re.sub(r"\s+", " ", _s(b.get("motivo")))[:200]
        if len(motivo) < 3:
            return jsonify(ok=False, erro="Informe o motivo (ex.: OS 1234, cliente Fulano)."), 400
        limite = (_agora() - timedelta(minutes=15)).strftime(FMT)
        with db() as cur:
            cur.execute("""SELECT id FROM consultas_restritas WHERE api=%s AND valor=%s AND extra=%s
                           AND status IN ('processando','ok') AND criado >= %s ORDER BY id DESC LIMIT 1""",
                        (api, valor, extra, limite))
            ja = cur.fetchone()
        if ja and not b.get("forcar"):
            return jsonify(ok=True, id=ja["id"], repetida=True)
        with db(commit=True) as cur:
            cur.execute("""INSERT INTO consultas_restritas (api, nome, valor, extra, motivo, usuario, criado, status)
                           VALUES (%s,%s,%s,%s,%s,%s,%s,'processando') RETURNING id""",
                        (api, nome, valor, extra, motivo, session.get("user_nome", ""), _agora().strftime(FMT)))
            id_ = cur.fetchone()["id"]
        query = valor + ("&" + extra if extra else "")
        threading.Thread(target=_processar, args=(id_, api, query, preco, valor), daemon=True).start()
        return jsonify(ok=True, id=id_)

    @app.route("/api/restritas/<int:id_>", methods=["GET"])
    @login_required
    def restritas_status(id_):
        if _sem_acesso():
            return jsonify(ok=False, erro="sem acesso"), 403
        with db() as cur:
            cur.execute("""SELECT id, api, nome, valor, extra, status, erro, custo, resultado,
                           (COALESCE(pdf_b64,'') <> '' OR COALESCE(r2_chave,'') <> '') AS tem_pdf
                           FROM consultas_restritas WHERE id=%s""", (id_,))
            r = cur.fetchone()
        if not r:
            return jsonify(ok=False, erro="não encontrado"), 404
        d = dict(r)
        try:
            d["resultado"] = json.loads(d["resultado"]) if d["resultado"] else None
        except Exception:
            pass
        return jsonify(ok=True, **d)

    @app.route("/api/restritas", methods=["GET"])
    @login_required
    def restritas_lista():
        if _sem_acesso():
            return jsonify(ok=False, erro="sem acesso"), 403
        dia = _s(request.args.get("dia"))[:10]
        mes = _s(request.args.get("mes"))[:7]
        valor = re.sub(r"[^A-Z0-9]", "", _s(request.args.get("valor")).upper())
        admin = session.get("perfil") == "admin"
        func = _s(request.args.get("usuario")) if admin else ""
        cond, par = ["1=1"], []
        if func:
            cond.append("usuario = %s"); par.append(func)
        if not (dia or mes or valor or func):
            dia = _agora().strftime("%Y-%m-%d")
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", dia):
            cond.append("criado LIKE %s"); par.append(dia + "%")
        if re.fullmatch(r"\d{4}-\d{2}", mes):
            cond.append("criado LIKE %s"); par.append(mes + "%")
        if valor:
            cond.append("valor LIKE %s"); par.append("%" + valor + "%")
        with db() as cur:
            cur.execute(f"""SELECT id, api, nome, valor, extra, motivo, usuario, criado, status, erro, custo,
                            (COALESCE(pdf_b64,'') <> '' OR COALESCE(r2_chave,'') <> '') AS tem_pdf
                            FROM consultas_restritas WHERE {' AND '.join(cond)} ORDER BY id DESC LIMIT 500""", par)
            itens = [dict(r) for r in cur.fetchall()]
        total = sum(_valor_brl(i["custo"]) or 0 for i in itens if i["status"] == "ok")
        return jsonify(ok=True, itens=_so_admin(itens, admin, None), total_custo=round(total, 2), admin=admin,
                       por_usuario=_por_usuario(itens, lambda i: i["status"] == "ok") if admin else None)

    @app.route("/restritas/<int:id_>.pdf", methods=["GET"])
    @login_required
    def restritas_pdf(id_):
        if _sem_acesso():
            return Response("Sem acesso.", 403, mimetype="text/plain")
        with db() as cur:
            cur.execute("SELECT api, valor, pdf_b64, r2_chave FROM consultas_restritas WHERE id=%s", (id_,))
            r = cur.fetchone()
        if not r or not (r["pdf_b64"] or r["r2_chave"]):
            return Response("PDF não encontrado.", 404, mimetype="text/plain")
        pdf = ARM.r2_ler(r["r2_chave"]) if r["r2_chave"] else base64.b64decode(r["pdf_b64"])
        nome = re.sub(r"[^A-Za-z0-9_-]", "_", f"{r['api']}_{r['valor']}")
        return Response(pdf, mimetype="application/pdf", headers={"Content-Disposition": f'inline; filename="{nome}.pdf"'})

    @app.route("/restritas/<int:id_>.json", methods=["GET"])
    @login_required
    def restritas_json(id_):
        if _sem_acesso():
            return Response("Sem acesso.", 403, mimetype="text/plain")
        with db() as cur:
            cur.execute("SELECT resultado FROM consultas_restritas WHERE id=%s", (id_,))
            r = cur.fetchone()
        if not r:
            return Response("não encontrado", 404, mimetype="text/plain")
        return Response(r["resultado"] or "{}", mimetype="application/json; charset=utf-8")
