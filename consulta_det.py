"""
consulta_det.py - "Consulta detalhada" do veículo para as concessionárias (robô do SNA).

Pedido do Diego (05/12/2026):
  - Aba "Consulta detalhada" na mesma tela do celular (/crlv), ao lado de Placa e Chassi.
  - Qualquer placa (não precisa ter serviço do escritório). Não é cobrado: só registra
    (loja, vendedor, placa, data e hora).
  - O robô (robo-detran) faz a consulta completa no SNA com as regras das concessionárias e devolve
    um PDF com a planilha de orçamento na 1ª folha e as telas do Detran.
  - Quando fica pronta, vai sozinha para o e-mail do vendedor que pediu; na lista dá para reenviar
    por e-mail ou mandar pelo WhatsApp (link de 7 dias), igual ao CRLV.

Rotas:
  POST /api/consulta-det                 -> {placa, vendedor_id} (escritório: vendedor_id ou {vendedor, email})
  GET  /api/consulta-det                 -> lista (?placa=...; sem filtro = últimos 7 dias)
  GET  /api/consulta-det/<id>            -> situação de um pedido
  GET  /consulta-det/<id>.pdf            -> o PDF
  POST /api/consulta-det/<id>/email      -> reenviar por e-mail
  GET  /api/consulta-det/<id>/link       -> link do PDF (7 dias, sem login) para o WhatsApp
  GET  /consulta/d/<token>               -> o PDF pelo link

BOLETOS (05/12/2026): o mesmo esquema serve para a aba "Boletos" (emissão dos DUAs pela placa, com as
regras do robô do WhatsApp). Tabela boletos_det e rotas /api/boletos-det, /boletos-det/<id>.pdf,
/boletos/d/<token>. Os avisos do robô (ex.: ano que não gerou boleto) aparecem na lista e no e-mail.

MULTAS (05/12/2026): aba "Multas". O robô abre a 5152 (Emitir do TOTAL GERAL), lista todas as multas com a data
de cada uma e SIMULA o boleto para mostrar os juros/atualização (o DUA não vai junto). Com detalhamento
(detalhe=true) põe também o print do "Detalhamento da Multa" de cada uma. Tabela multas_det, rotas
/api/multas-det, /multas-det/<id>.pdf, /multas/d/<token>.
"""
import base64
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
from datetime import timedelta

from flask import jsonify, request, session, Response

from laudo_leilao import _agora, _s, PLACA_RE

import email_envio
import vendedores as VEND

ROBO_URL = (os.environ.get("ROBO_URL") or "https://robo-detran.onrender.com").rstrip("/")
ESPERA_ROBO_MIN = 45        # a consulta completa pode demorar (fila + muitas telas)
LINK_DIAS = 7
FMT = "%Y-%m-%d %H:%M:%S"

SCHEMA = """
CREATE TABLE IF NOT EXISTS {tabela} (
    id             BIGSERIAL PRIMARY KEY,
    placa          TEXT DEFAULT '',
    empresa_id     TEXT DEFAULT '',
    empresa_nome   TEXT DEFAULT '',
    usuario        TEXT DEFAULT '',
    vendedor       TEXT DEFAULT '',
    vendedor_id    BIGINT,
    vendedor_email TEXT DEFAULT '',
    criado         TEXT DEFAULT '',
    atualizado     TEXT DEFAULT '',
    status         TEXT DEFAULT 'fila',
    erro           TEXT DEFAULT '',
    veiculo        TEXT DEFAULT '',
    r2_chave       TEXT DEFAULT '',
    pdf_b64        TEXT DEFAULT '',
    email_status   TEXT DEFAULT '',
    email_para     TEXT DEFAULT '',
    email_em       TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS {tabela}_placa_idx ON {tabela} (placa);
CREATE INDEX IF NOT EXISTS {tabela}_status_idx ON {tabela} (status);
ALTER TABLE {tabela} ADD COLUMN IF NOT EXISTS faltou TEXT DEFAULT '';
ALTER TABLE {tabela} ADD COLUMN IF NOT EXISTS detalhe BOOLEAN DEFAULT FALSE;
"""
TECNICO_RE = re.compile(r"\s*\((?=[^()]*(?:Error|ECONN|https?:|Call log|Timeout|APIRequest|Frame|Target|net::|Locator))[^()]*\)?", re.I)

