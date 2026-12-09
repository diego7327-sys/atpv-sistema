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
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta, timezone

from flask import jsonify, request, session

ROBO_URL = (os.environ.get("ROBO_URL") or "https://robo-detran.onrender.com").rstrip("/")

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


def _chave_ok():
    chave = (os.environ.get("ROBO_API_KEY") or "").strip()
    dada = (request.headers.get("X-Api-Key") or "").strip()
    return bool(chave) and hmac.compare_digest(dada, chave)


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


def registrar(app, db, login_required):
    with db(commit=True) as cur:
        cur.execute("""
            ALTER TABLE IF EXISTS agenda ADD COLUMN IF NOT EXISTS pesq_novidade BOOLEAN DEFAULT FALSE;
            ALTER TABLE IF EXISTS agenda ADD COLUMN IF NOT EXISTS pesq_json TEXT DEFAULT '';
            ALTER TABLE IF EXISTS agenda ADD COLUMN IF NOT EXISTS pesq_erro TEXT DEFAULT '';
            ALTER TABLE IF EXISTS agenda ADD COLUMN IF NOT EXISTS pesq_mudou TEXT DEFAULT '';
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
        with db(commit=True) as cur:
            cur.execute("""SELECT id, processo, protocolo, data_protocolo, pesq_proxima, pesq_ultima, cliente_nome
                           FROM agenda WHERE pesq_auto AND NOT COALESCE(finalizado, FALSE)
                           ORDER BY id""")
            rows = cur.fetchall()
            itens, vistos, sem_numero = [], set(), []
            for r in rows:
                n = _numero(r)
                if not n:
                    if (r.get("pesq_proxima") or "") <= hoje.isoformat():
                        sem_numero.append(r["id"])
                    continue
                prox = _data(r.get("pesq_proxima"))
                ult = _data(r.get("pesq_ultima"))
                dprot = _data(r.get("data_protocolo"))
                vence = prox is None or prox <= hoje
                # protocolou depois da última consulta: confere 2 dias úteis depois
                if dprot and (ult is None or dprot >= ult) and hoje >= _mais_uteis(dprot, 2):
                    vence = True
                if not vence or n in vistos:
                    continue
                vistos.add(n)
                urg = 0 if not r.get("pesq_ultima") else (1 if dprot and (ult is None or dprot >= ult) else 2)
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
        r = request.get_json(silent=True) or {}
        hoje = _hoje()
        agora_txt = _agora().strftime("%d/%m/%Y %H:%M")
        with db(commit=True) as cur:
            cur.execute("SELECT id, data_protocolo, pesq_json, pesq_mudou FROM agenda WHERE id = %s", [aid])
            row = cur.fetchone()
            if not row:
                return jsonify({"erro": "Não encontrado"}), 404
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
            cur.execute("""SELECT id, cliente_nome, processo, os, pesq_ultima, pesq_resultado, pesq_erro, pesq_novidade
                           FROM agenda WHERE pesq_novidade OR (COALESCE(pesq_erro, '') <> ''
                                 AND NOT COALESCE(finalizado, FALSE))
                           ORDER BY pesq_novidade DESC, id DESC LIMIT 100""")
            itens = cur.fetchall()
        return jsonify({"itens": [dict(i) for i in itens]})

    @app.route("/api/agenda/pesquisa/robo-status", methods=["GET"])
    @login_required
    def api_ag_pesq_robo_status():
        if _so_escritorio():
            return jsonify({"erro": "Sem permissão"}), 403
        chave = (os.environ.get("ROBO_API_KEY") or "").strip()
        req = urllib.request.Request(ROBO_URL + "/processos/status", headers={"X-Api-Key": chave})
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return jsonify(json.loads(resp.read().decode("utf-8") or "{}"))
        except Exception as e:
            return jsonify({"ok": False, "erro": "Robô não respondeu: %s" % e}), 502

    @app.route("/api/agenda/pesquisa/robo-print", methods=["GET"])
    @login_required
    def api_ag_pesq_robo_print():
        if session.get("perfil") != "admin":
            return jsonify({"erro": "Sem permissão"}), 403
        chave = (os.environ.get("ROBO_API_KEY") or "").strip()
        req = urllib.request.Request(ROBO_URL + "/processos/print", headers={"X-Api-Key": chave})
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                from flask import Response
                return Response(resp.read(), mimetype="image/png")
        except Exception as e:
            return jsonify({"erro": "Sem print: %s" % e}), 404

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
        if _so_escritorio():
            return jsonify({"erro": "Sem permissão"}), 403
        with db() as cur:
            cur.execute("SELECT id, processo, protocolo FROM agenda WHERE id = %s", [aid])
            row = cur.fetchone()
        if not row:
            return jsonify({"erro": "Não encontrado"}), 404
        n = _numero(row)
        if not n:
            return jsonify({"erro": "Coloque o nº do processo (instauração) com 15 dígitos e salve antes."}), 400
        chave = (os.environ.get("ROBO_API_KEY") or "").strip()
        req = urllib.request.Request(ROBO_URL + "/processos/consultar", method="POST",
                                     data=json.dumps({"itens": [{"id": aid, "numero": n}]}).encode("utf-8"),
                                     headers={"X-Api-Key": chave, "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=40) as resp:
                j = json.loads(resp.read().decode("utf-8") or "{}")
        except urllib.error.HTTPError as e:
            try:
                j = json.loads(e.read().decode("utf-8") or "{}")
            except Exception:
                j = {"erro": "Robô respondeu erro %s" % e.code}
            return jsonify({"erro": j.get("erro") or "Robô ocupado"}), 409
        except Exception as e:
            return jsonify({"erro": "Robô fora do ar: %s" % e}), 502
        if not j.get("ok"):
            return jsonify({"erro": j.get("erro") or "Robô não aceitou"}), 409
        return jsonify({"ok": True, "msg": "Consultando no Expresso… o resumo aparece aqui em 1 a 2 minutos."})

