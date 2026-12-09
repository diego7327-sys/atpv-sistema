"""Pesquisa automática do andamento dos processos (Recursos de Multa e Suspensão de CNH).

O sistema decide QUEM consultar e QUANDO; o robo-detran consulta no Expresso
(login gov.br do Diego) e devolve o resumo.

Rotas do robô (header X-Api-Key = ROBO_API_KEY):
  GET  /api/robo/pesquisa/fila?limite=25   processos para consultar hoje
  POST /api/robo/pesquisa/<id>             resultado da consulta de um processo

Rotas da tela (login):
  GET  /api/agenda/pesquisa/novidades      painel "Novidades da pesquisa"
  POST /api/agenda/<id>/pesquisa/visto     tira a marca de novidade
  POST /api/agenda/<id>/pesquisa/agora     botão "Consultar agora"

Quando consultar (data da próxima pesquisa, calculada a cada resultado):
  - recém-cadastrado ................................ na mesma noite
  - protocolou (Data que protocolei) ............... 2 dias úteis depois, até aparecer no DETRAN
  - prazo aberto sem protocolo ..................... só depois do prazo (o alerta é pela data), no máx. 15 dias
  - recurso lançado aguardando julgamento .......... 1 vez por semana
  - fase julgada, esperando a próxima notificação .. 2 vezes por semana (ex.: aguardando lançar JARI)
  - sem nenhuma mudança há mais de 90 dias ......... a cada 15 dias
  - finalizado (cancelado, deferido, CETRAN julgado)  para de consultar e marca novidade
"""
import hmac
import json
import os
from datetime import date, datetime, timedelta, timezone

from flask import jsonify, request, session


FERIADOS = {date(*d) for d in [
    (2026, 1, 1), (2026, 2, 16), (2026, 2, 17), (2026, 4, 3), (2026, 4, 21), (2026, 5, 1), (2026, 6, 4),
    (2026, 9, 7), (2026, 10, 12), (2026, 11, 2), (2026, 11, 15), (2026, 11, 20), (2026, 12, 25),
    (2027, 1, 1), (2027, 2, 8), (2027, 2, 9), (2027, 3, 26), (2027, 4, 21), (2027, 5, 1), (2027, 5, 27),
    (2027, 9, 7), (2027, 10, 12), (2027, 11, 2), (2027, 11, 15), (2027, 11, 20), (2027, 12, 25),
]}
RESULTADO_FINAL = ("DEFERIDO", "INDEFERIDO", "PROVIDO", "IMPROVIDO", "NAO PROVIDO", "NÃO PROVIDO")


def _agora():
    return datetime.now(timezone.utc) - timedelta(hours=3)


def _hoje():
    return _agora().date()


def _util(d):
    while d.weekday() >= 5 or d in FERIADOS:
        d += timedelta(days=1)
    return d


def _mais_uteis(d, n):
    for _ in range(n):
        d = _util(d + timedelta(days=1))
    return d


def _data(s):
    s = (s or "").strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d/%m/%Y %H:%M"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            pass
    return None


def _numero(row):
    for campo in ("processo", "protocolo"):
        n = "".join(ch for ch in str(row.get(campo) or "") if ch.isdigit())
        if len(n) == 15:
            return n
    return ""


_DB = {"db": None}


def _chave_ok():
    """Robô (X-Api-Key = ROBO_API_KEY) ou botão do Chrome (X-Pesq-Token gerado na tela)."""
    chave = (os.environ.get("ROBO_API_KEY") or "").strip()
    dada = (request.headers.get("X-Api-Key") or "").strip()
    if chave and dada and hmac.compare_digest(dada, chave):
        return True
    tok = (request.headers.get("X-Pesq-Token") or "").strip()
    if not tok or not _DB["db"]:
        return False
    with _DB["db"]() as cur:
        cur.execute("SELECT COALESCE(token_navegador, '') AS t FROM pesquisa_robo_cfg WHERE id = 1")
        t = (cur.fetchone() or {}).get("t") or ""
    return bool(t) and hmac.compare_digest(tok, t)