TIPOS = {
    "consulta": {"tabela": "consulta_det", "api": "/api/consulta-det", "pdf": "/consulta-det", "link": "/consulta/d",
                 "robo": "/api/consulta", "arquivo": "Consulta", "titulo": "Consulta detalhada", "salt": "consulta-link",
                 "pasta": "consultas", "fazendo": "Consulta sendo realizada…", "pronto": "Pronta"},
    "boletos": {"tabela": "boletos_det", "api": "/api/boletos-det", "pdf": "/boletos-det", "link": "/boletos/d",
                "robo": "/api/boletos", "arquivo": "Boletos", "titulo": "Boletos", "salt": "boletos-link",
                "pasta": "boletos", "fazendo": "Emitindo os boletos…", "pronto": "Prontos"},
    "multas": {"tabela": "multas_det", "api": "/api/multas-det", "pdf": "/multas-det", "link": "/multas/d",
               "robo": "/api/multas", "arquivo": "Multas", "titulo": "Lista de multas", "salt": "multas-link",
               "pasta": "multas", "fazendo": "Levantando as multas…", "pronto": "Pronta"},
}
# o que o robô não conseguiu fazer (vem nos avisos da consulta) -> aviso na lista e no e-mail
FALTOU_RE = re.compile(r"não foi possível|FORA DO AR|não pôde ser concluída|NÃO foi gerado", re.I)

STATUS_TXT = {
    "fila": "Na fila do robô",
    "processando": "Consulta sendo realizada…",
    "ok": "Pronta",
    "erro": "Não deu certo (a equipe vai verificar)",
}


def _agora_txt():
    return _agora().strftime(FMT)


