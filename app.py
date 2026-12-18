from flask import Flask, render_template, request, jsonify, session, redirect, url_for
from werkzeug.security import generate_password_hash, check_password_hash
import json, os, re, secrets, time
import urllib.request, urllib.error
from datetime import datetime
from functools import wraps
from contextlib import contextmanager
import psycopg2
from psycopg2.extras import RealDictCursor, Json
from psycopg2 import pool as pgpool

app = Flask(__name__)
app.secret_key = os.environ.get('SECRET_KEY', 'atpv-diego-2670-secret-key-fixo')
app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'
app.config['SESSION_COOKIE_SECURE'] = False
app.config['PERMANENT_SESSION_LIFETIME'] = 86400
app.config['SESSION_COOKIE_HTTPONLY'] = True

def _env(nome, padrao=''):
    """Le a variavel ja sem espacos, aspas ou quebras de linha — colar o
    valor no painel costuma trazer esse lixo junto e derruba a requisicao."""
    return (os.environ.get(nome, padrao) or '').strip().strip('"').strip("'").strip()

# ── ZAPSIGN (assinatura eletrônica) ───────────────────────────
ZAPSIGN_TOKEN = _env('ZAPSIGN_TOKEN')
ZAPSIGN_API   = _env('ZAPSIGN_API', 'https://api.zapsign.com.br/api/v1')

# ── ALERTAS (Telegram) ────────────────────────────────────────
TELEGRAM_TOKEN   = _env('TELEGRAM_TOKEN')
TELEGRAM_CHAT_ID = _env('TELEGRAM_CHAT_ID')
ALERTA_CHAVE     = _env('ALERTA_CHAVE')

# ── AMBIENTE DE TESTE ─────────────────────────────────────────
# MODO_TESTE=1 no Render de teste: mostra a faixa "AMBIENTE DE TESTE" no topo
MODO_TESTE = _env('MODO_TESTE') in ('1', 'true', 'sim')

# ── BANCO DE DADOS ────────────────────────────────────────────
DATABASE_URL = os.environ.get('DATABASE_URL', '')
HIST_PAGINA  = int(os.environ.get('HIST_PAGINA', '100'))

_POOL = None

def _get_pool():
    """Pool de conexões — evita abrir uma conexão nova (e um handshake
    TLS com o Neon) a cada requisição."""
    global _POOL
    if _POOL is None and DATABASE_URL:
        _POOL = pgpool.ThreadedConnectionPool(1, 8, DATABASE_URL,
                                              cursor_factory=RealDictCursor)
    return _POOL

_ULTIMO_USO = {}          # id(conexão) -> quando foi usada pela última vez

def _conn_viva(p):
    """Pega uma conexão do pool que esteja viva. O Neon derruba conexões paradas
    (o banco "dorme"); sem isto a 1ª requisição depois de um tempo dava
    'SSL error: unexpected eof while reading'."""
    for _ in range(3):
        conn = p.getconn()
        parada = time.time() - _ULTIMO_USO.get(id(conn), 0) > 60
        if not conn.closed and not parada:
            return conn
        if not conn.closed:
            try:
                with conn.cursor() as c:
                    c.execute("SELECT 1")
                conn.rollback()
                return conn
            except Exception:
                pass
        p.putconn(conn, close=True)          # descarta a morta; o pool abre outra
    return p.getconn()

@contextmanager
def db(commit=False):
    """Abre cursor, devolve a conexão ao pool no fim, sempre."""
    p = _get_pool()
    if p is None:
        raise RuntimeError("DATABASE_URL não configurada")
    conn = _conn_viva(p)
    morta = False
    try:
        cur = conn.cursor()
        yield cur
        if commit:
            conn.commit()
        cur.close()
    except Exception as e:
        morta = conn.closed or isinstance(e, (psycopg2.OperationalError, psycopg2.InterfaceError))
        if not morta:
            try:
                conn.rollback()
            except Exception:
                morta = True
        raise
    finally:
        _ULTIMO_USO[id(conn)] = time.time()
        p.putconn(conn, close=morta)

SCHEMA = """
CREATE TABLE IF NOT EXISTS empresas (
    id          TEXT PRIMARY KEY,
    nome        TEXT NOT NULL,
    cnpj        TEXT DEFAULT '',
    contato     TEXT DEFAULT '',
    tel         TEXT DEFAULT '',
    email       TEXT DEFAULT '',
    criado      TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS usuarios (
    id            TEXT PRIMARY KEY,
    nome          TEXT DEFAULT '',
    login         TEXT NOT NULL,
    senha         TEXT NOT NULL,
    perfil        TEXT DEFAULT 'funcionario',
    empresa_id    TEXT,
    ativo         BOOLEAN DEFAULT TRUE,
    ver_relatorio BOOLEAN DEFAULT FALSE,
    criado        TEXT DEFAULT ''
);
CREATE UNIQUE INDEX IF NOT EXISTS usuarios_login_uniq ON usuarios (lower(login));

CREATE TABLE IF NOT EXISTS pessoas (
    id         BIGSERIAL PRIMARY KEY,
    nome       TEXT DEFAULT '',
    cpf        TEXT DEFAULT '',
    rg         TEXT DEFAULT '',
    rg_org     TEXT DEFAULT '',
    nasc       TEXT DEFAULT '',
    ecivil     TEXT DEFAULT '',
    endereco   TEXT DEFAULT '',
    bairro     TEXT DEFAULT '',
    cidade     TEXT DEFAULT '',
    cep        TEXT DEFAULT '',
    cel        TEXT DEFAULT '',
    email      TEXT DEFAULT '',
    atualizado TEXT DEFAULT ''
);
CREATE UNIQUE INDEX IF NOT EXISTS pessoas_cpf_uniq ON pessoas (cpf) WHERE cpf <> '';
CREATE INDEX IF NOT EXISTS pessoas_nome_idx ON pessoas (lower(nome));

CREATE TABLE IF NOT EXISTS veiculos (
    id         BIGSERIAL PRIMARY KEY,
    placa      TEXT NOT NULL UNIQUE,
    chassi     TEXT DEFAULT '',
    modelo     TEXT DEFAULT '',
    ano        TEXT DEFAULT '',
    atualizado TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS veiculos_modelo_idx ON veiculos (lower(modelo));

CREATE TABLE IF NOT EXISTS contratantes (
    id         BIGSERIAL PRIMARY KEY,
    nome       TEXT NOT NULL,
    cpf        TEXT DEFAULT '',
    tipo       TEXT DEFAULT '',
    tel        TEXT DEFAULT '',
    pgto       TEXT DEFAULT '',
    atualizado TEXT DEFAULT ''
);
CREATE UNIQUE INDEX IF NOT EXISTS contratantes_cpf_uniq ON contratantes (cpf) WHERE cpf <> '';
CREATE INDEX IF NOT EXISTS contratantes_nome_idx ON contratantes (lower(nome));

CREATE TABLE IF NOT EXISTS atendimentos (
    id               BIGSERIAL PRIMARY KEY,
    criado           TIMESTAMPTZ DEFAULT NOW(),
    data             TEXT DEFAULT '',
    nome             TEXT DEFAULT '',
    placa            TEXT DEFAULT '',
    modelo           TEXT DEFAULT '',
    vendedor_nome    TEXT DEFAULT '',
    chassi           TEXT DEFAULT '',
    contratante_nome TEXT DEFAULT '',
    contratante_cpf  TEXT DEFAULT '',
    contratante_tipo TEXT DEFAULT '',
    ct_pgto          TEXT DEFAULT '',
    valor_cobrado    TEXT DEFAULT '',
    status_pgto      TEXT DEFAULT 'pendente',
    obs              TEXT DEFAULT '',
    obs_fin          TEXT DEFAULT '',
    user_id          TEXT DEFAULT '',
    user_nome        TEXT DEFAULT '',
    perfil           TEXT DEFAULT '',
    empresa_id       TEXT,
    assinatura_token TEXT DEFAULT '',
    assinatura_url   TEXT DEFAULT '',
    snap             JSONB NOT NULL DEFAULT '{}'::jsonb
);
CREATE INDEX IF NOT EXISTS atend_criado_idx  ON atendimentos (criado DESC, id DESC);
CREATE INDEX IF NOT EXISTS atend_empresa_idx ON atendimentos (empresa_id);
CREATE INDEX IF NOT EXISTS atend_nome_idx    ON atendimentos (lower(nome));
CREATE INDEX IF NOT EXISTS atend_placa_idx   ON atendimentos (lower(placa));

CREATE TABLE IF NOT EXISTS cofre (
    id        BIGSERIAL PRIMARY KEY,
    descricao TEXT DEFAULT '',
    valor     TEXT DEFAULT '',
    criado    TIMESTAMPTZ DEFAULT NOW()
);

ALTER TABLE IF EXISTS atendimentos ADD COLUMN IF NOT EXISTS assinatura_status  TEXT DEFAULT '';
ALTER TABLE IF EXISTS atendimentos ADD COLUMN IF NOT EXISTS assinatura_arquivo TEXT DEFAULT '';
ALTER TABLE IF EXISTS atendimentos ADD COLUMN IF NOT EXISTS assinatura_em      TIMESTAMPTZ;
ALTER TABLE IF EXISTS atendimentos ADD COLUMN IF NOT EXISTS assinatura_nome    TEXT DEFAULT '';
ALTER TABLE IF EXISTS atendimentos ADD COLUMN IF NOT EXISTS assinatura_nivel   TEXT DEFAULT '';
-- link do cliente: 'aguardando' = preenchido pelo cliente, falta o escritório conferir; 'conferido' depois
ALTER TABLE IF EXISTS atendimentos ADD COLUMN IF NOT EXISTS origem       TEXT DEFAULT '';
ALTER TABLE IF EXISTS atendimentos ADD COLUMN IF NOT EXISTS conferencia  TEXT DEFAULT '';
CREATE INDEX IF NOT EXISTS atend_assin_idx ON atendimentos (assinatura_token) WHERE assinatura_token <> '';

CREATE TABLE IF NOT EXISTS processos (
    id               BIGSERIAL PRIMARY KEY,
    criado           TIMESTAMPTZ DEFAULT NOW(),
    atualizado       TIMESTAMPTZ DEFAULT NOW(),
    tipo             TEXT DEFAULT 'multa',
    cliente_nome     TEXT DEFAULT '',
    cliente_cpf      TEXT DEFAULT '',
    cliente_tel      TEXT DEFAULT '',
    placa            TEXT DEFAULT '',
    ait              TEXT DEFAULT '',
    orgao            TEXT DEFAULT '',
    infracao         TEXT DEFAULT '',
    fase             TEXT DEFAULT 'defesa_previa',
    data_notificacao DATE,
    prazo_dias       INTEGER DEFAULT 30,
    prazo_final      DATE,
    protocolo        TEXT DEFAULT '',
    data_protocolo   DATE,
    status           TEXT DEFAULT 'a_protocolar',
    resultado        TEXT DEFAULT '',
    valor_servico    TEXT DEFAULT '',
    status_pgto      TEXT DEFAULT 'pendente',
    obs              TEXT DEFAULT '',
    user_id          TEXT DEFAULT '',
    user_nome        TEXT DEFAULT '',
    empresa_id       TEXT
);
CREATE INDEX IF NOT EXISTS proc_prazo_idx   ON processos (prazo_final);
CREATE INDEX IF NOT EXISTS proc_status_idx  ON processos (status);
CREATE INDEX IF NOT EXISTS proc_cliente_idx ON processos (lower(cliente_nome));
CREATE INDEX IF NOT EXISTS proc_placa_idx   ON processos (lower(placa));

CREATE TABLE IF NOT EXISTS processo_andamentos (
    id          BIGSERIAL PRIMARY KEY,
    processo_id BIGINT REFERENCES processos(id) ON DELETE CASCADE,
    quando      TIMESTAMPTZ DEFAULT NOW(),
    descricao   TEXT DEFAULT '',
    usuario     TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS andam_proc_idx ON processo_andamentos (processo_id, id);

CREATE TABLE IF NOT EXISTS config (
    chave      TEXT PRIMARY KEY,
    valor      TEXT DEFAULT '',
    atualizado TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS migracoes (
    nome     TEXT PRIMARY KEY,
    aplicada TIMESTAMPTZ DEFAULT NOW()
);

-- AGENDA DE PRAZOS: lembretes por data (olhar processo, informar protocolo...)
CREATE TABLE IF NOT EXISTS agenda (
    id            BIGSERIAL PRIMARY KEY,
    criado        TIMESTAMPTZ DEFAULT NOW(),
    atualizado    TIMESTAMPTZ DEFAULT NOW(),
    os            TEXT DEFAULT '',
    tipo          TEXT DEFAULT '',
    cliente_nome  TEXT DEFAULT '',
    cliente_tel   TEXT DEFAULT '',
    processo      TEXT DEFAULT '',
    resp_nome     TEXT DEFAULT '',
    resp_tel      TEXT DEFAULT '',
    quem          TEXT DEFAULT 'cli',
    acao          TEXT DEFAULT '',
    data          DATE NOT NULL,
    obs           TEXT DEFAULT '',
    feito         BOOLEAN DEFAULT FALSE,
    feito_em      TIMESTAMPTZ,
    feito_por     TEXT DEFAULT '',
    user_nome     TEXT DEFAULT '',
    empresa_id    TEXT
);
CREATE INDEX IF NOT EXISTS agenda_data_idx  ON agenda (data);
CREATE INDEX IF NOT EXISTS agenda_feito_idx ON agenda (feito, data);
CREATE INDEX IF NOT EXISTS agenda_os_idx    ON agenda (os);
ALTER TABLE IF EXISTS agenda ADD COLUMN IF NOT EXISTS protocolo TEXT DEFAULT '';
ALTER TABLE IF EXISTS agenda ADD COLUMN IF NOT EXISTS os_id BIGINT;
ALTER TABLE IF EXISTS agenda ADD COLUMN IF NOT EXISTS placa TEXT DEFAULT '';
ALTER TABLE IF EXISTS agenda ADD COLUMN IF NOT EXISTS cliente_cpf TEXT DEFAULT '';
ALTER TABLE IF EXISTS agenda ADD COLUMN IF NOT EXISTS data_protocolo TEXT DEFAULT '';
ALTER TABLE IF EXISTS agenda ADD COLUMN IF NOT EXISTS data_vencimento TEXT DEFAULT '';
ALTER TABLE IF EXISTS agenda ADD COLUMN IF NOT EXISTS orgao TEXT DEFAULT '';
ALTER TABLE IF EXISTS agenda ADD COLUMN IF NOT EXISTS aits TEXT DEFAULT '';
ALTER TABLE IF EXISTS agenda ADD COLUMN IF NOT EXISTS cli_sexo TEXT DEFAULT '';
ALTER TABLE IF EXISTS agenda ADD COLUMN IF NOT EXISTS cli_rg TEXT DEFAULT '';
ALTER TABLE IF EXISTS agenda ADD COLUMN IF NOT EXISTS cli_rg_org TEXT DEFAULT '';
ALTER TABLE IF EXISTS agenda ADD COLUMN IF NOT EXISTS cli_cnh TEXT DEFAULT '';
ALTER TABLE IF EXISTS agenda ADD COLUMN IF NOT EXISTS cli_cnh_uf TEXT DEFAULT '';
ALTER TABLE IF EXISTS agenda ADD COLUMN IF NOT EXISTS cli_cep TEXT DEFAULT '';
ALTER TABLE IF EXISTS agenda ADD COLUMN IF NOT EXISTS cli_end TEXT DEFAULT '';
ALTER TABLE IF EXISTS agenda ADD COLUMN IF NOT EXISTS cli_num TEXT DEFAULT '';
ALTER TABLE IF EXISTS agenda ADD COLUMN IF NOT EXISTS cli_compl TEXT DEFAULT '';
ALTER TABLE IF EXISTS agenda ADD COLUMN IF NOT EXISTS cli_bairro TEXT DEFAULT '';
ALTER TABLE IF EXISTS agenda ADD COLUMN IF NOT EXISTS cli_cidade TEXT DEFAULT '';
ALTER TABLE IF EXISTS agenda ADD COLUMN IF NOT EXISTS cli_email TEXT DEFAULT '';
ALTER TABLE IF EXISTS agenda ADD COLUMN IF NOT EXISTS pesq_auto BOOLEAN DEFAULT FALSE;
ALTER TABLE IF EXISTS agenda ADD COLUMN IF NOT EXISTS pesq_freq TEXT DEFAULT '';
ALTER TABLE IF EXISTS agenda ADD COLUMN IF NOT EXISTS pesq_proxima TEXT DEFAULT '';
ALTER TABLE IF EXISTS agenda ADD COLUMN IF NOT EXISTS pesq_ultima TEXT DEFAULT '';
ALTER TABLE IF EXISTS agenda ADD COLUMN IF NOT EXISTS pesq_resultado TEXT DEFAULT '';
ALTER TABLE IF EXISTS agenda ADD COLUMN IF NOT EXISTS assinatura_token TEXT DEFAULT '';
ALTER TABLE IF EXISTS agenda ADD COLUMN IF NOT EXISTS assinatura_url TEXT DEFAULT '';
ALTER TABLE IF EXISTS agenda ADD COLUMN IF NOT EXISTS assinatura_status TEXT DEFAULT '';
ALTER TABLE IF EXISTS agenda ADD COLUMN IF NOT EXISTS finalizado BOOLEAN DEFAULT FALSE;
ALTER TABLE IF EXISTS agenda ADD COLUMN IF NOT EXISTS finalizado_em TIMESTAMPTZ;
ALTER TABLE IF EXISTS agenda ADD COLUMN IF NOT EXISTS finalizado_por TEXT DEFAULT '';
ALTER TABLE IF EXISTS agenda ADD COLUMN IF NOT EXISTS resultado TEXT DEFAULT '';
ALTER TABLE IF EXISTS agenda ADD COLUMN IF NOT EXISTS finalizado_junto BIGINT;
ALTER TABLE IF EXISTS agenda ADD COLUMN IF NOT EXISTS fases TEXT DEFAULT '[]';
ALTER TABLE IF EXISTS agenda ADD COLUMN IF NOT EXISTS tese TEXT DEFAULT '';
"""

def _ler_blob(cur, chave):
    """Lê uma chave do formato antigo (tabela 'dados' com JSON em texto)."""
    cur.execute("SELECT to_regclass('public.dados') AS t")
    if not cur.fetchone()['t']:
        return []
    cur.execute("SELECT valor FROM dados WHERE chave = %s", (chave,))
    row = cur.fetchone()
    if not row:
        return []
    try:
        d = json.loads(row['valor'])
        return d if isinstance(d, list) else []
    except Exception:
        return []

def _data_br(txt):
    """'25/09/2026 10:30' -> datetime. Devolve None se não der para ler."""
    if not txt:
        return None
    for fmt in ("%d/%m/%Y %H:%M", "%d/%m/%Y"):
        try:
            return datetime.strptime(str(txt).strip(), fmt)
        except ValueError:
            continue
    return None

def _sim_nao(v, padrao=True):
    if isinstance(v, bool): return v
    if v is None: return padrao
    return str(v).lower() in ('true', '1', 'sim')