def _essencial(r):
    """Só o que importa para saber se MUDOU algo (ignora contagem de dias)."""
    if not r:
        return ""
    fases = [{k: f.get(k) for k in ("fase", "lancado", "numero", "situacao", "resultado", "limite")}
             for f in (r.get("fases") or [])]
    return json.dumps({"s": r.get("situacao"), "r": r.get("resultado"), "f": fases,
                       "do": r.get("diario_oficial") or []}, sort_keys=True, ensure_ascii=False)


def _finalizado(r):
    sit, res = (r.get("situacao") or "").upper(), (r.get("resultado") or "").upper()
    if sit == "CANCELADO":
        return "processo CANCELADO pelo DETRAN"
    if sit == "ARQUIVADO" and res == "DEFERIDO":
        return "processo ARQUIVADO / DEFERIDO"
    for f in r.get("fases") or []:
        if f.get("fase") == "Recurso CETRAN" and f.get("lancado") and \
                (f.get("resultado") or "").upper().strip() in RESULTADO_FINAL:
            return "CETRAN julgado (%s)" % f.get("resultado")
    return ""


def _proxima(r, row, hoje, mudou_em):
    """Data da próxima consulta conforme a fase do processo."""
    fases = r.get("fases") or []
    cands = []
    # protocolou e ainda não apareceu no DETRAN
    dprot = _data(row.get("data_protocolo"))
    if dprot and (hoje - dprot).days <= 15:
        vinculado = any(f.get("lancado") and _data(f.get("data")) and _data(f.get("data")) >= dprot for f in fases)
        if not vinculado:
            cands.append(max(_mais_uteis(dprot, 2), _mais_uteis(hoje, 1)))
    abertas = [f for f in fases if not f.get("lancado") and f.get("prazo_aberto")]
    em_julgamento = [f for f in fases if f.get("lancado") and (f.get("situacao") or "").upper() != "ARQUIVADO"]
    if abertas:  # prazo correndo sem protocolo: o alerta é pela data; olha de novo depois do prazo
        lim = min(_data(f.get("limite")) or hoje for f in abertas)
        cands.append(min(lim + timedelta(days=1), hoje + timedelta(days=15)))
    elif em_julgamento:
        cands.append(hoje + timedelta(days=7))
    elif fases and fases[-1].get("lancado"):  # julgado, esperando a próxima notificação
        cands.append(hoje + timedelta(days=3))
    else:
        cands.append(hoje + timedelta(days=7))
    prox = min(cands)
    if mudou_em and (hoje - mudou_em).days > 90 and not (dprot and (hoje - dprot).days <= 15):
        prox = max(prox, hoje + timedelta(days=15))
    return _util(max(prox, hoje + timedelta(days=1)))


ORIGENS_EXPRESSO = ("https://www.go.gov.br", "https://go.gov.br")