def _robo(metodo, caminho, corpo=None, timeout=60):
    chave = (os.environ.get("ROBO_API_KEY") or "").strip()
    if not chave:
        raise RuntimeError("ROBO_API_KEY não configurada no Render do atpv-sistema")
    dados = json.dumps(corpo).encode("utf-8") if corpo is not None else None
    req = urllib.request.Request(ROBO_URL + caminho, method=metodo, data=dados,
                                 headers={"X-Api-Key": chave, "Content-Type": "application/json",
                                          "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as e:
        try:
            return json.loads(e.read().decode("utf-8") or "{}") | {"_http": e.code}
        except Exception:
            return {"ok": False, "erro": f"robô respondeu {e.code}", "_http": e.code}


def registrar(app, db, login_required):
    for tipo in TIPOS:
        _registrar_tipo(app, db, login_required, tipo, TIPOS[tipo])


def _pdf_do_print(png_b64):
    """Print (PNG) do 'nenhum débito' vira um PDF de uma folha."""
    import fitz  # pymupdf
    png = base64.b64decode(png_b64)
    img = fitz.open(stream=png, filetype="png")
    r = img[0].rect
    doc = fitz.open()
    pg = doc.new_page(width=595, height=842)
    esc = min(555 / r.width, 802 / r.height, 1.0)
    pg.insert_image(fitz.Rect(20, 20, 20 + r.width * esc, 20 + r.height * esc), stream=png)
    return doc.tobytes()


def _reais(v):
    return ("R$ " + f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")) if v else ""


def _registrar_tipo(app, db, login_required, tipo, C):
    T = C["tabela"]
    BOL = tipo == "boletos"
    MUL = tipo == "multas"
    with db(commit=True) as cur:
        cur.execute(SCHEMA.format(tabela=T))
    try:
        import armazenamento as ARM
    except Exception:
        ARM = None

    trava = threading.Lock()
    rodando = set()

    def _atualiza(id_, **campos):
        campos["atualizado"] = _agora_txt()
        sets = ", ".join(f"{k} = %s" for k in campos)
        with db(commit=True) as cur:
            cur.execute(f"UPDATE {T} SET {sets} WHERE id = %s", list(campos.values()) + [id_])

    def _ler(id_):
        with db() as cur:
            cur.execute(f"SELECT * FROM {T} WHERE id = %s", (id_,))
            return cur.fetchone()

    def _guardar_pdf(id_, placa, pdf):
        if ARM and ARM.r2_ativo():
            try:
                chave = ARM.chave_nova(f"{C['arquivo']}_{placa}_{id_}.pdf", pasta=C["pasta"])
                ARM.r2_gravar(chave, pdf, "application/pdf")
                return chave, ""
            except Exception as e:
                print("consulta_det: R2 falhou, guardando no banco:", e)
        return "", base64.b64encode(pdf).decode()

    def _pdf_de(r):
        if r["r2_chave"] and ARM:
            return ARM.r2_ler(r["r2_chave"])
        return base64.b64decode(r["pdf_b64"])

    def _mandar_email(r, para, nome=""):
        placa = r["placa"]
        falt = [x for x in (r["faltou"] or "").split("\n") if x.strip()]
        if MUL:
            linhas = [f"Segue em anexo a <b>lista de multas</b> do veículo <b>{email_envio._esc(placa)}</b>"
                      + (", com o detalhamento de cada multa" if r.get("detalhe") else "") + ".",
                      email_envio._esc(r["veiculo"] or ""),
                      "Os valores com juros e atualização são uma simulação do boleto no Detran-GO; "
                      "para emitir os boletos, use a opção Boletos."]
            if falt:
                linhas.append("<span style='color:#b42318'><b>⚠ Atenção:</b> "
                              + "; ".join(email_envio._esc(x) for x in falt) + ".</span>")
        elif BOL:
            sem = (r["veiculo"] or "").startswith("Sem débito")
            linhas = ([f"Não há débitos em aberto para o veículo <b>{email_envio._esc(placa)}</b> no Detran-GO. "
                       "Segue em anexo o print da consulta."] if sem else
                      [f"Seguem em anexo os <b>boletos (DUA)</b> do veículo <b>{email_envio._esc(placa)}</b>.",
                       email_envio._esc(r["veiculo"] or ""),
                       "Pagamento pelo QR Code Pix do DUA ou nas agências da Caixa e lotéricas."])
            if falt:
                linhas.append("<span style='color:#b42318'><b>⚠ Atenção:</b> "
                              + "; ".join(email_envio._esc(x) for x in falt) + ".</span>")
        else:
            linhas = [f"Segue em anexo a <b>consulta detalhada</b> do veículo <b>{email_envio._esc(placa)}</b>.",
                      "Na primeira folha está o orçamento; depois vêm as telas do Detran."]
            if r["veiculo"]:
                linhas.insert(1, email_envio._esc(r["veiculo"]))
            if falt:
                linhas.append("<span style='color:#b42318'><b>⚠ Atenção: a consulta ficou incompleta.</b> "
                              "Não foi possível: " + "; ".join(email_envio._esc(x) for x in falt) + ".</span>")
        if r["empresa_nome"]:
            linhas.append(f"Pedido pela {email_envio._esc(r['empresa_nome'])}"
                          + (f" ({email_envio._esc(r['vendedor'])})" if r["vendedor"] else "") + ".")
        try:
            ok, info = email_envio.enviar(
                para, f"{C['titulo']} {placa} - Diego Despachante",
                email_envio.modelo(f"{C['titulo']} {placa}", nome, [l for l in linhas if l]),
                anexos=[(f"{C['arquivo']}_{placa}.pdf", _pdf_de(r))],
                texto=f"Segue em anexo: {C['titulo'].lower()} do veículo {placa}. Diego Despachante - Anápolis/GO")
        except Exception as e:
            ok, info = False, str(e)[:300]
        _atualiza(r["id"], email_status="enviado" if ok else "erro: " + info,
                  email_para=para, email_em=_agora_txt())
        return ok, ("" if ok else info)

    def _rodar(id_):
        with trava:
            if id_ in rodando:
                return
            rodando.add(id_)
        try:
            r = _ler(id_)
            if not r:
                return
            corpo = {"placa": r["placa"],
                     "origem": "atpv-sistema" + (f" / {r['empresa_nome']}" if r["empresa_nome"] else "")}
            if MUL:
                corpo["detalhe"] = bool(r.get("detalhe"))
            _atualiza(id_, status="processando")
            res, reenviado = None, False
            pedido = _robo("POST", C["robo"], corpo)
            if not pedido.get("ok"):
                raise RuntimeError(pedido.get("erro") or "o robô não aceitou o pedido")
            fim = time.time() + ESPERA_ROBO_MIN * 60
            while time.time() < fim:
                time.sleep(10)
                try:
                    st = _robo("GET", C["robo"] + "/" + pedido["id"])
                except Exception:
                    continue
                if st.get("perdido") and not reenviado:
                    pedido = _robo("POST", C["robo"], corpo)
                    reenviado = True
                    continue
                if st.get("pronto"):
                    res = st
                    break
            if res is None:
                raise RuntimeError("o robô demorou demais para responder")
            if MUL and res.get("ok") and res.get("pdf_b64"):
                if res.get("sem_multa"):
                    desc = "Sem multas em aberto no Detran-GO"
                else:
                    q = int(res.get("qtd") or 0)
                    desc = f"{q} multa(s) · {_reais(res.get('total'))}"
                    if res.get("acrescimos"):
                        desc += f" · com juros {_reais(res.get('total_pagar'))}"
                        if res.get("vencimento"):
                            desc += f" (pagando até {res['vencimento']})"
                    if res.get("qtd_autuacao"):
                        desc += f" · {res['qtd_autuacao']} em autuação (sem boleto ainda)"
                falt = [TECNICO_RE.sub("", _s(a)).strip() for a in (res.get("avisos") or []) if _s(a).strip()]
                chave, b64 = _guardar_pdf(id_, r["placa"], base64.b64decode(res["pdf_b64"]))
                _atualiza(id_, status="ok", erro="", veiculo=desc[:300], r2_chave=chave, pdf_b64=b64,
                          faltou="\n".join(dict.fromkeys(falt))[:2000])
                r2 = _ler(id_)
                if r2 and r2["vendedor_email"]:
                    _mandar_email(r2, r2["vendedor_email"], r2["vendedor"])
            elif BOL and (res.get("pdf_b64") or (res.get("sem_debito") and res.get("print_b64"))):
                if res.get("pdf_b64"):
                    pdf = base64.b64decode(res["pdf_b64"])
                    duas = res.get("duas") or []
                    partes = [f"{d.get('ano')}: {_reais(d.get('valor'))}" for d in duas if d.get("valor")]
                    desc = (f"{len(duas)} boleto(s)" + (f" · total {_reais(res.get('total'))}" if res.get("total") else "")
                            + (f" ({'; '.join(partes)})" if 1 < len(partes) <= 6 else ""))
                else:
                    pdf = _pdf_do_print(res["print_b64"])
                    desc = "Sem débitos em aberto no Detran-GO"
                falt = [TECNICO_RE.sub("", _s(a)).strip() for a in (res.get("avisos") or [])
                        if _s(a).strip() and not re.search(r"Nenhum débito|já consta", _s(a))]
                chave, b64 = _guardar_pdf(id_, r["placa"], pdf)
                _atualiza(id_, status="ok", erro="", veiculo=desc[:300], r2_chave=chave, pdf_b64=b64,
                          faltou="\n".join(dict.fromkeys(falt))[:2000])
                r2 = _ler(id_)
                if r2 and r2["vendedor_email"]:
                    _mandar_email(r2, r2["vendedor_email"], r2["vendedor"])
            elif not BOL and not MUL and res.get("ok") and res.get("pdf_b64"):
                v = res.get("veiculo") or {}
                desc = " · ".join(x for x in [v.get("marca_modelo"),
                                              "/".join(y for y in [v.get("ano_fab"), v.get("ano_mod")] if y),
                                              v.get("uf")] if x)
                chave, b64 = _guardar_pdf(id_, r["placa"], base64.b64decode(res["pdf_b64"]))
                falt = [_s(a) for a in (res.get("avisos") or []) if FALTOU_RE.search(_s(a))]
                _atualiza(id_, status="ok", erro="", veiculo=desc[:200], r2_chave=chave, pdf_b64=b64,
                          faltou="\n".join(dict.fromkeys(falt))[:2000])
                r2 = _ler(id_)
                if r2 and r2["vendedor_email"]:
                    _mandar_email(r2, r2["vendedor_email"], r2["vendedor"])
            else:
                _atualiza(id_, status="erro", erro=_s(res.get("erro"))[:300] or "o robô não gerou o documento")
        except Exception as e:
            _atualiza(id_, status="erro", erro=str(e)[:300])
        finally:
            with trava:
                rodando.discard(id_)

    def _disparar(id_):
        threading.Thread(target=_rodar, args=(id_,), daemon=True).start()

    def _agendador():
        """Retoma pedidos que ficaram parados num reinício do sistema."""
        time.sleep(90)
        while True:
            try:
                velho = (_agora() - timedelta(minutes=ESPERA_ROBO_MIN + 5)).strftime(FMT)
                with db(commit=True) as cur:
                    cur.execute(f"""UPDATE {T} SET status = 'fila', atualizado = %s
                                   WHERE status IN ('fila', 'processando') AND atualizado <> '' AND atualizado < %s
                                   RETURNING id""", (_agora_txt(), velho))
                    ids = [x["id"] for x in cur.fetchall()]
                for i in ids:
                    _disparar(i)
            except Exception as e:
                print(f"{T} agendador:", e)
            time.sleep(300)

    threading.Thread(target=_agendador, daemon=True).start()

    def _pode_ver(r):
        if session.get("perfil") == "empresa":
            return _s(r["empresa_id"]) == _s(session.get("empresa_id"))
        return True

    def _publico(r):
        d = {k: r[k] for k in ("id", "placa", "empresa_nome", "usuario", "vendedor", "vendedor_id", "criado",
                               "status", "erro", "veiculo")}
        d["tipo"] = tipo
        d["detalhe"] = bool(r.get("detalhe"))
        d["faltou"] = [x for x in (r.get("faltou") or "").split("\n") if x.strip()]
        d["status_txt"] = {"processando": C["fazendo"], "ok": C["pronto"]}.get(r["status"]) or STATUS_TXT.get(r["status"], r["status"])
        d["email_para"] = r["email_para"] or ""
        d["email_em"] = r["email_em"] or ""
        st = r["email_status"] or ""
        d["email_ok"] = st == "enviado"
        d["email_falhou"] = st.startswith("erro")
        if session.get("perfil") == "empresa":
            d.pop("usuario", None)
            d["erro"] = ""
        else:
            d["email_erro"] = st[6:] if st.startswith("erro") else ""
        return d

    @app.route(C["api"], methods=["POST"], endpoint=f"{tipo}_det_pedir")
    @login_required
    def cdet_pedir():
        b = request.get_json(silent=True) or {}
        placa = re.sub(r"[^A-Z0-9]", "", _s(b.get("placa")).upper())
        if not PLACA_RE.match(placa):
            return jsonify(ok=False, erro="Placa inválida."), 400
        vendedor = re.sub(r"\s+", " ", _s(b.get("vendedor")))[:80]
        v_id, v_email = None, ""
        if session.get("perfil") == "empresa":
            v = VEND.do_vendedor(db, b.get("vendedor_id"), session.get("empresa_id"))
            if not v:
                return jsonify(ok=False, erro="Escolha o seu nome na lista de vendedores."), 400
            v_id, vendedor, v_email = v["id"], v["nome"], v["email"]
        elif b.get("vendedor_id"):
            v = VEND.do_vendedor(db, b.get("vendedor_id"))
            if v:
                v_id, vendedor, v_email = v["id"], v["nome"], v["email"]
        else:
            e = _s(b.get("email")).strip().lower()[:120]
            if e and not email_envio.email_valido(e):
                return jsonify(ok=False, erro="E-mail inválido."), 400
            v_email = e
        limite = (_agora() - timedelta(minutes=10)).strftime(FMT)
        detalhe = bool(b.get("detalhe")) if MUL else False
        with db() as cur:
            cur.execute(f"""SELECT id FROM {T} WHERE placa = %s AND status IN ('fila','processando')
                           AND criado >= %s AND COALESCE(detalhe, FALSE) = %s ORDER BY id DESC LIMIT 1""",
                        (placa, limite, detalhe))
            ja = cur.fetchone()
        if ja and not b.get("forcar"):
            return jsonify(ok=True, id=ja["id"], repetido=True)
        emp_id, emp_nome = "", ""
        if session.get("perfil") == "empresa":
            emp_id = _s(session.get("empresa_id"))
            try:
                with db() as cur:
                    cur.execute("SELECT nome FROM empresas WHERE id = %s", (emp_id,))
                    e = cur.fetchone()
                emp_nome = e["nome"] if e else ""
            except Exception:
                pass
        agora = _agora_txt()
        with db(commit=True) as cur:
            cur.execute(f"""INSERT INTO {T} (placa, empresa_id, empresa_nome, usuario, vendedor, vendedor_id,
                                                     vendedor_email, criado, atualizado, status, detalhe)
                           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,'fila',%s) RETURNING id""",
                        (placa, emp_id, emp_nome, _s(session.get("user_nome")), vendedor, v_id, v_email, agora, agora,
                         detalhe))
            id_ = cur.fetchone()["id"]
        _disparar(id_)
        return jsonify(ok=True, id=id_)

    @app.route(C["api"] + "/<int:id_>", methods=["GET"], endpoint=f"{tipo}_det_status")
    @login_required
    def cdet_status(id_):
        r = _ler(id_)
        if not r or not _pode_ver(r):
            return jsonify(ok=False, erro="não encontrado"), 404
        return jsonify(ok=True, **_publico(r))

    @app.route(C["api"], methods=["GET"], endpoint=f"{tipo}_det_lista")
    @login_required
    def cdet_lista():
        placa = re.sub(r"[^A-Z0-9]", "", _s(request.args.get("placa")).upper())
        cond, par = ["1=1"], []
        if session.get("perfil") == "empresa":
            cond.append("empresa_id = %s"); par.append(_s(session.get("empresa_id")))
        if placa:
            cond.append("placa LIKE %s"); par.append("%" + placa + "%")
        else:
            cond.append("criado >= %s"); par.append((_agora() - timedelta(days=7)).strftime(FMT))
        with db() as cur:
            cur.execute(f"SELECT * FROM {T} WHERE {' AND '.join(cond)} ORDER BY id DESC LIMIT 300", par)
            itens = [_publico(r) for r in cur.fetchall()]
        return jsonify(ok=True, itens=itens)

    @app.route(C["pdf"] + "/<int:id_>.pdf", methods=["GET"], endpoint=f"{tipo}_det_pdf")
    @login_required
    def cdet_pdf(id_):
        r = _ler(id_)
        if not r or r["status"] != "ok" or not _pode_ver(r):
            return Response("Documento não encontrado.", 404, mimetype="text/plain")
        return Response(_pdf_de(r), mimetype="application/pdf",
                        headers={"Content-Disposition": f'inline; filename="{C["arquivo"]}_{r["placa"]}.pdf"'})

    @app.route(C["api"] + "/<int:id_>/email", methods=["POST"], endpoint=f"{tipo}_det_email")
    @login_required
    def cdet_email(id_):
        r = _ler(id_)
        if not r or r["status"] != "ok" or not _pode_ver(r):
            return jsonify(ok=False, erro="Documento não encontrado."), 404
        if not email_envio.configurado():
            return jsonify(ok=False, erro="O envio de e-mail ainda não está ligado. Avise o escritório."), 503
        b = request.get_json(silent=True) or {}
        para, nome = "", ""
        if b.get("vendedor_id"):
            emp = session.get("empresa_id") if session.get("perfil") == "empresa" else None
            v = VEND.do_vendedor(db, b.get("vendedor_id"), emp)
            if not v:
                return jsonify(ok=False, erro="Vendedor não encontrado."), 400
            para, nome = v["email"], v["nome"]
        elif session.get("perfil") != "empresa" and b.get("email"):
            para = _s(b.get("email")).strip().lower()
        elif r["vendedor_email"]:
            para, nome = r["vendedor_email"], r["vendedor"]
        if not email_envio.email_valido(para):
            return jsonify(ok=False, erro="Escolha para quem mandar."), 400
        ok, erro = _mandar_email(r, para, nome)
        if not ok:
            print(f"{T} e-mail:", erro)
            msg = "Não foi possível mandar o e-mail agora." + ("" if session.get("perfil") == "empresa" else " " + erro)
            return jsonify(ok=False, erro=msg), 502
        return jsonify(ok=True, para=para)

    def _assinador():
        from itsdangerous import URLSafeTimedSerializer
        return URLSafeTimedSerializer(app.secret_key, salt=C["salt"])

    @app.route(C["api"] + "/<int:id_>/link", methods=["GET"], endpoint=f"{tipo}_det_link")
    @login_required
    def cdet_link(id_):
        r = _ler(id_)
        if not r or r["status"] != "ok" or not _pode_ver(r):
            return jsonify(ok=False, erro="Documento não encontrado."), 404
        url = request.host_url.rstrip("/").replace("http://", "https://") + C["link"] + "/" + _assinador().dumps(id_)
        texto = f"{C['titulo']} do veículo {r['placa']}:\n{url}\n\nDiego Despachante"
        return jsonify(ok=True, url=url, texto=texto, dias=LINK_DIAS)

    @app.route(C["link"] + "/<tok>", methods=["GET"], endpoint=f"{tipo}_det_link_abrir")
    def cdet_link_abrir(tok):
        try:
            id_ = int(_assinador().loads(tok, max_age=LINK_DIAS * 86400))
        except Exception:
            return Response("Link vencido ou inválido. Peça de novo ao vendedor.", 404,
                            mimetype="text/plain; charset=utf-8")
        r = _ler(id_)
        if not r or r["status"] != "ok":
            return Response("Documento não encontrado.", 404, mimetype="text/plain; charset=utf-8")
        resp = Response(_pdf_de(r), mimetype="application/pdf",
                        headers={"Content-Disposition": f'inline; filename="{C["arquivo"]}_{r["placa"]}.pdf"'})
        resp.headers["Cache-Control"] = "private, no-store"
        resp.headers["X-Robots-Tag"] = "noindex"
        return resp