def migrar_do_blob(cur):
    """Copia os dados do formato antigo para as tabelas novas.
    Roda uma única vez; a tabela 'dados' NÃO é apagada — fica como backup."""
    cur.execute("SELECT 1 FROM migracoes WHERE nome = 'normalizacao_v1'")
    if cur.fetchone():
        return None

    contagem = {}

    for e in _ler_blob(cur, "empresas"):
        cur.execute("""INSERT INTO empresas (id,nome,cnpj,contato,tel,email,criado)
                       VALUES (%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (id) DO NOTHING""",
                    (str(e.get("id") or secrets.token_hex(8)), e.get("nome",""), e.get("cnpj",""),
                     e.get("contato",""), e.get("tel",""), e.get("email",""), e.get("criado","")))
    contagem['empresas'] = cur.rowcount if cur.rowcount and cur.rowcount > 0 else len(_ler_blob(cur,"empresas"))

    for u in _ler_blob(cur, "usuarios"):
        if not u.get("login") or not u.get("senha"):
            continue
        cur.execute("""INSERT INTO usuarios (id,nome,login,senha,perfil,empresa_id,ativo,ver_relatorio,criado)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)
                       ON CONFLICT (lower(login)) DO NOTHING""",
                    (str(u.get("id") or secrets.token_hex(8)), u.get("nome",""), u.get("login"),
                     u.get("senha"), u.get("perfil","funcionario"), u.get("empresa_id"),
                     _sim_nao(u.get("ativo"), True), _sim_nao(u.get("ver_relatorio"), False),
                     u.get("criado","")))
    contagem['usuarios'] = len(_ler_blob(cur, "usuarios"))

    for p in _ler_blob(cur, "pessoas"):
        cur.execute("""INSERT INTO pessoas (nome,cpf,rg,rg_org,nasc,ecivil,endereco,bairro,cidade,cep,cel,email,atualizado)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                       ON CONFLICT (cpf) WHERE cpf <> '' DO NOTHING""",
                    (p.get("nome",""), p.get("cpf",""), p.get("rg",""), p.get("rg_org",""),
                     p.get("nasc",""), p.get("ecivil",""), p.get("end",""), p.get("bairro",""),
                     p.get("cidade",""), p.get("cep",""), p.get("cel",""), p.get("email",""),
                     p.get("atualizado","")))
    contagem['pessoas'] = len(_ler_blob(cur, "pessoas"))

    for v in _ler_blob(cur, "veiculos"):
        if not v.get("placa"):
            continue
        cur.execute("""INSERT INTO veiculos (placa,chassi,modelo,ano,atualizado)
                       VALUES (%s,%s,%s,%s,%s) ON CONFLICT (placa) DO NOTHING""",
                    (v.get("placa","").upper(), v.get("chassi",""), v.get("modelo",""),
                     v.get("ano",""), v.get("atualizado","")))
    contagem['veiculos'] = len(_ler_blob(cur, "veiculos"))

    for c in _ler_blob(cur, "contratantes"):
        if not c.get("nome"):
            continue
        cur.execute("""INSERT INTO contratantes (nome,cpf,tipo,tel,pgto,atualizado)
                       VALUES (%s,%s,%s,%s,%s,%s)
                       ON CONFLICT (cpf) WHERE cpf <> '' DO NOTHING""",
                    (c.get("nome"), c.get("cpf",""), c.get("tipo",""), c.get("tel",""),
                     c.get("pgto",""), c.get("atualizado","")))
    contagem['contratantes'] = len(_ler_blob(cur, "contratantes"))

    for c in _ler_blob(cur, "cofre"):
        cur.execute("INSERT INTO cofre (descricao,valor) VALUES (%s,%s)",
                    (c.get("desc",""), c.get("val","")))
    contagem['cofre'] = len(_ler_blob(cur, "cofre"))

    # Histórico: o mais antigo entra primeiro, para que os IDs cresçam
    # na mesma ordem cronológica da lista antiga.
    hist = _ler_blob(cur, "historico")
    for h in reversed(hist):
        snap = h.get("snap") or {}
        cur.execute("""INSERT INTO atendimentos
            (criado,data,nome,placa,modelo,vendedor_nome,chassi,contratante_nome,contratante_cpf,
             contratante_tipo,ct_pgto,valor_cobrado,status_pgto,obs,obs_fin,
             user_id,user_nome,perfil,empresa_id,snap)
            VALUES (COALESCE(%s, NOW()),%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            (_data_br(h.get("data")),
             h.get("data",""), h.get("nome",""), h.get("placa",""), h.get("modelo",""),
             snap.get("v_nome",""), snap.get("ve_chassi",""),
             h.get("contratante_nome",""), h.get("contratante_cpf",""),
             h.get("contratante_tipo",""), h.get("ct_pgto",""),
             h.get("valor_cobrado",""), h.get("status_pgto","pendente"),
             h.get("obs",""), h.get("obs_fin",""),
             str(h.get("user_id") or ""), h.get("user_nome",""), h.get("perfil",""),
             h.get("empresa_id"), Json(snap)))
    contagem['atendimentos'] = len(hist)

    cur.execute("INSERT INTO migracoes (nome) VALUES ('normalizacao_v1')")
    return contagem

def init_db():
    with db(commit=True) as cur:
        # O Render pode subir vários processos ao mesmo tempo. Este cadeado
        # garante que só um crie as tabelas e migre; os outros esperam e,
        # ao entrar, já encontram a migração marcada como feita.
        cur.execute("SELECT pg_advisory_xact_lock(918273645)")
        cur.execute(SCHEMA)
        resultado = migrar_do_blob(cur)
        if resultado:
            print("Migração normalizacao_v1 concluída:", resultado)
        # Admin padrão, só se não houver nenhum usuário
        cur.execute("SELECT COUNT(*) AS n FROM usuarios")
        if cur.fetchone()['n'] == 0:
            senha_inicial = os.environ.get('ADMIN_SENHA_INICIAL', 'diego2670')
            cur.execute("""INSERT INTO usuarios (id,nome,login,senha,perfil,ativo,criado)
                           VALUES ('1','Diego Caetano','diego',%s,'admin',TRUE,%s)""",
                        (generate_password_hash(senha_inicial),
                         datetime.now().strftime("%d/%m/%Y %H:%M")))
            print("Usuário admin criado.")

try:
    if DATABASE_URL:
        init_db()
        print("Banco de dados pronto.")
    else:
        print("DATABASE_URL não configurada — banco não inicializado.")
except Exception as e:
    print("Erro ao inicializar banco: %s" % e)

def agora():
    return datetime.now().strftime("%d/%m/%Y %H:%M")

# ── AUTENTICAÇÃO ─────────────────────────────────────────────
def login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if 'user_id' not in session:
            return jsonify({"erro": "Não autorizado"}), 401
        return f(*args, **kwargs)
    return decorated

def admin_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if 'user_id' not in session:
            return jsonify({"erro": "Não autorizado"}), 401
        if session.get('perfil') not in ['admin', 'funcionario']:
            return jsonify({"erro": "Sem permissão"}), 403
        return f(*args, **kwargs)
    return decorated

def so_admin():
    return session.get('perfil') == 'admin'

# ── LOJAS / CONCESSIONÁRIAS (perfil "empresa"): só o ATPV ─────────────
# Eles só preenchem o ATPV e mandam a procuração. Não veem nem mexem em financeiro,
# OS, recursos, relatórios, cadastros do escritório, Alfa ou consultas pagas.
EMPRESA_API_OK = (
    ("GET", r"/api/me$"), ("POST", r"/api/logout$"), ("POST", r"/api/login$"),
    ("POST", r"/api/extrair$"),
    ("GET", r"/api/historico$"), ("POST", r"/api/historico$"),
    ("PUT", r"/api/historico/\d+$"), ("GET", r"/api/historico/\d+/snap$"),
    ("GET", r"/api/pessoas$"), ("POST", r"/api/pessoas$"),
    ("GET", r"/api/veiculos$"), ("POST", r"/api/veiculos$"),
    ("GET", r"/api/config$"),
    ("GET", r"/api/assinatura/niveis$"), ("POST", r"/api/assinatura$"), ("GET", r"/api/assinatura/[^/]+$"),
    ("GET", r"/api/assinaturas$"), ("POST", r"/api/assinaturas/\d+/atualizar$"),
    # Emitir CRLV (robô do SNA): a loja pede e baixa o CRLV-e dos veículos com serviço do escritório
    ("GET", r"/api/crlv-robo$"), ("POST", r"/api/crlv-robo$"), ("GET", r"/api/crlv-robo/\d+$"),
    ("POST", r"/api/crlv-robo/\d+/email$"), ("GET", r"/api/crlv-robo/\d+/link$"),
    ("GET", r"/api/vendedores$"),          # lista de nomes dos vendedores da própria loja
    # Link para o cliente preencher a procuração (a loja gera para o cliente dela)
    ("GET", r"/api/link-cliente$"), ("POST", r"/api/link-cliente$"), ("GET", r"/api/link-cliente/placa/[A-Za-z0-9-]+$"), ("GET", r"/api/link-cliente/pendentes$"),
    # Consulta detalhada (robô do SNA) para as concessionárias
    ("GET", r"/api/consulta-det$"), ("POST", r"/api/consulta-det$"), ("GET", r"/api/consulta-det/\d+$"),
    ("POST", r"/api/consulta-det/\d+/email$"), ("GET", r"/api/consulta-det/\d+/link$"),
    # Emissão de boletos (DUA) pela placa
    ("GET", r"/api/boletos-det$"), ("POST", r"/api/boletos-det$"), ("GET", r"/api/boletos-det/\d+$"),
    ("POST", r"/api/boletos-det/\d+/email$"), ("GET", r"/api/boletos-det/\d+/link$"),
    # Lista de multas (5152) com simulação do boleto e detalhamento opcional
    ("GET", r"/api/multas-det$"), ("POST", r"/api/multas-det$"), ("GET", r"/api/multas-det/\d+$"),
    ("POST", r"/api/multas-det/\d+/email$"), ("GET", r"/api/multas-det/\d+/link$"),
)
EMPRESA_CFG_OK = ("nome", "cod", "cnpj", "end", "cep", "cidade", "assinatura")

def _loja_sanear(data):
    """Atendimento lançado pela loja: sem valor, sem financeiro; contratante = a própria loja."""
    if session.get('perfil') != 'empresa':
        return data
    data = dict(data or {})
    snap = dict(data.get("snap") or {})
    for k in ("valor_cobrado", "status_pgto", "pedido_por"):
        data.pop(k, None)
    for k in ("ct_valor_servico", "ct_status_pgto"):
        snap.pop(k, None)
    if not (data.get("contratante_cpf") or "").strip():
        try:
            with db() as cur:
                cur.execute("SELECT nome, cnpj FROM empresas WHERE id = %s", (session.get('empresa_id'),))
                e = cur.fetchone()
            if e:
                data["contratante_nome"] = data.get("contratante_nome") or e["nome"]
                data["contratante_cpf"] = e["cnpj"] or ""
                data["contratante_tipo"] = "empresa"
                snap.setdefault("ct_nome", e["nome"]); snap["ct_cpf"] = snap.get("ct_cpf") or e["cnpj"] or ""; snap["ct_tipo"] = "empresa"
        except Exception:
            pass
    data["snap"] = snap
    return data

@app.before_request
def _trava_empresa():
    if session.get('perfil') != 'empresa':
        return None
    cam = request.path or '/'
    if cam.startswith('/static/') or cam in ('/', '/login', '/logout', '/offline', '/sw.js', '/manifest.webmanifest', '/favicon.ico'):
        return None
    if cam.startswith('/assinar') or cam.startswith('/assinatura/') or cam.startswith('/a/'):
        return None
    if cam.startswith('/preencher/') or cam.startswith('/api/publico/preencher/'):   # página do cliente (link)
        return None
    if cam in ('/crlv', '/crlv.webmanifest') or re.match(r'/crlv-robo/\d+\.pdf$', cam) or cam.startswith('/crlv/d/') \
            or re.match(r'/(consulta|boletos|multas)-det/\d+\.pdf$', cam) or cam.startswith(('/consulta/d/', '/boletos/d/', '/multas/d/')):
        return None
    if not cam.startswith('/api/'):
        return jsonify({"erro": "Sem permissão"}), 403
    for met, rx in EMPRESA_API_OK:
        if request.method == met and re.match(rx, cam):
            return None
    return jsonify({"erro": "Acesso da loja: só o ATPV."}), 403

# ── EXTRAÇÃO POR REGEX ────────────────────────────────────────
def extrair_campos(texto):
    t = texto.replace("\r\n","\n").replace("\t"," ")
    r = {}

    def match(patterns):
        for p in patterns:
            m = re.search(p, t, re.IGNORECASE)
            if m and m.group(1) and m.group(1).strip():
                return m.group(1).strip()
        return ""

    # ── DETECTA SE É CNH (OCR) ───────────────────────────────
    is_cnh = bool(re.search(r"CARTEIRA\s+NACIONAL\s+DE\s+HABILITAC|DRIVER\s+LICENSE|PERMISO\s+DE\s+CONDUC|HABILITAC[AÃ]O", t, re.IGNORECASE))
    is_rg  = bool(re.search(r"CARTEIRA\s+DE\s+IDENTIDADE|REGISTRO\s+GERAL|INSTITUTO\s+DE\s+IDENTIFICA", t, re.IGNORECASE))

    if is_cnh:
        # CNH: nome é a primeira linha com só letras maiúsculas após o cabeçalho
        # Padrão: após "CONDUCCION\n" ou "LICENSE\n" vem o nome
        nome_cnh = match([
            r"CONDUCCION\s*\n\s*([A-ZÁÉÍÓÚÂÊÎÔÛÃÕÀÈÌÒÙÇ][A-ZÁÉÍÓÚÂÊÎÔÛÃÕÀÈÌÒÙÇ\s]{3,60}?)(?:\s*\n)",
            r"LICENSE[/\s]*PERMISO[^\n]*\n\s*([A-ZÁÉÍÓÚÂÊÎÔÛÃÕÀÈÌÒÙÇ][A-ZÁÉÍÓÚÂÊÎÔÛÃÕÀÈÌÒÙÇ\s]{3,60}?)(?:\s*\n)",
            r"HABILITAC[AÃ]O[^\n]*\n\s*([A-ZÁÉÍÓÚÂÊÎÔÛÃÕÀÈÌÒÙÇ][A-ZÁÉÍÓÚÂÊÎÔÛÃÕÀÈÌÒÙÇ\s]{3,60}?)(?:\s*\n)",
        ])
        # Se não achou com padrão, pega a primeira linha com 2+ palavras só letras maiúsculas
        if not nome_cnh:
            for linha in t.split('\n'):
                linha = linha.strip()
                if re.match(r'^[A-ZÁÉÍÓÚÂÊÎÔÛÃÕÀÈÌÒÙÇ]{2,}(\s+[A-ZÁÉÍÓÚÂÊÎÔÛÃÕÀÈÌÒÙÇ]{2,})+$', linha):
                    if len(linha) > 8 and not any(w in linha for w in ['BRASIL','FEDERAL','MINISTERIO','SECRETARIA','NACIONAL','TRANSITO','TERRITORIO','HABILITACAO']):
                        nome_cnh = linha
                        break
        if nome_cnh:
            r["v_nome"] = nome_cnh.strip()

        # Data de nascimento na CNH: formato "DD/MM/AAAA, CIDADE, UF" ou linha isolada
        nasc_m = re.search(r"(\d{2}/\d{2}/\d{4}),?\s+([A-ZÁÉÍÓÚÂÊÎÔÛÃÕÀÈÌÒÙÇ][A-Z\s]+),?\s+([A-Z]{2})", t)
        if nasc_m:
            r["v_nasc"] = nasc_m.group(1)
            r["v_cidade"] = nasc_m.group(2).strip() + "/" + nasc_m.group(3)

        # RG da CNH (número de registro — 9+ dígitos)
        rg_cnh = re.search(r"\b(\d{9,11})\b", t)
        if rg_cnh:
            r["v_rg"] = rg_cnh.group(1)

        # Cidade atual (GOIANIA, GO — última ocorrência de cidade/UF)
        cidades = re.findall(r"([A-ZÁÉÍÓÚÂÊÎÔÛÃÕÀÈÌÒÙÇ][A-Z\s]{2,20}),\s*([A-Z]{2})(?:\s|\n|$)", t)
        for cidade, uf in reversed(cidades):
            cidade = cidade.strip()
            if cidade not in ['DRIVER LICENSE','PERMISO','REPUBLICA','MINISTERIO','SECRETARIA']:
                if not r.get("v_cidade"):
                    r["v_cidade"] = cidade + "/" + uf
                break

    elif is_rg:
        # RG: nome após "NOME" ou primeira linha com letras maiúsculas
        r["v_nome"] = match([
            r"NOME[:\s]*([A-ZÁÉÍÓÚÂÊÎÔÛÃÕÀÈÌÒÙÇ][A-Z\s]{3,60}?)(?:\s*\n|\s*DATA)",
        ])
        r["v_nasc"] = match([r"NASCIMENTO[:\s]*(\d{2}/\d{2}/\d{4})"])
        r["v_cidade"] = match([r"NATURAL[:\s]*([A-Z][A-Z\s]{2,30}?)(?:\s*\n|\s*UF)"])

    # ── NOME — padrões gerais (DETRAN, formulários etc) ──────
    if not r.get("v_nome"):
        r["v_nome"] = match([
            r"Nome(?:\s+do\s+Proprietario)?[:\s]+([A-Z][A-Z\s]{3,60}?)(?:\s*CPF|\s*CNPJ|\n)",
            r"Proprietario[:\s]+([A-Z][A-Z\s]{3,60}?)(?:\s*CPF|\n)",
            r"Nome\s+Solicitante[:\s]+([A-Z][A-Z\s]{3,60}?)(?:\s*Tipo|\n)",
            r"Aberto por[:\s]+([A-Z][A-Z\s]{3,60}?)(?:\s*Tipo|\n)",
            r"Nome:[:\s]+([A-Z][A-Z\s]{3,60}?)(?:\s*CPF|\s*CNPJ|\n)",
            r"Nome[^\n:]*:\s*[\t ]*\n[\t ]*([A-Z][A-Z\s]{3,60}?)[\t ]*\n",
        ])
    palavras_invalidas = ['EMPRESARIAL','SITUACAO','ESPECIAL','REGULAR','SUSPENSA','CANCELADA',
                          'INAPTA','BAIXADA','PENDENTE','CONSULTA','SERVICOS','RECEITA',
                          'DRIVER LICENSE','HABILITACAO','REPUBLICA','MINISTERIO']
    if r.get("v_nome") and r["v_nome"].strip().upper() in palavras_invalidas:
        r["v_nome"] = ""

    r["v_cpf"] = match([
        r"CPF[/\s]*CNPJ[:\s]*([\d]{2,3}\.[\d]{3}\.[\d]{3}[/\-][\d]{4}[\-\d]{0,6})",
        r"CPF[:\s]*([\d]{3}\.[\d]{3}\.[\d]{3}-[\d]{2})",
        r"CNPJ[:\s]*([\d]{2}\.[\d]{3}\.[\d]{3}/[\d]{4}-[\d]{2})",
        r"\b(\d{3}\.\d{3}\.\d{3}-\d{2})\b",
        r"\b(\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2})\b",
    ])

    if not r.get("v_rg"):
        r["v_rg"] = match([r"RG[:\s]*([\d]{5,12})", r"Identidade[:\s]*([\d]{5,12})"])

    # Data de nascimento geral
    if not r.get("v_nasc"):
        nasc_g = match([
            r"Nascimento[:\s]*(\d{2}/\d{2}/\d{4})",
            r"Data\s+de\s+Nasc[:\s]*(\d{2}/\d{2}/\d{4})",
        ])
        if nasc_g: r["v_nasc"] = nasc_g

    pm = re.search(r"Placa[:\s]*([A-Z]{3}[-\s]?[\dA-Z]{4})", t, re.IGNORECASE) or \
         re.search(r"\b([A-Z]{3}[-]?[0-9][A-Z0-9][0-9]{2})\b", t)
    if pm: r["ve_placa"] = pm.group(1).replace(" ","").upper()

    cm = re.search(r"Chassi[:\s]*([A-Z0-9]{17})", t, re.IGNORECASE) or \
         re.search(r"\b([A-Z0-9]{17})\b", t)
    if cm: r["ve_chassi"] = cm.group(1).upper()

    r["ve_modelo"] = match([
        r"Marca[/\s]*Modelo[:\s]*[\d-]*\s*([A-Z0-9][A-Z0-9\s/\-\.]{3,50}?)(?:\s*Ano|\s*cor|\s*Cap|\n)",
        r"Modelo[:\s]*[\d-]*\s*([A-Z0-9][A-Z0-9\s/\-\.]{3,40}?)(?:\s*Ano|\s*Cor|\n)",
        r"\d{4,6}-([A-Z][A-Z0-9\s/\.]{3,40}?)(?:\s*Ano\s*Mod|\s*Ano\s*Fab|\n)",
    ])
    if r.get("ve_modelo"): r["ve_modelo"] = re.sub(r"^\d+-","",r["ve_modelo"]).strip()

    fab = re.search(r"Ano\s*Fab[:\s]*(\d{4})", t, re.IGNORECASE)
    mod = re.search(r"Ano\s*Mod[:\s]*(\d{4})", t, re.IGNORECASE)
    if fab and mod: r["ve_ano"] = fab.group(1)+"/"+mod.group(1)
    elif fab: r["ve_ano"] = fab.group(1)
    elif mod: r["ve_ano"] = mod.group(1)

    logradouro = match([
        r"Logradouro[:\s]*([A-Z][^\n]{4,60}?)(?:\s*Bairro|\s*CEP|\s*N[ou]|\n)",
        r"Endere[cC]o[:\s]*([A-Z][^\n]{5,60}?)(?:\s*N[ou]|\s*Bairro|\s*CEP|\n)",
    ])
    nro_m = re.search(r"N[uú]mero[:\s]*(\d+[A-Z]?)", t, re.IGNORECASE) or \
            re.search(r"\bN[o°º][:\s]*(\d+[A-Z]?)", t, re.IGNORECASE)
    nro = nro_m.group(1).strip() if nro_m else ""
    if nro in ["0","00","000"]: nro = "SN"
    complemento = match([r"Complemento[:\s]*([^\n]{3,50}?)(?:\s*N[ouú]|\s*Munic|\s*CEP|\n)"])
    end_parts = []
    if logradouro: end_parts.append(logradouro.strip().rstrip(","))
    if nro: end_parts.append("Nº "+nro)
    if complemento: end_parts.append(complemento.strip())
    if end_parts: r["v_end"] = ", ".join(end_parts)

    r["v_bairro"] = match([r"Bairro[:\s]*([A-Z][^\n]{3,40}?)(?:\s*CEP|\s*Munic|\s*Compl|\n)"])

    if not r.get("v_cidade"):
        cm2 = re.search(r"Munic[íi]pio[:\s]*([^\n]{3,50}?)(?:\s*CEP|\s*UF|\n)", t, re.IGNORECASE)
        cidade_raw = re.sub(r"^[\d\s]+[-]\s*","",cm2.group(1)).strip() if cm2 else ""
        if not cidade_raw: cidade_raw = match([r"Cidade[:\s]*([A-Z][^\n]{3,30}?)(?:\s*CEP|\s*UF|\n)"])
        r["v_cidade"] = cidade_raw

    cep_m = re.search(r"CEP[:\s]*([\d]{2}[.;]?[\d]{3}[-.]?[\d]{3})", t, re.IGNORECASE)
    if cep_m:
        c = re.sub(r"\D","",cep_m.group(1))
        if len(c)==8: r["v_cep"] = c[:5]+"-"+c[5:]

    for k in ["v_nome","v_bairro","v_cidade","ve_modelo"]:
        if r.get(k) and len(r[k])<3: r[k]=""

    return {k:v for k,v in r.items() if v}

# ── ROTAS DE AUTENTICAÇÃO ─────────────────────────────────────
@app.route("/")
def index():
    if 'user_id' not in session:
        return render_template("login.html")
    return render_template("index.html", modo_teste=MODO_TESTE)

# ── APP NO CELULAR (PWA): instalar na tela inicial ──────────────
@app.route("/manifest.webmanifest")
def pwa_manifest():
    m = {"name": "Diego Despachante", "short_name": "Diego Desp.", "description": "Sistema do escritório Diego Despachante",
         "start_url": "/", "scope": "/", "display": "standalone", "orientation": "any",
         "background_color": "#0d0f14", "theme_color": "#0d0f14", "lang": "pt-BR",
         "icons": [{"src": "/static/icons/icon-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any"},
                   {"src": "/static/icons/icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any"},
                   {"src": "/static/icons/maskable-512.png", "sizes": "512x512", "type": "image/png", "purpose": "maskable"}]}
    r = app.response_class(json.dumps(m, ensure_ascii=False), mimetype="application/manifest+json")
    r.headers["Cache-Control"] = "public, max-age=3600"
    return r

@app.route("/sw.js")
def pwa_sw():
    r = app.send_static_file("sw.js")
    r.headers["Content-Type"] = "application/javascript"
    r.headers["Cache-Control"] = "no-cache"
    r.headers["Service-Worker-Allowed"] = "/"
    return r

@app.route("/offline")
def pwa_offline():
    return ("<!DOCTYPE html><html lang='pt-BR'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>"
            "<title>Sem internet</title></head><body style='margin:0;background:#0d0f14;color:#e8eaf0;font-family:sans-serif;display:flex;"
            "align-items:center;justify-content:center;min-height:100vh;text-align:center;padding:24px'><div>"
            "<img src='/static/icons/icon-192.png' width='96' height='96' style='border-radius:22px'><h2>Sem internet</h2>"
            "<p style='color:#9aa4b2'>O sistema precisa de internet para mostrar os dados atualizados.<br>Confira o Wi-Fi ou os dados móveis.</p>"
            "<button onclick='location.reload()' style='margin-top:12px;padding:12px 22px;border:0;border-radius:10px;background:#00d4aa;"
            "color:#04211b;font-weight:700;font-size:15px'>Tentar de novo</button></div></body></html>")

@app.route("/login", methods=["GET"])
def login_page():
    if 'user_id' in session:
        return redirect('/')
    return render_template("login.html")

@app.route("/api/login", methods=["POST"])
def api_login():
    data = request.get_json() or {}
    login = (data.get("login") or "").strip().lower()
    senha = data.get("senha") or ""
    with db() as cur:
        cur.execute("SELECT * FROM usuarios WHERE lower(login) = %s AND ativo = TRUE", (login,))
        user = cur.fetchone()
    if not user or not check_password_hash(user['senha'], senha):
        return jsonify({"erro": "Login ou senha incorretos"}), 401
    session.permanent = True
    session['user_id']    = user['id']
    session['user_nome']  = user['nome']
    session['perfil']     = user['perfil']
    session['empresa_id'] = user.get('empresa_id')
    return jsonify({"ok": True, "perfil": user['perfil'], "nome": user['nome']})

@app.route("/api/logout", methods=["POST"])
def api_logout():
    session.clear()
    return jsonify({"ok": True})

@app.route("/api/me")
def api_me():
    if 'user_id' not in session:
        return jsonify({"logado": False})
    return jsonify({"logado": True, "nome": session.get('user_nome'),
                    "perfil": session.get('perfil'), "empresa_id": session.get('empresa_id')})

# ── EXTRAÇÃO ──────────────────────────────────────────────────
@app.route("/api/extrair", methods=["POST"])
@login_required
def api_extrair():
    data = request.get_json() or {}
    campos = extrair_campos(data.get("texto", ""))
    return jsonify({"campos": campos, "total": len(campos)})

# ── HISTÓRICO / ATENDIMENTOS ──────────────────────────────────
CAMPOS_LISTA = ("id, data, nome, placa, modelo, valor_cobrado, status_pgto, obs_fin, "
                "user_nome, empresa_id, assinatura_url, assinatura_token, origem, conferencia, "
                "(SELECT o.numero FROM ordens_servico o WHERE o.atendimento_id = atendimentos.id "
                "AND o.excluida_em IS NULL ORDER BY o.id DESC LIMIT 1) AS os_numero")

def _escopo_empresa():
    """Empresa só enxerga os próprios atendimentos."""
    if session.get('perfil') == 'empresa':
        return " AND empresa_id = %s", [session.get('empresa_id')]
    return "", []

@app.route("/api/historico", methods=["GET"])
@login_required
def api_hist_get():
    q = (request.args.get("q") or "").strip().lower()
    try:
        limite = int(request.args.get("limite", HIST_PAGINA))
    except ValueError:
        limite = HIST_PAGINA
    limite = max(1, min(limite, 1000))

    base, base_params = _escopo_empresa()
    cond, params = base, list(base_params)
    if q:
        cond += " AND (lower(nome) LIKE %s OR lower(placa) LIKE %s)"
        params += ['%' + q + '%', '%' + q + '%']

    with db() as cur:
        # total geral (o contador da tela nao muda quando o usuario busca)
        cur.execute("SELECT COUNT(*) AS n FROM atendimentos WHERE TRUE" + base, base_params)
        total = cur.fetchone()['n']
        cur.execute("SELECT COUNT(*) AS n FROM atendimentos WHERE TRUE" + cond, params)
        encontrados = cur.fetchone()['n']
        cur.execute("SELECT " + CAMPOS_LISTA + " FROM atendimentos WHERE TRUE" + cond +
                    " ORDER BY id DESC LIMIT %s", params + [limite])
        itens = [dict(r) for r in cur.fetchall()]
    if session.get('perfil') == 'empresa':
        for it in itens:
            it.update(valor_cobrado='', status_pgto='', obs_fin='', os_numero=None)
    return jsonify({"total": total, "encontrados": encontrados, "itens": itens})

@app.route("/api/historico", methods=["POST"])
@login_required
def api_hist_post():
    data = _loja_sanear(request.get_json() or {})
    snap = data.get("snap") or {}
    with db(commit=True) as cur:
        cur.execute("""INSERT INTO atendimentos
            (data,nome,placa,modelo,vendedor_nome,chassi,contratante_nome,contratante_cpf,
             contratante_tipo,ct_pgto,valor_cobrado,status_pgto,obs,
             user_id,user_nome,perfil,empresa_id,snap)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
            (agora(), data.get("nome", ""), data.get("placa", ""), data.get("modelo", ""),
             snap.get("v_nome", ""), snap.get("ve_chassi", ""),
             data.get("contratante_nome", ""), data.get("contratante_cpf", ""),
             data.get("contratante_tipo", ""), data.get("ct_pgto", ""),
             data.get("valor_cobrado", ""), data.get("status_pgto") or "pendente",
             data.get("obs", ""),
             str(session.get('user_id') or ""), session.get('user_nome') or "",
             session.get('perfil') or "", session.get('empresa_id'), Json(snap)))
        novo = cur.fetchone()['id']
        os_num = None
        gancho = app.config.get('OS_DE_ATPV')
        if gancho:
            cur.execute("SAVEPOINT os_atpv")
            try:
                os_num = gancho(cur, novo, data, snap)
            except Exception as e:
                cur.execute("ROLLBACK TO SAVEPOINT os_atpv")
                print("ATPV→OS falhou:", e)
    return jsonify({"ok": True, "id": novo, "os_numero": os_num})

