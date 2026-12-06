"""
certificados.py - controle de vencimento dos certificados digitais do escritório.

Pedido do Diego (04/12/2026): ver quando cada certificado vence e quando renovar/trocar.
  - Os certificados do ROBÔ do SNA (robo-detran) aparecem sozinhos: o sistema pergunta ao robô
    (rota /certificados, com a ROBO_API_KEY) o titular e a validade. Não vem senha nem arquivo.
  - Os dos funcionários (cada um tem o seu) são cadastrados à mão: titular, tipo, vencimento, uso.
  - Aviso: vermelho se vencido ou faltando 30 dias ou menos; amarelo até 60 dias.
  - Loja (perfil "empresa") não vê esta tela.
  - SENHA do certificado (pedido do Diego): fica guardada CRIPTOGRAFADA no banco; só o admin (Diego)
    vê e grava. A chave da criptografia fica só no Render (variável CERT_CHAVE). Sem ela, não grava.
    Se perder a CERT_CHAVE, as senhas guardadas não abrem mais (por isso ela vai também no Cofre).

Rotas:
  GET    /certificados              -> a tela
  GET    /api/certificados          -> lista (cadastrados + os do robô) e quantos estão para vencer
  POST   /api/certificados          -> cadastra   {titular, tipo, vence (AAAA-MM-DD), uso, obs}
  PUT    /api/certificados/<id>     -> altera
  DELETE /api/certificados/<id>     -> apaga
  GET    /api/certificados/<id>/senha  -> (só admin) mostra a senha   (<id> pode ser "robo1", "robo2", "robo3"...)
  PUT    /api/certificados/<id>/senha  -> (só admin) grava/troca a senha {senha}
"""
import json
import os
import re
import urllib.parse
import urllib.request
from datetime import date, datetime

from flask import jsonify, request, session, render_template, redirect

SCHEMA = """
CREATE TABLE IF NOT EXISTS certificados (
    id          BIGSERIAL PRIMARY KEY,
    titular     TEXT NOT NULL,
    tipo        TEXT DEFAULT 'A1',
    vence       TEXT DEFAULT '',
    uso         TEXT DEFAULT '',
    obs         TEXT DEFAULT '',
    criado      TEXT DEFAULT '',
    atualizado  TEXT DEFAULT '',
    quem        TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS certificados_robo_info (
    chave       TEXT PRIMARY KEY,
    uso         TEXT DEFAULT '',
    obs         TEXT DEFAULT '',
    atualizado  TEXT DEFAULT '',
    quem        TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS certificados_senha (
    chave       TEXT PRIMARY KEY,
    cifrada     TEXT NOT NULL,
    atualizado  TEXT DEFAULT ''
);
"""
ROBO_URL = (os.environ.get("ROBO_URL") or "https://robo-detran.onrender.com").rstrip("/")
NOME_ROBO = {1: "Robô do SNA — certificado 1: pedidos do WhatsApp; guardado para as próximas consultas",
             2: "Robô do SNA — certificado 2: Boletos e Consulta detalhada (reserva de CRLV e Multas)",
             3: "Robô do SNA — certificado 3: CRLV e Multas (reserva de Boletos e Consulta detalhada)",
             4: "Robô do SNA — certificado 4: reserva do WhatsApp; guardado para as próximas consultas"}


def _fernet():
    chave = (os.environ.get("CERT_CHAVE") or "").strip()
    if len(chave) < 20:
        return None
    import base64
    import hashlib
    from cryptography.fernet import Fernet
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(chave.encode("utf-8")).digest()))


def _s(x):
    return "" if x is None else str(x).strip()


def _hoje():
    try:
        from zoneinfo import ZoneInfo
        return datetime.now(ZoneInfo("America/Sao_Paulo")).date()
    except Exception:
        return date.today()


def _data(txt):
    """Aceita AAAA-MM-DD ou DD/MM/AAAA; devolve AAAA-MM-DD ou ''."""
    t = _s(txt)
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", t)
    if m:
        return t
    m = re.fullmatch(r"(\d{2})/(\d{2})/(\d{4})", t)
    if m:
        return f"{m.group(3)}-{m.group(2)}-{m.group(1)}"
    return ""


def _situacao(vence):
    try:
        d = date.fromisoformat(vence)
    except Exception:
        return None, "sem_data"
    dias = (d - _hoje()).days
    if dias < 0:
        return dias, "vencido"
    if dias <= 30:
        return dias, "urgente"
    if dias <= 60:
        return dias, "atencao"
    return dias, "ok"


_CACHE = {"quando": 0, "dados": None}


def certificados_do_robo():
    import time
    if _CACHE["dados"] is not None and time.time() - _CACHE["quando"] < 3600:
        return _CACHE["dados"]
    res = _certificados_do_robo()
    if not res[1]:
        _CACHE.update(quando=time.time(), dados=res)
    return res


