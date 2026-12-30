"""
consultas_auto.py - preenchimento automático do cadastro da OS (API Full)

  GET /api/auto/placa/<placa>  -> chassi, marca/modelo, cor, ano fab./mod.   (Placa Básica, R$ 0,10)
  GET /api/auto/cpf/<cpf>      -> nome, nascimento, situação na Receita, óbito (Dados Cadastrais Básicos, R$ 0,17)

O token da API Full fica SÓ no Render (variável APIFULL_TOKEN), nunca no código.
Cada placa/CPF consultado fica guardado na memória por 24h para não pagar duas vezes
quando o campo é preenchido de novo.
"""
import json
import os
import re
import time
import urllib.error
import urllib.request

from flask import jsonify

APIFULL_URL = "https://api.apifull.com.br/api/"
CACHE_HORAS = 24


def _so_dig(s):
    return re.sub(r"\D", "", str(s or ""))


def _uf_de(v):
    if isinstance(v, dict):
        v = v.get("sigla") or v.get("uf") or v.get("descricao") or ""
    v = str(v or "").strip().upper()
    return v if re.fullmatch(r"[A-Z]{2}", v) else ""


def _uf(d):
    """UF da PLACA / emplacamento (origem). A letra da placa não diz onde o veículo está registrado hoje:
    carro transferido para GO mantém a placa de origem. Use só como informação, nunca para bloquear."""
    return _uf_de(_achar(d, "uf", "ufPlaca", "uf_placa", "ufEmplacamento", "uf_emplacamento"))


def _uf_registro(d):
    """UF de REGISTRO ATUAL (jurisdição) do veículo — só quando a consulta traz um campo que diz isso
    com certeza. Vazio quando não vier (aí ninguém bloqueia nada por estado). Diego, 09/12/2026 (OLH5I46)."""
    return _uf_de(_achar(d, "ufJurisdicao", "uf_jurisdicao", "ufRegistro", "uf_registro", "ufRegistroAtual",
                         "uf_registro_atual", "ufDomicilio", "uf_domicilio"))


def _achar(obj, *nomes):
    """Procura a primeira chave com um destes nomes em qualquer nível do JSON."""
    alvo = {n.lower() for n in nomes}
    pilha = [obj]
    while pilha:
        o = pilha.pop(0)
        if isinstance(o, dict):
            for k, v in o.items():
                if k.lower() in alvo and v not in (None, "", []):
                    return v
            pilha.extend(v for v in o.values() if isinstance(v, (dict, list)))
        elif isinstance(o, list):
            pilha.extend(o)
    return None


def _txt(obj, *nomes):
    """Primeiro valor de TEXTO/número (não objeto) com um destes nomes, em qualquer nível.
    A API Full passou a mandar {"chassi": {"dados": {"chassi": "9BM..."}, "error": false}} (dez/2026)."""
    alvo = {n.lower() for n in nomes}
    pilha = [obj]
    while pilha:
        o = pilha.pop(0)
        if isinstance(o, dict):
            for k, v in o.items():
                if k.lower() in alvo and isinstance(v, (str, int, float)) and not isinstance(v, bool) and str(v).strip():
                    return str(v).strip()
            pilha.extend(v for v in o.values() if isinstance(v, (dict, list)))
        elif isinstance(o, list):
            pilha.extend(o)
    return ""


def _desc(v):
    """Texto de um campo que pode vir como texto ou como objeto ({descricao, bruto, valor, numero...})."""
    if isinstance(v, dict):
        for k in ("descricao", "bruto", "valor", "numero", "nome", "texto", "codigo"):
            if v.get(k) not in (None, "", [], {}):
                return _desc(v.get(k))
        for x in v.values():
            if isinstance(x, (str, int, float)) and str(x).strip():
                return str(x)
        return ""
    if isinstance(v, list):
        return _desc(v[0]) if v else ""
    return "" if v is None else str(v)


