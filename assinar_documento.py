"""
assinar_documento.py - aba "✍ Assinar documento pronto".

Pedido do Diego (08/12/2026): qualquer procuração ou requerimento que já está pronto
(PDF feito fora do sistema) — colocar o arquivo, informar quem assina e o CELULAR
(obrigatório) e apertar para gerar o link de assinatura da ZapSign, igual ao do ATPV.

Usa o mesmo envio da ZapSign do ATPV (app.config['ASSIN_CRIAR']) e grava cada envio
na tabela assin_documentos para acompanhar a situação (aguardando / assinado).

Rotas (só escritório — loja/concessionária não entra):
  GET  /api/assinar-doc               -> lista (de/ate AAAA-MM-DD, q, status)
  POST /api/assinar-doc               -> {pdf_base64, arquivo, titulo, nome, telefone, cpf, email, nivel}
  POST /api/assinar-doc/<id>/atualizar -> consulta a ZapSign e grava a situação
"""
import re
from datetime import datetime

from flask import jsonify, request, session

SCHEMA = """
CREATE TABLE IF NOT EXISTS assin_documentos (
    id            BIGSERIAL PRIMARY KEY,
    criado        TIMESTAMPTZ DEFAULT NOW(),
    criado_por    TEXT DEFAULT '',
    titulo        TEXT DEFAULT '',
    arquivo       TEXT DEFAULT '',
    nome          TEXT DEFAULT '',
    telefone      TEXT DEFAULT '',
    cpf           TEXT DEFAULT '',
    nivel         TEXT DEFAULT '',
    doc_token     TEXT DEFAULT '',
    sign_url      TEXT DEFAULT '',
    status        TEXT DEFAULT 'pending',
    signed_file   TEXT DEFAULT '',
    assinado_em   TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS assin_documentos_token_idx ON assin_documentos (doc_token);
CREATE INDEX IF NOT EXISTS assin_documentos_criado_idx ON assin_documentos (criado);
"""

STATUS = {
    'pending':  'Aguardando assinatura',
    'signed':   'Assinado',
    'refused':  'Recusado pelo cliente',
    'deleted':  'Removido na ZapSign',
    'expired':  'Expirado',
}

LIMITE_MB = 10


def _hora_br(dt):
    if not dt:
        return ''
    try:
        from zoneinfo import ZoneInfo
        if dt.tzinfo is not None:
            dt = dt.astimezone(ZoneInfo('America/Sao_Paulo'))
    except Exception:
        pass
    return dt.strftime('%d/%m/%Y %H:%M')


def _saida(r):
    d = dict(r)
    d['criado'] = _hora_br(d.get('criado'))
    d['assinado_em'] = _hora_br(d.get('assinado_em'))
    d['status_label'] = STATUS.get(d.get('status') or 'pending', d.get('status') or '')
    return d


