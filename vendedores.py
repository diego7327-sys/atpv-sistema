"""
vendedores.py - cadastro dos vendedores de cada loja parceira (Autoeste, Tecar, ...).

Pedido do Diego (05/12/2026):
  - Os documentos (CRLV-e e, depois, as consultas) vão para o e-mail do vendedor que pediu.
  - Só o Diego (admin) cadastra, altera e tira vendedor. A loja só vê a lista de nomes para escolher.
  - Na tela "Emitir CRLV" o vendedor escolhe o nome dele numa lista (não digita e-mail).

Lista inicial (05/12/2026), conferida pelo Diego no e-mail dele. Entra uma vez só, quando a loja
existe no cadastro de empresas; depois disso quem manda é a tela /vendedores.

Rotas:
  GET    /vendedores               -> tela (só admin)
  GET    /api/vendedores           -> loja: [{id, nome}] dela;  escritório: todos com e-mail e loja
  POST   /api/vendedores           -> (admin) {empresa_id, nome, email}
  PUT    /api/vendedores/<id>      -> (admin) {nome, email, ativo}
  DELETE /api/vendedores/<id>      -> (admin)
"""
from datetime import datetime

from flask import jsonify, request, session, render_template, redirect

import email_envio

SCHEMA = """
CREATE TABLE IF NOT EXISTS vendedores (
    id          BIGSERIAL PRIMARY KEY,
    empresa_id  TEXT NOT NULL,
    nome        TEXT NOT NULL,
    email       TEXT DEFAULT '',
    ativo       BOOLEAN DEFAULT TRUE,
    criado      TEXT DEFAULT '',
    atualizado  TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS vendedores_emp_idx ON vendedores (empresa_id);
CREATE TABLE IF NOT EXISTS vendedores_semente (
    chave  TEXT PRIMARY KEY,
    feito  TEXT DEFAULT ''
);
"""

# loja (trecho do nome no cadastro de empresas) -> [(nome que aparece, e-mail)]
SEMENTE = {
    "autoeste": ("@autoestefiat.com.br", [
        ("Adriele", "adriele.linhares"), ("Aline Moura", "aline.moura"), ("Aline Tairine", "aline.tairine"),
        ("Ana Paula", "anapaula.ribeiro"), ("Andressa", "andressa.martins"), ("Bruno Moreira", "bruno.moreira"),
        ("Camila", "camila.fernandes"), ("Cíntia", "cintia.pereira"), ("Danilo", "danilo.bento"),
        ("Fabiane", "fabiane.kelly"), ("Frederico", "frederico.santana"), ("Gabriel Oliveira", "gabriel.oliveira"),
        ("Gabriel Vieira", "gabriel.vieira"), ("Heine", "heine"), ("Josué", "josue"),
        ("Juliana", "juliana.ribeiro"), ("Lucas", "lucas.arruda"), ("Rodrigo", "rodrigo.vilela"),
        ("Ruth", "ruth.oliveira"), ("Thais Lima", "thais.lima"), ("Thais Rodrigues", "thais.rodrigues"),
    ]),
    "tecar": ("@tecar.com.br", [
        ("Alan", "alan.pietrani"), ("Anderson", "anderson.cianca"), ("Christiane", "christiane.ss"),
        ("Clemir", "clemir.paula"), ("Cristiane Sales", "cristiane.sales"), ("Deliane", "deliane.felix"),
        ("Fernanda", "fernanda.thomaz"), ("Joice", "joice.ss"), ("Luana", "luana.pf"),
        ("Valdemir", "valdemir.jma"), ("Wagner", "wagner.ferreira"),
    ]),
}


def _agora():
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def _limpo(s, n=80):
    return " ".join(str(s or "").split())[:n]


def semear(db):
    """Coloca a lista inicial de cada loja uma única vez (se a loja já existir em 'empresas')."""
    with db(commit=True) as cur:
        for trecho, (dominio, pessoas) in SEMENTE.items():
            cur.execute("SELECT 1 FROM vendedores_semente WHERE chave = %s", (trecho,))
            if cur.fetchone():
                continue
            cur.execute("SELECT id FROM empresas WHERE nome ILIKE %s ORDER BY id LIMIT 1", ("%" + trecho + "%",))
            e = cur.fetchone()
            if not e:
                continue
            for nome, usuario in pessoas:
                cur.execute("""INSERT INTO vendedores (empresa_id, nome, email, ativo, criado, atualizado)
                               VALUES (%s,%s,%s,TRUE,%s,%s)""",
                            (str(e["id"]), nome, usuario + dominio, _agora(), _agora()))
            cur.execute("INSERT INTO vendedores_semente (chave, feito) VALUES (%s,%s)", (trecho, _agora()))