def registrar(app, login_required):
    cache = {}

    def _chamar(link, campo, valor):
        chave = f"{link}:{valor}"
        hit = cache.get(chave)
        if hit and hit[0] > time.time():
            return hit[1], None
        token = os.environ.get("APIFULL_TOKEN", "")
        if not token:
            return None, "APIFULL_TOKEN não configurado no Render"
        try:
            req = urllib.request.Request(
                APIFULL_URL + link, method="POST",
                data=json.dumps({"link": link, campo: valor}).encode("utf-8"),
                headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=40) as r:
                j = json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            try:
                corpo = e.read().decode("utf-8", "replace")
                jj = json.loads(corpo)
                corpo = jj.get("message") or jj.get("mensagem") or jj.get("erro") or corpo
            except Exception:
                corpo = ""
            return None, f"falha na consulta (API Full HTTP {e.code}): {str(corpo)[:200]}"
        except Exception as e:
            return None, f"falha na consulta: {str(e)[:100]}"
        if str(j.get("status", "")).lower() != "sucesso" or not j.get("dados"):
            return None, str(j.get("message") or j.get("mensagem") or "não encontrado")[:150]
        cache[chave] = (time.time() + CACHE_HORAS * 3600, j["dados"])
        return j["dados"], None

    def consultar_placa(placa):
        """(dados, erro) — usada pela rota abaixo e pelo link do cliente (link_cliente.py)."""
        placa = re.sub(r"[^A-Z0-9]", "", str(placa or "").upper())
        if not re.fullmatch(r"[A-Z]{3}[0-9][A-Z0-9][0-9]{2}", placa):
            return None, "placa inválida"
        d, erro = _chamar("agregados-propria", "placa", placa)
        if erro:
            return None, erro
        modelo = d.get("modelo") if isinstance(d.get("modelo"), dict) else {}
        marca = _desc(d.get("marca"))
        nome_modelo = modelo.get("bruto") or " ".join(x for x in (marca, _desc(modelo)) if x)
        if not nome_modelo:
            nome_modelo = _txt(d, "marcamodelo", "marcaModelo", "marca_modelo", "modeloVeiculo") or " ".join(
                x for x in (_txt(d, "marca"), _txt(d, "modelo")) if x)
        mun, ufv = _txt(d, "municipio"), _txt(d, "uf")
        return {
            "chassi": _txt(d, "chassi", "numeroChassi", "numero_chassi"),
            "renavam": _txt(d, "renavam"),
            "modelo": nome_modelo or "",
            "cor": _txt(d, "cor") or _desc(d.get("cor")),
            "ano_fab": _txt(modelo, "anoFabricacao") or _txt(d, "anoFabricacao", "ano_fabricacao", "anoFab", "ano"),
            "ano_mod": _txt(modelo, "anoModelo") or _txt(d, "anoModelo", "ano_modelo", "anoMod"),
            "combustivel": _txt(d, "combustivel").upper(),
            "municipio": (f"{mun.upper()}/{ufv}" if mun and ufv else mun.upper()),
            "uf": _uf_registro(d),          # UF de registro atual (vazio se a consulta não trouxer com certeza)
            "uf_placa": _uf(d),             # UF da placa/emplacamento (origem) — só informação
        }, None

    app.config['AUTO_PLACA'] = consultar_placa

    @app.route("/api/auto/placa-bruto/<placa>", methods=["GET"])
    @login_required
    def auto_placa_bruto(placa):
        """Só admin: o JSON que a API Full devolveu para a placa (do cache de 24h; consulta se não tiver)."""
        from flask import session
        if session.get("perfil") != "admin":
            return jsonify(ok=False, erro="só admin"), 403
        placa = re.sub(r"[^A-Z0-9]", "", str(placa or "").upper())
        d, erro = _chamar("agregados-propria", "placa", placa)
        return jsonify(ok=not erro, erro=erro, dados=d)

    @app.route("/api/auto/placa/<placa>", methods=["GET"])
    @login_required
    def auto_placa(placa):
        dados, erro = consultar_placa(placa)
        if erro == "placa inválida":
            return jsonify(ok=False, erro=erro), 400
        if erro:
            return jsonify(ok=False, erro=erro), 200
        return jsonify(ok=True, dados=dados)

    def consultar_cpf_nome(cpf):
        """(dados, erro) com nome e nascimento — usada pelo link do cliente (link_cliente.py)."""
        cpf = _so_dig(cpf)
        if len(cpf) != 11:
            return None, "CPF inválido"
        d, erro = _chamar("pf-dados-cadastrais", "cpf", cpf)
        if erro:
            return None, erro
        b = d.get("dados_basicos") if isinstance(d.get("dados_basicos"), dict) else d
        nasc = str(b.get("data_nascimento") or _achar(d, "data_nascimento") or "")[:10]
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", nasc):
            nasc = f"{nasc[8:10]}/{nasc[5:7]}/{nasc[0:4]}"
        return {"nome": b.get("nome_completo") or _achar(d, "nome_completo", "nome") or "", "nasc": nasc}, None

    app.config['AUTO_CPF'] = consultar_cpf_nome

    @app.route("/api/auto/cpf/<cpf>", methods=["GET"])
    @login_required
    def auto_cpf(cpf):
        cpf = _so_dig(cpf)
        if len(cpf) != 11:
            return jsonify(ok=False, erro="CPF inválido"), 400
        d, erro = _chamar("pf-dados-cadastrais", "cpf", cpf)
        if erro:
            return jsonify(ok=False, erro=erro), 200
        b = d.get("dados_basicos") if isinstance(d.get("dados_basicos"), dict) else d
        nasc = str(b.get("data_nascimento") or _achar(d, "data_nascimento") or "")[:10]
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", nasc):
            nasc_br = f"{nasc[8:10]}/{nasc[5:7]}/{nasc[0:4]}"
        else:
            nasc_br, nasc = nasc, ""
        situacao = str(b.get("status_receita_federal") or _achar(d, "status_receita_federal") or "").upper()
        obito = bool(b.get("indicacao_obito")) or "FALECIDO" in situacao or "OBITO" in situacao
        return jsonify(ok=True, dados={
            "nome": b.get("nome_completo") or _achar(d, "nome_completo", "nome") or "",
            "genero": str(b.get("genero") or "")[:1].upper(),
            "nasc_iso": nasc,          # AAAA-MM-DD (campo tipo date)
            "nasc": nasc_br,           # DD/MM/AAAA (campo texto)
            "situacao": situacao,
            "obito": obito,
            "ano_obito": b.get("ano_obito") or "",
        })