@app.route("/api/historico/<int:aid>", methods=["PUT"])
@login_required
def api_hist_put(aid):
    """Salvar de novo um atendimento já salvo: grava o que foi acrescentado/corrigido (não mexe no recebimento)."""
    data = _loja_sanear(request.get_json() or {})
    snap = data.get("snap") or {}
    cond, params = _escopo_empresa()
    with db(commit=True) as cur:
        cur.execute("SELECT id, valor_cobrado, snap, origem, conferencia FROM atendimentos WHERE id = %s" + cond, [aid] + params)
        atual = cur.fetchone()
        if not atual:
            return jsonify({"erro": "Atendimento não encontrado"}), 404
        antigo = dict(atual['snap'] or {})
        if antigo.get('_link') and not snap.get('_link'):   # guarda o registro do link do cliente (aceite, quem gerou)
            snap['_link'] = antigo['_link']
        if atual.get('origem') == 'link_cliente':           # preenchido pelo cliente: registra quem corrigiu e o quê
            reg = app.config.get('ATPV_CORRECOES')
            if reg:
                cur.execute("SAVEPOINT atpv_corr")
                try:
                    reg(cur, aid, antigo, snap)
                except Exception as e:
                    cur.execute("ROLLBACK TO SAVEPOINT atpv_corr")
                    print("Registro de correções falhou:", e)
        if session.get('perfil') == 'empresa':      # loja não mexe no valor lançado pelo escritório
            for k in ("ct_valor_servico", "ct_status_pgto"):
                if (atual['snap'] or {}).get(k):
                    snap[k] = atual['snap'][k]
        cur.execute("""UPDATE atendimentos SET nome=%s, placa=%s, modelo=%s, vendedor_nome=%s, chassi=%s,
                       contratante_nome=%s, contratante_cpf=%s, contratante_tipo=%s, ct_pgto=%s, obs=%s, snap=%s
                       WHERE id=%s""",
                    (data.get("nome", ""), data.get("placa", ""), data.get("modelo", ""),
                     snap.get("v_nome", ""), snap.get("ve_chassi", ""),
                     data.get("contratante_nome", ""), data.get("contratante_cpf", ""),
                     data.get("contratante_tipo", ""), data.get("ct_pgto", ""), data.get("obs", ""), Json(snap), aid))
        os_num = None
        if atual.get('conferencia') == 'aguardando':
            # conferência do que o cliente preencheu: agora sim nasce a OS (igual ao primeiro "Salvar histórico")
            cur.execute("UPDATE atendimentos SET conferencia='conferido', valor_cobrado=%s, status_pgto=%s WHERE id=%s",
                        (str(data.get("valor_cobrado") or "").strip(), data.get("status_pgto") or "pendente", aid))
            criar = app.config.get('OS_DE_ATPV')
            if criar:
                cur.execute("SAVEPOINT os_atpv")
                try:
                    os_num = criar(cur, aid, data, snap)
                except Exception as e:
                    cur.execute("ROLLBACK TO SAVEPOINT os_atpv")
                    print("ATPV→OS (conferência) falhou:", e)
            return jsonify({"ok": True, "id": aid, "atualizado": True, "conferido": True, "os_numero": os_num})
        gancho = app.config.get('OS_ATPV_ATUALIZA')
        if gancho:
            cur.execute("SAVEPOINT os_atpv")
            try:
                os_num = gancho(cur, aid, data, snap)
            except Exception as e:
                cur.execute("ROLLBACK TO SAVEPOINT os_atpv")
                print("ATPV→OS (atualizar) falhou:", e)
        novo_v = str(data.get("valor_cobrado") or "").strip()
        if novo_v and novo_v != str(atual['valor_cobrado'] or '').strip():
            cur.execute("UPDATE atendimentos SET valor_cobrado=%s WHERE id=%s", (novo_v, aid))
            gv = app.config.get('OS_ATPV_VALOR')
            if gv:
                cur.execute("SAVEPOINT os_atpv_v")
                try:
                    gv(cur, aid, novo_v)
                except Exception as e:
                    cur.execute("ROLLBACK TO SAVEPOINT os_atpv_v")
                    print("ATPV→OS (valor) falhou:", e)
    return jsonify({"ok": True, "id": aid, "atualizado": True, "os_numero": os_num})

@app.route("/api/historico/<int:aid>", methods=["DELETE"])
@login_required
def api_hist_del(aid):
    cond, params = _escopo_empresa()
    with db(commit=True) as cur:
        cur.execute("DELETE FROM atendimentos WHERE id = %s" + cond, [aid] + params)
        apagou = cur.rowcount
        gancho = app.config.get('OS_ATPV_APAGADO')
        if apagou and gancho:
            cur.execute("SAVEPOINT os_atpv")
            try:
                gancho(cur, aid)
            except Exception as e:
                cur.execute("ROLLBACK TO SAVEPOINT os_atpv")
                print("ATPV→OS (apagar) falhou:", e)
    if not apagou:
        return jsonify({"erro": "Não encontrado"}), 404
    return jsonify({"ok": True})

@app.route("/api/historico/<int:aid>/snap", methods=["GET"])
@login_required
def api_hist_snap(aid):
    cond, params = _escopo_empresa()
    with db() as cur:
        cur.execute("SELECT snap, origem, conferencia FROM atendimentos WHERE id = %s" + cond, [aid] + params)
        row = cur.fetchone()
        corr = []
        if row and row.get('origem') == 'link_cliente' and app.config.get('ATPV_CORRECOES_LISTA'):
            try:
                corr = app.config['ATPV_CORRECOES_LISTA'](cur, aid)
            except Exception:
                corr = []
    if not row:
        return jsonify({"erro": "Não encontrado"}), 404
    sn = dict(row['snap'] or {})
    if session.get('perfil') == 'empresa':
        for k in ("ct_valor_servico", "ct_status_pgto"):
            sn.pop(k, None)
    return jsonify({"ok": True, "snap": sn, "origem": row.get('origem') or '', "conferencia": row.get('conferencia') or '',
                    "correcoes": corr})

@app.route("/api/historico/<int:aid>/financeiro", methods=["PUT"])
@login_required
def api_fin_put(aid):
    data = request.get_json() or {}
    cond, params = _escopo_empresa()
    with db(commit=True) as cur:
        cur.execute("""UPDATE atendimentos SET
                       valor_cobrado = COALESCE(%s, valor_cobrado),
                       status_pgto   = COALESCE(%s, status_pgto),
                       obs_fin       = COALESCE(%s, obs_fin)
                       WHERE id = %s""" + cond,
                    [data.get('valor_cobrado'), data.get('status_pgto'),
                     data.get('obs_fin'), aid] + params)
        ok = cur.rowcount
        gancho = app.config.get('OS_ATPV_VALOR')
        if ok and gancho and data.get('valor_cobrado'):
            cur.execute("SAVEPOINT os_atpv")
            try:
                gancho(cur, aid, data.get('valor_cobrado'))
            except Exception as e:
                cur.execute("ROLLBACK TO SAVEPOINT os_atpv")
                print("ATPV→OS (valor) falhou:", e)
    if not ok:
        return jsonify({"erro": "Não encontrado"}), 404
    return jsonify({"ok": True})

# ── PESSOAS ───────────────────────────────────────────────────
def _pessoa_saida(r):
    """Mantém o nome 'end' que o frontend já usa."""
    d = dict(r)
    d['end'] = d.pop('endereco', '')
    return d

def _so_dig(x):
    return re.sub(r'\D', '', x or '')

def _tem_tabela(cur, nome):
    cur.execute("SELECT to_regclass(%s) AS t", ('public.' + nome,))
    return bool(cur.fetchone()['t'])

@app.route("/api/pessoas", methods=["GET"])
@login_required
def api_pessoas_get():
    """Busca única para Vendedor/Comprador/Procurador do ATPV: junta o cadastro do
    ATPV (pessoas), o de clientes das OS e os clientes dos recursos/agenda."""
    q = (request.args.get("q") or "").strip().lower()
    if session.get('perfil') == 'empresa' and len(_so_dig(q)) not in (11, 14):
        return jsonify([])      # loja: só puxa cadastro digitando o CPF/CNPJ completo
    with db() as cur:
        if not q:
            cur.execute("SELECT * FROM pessoas ORDER BY id DESC LIMIT 20")
            return jsonify([_pessoa_saida(r) for r in cur.fetchall()])
        d = _so_dig(q)
        like = '%' + q + '%'
        out, vistos = [], {}

        def add(p, origem):
            p = {k: ('' if v is None else v) for k, v in p.items()}
            k = _so_dig(p.get('cpf')) or (p.get('nome') or '').strip().upper()
            if not k:
                return
            if k in vistos:  # mesmo CPF em outro cadastro: completa o que estiver vazio
                for c, v in p.items():
                    if v and not vistos[k].get(c):
                        vistos[k][c] = v
                return
            p['origem'] = origem
            vistos[k] = p
            out.append(p)

        def busca(sql_nome, sql_doc, sql):
            w = "lower(" + sql_nome + ") LIKE %s"
            par = [like]
            if d:
                w += " OR regexp_replace(" + sql_doc + ",'\\D','','g') LIKE %s"
                par.append('%' + d + '%')
            cur.execute(sql.replace('{W}', '(' + w + ')'), par)
            return cur.fetchall()

        for r in busca('nome', 'cpf', "SELECT * FROM pessoas WHERE {W} ORDER BY id DESC LIMIT 20"):
            add(_pessoa_saida(r), 'atpv')
        if _tem_tabela(cur, 'clientes'):
            for r in busca('nome', 'cpf_cnpj', "SELECT * FROM clientes WHERE {W} ORDER BY atualizado DESC LIMIT 20"):
                end = r.get('endereco') or ''
                if r.get('numero'):
                    end += (', ' if end else '') + r['numero']
                if r.get('complemento'):
                    end += ' ' + r['complemento']
                add({'nome': r.get('nome'), 'cpf': r.get('cpf_cnpj'), 'rg': r.get('rg'), 'rg_org': r.get('rg_org'),
                     'nasc': r.get('nasc'), 'ecivil': r.get('ecivil'), 'end': end, 'bairro': r.get('bairro'),
                     'cidade': r.get('cidade'), 'cep': r.get('cep'), 'cel': r.get('cel') or r.get('fone'),
                     'email': r.get('email'), 'rua': r.get('endereco'), 'num': r.get('numero'),
                     'compl': r.get('complemento'), 'cnh': r.get('cnh')}, 'cliente')
        for r in busca('cliente_nome', 'cliente_cpf',
                       "SELECT cliente_nome, cliente_cpf, cliente_tel FROM processos WHERE cliente_nome <> '' AND {W} ORDER BY id DESC LIMIT 15"):
            add({'nome': r['cliente_nome'], 'cpf': r['cliente_cpf'], 'cel': r['cliente_tel']}, 'recurso')
        if d and len(d) >= 6 and _tem_tabela(cur, 'clientes'):   # nº da CNH digitado na busca
            cur.execute("SELECT * FROM clientes WHERE regexp_replace(COALESCE(cnh,''),'\\D','','g') LIKE %s ORDER BY atualizado DESC LIMIT 10",
                        ('%' + d + '%',))
            for r in cur.fetchall():
                add({'nome': r.get('nome'), 'cpf': r.get('cpf_cnpj'), 'rg': r.get('rg'), 'rg_org': r.get('rg_org'),
                     'bairro': r.get('bairro'), 'cidade': r.get('cidade'), 'cep': r.get('cep'), 'cel': r.get('cel') or r.get('fone'),
                     'email': r.get('email'), 'rua': r.get('endereco'), 'num': r.get('numero'),
                     'compl': r.get('complemento'), 'cnh': r.get('cnh')}, 'cliente')
        w, par = "lower(cliente_nome) LIKE %s", [like]
        if d and len(d) >= 3:
            w += " OR regexp_replace(cliente_cpf,'\\D','','g') LIKE %s OR regexp_replace(COALESCE(cli_cnh,''),'\\D','','g') LIKE %s"
            par += ['%' + d + '%', '%' + d + '%']
        cur.execute("SELECT cliente_nome, cliente_tel, cliente_cpf, cli_sexo, cli_rg, cli_rg_org, cli_cnh, cli_cnh_uf, cli_cep, cli_end,"
                    " cli_num, cli_compl, cli_bairro, cli_cidade, cli_email FROM agenda WHERE cliente_nome <> '' AND (" + w +
                    ") ORDER BY id DESC LIMIT 15", par)
        for r in cur.fetchall():
            add({'nome': r['cliente_nome'], 'cpf': r['cliente_cpf'] or '', 'cel': r['cliente_tel'], 'sexo': r['cli_sexo'],
                 'rg': r['cli_rg'], 'rg_org': r['cli_rg_org'], 'cnh': r['cli_cnh'], 'cnh_uf': r['cli_cnh_uf'], 'cep': r['cli_cep'],
                 'rua': r['cli_end'], 'num': r['cli_num'], 'compl': r['cli_compl'], 'bairro': r['cli_bairro'],
                 'cidade': r['cli_cidade'], 'email': r['cli_email']}, 'recurso')
        return jsonify(out[:25])

@app.route("/api/pessoas", methods=["POST"])
@login_required
def api_pessoas_post():
    d = request.get_json() or {}
    if not d.get("nome") and not d.get("cpf"):
        return jsonify({"erro": "Informe nome ou CPF"}), 400
    cpf = (d.get("cpf") or "").strip()
    vals = (d.get("nome",""), cpf, d.get("rg",""), d.get("rg_org",""), d.get("nasc",""),
            d.get("ecivil",""), d.get("end",""), d.get("bairro",""), d.get("cidade",""),
            d.get("cep",""), d.get("cel",""), d.get("email",""), agora())
    with db(commit=True) as cur:
        if cpf:
            cur.execute("""INSERT INTO pessoas
                (nome,cpf,rg,rg_org,nasc,ecivil,endereco,bairro,cidade,cep,cel,email,atualizado)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                ON CONFLICT (cpf) WHERE cpf <> '' DO UPDATE SET
                    nome=EXCLUDED.nome, rg=EXCLUDED.rg, rg_org=EXCLUDED.rg_org,
                    nasc=EXCLUDED.nasc, ecivil=EXCLUDED.ecivil, endereco=EXCLUDED.endereco,
                    bairro=EXCLUDED.bairro, cidade=EXCLUDED.cidade, cep=EXCLUDED.cep,
                    cel=EXCLUDED.cel, email=EXCLUDED.email, atualizado=EXCLUDED.atualizado""", vals)
        else:
            cur.execute("""INSERT INTO pessoas
                (nome,cpf,rg,rg_org,nasc,ecivil,endereco,bairro,cidade,cep,cel,email,atualizado)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""", vals)
    return jsonify({"ok": True})

# ── VEÍCULOS ──────────────────────────────────────────────────
@app.route("/api/veiculos", methods=["GET"])
@login_required
def api_veiculos_get():
    """Busca de veículo do ATPV: cadastro único (ATPV + OS) por placa, modelo, chassi
    ou RENAVAM, com o proprietário da OS; e placas que só existem nos recursos."""
    q = (request.args.get("q") or "").strip().lower()
    if session.get('perfil') == 'empresa' and len(re.sub(r'[^a-z0-9]', '', q)) not in (7, 11, 17):
        return jsonify([])      # loja: só puxa pela placa/renavam/chassi completos
    with db() as cur:
        tem_cli = _tem_tabela(cur, 'clientes')
        cur.execute("SELECT column_name FROM information_schema.columns WHERE table_name='veiculos'")
        cols = {r['column_name'] for r in cur.fetchall()}
        extra = ["renavam", "chassi"] if 'renavam' in cols else ["chassi"]
        sel = "SELECT v.*"
        jn = ""
        if tem_cli and 'proprietario_id' in cols:
            sel += ", c.nome AS prop_nome, c.cpf_cnpj AS prop_cpf"
            jn = " LEFT JOIN clientes c ON c.id = v.proprietario_id"
        if q:
            w = " OR ".join(["lower(v.placa) LIKE %s", "lower(v.modelo) LIKE %s"] + ["lower(v." + c + ") LIKE %s" for c in extra])
            cur.execute(sel + " FROM veiculos v" + jn + " WHERE " + w + " ORDER BY v.id DESC LIMIT 20",
                        ['%' + q + '%'] * (2 + len(extra)))
        else:
            cur.execute(sel + " FROM veiculos v" + jn + " ORDER BY v.id DESC LIMIT 20")
        out = []
        for r in cur.fetchall():
            v = {k: ('' if x is None else x) for k, x in dict(r).items()}
            if not v.get('ano') and (v.get('ano_fab') or v.get('ano_mod')):
                v['ano'] = '/'.join([a for a in (v.get('ano_fab'), v.get('ano_mod')) if a])
            out.append(v)
        if q:
            ja = {v['placa'].upper() for v in out}
            cur.execute("""SELECT DISTINCT ON (upper(placa)) upper(placa) AS placa, cliente_nome, cliente_cpf
                           FROM processos WHERE placa <> '' AND lower(placa) LIKE %s
                           ORDER BY upper(placa), id DESC LIMIT 10""", ('%' + q + '%',))
            for r in cur.fetchall():
                if r['placa'] not in ja:
                    out.append({'placa': r['placa'], 'modelo': '', 'chassi': '', 'ano': '',
                                'prop_nome': r['cliente_nome'], 'prop_cpf': r['cliente_cpf'], 'origem': 'recurso'})
        return jsonify(out)

