"""
crlv_robo.py - tela "Emitir CRLV" (CRLV-e de Goiás pelo robô do SNA, sem custo de API).

Quem usa: lojas parceiras (perfil "empresa", ex.: Autoeste) e a equipe do escritório.
Como funciona (regras do Diego, 04/12/2026):
  - Digita a PLACA, ou o CHASSI, ou manda o PDF da NOTA FISCAL (o sistema acha o chassi nela).
  - Informa o NOME DO VENDEDOR (a loja usa um login só; assim fica registrado quem pediu).
  - O robô (robo-detran no Render) vai na A000, pega o atendimento da Caetano Despachante,
    vai na A060 e devolve o PDF do CRLV-e. Só sai de placa com atendimento nosso.
  - Se ainda não foi gerado (ex.: 0 km aguardando placa), fica "aguardando" e o sistema tenta
    sozinho a cada 4 horas, por até 2 dias. Depois disso fica "não gerado" para a equipe ver.
  - Por enquanto não cobra nada: só registra (loja, vendedor, placa, data e hora).

Variáveis no Render (atpv-sistema): ROBO_URL (padrão https://robo-detran.onrender.com) e
ROBO_API_KEY (a mesma chave do robo-detran). Nada disso vai para o GitHub.

Rotas:
  GET  /crlv                       -> a tela (funciona no celular; pode instalar como app)
  GET  /crlv.webmanifest           -> manifesto do app "Emitir CRLV"
  POST /api/crlv-robo              -> {placa | chassi, vendedor}  ou  multipart com o PDF da nota
  GET  /api/crlv-robo              -> lista (?dia=AAAA-MM-DD | ?placa=... ; sem filtro = últimos 7 dias)
  GET  /api/crlv-robo/<id>         -> situação de um pedido
  GET  /crlv-robo/<id>.pdf         -> o PDF do CRLV-e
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

from flask import jsonify, request, session, Response, render_template

from laudo_leilao import _agora, _s, PLACA_RE

ROBO_URL = (os.environ.get("ROBO_URL") or "https://robo-detran.onrender.com").rstrip("/")
INTERVALO_H = 4            # tenta de novo a cada 4 horas quando ainda não foi gerado
MAX_TENTATIVAS = 12        # 12 x 4 h = 2 dias
ESPERA_ROBO_MIN = 30       # quanto tempo espera o robô responder um pedido (fila + emissão)
CHASSI_RE = re.compile(r"^[A-HJ-NPR-Z0-9]{17}$")
FMT = "%Y-%m-%d %H:%M:%S"

SCHEMA = """
CREATE TABLE IF NOT EXISTS crlv_robo (
    id           BIGSERIAL PRIMARY KEY,
    placa        TEXT DEFAULT '',
    chassi       TEXT DEFAULT '',
    empresa_id   TEXT DEFAULT '',
    empresa_nome TEXT DEFAULT '',
    usuario      TEXT DEFAULT '',
    vendedor     TEXT DEFAULT '',
    criado       TEXT DEFAULT '',
    atualizado   TEXT DEFAULT '',
    status       TEXT DEFAULT 'fila',
    erro         TEXT DEFAULT '',
    exercicio    TEXT DEFAULT '',
    valido_ate   TEXT DEFAULT '',
    atendimento  TEXT DEFAULT '',
    tentativas   INTEGER DEFAULT 0,
    proxima      TEXT DEFAULT '',
    r2_chave     TEXT DEFAULT '',
    pdf_b64      TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS crlv_robo_placa_idx ON crlv_robo (placa);
CREATE INDEX IF NOT EXISTS crlv_robo_status_idx ON crlv_robo (status);
"""

STATUS_TXT = {
    "fila": "Na fila do robô",
    "processando": "Emitindo…",
    "ok": "Pronto",
    "aguardando": "Ainda não gerado — o sistema tenta de novo sozinho",
    "nao_gerado": "Não gerado (a equipe vai verificar)",
    "erro": "Não deu certo (a equipe vai verificar)",
}


def _agora_txt():
    return _agora().strftime(FMT)


def _robo(metodo, caminho, corpo=None, timeout=40):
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


def chassi_da_nota(pdf_bytes):
    """Acha o chassi (17 caracteres) no PDF da nota fiscal."""
    try:
        import fitz  # pymupdf
        doc = fitz.open(stream=pdf_bytes, filetype="pdf")
        texto = "\n".join(p.get_text() for p in doc)
    except Exception:
        return ""
    t = texto.upper()
    perto = re.findall(r"CHASSI[^A-Z0-9]{0,15}([A-HJ-NPR-Z0-9]{17})", t)
    if perto:
        return perto[0]
    soltos = [c for c in re.findall(r"\b([A-HJ-NPR-Z0-9]{17})\b", t)
              if re.search(r"[A-Z]", c) and re.search(r"\d", c) and not c.isdigit()]
    return soltos[0] if soltos else ""


def registrar(app, db, login_required):
    with db(commit=True) as cur:
        cur.execute(SCHEMA)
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
            cur.execute(f"UPDATE crlv_robo SET {sets} WHERE id = %s", list(campos.values()) + [id_])

    def _ler(id_):
        with db() as cur:
            cur.execute("SELECT * FROM crlv_robo WHERE id = %s", (id_,))
            return cur.fetchone()

    def _guardar_pdf(id_, ident, pdf):
        if ARM and ARM.r2_ativo():
            try:
                chave = ARM.chave_nova(f"CRLV_{ident}_{id_}.pdf", pasta="crlv")
                ARM.r2_gravar(chave, pdf, "application/pdf")
                return chave, ""
            except Exception as e:
                print("crlv_robo: R2 falhou, guardando no banco:", e)
        return "", base64.b64encode(pdf).decode()

    def _nao_gerado(id_, tentativas, motivo):
        tentativas += 1
        if tentativas >= MAX_TENTATIVAS:
            _atualiza(id_, status="nao_gerado", tentativas=tentativas, proxima="", erro=motivo[:300])
        else:
            prox = (_agora() + timedelta(hours=INTERVALO_H)).strftime(FMT)
            _atualiza(id_, status="aguardando", tentativas=tentativas, proxima=prox, erro=motivo[:300])

    def _rodar(id_):
        with trava:
            if id_ in rodando:
                return
            rodando.add(id_)
        try:
            r = _ler(id_)
            if not r:
                return
            corpo = {"chassi": r["chassi"]} if r["chassi"] and not r["placa"] else {"placa": r["placa"]}
            corpo["origem"] = "atpv-sistema" + (f" / {r['empresa_nome']}" if r["empresa_nome"] else "")
            _atualiza(id_, status="processando")
            res, reenviado = None, False
            pedido = _robo("POST", "/api/crlv", corpo)
            if not pedido.get("ok"):
                raise RuntimeError(pedido.get("erro") or "o robô não aceitou o pedido")
            fim = time.time() + ESPERA_ROBO_MIN * 60
            while time.time() < fim:
                time.sleep(8)
                try:
                    st = _robo("GET", "/api/crlv/" + pedido["id"])
                except Exception:
                    continue
                if st.get("perdido") and not reenviado:          # robô reiniciou: pede de novo
                    pedido = _robo("POST", "/api/crlv", corpo)
                    reenviado = True
                    continue
                if st.get("pronto"):
                    res = st
                    break
            if res is None:
                raise RuntimeError("o robô demorou demais para responder")
            if res.get("ok") and res.get("pdf_b64"):
                pdf = base64.b64decode(res["pdf_b64"])
                ident = res.get("placa") or r["placa"] or r["chassi"]
                chave, b64 = _guardar_pdf(id_, ident, pdf)
                _atualiza(id_, status="ok", erro="", placa=res.get("placa") or r["placa"],
                          exercicio=_s(res.get("exercicio")), valido_ate=_s(res.get("valido_ate")),
                          atendimento=_s(res.get("atendimento")), r2_chave=chave, pdf_b64=b64, proxima="")
            elif res.get("sem_atendimento"):
                _nao_gerado(id_, r["tentativas"] or 0,
                            "Ainda não há atendimento da Caetano Despachante para este veículo no Detran.")
            elif res.get("nao_gerado"):
                _nao_gerado(id_, r["tentativas"] or 0, "O Detran ainda não liberou o CRLV-e deste veículo.")
            else:
                _atualiza(id_, status="erro", erro=_s(res.get("erro"))[:300] or "o robô não emitiu")
        except Exception as e:
            _atualiza(id_, status="erro", erro=str(e)[:300])
        finally:
            with trava:
                rodando.discard(id_)

    def _disparar(id_):
        threading.Thread(target=_rodar, args=(id_,), daemon=True).start()

    def _agendador():
        """Tenta de novo os 'aguardando' na hora marcada e retoma pedidos perdidos num reinício."""
        time.sleep(60)
        while True:
            try:
                agora = _agora_txt()
                velho = (_agora() - timedelta(minutes=ESPERA_ROBO_MIN + 5)).strftime(FMT)
                with db(commit=True) as cur:
                    cur.execute("""UPDATE crlv_robo SET status = 'fila', atualizado = %s
                                   WHERE (status = 'aguardando' AND proxima <> '' AND proxima <= %s)
                                      OR (status IN ('fila', 'processando') AND atualizado <> '' AND atualizado < %s)
                                   RETURNING id""", (agora, agora, velho))
                    ids = [x["id"] for x in cur.fetchall()]
                for i in ids:
                    _disparar(i)
            except Exception as e:
                print("crlv_robo agendador:", e)
            time.sleep(300)

    threading.Thread(target=_agendador, daemon=True).start()

    def _pode_ver(r):
        if session.get("perfil") == "empresa":
            return _s(r["empresa_id"]) == _s(session.get("empresa_id"))
        return True

    def _publico(r):
        d = {k: r[k] for k in ("id", "placa", "chassi", "empresa_nome", "usuario", "vendedor", "criado",
                               "status", "erro", "exercicio", "valido_ate", "tentativas", "proxima")}
        d["status_txt"] = STATUS_TXT.get(r["status"], r["status"])
        if session.get("perfil") == "empresa":
            d.pop("usuario", None)
            d["erro"] = "" if r["status"] == "erro" else d["erro"]      # detalhe técnico só para o escritório
        return d

    # ── telas ───────────────────────────────────────────────
    @app.route("/crlv", methods=["GET"])
    def crlv_tela():
        return render_template("crlv.html", logado="user_id" in session)

    @app.route("/crlv.webmanifest", methods=["GET"])
    def crlv_manifest():
        m = {"name": "Emitir CRLV - Diego Despachante", "short_name": "Emitir CRLV",
             "start_url": "/crlv", "scope": "/", "display": "standalone", "orientation": "portrait",
             "background_color": "#0d0f14", "theme_color": "#0d0f14", "lang": "pt-BR",
             "icons": [{"src": "/static/icons/icon-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any"},
                       {"src": "/static/icons/icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any"},
                       {"src": "/static/icons/maskable-512.png", "sizes": "512x512", "type": "image/png",
                        "purpose": "maskable"}]}
        r = app.response_class(json.dumps(m, ensure_ascii=False), mimetype="application/manifest+json")
        r.headers["Cache-Control"] = "public, max-age=3600"
        return r

    # ── API ─────────────────────────────────────────────────
    @app.route("/api/crlv-robo", methods=["POST"])
    @login_required
    def crlv_pedir():
        if request.files.get("nota"):
            b = request.form.to_dict()
            pdf = request.files["nota"].read()
            if pdf[:4] != b"%PDF":
                return jsonify(ok=False, erro="Mande a nota fiscal em PDF."), 400
            chassi = chassi_da_nota(pdf)
            if not chassi:
                return jsonify(ok=False, erro="Não achei o chassi nessa nota. Digite o chassi ou a placa."), 400
            b["chassi"] = chassi
        else:
            b = request.get_json(silent=True) or {}
        placa = re.sub(r"[^A-Z0-9]", "", _s(b.get("placa")).upper())
        chassi = re.sub(r"[^A-Z0-9]", "", _s(b.get("chassi")).upper())
        vendedor = re.sub(r"\s+", " ", _s(b.get("vendedor")))[:80]
        if placa and not PLACA_RE.match(placa):
            return jsonify(ok=False, erro="Placa inválida."), 400
        if chassi and not CHASSI_RE.match(chassi):
            return jsonify(ok=False, erro="Chassi inválido (são 17 letras e números, sem I, O e Q)."), 400
        if not placa and not chassi:
            return jsonify(ok=False, erro="Informe a placa ou o chassi."), 400
        if placa:
            chassi = ""
        if session.get("perfil") == "empresa" and not vendedor:
            return jsonify(ok=False, erro="Informe o nome do vendedor."), 400
        limite = (_agora() - timedelta(minutes=15)).strftime(FMT)
        with db() as cur:
            cur.execute("""SELECT id FROM crlv_robo WHERE (placa = %s AND %s <> '' OR chassi = %s AND %s <> '')
                           AND status IN ('fila','processando','ok','aguardando') AND criado >= %s
                           ORDER BY id DESC LIMIT 1""", (placa, placa, chassi, chassi, limite))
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
            cur.execute("""INSERT INTO crlv_robo (placa, chassi, empresa_id, empresa_nome, usuario, vendedor,
                                                  criado, atualizado, status)
                           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,'fila') RETURNING id""",
                        (placa, chassi, emp_id, emp_nome, _s(session.get("user_nome")), vendedor, agora, agora))
            id_ = cur.fetchone()["id"]
        _disparar(id_)
        return jsonify(ok=True, id=id_, chassi=chassi)

    @app.route("/api/crlv-robo/<int:id_>", methods=["GET"])
    @login_required
    def crlv_status(id_):
        r = _ler(id_)
        if not r or not _pode_ver(r):
            return jsonify(ok=False, erro="não encontrado"), 404
        return jsonify(ok=True, **_publico(r))

    @app.route("/api/crlv-robo", methods=["GET"])
    @login_required
    def crlv_lista():
        dia = _s(request.args.get("dia"))[:10]
        placa = re.sub(r"[^A-Z0-9]", "", _s(request.args.get("placa")).upper())
        cond, par = ["1=1"], []
        if session.get("perfil") == "empresa":
            cond.append("empresa_id = %s"); par.append(_s(session.get("empresa_id")))
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", dia):
            cond.append("criado LIKE %s"); par.append(dia + "%")
        if placa:
            cond.append("(placa LIKE %s OR chassi LIKE %s)"); par += ["%" + placa + "%"] * 2
        if not (dia or placa):
            cond.append("criado >= %s"); par.append((_agora() - timedelta(days=7)).strftime(FMT))
        with db() as cur:
            cur.execute(f"SELECT * FROM crlv_robo WHERE {' AND '.join(cond)} ORDER BY id DESC LIMIT 300", par)
            itens = [_publico(r) for r in cur.fetchall()]
        return jsonify(ok=True, itens=itens, perfil=session.get("perfil"))

    @app.route("/crlv-robo/<int:id_>.pdf", methods=["GET"])
    @login_required
    def crlv_pdf(id_):
        r = _ler(id_)
        if not r or r["status"] != "ok" or not _pode_ver(r):
            return Response("Documento não encontrado.", 404, mimetype="text/plain")
        pdf = ARM.r2_ler(r["r2_chave"]) if (r["r2_chave"] and ARM) else base64.b64decode(r["pdf_b64"])
        nome = f"CRLV_{r['placa'] or r['chassi']}.pdf"
        return Response(pdf, mimetype="application/pdf",
                        headers={"Content-Disposition": f'inline; filename="{nome}"'})
