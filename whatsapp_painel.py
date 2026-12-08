# -*- coding: utf-8 -*-
"""Painel do WhatsApp — só para o Diego (admin, usuário 1).

O robô do WhatsApp (claude-whatsapp-diego) avisa em que pé está a conversa de cada cliente:
    POST /api/integracao/whatsapp-evento    cabeçalho X-Api-Key: <ATPV_LINK_API_KEY>
    {"telefone","nome","categoria":"esperando|documentos|orcamento|atendido|resolvido",
     "assunto","ultima_mensagem","resposta_ia","quando": epoch}
Um registro por telefone (sempre o último aviso). A aba mostra 3 colunas:
    🔥 esperando · 📄 documentos · 💤 orçamento parado há mais de 24h
"atendido"/"resolvido" (ou o botão ✔ Resolvido) tira da lista. Esperando e Documentos só saem assim;
só o orçamento parado some sozinho depois de 3 dias sem mensagem nova do cliente.
"""
import hmac
import os
import re
from datetime import datetime, timezone

from flask import jsonify, request, session

SCHEMA = """
CREATE TABLE IF NOT EXISTS whatsapp_conversas (
    telefone        TEXT PRIMARY KEY,
    nome            TEXT DEFAULT '',
    categoria       TEXT DEFAULT '',
    assunto         TEXT DEFAULT '',
    ultima_mensagem TEXT DEFAULT '',
    resposta_ia     TEXT DEFAULT '',
    quando          TIMESTAMPTZ,
    recebido        TIMESTAMPTZ DEFAULT NOW(),
    fechado_em      TIMESTAMPTZ,
    fechado_por     TEXT DEFAULT '',
    avisos          INTEGER DEFAULT 0
);
"""

CATEGORIAS = ("esperando", "documentos", "orcamento", "atendido", "resolvido")
FECHA = ("atendido", "resolvido")
DIAS_SOME = 3
HORAS_ORCAMENTO = 24


def _dono():
    """Só o Diego: perfil admin e usuário da lista WHATSAPP_PAINEL_USERS (padrão: 1)."""
    ok = [u.strip() for u in (os.environ.get("WHATSAPP_PAINEL_USERS") or "1").split(",") if u.strip()]
    return session.get("perfil") == "admin" and str(session.get("user_id") or "") in ok


def registrar(app, db, login_required):
    with db(commit=True) as cur:
        cur.execute(SCHEMA)

    # ── recebe o aviso do robô ──
    @app.route("/api/integracao/whatsapp-evento", methods=["POST"])
    def wa_evento():
        chave = (os.environ.get("ATPV_LINK_API_KEY") or "").strip()
        if not chave:
            return jsonify(ok=False, erro="integração desligada: falta ATPV_LINK_API_KEY"), 503
        if not hmac.compare_digest((request.headers.get("X-Api-Key") or "").strip(), chave):
            return jsonify(ok=False, erro="chave inválida"), 401
        d = request.get_json(silent=True) or {}
        tel = re.sub(r"\D", "", str(d.get("telefone") or ""))[-15:]
        if len(tel) < 10:
            return jsonify(ok=False, erro="telefone inválido"), 400
        cat = str(d.get("categoria") or "").strip().lower()
        if cat not in CATEGORIAS:
            return jsonify(ok=False, erro="categoria inválida (use: %s)" % ", ".join(CATEGORIAS)), 400
        try:
            q = float(d.get("quando") or 0)
            if q > 1e12:          # veio em milissegundos
                q = q / 1000.0
            quando = datetime.fromtimestamp(q, tz=timezone.utc) if q > 0 else datetime.now(timezone.utc)
        except Exception:
            quando = datetime.now(timezone.utc)
        if quando > datetime.now(timezone.utc):
            quando = datetime.now(timezone.utc)
        txt = lambda k, n: str(d.get(k) or "").strip()[:n]
        fecha = cat in FECHA
        with db(commit=True) as cur:
            cur.execute("""INSERT INTO whatsapp_conversas
                             (telefone, nome, categoria, assunto, ultima_mensagem, resposta_ia, quando, recebido, fechado_em, fechado_por, avisos)
                           VALUES (%s,%s,%s,%s,%s,%s,%s,NOW(),%s,%s,1)
                           ON CONFLICT (telefone) DO UPDATE SET
                             nome = CASE WHEN EXCLUDED.nome <> '' THEN EXCLUDED.nome ELSE whatsapp_conversas.nome END,
                             categoria = EXCLUDED.categoria, assunto = EXCLUDED.assunto,
                             ultima_mensagem = EXCLUDED.ultima_mensagem, resposta_ia = EXCLUDED.resposta_ia,
                             quando = EXCLUDED.quando, recebido = NOW(),
                             fechado_em = EXCLUDED.fechado_em, fechado_por = EXCLUDED.fechado_por,
                             avisos = whatsapp_conversas.avisos + 1""",
                        (tel, txt("nome", 120), cat, txt("assunto", 300), txt("ultima_mensagem", 2000), txt("resposta_ia", 2000),
                         quando, datetime.now(timezone.utc) if fecha else None, "robô" if fecha else ""))
        return jsonify(ok=True, telefone=tel, categoria=cat)

    def _listas(cur):
        cur.execute("""SELECT telefone, nome, categoria, assunto, ultima_mensagem, resposta_ia,
                              COALESCE(quando, recebido) AS momento,
                              EXTRACT(EPOCH FROM (NOW() - COALESCE(quando, recebido)))::BIGINT AS segundos
                         FROM whatsapp_conversas
                        WHERE fechado_em IS NULL
                          AND categoria IN ('esperando','documentos','orcamento')
                          AND (categoria <> 'orcamento' OR COALESCE(quando, recebido) > NOW() - INTERVAL '%s days')
                        ORDER BY COALESCE(quando, recebido) ASC""" % DIAS_SOME)
        out = {"esperando": [], "documentos": [], "orcamento": []}
        for r in cur.fetchall():
            r = dict(r)
            if r["categoria"] == "orcamento" and (r["segundos"] or 0) < HORAS_ORCAMENTO * 3600:
                continue
            r["momento"] = r["momento"].isoformat() if r.get("momento") else None
            out[r["categoria"]].append(r)
        return out

    @app.route("/api/whatsapp/painel")
    @login_required
    def wa_painel():
        if not _dono():
            return jsonify(erro="Sem permissão"), 403
        with db() as cur:
            l = _listas(cur)
        return jsonify(ok=True, total=sum(len(v) for v in l.values()), **l)

    @app.route("/api/whatsapp/resumo")
    @login_required
    def wa_resumo():
        if not _dono():
            return jsonify(erro="Sem permissão"), 403
        with db() as cur:
            l = _listas(cur)
        return jsonify(ok=True, total=sum(len(v) for v in l.values()),
                       esperando=len(l["esperando"]), documentos=len(l["documentos"]), orcamento=len(l["orcamento"]))

    @app.route("/api/whatsapp/<tel>/resolvido", methods=["POST"])
    @login_required
    def wa_resolvido(tel):
        if not _dono():
            return jsonify(erro="Sem permissão"), 403
        tel = re.sub(r"\D", "", tel or "")
        with db(commit=True) as cur:
            cur.execute("UPDATE whatsapp_conversas SET fechado_em = NOW(), fechado_por = %s WHERE telefone = %s AND fechado_em IS NULL",
                        (session.get("user_nome") or "", tel))
            n = cur.rowcount
        return jsonify(ok=bool(n))
