"""
consulta_cpf.py - aba CONSULTAS > CONSULTA CPF (CPF Ultra Premium da API Full).

Devolve o PDF "Relatório CPF Ultra" do jeito que a API Full gera (sem marca do escritório).
Usado para localizar o proprietário do veículo (assinatura de documentos).
O quadro "VEÍCULOS" do resumo é retirado do PDF (a base veicular dessa consulta não é confiável).

Rotas:
  POST /api/consulta-cpf          {cpf, motivo}  -> começa a consulta (R$ 2,65)
  GET  /api/consulta-cpf/<id>     -> situação
  GET  /api/consulta-cpf          -> lista (?dia=AAAA-MM-DD | ?mes=AAAA-MM | ?cpf=...; sem filtro = hoje)
  GET  /consulta-cpf/<id>.pdf     -> o PDF (fica guardado)

Lojas (perfil empresa) não têm acesso. Quem consultou e o motivo ficam registrados
(o "quem" só o admin vê). Token só no Render: APIFULL_TOKEN.
"""
import base64
import json
import os
import re
import threading
from datetime import timedelta

from flask import jsonify, request, session, Response

from laudo_leilao import _agora, _post_json, _s, _valor_brl, _so_admin, _por_usuario
from emissao_docs import _pdf_de_texto, _baixar

APIFULL_URL = "https://api.apifull.com.br/api/"
LINK = "cpf-ultra"
CUSTO = 2.65

SCHEMA = """
CREATE TABLE IF NOT EXISTS consultas_cpf (
    id        BIGSERIAL PRIMARY KEY,
    cpf       TEXT NOT NULL,
    nome      TEXT DEFAULT '',
    motivo    TEXT DEFAULT '',
    usuario   TEXT DEFAULT '',
    criado    TEXT DEFAULT '',
    status    TEXT DEFAULT 'processando',
    erro      TEXT DEFAULT '',
    custo     TEXT DEFAULT '',
    pdf_b64   TEXT DEFAULT '',
    r2_chave  TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS consultas_cpf_cpf_idx ON consultas_cpf (cpf);
"""


def _so_dig(x):
    return re.sub(r"\D", "", _s(x))


def cpf_valido(c):
    if len(c) != 11 or c == c[0] * 11:
        return False
    for n in (9, 10):
        s = sum(int(c[i]) * (n + 1 - i) for i in range(n))
        d = (s * 10) % 11 % 10
        if d != int(c[n]):
            return False
    return True


def _fmt_cpf(c):
    return f"{c[:3]}.{c[3:6]}.{c[6:9]}-{c[9:]}" if len(c) == 11 else c


def _achar_nome(j):
    pilha = [j]
    while pilha:
        o = pilha.pop(0)
        if isinstance(o, dict):
            for k, v in o.items():
                if k.lower() in ("nome", "nome_completo", "nomecompleto", "name") and isinstance(v, str) and len(v) > 3:
                    return v.strip()[:120]
            pilha.extend(v for v in o.values() if isinstance(v, (dict, list)))
        elif isinstance(o, list):
            pilha.extend(o)
    return ""


def _achar_pdf(j):
    """Procura o PDF na resposta: base64 (aux.pdfBase64 etc.) ou link http para o arquivo."""
    aux = j.get("aux") if isinstance(j.get("aux"), dict) else {}
    for k in ("pdfBase64", "fileBase64", "pdf", "link", "url", "arquivo"):
        v = aux.get(k) or j.get(k)
        if isinstance(v, str) and v:
            if v.startswith("http"):
                try:
                    b = _baixar(v)
                    if b[:4] == b"%PDF":
                        return b
                except Exception as e:
                    print("consulta_cpf: não baixou o PDF", e)
            else:
                b = _pdf_de_texto(v)
                if b:
                    return b
    pilha, links = [j], []
    while pilha:
        o = pilha.pop()
        if isinstance(o, dict):
            pilha.extend(o.values())
        elif isinstance(o, list):
            pilha.extend(o)
        elif isinstance(o, str):
            if len(o) > 1000:
                b = _pdf_de_texto(o)
                if b:
                    return b
            elif o.startswith("http") and ".pdf" in o.lower():
                links.append(o)
    for u in links:
        try:
            b = _baixar(u)
            if b[:4] == b"%PDF":
                return b
        except Exception:
            pass
    return None