@app.route("/api/veiculos", methods=["POST"])
@login_required
def api_veiculos_post():
    d = request.get_json() or {}
    placa = (d.get("placa") or "").strip().upper()
    if not placa:
        return jsonify({"erro": "Informe a placa"}), 400
    with db(commit=True) as cur:
        cur.execute("""INSERT INTO veiculos (placa,chassi,modelo,ano,atualizado)
                       VALUES (%s,%s,%s,%s,%s)
                       ON CONFLICT (placa) DO UPDATE SET
                         chassi=EXCLUDED.chassi, modelo=EXCLUDED.modelo,
                         ano=EXCLUDED.ano, atualizado=EXCLUDED.atualizado""",
                    (placa, d.get("chassi",""), d.get("modelo",""), d.get("ano",""), agora()))
    return jsonify({"ok": True})

# ── CONTRATANTES ──────────────────────────────────────────────
@app.route("/api/contratantes", methods=["GET"])
@login_required
def api_contrat_get():
    q = (request.args.get("q") or "").strip().lower()
    with db() as cur:
        if q:
            cur.execute("""SELECT * FROM contratantes
                           WHERE lower(nome) LIKE %s OR cpf LIKE %s OR regexp_replace(COALESCE(tel,''),'\\D','','g') LIKE %s
                           ORDER BY id DESC LIMIT 20""", ('%'+q+'%', '%'+q+'%', '%'+(re.sub(r'\D','',q) or '#')+'%'))
        else:
            cur.execute("SELECT * FROM contratantes ORDER BY id DESC LIMIT 20")
        return jsonify([dict(r) for r in cur.fetchall()])

@app.route("/api/contratantes", methods=["POST"])
@login_required
def api_contrat_post():
    d = request.get_json() or {}
    tel = (d.get("tel") or "").strip()
    if not d.get("nome") and not tel:
        return jsonify({"erro": "Informe o nome ou o telefone"}), 400
    cpf = (d.get("cpf") or "").strip()
    vals = (d.get("nome") or "", cpf, d.get("tipo",""), tel, d.get("pgto",""), agora())
    with db(commit=True) as cur:
        dig_tel = re.sub(r"\D", "", tel)
        if not cpf and dig_tel:
            cur.execute("""SELECT id FROM contratantes WHERE regexp_replace(COALESCE(tel,''),'\\D','','g') = %s
                           AND (COALESCE(nome,'') = '' OR upper(nome) = upper(%s)) ORDER BY id DESC LIMIT 1""", (dig_tel, d.get("nome") or ""))
            ja = cur.fetchone()
            if ja:
                cur.execute("""UPDATE contratantes SET nome=CASE WHEN %s <> '' THEN %s ELSE nome END, tipo=%s, pgto=%s, atualizado=%s
                               WHERE id=%s""", (d.get("nome") or "", d.get("nome") or "", d.get("tipo",""), d.get("pgto",""), agora(), ja['id']))
                return jsonify({"ok": True})
        if cpf:
            cur.execute("""INSERT INTO contratantes (nome,cpf,tipo,tel,pgto,atualizado)
                           VALUES (%s,%s,%s,%s,%s,%s)
                           ON CONFLICT (cpf) WHERE cpf <> '' DO UPDATE SET
                             nome=EXCLUDED.nome, tipo=EXCLUDED.tipo, tel=EXCLUDED.tel,
                             pgto=EXCLUDED.pgto, atualizado=EXCLUDED.atualizado""", vals)
        else:
            cur.execute("""INSERT INTO contratantes (nome,cpf,tipo,tel,pgto,atualizado)
                           VALUES (%s,%s,%s,%s,%s,%s)""", vals)
    return jsonify({"ok": True})

# ── USUÁRIOS (só admin) ───────────────────────────────────────
@app.route("/api/usuarios", methods=["GET"])
@login_required
def api_usuarios_get():
    if not so_admin():
        return jsonify({"erro": "Sem permissão"}), 403
    with db() as cur:
        cur.execute("""SELECT id,nome,login,perfil,empresa_id,ativo,ver_relatorio,criado
                       FROM usuarios ORDER BY criado""")
        return jsonify([dict(r) for r in cur.fetchall()])

@app.route("/api/usuarios", methods=["POST"])
@login_required
def api_usuarios_post():
    if not so_admin():
        return jsonify({"erro": "Sem permissão"}), 403
    d = request.get_json() or {}
    login = (d.get("login") or "").strip().lower()
    if not login or not d.get("senha"):
        return jsonify({"erro": "Login e senha são obrigatórios"}), 400
    with db(commit=True) as cur:
        cur.execute("SELECT 1 FROM usuarios WHERE lower(login) = %s", (login,))
        if cur.fetchone():
            return jsonify({"erro": "Login já existe"}), 400
        cur.execute("""INSERT INTO usuarios (id,nome,login,senha,perfil,empresa_id,ativo,criado)
                       VALUES (%s,%s,%s,%s,%s,%s,TRUE,%s)""",
                    (str(int(datetime.now().timestamp()*1000)), d.get("nome",""), login,
                     generate_password_hash(d.get("senha","")),
                     d.get("perfil","funcionario"), d.get("empresa_id"), agora()))
    return jsonify({"ok": True})

@app.route("/api/usuarios/<uid>", methods=["PUT"])
@login_required
def api_usuarios_put(uid):
    if not so_admin():
        return jsonify({"erro": "Sem permissão"}), 403
    d = request.get_json() or {}
    with db(commit=True) as cur:
        cur.execute("""UPDATE usuarios SET
                       nome       = COALESCE(%s, nome),
                       perfil     = COALESCE(%s, perfil),
                       ativo      = COALESCE(%s, ativo),
                       empresa_id = COALESCE(%s, empresa_id)
                       WHERE id = %s""",
                    (d.get("nome"), d.get("perfil"), d.get("ativo"), d.get("empresa_id"), uid))
        if cur.rowcount == 0:
            return jsonify({"erro": "Não encontrado"}), 404
        if d.get("senha"):
            cur.execute("UPDATE usuarios SET senha = %s WHERE id = %s",
                        (generate_password_hash(d["senha"]), uid))
    return jsonify({"ok": True})

@app.route("/api/usuarios/<uid>", methods=["DELETE"])
@login_required
def api_usuarios_del(uid):
    if not so_admin():
        return jsonify({"erro": "Sem permissão"}), 403
    if uid == session.get('user_id'):
        return jsonify({"erro": "Não pode excluir a si mesmo"}), 400
    with db(commit=True) as cur:
        cur.execute("DELETE FROM usuarios WHERE id = %s", (uid,))
    return jsonify({"ok": True})

@app.route("/api/usuarios/<uid>/permissoes", methods=["PUT"])
@login_required
def api_permissoes(uid):
    if not so_admin():
        return jsonify({"erro": "Sem permissão"}), 403
    d = request.get_json() or {}
    with db(commit=True) as cur:
        cur.execute("UPDATE usuarios SET ver_relatorio = %s WHERE id = %s",
                    (bool(d.get('ver_relatorio', False)), uid))
        if cur.rowcount == 0:
            return jsonify({"erro": "Não encontrado"}), 404
    return jsonify({"ok": True})

# ── EMPRESAS ──────────────────────────────────────────────────
@app.route("/api/empresas", methods=["GET"])
@login_required
def api_empresas_get():
    if session.get('perfil') not in ['admin', 'funcionario']:
        return jsonify({"erro": "Sem permissão"}), 403
    with db() as cur:
        cur.execute("SELECT * FROM empresas ORDER BY nome")
        return jsonify([dict(r) for r in cur.fetchall()])

@app.route("/api/empresas", methods=["POST"])
@login_required
def api_empresas_post():
    if not so_admin():
        return jsonify({"erro": "Sem permissão"}), 403
    d = request.get_json() or {}
    if not d.get("nome"):
        return jsonify({"erro": "Nome é obrigatório"}), 400
    eid = str(int(datetime.now().timestamp()*1000))
    with db(commit=True) as cur:
        cur.execute("""INSERT INTO empresas (id,nome,cnpj,contato,tel,email,criado)
                       VALUES (%s,%s,%s,%s,%s,%s,%s)""",
                    (eid, d.get("nome"), d.get("cnpj",""), d.get("contato",""),
                     d.get("tel",""), d.get("email",""), agora()))
    return jsonify({"ok": True, "id": eid})

@app.route("/api/empresas/<eid>", methods=["DELETE"])
@login_required
def api_empresas_del(eid):
    if not so_admin():
        return jsonify({"erro": "Sem permissão"}), 403
    with db(commit=True) as cur:
        cur.execute("DELETE FROM empresas WHERE id = %s", (eid,))
    return jsonify({"ok": True})

# ── LIMPEZA (só admin) ────────────────────────────────────────
def _limpar(tabelas):
    if not so_admin():
        return jsonify({"erro": "Sem permissão"}), 403
    with db(commit=True) as cur:
        for t in tabelas:
            cur.execute("DELETE FROM " + t)
    return jsonify({"ok": True})

@app.route("/api/limpar-tudo", methods=["POST"])
@login_required
def api_limpar_tudo():
    return _limpar(["atendimentos", "pessoas", "veiculos"])

@app.route("/api/historico-limpar", methods=["POST"])
@login_required
def api_hist_limpar():
    return _limpar(["atendimentos"])

@app.route("/api/pessoas-limpar", methods=["POST"])
@login_required
def api_pessoas_limpar():
    return _limpar(["pessoas"])

@app.route("/api/veiculos-limpar", methods=["POST"])
@login_required
def api_veiculos_limpar():
    return _limpar(["veiculos"])

# ── RELATÓRIOS ────────────────────────────────────────────────
def _valor(v):
    if not v:
        return 0.0
    try:
        return float(str(v).replace('R$', '').replace('.', '').replace(',', '.').strip() or 0)
    except ValueError:
        return 0.0

@app.route("/api/relatorios")
@login_required
def api_relatorios():
    perfil = session.get('perfil')
    if perfil == 'funcionario':
        with db() as cur:
            cur.execute("SELECT ver_relatorio FROM usuarios WHERE id = %s", (session.get('user_id'),))
            row = cur.fetchone()
        if not row or not row['ver_relatorio']:
            return jsonify({"erro": "Sem permissão para relatórios"}), 403

    cond, params = _escopo_empresa()
    de   = _data_br(request.args.get('de', ''))
    ate  = _data_br(request.args.get('ate', ''))
    func = request.args.get('func', '')
    emp  = request.args.get('emp', '')

    if de:
        cond += " AND criado >= %s"; params.append(de)
    if ate:
        cond += " AND criado < %s + INTERVAL '1 day'"; params.append(ate)
    if func and perfil == 'admin':
        cond += " AND user_id = %s"; params.append(func)
    if emp and perfil in ['admin', 'funcionario']:
        cond += " AND empresa_id = %s"; params.append(emp)

    with db() as cur:
        cur.execute("""SELECT id,data,nome,placa,modelo,vendedor_nome,chassi,valor_cobrado,
                              status_pgto,user_id,user_nome,empresa_id,
                              COALESCE(snap->>'c_nome','') AS comprador_nome,
                              (SELECT o.numero FROM ordens_servico o WHERE o.atendimento_id = atendimentos.id
                                AND o.excluida_em IS NULL ORDER BY o.id DESC LIMIT 1) AS os_numero
                       FROM atendimentos WHERE TRUE""" + cond + " ORDER BY id DESC", params)
        linhas = [dict(r) for r in cur.fetchall()]
        cur.execute("SELECT id,nome FROM empresas")
        empresas_map = {e['id']: e['nome'] for e in cur.fetchall()}

    total     = len(linhas)
    recebidos = sum(1 for h in linhas if h['status_pgto'] == 'pago')
    val_total    = sum(_valor(h['valor_cobrado']) for h in linhas)
    val_recebido = sum(_valor(h['valor_cobrado']) for h in linhas if h['status_pgto'] == 'pago')

    por_func, por_emp, por_mes = {}, {}, {}
    for h in linhas:
        v = _valor(h['valor_cobrado'])
        pago = h['status_pgto'] == 'pago'

        uid = h['user_id'] or '?'
        f = por_func.setdefault(uid, {'nome': h['user_nome'] or 'Desconhecido', 'total': 0,
                                      'recebidos': 0, 'val_total': 0, 'val_recebido': 0})
        f['total'] += 1; f['val_total'] += v
        if pago: f['recebidos'] += 1; f['val_recebido'] += v

        eid = h['empresa_id'] or 'escritorio'
        e = por_emp.setdefault(eid, {'nome': empresas_map.get(eid, 'Escritório'), 'total': 0,
                                     'recebidos': 0, 'val_total': 0, 'val_recebido': 0,
                                     'atendimentos': []})
        e['total'] += 1; e['val_total'] += v
        if pago: e['recebidos'] += 1; e['val_recebido'] += v
        e['atendimentos'].append({'placa': h['placa'], 'modelo': h['modelo'],
                                  'chassi': h['chassi'], 'vendedor': h['vendedor_nome'],
                                  'data': h['data'], 'valor': h['valor_cobrado'],
                                  'status': h['status_pgto']})

        mes = (h['data'] or '')[3:10] or '?'
        m = por_mes.setdefault(mes, {'total': 0, 'recebidos': 0, 'val_total': 0})
        m['total'] += 1; m['val_total'] += v
        if pago: m['recebidos'] += 1

    return jsonify({
        'total': total, 'recebidos': recebidos, 'pendentes': total - recebidos,
        'val_total': round(val_total, 2), 'val_recebido': round(val_recebido, 2),
        'val_pendente': round(val_total - val_recebido, 2),
        'por_func': list(por_func.values()),
        'por_emp': list(por_emp.values()),
        'por_mes': [{'mes': k, 'total': v['total'], 'recebidos': v['recebidos'],
                     'val_total': round(v['val_total'], 2)}
                    for k, v in sorted(por_mes.items(), reverse=True)],
        'atendimentos': [{'idx': h['id'], 'id': h['id'], 'data': h['data'], 'placa': h['placa'],
                          'modelo': h['modelo'], 'vendedor': h['vendedor_nome'],
                          'chassi': h['chassi'], 'func': h['user_nome'],
                          'comprador': h['comprador_nome'],
                          'empresa': empresas_map.get(h['empresa_id'], 'Escritório'),
                          'valor': h['valor_cobrado'], 'status': h['status_pgto'], 'os': h.get('os_numero')}
                         for h in linhas]
    })

# ── COFRE (só admin) ──────────────────────────────────────────
@app.route("/api/cofre", methods=["GET"])
@login_required
def api_cofre_get():
    if not so_admin():
        return jsonify({"erro": "Sem permissão"}), 403
    with db() as cur:
        cur.execute("SELECT id, descricao AS desc, valor AS val FROM cofre ORDER BY id")
        return jsonify([dict(r) for r in cur.fetchall()])

@app.route("/api/cofre", methods=["POST"])
@login_required
def api_cofre_post():
    if not so_admin():
        return jsonify({"erro": "Sem permissão"}), 403
    d = request.get_json() or {}
    if not d.get("desc") or not d.get("val"):
        return jsonify({"erro": "Preencha todos os campos"}), 400
    with db(commit=True) as cur:
        cur.execute("INSERT INTO cofre (descricao,valor) VALUES (%s,%s)", (d["desc"], d["val"]))
    return jsonify({"ok": True})

@app.route("/api/cofre/<int:cid>", methods=["DELETE"])
@login_required
def api_cofre_del(cid):
    if not so_admin():
        return jsonify({"erro": "Sem permissão"}), 403
    with db(commit=True) as cur:
        cur.execute("DELETE FROM cofre WHERE id = %s", (cid,))
    return jsonify({"ok": True})

# ── ASSINATURA ELETRÔNICA (ZapSign) ───────────────────────────
def _zapsign(caminho, payload=None, metodo="GET"):
    """Chama a API da ZapSign. Devolve (dados, erro)."""
    url = ZAPSIGN_API.rstrip("/") + caminho
    corpo = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=corpo, method=metodo, headers={
        "Authorization": "Bearer " + ZAPSIGN_TOKEN,
        "Content-Type": "application/json",
    })
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            bruto = r.read().decode("utf-8", "replace").strip()
            if not bruto:
                return {}, None          # deu certo e a ZapSign não mandou conteúdo (ex.: place-signatures)
            try:
                return json.loads(bruto), None
            except ValueError:
                return {"resposta": bruto[:300]}, None   # deu certo (HTTP 2xx), resposta em texto
    except urllib.error.HTTPError as e:
        detalhe = ""
        try:
            detalhe = e.read().decode("utf-8")[:400]
        except Exception:
            pass
        if e.code in (401, 403):
            return None, "Token da ZapSign inválido ou sem permissão para usar a API."
        return None, "ZapSign respondeu erro %s. %s" % (e.code, detalhe)
    except ValueError as e:
        return None, ("O token da ZapSign parece ter espaços ou quebras de linha. "
                      "Refaça o cadastro da variável ZAPSIGN_TOKEN no Render. (%s)" % e)
    except Exception as e:
        return None, "Não foi possível falar com a ZapSign: %s" % e

# Níveis de autenticação oferecidos ao cliente, do mais leve ao mais forte.
# 'extras' são os campos que a ZapSign usa para exigir cada verificação.
NIVEIS_ASSIN = {
    "simples": {
        "rotulo": "Apenas assinatura na tela",
        "auth_mode": "assinaturaTela",
        "extras": {},
    },
    "email": {
        "rotulo": "Código por e-mail + CPF conferido na Receita",
        "auth_mode": "assinaturaTela-tokenEmail",
        "exige_email": True, "exige_cpf": True,
        "extras": {"require_cpf": True, "validate_cpf": True},
    },
    "sms": {
        "rotulo": "Código por SMS + CPF conferido na Receita",
        "auth_mode": "assinaturaTela-tokenSms",
        "exige_fone": True, "exige_cpf": True,
        "extras": {"require_cpf": True, "validate_cpf": True},
    },
    "whatsapp": {
        "rotulo": "Código por WhatsApp + CPF conferido na Receita",
        "auth_mode": "assinaturaTela-tokenWhatsApp",
        "exige_fone": True, "exige_cpf": True,
        "extras": {"require_cpf": True, "validate_cpf": True},
    },
    "selfie": {
        "rotulo": "WhatsApp + CPF + selfie (arquivo menor)",
        "auth_mode": "assinaturaTela-tokenWhatsApp",
        "exige_fone": True, "exige_cpf": True,
        "extras": {"require_cpf": True, "validate_cpf": True,
                   "require_selfie_photo": True},
    },
    "documento": {
        "rotulo": "WhatsApp + CPF + foto do documento e selfie",
        "auth_mode": "assinaturaTela-tokenWhatsApp",
        "exige_fone": True, "exige_cpf": True,
        "extras": {"require_cpf": True, "validate_cpf": True,
                   "require_document_photo": True, "require_selfie_photo": True},
    },
    "biometria": {
        "rotulo": "WhatsApp + CPF + biometria facial validada no governo",
        "auth_mode": "assinaturaTela-tokenWhatsApp",
        "exige_fone": True, "exige_cpf": True,
        "extras": {"require_cpf": True, "validate_cpf": True,
                   "require_document_photo": True, "require_selfie_photo": True,
                   "selfie_validation_type": "face-match-and-datavalid"},
    },
}

CONFIG_PADRAO = {
    "nome":   "DIEGO DESPACHANTE",
    "cod":    "2670",
    "cnpj":   "",
    "end":    "AVENIDA BRASIL N.464 VILA JUSSARA ANAPOLIS-GO",
    "cep":    "75123-115",
    "cidade": "ANÁPOLIS/GO",
    "assinatura": "",
    # Procuração de recursos (multa / suspensão / cassação): qualificação do OUTORGADO.
    # Use **texto** para negrito. Preenchido em Configurações.
    "rec_outorgado": "",
    "rec_outorgado_end": "",
    # Simulador de parcelamento (OS -> Simulador): taxas "custo cliente" da maquininha por retorno, em % por nº de parcelas
    "sim_parc": '{"maquininha": "LISTO", "bandeira": "Visa / Mastercard — crédito", "nf_pct": 12, "nf_modo": "embutida", "retorno_padrao": "R6", "taxas": {"R0": [3.2873, 4.3831, 5.1089, 5.8416, 6.5822, 7.3078, 8.4836, 9.2452, 10.0121, 10.7828, 11.5576, 11.3381, 13.1168, 13.8978, 14.6816, 15.467, 16.2535, 17.0421], "R6": [10.0873, 11.183, 11.909, 12.6416, 13.3824, 14.1078, 15.2837, 16.0447, 16.8116, 17.5829, 18.358, 18.1381, 19.9167, 20.6972, 21.4818, 22.2673, 23.0538, 23.842]}}',
}

@app.route("/api/config", methods=["GET"])
@login_required
def api_config_get():
    cfg = dict(CONFIG_PADRAO)
    try:
        with db() as cur:
            cur.execute("SELECT chave, valor FROM config")
            for r in cur.fetchall():
                cfg[r['chave']] = r['valor'] or ''
    except Exception:
        pass
    if session.get('perfil') == 'empresa':
        cfg = {k: cfg.get(k, '') for k in EMPRESA_CFG_OK}
    return jsonify(cfg)

@app.route("/api/config", methods=["POST"])
@login_required
def api_config_post():
    if not so_admin():
        return jsonify({"erro": "Sem permissão"}), 403
    d = request.get_json() or {}
    permitidas = set(CONFIG_PADRAO.keys())
    with db(commit=True) as cur:
        for chave, valor in d.items():
            if chave not in permitidas:
                continue
            valor = valor if isinstance(valor, str) else ""
            if chave == "assinatura" and len(valor) > 400000:
                return jsonify({"erro": "A imagem da assinatura está grande demais. "
                                        "Use uma foto menor."}), 400
            cur.execute("""INSERT INTO config (chave, valor, atualizado)
                           VALUES (%s,%s,NOW())
                           ON CONFLICT (chave) DO UPDATE
                             SET valor = EXCLUDED.valor, atualizado = NOW()""",
                        (chave, valor))
    return jsonify({"ok": True})

@app.route("/api/assinatura/niveis", methods=["GET"])
@login_required
def api_assin_niveis():
    return jsonify({"niveis": [
        {"id": k, "rotulo": v["rotulo"],
         "exige_fone": bool(v.get("exige_fone")),
         "exige_email": bool(v.get("exige_email")),
         "exige_cpf": bool(v.get("exige_cpf"))}
        for k, v in NIVEIS_ASSIN.items()]})

