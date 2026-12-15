# -*- coding: utf-8 -*-
"""Controle de vistorias (aba "🔍 Vistorias" dentro de Ordens de Serviço).

Cada vistoria levada por um funcionário vira um registro: data, placa, cliente, quem levou,
onde (vistoriadora), valor e como foi paga:
    pagamento = 'acerto'  → o escritório paga a vistoriadora no acerto (semanal / quinzenal / mensal)
                'direto'  → o cliente pagou direto na vistoriadora (o escritório não deve nada a ela)
    cliente_pagou         → o cliente já pagou a vistoria ao escritório (só conta quando é 'acerto')
O acerto com a vistoriadora fecha um período e marca as vistorias 'acerto' como pagas (acerto_id).
A vistoria pode ser ligada a uma OS (os_id); a OS mostra as vistorias dela.
"""
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation

from flask import jsonify, request, session

SCHEMA = """
CREATE TABLE IF NOT EXISTS vistoria_acertos (
    id BIGSERIAL PRIMARY KEY,
    local TEXT DEFAULT '',
    periodo_de DATE, periodo_ate DATE,
    qtd INTEGER DEFAULT 0,
    valor NUMERIC(12,2) DEFAULT 0,
    pago_em DATE,
    obs TEXT DEFAULT '', user_nome TEXT DEFAULT '', criado TIMESTAMPTZ DEFAULT NOW(),
    desfeito_em TIMESTAMPTZ, desfeito_por TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS vistorias (
    id BIGSERIAL PRIMARY KEY,
    data DATE NOT NULL,
    placa TEXT DEFAULT '',
    cliente TEXT DEFAULT '',
    os_id BIGINT REFERENCES ordens_servico(id) ON DELETE SET NULL,
    funcionario TEXT DEFAULT '',
    local TEXT DEFAULT '',
    valor NUMERIC(12,2) DEFAULT 0,
    pagamento TEXT DEFAULT 'acerto',
    cliente_pagou BOOLEAN DEFAULT FALSE,
    resultado TEXT DEFAULT '',
    acerto_id BIGINT REFERENCES vistoria_acertos(id) ON DELETE SET NULL,
    obs TEXT DEFAULT '',
    user_nome TEXT DEFAULT '', criado TIMESTAMPTZ DEFAULT NOW(), atualizado TIMESTAMPTZ DEFAULT NOW(),
    excluido_em TIMESTAMPTZ, excluido_por TEXT DEFAULT '');
CREATE INDEX IF NOT EXISTS vistorias_data_idx ON vistorias (data);
CREATE INDEX IF NOT EXISTS vistorias_os_idx ON vistorias (os_id);
CREATE INDEX IF NOT EXISTS vistorias_placa_idx ON vistorias (placa);
-- funcionário que levou a pedido de outro; pagamento registrado depois (data e observação)
ALTER TABLE vistorias ADD COLUMN IF NOT EXISTS pedido_por TEXT DEFAULT '';
ALTER TABLE vistorias ADD COLUMN IF NOT EXISTS cliente_pago_em DATE;
ALTER TABLE vistorias ADD COLUMN IF NOT EXISTS pago_obs TEXT DEFAULT '';
ALTER TABLE vistorias ADD COLUMN IF NOT EXISTS pago_por TEXT DEFAULT '';
"""

BRT = timezone(timedelta(hours=-3))
PAGAMENTOS = {"acerto": "Escritório paga no acerto", "direto": "Cliente pagou direto na vistoria"}
RESULTADOS = {"": "—", "aprovada": "Aprovada", "reprovada": "Reprovada"}
VALOR_PADRAO = Decimal("108.00")


def _hoje():
    return datetime.now(BRT).date()


def _eu():
    return session.get('user_nome') or ''


def _admin():
    return session.get('perfil') == 'admin'


def _num(v, padrao=Decimal('0')):
    if v is None or v == '':
        return padrao
    if isinstance(v, (int, float, Decimal)):
        return Decimal(str(v)).quantize(Decimal('0.01'))
    s = str(v).strip().replace('R$', '').replace(' ', '')
    if ',' in s:
        s = s.replace('.', '').replace(',', '.')
    try:
        return Decimal(s).quantize(Decimal('0.01'))
    except InvalidOperation:
        return padrao