def registrar(app, db, login_required):
    _DB["db"] = db

    @app.after_request
    def _cors_pesquisa(resp):
        if request.path.startswith("/api/robo/pesquisa") and request.headers.get("Origin") in ORIGENS_EXPRESSO:
            resp.headers["Access-Control-Allow-Origin"] = request.headers["Origin"]
            resp.headers["Access-Control-Allow-Headers"] = "Content-Type, X-Pesq-Token"
            resp.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
            resp.headers["Vary"] = "Origin"
        return resp

    with db(commit=True) as cur:
        cur.execute("""
            ALTER TABLE IF EXISTS agenda ADD COLUMN IF NOT EXISTS pesq_novidade BOOLEAN DEFAULT FALSE;
            ALTER TABLE IF EXISTS agenda ADD COLUMN IF NOT EXISTS pesq_json TEXT DEFAULT '';
            ALTER TABLE IF EXISTS agenda ADD COLUMN IF NOT EXISTS pesq_erro TEXT DEFAULT '';
            ALTER TABLE IF EXISTS agenda ADD COLUMN IF NOT EXISTS pesq_mudou TEXT DEFAULT '';
            ALTER TABLE IF EXISTS agenda ADD COLUMN IF NOT EXISTS pesq_pedido BOOLEAN DEFAULT FALSE;
            CREATE TABLE IF NOT EXISTS pesquisa_robo_cfg (
                id INT PRIMARY KEY DEFAULT 1,
                horario TEXT DEFAULT '21:00',
                ativo BOOLEAN DEFAULT TRUE,
                maximo INT DEFAULT 40,
                rodar_agora BOOLEAN DEFAULT FALSE,
                visto TEXT DEFAULT '',
                status TEXT DEFAULT '',
                ultima_rodada TEXT DEFAULT ''
            );
            INSERT INTO pesquisa_robo_cfg (id) VALUES (1) ON CONFLICT (id) DO NOTHING;
            ALTER TABLE pesquisa_robo_cfg ADD COLUMN IF NOT EXISTS token_navegador TEXT DEFAULT '';
        """)

    def _so_escritorio():
        return session.get("perfil") == "empresa"

    # ---------------- robô ----------------
    @app.route("/api/robo/pesquisa/fila", methods=["GET"])
    def api_robo_pesq_fila():
        if not _chave_ok():
            return jsonify({"erro": "Não autorizado"}), 401
        try:
            limite = max(1, min(int(request.args.get("limite") or 25), 60))
        except ValueError:
            limite = 25
        hoje = _hoje()
        so_pedidos = request.args.get("so_pedidos") in ("1", "true")
        with db(commit=True) as cur:
            cur.execute("""SELECT id, processo, protocolo, data_protocolo, pesq_proxima, pesq_ultima, cliente_nome,
                                  COALESCE(pesq_pedido, FALSE) AS pedido
                           FROM agenda WHERE (COALESCE(pesq_pedido, FALSE)
                                 OR (pesq_auto AND NOT COALESCE(finalizado, FALSE)))
                           ORDER BY id""")
            rows = cur.fetchall()
            itens, vistos, sem_numero = [], set(), []
            for r in rows:
                n = _numero(r)
                if so_pedidos and not r.get("pedido"):
                    continue
                if not n:
                    if (r.get("pesq_proxima") or "") <= hoje.isoformat():
                        sem_numero.append(r["id"])
                    continue
                prox = _data(r.get("pesq_proxima"))
                ult = _data(r.get("pesq_ultima"))
                dprot = _data(r.get("data_protocolo"))
                vence = prox is None or prox <= hoje or bool(r.get("pedido"))
                # protocolou depois da última consulta: confere 2 dias úteis depois
                if dprot and (ult is None or dprot >= ult) and hoje >= _mais_uteis(dprot, 2):
                    vence = True
                if not vence or n in vistos:
                    continue
                vistos.add(n)
                urg = -1 if r.get("pedido") else 0 if not r.get("pesq_ultima") else (1 if dprot and (ult is None or dprot >= ult) else 2)
                itens.append({"id": r["id"], "numero": n, "cliente": r.get("cliente_nome") or "",
                              "_ord": (urg, r.get("pesq_proxima") or "")})
            for aid in sem_numero:
                cur.execute("""UPDATE agenda SET pesq_erro = %s, pesq_proxima = %s WHERE id = %s""",
                            ("Sem nº de processo/protocolo com 15 dígitos para consultar.",
                             (hoje + timedelta(days=30)).isoformat(), aid))
        itens.sort(key=lambda x: x.pop("_ord"))
        return jsonify({"hoje": hoje.isoformat(), "itens": itens[:limite], "total_vencidos": len(itens)})

    @app.route("/api/robo/pesquisa/<int:aid>", methods=["POST"])
    def api_robo_pesq_resultado(aid):
        if not _chave_ok():
            return jsonify({"erro": "Não autorizado"}), 401
        return _gravar(aid, request.get_json(silent=True) or {})

    @app.route("/api/robo/pesquisa/<int:aid>/dados", methods=["POST"])
    def api_robo_pesq_dados(aid):
        """Botão do Chrome: manda a tela lida (dados brutos); o sistema monta o resumo."""
        if not _chave_ok():
            return jsonify({"erro": "Não autorizado"}), 401
        d = request.get_json(silent=True) or {}
        if d.get("erro"):
            return _gravar(aid, {"encontrado": False, "erro": d["erro"], "texto": "Robô (Chrome): " + d["erro"]})
        from resumo_processo import resumir
        return _gravar(aid, resumir(d.get("dados"), hoje=_hoje()))

    def _gravar(aid, r):
        hoje = _hoje()
        agora_txt = _agora().strftime("%d/%m/%Y %H:%M")
        with db(commit=True) as cur:
            cur.execute("SELECT id, data_protocolo, pesq_json, pesq_mudou FROM agenda WHERE id = %s", [aid])
            row = cur.fetchone()
            if not row:
                return jsonify({"erro": "Não encontrado"}), 404
            cur.execute("UPDATE agenda SET pesq_pedido = FALSE WHERE id = %s", [aid])
            if r.get("erro") and not r.get("encontrado"):
                # erro do portal / login: guarda o erro e tenta de novo na próxima noite
                cur.execute("UPDATE agenda SET pesq_erro = %s, pesq_ultima = %s WHERE id = %s",
                            ((r.get("texto") or r.get("erro") or "")[:500], agora_txt, aid))
                return jsonify({"ok": True, "erro_gravado": True})
            texto = (r.get("texto") or "")[:4000]
            if not r.get("encontrado"):
                prox = _util(hoje + timedelta(days=15))
                cur.execute("""UPDATE agenda SET pesq_ultima = %s, pesq_resultado = %s, pesq_proxima = %s,
                               pesq_erro = '', atualizado = NOW() WHERE id = %s""",
                            (agora_txt, texto or "Processo não encontrado no Expresso.", prox.isoformat(), aid))
                return jsonify({"ok": True, "pesq_proxima": prox.isoformat()})
            antes = ""
            try:
                antes = _essencial(json.loads(row.get("pesq_json") or "null"))
            except ValueError:
                pass
            agora_ess = _essencial(r)
            mudou = agora_ess != antes
            mudou_em = hoje if mudou else (_data(row.get("pesq_mudou")) or hoje)
            fim = _finalizado(r)
            if fim:
                texto += "\n✔ Pesquisa automática encerrada: %s." % fim
                cur.execute("""UPDATE agenda SET pesq_ultima = %s, pesq_resultado = %s, pesq_json = %s,
                               pesq_proxima = '', pesq_auto = FALSE, pesq_novidade = TRUE, pesq_erro = '',
                               pesq_mudou = %s, atualizado = NOW() WHERE id = %s""",
                            (agora_txt, texto, json.dumps(r, ensure_ascii=False)[:20000],
                             mudou_em.isoformat(), aid))
                return jsonify({"ok": True, "finalizado": fim})
            prox = _proxima(r, row, hoje, mudou_em)
            cur.execute("""UPDATE agenda SET pesq_ultima = %s, pesq_resultado = %s, pesq_json = %s,
                           pesq_proxima = %s, pesq_erro = '', pesq_mudou = %s,
                           pesq_novidade = (pesq_novidade OR %s), atualizado = NOW() WHERE id = %s""",
                        (agora_txt, texto, json.dumps(r, ensure_ascii=False)[:20000], prox.isoformat(),
                         mudou_em.isoformat(), mudou, aid))
        return jsonify({"ok": True, "pesq_proxima": prox.isoformat(), "novidade": mudou})

    # ---------------- tela ----------------
    @app.route("/api/agenda/pesquisa/novidades", methods=["GET"])
    @login_required
    def api_ag_pesq_novidades():
        if _so_escritorio():
            return jsonify({"erro": "Sem permissão"}), 403
        with db() as cur:
            cur.execute("""SELECT id, cliente_nome, processo, os, pesq_ultima, pesq_resultado, pesq_erro, pesq_novidade,
                                  pesq_json, pesq_proxima
                           FROM agenda WHERE pesq_novidade OR (COALESCE(pesq_erro, '') <> ''
                                 AND NOT COALESCE(finalizado, FALSE))
                           ORDER BY pesq_novidade DESC, id DESC LIMIT 100""")
            itens = []
            for i in cur.fetchall():
                x = dict(i)
                try:
                    j = json.loads(x.pop("pesq_json") or "null") or {}
                except ValueError:
                    j = {}
                x["situacao"] = j.get("situacao") or ""
                x["resultado"] = j.get("resultado") or ""
                x["alertas"] = j.get("alertas") or []
                x["diario"] = len(j.get("diario_oficial") or [])
                x["fases"] = [{k: f.get(k) for k in ("fase", "lancado", "numero", "data", "situacao", "resultado",
                                                      "limite", "prazo_aberto", "dias", "no_prazo")}
                              for f in (j.get("fases") or [])]
                itens.append(x)
        return jsonify({"itens": itens})

    @app.route("/api/agenda/pesquisa/visto-todos", methods=["POST"])
    @login_required
    def api_ag_pesq_visto_todos():
        if _so_escritorio():
            return jsonify({"erro": "Sem permissão"}), 403
        with db(commit=True) as cur:
            cur.execute("UPDATE agenda SET pesq_novidade = FALSE WHERE pesq_novidade")
        return jsonify({"ok": True})

    # ---------- robô do escritório (PC): horário, "rodar agora", sinal de vida ----------
    def _cfg(cur):
        cur.execute("SELECT horario, ativo, maximo, rodar_agora, visto, status, ultima_rodada FROM pesquisa_robo_cfg WHERE id = 1")
        c = dict(cur.fetchone() or {})
        cur.execute("SELECT COUNT(*) AS n FROM agenda WHERE COALESCE(pesq_pedido, FALSE)")
        c["pedidos"] = (cur.fetchone() or {}).get("n", 0)
        v = None
        try:
            v = datetime.strptime(c.get("visto") or "", "%d/%m/%Y %H:%M")
        except ValueError:
            pass
        c["online"] = bool(v and (_agora().replace(tzinfo=None) - v).total_seconds() < 600)
        return c

    @app.route("/api/robo/pesquisa/config", methods=["GET", "POST"])
    def api_robo_pesq_config():
        """O robô do PC chama a cada 2 minutos: pega horário/pedidos e manda sinal de vida."""
        if not _chave_ok():
            return jsonify({"erro": "Não autorizado"}), 401
        d = request.get_json(silent=True) or {}
        with db(commit=True) as cur:
            cur.execute("UPDATE pesquisa_robo_cfg SET visto = %s, status = %s WHERE id = 1",
                        (_agora().strftime("%d/%m/%Y %H:%M"), (d.get("status") or request.args.get("status") or "")[:300]))
            if d.get("rodou"):
                cur.execute("UPDATE pesquisa_robo_cfg SET rodar_agora = FALSE, ultima_rodada = %s WHERE id = 1",
                            ((d.get("rodou") if isinstance(d.get("rodou"), str) else _agora().strftime("%d/%m/%Y %H:%M"))[:300],))
            c = _cfg(cur)
        return jsonify(dict(c, hoje=_hoje().isoformat(), agora=_agora().strftime("%H:%M")))

    @app.route("/api/agenda/pesquisa/config", methods=["GET", "POST"])
    @login_required
    def api_ag_pesq_config():
        """Tela: o Diego escolhe o horário, liga/desliga e manda rodar agora."""
        if session.get("perfil") != "admin":
            return jsonify({"erro": "Sem permissão"}), 403
        with db(commit=True) as cur:
            if request.method == "POST":
                d = request.get_json(silent=True) or {}
                if "horario" in d:
                    h = (d.get("horario") or "21:00").strip()[:5]
                    try:
                        datetime.strptime(h, "%H:%M")
                    except ValueError:
                        return jsonify({"erro": "Horário inválido (use HH:MM)"}), 400
                    cur.execute("UPDATE pesquisa_robo_cfg SET horario = %s WHERE id = 1", (h,))
                if "ativo" in d:
                    cur.execute("UPDATE pesquisa_robo_cfg SET ativo = %s WHERE id = 1", (bool(d.get("ativo")),))
                if "maximo" in d:
                    try:
                        m = max(1, min(int(d.get("maximo")), 150))
                    except (TypeError, ValueError):
                        m = 40
                    cur.execute("UPDATE pesquisa_robo_cfg SET maximo = %s WHERE id = 1", (m,))
                if d.get("rodar_agora"):
                    cur.execute("UPDATE pesquisa_robo_cfg SET rodar_agora = TRUE WHERE id = 1")
            c = _cfg(cur)
        return jsonify(dict(c, ok=True))

    @app.route("/api/agenda/pesquisa/botao", methods=["GET", "POST"])
    @login_required
    def api_ag_pesq_botao():
        """Botão dos favoritos do Chrome ("Robô Processos"). POST gera uma chave nova (a antiga para de valer)."""
        if session.get("perfil") != "admin":
            return jsonify({"erro": "Sem permissão"}), 403
        import secrets
        with db(commit=True) as cur:
            cur.execute("SELECT COALESCE(token_navegador, '') AS t FROM pesquisa_robo_cfg WHERE id = 1")
            tok = (cur.fetchone() or {}).get("t") or ""
            if request.method == "POST" or not tok:
                tok = secrets.token_urlsafe(24)
                cur.execute("UPDATE pesquisa_robo_cfg SET token_navegador = %s WHERE id = 1", (tok,))
        base = request.host_url.rstrip("/").replace("http://", "https://")
        bm = ("javascript:(function(){var s=document.createElement('script');"
              "s.src='%s/static/robo_navegador.js?t='+Date.now();s.setAttribute('data-token','%s');"
              "document.body.appendChild(s);})()" % (base, tok))
        return jsonify({"ok": True, "bookmarklet": bm})

    @app.route("/api/agenda/<int:aid>/pesquisa/visto", methods=["POST"])
    @login_required
    def api_ag_pesq_visto(aid):
        if _so_escritorio():
            return jsonify({"erro": "Sem permissão"}), 403
        with db(commit=True) as cur:
            cur.execute("UPDATE agenda SET pesq_novidade = FALSE, pesq_erro = '' WHERE id = %s", [aid])
        return jsonify({"ok": True})

    @app.route("/api/agenda/<int:aid>/pesquisa/agora", methods=["POST"])
    @login_required
    def api_ag_pesq_agora(aid):
        """Botão "Consultar agora": deixa o pedido marcado; o robô do PC pega em até 2 minutos."""
        if _so_escritorio():
            return jsonify({"erro": "Sem permissão"}), 403
        with db(commit=True) as cur:
            cur.execute("SELECT id, processo, protocolo FROM agenda WHERE id = %s", [aid])
            row = cur.fetchone()
            if not row:
                return jsonify({"erro": "Não encontrado"}), 404
            if not _numero(row):
                return jsonify({"erro": "Coloque o nº do processo (instauração) com 15 dígitos e salve antes."}), 400
            cur.execute("UPDATE agenda SET pesq_pedido = TRUE WHERE id = %s", [aid])
            c = _cfg(cur)
        if c.get("online"):
            msg = "Pedido marcado. O Robô Processos está rodando e pega este processo na sequência."
        else:
            msg = "Pedido marcado. Ele é consultado na próxima vez que o Robô Processos rodar no seu Chrome."
        return jsonify({"ok": True, "msg": msg, "online": c.get("online")})
