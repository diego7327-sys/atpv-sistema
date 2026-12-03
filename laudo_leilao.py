"""
laudo_leilao.py - aba CONSULTAS: laudo de leilão pela placa.

Pacotes (só o escritório vê o nome; o laudo do cliente não mostra):
  simples        -> Leilão com Score + indício de sinistro (APIBrasil) + FIPE (API Full)
  compra_segura  -> em preparação (falta testar débitos, gravame, CSV, roubo/furto, recall)
  premium        -> em preparação (Compra Segura + histórico de proprietários + fotos)

Rotas:
  POST /api/laudo-leilao              {placa, pacote, teste}  -> começa a consulta, devolve o id
  GET  /api/laudo-leilao/<id>         -> situação (processando / ok / erro)
  GET  /api/laudo-leilao              -> últimas consultas
  GET  /laudo-leilao/<id>             -> o laudo (HTML pronto para imprimir / salvar em PDF)

Tokens SÓ nas variáveis do Render: APIBRASIL_TOKEN e APIFULL_TOKEN.
Cada laudo emitido fica guardado (R2 quando configurado, senão no banco) com data e hora:
é a prova do que as bases diziam no dia da consulta.
Regra de segurança: se qualquer base não responder certo, NÃO sai laudo (nunca um
"nada consta" falso).
"""
import json
import os
import re
import threading
import time
import urllib.request
from datetime import datetime, timedelta

from flask import jsonify, request, session, Response

import laudo_gerador as G

APIBRASIL_URL = "https://gateway.apibrasil.io/api/v2/consulta/veiculos/credits"
APIFULL_URL = "https://api.apifull.com.br/api/"
PACOTES_ATIVOS = {"simples"}
PLACA_RE = re.compile(r"^[A-Z]{3}[0-9][A-Z0-9][0-9]{2}$")

SCHEMA = """
CREATE TABLE IF NOT EXISTS laudos_leilao (
    id        BIGSERIAL PRIMARY KEY,
    placa     TEXT NOT NULL,
    pacote    TEXT DEFAULT 'simples',
    teste     BOOLEAN DEFAULT FALSE,
    usuario   TEXT DEFAULT '',
    criado    TEXT DEFAULT '',
    status    TEXT DEFAULT 'processando',
    erro      TEXT DEFAULT '',
    resultado TEXT DEFAULT '',
    custo     TEXT DEFAULT '',
    bruto     TEXT DEFAULT '',
    html      TEXT DEFAULT '',
    r2_chave  TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS laudos_leilao_placa_idx ON laudos_leilao (placa);
"""


def _agora():
    return datetime.now(G.TZ)


