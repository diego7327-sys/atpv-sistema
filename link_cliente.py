"""
link_cliente.py - link para o CLIENTE preencher a procuração ATPV-e

  Passo 1: o escritório (ou a loja) digita a placa → o sistema puxa o veículo (API Full)
           e gera um link único que vale 48 horas.
  (passos seguintes: página do cliente, envio, conferência)

  POST /api/link-cliente          cria o link  {placa, modelo?, chassi?, ano?}
  GET  /api/link-cliente/placa/X  puxa marca/modelo, chassi e ano pela placa
  GET  /api/link-cliente          links recentes (do escritório ou só os da loja)

  Passo 2 — página do cliente (sem login; só enxerga AQUELE link):
  GET  /preencher/<token>                 página para o celular
  GET  /api/publico/preencher/<token>     só os dados do veículo daquele link (ou "expirado")
  GET  /api/publico/preencher/<token>/cpf/<cpf>   nome pelo CPF (até 4 consultas por link)

Nada do que já existe é alterado: só a tabela nova atpv_links.
"""
import re
import secrets
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from flask import jsonify, request, session, render_template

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
"""
LIMITE_CPF = 4   # consultas pagas de CPF por link (a página é pública)


def _placa(p):
    return re.sub(r"[^A-Z0-9]", "", str(p or "").upper())


def _ano(d):
    f, m = (d.get("ano_fab") or "").strip(), (d.get("ano_mod") or "").strip()
    return f + "/" + m if f and m else (f or m)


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
                "por": r["user_nome"], "atendimento_id": r.get("atendimento_id")}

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
        placa = _placa(d.get("placa"))
        if not re.fullmatch(r"[A-Z]{3}[0-9][A-Z0-9][0-9]{2}", placa):
            return jsonify(erro="Placa inválida."), 400
        modelo = (d.get("modelo") or "").strip().upper()[:120]
        chassi = _placa(d.get("chassi"))[:30]
        ano = (d.get("ano") or "").strip()[:20]
        if not (modelo and chassi and ano):
            return jsonify(erro="Faltam dados do veículo (marca/modelo, chassi e ano)."), 400
        token = secrets.token_urlsafe(24)
        expira = datetime.now(timezone.utc) + timedelta(hours=VALIDADE_HORAS)
        with db(commit=True) as cur:
            cur.execute("""INSERT INTO atpv_links (token, placa, modelo, chassi, ano, user_id, user_nome, perfil, empresa_id, expira)
                           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *""",
                        (token, placa, modelo, chassi, ano, str(session.get("user_id") or ""), session.get("user_nome") or "",
                         session.get("perfil") or "", session.get("empresa_id"), expira))
            r = cur.fetchone()
        return jsonify(ok=True, **_saida(r, request.host_url))

    @app.route("/api/link-cliente", methods=["GET"])
    @login_required
    def link_cli_lista():
        with db() as cur:
            if session.get("perfil") == "empresa":
                cur.execute("SELECT * FROM atpv_links WHERE empresa_id = %s ORDER BY id DESC LIMIT 50",
                            (session.get("empresa_id"),))
            else:
                cur.execute("SELECT * FROM atpv_links ORDER BY id DESC LIMIT 50")
            itens = [_saida(r, request.host_url) for r in cur.fetchall()]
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
        return jsonify(expirado=False, veiculo={"placa": r["placa"], "modelo": r["modelo"], "chassi": r["chassi"], "ano": r["ano"]},
                       expira=r["expira"].astimezone(BR).strftime("%d/%m/%Y %H:%M"))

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