def tirar_card_veiculos(pdf):
    """Some com o quadro 'VEÍCULOS' do resumo do Relatório CPF Ultra (a base veicular dessa consulta não é confiável).
    Tira o texto e cobre o lugar com o fundo da página (degradê pego dos dois lados do quadro)."""
    import pymupdf as fitz
    d = fitz.open(stream=pdf, filetype="pdf")
    p = d[0]
    rot = [r for r in p.search_for("VEÍCULOS") if r.y0 < 350]
    if not rot:
        return pdf
    cards = [dr["rect"] for dr in p.get_drawings()
             if dr["rect"].contains(rot[0]) and dr["rect"].width < 220 and dr["rect"].height < 90]
    if not cards:
        return pdf
    c = min(cards, key=lambda r: r.width * r.height)
    area = fitz.Rect(c.x0 - 1.5, c.y0 - 1.5, c.x1 + 1.5, c.y1 + 1.5)
    esc = 3
    pe = p.get_pixmap(matrix=fitz.Matrix(esc, esc), clip=fitz.Rect(area.x0 - 1.2, area.y0, area.x0 - 0.2, area.y1))
    pd = p.get_pixmap(matrix=fitz.Matrix(esc, esc), clip=fitz.Rect(area.x1 + 0.5, area.y0, area.x1 + 1.5, area.y1))
    h = min(pe.height, pd.height)
    w = int(area.width * esc)
    buf = bytearray()
    for i in range(h):
        ce, cd = pe.pixel(0, i)[:3], pd.pixel(0, i)[:3]
        for x in range(w):
            t = x / (w - 1)
            buf += bytes(int(round(ce[j] * (1 - t) + cd[j] * t)) for j in range(3))
    fundo = fitz.Pixmap(fitz.csRGB, w, h, bytes(buf), False)
    p.add_redact_annot(area, fill=False)
    p.apply_redactions(images=fitz.PDF_REDACT_IMAGE_NONE, graphics=fitz.PDF_REDACT_LINE_ART_NONE)
    p.insert_image(area, pixmap=fundo, keep_proportion=False)
    return d.tobytes(garbage=3, deflate=True)