@app.route("/api/assinatura", methods=["POST"])
@login_required
def api_assinatura():
    return _assinatura_criar(request.get_json() or {})


def _assinatura_criar(data):
    """Cria o documento na ZapSign e devolve o link (resposta Flask). Usado pelo ATPV e pelo link do cliente."""
    if not ZAPSIGN_TOKEN:
        return jsonify({"erro": "Token da ZapSign não configurado. Adicione a variável ZAPSIGN_TOKEN no Render."}), 400
    pdf  = (data.get("pdf_base64") or "").strip()
    nome = (data.get("nome") or "").strip()
    if not pdf:
        return jsonify({"erro": "PDF não recebido."}), 400
    if not nome:
        return jsonify({"erro": "Preencha o nome do vendedor antes de enviar para assinatura."}), 400
    if pdf.startswith("data:") and "," in pdf[:120]:
        pdf = pdf.split(",", 1)[1]

    # ── nível de autenticação exigido do cliente ──────────────
    nivel = (data.get("nivel") or "selfie").strip()
    if nivel not in NIVEIS_ASSIN:
        nivel = "selfie"
    regra = NIVEIS_ASSIN[nivel]

    email = (data.get("email") or "").strip()
    fone  = re.sub(r"\D", "", data.get("telefone") or "")
    cpf   = re.sub(r"\D", "", data.get("cpf") or "")

    if regra.get("exige_fone") and len(fone) < 10:
        return jsonify({"erro": "Para este nível o celular do cliente é obrigatório. "
                                "Preencha o campo Celular e tente de novo."}), 400
    if regra.get("exige_email") and not email:
        return jsonify({"erro": "Para este nível o e-mail do cliente é obrigatório."}), 400
    # Vendedor pessoa jurídica: quem assina pela empresa é sempre uma pessoa
    # física (sócio ou representante legal). A ZapSign não tem campo de CNPJ,
    # então o documento sai com o CPF em branco e ela pede o CPF de quem
    # estiver assinando, na hora da assinatura.
    pj = len(cpf) == 14
    if regra.get("exige_cpf") and not pj and len(cpf) != 11:
        return jsonify({"erro": "Para este nível o CPF do cliente é obrigatório. "
                                "Preencha o campo CPF / CNPJ na aba Vendedor."}), 400

    def _mk_signer(nome, email, fone, cpf):
        pj = len(cpf) == 14
        signer = {"name": nome, "auth_mode": regra["auth_mode"],
                  "send_automatic_email": False, "send_automatic_whatsapp": False}
        if email.upper() == "NAOINFORMADO@HOTMAIL.COM":
            email = ""
        if email:
            signer["email"] = email
        elif not regra.get("exige_email"):
            # cliente sem e-mail: a ZapSign não pede o e-mail na hora de assinar (senão o cliente trava nessa tela)
            signer["blank_email"] = True
        if len(fone) >= 10:
            signer["phone_country"] = "55"
            signer["phone_number"]  = fone[-11:]
        if len(cpf) == 11:
            signer["cpf"] = cpf
        for chave, valor in regra.get("extras", {}).items():
            signer[chave] = valor
        if pj:
            # A consulta à Receita cruza CPF + nome + nascimento. Com o nome da
            # empresa no documento ela reprovaria sempre, então fica desligada;
            # o CPF continua sendo pedido e registrado no comprovante.
            signer.pop("validate_cpf", None)
            signer.pop("selfie_validation_type", None)
            signer["require_cpf"] = True
        return signer

    # Outras pessoas que assinam o MESMO documento (ex.: proprietária + herdeiros):
    # cada uma recebe o seu link e assina no seu lugar.
    outros = []
    for o in (data.get("outros") or [])[:9]:
        o_nome = (o.get("nome") or "").strip()
        o_fone = re.sub(r"\D", "", o.get("telefone") or "")
        o_cpf = re.sub(r"\D", "", o.get("cpf") or "")
        if not o_nome:
            continue
        if regra.get("exige_fone") and len(o_fone) < 10:
            return jsonify({"erro": "Falta o celular de %s." % o_nome}), 400
        if regra.get("exige_cpf") and len(o_cpf) not in (11, 14):
            return jsonify({"erro": "Falta o CPF de %s (este jeito de comprovar confere o CPF na Receita)." % o_nome}), 400
        outros.append((_mk_signer(o_nome, (o.get("email") or "").strip(), o_fone, o_cpf), o.get("posicao") or {}))

    signer = _mk_signer(nome, email, fone, cpf)
    resp, erro = _zapsign("/docs/", {
        "name": (data.get("titulo") or "Procuração ATPV-e")[:255],
        "base64_pdf": pdf, "lang": "pt-br", "signers": [signer] + [s_ for s_, _ in outros],
    }, "POST")
    if erro:
        return jsonify({"erro": erro}), 502

    signers   = resp.get("signers") or [{}]
    doc_token = resp.get("token", "")
    sign_url  = signers[0].get("sign_url", "")

    # Posiciona a assinatura exatamente sobre a linha do documento.
    # O PDF já leva uma marca invisível; isto reforça com as coordenadas.
    pos = data.get("posicao_assinatura") or {}
    signer_token = signers[0].get("token", "")
    aviso_posicao = ""
    posicoes = [pos] + [p_ for _, p_ in outros]
    if doc_token and signer_token and any((p_ or {}).get("relative_position_bottom") is not None for p_ in posicoes):
        try:
            rubricas = []
            for i, p_ in enumerate(posicoes):
                tk = (signers[i] if i < len(signers) else {}).get("token", "")
                if not tk or not p_ or p_.get("relative_position_bottom") is None:
                    continue
                rubricas.append({
                    "page": int(p_.get("page", 0)),
                    "relative_position_bottom": float(p_["relative_position_bottom"]),
                    "relative_position_left":   float(p_.get("relative_position_left", 55)),
                    "relative_size_x":          float(p_.get("relative_size_x", 19.55)),
                    "relative_size_y":          float(p_.get("relative_size_y", 9.42)),
                    "signer_token": tk,
                    "type": "signature",
                })
            _, erro_pos = _zapsign("/docs/%s/place-signatures/" % doc_token,
                                   {"rubricas": rubricas}, "POST")
            if erro_pos:
                # Não é motivo para falhar o envio: a marca invisível no PDF
                # já orienta a ZapSign, e o cliente assina de qualquer forma.
                aviso_posicao = "Documento criado, mas não deu para fixar a posição da assinatura. (%s)" % str(erro_pos)[:300]
        except (TypeError, ValueError):
            aviso_posicao = "Posição da assinatura não pôde ser calculada."


    # Guarda o link no atendimento, quando informado — assim dá para
    # reabrir depois sem gastar outro documento do plano.
    # requerimento gerado numa OS: guarda o link na OS
    if data.get("os_numero") and sign_url and app.config.get('OS_ASSIN_REG'):
        try:
            with db(commit=True) as cur:
                app.config['OS_ASSIN_REG'](cur, data.get("os_numero"), data.get("documento") or data.get("titulo") or "",
                                           doc_token, sign_url, resp.get("status", "pending") or "pending",
                                           signers[0].get("name", nome), nivel)
        except Exception:
            pass

    # procuração de Recursos de Multa / Suspensão de CNH: guarda o link no processo
    ag = data.get("agenda_id")
    if ag and sign_url:
        try:
            with db(commit=True) as cur:
                cur.execute("UPDATE agenda SET assinatura_token=%s, assinatura_url=%s, assinatura_status=%s WHERE id=%s",
                            (doc_token, sign_url, resp.get("status", "pending") or "pending", int(ag)))
        except Exception:
            pass

    aid = data.get("atendimento_id")
    if aid and sign_url:
        try:
            with db(commit=True) as cur:
                cur.execute("""UPDATE atendimentos SET assinatura_token=%s, assinatura_url=%s,
                                 assinatura_status=%s, assinatura_nome=%s,
                                 assinatura_nivel=%s, assinatura_em=NULL
                               WHERE id = %s""",
                            (doc_token, sign_url, resp.get("status","pending") or "pending",
                             signers[0].get("name", nome), nivel, int(aid)))
        except Exception:
            pass

    return jsonify({"ok": True, "doc_token": doc_token, "status": resp.get("status", ""),
                    "sign_url": sign_url, "signer_nome": signers[0].get("name", nome),
                    "assinantes": [{"nome": s_.get("name", ""), "sign_url": s_.get("sign_url", ""),
                                    "token": s_.get("token", "")} for s_ in signers],
                    "nivel": nivel, "nivel_rotulo": regra["rotulo"],
                    "aviso": aviso_posicao})


app.config['ASSIN_CRIAR'] = _assinatura_criar
app.config['ZAPSIGN'] = _zapsign

@app.route("/api/assinatura/<doc_token>", methods=["GET"])
@login_required
def api_assinatura_status(doc_token):
    if not ZAPSIGN_TOKEN:
        return jsonify({"erro": "Token da ZapSign não configurado."}), 400
    resp, erro = _zapsign("/docs/%s/" % doc_token)
    if erro:
        return jsonify({"erro": erro}), 502
    try:
        with db(commit=True) as cur:
            cur.execute("UPDATE agenda SET assinatura_status=%s WHERE assinatura_token=%s AND assinatura_token<>''",
                        (resp.get("status", "") or "", doc_token))
            cur.execute("SELECT to_regclass('public.os_assinaturas') AS t")
            if cur.fetchone()['t']:
                cur.execute("UPDATE os_assinaturas SET status=%s WHERE token=%s AND token<>''", (resp.get("status", "") or "", doc_token))
    except Exception:
        pass
    return jsonify({
        "ok": True,
        "status": resp.get("status", ""),
        "signed_file": resp.get("signed_file", "") or "",
        "signers": [{"nome": s.get("name", ""), "status": s.get("status", ""),
                     "sign_url": s.get("sign_url", "")} for s in (resp.get("signers") or [])],
    })

# ══════════════════════════════════════════════════════════════
# ACOMPANHAMENTO DAS ASSINATURAS
# ══════════════════════════════════════════════════════════════
STATUS_ASSIN = {
    'pending':  'Aguardando assinatura',
    'signed':   'Assinado',
    'refused':  'Recusado pelo cliente',
    'deleted':  'Removido na ZapSign',
    'expired':  'Expirado',
}

def _assin_saida(r):
    d = dict(r)
    if d.get('assinatura_em'):
        ae = d['assinatura_em']
        try:
            if ae.tzinfo is not None:           # gravado em UTC: mostra no horário de Brasília
                from zoneinfo import ZoneInfo
                ae = ae.astimezone(ZoneInfo('America/Sao_Paulo'))
        except Exception:
            pass
        d['assinatura_em'] = ae.strftime('%d/%m/%Y %H:%M')
    d['status_label'] = STATUS_ASSIN.get(d.get('assinatura_status'),
                                         d.get('assinatura_status') or 'Aguardando assinatura')
    return d

def _atualizar_assinatura(cur, doc_token):
    """Consulta a ZapSign e grava o estado atual do documento.
    Devolve o status, ou None se não deu para consultar."""
    resp, erro = _zapsign("/docs/%s/" % doc_token)
    if erro:
        return None
    status   = resp.get("status", "") or ""
    arquivo  = resp.get("signed_file", "") or ""
    signers  = resp.get("signers") or [{}]
    quem     = signers[0].get("name", "") or ""
    assinado = (status == 'signed')
    cur.execute("""UPDATE atendimentos SET
                     assinatura_status  = %s,
                     assinatura_arquivo = %s,
                     assinatura_nome    = %s,
                     assinatura_em      = CASE WHEN %s THEN COALESCE(assinatura_em, NOW()) ELSE assinatura_em END
                   WHERE assinatura_token = %s""",
                (status, arquivo, quem, assinado, doc_token))
    return status

@app.route("/api/assinaturas", methods=["GET"])
@login_required
def api_assinaturas():
    """Documentos enviados para assinatura, mais recentes primeiro."""
    filtro = (request.args.get("status") or "").strip()
    q      = (request.args.get("q") or "").strip().lower()
    cond, params = _escopo_empresa()
    if filtro == 'pendentes':
        cond += " AND COALESCE(assinatura_status,'') <> 'signed'"
    elif filtro == 'assinados':
        cond += " AND assinatura_status = 'signed'"
    if q:
        cond += " AND (lower(nome) LIKE %s OR lower(placa) LIKE %s)"
        params += ['%'+q+'%', '%'+q+'%']
    c2, p2 = _assin_periodo()
    cond += c2; params += p2

    with db() as cur:
        cur.execute("""SELECT id, data, nome, placa, modelo, assinatura_token, assinatura_url,
                              assinatura_status, assinatura_arquivo, assinatura_nome, assinatura_em
                       FROM atendimentos
                       WHERE COALESCE(assinatura_token,'') <> ''""" + cond +
                    " ORDER BY id DESC LIMIT 200", params)
        itens = [_assin_saida(r) for r in cur.fetchall()]
        cur.execute("""SELECT
              COUNT(*) FILTER (WHERE assinatura_status = 'signed')                  AS assinados,
              COUNT(*) FILTER (WHERE COALESCE(assinatura_status,'') NOT IN ('signed','refused','expired','deleted')) AS aguardando,
              COUNT(*) AS total
            FROM atendimentos WHERE COALESCE(assinatura_token,'') <> ''""" + cond, params)
        resumo = dict(cur.fetchone())
    return jsonify({"itens": itens, "resumo": resumo})

def _assin_periodo():
    """Filtro de/até (AAAA-MM-DD) pela data do atendimento (coluna 'data' = dd/mm/aaaa hh:mm)."""
    de = (request.args.get("de") or "").strip()
    ate = (request.args.get("ate") or "").strip()
    cond, params = "", []
    expr = " AND (CASE WHEN data ~ '^\\d{2}/\\d{2}/\\d{4}' THEN to_date(substr(data,1,10),'DD/MM/YYYY') END) "
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", de):
        cond += expr + ">= %s"; params.append(de)
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", ate):
        cond += expr + "<= %s"; params.append(ate)
    return cond, params

@app.route("/api/assinaturas/sincronizar", methods=["POST"])
@login_required
def api_assin_sincronizar():
    """Pergunta à ZapSign o estado dos documentos que ainda não foram assinados (do período escolhido)."""
    if not ZAPSIGN_TOKEN:
        return jsonify({"erro": "Token da ZapSign não configurado."}), 400
    cond, params = _escopo_empresa()
    c2, p2 = _assin_periodo()
    cond += c2; params += p2
    with db(commit=True) as cur:
        cur.execute("""SELECT assinatura_token FROM atendimentos
                       WHERE COALESCE(assinatura_token,'') <> ''
                         AND COALESCE(assinatura_status,'') NOT IN ('signed','refused','deleted','expired')
                    """ + cond + " ORDER BY id DESC LIMIT 60", params)
        tokens = [r['assinatura_token'] for r in cur.fetchall()]
        novos = 0
        for t in tokens:
            if _atualizar_assinatura(cur, t) == 'signed':
                novos += 1
    return jsonify({"ok": True, "consultados": len(tokens), "assinados_agora": novos})

@app.route("/api/assinaturas/<int:aid>/atualizar", methods=["POST"])
@login_required
def api_assin_um(aid):
    """Atualiza um documento específico."""
    if not ZAPSIGN_TOKEN:
        return jsonify({"erro": "Token da ZapSign não configurado."}), 400
    cond, params = _escopo_empresa()
    with db(commit=True) as cur:
        cur.execute("SELECT assinatura_token FROM atendimentos WHERE id = %s" + cond,
                    [aid] + params)
        row = cur.fetchone()
        if not row or not row['assinatura_token']:
            return jsonify({"erro": "Este atendimento não tem documento enviado."}), 404
        status = _atualizar_assinatura(cur, row['assinatura_token'])
    if status is None:
        return jsonify({"erro": "Não foi possível consultar a ZapSign agora."}), 502
    return jsonify({"ok": True, "status": status,
                    "status_label": STATUS_ASSIN.get(status, status)})

@app.route("/api/zapsign-webhook", methods=["POST"])
def api_zapsign_webhook():
    """A ZapSign chama esta URL quando o documento muda de estado.
    Protegido pela mesma chave do alerta, passada na URL."""
    if ALERTA_CHAVE and (request.args.get("chave") or "") != ALERTA_CHAVE:
        return jsonify({"erro": "Chave inválida"}), 403
    dados = request.get_json(silent=True) or {}
    # O token do documento pode vir em nomes diferentes conforme o evento;
    # por isso procuramos em todos e usamos o webhook apenas como gatilho.
    token = ""
    for chave in ("token", "doc_token", "document_token", "external_id"):
        v = dados.get(chave)
        if isinstance(v, str) and v.strip():
            token = v.strip()
            break
    if not token and isinstance(dados.get("doc"), dict):
        token = (dados["doc"].get("token") or "").strip()
    if not token and isinstance(dados.get("document"), dict):
        token = (dados["document"].get("token") or "").strip()
    if not token:
        return jsonify({"ok": True, "ignorado": "sem token no aviso"}), 200
    try:
        with db(commit=True) as cur:
            # só mexe em documento que é nosso
            cur.execute("SELECT 1 FROM atendimentos WHERE assinatura_token = %s", (token,))
            if not cur.fetchone():
                # documento enviado pela aba "Assinar documento pronto"
                gancho = app.config.get('ASSIN_DOC_WEBHOOK')
                st = gancho(cur, token) if gancho else None
                if st:
                    return jsonify({"ok": True, "status": st})
                return jsonify({"ok": True, "ignorado": "documento não é deste sistema"}), 200
            status = _atualizar_assinatura(cur, token)
    except Exception as e:
        return jsonify({"erro": str(e)}), 500
    return jsonify({"ok": True, "status": status})

@app.route("/api/zapsign-webhook/registrar", methods=["POST"])
@login_required
def api_zapsign_registrar():
    """Cadastra o aviso automático na ZapSign, apontando para este sistema."""
    if not so_admin():
        return jsonify({"erro": "Sem permissão"}), 403
    if not ZAPSIGN_TOKEN:
        return jsonify({"erro": "Token da ZapSign não configurado."}), 400
    base = (request.host_url or "").rstrip("/")
    if base.startswith("http://") and "localhost" not in base and "127.0.0.1" not in base:
        base = "https://" + base[len("http://"):]
    destino = base + "/api/zapsign-webhook"
    if ALERTA_CHAVE:
        destino += "?chave=" + ALERTA_CHAVE
    criados, erros = [], []
    for evento in ("doc_signed", "doc_refused"):
        resp, erro = _zapsign("/user/company/webhook/", {"url": destino, "type": evento}, "POST")
        if erro:
            erros.append("%s: %s" % (evento, erro))
        else:
            criados.append(evento)
    if not criados:
        return jsonify({"erro": " | ".join(erros) or "Não foi possível cadastrar."}), 502
    return jsonify({"ok": True, "eventos": criados, "url": destino,
                    "aviso": " | ".join(erros) if erros else ""})


# ══════════════════════════════════════════════════════════════
# RECURSOS DE MULTA E SUSPENSÃO DE CNH
# ══════════════════════════════════════════════════════════════
from datetime import date, timedelta

TIPOS_PROCESSO = {
    'multa':      'Recurso de multa',
    'suspensao':  'Suspensão do direito de dirigir',
    'cassacao':   'Cassação da CNH',
}
FASES = {
    'defesa_previa': 'Defesa prévia',
    'jari':          'Recurso à JARI',
    'cetran':        'Recurso ao CETRAN',
}
ORDEM_FASES = ['defesa_previa', 'jari', 'cetran']
STATUS = {
    'a_protocolar': 'A protocolar',
    'protocolado':  'Protocolado — aguardando julgamento',
    'deferido':     'Deferido (ganhou)',
    'indeferido':   'Indeferido',
    'arquivado':    'Arquivado',
}

def _data_iso(v):
    """Aceita '2026-09-25' ou '25/09/2026'. Devolve date ou None."""
    if not v:
        return None
    if isinstance(v, date):
        return v
    v = str(v).strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(v, fmt).date()
        except ValueError:
            continue
    return None

def _calcular_prazo(data_notif, dias):
    d = _data_iso(data_notif)
    if not d:
        return None
    try:
        dias = int(dias)
    except (TypeError, ValueError):
        dias = 30
    return d + timedelta(days=dias)

def _andamento(cur, pid, descricao):
    cur.execute("""INSERT INTO processo_andamentos (processo_id,descricao,usuario)
                   VALUES (%s,%s,%s)""",
                (pid, descricao, session.get('user_nome') or ''))

def _escopo_proc():
    if session.get('perfil') == 'empresa':
        return " AND empresa_id = %s", [session.get('empresa_id')]
    return "", []

CAMPOS_PROC = """id, tipo, cliente_nome, cliente_cpf, cliente_tel, placa, ait, orgao,
                 infracao, fase, data_notificacao, prazo_dias, prazo_final, protocolo,
                 data_protocolo, status, resultado, valor_servico, status_pgto, obs,
                 user_nome, empresa_id, criado, atualizado"""

def _proc_saida(r):
    d = dict(r)
    for k in ('data_notificacao', 'prazo_final', 'data_protocolo'):
        if d.get(k):
            d[k] = d[k].isoformat()
    for k in ('criado', 'atualizado'):
        if d.get(k):
            d[k] = d[k].strftime('%d/%m/%Y %H:%M')
    d['tipo_label']   = TIPOS_PROCESSO.get(d.get('tipo'), d.get('tipo'))
    d['fase_label']   = FASES.get(d.get('fase'), d.get('fase'))
    d['status_label'] = STATUS.get(d.get('status'), d.get('status'))
    # dias restantes: negativo = vencido
    if d.get('prazo_final') and d.get('status') == 'a_protocolar':
        d['dias'] = (_data_iso(d['prazo_final']) - date.today()).days
    else:
        d['dias'] = None
    return d