def _certificados_do_robo():
    chave = (os.environ.get("ROBO_API_KEY") or "").strip()
    if not chave:
        return [], "ROBO_API_KEY não configurada"
    try:
        url = ROBO_URL + "/certificados?" + urllib.parse.urlencode({"chave": chave})
        with urllib.request.urlopen(url, timeout=25) as r:
            dados = json.loads(r.read().decode("utf-8") or "{}")
    except Exception as e:
        return [], f"robô não respondeu ({str(e)[:80]})"
    saida = []
    for c in dados.get("certificados") or []:
        n = c.get("certificado")
        item = {"id": f"robo{n}", "robo": True, "titular": c.get("titular") or "?", "tipo": "A1",
                "uso": NOME_ROBO.get(n, f"Robô do SNA — certificado {n}"), "obs": "",
                "vence": _data(c.get("vale_ate")) if c.get("ok") else ""}
        if not c.get("ok"):
            item["obs"] = "O robô não conseguiu abrir este certificado (senha errada ou arquivo inválido)."
        saida.append(item)
    return saida, ""


def registrar(app, db, login_required):
    with db(commit=True) as cur:
        cur.execute(SCHEMA)

    def _so_escritorio():
        return session.get("perfil") in ("admin", "funcionario")

    def _agora():
        return datetime.now().strftime("%Y-%m-%d %H:%M")

    @app.route("/certificados", methods=["GET"])
    def cert_tela():
        if "user_id" not in session:
            return redirect("/login")
        if not _so_escritorio():
            return redirect("/")
        return render_template("certificados.html")

    @app.route("/api/certificados", methods=["GET"])
    @login_required
    def cert_lista():
        if not _so_escritorio():
            return jsonify(ok=False, erro="Sem permissão"), 403
        with db() as cur:
            cur.execute("SELECT * FROM certificados ORDER BY vence, titular")
            itens = [dict(r) for r in cur.fetchall()]
        for i in itens:
            i["robo"] = False
        aviso_robo = ""
        if request.args.get("robo", "1") != "0":
            robo, aviso_robo = certificados_do_robo()
            robo = [dict(r) for r in robo]
            with db() as cur:
                cur.execute("SELECT chave, uso, obs FROM certificados_robo_info")
                info = {r["chave"]: r for r in cur.fetchall()}
            for r in robo:
                x = info.get(r["id"])
                if x:
                    r["uso"] = x["uso"] or r["uso"]
                    r["obs"] = x["obs"] or r["obs"]
            itens = robo + itens
        with db() as cur:
            cur.execute("SELECT chave FROM certificados_senha")
            com_senha = {r["chave"] for r in cur.fetchall()}
        admin = session.get("perfil") == "admin"
        for i in itens:
            i["dias"], i["situacao"] = _situacao(i.get("vence"))
            i["tem_senha"] = admin and str(i["id"]) in com_senha
        ordem = {"vencido": 0, "urgente": 1, "atencao": 2, "ok": 3, "sem_data": 4}
        itens.sort(key=lambda i: (ordem[i["situacao"]], i["dias"] if i["dias"] is not None else 99999))
        alerta = [i for i in itens if i["situacao"] in ("vencido", "urgente")]
        return jsonify(ok=True, itens=itens, aviso_robo=aviso_robo, n_alerta=len(alerta), admin=admin,
                       cripto_ok=_fernet() is not None,
                       alerta=[{"titular": i["titular"], "dias": i["dias"], "uso": i["uso"]} for i in alerta])

    def _ler_corpo():
        b = request.get_json(silent=True) or {}
        titular = re.sub(r"\s+", " ", _s(b.get("titular"))).upper()[:120]
        vence = _data(b.get("vence"))
        tipo = _s(b.get("tipo")).upper()[:10] or "A1"
        if not titular:
            return None, "Informe o titular do certificado."
        if not vence:
            return None, "Informe a data de vencimento."
        return {"titular": titular, "vence": vence, "tipo": tipo,
                "uso": _s(b.get("uso"))[:160], "obs": _s(b.get("obs"))[:400]}, None

    @app.route("/api/certificados", methods=["POST"])
    @login_required
    def cert_novo():
        if not _so_escritorio():
            return jsonify(ok=False, erro="Sem permissão"), 403
        d, erro = _ler_corpo()
        if erro:
            return jsonify(ok=False, erro=erro), 400
        with db(commit=True) as cur:
            cur.execute("""INSERT INTO certificados (titular, tipo, vence, uso, obs, criado, atualizado, quem)
                           VALUES (%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
                        (d["titular"], d["tipo"], d["vence"], d["uso"], d["obs"], _agora(), _agora(),
                         _s(session.get("user_nome"))))
            id_ = cur.fetchone()["id"]
        return jsonify(ok=True, id=id_)

    @app.route("/api/certificados/<int:id_>", methods=["PUT"])
    @login_required
    def cert_alterar(id_):
        if not _so_escritorio():
            return jsonify(ok=False, erro="Sem permissão"), 403
        d, erro = _ler_corpo()
        if erro:
            return jsonify(ok=False, erro=erro), 400
        with db(commit=True) as cur:
            cur.execute("""UPDATE certificados SET titular=%s, tipo=%s, vence=%s, uso=%s, obs=%s,
                           atualizado=%s, quem=%s WHERE id=%s""",
                        (d["titular"], d["tipo"], d["vence"], d["uso"], d["obs"], _agora(),
                         _s(session.get("user_nome")), id_))
        return jsonify(ok=True)

    def _chave_ok(cid):
        return bool(re.fullmatch(r"robo[1-9]|\d{1,12}", cid))

    @app.route("/api/certificados/<cid>/senha", methods=["GET"])
    @login_required
    def cert_ver_senha(cid):
        if session.get("perfil") != "admin":
            return jsonify(ok=False, erro="Só o administrador vê a senha."), 403
        f = _fernet()
        if not f:
            return jsonify(ok=False, erro="Falta a CERT_CHAVE no Render."), 400
        if not _chave_ok(cid):
            return jsonify(ok=False, erro="certificado inválido"), 400
        with db() as cur:
            cur.execute("SELECT cifrada FROM certificados_senha WHERE chave=%s", (cid,))
            r = cur.fetchone()
        if not r:
            return jsonify(ok=False, erro="Nenhuma senha guardada."), 404
        try:
            senha = f.decrypt(r["cifrada"].encode()).decode("utf-8")
        except Exception:
            return jsonify(ok=False, erro="Não abriu: a CERT_CHAVE do Render mudou."), 400
        resp = jsonify(ok=True, senha=senha)
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.route("/api/certificados/<cid>/senha", methods=["PUT"])
    @login_required
    def cert_gravar_senha(cid):
        if session.get("perfil") != "admin":
            return jsonify(ok=False, erro="Só o administrador grava a senha."), 403
        f = _fernet()
        if not f:
            return jsonify(ok=False, erro="Falta a CERT_CHAVE no Render — sem ela a senha não é guardada."), 400
        if not _chave_ok(cid):
            return jsonify(ok=False, erro="certificado inválido"), 400
        senha = (request.get_json(silent=True) or {}).get("senha") or ""
        with db(commit=True) as cur:
            if not senha:
                cur.execute("DELETE FROM certificados_senha WHERE chave=%s", (cid,))
            else:
                cur.execute("""INSERT INTO certificados_senha (chave, cifrada, atualizado) VALUES (%s,%s,%s)
                               ON CONFLICT (chave) DO UPDATE SET cifrada=EXCLUDED.cifrada, atualizado=EXCLUDED.atualizado""",
                            (cid, f.encrypt(senha.encode("utf-8")).decode(), _agora()))
        return jsonify(ok=True)

    @app.route("/api/certificados/<cid>/info", methods=["PUT"])
    @login_required
    def cert_robo_info(cid):
        """Anotação de para que serve cada certificado do robô (Usado para / Observação)."""
        if not _so_escritorio():
            return jsonify(ok=False, erro="Sem permissão"), 403
        if not re.fullmatch(r"robo[1-9]", cid):
            return jsonify(ok=False, erro="certificado inválido"), 400
        b = request.get_json(silent=True) or {}
        uso, obs = _s(b.get("uso"))[:300], _s(b.get("obs"))[:400]
        with db(commit=True) as cur:
            cur.execute("""INSERT INTO certificados_robo_info (chave, uso, obs, atualizado, quem) VALUES (%s,%s,%s,%s,%s)
                           ON CONFLICT (chave) DO UPDATE SET uso=EXCLUDED.uso, obs=EXCLUDED.obs,
                           atualizado=EXCLUDED.atualizado, quem=EXCLUDED.quem""",
                        (cid, uso, obs, _agora(), _s(session.get("user_nome"))))
        return jsonify(ok=True, id=cid)

    @app.route("/api/certificados/<int:id_>", methods=["DELETE"])
    @login_required
    def cert_apagar(id_):
        if session.get("perfil") != "admin":
            return jsonify(ok=False, erro="Só o administrador apaga."), 403
        with db(commit=True) as cur:
            cur.execute("DELETE FROM certificados WHERE id=%s", (id_,))
            cur.execute("DELETE FROM certificados_senha WHERE chave=%s", (str(id_),))
        return jsonify(ok=True)