def _data(v):
    if not v:
        return None
    if isinstance(v, date):
        return v
    s = str(v).strip()[:10]
    for fmt in ("%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            pass
    return None


def _placa(v):
    return "".join(ch for ch in (v or "").upper() if ch.isalnum())[:8]


SITUACOES = ("pendente", "escritorio", "direto")


def _situacao(d):
    """Uma escolha só na tela: pendente (registrar depois) | escritorio (pagou ao escritório) | direto (na vistoria)."""
    s = d.get("situacao")
    if s in SITUACOES:
        return ('direto', True) if s == 'direto' else ('acerto', s == 'escritorio')
    pag = d.get("pagamento") if d.get("pagamento") in PAGAMENTOS else "acerto"
    return pag, (bool(d.get("cliente_pagou")) if pag == "acerto" else True)


def _saida(r):
    d = dict(r)
    for k in ('data', 'acerto_pago_em', 'acerto_de', 'acerto_ate', 'cliente_pago_em'):
        if d.get(k):
            d[k] = d[k].isoformat()
    for k in ('criado', 'atualizado', 'excluido_em'):
        if d.get(k):
            d[k] = d[k].astimezone(BRT).strftime('%d/%m/%Y %H:%M')
    d['valor'] = float(d.get('valor') or 0)
    for k in ('os_total', 'os_pago', 'os_devedor'):
        if k in d and d[k] is not None:
            d[k] = float(d[k])
    return d


SELECT = """SELECT v.*, o.numero AS os_numero, o.status AS os_status,
                   a.pago_em AS acerto_pago_em, a.periodo_de AS acerto_de, a.periodo_ate AS acerto_ate
            FROM vistorias v
            LEFT JOIN ordens_servico o ON o.id = v.os_id
            LEFT JOIN vistoria_acertos a ON a.id = v.acerto_id"""


def registrar(app, db, equipe, ocorrencia):
    with db(commit=True) as cur:
        cur.execute(SCHEMA)

    def _os_id(cur, numero):
        if not numero:
            return None
        try:
            n = int(str(numero).strip())
        except ValueError:
            raise ValueError("Nº da OS inválido.")
        cur.execute("SELECT id FROM ordens_servico WHERE numero = %s AND excluida_em IS NULL", (n,))
        r = cur.fetchone()
        if not r:
            raise ValueError("OS %s não encontrada." % n)
        return r['id']

    # ── lista + resumo ──
    @app.route("/api/vistorias", methods=["GET"])
    @equipe
    def vist_lista():
        a = request.args
        cond, par = ["v.excluido_em IS NULL"], []
        if a.get("os"):
            cond.append("o.numero = %s"); par.append(int(a.get("os")))
        else:
            de, ate = _data(a.get("de")) or _hoje(), _data(a.get("ate")) or _hoje()
            q = (a.get("q") or "").strip()
            if q:   # busca por placa/cliente/OS em qualquer data
                pl = _placa(q)
                cond.append("(v.placa LIKE %s OR upper(v.cliente) LIKE %s OR o.numero::text = %s)")
                par += ['%' + (pl or q.upper()) + '%', '%' + q.upper() + '%', q]
            else:
                cond.append("v.data BETWEEN %s AND %s"); par += [de, ate]
            if a.get("funcionario"):
                cond.append("(v.funcionario = %s OR v.pedido_por = %s)"); par += [a.get("funcionario")] * 2
            if a.get("local"):
                cond.append("v.local = %s"); par.append(a.get("local"))
            f = a.get("filtro") or ""
            if f == "a_acertar":
                cond.append("v.pagamento = 'acerto' AND v.acerto_id IS NULL")
            elif f == "cliente_deve":
                cond.append("v.pagamento = 'acerto' AND NOT v.cliente_pagou")
            elif f == "direto":
                cond.append("v.pagamento = 'direto'")
        with db() as cur:
            cur.execute(SELECT + " WHERE " + " AND ".join(cond) + " ORDER BY v.data DESC, v.id DESC LIMIT 1000", par)
            itens = [_saida(r) for r in cur.fetchall()]
            # quadros (sempre olhando tudo, não só o filtro)
            cur.execute("""SELECT
                  COUNT(*) FILTER (WHERE data = %s) AS hoje,
                  COUNT(*) FILTER (WHERE pagamento='acerto' AND acerto_id IS NULL) AS acertar_n,
                  COALESCE(SUM(valor) FILTER (WHERE pagamento='acerto' AND acerto_id IS NULL),0) AS acertar_v,
                  COUNT(*) FILTER (WHERE pagamento='acerto' AND NOT cliente_pagou) AS deve_n,
                  COALESCE(SUM(valor) FILTER (WHERE pagamento='acerto' AND NOT cliente_pagou),0) AS deve_v
                  FROM vistorias WHERE excluido_em IS NULL""", (_hoje(),))
            q = cur.fetchone()
            cur.execute("""SELECT funcionario, COUNT(*) AS n FROM vistorias
                           WHERE excluido_em IS NULL AND data = %s GROUP BY 1 ORDER BY 2 DESC, 1""", (_hoje(),))
            hoje_func = [{"funcionario": r['funcionario'] or '(sem nome)', "n": r['n']} for r in cur.fetchall()]
            cur.execute("""SELECT local, COUNT(*) AS n, COALESCE(SUM(valor),0) AS v, MIN(data) AS desde FROM vistorias
                           WHERE excluido_em IS NULL AND pagamento='acerto' AND acerto_id IS NULL
                           GROUP BY 1 ORDER BY 1""")
            por_local = [{"local": r['local'] or '(sem local)', "n": r['n'], "valor": float(r['v']),
                          "desde": r['desde'].isoformat() if r['desde'] else ''} for r in cur.fetchall()]
            cur.execute("SELECT DISTINCT local FROM vistorias WHERE COALESCE(local,'') <> '' ORDER BY 1")
            locais = [r['local'] for r in cur.fetchall()]
            cur.execute("""SELECT DISTINCT ON (local) local, valor FROM vistorias
                           WHERE excluido_em IS NULL AND COALESCE(local,'') <> '' ORDER BY local, id DESC""")
            valor_local = {r['local']: float(r['valor']) for r in cur.fetchall()}
            cur.execute("SELECT nome FROM usuarios WHERE ativo AND perfil IN ('admin','funcionario') ORDER BY nome")
            equipe_l = sorted({(r['nome'] or '').strip().upper() for r in cur.fetchall() if (r['nome'] or '').strip()})
        # resumo por funcionário do que está na lista
        por_func = {}
        for v in itens:
            k = v['funcionario'] or '(sem nome)'
            por_func[k] = por_func.get(k, 0) + 1
        return jsonify({"itens": itens,
                        "quadros": {"hoje": q['hoje'], "acertar_n": q['acertar_n'], "acertar_v": float(q['acertar_v']),
                                    "deve_n": q['deve_n'], "deve_v": float(q['deve_v'])},
                        "hoje_func": hoje_func, "por_local": por_local,
                        "por_func": sorted([{"funcionario": k, "n": n} for k, n in por_func.items()], key=lambda x: (-x['n'], x['funcionario'])),
                        "locais": locais, "valor_local": valor_local, "equipe": equipe_l,
                        "eu": (_eu() or '').strip().upper(), "admin": _admin(),
                        "valor_padrao": float(VALOR_PADRAO)})

    # ── OS que combinam com a placa (para ligar a vistoria) ──
    @app.route("/api/vistorias/os-da-placa", methods=["GET"])
    @equipe
    def vist_os_placa():
        pl = _placa(request.args.get("placa"))
        if len(pl) < 7:
            return jsonify({"os": [], "cliente": ""})
        with db() as cur:
            cur.execute("""SELECT o.numero, o.status, o.criado, c.nome AS cliente,
                                  EXISTS(SELECT 1 FROM os_itens i WHERE i.os_id = o.id AND upper(i.descricao) LIKE '%%VISTORIA%%') AS tem_vist
                           FROM ordens_servico o JOIN veiculos ve ON ve.id = o.veiculo_id
                           LEFT JOIN clientes c ON c.id = o.cliente_id
                           WHERE upper(replace(ve.placa,'-','')) = %s AND o.excluida_em IS NULL
                             AND o.status <> 'cancelada'
                           ORDER BY (o.status IN ('andamento','detran','disponivel','orcamento')) DESC, tem_vist DESC, o.criado DESC LIMIT 6""", (pl,))
            lst = [{"numero": r['numero'], "status": r['status'], "cliente": r['cliente'] or '',
                    "data": r['criado'].astimezone(BRT).strftime('%d/%m/%Y') if r['criado'] else '',
                    "tem_vistoria": bool(r['tem_vist'])} for r in cur.fetchall()]
            cli = lst[0]['cliente'] if lst else ''
            if not cli:
                cur.execute("""SELECT c.nome FROM veiculos ve JOIN clientes c ON c.id = ve.proprietario_id
                               WHERE upper(replace(ve.placa,'-','')) = %s LIMIT 1""", (pl,))
                r = cur.fetchone()
                cli = r['nome'] if r else ''
        return jsonify({"os": lst, "cliente": cli})

    # ── criar / editar ──
    @app.route("/api/vistorias", methods=["POST"])
    @equipe
    def vist_salvar():
        d = request.get_json(silent=True) or {}
        vid = d.get("id")
        dt = _data(d.get("data")) or _hoje()
        placa = _placa(d.get("placa"))
        func = (d.get("funcionario") or "").strip().upper()
        local = (d.get("local") or "").strip().upper()
        pag, pagou = _situacao(d)
        res = d.get("resultado") if d.get("resultado") in RESULTADOS else ""
        pedido = (d.get("pedido_por") or "").strip().upper()
        if pedido == func:
            pedido = ""
        if not placa:
            return jsonify({"erro": "Informe a placa."}), 400
        if not func:
            return jsonify({"erro": "Informe quem levou a vistoria."}), 400
        try:
            with db(commit=True) as cur:
                os_id = _os_id(cur, d.get("os_numero"))
                vals = (dt, placa, (d.get("cliente") or "").strip().upper(), os_id, func, local,
                        _num(d.get("valor"), VALOR_PADRAO), pag, pagou, res, (d.get("obs") or "").strip(), pedido)
                if vid:
                    cur.execute("SELECT * FROM vistorias WHERE id = %s AND excluido_em IS NULL", (vid,))
                    ant = cur.fetchone()
                    if not ant:
                        return jsonify({"erro": "Vistoria não encontrada."}), 404
                    if ant['acerto_id'] and (pag != ant['pagamento'] or _num(d.get("valor"), VALOR_PADRAO) != ant['valor']) and not _admin():
                        return jsonify({"erro": "Esta vistoria já foi acertada com a vistoriadora. Só o administrador muda valor ou forma de pagamento."}), 400
                    cur.execute("""UPDATE vistorias SET data=%s, placa=%s, cliente=%s, os_id=%s, funcionario=%s, local=%s,
                                   valor=%s, pagamento=%s, cliente_pagou=%s, resultado=%s, obs=%s, pedido_por=%s, atualizado=NOW()
                                   WHERE id=%s""", vals + (vid,))
                    if (pag, pagou) != (ant['pagamento'], ant['cliente_pagou']):
                        cur.execute("UPDATE vistorias SET cliente_pago_em=%s, pago_por=%s WHERE id=%s",
                                    (_hoje() if pagou else None, _eu() if pagou else '', vid))
                    if pag == 'direto' and ant['acerto_id']:
                        cur.execute("UPDATE vistorias SET acerto_id = NULL WHERE id = %s", (vid,))
                    if os_id and os_id != ant['os_id']:
                        ocorrencia(cur, os_id, 'outras', 'Vistoria de %s ligada a esta OS (levou: %s)' % (dt.strftime('%d/%m/%Y'), func))
                else:
                    cur.execute("""INSERT INTO vistorias (data, placa, cliente, os_id, funcionario, local, valor, pagamento,
                                   cliente_pagou, resultado, obs, pedido_por, user_nome, cliente_pago_em, pago_por)
                                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
                                vals + (_eu(), dt if pagou else None, _eu() if pagou else ''))
                    vid = cur.fetchone()['id']
                    if os_id:
                        ocorrencia(cur, os_id, 'outras', 'Vistoria registrada em %s — levou: %s%s%s · %s' % (
                            dt.strftime('%d/%m/%Y'), func, (' (a pedido de %s)' % pedido) if pedido else '',
                            (' · ' + local) if local else '',
                            'cliente pagou direto na vistoria' if pag == 'direto' else
                            ('cliente já pagou ao escritório' if pagou else 'cliente ainda não pagou')))
                cur.execute(SELECT + " WHERE v.id = %s", (vid,))
                return jsonify({"ok": True, "vistoria": _saida(cur.fetchone())})
        except ValueError as e:
            return jsonify({"erro": str(e)}), 400

    # ── marcar rápido: cliente pagou / não pagou ──
    @app.route("/api/vistorias/<int:vid>/cliente-pagou", methods=["POST"])
    @equipe
    def vist_cli_pagou(vid):
        d = request.get_json(silent=True) or {}
        with db(commit=True) as cur:
            cur.execute("UPDATE vistorias SET cliente_pagou=%s, atualizado=NOW() WHERE id=%s AND excluido_em IS NULL AND pagamento='acerto' RETURNING id",
                        (bool(d.get("pagou")), vid))
            if not cur.fetchone():
                return jsonify({"erro": "Vistoria não encontrada."}), 404
        return jsonify({"ok": True})

    @app.route("/api/vistorias/<int:vid>/pagamento", methods=["POST"])
    @equipe
    def vist_pagamento(vid):
        """Registrar depois: o cliente pagou ao escritório, depositou direto na vistoria, ou voltar para pendente."""
        d = request.get_json(silent=True) or {}
        sit = d.get("situacao")
        if sit not in SITUACOES:
            return jsonify({"erro": "Escolha como o cliente pagou."}), 400
        quando = _data(d.get("data")) or _hoje()
        obs = (d.get("obs") or "").strip()
        with db(commit=True) as cur:
            cur.execute("SELECT * FROM vistorias WHERE id = %s AND excluido_em IS NULL FOR UPDATE", (vid,))
            v = cur.fetchone()
            if not v:
                return jsonify({"erro": "Vistoria não encontrada."}), 404
            if sit == 'direto' and v['acerto_id']:
                return jsonify({"erro": "Esta vistoria já foi acertada: o escritório já pagou a vistoriadora. "
                                        "Se o cliente pagou, marque \"pagou ao escritório\"."}), 400
            pag, pagou = ('direto', True) if sit == 'direto' else ('acerto', sit == 'escritorio')
            cur.execute("""UPDATE vistorias SET pagamento=%s, cliente_pagou=%s, cliente_pago_em=%s, pago_obs=%s, pago_por=%s,
                           atualizado=NOW() WHERE id=%s""",
                        (pag, pagou, quando if pagou else None, obs if pagou else '', _eu() if pagou else '', vid))
            if v['os_id'] and pagou:
                ocorrencia(cur, v['os_id'], 'outras', 'Vistoria de %s: %s em %s%s' % (
                    v['data'].strftime('%d/%m/%Y'),
                    'cliente depositou direto na vistoria' if sit == 'direto' else 'cliente pagou ao escritório',
                    quando.strftime('%d/%m/%Y'), (' — ' + obs) if obs else ''))
        return jsonify({"ok": True})

    @app.route("/api/vistorias/<int:vid>", methods=["DELETE"])
    @equipe
    def vist_excluir(vid):
        if not _admin():
            return jsonify({"erro": "Só o administrador exclui vistoria."}), 403
        with db(commit=True) as cur:
            cur.execute("""UPDATE vistorias SET excluido_em=NOW(), excluido_por=%s
                           WHERE id=%s AND excluido_em IS NULL AND acerto_id IS NULL RETURNING id""", (_eu(), vid))
            if not cur.fetchone():
                return jsonify({"erro": "Não dá para excluir: vistoria já acertada com a vistoriadora (desfaça o acerto antes)."}), 400
        return jsonify({"ok": True})

    # ── acerto com a vistoriadora ──
    @app.route("/api/vistorias/acerto", methods=["GET"])
    @equipe
    def vist_acerto_previa():
        local = (request.args.get("local") or "").strip().upper()
        ate = _data(request.args.get("ate")) or _hoje()
        with db() as cur:
            cur.execute(SELECT + """ WHERE v.excluido_em IS NULL AND v.pagamento='acerto' AND v.acerto_id IS NULL
                                     AND COALESCE(v.local,'') = %s AND v.data <= %s ORDER BY v.data, v.id""", (local, ate))
            itens = [_saida(r) for r in cur.fetchall()]
            cur.execute("""SELECT * FROM vistoria_acertos WHERE desfeito_em IS NULL ORDER BY pago_em DESC, id DESC LIMIT 30""")
            hist = [{"id": r['id'], "local": r['local'], "de": r['periodo_de'].isoformat() if r['periodo_de'] else '',
                     "ate": r['periodo_ate'].isoformat() if r['periodo_ate'] else '', "qtd": r['qtd'],
                     "valor": float(r['valor']), "pago_em": r['pago_em'].isoformat() if r['pago_em'] else '',
                     "user_nome": r['user_nome'], "obs": r['obs']} for r in cur.fetchall()]
        return jsonify({"itens": itens, "total": sum(i['valor'] for i in itens), "historico": hist})

    @app.route("/api/vistorias/acerto", methods=["POST"])
    @equipe
    def vist_acerto():
        if not _admin():
            return jsonify({"erro": "Só o administrador faz o acerto com a vistoriadora."}), 403
        d = request.get_json(silent=True) or {}
        ids = [int(x) for x in (d.get("ids") or []) if str(x).isdigit()]
        if not ids:
            return jsonify({"erro": "Marque as vistorias do acerto."}), 400
        pago_em = _data(d.get("pago_em")) or _hoje()
        with db(commit=True) as cur:
            cur.execute("""SELECT id, data, valor, local FROM vistorias WHERE id = ANY(%s) AND excluido_em IS NULL
                           AND pagamento='acerto' AND acerto_id IS NULL FOR UPDATE""", (ids,))
            rows = cur.fetchall()
            if len(rows) != len(ids):
                return jsonify({"erro": "Alguma vistoria mudou ou já foi acertada. Atualize a tela."}), 400
            locais = {r['local'] or '' for r in rows}
            total = sum((r['valor'] for r in rows), Decimal('0'))
            cur.execute("""INSERT INTO vistoria_acertos (local, periodo_de, periodo_ate, qtd, valor, pago_em, obs, user_nome)
                           VALUES (%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
                        (" / ".join(sorted(locais)), min(r['data'] for r in rows), max(r['data'] for r in rows),
                         len(rows), total, pago_em, (d.get("obs") or "").strip(), _eu()))
            aid = cur.fetchone()['id']
            cur.execute("UPDATE vistorias SET acerto_id=%s, atualizado=NOW() WHERE id = ANY(%s)", (aid, ids))
        return jsonify({"ok": True, "acerto_id": aid, "qtd": len(rows), "total": float(total)})

    @app.route("/api/vistorias/acerto/<int:aid>/desfazer", methods=["POST"])
    @equipe
    def vist_acerto_desfazer(aid):
        if not _admin():
            return jsonify({"erro": "Só o administrador desfaz o acerto."}), 403
        with db(commit=True) as cur:
            cur.execute("UPDATE vistoria_acertos SET desfeito_em=NOW(), desfeito_por=%s WHERE id=%s AND desfeito_em IS NULL RETURNING id",
                        (_eu(), aid))
            if not cur.fetchone():
                return jsonify({"erro": "Acerto não encontrado."}), 404
            cur.execute("UPDATE vistorias SET acerto_id=NULL, atualizado=NOW() WHERE acerto_id=%s", (aid,))
        return jsonify({"ok": True})