@app.route("/api/processos", methods=["GET"])
@login_required
def api_proc_get():
    q      = (request.args.get("q") or "").strip().lower()
    status = (request.args.get("status") or "").strip()
    tipo   = (request.args.get("tipo") or "").strip()
    urg    = (request.args.get("urgencia") or "").strip()

    cond, params = _escopo_proc()
    if q:
        cond += (" AND (lower(cliente_nome) LIKE %s OR lower(placa) LIKE %s"
                 " OR lower(ait) LIKE %s OR lower(protocolo) LIKE %s)")
        params += ['%'+q+'%'] * 4
    if status:
        cond += " AND status = %s"; params.append(status)
    if tipo:
        cond += " AND tipo = %s"; params.append(tipo)
    if urg == 'vencidos':
        cond += " AND status = 'a_protocolar' AND prazo_final < CURRENT_DATE"
    elif urg == 'hoje':
        cond += " AND status = 'a_protocolar' AND prazo_final = CURRENT_DATE"
    elif urg == 'semana':
        cond += " AND status = 'a_protocolar' AND prazo_final BETWEEN CURRENT_DATE AND CURRENT_DATE + 7"
    elif urg == 'abertos':
        cond += " AND status IN ('a_protocolar','protocolado')"

    with db() as cur:
        cur.execute("SELECT " + CAMPOS_PROC + """ FROM processos WHERE TRUE""" + cond +
                    """ ORDER BY (status = 'a_protocolar') DESC,
                                 prazo_final ASC NULLS LAST, id DESC LIMIT 300""", params)
        itens = [_proc_saida(r) for r in cur.fetchall()]
    return jsonify({"itens": itens, "total": len(itens)})

def _resumo_prazos(cur, cond="", params=None):
    """Contagem por urgência, para o painel e para o alerta."""
    params = params or []
    cur.execute("""SELECT
          COUNT(*) FILTER (WHERE prazo_final <  CURRENT_DATE)                                AS vencidos,
          COUNT(*) FILTER (WHERE prazo_final =  CURRENT_DATE)                                AS hoje,
          COUNT(*) FILTER (WHERE prazo_final BETWEEN CURRENT_DATE + 1 AND CURRENT_DATE + 3)  AS tres_dias,
          COUNT(*) FILTER (WHERE prazo_final BETWEEN CURRENT_DATE + 4 AND CURRENT_DATE + 7)  AS semana,
          COUNT(*)                                                                           AS a_protocolar
        FROM processos
        WHERE status = 'a_protocolar' AND prazo_final IS NOT NULL""" + cond, params)
    return dict(cur.fetchone())

@app.route("/api/processos/prazos", methods=["GET"])
@login_required
def api_proc_prazos():
    cond, params = _escopo_proc()
    with db() as cur:
        resumo = _resumo_prazos(cur, cond, params)
        cur.execute("SELECT " + CAMPOS_PROC + """ FROM processos
                     WHERE status = 'a_protocolar' AND prazo_final IS NOT NULL
                       AND prazo_final <= CURRENT_DATE + 7""" + cond +
                    " ORDER BY prazo_final ASC LIMIT 100", params)
        urgentes = [_proc_saida(r) for r in cur.fetchall()]
        cur.execute("SELECT COUNT(*) AS n FROM processos WHERE status='protocolado'" + cond, params)
        resumo['aguardando'] = cur.fetchone()['n']
    return jsonify({"resumo": resumo, "urgentes": urgentes})