def _post_json(url, corpo, token, timeout=90):
    req = urllib.request.Request(
        url, method="POST", data=json.dumps(corpo).encode("utf-8"),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json",
                 "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            return json.loads(e.read().decode("utf-8"))
        except Exception:
            raise RuntimeError(f"HTTP {e.code}")


def _s(x):
    return "" if x is None else str(x).strip()


def _t(x):
    """Texto da APIBrasil para exibir: vem com "_" no lugar de espaço (ALLIANZ_SEGUROS_SA)."""
    return re.sub(r"\s+", " ", _s(x).replace("_", " ")).strip()


# ───────────────────────── APIBrasil: Leilão com Score ─────────────────────────
def consultar_leilao(placa, teste):
    token = os.environ.get("APIBRASIL_TOKEN", "").strip()
    if not token:
        raise RuntimeError("APIBRASIL_TOKEN não configurado no Render")
    j = _post_json(APIBRASIL_URL, {"tipo": "leilao-completo-score", "placa": placa, "homolog": bool(teste)}, token)
    if j.get("error") or int(j.get("status_code") or 0) != 200:
        raise RuntimeError("APIBrasil: " + _s(j.get("message") or j.get("mensagem") or "erro na consulta")[:200])
    vei = ((j.get("data") or {}).get("veicular") or {})
    lei = vei.get("leilao")
    sin = vei.get("indicio_sinistro")
    if not isinstance(lei, dict) or _s((lei.get("status_retorno") or {}).get("codigo")) != "1":
        raise RuntimeError("A base de leilão não respondeu corretamente — laudo NÃO emitido (nada foi afirmado ao cliente).")
    if not isinstance(sin, dict) or _s((sin.get("status_retorno") or {}).get("codigo")) != "1":
        raise RuntimeError("A base de sinistro não respondeu corretamente — laudo NÃO emitido (nada foi afirmado ao cliente).")
    return j, lei, sin


def converter_leilao(placa, lei, sin, data_consulta, id_consulta):
    """Resposta da APIBrasil -> formato que o gerador do laudo entende."""
    dv = lei.get("dados_veiculo") or {}
    sc = lei.get("score") or {}
    ocs = [o for o in (lei.get("ocorrencias") or []) if isinstance(o, dict)]
    registros = []
    for o in ocs:
        data = _t(o.get("data_leilao"))
        registros.append({
            "leiloeiro": _t(o.get("leiloeiro")), "comitente": _t(o.get("comitente")),
            "lote": "" if _t(o.get("lote")) in ("0", "") else _t(o.get("lote")),
            "dataLeilao": "" if data.startswith("01/01/0001") else data,
            "patio": _t(o.get("patio")),
            "condicoesVeiculo": _t(o.get("condicao_geral_veiculo")),
            "situacaoChassi": _t(o.get("situacao_chassi")),
            "condicoesMotor": _t(o.get("condicao_motor")),
            "condicoesCambio": _t(o.get("condicao_cambio")),
            "condicoesMecanica": _t(o.get("condicao_mecanica")),
            "observacao": _t(o.get("observacoes")),
            "imagens": [i for i in (o.get("imagens") or []) if isinstance(i, str)],
        })
    try:
        qtd = int(_t(lei.get("quantidade_ocorrencias")) or 0)
    except ValueError:
        qtd = 0
    ck = lei.get("check_list_veiculo") or {}
    tem_ck = _t(ck.get("existe_informacao")) == "1"

    def parte(k):
        if not tem_ck:
            return "NAO INFORMADO"
        p = ck.get(k)
        if isinstance(p, dict):
            return _t(p.get("descricao")) or _t(p.get("codigo")) or "NAO INFORMADO"
        return _t(p) or "NAO INFORMADO"

    checklist = {
        "frente": parte("frente"), "traseira": parte("traseira"), "teto": parte("teto"),
        "interior": parte("interior"), "lateralEsquerda": parte("lateral_esquerda"),
        "lateralDireita": parte("lateral_direita"),
        "rodas": (_t(ck.get("rodas_faltantes")) or "NAO INFORMADO") if tem_ck else "NAO INFORMADO",
        "queimado": (_t(ck.get("local_queimado")) or "NAO INFORMADO") if tem_ck else "NAO INFORMADO",
        "airBag": (_t(ck.get("airbags_rompidos")) or "NAO INFORMADO") if tem_ck else "NAO INFORMADO",
        "obs": (_t(ck.get("observacoes")) or "NAO INFORMADO") if tem_ck else "NAO INFORMADO",
    }
    L = {
        "existeRegistro": bool(qtd or registros),
        "placa": _t(dv.get("placa")) or placa,
        "chassi": _t(dv.get("chassi")), "modelo": _t(dv.get("marca_modelo")),
        "situacaoChassi": next((r["situacaoChassi"] for r in registros if r["situacaoChassi"]), ""),
        "anoFabricacao": _t(dv.get("ano_fabricacao")), "anoModelo": _t(dv.get("ano_modelo")),
        "combustivel": _t(dv.get("combustivel")), "cor": _t(dv.get("cor")),
        "renavam": _t(dv.get("renavam")), "segmento": _t(dv.get("categoria")), "subSegmento": "",
        "score": "", "aceitaVeiculo": _t(sc.get("aceitacao")),
        "percentualSobreRef": _t(sc.get("percentual_sobre_tabela_referencia")),
        "exigenciaVistoriaEspecial": _t(sc.get("exige_vistoria_especial")),
        "scorePontuacao": _t(sc.get("pontuacao")), "descricaoPontuacao": _t(sc.get("descricao_pontuacao")),
        "motor": _t(dv.get("motor")), "numeroCaixaCambio": _t(dv.get("cambio")),
        "numeroCarroceria": _t(dv.get("carroceria")),
        "registrosLeilao": registros, "checkList": checklist,
    }
    dados = {"status": "sucesso", "dados": {
        "resposta": {"parametro": placa, "dataConsulta": data_consulta, "tipoConsulta": "Leilão com Score",
                     "idConsulta": id_consulta},
        "retorno": {"leilao": L, "remarketing": {"existeRegistro": False}}}}

    n = len(registros) or qtd
    if n:
        r0 = registros[0] if registros else {}
        det = ", ".join(x for x in (r0.get("comitente", "").title(),
                                    ("lote " + r0["lote"]) if r0.get("lote") else "",
                                    r0.get("dataLeilao", "")) if x)
        res_leilao = f"{n} registro(s)" + (f" ({det}{' e outros' if n > 1 else ''})" if det else "")
    else:
        res_leilao = "Nenhum registro encontrado"
    tem_sin = _t(sin.get("existe_ocorrencia")) == "1"
    bases = [
        {"base": "Leilão com Score", "resultado": res_leilao, "temRegistro": bool(n)},
        {"base": "Indício de sinistro (bases de seguradoras)",
         "resultado": ("EXISTE indício de sinistro (seguro acionado / indenização)" if tem_sin
                       else "Nenhum indício de sinistro encontrado"), "temRegistro": tem_sin},
    ]
    fotos = [i for r in registros for i in r["imagens"]]
    return dados, bases, fotos


# ───────────────────────── API Full: FIPE ─────────────────────────
def _valor_brl(x):
    s = _s(x).replace("R$", "").strip()
    if not s:
        return None
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    try:
        v = float(s)
        return v if v > 0 else None
    except ValueError:
        return None


def consultar_fipe(placa):
    """FIPE pela placa (API Full, ~R$ 0,11). Se não vier certo, o laudo sai sem FIPE."""
    token = os.environ.get("APIFULL_TOKEN", "").strip()
    if not token:
        return None, None
    try:
        j = _post_json(APIFULL_URL + "fipe", {"link": "fipe", "placa": placa}, token, timeout=40)
    except Exception as e:
        return None, {"erro": str(e)[:200]}
    if _s(j.get("status")).lower() != "sucesso":
        return None, j
    d = j.get("dados")
    cands = []
    pilha = [d]
    while pilha:
        o = pilha.pop(0)
        if isinstance(o, dict):
            chaves = {k.lower(): k for k in o}
            kv = next((chaves[k] for k in ("valor", "valorfipe", "valor_fipe", "preco", "price") if k in chaves), None)
            if kv and _valor_brl(o[kv]):
                cands.append(o)
            pilha.extend(v for v in o.values() if isinstance(v, (dict, list)))
        elif isinstance(o, list):
            pilha.extend(o)
    if not cands:
        return None, j

    def pega(o, *nomes):
        low = {k.lower(): v for k, v in o.items()}
        for n in nomes:
            if _s(low.get(n.lower())):
                return _s(low.get(n.lower()))
        return ""

    o = next((c for c in cands if c.get("principal") is True), cands[0])
    kv = next(k for k in o if k.lower() in ("valor", "valorfipe", "valor_fipe", "preco", "price"))
    fipe = {
        "valor": _valor_brl(o[kv]),
        "codigo": pega(o, "codigoFipe", "codigo_fipe", "codigo", "fipe_codigo", "codeFipe"),
        "modelo": pega(o, "modelo", "marcaModelo", "marca_modelo", "descricao", "versao", "model"),
        "mesReferencia": pega(o, "mesReferencia", "mes_referencia", "referencia", "mesAnoReferencia", "dataReferencia"),
        "anoModelo": pega(o, "anoModelo", "ano_modelo", "ano"),
    }
    if len(cands) > 1:
        fipe["obs"] = f"{len(cands)} versões encontradas na FIPE; mostrada a primeira."
    return fipe, j


# ───────────────────────── registro das rotas ─────────────────────────
def registrar(app, db, login_required):
    with db(commit=True) as cur:
        cur.execute(SCHEMA)

    try:
        import armazenamento as ARM
    except Exception:
        ARM = None

    def _atualiza(id_, **campos):
        sets = ", ".join(f"{k} = %s" for k in campos)
        with db(commit=True) as cur:
            cur.execute(f"UPDATE laudos_leilao SET {sets} WHERE id = %s", list(campos.values()) + [id_])

    def _processar(id_, placa, pacote, teste):
        try:
            agora = _agora()
            data_consulta = agora.strftime("%d/%m/%Y às %H:%M")
            id_val = f"DD-{agora.year}-{id_:06d}"
            bruto = {}
            j, lei, sin = consultar_leilao(placa, teste)
            bruto["leilao_apibrasil"] = j
            dados, bases, fotos = converter_leilao(placa, lei, sin, data_consulta, id_val)
            sit = {"pacote": pacote, "idValidacao": id_val, "basesLeilao": bases,
                   "renavam": dados["dados"]["retorno"]["leilao"].get("renavam", "")}
            if teste:
                sit["modelo_ilustrativo"] = True
            else:
                fipe, jf = consultar_fipe(placa)
                bruto["fipe_apifull"] = jf
                if fipe:
                    sit["fipe"] = fipe
            doc = G.montar_html(dados, fotos if pacote == "premium" else [], sit)
            tem_leilao = dados["dados"]["retorno"]["leilao"]["existeRegistro"]
            tem_sin = bases[1]["temRegistro"]
            resultado = ("CONSTA LEILÃO" if tem_leilao else "NADA CONSTA") + (" · SINISTRO" if tem_sin else "")
            custo = "" if teste else _s(j.get("valor_consulta") or j.get("tax"))
            bruto_txt = json.dumps(bruto, ensure_ascii=False)
            chave = ""
            if ARM and ARM.r2_ativo():
                try:
                    chave = ARM.chave_nova(f"laudo_{placa}_{id_}.html", pasta="laudos")
                    ARM.r2_gravar(chave, doc.encode("utf-8"), "text/html; charset=utf-8")
                    ARM.r2_gravar(chave + ".json", bruto_txt.encode("utf-8"), "application/json")
                except Exception as e:
                    print("laudo: R2 falhou, guardando no banco:", e)
                    chave = ""
            _atualiza(id_, status="ok", resultado=resultado, custo=custo, r2_chave=chave,
                      html="" if chave else doc, bruto="" if chave else bruto_txt)
        except Exception as e:
            _atualiza(id_, status="erro", erro=str(e)[:400])

    @app.route("/api/laudo-leilao", methods=["POST"])
    @login_required
    def laudo_iniciar():
        b = request.get_json(silent=True) or {}
        placa = re.sub(r"[^A-Z0-9]", "", _s(b.get("placa")).upper())
        pacote = _s(b.get("pacote")).lower() or "simples"
        teste = bool(b.get("teste"))
        if not PLACA_RE.match(placa):
            return jsonify(ok=False, erro="Placa inválida."), 400
        if pacote not in PACOTES_ATIVOS:
            return jsonify(ok=False, erro="Esse pacote ainda está em preparação."), 400
        limite = (_agora() - timedelta(minutes=15)).strftime("%Y-%m-%d %H:%M:%S")
        with db() as cur:
            cur.execute("""SELECT id, status FROM laudos_leilao WHERE placa=%s AND pacote=%s AND teste=%s
                           AND status IN ('processando','ok') AND criado >= %s ORDER BY id DESC LIMIT 1""",
                        (placa, pacote, teste, limite))
            ja = cur.fetchone()
        if ja and not b.get("forcar"):
            return jsonify(ok=True, id=ja["id"], repetida=True)
        with db(commit=True) as cur:
            cur.execute("""INSERT INTO laudos_leilao (placa, pacote, teste, usuario, criado, status)
                           VALUES (%s,%s,%s,%s,%s,'processando') RETURNING id""",
                        (placa, pacote, teste, session.get("user_nome", ""), _agora().strftime("%Y-%m-%d %H:%M:%S")))
            id_ = cur.fetchone()["id"]
        threading.Thread(target=_processar, args=(id_, placa, pacote, teste), daemon=True).start()
        return jsonify(ok=True, id=id_)

    @app.route("/api/laudo-leilao/<int:id_>", methods=["GET"])
    @login_required
    def laudo_status(id_):
        with db() as cur:
            cur.execute("SELECT id, placa, pacote, teste, status, erro, resultado FROM laudos_leilao WHERE id=%s", (id_,))
            r = cur.fetchone()
        if not r:
            return jsonify(ok=False, erro="não encontrado"), 404
        return jsonify(ok=True, **dict(r))

    @app.route("/api/laudo-leilao", methods=["GET"])
    @login_required
    def laudo_lista():
        with db() as cur:
            cur.execute("""SELECT id, placa, pacote, teste, usuario, criado, status, erro, resultado, custo
                           FROM laudos_leilao WHERE pacote NOT LIKE 'api:%%' ORDER BY id DESC LIMIT 80""")
            return jsonify(ok=True, itens=[dict(r) for r in cur.fetchall()])

    BARRA = """<style>
*{-webkit-print-color-adjust:exact;print-color-adjust:exact}
@media screen{html{background:#5b6270}body{max-width:210mm;margin:64px auto 30px;background:#fff;padding:14mm 13mm;box-shadow:0 4px 30px rgba(0,0,0,.35)}}
@media print{.barra-laudo{display:none!important}}
.barra-laudo{position:fixed;top:0;left:0;right:0;z-index:99;background:#0d0f14;color:#e8eaf0;font:13px Arial;display:flex;gap:10px;align-items:center;padding:10px 16px}
.barra-laudo button{background:#00d4aa;color:#000;border:0;border-radius:7px;padding:8px 16px;font-weight:700;cursor:pointer}
.barra-laudo span{opacity:.75}
</style>
<div class="barra-laudo"><button onclick="window.print()">⬇ Salvar PDF / Imprimir</button>
<span>Na janela de impressão: Destino <b>Salvar como PDF</b> · em "Mais definições" desmarque <b>Cabeçalhos e rodapés</b> e marque <b>Gráficos de plano de fundo</b>.</span></div>"""

    @app.route("/laudo-leilao/<int:id_>", methods=["GET"])
    @login_required
    def laudo_ver(id_):
        with db() as cur:
            cur.execute("SELECT placa, status, html, r2_chave FROM laudos_leilao WHERE id=%s", (id_,))
            r = cur.fetchone()
        if not r or r["status"] != "ok":
            return Response("Laudo não encontrado ou ainda em processamento.", 404, mimetype="text/plain")
        doc = r["html"]
        if r["r2_chave"]:
            doc = ARM.r2_ler(r["r2_chave"]).decode("utf-8")
        doc = doc.replace("<body>", "<body>" + BARRA, 1)
        doc = doc.replace("<head>", f"<head><title>Laudo de leilão {r['placa']}</title>", 1)
        return Response(doc, mimetype="text/html")

    # ── só admin: roda UMA consulta da API Full e guarda a resposta crua (para mapear os campos) ──
    LINKS_TESTE = {"bin-estadual": "parametro", "debitos-veicular-v2": "placa", "gravame-v2": "parametro",
                   "roubo-furto-v2": "parametro", "recall": "placa", "csv-v2": "placa", "bin-nacional": "placa",
                   "proprietario-atual": "placa", "renajud-v2": "parametro", "fipe": "placa"}

    def _teste_api(id_, link, placa):
        try:
            token = os.environ.get("APIFULL_TOKEN", "").strip()
            j = _post_json(APIFULL_URL + link, {"link": link, LINKS_TESTE[link]: placa}, token, timeout=120)
            _atualiza(id_, status="ok", resultado=_s(j.get("status"))[:40], bruto=json.dumps(j, ensure_ascii=False))
        except Exception as e:
            _atualiza(id_, status="erro", erro=str(e)[:400])

    @app.route("/api/laudo-leilao/teste-api", methods=["POST"])
    @login_required
    def laudo_teste_api():
        if session.get("perfil") != "admin":
            return jsonify(ok=False, erro="só admin"), 403
        b = request.get_json(silent=True) or {}
        link = _s(b.get("link"))
        placa = re.sub(r"[^A-Z0-9]", "", _s(b.get("placa")).upper())
        if link not in LINKS_TESTE or not PLACA_RE.match(placa):
            return jsonify(ok=False, erro="link ou placa inválidos"), 400
        with db(commit=True) as cur:
            cur.execute("""INSERT INTO laudos_leilao (placa, pacote, teste, usuario, criado, status)
                           VALUES (%s,%s,TRUE,%s,%s,'processando') RETURNING id""",
                        (placa, "api:" + link, session.get("user_nome", ""), _agora().strftime("%Y-%m-%d %H:%M:%S")))
            id_ = cur.fetchone()["id"]
        threading.Thread(target=_teste_api, args=(id_, link, placa), daemon=True).start()
        return jsonify(ok=True, id=id_)

    @app.route("/api/laudo-leilao/<int:id_>/bruto", methods=["GET"])
    @login_required
    def laudo_bruto(id_):
        if session.get("perfil") != "admin":
            return jsonify(ok=False, erro="só admin"), 403
        with db() as cur:
            cur.execute("SELECT bruto, r2_chave FROM laudos_leilao WHERE id=%s", (id_,))
            r = cur.fetchone()
        if not r:
            return jsonify(ok=False), 404
        txt = r["bruto"] or (ARM.r2_ler(r["r2_chave"] + ".json").decode("utf-8") if r["r2_chave"] else "{}")
        return Response(txt, mimetype="application/json")
