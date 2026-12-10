"""
link_cliente.py - link para o CLIENTE preencher a procuração ATPV-e

  Passo 1: o escritório (ou a loja) digita a placa → o sistema puxa o veículo (API Full)
           e gera um link único que vale 48 horas.
  (passos seguintes: página do cliente, envio, conferência)

  POST /api/link-cliente          cria o link (sem nada: o cliente digita a placa)
  GET  /api/link-cliente/placa/X  puxa marca/modelo, chassi e ano pela placa
  GET  /api/link-cliente          links recentes (do escritório ou só os da loja)

  Passo 2 — página do cliente (sem login; só enxerga AQUELE link):
  GET  /preencher/<token>                 página para o celular
  GET  /api/publico/preencher/<token>     só os dados do veículo daquele link (ou "expirado")
  GET  /api/publico/preencher/<token>/cpf/<cpf>   nome pelo CPF (até 4 consultas por link)
  POST /api/publico/preencher/<token>             envio → histórico "aguardando conferência"
  POST /api/publico/preencher/<token>/assinar     logo após o envio: link de assinatura do vendedor (ZapSign)

Nada do que já existe é alterado: só a tabela nova atpv_links.
"""
import hmac
import os
import re
import secrets
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from flask import jsonify, request, session, render_template
from psycopg2.extras import Json

VALIDADE_HORAS = 48
BR = ZoneInfo("America/Sao_Paulo")

SCHEMA = """
CREATE TABLE IF NOT EXISTS atpv_links (
    id             BIGSERIAL PRIMARY KEY,
    token          TEXT UNIQUE NOT NULL,
    placa          TEXT DEFAULT '',
    modelo         TEXT DEFAULT '',
    chassi         TEXT DEFAULT '',
    ano            TEXT DEFAULT '',
    user_id        TEXT DEFAULT '',
    user_nome      TEXT DEFAULT '',
    perfil         TEXT DEFAULT '',
    empresa_id     TEXT,
    criado         TIMESTAMPTZ DEFAULT NOW(),
    expira         TIMESTAMPTZ NOT NULL,
    usado_em       TIMESTAMPTZ,
    atendimento_id BIGINT,
    cancelado      BOOLEAN DEFAULT FALSE
);
CREATE INDEX IF NOT EXISTS atpv_links_criado_idx ON atpv_links (criado DESC);
ALTER TABLE atpv_links ADD COLUMN IF NOT EXISTS consultas_cpf INTEGER DEFAULT 0;
ALTER TABLE atpv_links ADD COLUMN IF NOT EXISTS consultas_placa INTEGER DEFAULT 0;
ALTER TABLE atpv_links ADD COLUMN IF NOT EXISTS cliente_tel TEXT DEFAULT '';
CREATE TABLE IF NOT EXISTS atpv_correcoes (
    id             BIGSERIAL PRIMARY KEY,
    atendimento_id BIGINT NOT NULL,
    quando         TIMESTAMPTZ DEFAULT NOW(),
    user_nome      TEXT DEFAULT '',
    campo          TEXT DEFAULT '',
    antes          TEXT DEFAULT '',
    depois         TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS atpv_correcoes_at_idx ON atpv_correcoes (atendimento_id);
"""
LIMITE_CPF = 4   # consultas pagas de CPF por link (a página é pública)
LIMITE_PLACA = 3  # consultas pagas de placa por link


def _placa(p):
    return re.sub(r"[^A-Z0-9]", "", str(p or "").upper())


def _ano(d):
    f, m = (d.get("ano_fab") or "").strip(), (d.get("ano_mod") or "").strip()
    return f + "/" + m if f and m else (f or m)


def _base():
    """Endereço do site (https no Render, que fica atrás de um proxy)."""
    b = request.host_url
    if (request.headers.get("X-Forwarded-Proto") or "").lower() == "https" and b.startswith("http://"):
        b = "https://" + b[7:]
    return b