def consultar_ultra(cpf):
    token = os.environ.get("APIFULL_TOKEN", "").strip()
    if not token:
        raise RuntimeError("APIFULL_TOKEN não configurado no Render")
    j = _post_json(APIFULL_URL + LINK, {"link": LINK, "cpf": cpf, "pdf": True}, token, timeout=180)
    if _s(j.get("status")).lower() != "sucesso":
        raise RuntimeError(_s(j.get("message") or j.get("mensagem") or j.get("status") or "a base não respondeu")[:300])
    pdf = _achar_pdf(j)
    if not pdf:
        raise RuntimeError("A API respondeu, mas não devolveu o PDF do relatório.")
    custo = _valor_brl(j.get("valor_consulta")) if j.get("valor_consulta") else None
    return pdf, _achar_nome(j.get("dados") or j), custo or CUSTO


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
            cur.execute(f"UPDATE consultas_cpf SET {sets} WHERE id = %s", list(campos.values()) + [id_])

    def _processar(id_, cpf):
        try:
            pdf, nome, custo = consultar_ultra(cpf)
            try:
                pdf = tirar_card_veiculos(pdf)
            except Exception as e:
                print("consulta_cpf: não tirou o quadro VEÍCULOS:", e)
            chave = ""
            if ARM and ARM.r2_ativo():
                try:
                    chave = ARM.chave_nova(f"CPF_{cpf}_{id_}.pdf", pasta="consulta_cpf")
                    ARM.r2_gravar(chave, pdf, "application/pdf")
                except Exception as e:
                    print("consulta_cpf: R2 falhou, guardando no banco:", e)
                    chave = ""
            _atualiza(id_, status="ok", nome=nome, custo="R$ " + f"{custo:.2f}".replace(".", ","), r2_chave=chave,
                      pdf_b64="" if chave else base64.b64encode(pdf).decode())
        except Exception as e:
            _atualiza(id_, status="erro", erro=str(e)[:400])

    @app.route("/api/consulta-cpf", methods=["POST"])
    @login_required
    def cpf_iniciar():
        if _sem_acesso():
            return jsonify(ok=False, erro="sem acesso"), 403
        b = request.get_json(silent=True) or {}
        cpf = _so_dig(b.get("cpf"))
        motivo = re.sub(r"\s+", " ", _s(b.get("motivo")))[:200]
        if not cpf_valido(cpf):
            return jsonify(ok=False, erro="CPF inválido."), 400
        if len(motivo) < 3:
            return jsonify(ok=False, erro="Informe o motivo (ex.: assinatura ATPV, OS 1234)."), 400
        limite = (_agora() - timedelta(minutes=15)).strftime("%Y-%m-%d %H:%M:%S")
        with db() as cur:
            cur.execute("""SELECT id FROM consultas_cpf WHERE cpf=%s AND status IN ('processando','ok')
                           AND criado >= %s ORDER BY id DESC LIMIT 1""", (cpf, limite))
            ja = cur.fetchone()
        if ja and not b.get("forcar"):
            return jsonify(ok=True, id=ja["id"], repetida=True)
        with db(commit=True) as cur:
            cur.execute("""INSERT INTO consultas_cpf (cpf, motivo, usuario, criado, status)
                           VALUES (%s,%s,%s,%s,'processando') RETURNING id""",
                        (cpf, motivo, session.get("user_nome", ""), _agora().strftime("%Y-%m-%d %H:%M:%S")))
            id_ = cur.fetchone()["id"]
        threading.Thread(target=_processar, args=(id_, cpf), daemon=True).start()
        return jsonify(ok=True, id=id_)

    @app.route("/api/consulta-cpf/<int:id_>", methods=["GET"])
    @login_required
    def cpf_status(id_):
        if _sem_acesso():
            return jsonify(ok=False, erro="sem acesso"), 403
        with db() as cur:
            cur.execute("SELECT id, cpf, nome, status, erro, custo FROM consultas_cpf WHERE id=%s", (id_,))
            r = cur.fetchone()
        if not r:
            return jsonify(ok=False, erro="não encontrado"), 404
        return jsonify(ok=True, **dict(r))

    @app.route("/api/consulta-cpf", methods=["GET"])
    @login_required
    def cpf_lista():
        if _sem_acesso():
            return jsonify(ok=False, erro="sem acesso"), 403
        dia = _s(request.args.get("dia"))[:10]
        mes = _s(request.args.get("mes"))[:7]
        cpf = _so_dig(request.args.get("cpf"))
        admin = session.get("perfil") == "admin"
        func = _s(request.args.get("usuario")) if admin else ""
        cond, par = ["1=1"], []
        if func:
            cond.append("usuario = %s"); par.append(func)
        if not (dia or mes or cpf or func):
            dia = _agora().strftime("%Y-%m-%d")
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", dia):
            cond.append("criado LIKE %s"); par.append(dia + "%")
        if re.fullmatch(r"\d{4}-\d{2}", mes):
            cond.append("criado LIKE %s"); par.append(mes + "%")
        if cpf:
            cond.append("cpf LIKE %s"); par.append("%" + cpf + "%")
        with db() as cur:
            cur.execute(f"""SELECT id, cpf, nome, motivo, usuario, criado, status, erro, custo FROM consultas_cpf
                            WHERE {' AND '.join(cond)} ORDER BY id DESC LIMIT 500""", par)
            itens = [dict(r) for r in cur.fetchall()]
        for i in itens:
            i["cpf_fmt"] = _fmt_cpf(i["cpf"])
        total = sum(_valor_brl(i["custo"]) or 0 for i in itens if i["status"] == "ok")
        return jsonify(ok=True, itens=_so_admin(itens, admin, None), total_custo=round(total, 2), admin=admin,
                       por_usuario=_por_usuario(itens, lambda i: i["status"] == "ok") if admin else None)

    @app.route("/consulta-cpf/<int:id_>.pdf", methods=["GET"])
    @login_required
    def cpf_pdf(id_):
        if _sem_acesso():
            return Response("Sem acesso.", 403, mimetype="text/plain")
        with db() as cur:
            cur.execute("SELECT cpf, status, pdf_b64, r2_chave FROM consultas_cpf WHERE id=%s", (id_,))
            r = cur.fetchone()
        if not r or r["status"] != "ok":
            return Response("Relatório não encontrado.", 404, mimetype="text/plain")
        pdf = ARM.r2_ler(r["r2_chave"]) if r["r2_chave"] else base64.b64decode(r["pdf_b64"])
        return Response(pdf, mimetype="application/pdf",
                        headers={"Content-Disposition": f'inline; filename="cpf-ultra_{r["cpf"]}.pdf"'})