@app.route("/api/processos", methods=["POST"])
@login_required
def api_proc_post():
    d = request.get_json() or {}
    if not (d.get("cliente_nome") or "").strip():
        return jsonify({"erro": "Informe o nome do cliente."}), 400
    notif = _data_iso(d.get("data_notificacao"))
    if not notif:
        return jsonify({"erro": "Informe a data da notificação."}), 400
    dias  = d.get("prazo_dias") or 30
    prazo = _data_iso(d.get("prazo_final")) or _calcular_prazo(notif, dias)

    with db(commit=True) as cur:
        cur.execute("""INSERT INTO processos
            (tipo,cliente_nome,cliente_cpf,cliente_tel,placa,ait,orgao,infracao,fase,
             data_notificacao,prazo_dias,prazo_final,valor_servico,status_pgto,obs,
             user_id,user_nome,empresa_id)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
            (d.get("tipo","multa"), d.get("cliente_nome","").strip(), d.get("cliente_cpf",""),
             d.get("cliente_tel",""), (d.get("placa","") or "").upper(), d.get("ait",""),
             d.get("orgao",""), d.get("infracao",""), d.get("fase","defesa_previa"),
             notif, int(dias), prazo, d.get("valor_servico",""),
             d.get("status_pgto") or "pendente", d.get("obs",""),
             str(session.get('user_id') or ""), session.get('user_nome') or "",
             session.get('empresa_id')))
        pid = cur.fetchone()['id']
        _andamento(cur, pid, "Processo cadastrado — %s, prazo até %s" %
                   (FASES.get(d.get("fase","defesa_previa"), ""), prazo.strftime("%d/%m/%Y") if prazo else "—"))
    return jsonify({"ok": True, "id": pid})

@app.route("/api/processos/<int:pid>", methods=["GET"])
@login_required
def api_proc_um(pid):
    cond, params = _escopo_proc()
    with db() as cur:
        cur.execute("SELECT " + CAMPOS_PROC + " FROM processos WHERE id = %s" + cond,
                    [pid] + params)
        row = cur.fetchone()
        if not row:
            return jsonify({"erro": "Não encontrado"}), 404
        proc = _proc_saida(row)
        cur.execute("""SELECT id, quando, descricao, usuario FROM processo_andamentos
                       WHERE processo_id = %s ORDER BY id DESC""", (pid,))
        andamentos = [{"id": a['id'], "quando": a['quando'].strftime('%d/%m/%Y %H:%M'),
                       "descricao": a['descricao'], "usuario": a['usuario']}
                      for a in cur.fetchall()]
    return jsonify({"ok": True, "processo": proc, "andamentos": andamentos})

@app.route("/api/processos/<int:pid>", methods=["PUT"])
@login_required
def api_proc_put(pid):
    d = request.get_json() or {}
    cond, params = _escopo_proc()
    notif = _data_iso(d.get("data_notificacao"))
    dias  = d.get("prazo_dias")
    prazo = _data_iso(d.get("prazo_final"))
    if prazo is None and notif and dias:
        prazo = _calcular_prazo(notif, dias)
    with db(commit=True) as cur:
        cur.execute("""UPDATE processos SET
              tipo = COALESCE(%s,tipo), cliente_nome = COALESCE(%s,cliente_nome),
              cliente_cpf = COALESCE(%s,cliente_cpf), cliente_tel = COALESCE(%s,cliente_tel),
              placa = COALESCE(%s,placa), ait = COALESCE(%s,ait), orgao = COALESCE(%s,orgao),
              infracao = COALESCE(%s,infracao), data_notificacao = COALESCE(%s,data_notificacao),
              prazo_dias = COALESCE(%s,prazo_dias), prazo_final = COALESCE(%s,prazo_final),
              valor_servico = COALESCE(%s,valor_servico), status_pgto = COALESCE(%s,status_pgto),
              obs = COALESCE(%s,obs), atualizado = NOW()
            WHERE id = %s""" + cond,
            [d.get("tipo"), d.get("cliente_nome"), d.get("cliente_cpf"), d.get("cliente_tel"),
             (d.get("placa") or None), d.get("ait"), d.get("orgao"), d.get("infracao"),
             notif, (int(dias) if dias else None), prazo,
             d.get("valor_servico"), d.get("status_pgto"), d.get("obs"), pid] + params)
        if cur.rowcount == 0:
            return jsonify({"erro": "Não encontrado"}), 404
        _andamento(cur, pid, "Dados do processo atualizados")
    return jsonify({"ok": True})

@app.route("/api/processos/<int:pid>/protocolar", methods=["POST"])
@login_required
def api_proc_protocolar(pid):
    """Registra o protocolo: o processo sai do alerta de prazo."""
    d = request.get_json() or {}
    protocolo = (d.get("protocolo") or "").strip()
    quando    = _data_iso(d.get("data_protocolo")) or date.today()
    if not protocolo:
        return jsonify({"erro": "Informe o número do protocolo."}), 400
    cond, params = _escopo_proc()
    with db(commit=True) as cur:
        cur.execute("""UPDATE processos SET protocolo=%s, data_protocolo=%s,
                       status='protocolado', atualizado=NOW()
                       WHERE id=%s""" + cond, [protocolo, quando, pid] + params)
        if cur.rowcount == 0:
            return jsonify({"erro": "Não encontrado"}), 404
        _andamento(cur, pid, "Protocolado em %s sob nº %s" %
                   (quando.strftime("%d/%m/%Y"), protocolo))
    return jsonify({"ok": True})

@app.route("/api/processos/<int:pid>/resultado", methods=["POST"])
@login_required
def api_proc_resultado(pid):
    """Registra o julgamento. Se indeferido, pode abrir a fase seguinte."""
    d = request.get_json() or {}
    novo = d.get("status")
    if novo not in ('deferido', 'indeferido', 'arquivado'):
        return jsonify({"erro": "Resultado inválido."}), 400
    cond, params = _escopo_proc()
    with db(commit=True) as cur:
        cur.execute("SELECT fase FROM processos WHERE id=%s" + cond, [pid] + params)
        row = cur.fetchone()
        if not row:
            return jsonify({"erro": "Não encontrado"}), 404
        fase_atual = row['fase']

        cur.execute("""UPDATE processos SET status=%s, resultado=COALESCE(%s,resultado),
                       atualizado=NOW() WHERE id=%s""" + cond,
                    [novo, d.get("resultado"), pid] + params)
        _andamento(cur, pid, "%s em %s — %s" % (STATUS[novo], FASES.get(fase_atual, fase_atual),
                                                d.get("resultado") or "sem observação"))

        # Indeferido + pedido de avanço -> abre a próxima instância
        if novo == 'indeferido' and d.get("avancar"):
            i = ORDEM_FASES.index(fase_atual) if fase_atual in ORDEM_FASES else -1
            if i < 0 or i + 1 >= len(ORDEM_FASES):
                return jsonify({"ok": True, "aviso": "Não há instância seguinte nesta esfera."})
            prox   = ORDEM_FASES[i + 1]
            notif  = _data_iso(d.get("data_notificacao")) or date.today()
            dias   = int(d.get("prazo_dias") or 30)
            prazo  = _calcular_prazo(notif, dias)
            cur.execute("""UPDATE processos SET fase=%s, status='a_protocolar',
                           data_notificacao=%s, prazo_dias=%s, prazo_final=%s,
                           protocolo='', data_protocolo=NULL, atualizado=NOW()
                           WHERE id=%s""" + cond, [prox, notif, dias, prazo, pid] + params)
            _andamento(cur, pid, "Avançou para %s — novo prazo até %s" %
                       (FASES[prox], prazo.strftime("%d/%m/%Y")))
    return jsonify({"ok": True})

@app.route("/api/processos/<int:pid>/andamentos", methods=["POST"])
@login_required
def api_proc_andamento(pid):
    d = request.get_json() or {}
    texto = (d.get("descricao") or "").strip()
    if not texto:
        return jsonify({"erro": "Escreva o andamento."}), 400
    cond, params = _escopo_proc()
    with db(commit=True) as cur:
        cur.execute("SELECT 1 FROM processos WHERE id=%s" + cond, [pid] + params)
        if not cur.fetchone():
            return jsonify({"erro": "Não encontrado"}), 404
        _andamento(cur, pid, texto)
    return jsonify({"ok": True})

@app.route("/api/processos/<int:pid>", methods=["DELETE"])
@login_required
def api_proc_del(pid):
    cond, params = _escopo_proc()
    with db(commit=True) as cur:
        cur.execute("DELETE FROM processos WHERE id=%s" + cond, [pid] + params)
        if cur.rowcount == 0:
            return jsonify({"erro": "Não encontrado"}), 404
    return jsonify({"ok": True})

# ── ALERTA DIÁRIO DE PRAZOS (Telegram) ────────────────────────
def _telegram(texto):
    if not TELEGRAM_TOKEN or not TELEGRAM_CHAT_ID:
        return False, "Telegram não configurado (falta TELEGRAM_TOKEN ou TELEGRAM_CHAT_ID)."
    url = "https://api.telegram.org/bot%s/sendMessage" % TELEGRAM_TOKEN
    corpo = json.dumps({"chat_id": TELEGRAM_CHAT_ID, "text": texto,
                        "parse_mode": "HTML", "disable_web_page_preview": True}).encode()
    req = urllib.request.Request(url, data=corpo, method="POST",
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            r.read()
        return True, "enviado"
    except Exception as e:
        return False, "Falha ao enviar no Telegram: %s" % e

def _monta_alerta():
    with db() as cur:
        cur.execute("""SELECT id, cliente_nome, placa, ait, tipo, fase, prazo_final,
                              (prazo_final - CURRENT_DATE) AS dias
                       FROM processos
                       WHERE status = 'a_protocolar' AND prazo_final IS NOT NULL
                         AND prazo_final <= CURRENT_DATE + 7
                       ORDER BY prazo_final ASC""")
        linhas = [dict(r) for r in cur.fetchall()]
    if not linhas:
        return None, 0

    grupos = {"🔴 VENCIDOS": [], "🟠 VENCE HOJE": [], "🟡 PRÓXIMOS 3 DIAS": [], "🔵 ESTA SEMANA": []}
    for r in linhas:
        dias = r['dias']
        if   dias <  0: g = "🔴 VENCIDOS"
        elif dias == 0: g = "🟠 VENCE HOJE"
        elif dias <= 3: g = "🟡 PRÓXIMOS 3 DIAS"
        else:           g = "🔵 ESTA SEMANA"
        ident = " · ".join(x for x in [r['placa'], ("AIT " + r['ait']) if r['ait'] else ""] if x)
        quando = r['prazo_final'].strftime("%d/%m")
        if   dias <  0: obs = "venceu há %d dia(s)" % abs(dias)
        elif dias == 0: obs = "vence HOJE"
        else:           obs = "faltam %d dia(s)" % dias
        grupos[g].append("• <b>%s</b>%s\n   %s — %s (%s)" % (
            r['cliente_nome'], (" — " + ident) if ident else "",
            FASES.get(r['fase'], r['fase']), quando, obs))

    partes = ["<b>⚖️ PRAZOS DE RECURSO</b>", date.today().strftime("%d/%m/%Y"), ""]
    for titulo, itens in grupos.items():
        if itens:
            partes.append("<b>%s (%d)</b>" % (titulo, len(itens)))
            partes.extend(itens)
            partes.append("")
    return "\n".join(partes).strip(), len(linhas)

@app.route("/api/alerta-prazos", methods=["GET", "POST"])
def api_alerta_prazos():
    """Disparado por um agendador diário. Protegido por chave."""
    if ALERTA_CHAVE:
        if (request.args.get("chave") or "") != ALERTA_CHAVE:
            return jsonify({"erro": "Chave inválida"}), 403
    elif 'user_id' not in session:
        return jsonify({"erro": "Não autorizado"}), 401

    texto, quantos = _monta_alerta()
    if not texto:
        return jsonify({"ok": True, "enviado": False, "motivo": "Nenhum prazo nos próximos 7 dias."})
    ok, detalhe = _telegram(texto)
    return jsonify({"ok": ok, "enviado": ok, "processos": quantos, "detalhe": detalhe})

@app.route("/api/alerta-teste", methods=["POST"])
@login_required
def api_alerta_teste():
    """Botão 'testar alerta' dentro do sistema."""
    if not so_admin():
        return jsonify({"erro": "Sem permissão"}), 403
    texto, quantos = _monta_alerta()
    if not texto:
        texto, quantos = "<b>⚖️ Teste do alerta de prazos</b>\nNenhum prazo vencendo nos próximos 7 dias.", 0
    ok, detalhe = _telegram(texto)
    return jsonify({"ok": ok, "processos": quantos, "detalhe": detalhe})


# ══ AGENDA DE PRAZOS ═════════════════════════════════════════
# Lembretes por data. Sábado, domingo e feriado não são aceitos.
# O contato com o cliente é feito pelo próprio usuário (botão que abre o
# WhatsApp Web com a mensagem pronta); aqui só guardamos e marcamos "feito".

def _hoje_br():
    """Data de hoje no horário de Brasília (o servidor roda em UTC)."""
    return (datetime.utcnow() - timedelta(hours=3)).date()

def _pascoa(y):
    a = y % 19; b = y // 100; c = y % 100; d = b // 4; e = b % 4
    f = (b + 8) // 25; g = (b - f + 1) // 3; h = (19*a + b - d - g + 15) % 30
    i = c // 4; k = c % 4; l = (32 + 2*e + 2*i - h - k) % 7
    m = (a + 11*h + 22*l) // 451
    mes = (h + l - 7*m + 114) // 31; dia = ((h + l - 7*m + 114) % 31) + 1
    return date(y, mes, dia)

_FERIADOS_CACHE = {}
def _feriados(y):
    if y in _FERIADOS_CACHE:
        return _FERIADOS_CACHE[y]
    f = {date(y,1,1):"Confraternização", date(y,4,21):"Tiradentes", date(y,5,1):"Dia do Trabalho",
         date(y,7,26):"Sant'Ana (Anápolis)", date(y,7,31):"Aniv. Anápolis",
         date(y,9,7):"Independência", date(y,10,12):"N. Sra. Aparecida", date(y,11,2):"Finados",
         date(y,11,15):"Proclamação", date(y,11,20):"Consciência Negra", date(y,12,25):"Natal"}
    p = _pascoa(y)
    f[p - timedelta(days=48)] = "Carnaval"; f[p - timedelta(days=47)] = "Carnaval"
    f[p - timedelta(days=2)] = "Sexta-feira Santa"; f[p + timedelta(days=60)] = "Corpus Christi"
    _FERIADOS_CACHE[y] = f
    return f

def _bloqueio(d):
    """Devolve o motivo se a data não é dia útil, ou None."""
    if d.weekday() == 5: return "Sábado"
    if d.weekday() == 6: return "Domingo"
    return _feriados(d.year).get(d)

CAMPOS_AG = """id, os, tipo, cliente_nome, cliente_tel, processo, protocolo, resp_nome, resp_tel,
               quem, acao, data, obs, feito, feito_em, feito_por, user_nome, criado, os_id, placa, cliente_cpf,
               data_protocolo, data_vencimento, orgao, aits, cli_sexo, cli_rg, cli_rg_org, cli_cnh, cli_cnh_uf,
               cli_cep, cli_end, cli_num, cli_compl, cli_bairro, cli_cidade, cli_email,
               pesq_auto, pesq_freq, pesq_proxima, pesq_ultima, pesq_resultado,
               assinatura_token, assinatura_url, assinatura_status,
               finalizado, finalizado_em, finalizado_por, resultado, fases, tese,
               (SELECT o.numero FROM ordens_servico o WHERE o.id = agenda.os_id AND o.excluida_em IS NULL) AS os_numero"""

from zoneinfo import ZoneInfo as _ZI
_TZ_BR = _ZI("America/Sao_Paulo")
AG_NF = " AND NOT COALESCE(finalizado, FALSE)"   # processos finalizados (arquivados) saem das listas do dia a dia
AG_RESULTADOS = ("Deferido", "Indeferido", "Arquivado", "Prescrito", "Cancelado", "Outro")

def _ag_saida(r):
    d = dict(r)
    d['data'] = d['data'].isoformat() if d.get('data') else None
    d['feito_em'] = d['feito_em'].strftime('%d/%m/%Y %H:%M') if d.get('feito_em') else ''
    d['criado'] = d['criado'].strftime('%d/%m/%Y %H:%M') if d.get('criado') else ''
    fe = d.get('finalizado_em')
    if fe and fe.tzinfo:
        fe = fe.astimezone(_TZ_BR)
    d['finalizado_em'] = fe.strftime('%d/%m/%Y %H:%M') if fe else ''
    d['finalizado'] = bool(d.get('finalizado'))
    try:
        d['aits'] = json.loads(d.get('aits') or '[]')
    except Exception:
        d['aits'] = []
    try:
        d['fases'] = json.loads(d.get('fases') or '[]')
    except Exception:
        d['fases'] = []
    return d

def _ag_dados(d):
    """Normaliza e valida o que vem do formulário."""
    data_ag = _data_iso(d.get("data"))
    if not data_ag:
        return None, "Informe a data do lembrete."
    motivo = _bloqueio(data_ag)
    if motivo:
        return None, "%s é %s — escolha um dia útil." % (data_ag.strftime("%d/%m/%Y"), motivo)
    quem = d.get("quem") if d.get("quem") in ("cli", "resp", "ambos", "nin") else "cli"
    t = lambda k: (d.get(k) or "").strip()
    return {"os": t("os"), "tipo": t("tipo"), "cliente_nome": t("cliente_nome"),
            "cliente_tel": t("cliente_tel"), "processo": t("processo"), "protocolo": t("protocolo"),
            "resp_nome": t("resp_nome"), "resp_tel": t("resp_tel"), "quem": quem,
            "acao": t("acao"), "data": data_ag, "obs": t("obs"),
            "placa": re.sub(r'[^A-Z0-9]', '', t("placa").upper()), "cliente_cpf": t("cliente_cpf"),
            **_ag_extra(d)}, None

AG_EXTRA_TXT = ("orgao", "cli_sexo", "cli_rg", "cli_rg_org", "cli_cnh", "cli_cnh_uf", "cli_cep", "cli_end",
                "cli_num", "cli_compl", "cli_bairro", "cli_cidade", "cli_email",
                "assinatura_token", "assinatura_url", "assinatura_status", "tese")
AG_EXTRA = AG_EXTRA_TXT + ("data_protocolo", "data_vencimento", "aits", "fases", "pesq_auto", "pesq_freq", "pesq_proxima")
AG_FASES = ("Defesa prévia", "Recurso JARI", "Recurso CETRAN", "Ação judicial", "Defesa de autuação (multa)", "Indicação de condutor", "Outro")
AG_FASE_RES = ("Aguardando", "Deferido", "Indeferido", "Deferido em parte", "Não conhecido", "Arquivado", "Prescrito")
PESQ_FREQ = {"diaria": 1, "semanal": 7, "quinzenal": 15, "mensal": 30}

def _ag_extra(d):
    """Campos novos de Recursos: datas de protocolo/vencimento, autos de infração, dados da procuração
    e agendamento da pesquisa automática."""
    t = lambda k: (d.get(k) or "").strip() if isinstance(d.get(k), str) else ("" if d.get(k) is None else str(d.get(k)))
    out = {k: t(k) for k in AG_EXTRA_TXT}
    out["cli_email"] = out["cli_email"].lower()
    for k in ("data_protocolo", "data_vencimento"):
        dt = _data_iso(d.get(k)) if d.get(k) else None
        out[k] = dt.isoformat() if dt else ""
    a = d.get("aits")
    if isinstance(a, str):
        try:
            a = json.loads(a) if a.strip().startswith("[") else [x for x in re.split(r"[\n,;]+", a)]
        except Exception:
            a = []
    lista = []
    for x in (a or []):
        n = re.sub(r"\s+", "", str(x or "")).upper()
        if n and n not in lista:
            lista.append(n)
    out["aits"] = json.dumps(lista)
    # defesas / recursos já feitos: [{fase, protocolo, data_prot, resultado, data_res, obs}]
    f = d.get("fases")
    if isinstance(f, str):
        try:
            f = json.loads(f or "[]")
        except Exception:
            f = []
    fases = []
    for x in (f or []):
        if not isinstance(x, dict):
            continue
        y = {k: str(x.get(k) or "").strip()[:300] for k in ("fase", "protocolo", "data_prot", "resultado", "data_res", "obs")}
        for k in ("data_prot", "data_res"):
            dt = _data_iso(y[k]) if y[k] else None
            y[k] = dt.isoformat() if dt else ""
        if y["fase"]:
            y["resultado"] = y["resultado"] or "Aguardando"
            fases.append(y)
    out["fases"] = json.dumps(fases[:20])
    out["pesq_auto"] = bool(d.get("pesq_auto")) and d.get("pesq_auto") not in ("0", "false", "False")
    out["pesq_freq"] = t("pesq_freq") if t("pesq_freq") in PESQ_FREQ else ("semanal" if out["pesq_auto"] else "")
    prox = _data_iso(d.get("pesq_proxima")) if d.get("pesq_proxima") else None
    if out["pesq_auto"] and not prox:
        prox = _hoje_br()
    out["pesq_proxima"] = prox.isoformat() if (prox and out["pesq_auto"]) else ""
    return out

@app.route("/api/agenda/painel", methods=["GET"])
@login_required
def api_ag_painel():
    """Tela 'Hoje': o que é para hoje e o que ficou atrasado."""
    cond, params = _escopo_proc()
    hoje = _hoje_br()
    with db() as cur:
        cur.execute("SELECT " + CAMPOS_AG + " FROM agenda WHERE data = %s" + AG_NF + cond +
                    " ORDER BY feito, id", [hoje] + params)
        de_hoje = [_ag_saida(r) for r in cur.fetchall()]
        cur.execute("SELECT " + CAMPOS_AG + " FROM agenda WHERE data < %s AND NOT feito" + AG_NF + cond +
                    " ORDER BY data, id LIMIT 300", [hoje] + params)
        atrasados = [_ag_saida(r) for r in cur.fetchall()]
    return jsonify({"hoje": hoje.isoformat(), "itens_hoje": de_hoje, "atrasados": atrasados,
                    "pendentes": sum(1 for x in de_hoje if not x['feito']),
                    "n_atrasados": len(atrasados)})

@app.route("/api/agenda", methods=["GET"])
@login_required
def api_ag_lista():
    """Lembretes entre duas datas (?de=AAAA-MM-DD&ate=AAAA-MM-DD)."""
    de  = _data_iso(request.args.get("de"))  or _hoje_br()
    ate = _data_iso(request.args.get("ate")) or (de + timedelta(days=15))
    cond, params = _escopo_proc()
    with db() as cur:
        cur.execute("SELECT " + CAMPOS_AG + " FROM agenda WHERE data BETWEEN %s AND %s" + AG_NF + cond +
                    " ORDER BY data, feito, id LIMIT 1000", [de, ate] + params)
        itens = [_ag_saida(r) for r in cur.fetchall()]
    return jsonify({"itens": itens})

@app.route("/api/agenda/contagem", methods=["GET"])
@login_required
def api_ag_contagem():
    """Quantos lembretes cada dia já tem — para pintar o calendário."""
    hoje = _hoje_br()
    de  = _data_iso(request.args.get("de"))  or (hoje - timedelta(days=90))
    ate = _data_iso(request.args.get("ate")) or (hoje + timedelta(days=500))
    cond, params = _escopo_proc()
    with db() as cur:
        cur.execute("SELECT data, COUNT(*) AS n, COUNT(*) FILTER (WHERE NOT feito) AS p"
                    " FROM agenda WHERE data BETWEEN %s AND %s" + AG_NF + cond +
                    " GROUP BY data", [de, ate] + params)
        linhas = cur.fetchall()
    cont = {r['data'].isoformat(): r['n'] for r in linhas}
    pend = {r['data'].isoformat(): r['p'] for r in linhas if r['p']}
    return jsonify({"hoje": hoje.isoformat(), "contagem": cont, "pendentes": pend})

def _ag_busca_cond(q, cond, params):
    """Busca da agenda: nome, OS do BitDesp, OS do sistema (40000+), processo, protocolo, parceiro,
    observação, resultado, CPF, CNH, placa e autos."""
    like = '%' + q + '%'
    d = re.sub(r'\D', '', q)
    w = ["lower(cliente_nome) LIKE %s", "lower(os) LIKE %s", "lower(processo) LIKE %s", "lower(protocolo) LIKE %s",
         "lower(resp_nome) LIKE %s", "lower(obs) LIKE %s", "lower(COALESCE(resultado,'')) LIKE %s",
         "upper(placa) LIKE %s", "upper(COALESCE(aits,'')) LIKE %s", "lower(COALESCE(fases,'')) LIKE %s"]
    p = [like] * 7 + ['%' + re.sub(r'[^A-Z0-9]', '', q.upper()) + '%', '%' + re.sub(r'\s', '', q.upper()) + '%', like]
    if d:
        w += ["regexp_replace(COALESCE(cliente_cpf,''),'\\D','','g') LIKE %s", "regexp_replace(COALESCE(cli_cnh,''),'\\D','','g') LIKE %s",
              "os_id IN (SELECT id FROM ordens_servico WHERE numero::text = %s)"]
        p += ['%' + d + '%', '%' + d + '%', d]
    return cond + " AND (" + " OR ".join(w) + ")", params + p

@app.route("/api/agenda/parceiros", methods=["GET"])
@login_required
def api_ag_parceiros():
    """Despachantes parceiros / revendas: os já usados nos processos e os responsáveis das OS."""
    q = (request.args.get("q") or "").strip().lower()
    if len(q) < 2:
        return jsonify([])
    like, d = '%' + q + '%', re.sub(r'\D', '', q)
    out, vistos = [], set()
    def add(nome, tel, origem):
        nome = (nome or '').strip()
        k = nome.upper()
        if not nome or k in vistos:
            return
        vistos.add(k); out.append({"nome": nome, "tel": (tel or '').strip(), "origem": origem})
    cond, params = _escopo_proc()
    with db() as cur:
        w, p = "lower(resp_nome) LIKE %s", [like]
        if len(d) >= 4:
            w += " OR regexp_replace(resp_tel,'\\D','','g') LIKE %s"; p.append('%' + d + '%')
        cur.execute("SELECT resp_nome, resp_tel, MAX(id) AS ult, COUNT(*) AS n FROM agenda WHERE resp_nome <> '' AND (" + w + ")" + cond +
                    " GROUP BY resp_nome, resp_tel ORDER BY COUNT(*) DESC, MAX(id) DESC LIMIT 15", p + params)
        for r in cur.fetchall():
            add(r['resp_nome'], r['resp_tel'], 'recursos (%s processo%s)' % (r['n'], 's' if r['n'] > 1 else ''))
        if _tem_tabela(cur, 'clientes') and _tem_tabela(cur, 'ordens_servico'):
            cur.execute("""SELECT c.nome, COALESCE(NULLIF(c.cel,''), c.fone) AS tel, COUNT(o.id) AS n FROM clientes c
                           JOIN ordens_servico o ON o.responsavel_id = c.id AND o.excluida_em IS NULL
                           WHERE lower(c.nome) LIKE %s GROUP BY c.id, c.nome, c.cel, c.fone ORDER BY COUNT(o.id) DESC LIMIT 15""", (like,))
            for r in cur.fetchall():
                add(r['nome'], r['tel'], 'responsável em %s OS' % r['n'])
            cur.execute("SELECT nome, COALESCE(NULLIF(cel,''), fone) AS tel FROM clientes WHERE lower(nome) LIKE %s ORDER BY atualizado DESC LIMIT 10", (like,))
            for r in cur.fetchall():
                add(r['nome'], r['tel'], 'cadastro de clientes')
    return jsonify(out[:20])

@app.route("/api/agenda/<int:aid>", methods=["GET"])
@login_required
def api_ag_um(aid):
    cond, params = _escopo_proc()
    with db() as cur:
        cur.execute("SELECT " + CAMPOS_AG + " FROM agenda WHERE id = %s" + cond, [aid] + params)
        r = cur.fetchone()
    if not r:
        return jsonify({"erro": "Não encontrado"}), 404
    return jsonify(_ag_saida(r))

@app.route("/api/agenda/busca", methods=["GET"])
@login_required
def api_ag_busca():
    """Rastreio: procura por cliente, OS, processo, protocolo ou parceiro.
    ?q=texto&situacao=pendentes|feitos|todos"""
    q   = (request.args.get("q") or "").strip().lower()
    sit = (request.args.get("situacao") or "pendentes").strip()
    cond, params = _escopo_proc()
    if q:
        cond, params = _ag_busca_cond(q, cond, params)
    if sit == "pendentes":
        cond += " AND NOT feito"; ordem = "data ASC, id"
    elif sit == "feitos":
        cond += " AND feito"; ordem = "data DESC, id DESC"
    else:
        ordem = "data DESC, id DESC"
    with db() as cur:
        cur.execute("SELECT " + CAMPOS_AG + " FROM agenda WHERE TRUE" + AG_NF + cond +
                    " ORDER BY " + ordem + " LIMIT 300", params)
        itens = [_ag_saida(r) for r in cur.fetchall()]
    return jsonify({"itens": itens, "total": len(itens)})

@app.route("/api/agenda/os/<path:os_num>", methods=["GET"])
@login_required
def api_ag_por_os(os_num):
    """Lembretes futuros (não feitos) da mesma OS — evita cadastrar 2 vezes."""
    cond, params = _escopo_proc()
    with db() as cur:
        cur.execute("SELECT " + CAMPOS_AG + " FROM agenda WHERE os = %s AND data >= %s AND NOT feito" + AG_NF +
                    cond + " ORDER BY data", [os_num.strip(), _hoje_br()] + params)
        itens = [_ag_saida(r) for r in cur.fetchall()]
    return jsonify({"itens": itens})

@app.route("/api/agenda", methods=["POST"])
@login_required
def api_ag_criar():
    v, erro = _ag_dados(request.get_json() or {})
    if erro:
        return jsonify({"erro": erro}), 400
    if not v["cliente_nome"]:
        return jsonify({"erro": "Informe o cliente."}), 400
    if v["data"] < _hoje_br():
        return jsonify({"erro": "A data não pode estar no passado."}), 400
    d = request.get_json() or {}
    gancho = app.config.get('OS_DE_AGENDA')
    if gancho and not v["os"] and not str(d.get("valor_servico") or "").strip() and not str(d.get("os_vincular") or "").strip():
        return jsonify({"erro": "Informe o valor do serviço (ou 🎁 Cortesia). Só processo antigo, com Nº OS BitDesp, fica sem OS nova.",
                        "codigo": "sem_valor"}), 400
    try:
        with db(commit=True) as cur:
            cur.execute("""INSERT INTO agenda (os,tipo,cliente_nome,cliente_tel,processo,protocolo,resp_nome,resp_tel,
                               quem,acao,data,obs,user_nome,empresa_id,placa,cliente_cpf,""" + ','.join(AG_EXTRA) + """)
                           VALUES (%(os)s,%(tipo)s,%(cliente_nome)s,%(cliente_tel)s,%(processo)s,%(protocolo)s,%(resp_nome)s,
                               %(resp_tel)s,%(quem)s,%(acao)s,%(data)s,%(obs)s,%(user_nome)s,%(empresa_id)s,%(placa)s,%(cliente_cpf)s,""" + ','.join('%(' + k + ')s' for k in AG_EXTRA) + """)
                           RETURNING id""",
                        dict(v, user_nome=session.get('user_nome') or '', empresa_id=session.get('empresa_id')))
            nid = cur.fetchone()['id']
            os_num = gancho(cur, nid, d) if gancho else None
    except ValueError as e:
        return jsonify({"erro": str(e)}), 400
    return jsonify({"ok": True, "id": nid, "os_numero": os_num})

@app.route("/api/agenda/<int:aid>", methods=["PUT"])
@login_required
def api_ag_editar(aid):
    try:
        return _ag_editar(aid)
    except ValueError as e:
        return jsonify({"erro": str(e)}), 400

def _ag_editar(aid):
    """Edita ou reagenda. Se só vier 'data', é reagendamento. Processo sem OS que recebe valor
    (ou cortesia / nº de OS para vincular) passa a ter OS."""
    d = request.get_json() or {}
    cond, params = _escopo_proc()
    with db(commit=True) as cur:
        cur.execute("SELECT " + CAMPOS_AG + " FROM agenda WHERE id = %s" + cond, [aid] + params)
        atual = cur.fetchone()
        if not atual:
            return jsonify({"erro": "Não encontrado"}), 404
        base = _ag_saida(atual); base.update(d)
        v, erro = _ag_dados(base)
        if erro:
            return jsonify({"erro": erro}), 400
        mudou_data = v["data"].isoformat() != _ag_saida(atual)["data"]
        if mudou_data and v["data"] < _hoje_br():
            return jsonify({"erro": "A nova data não pode estar no passado."}), 400
        cur.execute("""UPDATE agenda SET os=%(os)s, tipo=%(tipo)s, cliente_nome=%(cliente_nome)s,
                         cliente_tel=%(cliente_tel)s, processo=%(processo)s, protocolo=%(protocolo)s, resp_nome=%(resp_nome)s,
                         resp_tel=%(resp_tel)s, quem=%(quem)s, acao=%(acao)s, data=%(data)s, obs=%(obs)s,
                         placa=%(placa)s, cliente_cpf=%(cliente_cpf)s,""" + ''.join(k + '=%(' + k + ')s, ' for k in AG_EXTRA) + """
                         feito = CASE WHEN %(mudou)s THEN FALSE ELSE feito END,
                         feito_em = CASE WHEN %(mudou)s THEN NULL ELSE feito_em END,
                         atualizado=NOW()
                       WHERE id=%(id)s""", dict(v, mudou=mudou_data, id=aid))
        gancho = app.config.get('OS_DE_AGENDA')
        os_num = gancho(cur, aid, d) if gancho else None
    return jsonify({"ok": True, "os_numero": os_num})

@app.route("/api/agenda/pesquisa/fila", methods=["GET"])
@login_required
def api_ag_pesq_fila():
    """Fila da pesquisa automática: processos com pesquisa agendada para hoje ou atrasada.
    Usado pelo robô que vai consultar o andamento (DETRAN / órgão autuador)."""
    cond, params = _escopo_proc()
    hoje = _hoje_br().isoformat()
    with db() as cur:
        cur.execute("SELECT " + CAMPOS_AG + " FROM agenda WHERE pesq_auto AND (pesq_proxima = '' OR pesq_proxima <= %s)" + AG_NF + cond +
                    " ORDER BY pesq_proxima, id LIMIT 500", [hoje] + params)
        itens = [_ag_saida(r) for r in cur.fetchall()]
    campos = ("id", "tipo", "cliente_nome", "cliente_cpf", "cli_cnh", "cli_cnh_uf", "placa", "processo", "protocolo",
              "data_protocolo", "data_vencimento", "orgao", "aits", "pesq_freq", "pesq_proxima", "pesq_ultima", "os_numero")
    return jsonify({"hoje": hoje, "itens": [{k: x.get(k) for k in campos} for x in itens]})

@app.route("/api/agenda/<int:aid>/pesquisa", methods=["POST"])
@login_required
def api_ag_pesq_resultado(aid):
    """O robô (ou alguém) grava o resultado da pesquisa e o sistema agenda a próxima."""
    from datetime import timedelta
    d = request.get_json() or {}
    res = (d.get("resultado") or "").strip()[:4000]
    cond, params = _escopo_proc()
    with db(commit=True) as cur:
        cur.execute("SELECT pesq_freq FROM agenda WHERE id = %s" + cond, [aid] + params)
        r = cur.fetchone()
        if not r:
            return jsonify({"erro": "Não encontrado"}), 404
        prox = (_hoje_br() + timedelta(days=PESQ_FREQ.get(r['pesq_freq'] or 'semanal', 7))).isoformat()
        cur.execute("""UPDATE agenda SET pesq_ultima = %s, pesq_resultado = %s, pesq_proxima = %s, atualizado = NOW()
                       WHERE id = %s""", ((datetime.utcnow() - timedelta(hours=3)).strftime('%d/%m/%Y %H:%M'), res, prox, aid))
    return jsonify({"ok": True, "pesq_proxima": prox})

@app.route("/api/agenda/<int:aid>/feito", methods=["POST"])
@login_required
def api_ag_feito(aid):
    feito = bool((request.get_json() or {}).get("feito", True))
    cond, params = _escopo_proc()
    with db(commit=True) as cur:
        cur.execute("""UPDATE agenda SET feito=%s,
                         feito_em = CASE WHEN %s THEN NOW() ELSE NULL END,
                         feito_por = CASE WHEN %s THEN %s ELSE '' END, atualizado=NOW()
                       WHERE id=%s""" + cond,
                    [feito, feito, feito, session.get('user_nome') or '', aid] + params)
        if cur.rowcount == 0:
            return jsonify({"erro": "Não encontrado"}), 404
    return jsonify({"ok": True})

@app.route("/api/agenda/<int:aid>/finalizar", methods=["POST"])
@login_required
def api_ag_finalizar(aid):
    """Processo resolvido: arquiva (sai de Hoje/Atrasados/calendário e vai para a aba Finalizados).
    Leva junto os outros lembretes pendentes do mesmo processo (mesma OS ou mesmo nº de processo).
    {"finalizar": false} reabre só este."""
    d = request.get_json() or {}
    fin = d.get("finalizar", True) not in (False, 0, "0", "false")
    res = (d.get("resultado") or "").strip()[:40]
    nota = (d.get("obs") or "").strip()
    quem = session.get('user_nome') or ''
    cond, params = _escopo_proc()
    with db(commit=True) as cur:
        cur.execute("SELECT id, os, os_id, processo, obs FROM agenda WHERE id=%s" + cond, [aid] + params)
        r = cur.fetchone()
        if not r:
            return jsonify({"erro": "Não encontrado"}), 404
        if not fin:
            cur.execute("""UPDATE agenda SET finalizado=FALSE, finalizado_em=NULL, finalizado_por='', resultado='',
                             finalizado_junto=NULL, feito=FALSE, feito_em=NULL, feito_por='', atualizado=NOW()
                           WHERE id=%s OR finalizado_junto=%s""", (aid, aid))
            return jsonify({"ok": True, "n": cur.rowcount})
        if not res:
            return jsonify({"erro": "Escolha o resultado."}), 400
        obs = r['obs'] or ''
        if nota:
            obs = (obs + "\n" if obs else "") + "FINALIZADO (" + res + "): " + nota
        cur.execute("""UPDATE agenda SET finalizado=TRUE, finalizado_em=NOW(), finalizado_por=%s, resultado=%s,
                         feito=TRUE, feito_em=COALESCE(feito_em, NOW()),
                         feito_por=CASE WHEN feito THEN feito_por ELSE %s END,
                         pesq_auto=FALSE, pesq_proxima='', obs=%s, finalizado_junto=NULL, atualizado=NOW() WHERE id=%s""",
                    (quem, res, quem, obs, aid))
        irmaos, ps = [], []
        if r['os_id']:
            irmaos.append("os_id = %s"); ps.append(r['os_id'])
        if (r['os'] or '').strip():
            irmaos.append("os = %s"); ps.append(r['os'].strip())
        if re.sub(r'\D', '', r['processo'] or ''):
            irmaos.append("processo = %s"); ps.append(r['processo'])
        n = 1
        if irmaos:
            cur.execute("""UPDATE agenda SET finalizado=TRUE, finalizado_em=NOW(), finalizado_por=%s, resultado=%s,
                             feito=TRUE, feito_em=COALESCE(feito_em, NOW()),
                             feito_por=CASE WHEN feito THEN feito_por ELSE %s END,
                             pesq_auto=FALSE, pesq_proxima='', finalizado_junto=%s, atualizado=NOW()
                           WHERE id <> %s AND NOT feito AND NOT COALESCE(finalizado, FALSE) AND (""" +
                        " OR ".join(irmaos) + ")" + cond, [quem, res, quem, aid, aid] + ps + params)
            n += cur.rowcount
    return jsonify({"ok": True, "n": n})

@app.route("/api/agenda/finalizados", methods=["GET"])
@login_required
def api_ag_finalizados():
    """Aba Finalizados: processos arquivados. ?q=texto"""
    q = (request.args.get("q") or "").strip().lower()
    cond, params = _escopo_proc()
    if q:
        cond, params = _ag_busca_cond(q, cond, params)
    with db() as cur:
        cur.execute("SELECT " + CAMPOS_AG + " FROM agenda WHERE COALESCE(finalizado, FALSE) AND finalizado_junto IS NULL" + cond +
                    " ORDER BY finalizado_em DESC NULLS LAST, id DESC LIMIT 500", params)
        itens = [_ag_saida(r) for r in cur.fetchall()]
        cur.execute("SELECT COUNT(*) AS n FROM agenda WHERE COALESCE(finalizado, FALSE) AND finalizado_junto IS NULL" + _escopo_proc()[0],
                    _escopo_proc()[1])
        total = cur.fetchone()['n']
    return jsonify({"itens": itens, "total": total})

@app.route("/api/agenda/<int:aid>", methods=["DELETE"])
@login_required
def api_ag_excluir(aid):
    cond, params = _escopo_proc()
    with db(commit=True) as cur:
        cur.execute("DELETE FROM agenda WHERE id=%s" + cond, [aid] + params)
        if cur.rowcount == 0:
            return jsonify({"erro": "Não encontrado"}), 404
    return jsonify({"ok": True})


# ══ ROBÔ DIÁRIO OFICIAL (DOE-GO) ═════════════════════════════
# Procura os clientes marcados na Agenda com Tipo "Aguardando Diário Oficial"
# nas publicações do DETRAN no Diário Oficial de Goiás.
# Roda sozinho 1x por dia (quando alguém abre o sistema) ou no botão
# "Conferir agora". O resultado fica na aba "📰 Diário Oficial" da Agenda.
import threading, unicodedata, time as _time
from urllib.parse import quote as _quote

DOE_BASE   = "https://diariooficial.abc.go.gov.br"
DOE_API    = DOE_BASE + "/busca/busca/buscar/query/{pag}/di:{di}/df:{df}/?1=1&q={q}"
DOE_PAGINA = DOE_BASE + "/portal/edicoes/download/{diario}/{pagina}"
DOE_BUSCAS = ["CPASCNH", '"Suspensão do Direito de Dirigir"', '"Suspensão de CNH"', '"Cassação do Direito de Dirigir"',
              '"Processo Administrativo de Suspensão"', '"Processo Administrativo de Cassação"']
DOE_DIAS_PADRAO = 15          # janela de cada conferência automática
DOE_INTERVALO_H = 20          # roda sozinho se a última conferência tiver mais que isso
DOE_CONECTORES  = {"DA", "DE", "DO", "DAS", "DOS", "E"}
_DOE_TRAVA = threading.Lock()
datetime.strptime('2000-01-01', '%Y-%m-%d')   # carrega o _strptime antes das threads (evita trava de import)

SCHEMA_DIARIO = """
CREATE TABLE IF NOT EXISTS diario_achados (
    id           BIGSERIAL PRIMARY KEY,
    criado       TIMESTAMPTZ DEFAULT NOW(),
    chave        TEXT UNIQUE,
    cliente_nome TEXT DEFAULT '',
    processo     TEXT DEFAULT '',
    por          TEXT DEFAULT '',
    tipo_pub     TEXT DEFAULT '',
    data_pub     DATE,
    pagina       INTEGER,
    diario_id    TEXT DEFAULT '',
    prazo        DATE,
    link         TEXT DEFAULT '',
    trecho       TEXT DEFAULT '',
    agenda_id    BIGINT,
    visto        BOOLEAN DEFAULT FALSE,
    visto_por    TEXT DEFAULT '',
    visto_em     TIMESTAMPTZ,
    empresa_id   TEXT
);
CREATE INDEX IF NOT EXISTS diario_visto_idx ON diario_achados (visto, data_pub);
ALTER TABLE IF EXISTS diario_achados ADD COLUMN IF NOT EXISTS pagina_edital INTEGER;
"""
try:
    if DATABASE_URL:
        with db(commit=True) as _c:
            _c.execute("SELECT pg_advisory_xact_lock(918273646)")
            _c.execute(SCHEMA_DIARIO)
except Exception as _e:
    print("Diário Oficial: erro ao criar tabela: %s" % _e)


def _doe_norm(t):
    t = unicodedata.normalize("NFKD", str(t or ""))
    return "".join(c for c in t if not unicodedata.combining(c)).upper()

def _doe_dig(t):
    return re.sub(r"\D", "", str(t or ""))

def _doe_status_get():
    try:
        with db() as cur:
            cur.execute("SELECT valor FROM config WHERE chave='diario_status'")
            r = cur.fetchone()
        return json.loads(r['valor']) if r and r['valor'] else {}
    except Exception:
        return {}

def _doe_status_set(st):
    with db(commit=True) as cur:
        cur.execute("""INSERT INTO config (chave, valor, atualizado) VALUES ('diario_status', %s, NOW())
                       ON CONFLICT (chave) DO UPDATE SET valor = EXCLUDED.valor, atualizado = NOW()""",
                    (json.dumps(st, ensure_ascii=False),))

def _doe_buscar(q, di, df, max_pag=60):
    """Todas as páginas de resultado de uma busca no DOE-GO, entre as datas."""
    achados = []
    for pag in range(max_pag):
        url = DOE_API.format(pag=pag, di=di, df=df, q=_quote(q))
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Diego Despachante - monitor DOE)",
                                                   "Accept": "application/json"})
        hits = None
        for tent in range(3):
            try:
                with urllib.request.urlopen(req, timeout=40) as r:
                    hits = json.loads(r.read().decode("utf-8"))["hits"]["hits"]
                break
            except Exception as e:
                if tent == 2:
                    raise RuntimeError("não consegui consultar o Diário Oficial (%s)" % e)
                _time.sleep(3)
        if not hits:
            break
        achados += [h.get("_source", {}) for h in hits]
        _time.sleep(0.4)
        if len(hits) < 10:
            break
    return achados

def _doe_clientes():
    """Só os lembretes da Agenda marcados com Tipo "Aguardando Diário Oficial"
    (aceita também o texto na observação). Usa o nome do cliente e o nº do processo."""
    vistos, lista = set(), []
    with db() as cur:
        cur.execute("""SELECT DISTINCT cliente_nome, processo, empresa_id FROM agenda
                       WHERE data >= CURRENT_DATE - 365 AND NOT COALESCE(finalizado, FALSE)
                         AND (translate(lower(tipo), 'áàâã', 'aaaa') LIKE '%%aguardando diario oficial%%'
                              OR translate(lower(obs), 'áàâã', 'aaaa') LIKE '%%aguardando diario oficial%%')""")
        linhas = [dict(r) for r in cur.fetchall()]
    for r in linhas:
        nome = (r.get('cliente_nome') or '').strip()
        proc = _doe_dig(r.get('processo'))
        k = (_doe_norm(nome), proc)
        if (not nome and not proc) or k in vistos:
            continue
        vistos.add(k)
        lista.append({"nome": nome, "processo": proc, "cpf": "", "empresa_id": r.get('empresa_id')})
    return lista

def _doe_nome_bate(nome, texto_norm):
    """Todas as palavras do nome perto uma da outra (a tabela do DOE quebra o
    nome com CPF e nº do processo no meio). Devolve o trecho ou ''."""
    partes = [p for p in _doe_norm(nome).split() if p not in DOE_CONECTORES]
    if len(partes) < 2:
        return ""
    janela = len(nome) + 140
    for m in re.finditer(r"\b" + re.escape(partes[0]) + r"\b", texto_norm):
        trecho = texto_norm[m.start(): m.start() + janela]
        if all(re.search(r"\b" + re.escape(p) + r"\b", trecho) for p in partes[1:]):
            return trecho
    return ""

def _doe_tipo(texto):
    t = _doe_norm(texto)
    if "CETRAN" in t:
        return "CETRAN – julgamento de recurso"
    if "RECURSO A JARI" in t or "PENALIDADE IMPOSTA" in t:
        return "Penalidade aplicada – prazo p/ recurso à JARI"
    if "APRESENTAR DEFESA" in t or "FOI INSTAURADO" in t or "INSTAURACAO DO PROCESSO" in t or "INSTAURACAO DE PROCESSO" in t:
        return ("Instauração (pontuação) – prazo p/ defesa prévia" if "PONTUACAO" in t or "SOMATORIO DE PONTOS" in t
                else "Instauração – prazo p/ defesa prévia")
    if "JARI" in t:
        return "JARI – resultado de recurso"
    if "CASSACAO" in t:
        return "Cassação do direito de dirigir"
    return "Publicação DETRAN (conferir)"

# "até o dia 14/12/2026" ou "ATÉ A DATA DO DIA 23/11/2026" (edital de pontuação)
_DOE_PRAZO = re.compile(r"at[eé]\s+(?:a\s+data\s+do|o)\s+dia\s+(\d{2}/\d{2}/\d{4})", re.I)

def _doe_paginas_do_dia(dia, cache):
    """Todas as páginas do Diário de um dia (para achar o cabeçalho do edital
    quando o cliente cai numa página que só tem a continuação da tabela)."""
    if dia not in cache:
        try:
            cache[dia] = _doe_buscar('"Diário Oficial"', dia, dia, max_pag=40)
        except Exception:
            cache[dia] = []
    return cache[dia]

def _doe_prazo(src, todas, cache_dia):
    """'até o dia dd/mm/aaaa' na página; se não tiver, nas até 15 páginas anteriores
    da mesma edição (primeiro nas já lidas, depois buscando as páginas do dia)."""
    txt = src.get("conteudo", "") or ""
    m = _DOE_PRAZO.search(txt)
    pag, did = int(src.get("pagina") or 0), str(src.get("diario_id"))
    if m:
        return m.group(1), txt, pag
    def procura(lista):
        ant = sorted([s for s in lista if str(s.get("diario_id")) == did and pag - 15 <= int(s.get("pagina") or 0) < pag],
                     key=lambda s: -int(s.get("pagina") or 0))
        juntas = txt
        for s in ant:
            c = s.get("conteudo", "") or ""
            juntas = c + " " + juntas
            m = _DOE_PRAZO.search(c)
            if m:
                return m.group(1), juntas, int(s.get("pagina") or 0)
        return None
    r = procura(todas.values())
    if r:
        return r
    r = procura(_doe_paginas_do_dia(str(src.get("data", ""))[:10], cache_dia))
    return r or ("", txt, None)

def _doe_conferir(dias=DOE_DIAS_PADRAO, quem="automático"):
    """Faz a conferência e grava os achados novos. Só uma por vez."""
    if not _DOE_TRAVA.acquire(blocking=False):
        return
    inicio = datetime.utcnow() - timedelta(hours=3)
    st = _doe_status_get()
    st.update({"rodando": True, "inicio": inicio.strftime("%d/%m/%Y %H:%M"), "quem": quem, "erro": ""})
    try:
        _doe_status_set(st)
        df = _hoje_br(); di = df - timedelta(days=int(dias))
        di_s, df_s = di.isoformat(), df.isoformat()
        clientes = _doe_clientes()
        paginas = {}
        cache_dia = {}
        def junta(lista):
            for s in lista:
                paginas["%s_%s" % (s.get("diario_id"), s.get("pagina"))] = s
        for q in DOE_BUSCAS:
            junta(_doe_buscar(q, di_s, df_s))
        for c in clientes:                      # busca direta do nº (pega publicação fora do padrão)
            if len(c["processo"]) >= 12:
                junta(_doe_buscar(c["processo"], di_s, df_s, max_pag=3))
        novos = 0
        with db(commit=True) as cur:
            for s in paginas.values():
                txt = s.get("conteudo", "") or ""
                norm = _doe_norm(txt)
                sem_esp = re.sub(r"\s", "", txt)
                for c in clientes:
                    por, trecho = "", ""
                    if len(c["processo"]) >= 12 and (c["processo"] in txt or c["processo"] in sem_esp):
                        por = "Processo (confirmado)"
                        i = txt.find(c["processo"]); trecho = txt[max(0, i - 80): i + 120] if i >= 0 else ""
                    elif c["nome"]:
                        trecho = _doe_nome_bate(c["nome"], norm)
                        if trecho:
                            cpf = c["cpf"]
                            por = ("Nome + CPF (confirmado)" if len(cpf) == 11 and cpf[3:9] in _doe_dig(trecho)
                                   else "Nome (conferir se é o mesmo cliente)")
                    if not por:
                        continue
                    prazo_txt, ctx, pag_edital = _doe_prazo(s, paginas, cache_dia)
                    chave = "%s|%s|%s" % (c["processo"] or _doe_norm(c["nome"]), s.get("diario_id"), s.get("pagina"))
                    trecho = re.sub(r"\d{3}\.\d{3}\.\d{3}-\d{2}", "***", re.sub(r"\s+", " ", trecho))[:300]
                    cur.execute("""INSERT INTO diario_achados (chave, cliente_nome, processo, por, tipo_pub, data_pub,
                                       pagina, diario_id, prazo, link, trecho, empresa_id, pagina_edital)
                                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (chave) DO UPDATE
                                     SET tipo_pub = CASE WHEN diario_achados.prazo IS NULL THEN EXCLUDED.tipo_pub
                                                         ELSE diario_achados.tipo_pub END,
                                         prazo = COALESCE(diario_achados.prazo, EXCLUDED.prazo),
                                         pagina_edital = COALESCE(diario_achados.pagina_edital, EXCLUDED.pagina_edital)
                                   WHERE (diario_achados.prazo IS NULL AND EXCLUDED.prazo IS NOT NULL)
                                      OR (diario_achados.pagina_edital IS NULL AND EXCLUDED.pagina_edital IS NOT NULL)
                                   RETURNING (xmax = 0) AS inserido""",
                                (chave, c["nome"], c["processo"], por, _doe_tipo(ctx),
                                 _data_iso(str(s.get("data", ""))[:10]), int(s.get("pagina") or 0),
                                 str(s.get("diario_id") or ""), _data_iso(prazo_txt),
                                 DOE_PAGINA.format(diario=s.get("diario_id"), pagina=s.get("pagina")),
                                 trecho, c.get("empresa_id"), pag_edital))
                    r_ins = cur.fetchone()
                    novos += 1 if (r_ins and r_ins['inserido']) else 0
        fim = datetime.utcnow() - timedelta(hours=3)
        st.update({"rodando": False, "ultima": fim.strftime("%d/%m/%Y %H:%M"), "ultima_iso": fim.isoformat(),
                   "periodo": "%s a %s" % (di.strftime("%d/%m/%Y"), df.strftime("%d/%m/%Y")),
                   "clientes": len(clientes), "paginas": len(paginas), "novos": novos, "erro": ""})
    except Exception as e:
        fim = datetime.utcnow() - timedelta(hours=3)
        st.update({"rodando": False, "erro": str(e), "erro_em": fim.strftime("%d/%m/%Y %H:%M"),
                   "ultima_iso": fim.isoformat()})
        print("Diário Oficial: %s" % e)
    finally:
        try:
            _doe_status_set(st)
        finally:
            _DOE_TRAVA.release()

def _doe_disparar(dias=DOE_DIAS_PADRAO, quem="automático"):
    threading.Thread(target=_doe_conferir, args=(dias, quem), daemon=True).start()

def _doe_precisa_rodar(st):
    if st.get("rodando") and not _DOE_TRAVA.locked():
        return True                                  # ficou marcado de um deploy que caiu no meio
    try:
        ult = datetime.fromisoformat(st.get("ultima_iso") or "")
    except ValueError:
        return True
    return (datetime.utcnow() - timedelta(hours=3)) - ult > timedelta(hours=DOE_INTERVALO_H)

@app.route("/api/diario", methods=["GET"])
@login_required
def api_diario():
    """Relatório: achados + situação da última conferência. Dispara a conferência
    automática se a última tiver mais de DOE_INTERVALO_H horas."""
    st = _doe_status_get()
    if not _DOE_TRAVA.locked() and _doe_precisa_rodar(st):
        _doe_disparar()
        st["rodando"] = True
    sit = (request.args.get("situacao") or "novos").strip()
    cond, params = _escopo_proc()
    if sit == "novos":
        cond += " AND NOT visto"
    with db() as cur:
        cur.execute("""SELECT id, cliente_nome, processo, por, tipo_pub, data_pub, pagina, pagina_edital, prazo, link, trecho,
                              agenda_id, visto, visto_por, visto_em, criado
                       FROM diario_achados WHERE TRUE""" + cond +
                    " ORDER BY visto, data_pub DESC, id DESC LIMIT 300", params)
        itens = []
        for r in cur.fetchall():
            d = dict(r)
            d['data_pub'] = d['data_pub'].isoformat() if d['data_pub'] else None
            d['prazo'] = d['prazo'].isoformat() if d['prazo'] else None
            d['visto_em'] = d['visto_em'].strftime('%d/%m/%Y %H:%M') if d['visto_em'] else ''
            d['criado'] = d['criado'].strftime('%d/%m/%Y %H:%M') if d['criado'] else ''
            itens.append(d)
        c2, p2 = _escopo_proc()
        cur.execute("SELECT COUNT(*) AS n FROM diario_achados WHERE NOT visto" + c2, p2)
        n_novos = cur.fetchone()['n']
    return jsonify({"status": st, "itens": itens, "novos": n_novos})

@app.route("/api/diario/conferir", methods=["POST"])
@login_required
def api_diario_conferir():
    """Botão 'Conferir agora'. Roda em segundo plano; a tela acompanha pelo /api/diario."""
    try:
        dias = max(1, min(int((request.get_json() or {}).get("dias") or DOE_DIAS_PADRAO), 365))
    except (TypeError, ValueError):
        dias = DOE_DIAS_PADRAO
    if _DOE_TRAVA.locked():
        return jsonify({"ok": True, "msg": "Já existe uma conferência rodando."})
    _doe_disparar(dias, session.get('user_nome') or 'usuário')
    return jsonify({"ok": True, "msg": "Conferência iniciada (%d dias)." % dias})

@app.route("/api/diario/<int:did>/visto", methods=["POST"])
@login_required
def api_diario_visto(did):
    visto = bool((request.get_json() or {}).get("visto", True))
    agenda_id = (request.get_json() or {}).get("agenda_id")
    cond, params = _escopo_proc()
    with db(commit=True) as cur:
        cur.execute("""UPDATE diario_achados SET visto=%s,
                         visto_por = CASE WHEN %s THEN %s ELSE '' END,
                         visto_em  = CASE WHEN %s THEN NOW() ELSE NULL END,
                         agenda_id = COALESCE(%s, agenda_id)
                       WHERE id=%s""" + cond,
                    [visto, visto, session.get('user_nome') or '', visto, agenda_id, did] + params)
        if cur.rowcount == 0:
            return jsonify({"erro": "Não encontrado"}), 404
    return jsonify({"ok": True})

@app.route("/api/diario-cron", methods=["GET", "POST"])
def api_diario_cron():
    """Para um agendador externo (ex.: cron-job.org) chamar 1x por dia. Protegido pela ALERTA_CHAVE."""
    if not ALERTA_CHAVE or (request.args.get("chave") or "") != ALERTA_CHAVE:
        return jsonify({"erro": "Chave inválida"}), 403
    if not _DOE_TRAVA.locked():
        _doe_disparar(quem="agendador")
    return jsonify({"ok": True})


# ── MÓDULO ORDEM DE SERVIÇO (modelo BitDesp) ──────────────────
from os_modulo import registrar as _registrar_os
if DATABASE_URL:
    _registrar_os(app, db, login_required)

# ── PREENCHIMENTO AUTOMÁTICO DA OS (placa e CPF pela API Full) ──
try:
    from consultas_auto import registrar as _registrar_auto
    _registrar_auto(app, login_required)
except Exception as _e:
    print('consultas_auto não carregou:', _e)

# ── LINK PARA O CLIENTE PREENCHER A PROCURAÇÃO ATPV-e ──
try:
    from link_cliente import registrar as _registrar_link_cli
    if DATABASE_URL:
        _registrar_link_cli(app, db, login_required)
except Exception as _e_link:
    print("Link do cliente não carregou: %s" % _e_link)

# ── PAINEL DO WHATSAPP (só o Diego): avisos do robô claude-whatsapp-diego ──
try:
    from whatsapp_painel import registrar as _registrar_wa
    if DATABASE_URL:
        _registrar_wa(app, db, login_required)
except Exception as _e_wa:
    print("Painel do WhatsApp não carregou: %s" % _e_wa)

# ── CONSULTAS: laudo de leilão pela placa (APIBrasil + API Full) ──
try:
    from laudo_leilao import registrar as _registrar_laudo
    if DATABASE_URL:
        _registrar_laudo(app, db, login_required)
except Exception as _e_laudo:
    print("Laudo de leilão não carregou: %s" % _e_laudo)

# ── CONSULTAS: emissão de documentos (CRLV-e) ──
try:
    from emissao_docs import registrar as _registrar_emissao
    if DATABASE_URL:
        _registrar_emissao(app, db, login_required)
except Exception as _e_emis:
    print("Emissão de documentos não carregou: %s" % _e_emis)

# ── CONSULTAS: consulta CPF completa (CPF Ultra Premium, PDF da API Full) ──
try:
    from consulta_cpf import registrar as _registrar_cpf
    if DATABASE_URL:
        _registrar_cpf(app, db, login_required)
except Exception as _e_cpf:
    print("Consulta CPF não carregou: %s" % _e_cpf)

# ── CONSULTAS: comunicado de venda (API Carven) ──
try:
    from comunicado_venda import registrar as _registrar_comunicado
    if DATABASE_URL:
        _registrar_comunicado(app, db, login_required)
except Exception as _e_cv:
    print("Comunicado de venda não carregou: %s" % _e_cv)

# ── CONSULTAS: consultas restritas (API FetchBrasil — só quando as outras não resolverem) ──
try:
    from consultas_restritas import registrar as _registrar_restritas
    if DATABASE_URL:
        _registrar_restritas(app, db, login_required)
except Exception as _e_rs:
    print("Consultas restritas não carregou: %s" % _e_rs)

# ── CONSULTAS: saldo das APIs (só admin) ──
try:
    from saldos_api import registrar as _registrar_saldos
    if DATABASE_URL:
        _registrar_saldos(app, db, login_required)
except Exception as _e_sald:
    print("Saldos das APIs não carregou: %s" % _e_sald)

# ── VENDEDORES das lojas parceiras (e-mail de cada um) ──
try:
    from vendedores import registrar as _registrar_vendedores
    if DATABASE_URL:
        _registrar_vendedores(app, db, login_required)
except Exception as _e_vend:
    print("Vendedores não carregou: %s" % _e_vend)

# ── EMITIR CRLV pelo robô do SNA (lojas parceiras e equipe) ──
try:
    from crlv_robo import registrar as _registrar_crlv_robo
    if DATABASE_URL:
        _registrar_crlv_robo(app, db, login_required)
except Exception as _e_crlv:
    print("Emitir CRLV (robô) não carregou: %s" % _e_crlv)

# ── CONSULTA DETALHADA (robô do SNA) para as concessionárias ──
try:
    from consulta_det import registrar as _registrar_consulta_det
    if DATABASE_URL:
        _registrar_consulta_det(app, db, login_required)
except Exception as _e_cdet:
    print("Consulta detalhada não carregou: %s" % _e_cdet)

# ── CERTIFICADOS DIGITAIS: controle de vencimento ──
try:
    from certificados import registrar as _registrar_certificados
    if DATABASE_URL:
        _registrar_certificados(app, db, login_required)
except Exception as _e_cert:
    print("Certificados não carregou: %s" % _e_cert)

# ── ASSINAR DOCUMENTO PRONTO (PDF feito fora do sistema → link ZapSign) ──
try:
    from assinar_documento import registrar as _registrar_assin_doc
    if DATABASE_URL:
        _registrar_assin_doc(app, db, login_required)
except Exception as _e_adoc:
    print("Assinar documento não carregou: %s" % _e_adoc)

# ── ALFA: assistente do escritório (só consulta) ──────────────
try:
    from alfa import registrar as _registrar_alfa
    if DATABASE_URL:
        _registrar_alfa(app, db, login_required)
except Exception as _e_alfa:
    print("Alfa não carregou: %s" % _e_alfa)


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=False)

# ── PESQUISA AUTOMÁTICA DE PROCESSOS (robô do Expresso / gov.br no robo-detran) ──
try:
    from pesquisa_robo import registrar as _registrar_pesquisa_robo
    if DATABASE_URL:
        _registrar_pesquisa_robo(app, db, login_required)
except Exception as _e_pr:
    print("Pesquisa automática não carregou: %s" % _e_pr)