def registrar(app, db, login_required):
    with db(commit=True) as cur:
        cur.execute(SCHEMA)

    def _situacao(r):
        if r.get("cancelado"):
            return "cancelado"
        if r.get("usado_em"):
            return "preenchido"
        if r["expira"] < datetime.now(timezone.utc):
            return "vencido"
        return "aguardando"

    def _saida(r, base):
        return {"id": r["id"], "placa": r["placa"], "modelo": r["modelo"], "chassi": r["chassi"], "ano": r["ano"],
                "link": base + "preencher/" + r["token"], "situacao": _situacao(r),
                "criado": r["criado"].astimezone(BR).strftime("%d/%m/%Y %H:%M"),
                "expira": r["expira"].astimezone(BR).strftime("%d/%m/%Y %H:%M"),
                "por": r["user_nome"], "atendimento_id": r.get("atendimento_id"), "telefone": r.get("cliente_tel") or ""}

    @app.route("/api/link-cliente/placa/<placa>", methods=["GET"])
    @login_required
    def link_cli_placa(placa):
        f = app.config.get("AUTO_PLACA")
        if not f:
            return jsonify(ok=False, erro="consulta de placa indisponível — digite os dados"), 200
        dados, erro = f(placa)
        if erro:
            return jsonify(ok=False, erro=erro), 200
        return jsonify(ok=True, dados={"modelo": dados.get("modelo", ""), "chassi": dados.get("chassi", ""),
                                       "ano": _ano(dados)})

    @app.route("/api/link-cliente", methods=["POST"])
    @login_required
    def link_cli_criar():
        d = request.get_json() or {}
        # o escritório só gera o link: quem digita a placa (e o resto) é o cliente
        placa = _placa(d.get("placa"))
        if placa and not re.fullmatch(r"[A-Z]{3}[0-9][A-Z0-9][0-9]{2}", placa):
            return jsonify(erro="Placa inválida."), 400
        modelo = (d.get("modelo") or "").strip().upper()[:120]
        chassi = _placa(d.get("chassi"))[:30]
        ano = (d.get("ano") or "").strip()[:20]
        token = secrets.token_urlsafe(24)
        expira = datetime.now(timezone.utc) + timedelta(hours=VALIDADE_HORAS)
        with db(commit=True) as cur:
            cur.execute("""INSERT INTO atpv_links (token, placa, modelo, chassi, ano, user_id, user_nome, perfil, empresa_id, expira)
                           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *""",
                        (token, placa, modelo, chassi, ano, str(session.get("user_id") or ""), session.get("user_nome") or "",
                         session.get("perfil") or "", session.get("empresa_id"), expira))
            r = cur.fetchone()
        return jsonify(ok=True, **_saida(r, _base()))

    @app.route("/api/link-cliente", methods=["GET"])
    @login_required
    def link_cli_lista():
        with db() as cur:
            if session.get("perfil") == "empresa":
                cur.execute("SELECT * FROM atpv_links WHERE empresa_id = %s ORDER BY id DESC LIMIT 50",
                            (session.get("empresa_id"),))
            else:
                cur.execute("SELECT * FROM atpv_links ORDER BY id DESC LIMIT 50")
            itens = [_saida(r, _base()) for r in cur.fetchall()]
        return jsonify(itens=itens)

    # ── PASSO 2: página do cliente (pública, só aquele link) ──────────────────
    def _link_ok(token):
        if not token or len(token) > 64:
            return None
        with db() as cur:
            cur.execute("SELECT * FROM atpv_links WHERE token = %s", (token,))
            r = cur.fetchone()
        if not r or _situacao(r) != "aguardando":
            return None
        return r

    @app.route("/preencher/<token>", methods=["GET"])
    def link_cli_pagina(token):
        return render_template("preencher.html", token=token)

    @app.route("/api/publico/preencher/<token>", methods=["GET"])
    def link_cli_publico(token):
        r = _link_ok(token)
        if not r:
            return jsonify(expirado=True)
        return jsonify(expirado=False, veiculo={"placa": r["placa"], "modelo": r["modelo"], "chassi": r["chassi"], "ano": r["ano"]}
                       if r["placa"] else None,
                       expira=r["expira"].astimezone(BR).strftime("%d/%m/%Y %H:%M"))

    @app.route("/api/publico/preencher/<token>/placa/<placa>", methods=["GET"])
    def link_cli_publico_placa(token, placa):
        """Placa digitada pelo cliente → marca/modelo, chassi e ano (consulta paga, no máximo LIMITE_PLACA por link)."""
        r = _link_ok(token)
        if not r:
            return jsonify(ok=False, erro="expirado")
        placa = _placa(placa)
        f = app.config.get("AUTO_PLACA")
        if not re.fullmatch(r"[A-Z]{3}[0-9][A-Z0-9][0-9]{2}", placa) or not f:
            return jsonify(ok=False)
        with db(commit=True) as cur:
            cur.execute("""UPDATE atpv_links SET consultas_placa = COALESCE(consultas_placa,0) + 1
                           WHERE id = %s AND COALESCE(consultas_placa,0) < %s RETURNING id""", (r["id"], LIMITE_PLACA))
            if not cur.fetchone():
                return jsonify(ok=False, erro="limite")
        dados, erro = f(placa)
        if erro or not dados or not dados.get("modelo"):
            return jsonify(ok=False)
        return jsonify(ok=True, modelo=dados.get("modelo", ""), chassi=dados.get("chassi", ""), ano=_ano(dados))

    @app.route("/api/publico/preencher/<token>/cpf/<cpf>", methods=["GET"])
    def link_cli_publico_cpf(token, cpf):
        """CPF digitado pelo cliente → nome e nascimento (consulta paga, no máximo LIMITE_CPF por link)."""
        r = _link_ok(token)
        if not r:
            return jsonify(ok=False, erro="expirado")
        cpf = re.sub(r"\D", "", cpf or "")
        f = app.config.get("AUTO_CPF")
        if len(cpf) != 11 or not f:
            return jsonify(ok=False)
        with db(commit=True) as cur:
            cur.execute("""UPDATE atpv_links SET consultas_cpf = COALESCE(consultas_cpf,0) + 1
                           WHERE id = %s AND COALESCE(consultas_cpf,0) < %s RETURNING consultas_cpf""", (r["id"], LIMITE_CPF))
            if not cur.fetchone():
                return jsonify(ok=False, erro="limite")
        dados, erro = f(cpf)
        if erro or not dados:
            return jsonify(ok=False)
        return jsonify(ok=True, nome=dados.get("nome", ""), nasc=dados.get("nasc", ""))

    # ── PASSO 3: o cliente envia → histórico do ATPV "aguardando conferência" (sem OS) ──
    def _dig(s):
        return re.sub(r"\D", "", str(s or ""))

    def _cpf_ok(c):
        if len(c) != 11 or c == c[0] * 11:
            return False
        for t in (9, 10):
            s = sum(int(c[i]) * (t + 1 - i) for i in range(t))
            if (s * 10 % 11) % 10 != int(c[t]):
                return False
        return True

    def _cnpj_ok(c):
        if len(c) != 14 or c == c[0] * 14:
            return False
        def dv(n):
            pesos = list(range(n - 7, 1, -1)) + list(range(9, 1, -1))
            pesos = pesos[-n:]
            s = sum(int(c[i]) * pesos[i] for i in range(n))
            r = s % 11
            return 0 if r < 2 else 11 - r
        return dv(12) == int(c[12]) and dv(13) == int(c[13])

    def _doc_ok(v):
        d = _dig(v)
        return _cpf_ok(d) if len(d) == 11 else _cnpj_ok(d) if len(d) == 14 else False

    def _fmt_doc(v):
        d = _dig(v)
        if len(d) == 11:
            return "%s.%s.%s-%s" % (d[:3], d[3:6], d[6:9], d[9:])
        return "%s.%s.%s/%s-%s" % (d[:2], d[2:5], d[5:8], d[8:12], d[12:])

    def _up(v, n=150):
        return re.sub(r"\s+", " ", str(v or "")).strip().upper()[:n]

    def _end(p):
        rua, num, comp = _up(p.get("rua")), _up(p.get("num"), 20), _up(p.get("compl"), 80)
        return ", ".join(x for x in (rua, ("Nº " + num) if num else "", comp) if x)

    @app.route("/api/publico/preencher/<token>", methods=["POST"])
    def link_cli_publico_enviar(token):
        d = request.get_json() or {}
        v, c = d.get("vendedor") or {}, d.get("comprador") or {}
        faltam = []
        for rot, p, campos in (("vendedor", v, ("nome", "cpf", "cep", "rua", "bairro", "cidade", "cel")),
                               ("comprador", c, ("nome", "cpf", "cep", "rua", "bairro", "cidade", "valor"))):
            for k in campos:
                if not str(p.get(k) or "").strip():
                    faltam.append(rot + ": " + k)
        if faltam:
            return jsonify(ok=False, erro="Preencha todos os campos obrigatórios."), 400
        if not _doc_ok(v.get("cpf")) or not _doc_ok(c.get("cpf")):
            return jsonify(ok=False, erro="CPF/CNPJ inválido."), 400
        if not d.get("aceite"):
            return jsonify(ok=False, erro="Marque a declaração para enviar."), 400
        email_pad = "NAOINFORMADO@HOTMAIL.COM"
        ip = (request.headers.get("X-Forwarded-For") or request.remote_addr or "").split(",")[0].strip()[:60]
        with db(commit=True) as cur:
            cur.execute("SELECT * FROM atpv_links WHERE token = %s FOR UPDATE", (token,))
            lk = cur.fetchone()
            if not lk or _situacao(lk) != "aguardando":
                return jsonify(ok=False, expirado=True, erro="Link expirado, peça um novo ao escritório."), 410
            if not lk["placa"]:     # o cliente digitou a placa
                ve = d.get("veiculo") or {}
                vp = _placa(ve.get("placa"))
                vm, vc, va = _up(ve.get("modelo"), 120), _placa(ve.get("chassi"))[:30], _up(ve.get("ano"), 20)
                if not re.fullmatch(r"[A-Z]{3}[0-9][A-Z0-9][0-9]{2}", vp) or not (vm and vc and va):
                    return jsonify(ok=False, erro="Preencha a placa e os dados do veículo."), 400
                cur.execute("UPDATE atpv_links SET placa=%s, modelo=%s, chassi=%s, ano=%s WHERE id=%s", (vp, vm, vc, va, lk["id"]))
                lk = dict(lk, placa=vp, modelo=vm, chassi=vc, ano=va)
            snap = {
                "v_nome": _up(v.get("nome")), "v_cpf": _fmt_doc(v.get("cpf")), "v_rg": _up(v.get("rg"), 30),
                "v_rg_org": _up(v.get("rg_org"), 20), "v_ecivil": str(v.get("ecivil") or "")[:30],
                "v_nasc": str(v.get("nasc") or "")[:10], "v_end": _end(v), "v_bairro": _up(v.get("bairro"), 80),
                "v_cidade": _up(v.get("cidade"), 80), "v_cep": _up(v.get("cep"), 10), "v_cel": _up(v.get("cel"), 20),
                "v_email": (str(v.get("email") or "").strip().lower()[:120] or email_pad),
                "c_nome": _up(c.get("nome")), "c_cpf": _fmt_doc(c.get("cpf")), "c_rg": _up(c.get("rg"), 30),
                "c_nasc": str(c.get("nasc") or "")[:10], "c_valor": _up(c.get("valor"), 30), "c_end": _end(c),
                "c_bairro": _up(c.get("bairro"), 80), "c_cidade": _up(c.get("cidade"), 80), "c_cep": _up(c.get("cep"), 10),
                "c_email": (str(c.get("email") or "").strip().lower()[:120] or email_pad),
                "ve_placa": lk["placa"], "ve_modelo": lk["modelo"], "ve_chassi": lk["chassi"], "ve_ano": lk["ano"],
                "_quem_assina": "dono",
                "_link": {"id": lk["id"], "gerado_por": lk["user_nome"], "telefone": lk.get("cliente_tel") or "", "aceite": True, "ip": ip,
                          "enviado": datetime.now(BR).strftime("%d/%m/%Y %H:%M")},
            }
            ct_nome = ct_cpf = ct_tipo = ""
            if lk.get("empresa_id"):      # loja: contratante = a própria loja (igual ao ATPV dela)
                cur.execute("SELECT nome, cnpj FROM empresas WHERE id::text = %s", (str(lk["empresa_id"]),))
                e = cur.fetchone()
                if e:
                    ct_nome, ct_cpf, ct_tipo = e["nome"], e["cnpj"] or "", "empresa"
                    snap.update(ct_nome=ct_nome, ct_cpf=ct_cpf, ct_tipo="empresa")
            cur.execute("""INSERT INTO atendimentos
                (data, nome, placa, modelo, vendedor_nome, chassi, contratante_nome, contratante_cpf, contratante_tipo,
                 status_pgto, obs, user_id, user_nome, perfil, empresa_id, snap, origem, conferencia)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,'pendente',%s,%s,%s,%s,%s,%s,'link_cliente','aguardando') RETURNING id""",
                (datetime.now(BR).strftime("%d/%m/%Y %H:%M"), snap["v_nome"], lk["placa"], lk["modelo"], snap["v_nome"],
                 lk["chassi"], ct_nome, ct_cpf, ct_tipo,
                 "Preenchido pelo cliente pelo link (gerado por %s%s)" % (lk["user_nome"] or "—",
                                                                         (" · tel. " + lk["cliente_tel"]) if lk.get("cliente_tel") else ""),
                 lk["user_id"], "Cliente (link)", lk["perfil"], lk.get("empresa_id"), Json(snap)))
            aid = cur.fetchone()["id"]
            cur.execute("UPDATE atpv_links SET usado_em = NOW(), atendimento_id = %s WHERE id = %s", (aid, lk["id"]))
            cfg = _cfg_procuracao(cur)
        # devolve o que a página precisa para montar a procuração (mesmo modelo) e mandar para assinatura
        return jsonify(ok=True, snap={k: v for k, v in snap.items() if not k.startswith("_")}, cfg=cfg)

    def _cfg_procuracao(cur):
        """Só os dados do escritório que saem impressos na procuração (nome, código, endereço, assinatura)."""
        cfg = {"nome": "DIEGO DESPACHANTE", "cod": "2670", "end": "AVENIDA BRASIL N.464 VILA JUSSARA ANAPOLIS-GO",
               "cep": "75123-115", "cidade": "ANÁPOLIS/GO", "cnpj": "", "assinatura": ""}
        cur.execute("SELECT chave, valor FROM config WHERE chave IN ('nome','cod','end','cep','cidade','cnpj','assinatura')")
        for r in cur.fetchall():
            if r["valor"]:
                cfg[r["chave"]] = r["valor"]
        return cfg

    @app.route("/api/publico/preencher/<token>/assinar", methods=["POST"])
    def link_cli_publico_assinar(token):
        """Logo depois do envio: cria o documento na ZapSign (assinante = vendedor) e devolve o link para assinar."""
        d = request.get_json() or {}
        with db() as cur:
            cur.execute("SELECT * FROM atpv_links WHERE token = %s", (token,))
            lk = cur.fetchone()
            if not lk or lk.get("cancelado") or not lk.get("usado_em") or not lk.get("atendimento_id") \
                    or lk["expira"] < datetime.now(timezone.utc):
                return jsonify(erro="Link expirado."), 410
            cur.execute("SELECT snap, assinatura_url FROM atendimentos WHERE id = %s", (lk["atendimento_id"],))
            at = cur.fetchone()
        if not at:
            return jsonify(erro="Não encontrado."), 404
        if at.get("assinatura_url"):            # já criado: devolve o mesmo link (não gasta outro documento)
            return jsonify(ok=True, sign_url=at["assinatura_url"], signer_nome=(at["snap"] or {}).get("v_nome", ""))
        sn = at["snap"] or {}
        email = (sn.get("v_email") or "").strip()
        if email.upper() == "NAOINFORMADO@HOTMAIL.COM":
            email = ""
        criar = app.config.get("ASSIN_CRIAR")
        if not criar:
            return jsonify(erro="Assinatura indisponível."), 503
        return criar({"pdf_base64": d.get("pdf_base64") or "", "posicao_assinatura": d.get("posicao_assinatura") or {},
                      "nome": sn.get("v_nome", ""), "email": email, "telefone": sn.get("v_cel", ""), "cpf": sn.get("v_cpf", ""),
                      "nivel": "selfie", "atendimento_id": lk["atendimento_id"],
                      "titulo": "Procuração ATPV-e — " + (sn.get("ve_placa") or "")})

    # ── PASSO 4: conferência do escritório ──────────────────────────────────────
    ROTULOS = {
        "v_nome": "Vendedor — nome", "v_cpf": "Vendedor — CPF/CNPJ", "v_rg": "Vendedor — RG", "v_rg_org": "Vendedor — órgão exp.",
        "v_ecivil": "Vendedor — estado civil", "v_nasc": "Vendedor — nascimento", "v_end": "Vendedor — endereço",
        "v_bairro": "Vendedor — bairro", "v_cidade": "Vendedor — cidade", "v_cep": "Vendedor — CEP", "v_cel": "Vendedor — celular",
        "v_email": "Vendedor — e-mail",
        "p_nome": "Procurador — nome", "p_cpf": "Procurador — CPF", "p_rg": "Procurador — RG", "p_rg_org": "Procurador — órgão exp.",
        "p_nasc": "Procurador — nascimento", "p_cel": "Procurador — celular", "p_email": "Procurador — e-mail",
        "ve_placa": "Veículo — placa", "ve_modelo": "Veículo — marca/modelo", "ve_chassi": "Veículo — chassi", "ve_ano": "Veículo — ano",
        "c_nome": "Comprador — nome", "c_cpf": "Comprador — CPF/CNPJ", "c_rg": "Comprador — RG", "c_nasc": "Comprador — nascimento",
        "c_valor": "Comprador — valor da venda", "c_end": "Comprador — endereço", "c_bairro": "Comprador — bairro",
        "c_cidade": "Comprador — cidade", "c_cep": "Comprador — CEP", "c_email": "Comprador — e-mail",
    }

    def registrar_correcoes(cur, aid, antigo, novo):
        quem = session.get("user_nome") or "—"
        for k, rot in ROTULOS.items():
            a, b = str(antigo.get(k) or "").strip(), str(novo.get(k) or "").strip()
            if a != b:
                cur.execute("INSERT INTO atpv_correcoes (atendimento_id, user_nome, campo, antes, depois) VALUES (%s,%s,%s,%s,%s)",
                            (aid, quem, rot, a[:300], b[:300]))

    def lista_correcoes(cur, aid):
        cur.execute("SELECT * FROM atpv_correcoes WHERE atendimento_id = %s ORDER BY id", (aid,))
        return [{"quando": r["quando"].astimezone(BR).strftime("%d/%m/%Y %H:%M"), "quem": r["user_nome"],
                 "campo": r["campo"], "antes": r["antes"], "depois": r["depois"]} for r in cur.fetchall()]

    app.config["ATPV_CORRECOES"] = registrar_correcoes
    app.config["ATPV_CORRECOES_LISTA"] = lista_correcoes

    @app.route("/api/link-cliente/pendentes", methods=["GET"])
    @login_required
    def link_cli_pendentes():
        """Preenchidos pelo cliente que ainda não foram conferidos (a loja só vê os dela)."""
        cond, par = "", []
        if session.get("perfil") == "empresa":
            cond, par = " AND empresa_id = %s", [session.get("empresa_id")]
        with db() as cur:
            cur.execute("SELECT id, nome, placa, modelo, data FROM atendimentos WHERE conferencia = 'aguardando'" + cond +
                        " ORDER BY id DESC LIMIT 30", par)
            itens = [dict(r) for r in cur.fetchall()]
        return jsonify(itens=itens)

    # ── INTEGRAÇÃO: a IA do WhatsApp do escritório (claude-whatsapp-diego) gera o link sozinha ──
    #   POST /api/integracao/link-cliente   cabeçalho X-Api-Key: <ATPV_LINK_API_KEY>
    #   corpo {"placa": "ABC1D23", "telefone": "62999998888"}
    @app.route("/api/integracao/link-cliente", methods=["POST"])
    def link_cli_integracao():
        chave = (os.environ.get("ATPV_LINK_API_KEY") or "").strip()
        if not chave:
            return jsonify(ok=False, erro="integração desligada: falta a variável ATPV_LINK_API_KEY no Render do ATPV Sistema"), 503
        if not hmac.compare_digest((request.headers.get("X-Api-Key") or "").strip(), chave):
            return jsonify(ok=False, erro="chave inválida"), 401
        d = request.get_json(silent=True) or {}
        placa = _placa(d.get("placa"))
        tel = re.sub(r"\D", "", str(d.get("telefone") or ""))[-13:]
        if not re.fullmatch(r"[A-Z]{3}[0-9][A-Z0-9][0-9]{2}", placa):
            return jsonify(ok=False, erro="placa inválida", placa=placa), 400
        f = app.config.get("AUTO_PLACA")
        if not f:
            return jsonify(ok=False, erro="consulta de placa indisponível"), 503
        dados, erro = f(placa)
        if erro or not dados or not dados.get("modelo"):
            return jsonify(ok=False, erro="placa não encontrada", placa=placa), 404
        # Bloqueia só pela UF de REGISTRO ATUAL do veículo, e só quando a consulta traz essa UF com certeza.
        # A UF da placa (emplacamento/origem) não conta: carro transferido para GO mantém a placa de fora
        # (ex.: OLH5I46, placa TO com CRLV do DETRAN-GO). Sem UF de registro -> gera o link normalmente.
        uf = (dados.get("uf") or "").upper()
        if uf and uf != "GO":
            return jsonify(ok=False, erro="veículo registrado em outro estado", placa=placa, uf=uf), 422
        token = secrets.token_urlsafe(24)
        expira = datetime.now(timezone.utc) + timedelta(hours=VALIDADE_HORAS)
        with db(commit=True) as cur:
            cur.execute("""INSERT INTO atpv_links (token, placa, modelo, chassi, ano, user_id, user_nome, perfil, empresa_id, expira, cliente_tel)
                           VALUES (%s,%s,%s,%s,%s,'','IA do WhatsApp','ia_whatsapp',NULL,%s,%s) RETURNING *""",
                        (token, placa, (dados.get("modelo") or "").upper()[:120], _placa(dados.get("chassi"))[:30],
                         _ano(dados)[:20], expira, tel))
            r = cur.fetchone()
        return jsonify(ok=True, link=_base() + "preencher/" + token, placa=r["placa"], modelo=r["modelo"],
                       ano=r["ano"], expira=r["expira"].astimezone(BR).strftime("%d/%m/%Y %H:%M"), validade_horas=VALIDADE_HORAS)