def do_vendedor(db, vid, empresa_id=None):
    """Vendedor ativo pelo id (e, se informado, da loja certa). None se não achar."""
    try:
        vid = int(vid)
    except (TypeError, ValueError):
        return None
    with db() as cur:
        cur.execute("SELECT * FROM vendedores WHERE id = %s AND ativo", (vid,))
        v = cur.fetchone()
    if not v or (empresa_id is not None and str(v["empresa_id"]) != str(empresa_id)):
        return None
    return v


def registrar(app, db, login_required):
    with db(commit=True) as cur:
        cur.execute(SCHEMA)
    try:
        semear(db)
    except Exception as e:
        print("vendedores: lista inicial não entrou:", e)

    def _admin():
        return session.get("perfil") == "admin"

    @app.route("/vendedores", methods=["GET"])
    def vend_tela():
        if "user_id" not in session:
            return redirect("/login")
        if not _admin():
            return redirect("/")
        return render_template("vendedores.html")

    @app.route("/api/vendedores", methods=["GET"])
    @login_required
    def vend_lista():
        perfil = session.get("perfil")
        with db() as cur:
            if perfil == "empresa":
                cur.execute("""SELECT id, nome FROM vendedores WHERE empresa_id = %s AND ativo
                               ORDER BY lower(nome)""", (str(session.get("empresa_id")),))
                return jsonify(ok=True, itens=cur.fetchall())
            cur.execute("SELECT id, nome FROM empresas ORDER BY nome")
            lojas = cur.fetchall()
            mapa = {str(l["id"]): l["nome"] for l in lojas}
            todos = _admin() and request.args.get("todos") == "1"
            cur.execute(f"""SELECT id, empresa_id, nome, email, ativo FROM vendedores
                            {'' if todos else 'WHERE ativo'} ORDER BY lower(nome)""")
            itens = []
            for v in cur.fetchall():
                v = dict(v)
                v["loja"] = mapa.get(str(v["empresa_id"]), "(loja apagada)")
                itens.append(v)
        return jsonify(ok=True, itens=itens, lojas=[{"id": str(l["id"]), "nome": l["nome"]} for l in lojas],
                       admin=_admin(), email_ok=email_envio.configurado())

    def _dados(b, parcial=False):
        nome = _limpo(b.get("nome"))
        email = _limpo(b.get("email"), 120).lower()
        if not parcial or "nome" in b:
            if not nome:
                return None, "Informe o nome."
        if not parcial or "email" in b:
            if not email_envio.email_valido(email):
                return None, "E-mail inválido."
        return {"nome": nome, "email": email}, ""

    @app.route("/api/vendedores", methods=["POST"])
    @login_required
    def vend_novo():
        if not _admin():
            return jsonify(ok=False, erro="Só o administrador cadastra vendedor."), 403
        b = request.get_json(silent=True) or {}
        d, erro = _dados(b)
        if erro:
            return jsonify(ok=False, erro=erro), 400
        emp = str(b.get("empresa_id") or "")
        with db(commit=True) as cur:
            cur.execute("SELECT 1 FROM empresas WHERE id::text = %s", (emp,))
            if not cur.fetchone():
                return jsonify(ok=False, erro="Escolha a loja."), 400
            cur.execute("""INSERT INTO vendedores (empresa_id, nome, email, ativo, criado, atualizado)
                           VALUES (%s,%s,%s,TRUE,%s,%s) RETURNING id""",
                        (emp, d["nome"], d["email"], _agora(), _agora()))
            vid = cur.fetchone()["id"]
        return jsonify(ok=True, id=vid)

    @app.route("/api/vendedores/<int:vid>", methods=["PUT"])
    @login_required
    def vend_altera(vid):
        if not _admin():
            return jsonify(ok=False, erro="Só o administrador altera vendedor."), 403
        b = request.get_json(silent=True) or {}
        d, erro = _dados(b, parcial=True)
        if erro:
            return jsonify(ok=False, erro=erro), 400
        sets, par = [], []
        if "nome" in b:
            sets.append("nome = %s"); par.append(d["nome"])
        if "email" in b:
            sets.append("email = %s"); par.append(d["email"])
        if "ativo" in b:
            sets.append("ativo = %s"); par.append(bool(b.get("ativo")))
        if "empresa_id" in b and b.get("empresa_id"):
            sets.append("empresa_id = %s"); par.append(str(b["empresa_id"]))
        if not sets:
            return jsonify(ok=True)
        sets.append("atualizado = %s"); par.append(_agora())
        with db(commit=True) as cur:
            cur.execute(f"UPDATE vendedores SET {', '.join(sets)} WHERE id = %s", par + [vid])
        return jsonify(ok=True)

    @app.route("/api/vendedores/<int:vid>", methods=["DELETE"])
    @login_required
    def vend_apaga(vid):
        if not _admin():
            return jsonify(ok=False, erro="Só o administrador tira vendedor."), 403
        with db(commit=True) as cur:
            cur.execute("DELETE FROM vendedores WHERE id = %s", (vid,))
        return jsonify(ok=True)
