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
  POST /api/assinar-doc/posicao       -> acha a linha de assinatura e devolve a página em imagem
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
-- documento com várias pessoas assinando: uma linha por pessoa, mesmo doc_token
ALTER TABLE assin_documentos ADD COLUMN IF NOT EXISTS signer_token TEXT DEFAULT '';
ALTER TABLE assin_documentos ADD COLUMN IF NOT EXISTS ordem INTEGER DEFAULT 0;
ALTER TABLE assin_documentos ADD COLUMN IF NOT EXISTS total_assinantes INTEGER DEFAULT 1;
"""

STATUS = {
    'pending':  'Aguardando assinatura',
    'signed':   'Assinado',
    'assinou':  'Já assinou — falta(m) outro(s)',
    'refused':  'Recusado pelo cliente',
    'deleted':  'Removido na ZapSign',
    'expired':  'Expirado',
}

LIMITE_MB = 10

# ── onde assinar: acha a linha de assinatura no PDF pronto ─────────────────
# Procura o rótulo "Assinatura ..." (ou "Outorgante", "Requerente", "Declarante"...) e a
# linha logo acima dele; devolve a posição no formato da ZapSign (% da página, página 0 = 1ª).
_ROTULOS = ("assinatura", "outorgante", "requerente", "declarante", "contratante", "proprietário",
            "proprietario", "vendedor", "comprador", "interessado")
_DE_TERCEIRO = ("procurador", "despachante", "testemunha", "outorgado", "servidor", "atendente", "carimbo")
_NAO_E_ROTULO = ("punho", "atesto", "sob as penas", "assinado eletronicamente", "zapsign", "reconhec")


def _linhas_horiz(pg):
    out = []
    try:
        for dr in pg.get_drawings():
            for it in dr.get("items", []):
                if it[0] == "l" and abs(it[1].y - it[2].y) < 1.2 and abs(it[2].x - it[1].x) > 50:
                    out.append((min(it[1].x, it[2].x), max(it[1].x, it[2].x), (it[1].y + it[2].y) / 2))
                elif it[0] == "re" and it[1].height < 2.2 and it[1].width > 50:
                    out.append((it[1].x0, it[1].x1, (it[1].y0 + it[1].y1) / 2))
    except Exception:
        pass
    for b in pg.get_text("words"):                       # linha feita com ______
        if b[4].count("_") >= 8:
            out.append((b[0], b[2], b[3] - 1))
    return out


def _pos_zapsign(pg, num, x0, x1, ly):
    """Caixa da assinatura apoiada na linha (x0..x1, altura ly, em pontos)."""
    W, H = pg.rect.width, pg.rect.height
    # espaço livre acima da linha (até o texto/linha mais próximo nessa faixa)
    topo = max(ly - 80, 0)
    for b in pg.get_text("words"):
        if b[3] < ly - 3 and b[2] > x0 and b[0] < x1 and b[3] > topo:
            topo = b[3]
    for a0, a1, y in _linhas_horiz(pg):
        if y < ly - 3 and a1 > x0 and a0 < x1 and y > topo:
            topo = y
    alt = max(34.0, min(72.0, ly - topo - 3))
    larg = min(x1 - x0, alt * 2.6)
    esq = x0 + ((x1 - x0) - larg) / 2
    base = ly + 3                                        # a assinatura "senta" na linha
    return {"page": num,
            "relative_position_left": round(esq / W * 100, 2),
            "relative_position_bottom": round((H - base) / H * 100, 2),
            "relative_size_x": round(larg / W * 100, 2),
            "relative_size_y": round(alt / H * 100, 2)}


def achar_assinatura(pdf_bytes):
    """Devolve (pos, rotulo, num_paginas). pos = None quando não achou."""
    import pymupdf as fitz
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    n = doc.page_count
    melhor = None
    for num in range(n - 1, -1, -1):                     # de trás para frente: assinatura fica no fim
        pg = doc[num]
        if pg.rotation:
            continue
        linhas = _linhas_horiz(pg)
        blocos = pg.get_text("blocks")
        for b in blocos:
            txt = " ".join((b[4] or "").split())
            low = txt.lower()
            if not txt or len(txt) > 90 or not any(r in low for r in _ROTULOS) or any(r in low for r in _NAO_E_ROTULO):
                continue
            terceiro = any(t in low for t in _DE_TERCEIRO)
            # linha logo acima do rótulo, cruzando o rótulo na horizontal
            cand = [l for l in linhas if b[1] - 30 <= l[2] <= b[1] + 3 and l[1] > b[0] - 5 and l[0] < b[2] + 5]
            if cand:
                l = max(cand, key=lambda l: l[2])
                x0, x1, ly = l
            else:
                cx = (b[0] + b[2]) / 2
                x0, x1, ly = cx - 110, cx + 110, b[1] - 2
            nota = (0 if terceiro else 2) + (2 if cand else 0) + (1 if "assinatura" in low else 0)
            if melhor is None or nota > melhor[0]:
                melhor = (nota, _pos_zapsign(pg, num, x0, x1, ly), txt)
        if melhor and melhor[0] >= 4:
            break
    doc.close()
    if not melhor:
        return None, "", n
    return melhor[1], melhor[2], n


def achar_por_nome(pdf_bytes, nomes):
    """Para cada nome, acha a linha de assinatura logo acima dele (ex.: assinatura de herdeiros).
    Devolve uma lista com a posição de cada nome (ou None)."""
    import pymupdf as fitz
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    out = []
    for nome in nomes:
        nome = " ".join((nome or "").split())
        achou = None
        if len(nome) >= 5:
            for num in range(doc.page_count - 1, -1, -1):
                pg = doc[num]
                if pg.rotation:
                    continue
                linhas = _linhas_horiz(pg)
                for r in reversed(pg.search_for(nome)):
                    cand = [l for l in linhas if r.y0 - 16 <= l[2] <= r.y0 + 2 and l[1] > r.x0 - 5 and l[0] < r.x1 + 5]
                    if cand:
                        x0, x1, ly = max(cand, key=lambda l: l[2])
                        achou = _pos_zapsign(pg, num, x0, x1, ly)
                        break
                if achou:
                    break
        out.append(achou)
    doc.close()
    return out


def previa_pagina(pdf_bytes, num):
    """PNG (base64) da página, para mostrar onde a assinatura vai ficar."""
    import base64
    import pymupdf as fitz
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    num = max(0, min(int(num or 0), doc.page_count - 1))
    pg = doc[num]
    pix = pg.get_pixmap(matrix=fitz.Matrix(1.1, 1.1))
    png = base64.b64encode(pix.tobytes("png")).decode()
    doc.close()
    return png, num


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
                       WHERE doc_token=%s AND COALESCE(signer_token,'') = ''""",
                    (status, arquivo, arquivo, status == 'signed', token))
        # várias pessoas no mesmo documento: a situação de cada uma
        for sg in resp.get("signers") or []:
            tk = sg.get("token") or ""
            if not tk:
                continue
            assinou = (sg.get("status") or "") == "signed"
            st = 'signed' if status == 'signed' else ('assinou' if assinou else status)
            cur.execute("""UPDATE assin_documentos SET status=%s,
                             signed_file = CASE WHEN %s <> '' THEN %s ELSE signed_file END,
                             assinado_em = CASE WHEN %s THEN COALESCE(assinado_em, NOW()) ELSE assinado_em END
                           WHERE doc_token=%s AND signer_token=%s""",
                        (st, arquivo, arquivo, assinou, token, tk))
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
                                  doc_token, sign_url, status, signed_file, assinado_em, ordem, total_assinantes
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
        pos = d.get("posicao_assinatura")
        if not (isinstance(pos, dict) and pos.get("relative_position_bottom") is not None):
            try:                                     # não veio da tela: acha a linha de assinatura sozinho
                import base64
                pb = base64.b64decode(pdf)
                pos = achar_por_nome(pb, [nome])[0] or achar_assinatura(pb)[0] or {}
            except Exception:
                pos = {}
        outros = []
        for o in (d.get("outros") or [])[:9]:
            on = (o.get("nome") or "").strip()
            if not on:
                continue
            of = re.sub(r"\D", "", o.get("telefone") or "")
            if len(of) < 10:
                return jsonify({"erro": "O celular (WhatsApp) de %s é obrigatório, com DDD." % on}), 400
            op = o.get("posicao")
            if not (isinstance(op, dict) and op.get("relative_position_bottom") is not None):
                try:
                    import base64
                    op = achar_por_nome(base64.b64decode(pdf), [on])[0] or {}
                except Exception:
                    op = {}
            outros.append({"nome": on, "telefone": of, "cpf": re.sub(r"\D", "", o.get("cpf") or ""),
                           "email": (o.get("email") or "").strip(), "posicao": op})
        resp = criar({"pdf_base64": pdf, "posicao_assinatura": pos, "nome": nome, "telefone": fone, "cpf": cpf,
                      "email": (d.get("email") or "").strip(), "nivel": d.get("nivel") or "selfie",
                      "titulo": titulo, "outros": outros})
        if isinstance(resp, tuple):              # erro: (jsonify(...), código)
            return resp
        j = resp.get_json() or {}
        if not j.get("sign_url"):
            return jsonify({"erro": j.get("erro") or "A ZapSign não devolveu o link de assinatura."}), 502
        ass = j.get("assinantes") or []
        pessoas = [(nome, fone, cpf)] + [(o["nome"], o["telefone"], o["cpf"]) for o in outros]
        varios = len(pessoas) > 1
        with db(commit=True) as cur:
            ids = []
            for i, (pn, pf, pc) in enumerate(pessoas):
                a = ass[i] if i < len(ass) else {}
                url = a.get("sign_url") or (j.get("sign_url") if i == 0 else "")
                cur.execute("""INSERT INTO assin_documentos
                                 (criado_por, titulo, arquivo, nome, telefone, cpf, nivel, doc_token, sign_url, status,
                                  signer_token, ordem, total_assinantes)
                               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
                            (session.get('nome') or session.get('usuario') or '', titulo[:255], arquivo,
                             a.get("nome") or pn, pf, pc, j.get("nivel") or '',
                             j.get("doc_token") or '', url, j.get("status") or 'pending',
                             (a.get("token") or '') if varios else '', i + 1, len(pessoas)))
                ids.append(cur.fetchone()['id'])
            novo = ids[0]
        j["id"] = novo
        j["pessoas"] = [{"nome": (ass[i].get("nome") if i < len(ass) else "") or p[0], "telefone": p[1],
                         "sign_url": (ass[i].get("sign_url") if i < len(ass) else "") or "", "id": ids[i]}
                        for i, p in enumerate(pessoas)]
        j["titulo"] = titulo
        return jsonify(j)

    @app.route("/api/assinar-doc/posicao", methods=["POST"])
    @login_required
    def api_assinar_doc_posicao():
        """Acha a linha de assinatura do PDF e devolve a página em imagem para conferir/ajustar."""
        if not _escritorio():
            return jsonify({"erro": "Sem permissão"}), 403
        import base64
        d = request.get_json(silent=True) or {}
        pdf = (d.get("pdf_base64") or "").strip()
        if pdf.startswith("data:") and "," in pdf[:120]:
            pdf = pdf.split(",", 1)[1]
        try:
            b = base64.b64decode(pdf)
            pos, rotulo, n = (None, "", None) if d.get("pagina") is not None else achar_assinatura(b)
            pagina = d.get("pagina") if d.get("pagina") is not None else (pos["page"] if pos else None)
            if pagina is None:
                import pymupdf as fitz
                with fitz.open(stream=b, filetype="pdf") as doc:
                    n = doc.page_count
                pagina = n - 1
            png, pagina = previa_pagina(b, pagina)
            if n is None:
                import pymupdf as fitz
                with fitz.open(stream=b, filetype="pdf") as doc:
                    n = doc.page_count
        except Exception:
            return jsonify({"erro": "Não consegui ler este PDF."}), 400
        por_nome = []
        if d.get("nomes"):
            try:
                por_nome = achar_por_nome(b, [str(x or "") for x in d.get("nomes")][:10])
            except Exception:
                por_nome = []
        return jsonify({"pos": pos, "rotulo": rotulo, "paginas": n, "pagina": pagina, "por_nome": por_nome,
                        "png": "data:image/png;base64," + png})

    @app.route("/api/assinar-doc/posicionar", methods=["POST"])
    @login_required
    def api_assinar_doc_posicionar():
        """Fixa de novo o lugar da assinatura de cada pessoa num documento já criado na ZapSign."""
        if not _escritorio():
            return jsonify({"erro": "Sem permissão"}), 403
        d = request.get_json(silent=True) or {}
        token = (d.get("doc_token") or "").strip()
        posicoes = d.get("posicoes") or []
        zap = app.config.get('ZAPSIGN')
        if not token or not zap:
            return jsonify({"erro": "Documento não informado."}), 400
        resp, erro = zap("/docs/%s/" % token)
        if erro or not resp:
            return jsonify({"erro": erro or "Não consegui consultar a ZapSign."}), 502
        signers = resp.get("signers") or []
        rubricas = []
        for i, p_ in enumerate(posicoes):
            if not isinstance(p_, dict) or p_.get("relative_position_bottom") is None:
                continue
            if p_.get("nome"):       # acha a pessoa pelo nome (mais seguro que pela ordem)
                achou = [k for k, sg in enumerate(signers)
                         if " ".join((sg.get("name") or "").upper().split()) == " ".join(str(p_["nome"]).upper().split())]
                if achou:
                    i = achou[0]
            if i >= len(signers):
                continue
            rubricas.append({"page": int(p_.get("page", 0)),
                             "relative_position_bottom": float(p_["relative_position_bottom"]),
                             "relative_position_left": float(p_.get("relative_position_left", 55)),
                             "relative_size_x": float(p_.get("relative_size_x", 19.55)),
                             "relative_size_y": float(p_.get("relative_size_y", 9.42)),
                             "signer_token": signers[i].get("token", ""), "type": "signature"})
        if not rubricas:
            return jsonify({"erro": "Nenhuma posição válida."}), 400
        _, erro = zap("/docs/%s/place-signatures/" % token, {"rubricas": rubricas}, "POST")
        if erro:
            return jsonify({"erro": erro, "rubricas": rubricas}), 502
        return jsonify({"ok": True, "qtd": len(rubricas)})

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
                                  doc_token, sign_url, status, signed_file, assinado_em, ordem, total_assinantes
                           FROM assin_documentos WHERE id=%s""", (did,))
            item = _saida(cur.fetchone())
        if status is None:
            return jsonify({"erro": "Não foi possível consultar a ZapSign agora.", "item": item}), 502
        return jsonify({"ok": True, "item": item})