def registrar(app, db, login_required):
    with db(commit=True) as cur:
        cur.execute(SCHEMA)

    def _escritorio():
        return session.get('perfil') in ('admin', 'funcionario')

    def _atualizar(cur, token):
        """Consulta a ZapSign e grava a situação. Devolve o status ou None."""
        zap = app.config.get('ZAPSIGN')
        if not zap or not token:
            return None
        resp, erro = zap("/docs/%s/" % token)
        if erro or not resp:
            return None
        status = resp.get("status", "") or ""
        arquivo = resp.get("signed_file", "") or ""
        cur.execute("""UPDATE assin_documentos SET status=%s,
                         signed_file = CASE WHEN %s <> '' THEN %s ELSE signed_file END,
                         assinado_em = CASE WHEN %s THEN COALESCE(assinado_em, NOW()) ELSE assinado_em END
                       WHERE doc_token=%s""",
                    (status, arquivo, arquivo, status == 'signed', token))
        return status

    def _webhook(cur, token):
        """Chamado pelo aviso da ZapSign. True se o documento é desta aba."""
        cur.execute("SELECT 1 FROM assin_documentos WHERE doc_token=%s", (token,))
        if not cur.fetchone():
            return None
        return _atualizar(cur, token) or 'consultado'

    app.config['ASSIN_DOC_WEBHOOK'] = _webhook

    @app.route("/api/assinar-doc", methods=["GET"])
    @login_required
    def api_assinar_doc_lista():
        if not _escritorio():
            return jsonify({"erro": "Sem permissão"}), 403
        cond, params = "", []
        de = (request.args.get("de") or "").strip()
        ate = (request.args.get("ate") or "").strip()
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", de):
            cond += " AND (criado AT TIME ZONE 'America/Sao_Paulo')::date >= %s"; params.append(de)
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", ate):
            cond += " AND (criado AT TIME ZONE 'America/Sao_Paulo')::date <= %s"; params.append(ate)
        q = (request.args.get("q") or "").strip().lower()
        if q:
            dig = re.sub(r"\D", "", q)
            cond += " AND (lower(nome) LIKE %s OR lower(titulo) LIKE %s OR lower(arquivo) LIKE %s"
            params += ['%' + q + '%'] * 3
            if len(dig) >= 4:
                cond += " OR telefone LIKE %s OR cpf LIKE %s"
                params += ['%' + dig + '%'] * 2
            cond += ")"
        st = (request.args.get("status") or "").strip()
        if st == 'pendentes':
            cond += " AND COALESCE(status,'') <> 'signed'"
        elif st == 'assinados':
            cond += " AND status = 'signed'"
        with db() as cur:
            cur.execute("""SELECT id, criado, criado_por, titulo, arquivo, nome, telefone, cpf, nivel,
                                  doc_token, sign_url, status, signed_file, assinado_em
                           FROM assin_documentos WHERE TRUE""" + cond +
                        " ORDER BY id DESC LIMIT 200", params)
            itens = [_saida(r) for r in cur.fetchall()]
        return jsonify({"itens": itens})

    @app.route("/api/assinar-doc", methods=["POST"])
    @login_required
    def api_assinar_doc_enviar():
        if not _escritorio():
            return jsonify({"erro": "Sem permissão"}), 403
        d = request.get_json(silent=True) or {}
        pdf = (d.get("pdf_base64") or "").strip()
        if pdf.startswith("data:") and "," in pdf[:120]:
            pdf = pdf.split(",", 1)[1]
        nome = (d.get("nome") or "").strip()
        fone = re.sub(r"\D", "", d.get("telefone") or "")
        cpf = re.sub(r"\D", "", d.get("cpf") or "")
        arquivo = (d.get("arquivo") or "").strip()[:200]
        titulo = (d.get("titulo") or "").strip() or re.sub(r"\.pdf$", "", arquivo, flags=re.I) or "Documento"
        if not pdf:
            return jsonify({"erro": "Escolha o arquivo PDF do documento."}), 400
        if not pdf.startswith("JVBER"):          # todo PDF começa com %PDF (JVBER em base64)
            return jsonify({"erro": "O arquivo precisa ser PDF."}), 400
        if len(pdf) * 3 / 4 > LIMITE_MB * 1024 * 1024:
            return jsonify({"erro": "O PDF passa de %d MB. Use um arquivo menor." % LIMITE_MB}), 400
        if not nome:
            return jsonify({"erro": "Preencha o nome de quem vai assinar."}), 400
        if len(fone) < 10:
            return jsonify({"erro": "O celular (WhatsApp) de quem vai assinar é obrigatório, com DDD."}), 400

        criar = app.config.get('ASSIN_CRIAR')
        if not criar:
            return jsonify({"erro": "Assinatura eletrônica indisponível agora."}), 503
        resp = criar({"pdf_base64": pdf, "nome": nome, "telefone": fone, "cpf": cpf,
                      "email": (d.get("email") or "").strip(), "nivel": d.get("nivel") or "selfie",
                      "titulo": titulo})
        if isinstance(resp, tuple):              # erro: (jsonify(...), código)
            return resp
        j = resp.get_json() or {}
        if not j.get("sign_url"):
            return jsonify({"erro": j.get("erro") or "A ZapSign não devolveu o link de assinatura."}), 502
        with db(commit=True) as cur:
            cur.execute("""INSERT INTO assin_documentos
                             (criado_por, titulo, arquivo, nome, telefone, cpf, nivel, doc_token, sign_url, status)
                           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
                        (session.get('nome') or session.get('usuario') or '', titulo[:255], arquivo,
                         j.get("signer_nome") or nome, fone, cpf, j.get("nivel") or '',
                         j.get("doc_token") or '', j.get("sign_url"), j.get("status") or 'pending'))
            novo = cur.fetchone()['id']
        j["id"] = novo
        j["titulo"] = titulo
        return jsonify(j)

    @app.route("/api/assinar-doc/<int:did>/atualizar", methods=["POST"])
    @login_required
    def api_assinar_doc_atualizar(did):
        if not _escritorio():
            return jsonify({"erro": "Sem permissão"}), 403
        with db(commit=True) as cur:
            cur.execute("SELECT doc_token FROM assin_documentos WHERE id=%s", (did,))
            r = cur.fetchone()
            if not r or not r['doc_token']:
                return jsonify({"erro": "Documento não encontrado."}), 404
            status = _atualizar(cur, r['doc_token'])
            cur.execute("""SELECT id, criado, criado_por, titulo, arquivo, nome, telefone, cpf, nivel,
                                  doc_token, sign_url, status, signed_file, assinado_em
                           FROM assin_documentos WHERE id=%s""", (did,))
            item = _saida(cur.fetchone())
        if status is None:
            return jsonify({"erro": "Não foi possível consultar a ZapSign agora.", "item": item}), 502
        return jsonify({"ok": True, "item": item})
