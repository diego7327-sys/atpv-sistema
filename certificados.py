"""
certificados.py - controle de vencimento dos certificados digitais do escritório.

Pedido do Diego (04/12/2026): ver quando cada certificado vence e quando renovar/trocar.
  - Os certificados do ROBÔ do SNA (robo-detran) aparecem sozinhos: o sistema pergunta ao robô
    (rota /certificados, com a ROBO_API_KEY) o titular e a validade. Não vem senha nem arquivo.
  - Os dos funcionários (cada um tem o seu) são cadastrados à mão: titular, tipo, vencimento, uso.
  - Aviso: vermelho se vencido ou faltando 30 dias ou menos; amarelo até 60 dias.
  - Loja (perfil "empresa") não vê esta tela.

Rotas:
  GET    /certificados              -> a tela
  GET    /api/certificados          -> lista (cadastrados + os do robô) e quantos estão para vencer
  POST   /api/certificados          -> cadastra   {titular, tipo, vence (AAAA-MM-DD), uso, obs}
  PUT    /api/certificados/<id>     -> altera
  DELETE /api/certificados/<id>     -> apaga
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
"""
ROBO_URL = (os.environ.get("ROBO_URL") or "https://robo-detran.onrender.com").rstrip("/")
NOME_ROBO = {1: "Robô do SNA — certificado 1 (principal)", 2: "Robô do SNA — certificado 2 (reserva)"}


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
            itens = robo + itens
        for i in itens:
            i["dias"], i["situacao"] = _situacao(i.get("vence"))
        ordem = {"vencido": 0, "urgente": 1, "atencao": 2, "ok": 3, "sem_data": 4}
        itens.sort(key=lambda i: (ordem[i["situacao"]], i["dias"] if i["dias"] is not None else 99999))
        alerta = [i for i in itens if i["situacao"] in ("vencido", "urgente")]
        return jsonify(ok=True, itens=itens, aviso_robo=aviso_robo, n_alerta=len(alerta),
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

    @app.route("/api/certificados/<int:id_>", methods=["DELETE"])
    @login_required
    def cert_apagar(id_):
        if session.get("perfil") != "admin":
            return jsonify(ok=False, erro="Só o administrador apaga."), 403
        with db(commit=True) as cur:
            cur.execute("DELETE FROM certificados WHERE id=%s", (id_,))
        return jsonify(ok=True)
