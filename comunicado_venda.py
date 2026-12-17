"""
comunicado_venda.py - aba CONSULTAS > COMUNICADO DE VENDA (API Carven / Valid Hub).

Fluxo da Carven: login -> inserir (devolve protocolo, NÃO transmite) -> conferir -> transmitir -> comprovante PDF.
Custo: R$ 20 por comunicado transmitido (pós-pago, cobrado pela Carven). Em homologação não cobra.

Variáveis no Render (nunca no código):
  CARVEN_CLIENT_ID, CARVEN_CLIENT_SECRET   (chaves geradas em Minha Conta > Configurações > Chave da API)
  CARVEN_URL   (opcional) padrão = homologação https://homologacao.carven.com.br ;
               produção = https://www.carven.com.br
  MODO TESTE (só admin, não cobra): CARVEN_HML_CLIENT_ID, CARVEN_HML_CLIENT_SECRET,
               CARVEN_HML_URL (opcional, padrão https://hml.carven.com.br)

Rotas:
  GET  /api/comunicado/ambiente               -> homologação/produção e se as chaves estão no Render
  GET  /api/comunicado/preencher?placa=       -> puxa vendedor/comprador/valor do último ATPV e o Renavam/anos da OS
  GET  /api/comunicado/cidade/<cep>           -> código IBGE da cidade (ViaCEP)
  POST /api/comunicado/ler-atpv {pdf_b64}     -> lê o PDF do ATPV-e (Senatran) e devolve os campos do formulário
  POST /api/comunicado                        -> registra na Carven (inserir) e guarda o protocolo
  POST /api/comunicado/<id>/transmitir        -> transmite ao órgão (é aqui que cobra)
  GET  /api/comunicado/<id>                   -> situação atualizada na Carven
  GET  /api/comunicado/<id>/motivos           -> motivos de cancelamento
  POST /api/comunicado/<id>/cancelar          {id_motivo}
  GET  /api/comunicado                        -> lista (?dia= | ?mes= | ?placa= ; sem filtro = hoje)
  GET  /comunicado/<id>/comprovante.pdf       -> comprovante (PDF da Carven, fica guardado)
  POST /api/comunicado/<id>/gerar-os {cliente: vendedor|comprador, valor, os_numero?} -> OS nova ou inclui numa OS que já existe
  GET  /api/comunicado/<id>/os-existentes     -> OS já cadastradas da placa (para incluir o comunicado nelas)
  POST /api/comunicado/<id>/atpv {pdf_b64}    -> guarda o PDF do ATPV-e junto do comunicado
  GET  /comunicado/<id>/atpv.pdf              -> abre o ATPV-e guardado
"""
import base64
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import timedelta

from flask import jsonify, request, session, Response

from laudo_leilao import _agora, _s, _valor_brl, PLACA_RE, _so_admin, _por_usuario

HOMOLOG = "https://homologacao.carven.com.br"
HML_TESTE = "https://hml.carven.com.br"
CUSTO = 20.00

SITUACOES = {1: "Cadastrada", 2: "Excluída sem enviar", 3: "Bloqueada", 4: "Não desbloqueada", 5: "Comunicada",
             6: "Cancelada", 7: "Comunicação com ERRO", 8: "Certidão gerada"}   # manual de integração 1.09, anexo V

SCHEMA = """
CREATE TABLE IF NOT EXISTS comunicados_venda (
    id            BIGSERIAL PRIMARY KEY,
    ambiente      TEXT DEFAULT '',
    placa         TEXT NOT NULL,
    vendedor_nome TEXT DEFAULT '',
    comprador_nome TEXT DEFAULT '',
    valor         TEXT DEFAULT '',
    data_venda    TEXT DEFAULT '',
    payload       TEXT DEFAULT '',
    protocolo     TEXT DEFAULT '',
    situacao_cod  INTEGER DEFAULT 0,
    situacao      TEXT DEFAULT '',
    status        TEXT DEFAULT '',
    erro          TEXT DEFAULT '',
    custo         TEXT DEFAULT '',
    usuario       TEXT DEFAULT '',
    criado        TEXT DEFAULT '',
    transmitido   TEXT DEFAULT '',
    comprovante_b64 TEXT DEFAULT '',
    r2_chave      TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS comunicados_venda_placa_idx ON comunicados_venda (placa);
ALTER TABLE comunicados_venda ADD COLUMN IF NOT EXISTS transmitido_por TEXT DEFAULT '';
ALTER TABLE comunicados_venda ADD COLUMN IF NOT EXISTS os_numero INTEGER;
ALTER TABLE comunicados_venda ADD COLUMN IF NOT EXISTS extra TEXT DEFAULT '';
ALTER TABLE comunicados_venda ADD COLUMN IF NOT EXISTS atpv_r2 TEXT DEFAULT '';
ALTER TABLE comunicados_venda ADD COLUMN IF NOT EXISTS atpv_b64 TEXT DEFAULT '';
"""


def _so_dig(x):
    return re.sub(r"\D", "", _s(x))


def _url_base(amb=None):
    if amb == "teste":
        return (os.environ.get("CARVEN_HML_URL", "").strip() or HML_TESTE).rstrip("/")
    return (os.environ.get("CARVEN_URL", "").strip() or HOMOLOG).rstrip("/")


def _ambiente():
    """Ambiente principal (o do CARVEN_URL)."""
    u = _url_base()
    return "homologacao" if ("homologacao" in u or "//hml." in u) else "producao"


def _chaves(amb=None):
    if amb == "teste":
        return (os.environ.get("CARVEN_HML_CLIENT_ID", "").strip(), os.environ.get("CARVEN_HML_CLIENT_SECRET", "").strip())
    return (os.environ.get("CARVEN_CLIENT_ID", "").strip(), os.environ.get("CARVEN_CLIENT_SECRET", "").strip())


def _amb_da_linha(r):
    """Cada comunicado fala sempre com o ambiente em que foi registrado."""
    return "teste" if (r.get("ambiente") if hasattr(r, "get") else r["ambiente"]) == "teste" else None


def _nao_cobra(ambiente):
    return ambiente in ("teste", "homologacao")


def _brl(v):
    return "R$ " + f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _data_br(x):
    """AAAA-MM-DD ou DD/MM/AAAA -> DD/MM/AAAA"""
    x = _s(x)
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", x)
    if m:
        return f"{m.group(3)}/{m.group(2)}/{m.group(1)}"
    return x if re.fullmatch(r"\d{2}/\d{2}/\d{4}", x) else ""


# ───────────────────────── cliente da API Carven ─────────────────────────
_TOKENS = {}


class CarvenErro(RuntimeError):
    pass


class _SemRedirecionar(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


_ABRIR = urllib.request.build_opener(_SemRedirecionar)


def _http(metodo, caminho, corpo=None, token=None, binario=False, timeout=60, _url=None, _saltos=0, amb=None):
    url = _url or (_url_base(amb) + caminho)
    dados = json.dumps(corpo).encode("utf-8") if corpo is not None else None
    cab = {"Content-Type": "application/json", "Accept": "application/json", "Cache-Control": "no-cache",
           "User-Agent": "Mozilla/5.0 (atpv-sistema)"}
    if token:
        cab["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, data=dados, method=metodo, headers=cab)
    try:
        with _ABRIR.open(req, timeout=timeout) as r:
            b = r.read()
            if binario and (r.headers.get("Content-Type", "").startswith("application/pdf") or b[:4] == b"%PDF"):
                return r.status, b
            try:
                return r.status, json.loads(b.decode("utf-8") or "{}")
            except Exception:
                return r.status, {"status": "erro", "msg": b[:200].decode("utf-8", "ignore")}
    except urllib.error.HTTPError as e:
        if e.code in (301, 302, 303, 307, 308):
            destino = urllib.parse.urljoin(url, e.headers.get("Location") or "")
            # segue o redirecionamento mantendo o método e o corpo (ex.: http->https, sem www->www, barra no fim)
            if _saltos < 3 and destino and "/api/" in destino:
                return _http(metodo, caminho, corpo, token, binario, timeout, _url=destino, _saltos=_saltos + 1, amb=amb)
            return e.code, {"status": "erro", "msg": f"HTTP {e.code} redirecionado para {destino[:150]}"}
        b = e.read()
        try:
            return e.code, json.loads(b.decode("utf-8") or "{}")
        except Exception:
            return e.code, {"status": "erro", "msg": f"HTTP {e.code}"}


def _login(forcar=False, amb=None):
    t = _TOKENS.setdefault(amb or "principal", {"valor": "", "ate": 0.0})
    if not forcar and t["valor"] and t["ate"] > time.time() + 60:
        return t["valor"]
    cid, sec = _chaves(amb)
    if not cid or not sec:
        if amb == "teste":
            raise CarvenErro("Chaves de TESTE da Carven não configuradas no Render (CARVEN_HML_CLIENT_ID e CARVEN_HML_CLIENT_SECRET).")
        raise CarvenErro("Chaves da Carven não configuradas no Render (CARVEN_CLIENT_ID e CARVEN_CLIENT_SECRET).")
    st, j = _http("POST", "/api/auth/login", {"client_id": cid, "client_secret": sec}, amb=amb)
    tk = j.get("access_token") if isinstance(j, dict) else None
    if st != 200 or not tk:
        raise CarvenErro("Login na Carven recusado: " + _msg(j))
    t["valor"] = tk
    t["ate"] = time.time() + int(j.get("expires_after") or 3600)
    return tk


def _msg(j):
    if not isinstance(j, dict):
        return "resposta inesperada"
    m = _s(j.get("msg") or j.get("message") or j.get("status") or "erro")
    val = j.get("validacao")
    if isinstance(val, list) and val:
        m += " — " + "; ".join(_s(v) for v in val)
    if j.get("cod"):
        m += f" ({j['cod']})"
    return m[:500]


def carven(metodo, caminho, corpo=None, binario=False, amb=None):
    """Chama a Carven com o token; se o token venceu, entra de novo uma vez. amb='teste' = homologação (não cobra)."""
    st, j = _http(metodo, caminho, corpo, _login(amb=amb), binario, amb=amb)
    if st == 401:
        st, j = _http(metodo, caminho, corpo, _login(forcar=True, amb=amb), binario, amb=amb)
    return st, j


def ibge_do_cep(cep):
    cep = _so_dig(cep)
    if len(cep) != 8:
        return None, None, None
    req = urllib.request.Request(f"https://viacep.com.br/ws/{cep}/json/", headers={"Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=15) as r:
        j = json.loads(r.read().decode("utf-8"))
    if j.get("erro") or not j.get("ibge"):
        return None, None, None
    return int(j["ibge"]), f"{j.get('localidade', '')}/{j.get('uf', '')}", j


# ───────────────────────── leitura do PDF do ATPV-e (layout Senatran 2.x) ─────────────────────────
def _norm(t):
    import unicodedata
    t = unicodedata.normalize("NFKD", _s(t)).encode("ascii", "ignore").decode().upper()
    return re.sub(r"\s+", " ", t.replace("\u2010", "-")).strip()


def _endereco_atpv(linhas):
    """'RUA JOSE F DA SILVA SN QD 6 LT 8' + 'RSD LEBLON II CEP: 72940-000' -> rua, número, complemento, bairro, CEP"""
    txt = " ".join(_s(l) for l in linhas)
    cep = ""
    m = re.search(r"CEP:?\s*(\d{5}-?\d{3})", txt, re.I)
    if m:
        cep = _so_dig(m.group(1))
    l1 = _s(linhas[0]) if linhas else ""
    l2 = re.sub(r"\s*CEP:?\s*\d{5}-?\d{3}.*$", "", _s(linhas[1]) if len(linhas) > 1 else "", flags=re.I).strip()
    rua, num, comp = l1, "", ""
    pal = l1.split()
    for i, w in enumerate(pal):
        if i >= 2 and (re.fullmatch(r"\d+[A-Z]?", w) or w.upper() in ("SN", "S/N", "S/Nº", "SN.")):
            if i > 0 and pal[i - 1].upper() in ("QD", "QUADRA", "LT", "LOTE", "Q", "L", "BL", "AP", "APTO", "CASA"):
                continue
            if i > 0 and pal[i - 1].upper().rstrip("-") in ("BR", "GO", "DF", "MG", "SP", "MT", "MS", "TO", "BA", "KM", "ROD", "RODOVIA"):
                continue      # ROD BR 060 / GO 330 / KM 622: o número faz parte do nome da rodovia
            ant = pal[:i]
            if ant and ant[-1].upper().rstrip(".:") in ("N", "Nº", "NO", "NUM", "NUMERO", "NÚMERO"):
                ant = ant[:-1]
            rua, num, comp = " ".join(ant), ("SN" if not w[0].isdigit() else w), " ".join(pal[i + 1:])
            break
    else:
        m2 = re.search(r"\b(QD|QUADRA)\b", l1, re.I)       # sem número: QD/LT vira complemento, número = SN
        if m2:
            rua, num, comp = l1[:m2.start()].strip(" ,"), "SN", l1[m2.start():].strip()
    return {"logradouro": rua.strip(" ,"), "numero": num, "complemento": comp.strip(" ,"), "bairro": l2, "cep": cep}


def ler_atpv(pdf):
    import pymupdf as fitz
    doc = fitz.open(stream=pdf, filetype="pdf")
    if not len(doc):
        raise ValueError("PDF vazio.")
    pg = doc[0]
    linhas = []
    for b in pg.get_text("dict")["blocks"]:
        for l in b.get("lines", []):
            t = "".join(sp["text"] for sp in l["spans"]).strip()
            if t:
                linhas.append({"t": t, "n": _norm(t), "x": l["bbox"][0], "y0": l["bbox"][1], "y1": l["bbox"][3],
                               "tam": max(sp["size"] for sp in l["spans"])})
    if "ATPV" not in " ".join(l["n"] for l in linhas) and "TRANSFERENCIA DE PROPRIEDADE" not in " ".join(l["n"] for l in linhas):
        raise ValueError("Esse arquivo não parece um ATPV-e (use o PDF original baixado do Detran/Senatran).")
    rotulos = [l for l in linhas if l["tam"] < 8.5]
    valores = [l for l in linhas if l["tam"] >= 8.5]

    def achar(nome, zona=None, varias=False):
        for r in rotulos:
            if r["n"] != nome or (zona and not zona(r)):
                continue
            abaixo = sorted([v for v in valores if 0 <= v["y0"] - r["y1"] + 3 <= 16 and abs(v["x"] - r["x"]) <= 8],
                            key=lambda v: v["y0"])
            if not abaixo:
                return [] if varias else ""
            if varias:
                out = [abaixo[0]]
                for v in sorted([v for v in valores if abs(v["x"] - r["x"]) <= 8 and v["y0"] > abaixo[0]["y0"]], key=lambda v: v["y0"]):
                    if v["y0"] - out[-1]["y1"] <= 4:
                        out.append(v)
                return [v["t"] for v in out]
            return abaixo[0]["t"]
        return [] if varias else ""

    # vendedor = coluna da direita no alto; comprador = bloco de baixo
    y_comp = min([r["y0"] for r in rotulos if r["n"] == "IDENTIFICACAO DO COMPRADOR"] or [10 ** 6])
    vend = lambda r: r["x"] > 250 and r["y0"] < y_comp
    comp = lambda r: r["y0"] > y_comp

    uf_det = ""
    for l in linhas:
        if l["n"].startswith("DETRAN"):
            m = re.search(r"DETRAN\s*-\s*([A-Z]{2})", l["n"])
            if m:
                uf_det = m.group(1)
            else:
                viz = [v for v in linhas if abs(v["y0"] - l["y0"]) < 4 and v["x"] > l["x"] and re.fullmatch(r"[A-Z]{2}", v["n"])]
                uf_det = viz[0]["n"] if viz else ""
            break
    valor = ""
    for l in linhas:
        if "VALOR DECLARADO" in l["n"]:
            viz = [v for v in valores if abs(v["y0"] - l["y0"]) < 6 and re.search(r"\d", v["t"])]
            valor = viz[0]["t"] if viz else ""
    data_venda = achar("DATA DECLARADA DA VENDA")
    ender = achar("ENDERECO DE DOMICILIO OU RESIDENCIA", comp, varias=True)
    e = _endereco_atpv(ender) if ender else {}
    def data_iso(x):
        m = re.search(r"(\d{2})/(\d{2})/(\d{4})", _s(x))
        return f"{m.group(3)}-{m.group(2)}-{m.group(1)}" if m else ""
    ano_f, ano_m = _so_dig(achar("ANO FABRICACAO"))[:4], _so_dig(achar("ANO MODELO"))[:4]
    d = {
        "placa": re.sub(r"[^A-Z0-9]", "", achar("PLACA").upper()),
        "renavam": _so_dig(achar("CODIGO RENAVAM")),
        "ano_fabricacao": ano_f, "ano_modelo": ano_m,
        "marca_modelo": achar("MARCA / MODELO / VERSAO"), "chassi": achar("CHASSI"),
        "crv": {"numero": _so_dig(achar("NUMERO CRV")), "codigo_seguranca": _so_dig(achar("CODIGO DE SEGURANCA CRV")),
                "data_emissao": data_iso(achar("DATA EMISSAO DO CRV")), "uf_emissao": uf_det, "numero_via": ""},
        "numero_atpv": _so_dig(achar("NUMERO ATPVE")),
        "vendedor": {"nome": achar("NOME", vend), "doc": _so_dig(achar("CPF/CNPJ", vend)),
                     "municipio": achar("MUNICIPIO DE DOMICILIO OU RESIDENCIA", vend), "uf": achar("UF", vend)},
        "comprador": {"nome": achar("NOME", comp), "doc": _so_dig(achar("CPF/CNPJ", comp)),
                      "municipio": achar("MUNICIPIO DE DOMICILIO OU RESIDENCIA", comp), "uf": achar("UF", comp), **e},
        "valor": valor, "data_venda": data_iso(data_venda),
    }
    if not d["placa"] and not d["renavam"]:
        raise ValueError("Não consegui ler os dados desse PDF (pode ser foto/escaneado). Use o PDF original do ATPV-e.")
    return d


_MUNIC = {}


def ibge_do_municipio(nome, uf):
    """Código IBGE pelo nome da cidade (API de localidades do IBGE), com cache."""
    uf = _s(uf).upper()
    if not re.fullmatch(r"[A-Z]{2}", uf) or not nome:
        return None, None
    if uf not in _MUNIC:
        req = urllib.request.Request(f"https://servicodados.ibge.gov.br/api/v1/localidades/estados/{uf}/municipios",
                                     headers={"User-Agent": "atpv-sistema"})
        with urllib.request.urlopen(req, timeout=15) as r:
            _MUNIC[uf] = {_norm(m["nome"]): (m["id"], m["nome"]) for m in json.loads(r.read().decode("utf-8"))}
    hit = _MUNIC[uf].get(_norm(nome))
    return (hit[0], f"{hit[1]}/{uf}") if hit else (None, None)


_UF_COD = {11: "RO", 12: "AC", 13: "AM", 14: "RR", 15: "PA", 16: "AP", 17: "TO", 21: "MA", 22: "PI", 23: "CE", 24: "RN",
           25: "PB", 26: "PE", 27: "AL", 28: "SE", 29: "BA", 31: "MG", 32: "ES", 33: "RJ", 35: "SP", 41: "PR", 42: "SC",
           43: "RS", 50: "MS", 51: "MT", 52: "GO", 53: "DF"}
_NOME_IBGE = {5201108: "Anápolis/GO"}


def nome_do_ibge(cod):
    """'Anápolis/GO' pelo código IBGE do município (API de localidades do IBGE), com cache. Vazio se não achar."""
    try:
        cod = int(cod)
    except Exception:
        return ""
    if cod in _NOME_IBGE:
        return _NOME_IBGE[cod]
    uf = _UF_COD.get(cod // 100000, "")
    for v in _MUNIC.values():                       # já carregado por ibge_do_municipio
        for mid, nome in v.values():
            if mid == cod:
                _NOME_IBGE[cod] = f"{nome}/{uf}"
                return _NOME_IBGE[cod]
    try:
        req = urllib.request.Request(f"https://servicodados.ibge.gov.br/api/v1/localidades/municipios/{cod}",
                                     headers={"User-Agent": "atpv-sistema"})
        with urllib.request.urlopen(req, timeout=10) as r:
            j = json.loads(r.read().decode("utf-8"))
        nome = _s(j.get("nome")) if isinstance(j, dict) else ""
        if nome:
            _NOME_IBGE[cod] = f"{nome}/{uf}" if uf else nome
            return _NOME_IBGE[cod]
    except Exception:
        pass
    return ""


def montar_payload(b):
    """Valida o formulário e monta o JSON da Carven. Devolve (payload, erros)."""
    erros = []

    def pessoa(p, rot, endereco=False):
        doc = _so_dig(p.get("doc"))
        nome = re.sub(r"\s+", " ", _s(p.get("nome"))).upper()
        if len(doc) not in (11, 14):
            erros.append(f"CPF/CNPJ do {rot} inválido.")
        if len(nome) < 3:
            erros.append(f"Nome do {rot} obrigatório.")
        out = {"tipo_pessoa": "F" if len(doc) == 11 else "J", "nome": nome}
        out["cpf" if len(doc) == 11 else "cnpj"] = doc
        if endereco:
            e = p.get("endereco") or {}
            end = {"cep": _so_dig(e.get("cep")), "logradouro": _s(e.get("logradouro")).upper(),
                   "numero": _s(e.get("numero")).upper() or "S/N", "bairro": _s(e.get("bairro")).upper()}
            if _s(e.get("complemento")):
                end["complemento"] = _s(e.get("complemento")).upper()
            try:
                end["cidade"] = int(e.get("cidade_ibge"))
            except Exception:
                erros.append(f"Cidade do {rot} não identificada (confira o CEP).")
            if len(end["cep"]) != 8:
                erros.append(f"CEP do {rot} inválido.")
            if not end["logradouro"] or not end["bairro"]:
                erros.append(f"Endereço do {rot}: rua e bairro obrigatórios.")
            out["endereco"] = end
        return out

    vend = pessoa(b.get("vendedor") or {}, "vendedor")
    comp = pessoa(b.get("comprador") or {}, "comprador", endereco=True)
    v = b.get("venda") or {}
    data_v = _data_br(v.get("data"))
    if not data_v:
        erros.append("Data da venda obrigatória.")
    valor = _valor_brl(v.get("valor")) if not isinstance(v.get("valor"), (int, float)) else float(v.get("valor"))
    if not valor or valor <= 0:
        erros.append("Valor da venda obrigatório.")
    try:
        cid_venda = int(v.get("cidade_ibge"))
    except Exception:
        cid_venda = None
        erros.append("Cidade da venda não identificada.")
    ve = b.get("veiculo") or {}
    placa = re.sub(r"[^A-Z0-9]", "", _s(ve.get("placa")).upper())
    ren = _so_dig(ve.get("renavam"))
    if not PLACA_RE.match(placa):
        erros.append("Placa inválida.")
    if not (9 <= len(ren) <= 11):
        erros.append("Renavam inválido.")
    ano_atual = _agora().year
    try:
        af, am = int(ve.get("ano_fabricacao")), int(ve.get("ano_modelo"))
        if not (1900 <= af <= ano_atual and 1900 <= am <= ano_atual + 1):
            raise ValueError
    except Exception:
        af = am = 0
        erros.append("Ano de fabricação/modelo inválido.")
    crv = ve.get("crv") or {}
    crv_out = {"numero": _so_dig(crv.get("numero")), "codigo_seguranca": _so_dig(crv.get("codigo_seguranca")),
               "data_emissao": _data_br(crv.get("data_emissao")), "uf_emissao": _s(crv.get("uf_emissao")).upper()}
    try:
        crv_out["numero_via"] = int(crv.get("numero_via"))
    except Exception:
        erros.append("Número da via do CRV/ATPV obrigatório.")
    if not crv_out["numero"]:
        erros.append("Número do CRV/ATPV obrigatório.")
    if not crv_out["codigo_seguranca"]:
        erros.append("Código de segurança do CRV/ATPV obrigatório.")
    if not crv_out["data_emissao"]:
        erros.append("Data de emissão do CRV/ATPV obrigatória.")
    if not re.fullmatch(r"[A-Z]{2}", crv_out["uf_emissao"]):
        erros.append("UF de emissão do CRV/ATPV obrigatória.")
    payload = {
        "vendedor": vend,
        "comprador": comp,
        "venda": {"cidade": cid_venda, "data": data_v, "valor": round(valor or 0, 2)},
        "veiculo": {"placa": placa, "renavam": ren.zfill(11), "ano_fabricacao": af, "ano_modelo": am, "crv": crv_out},
    }
    return payload, erros


# ───────────────────────── rotas ─────────────────────────
def registrar(app, db, login_required):
    with db(commit=True) as cur:
        cur.execute(SCHEMA)
    try:
        import armazenamento as ARM
    except Exception:
        ARM = None

    def _sem_acesso():
        return session.get("perfil") == "empresa"

    def _atualiza(id_, **campos):
        sets = ", ".join(f"{k} = %s" for k in campos)
        with db(commit=True) as cur:
            cur.execute(f"UPDATE comunicados_venda SET {sets} WHERE id = %s", list(campos.values()) + [id_])

    def _linha(id_):
        with db() as cur:
            cur.execute("SELECT * FROM comunicados_venda WHERE id=%s", (id_,))
            return cur.fetchone()

    def _pdf_b64(txt):
        txt = _s(txt)
        txt = txt.split(",", 1)[1] if txt.startswith("data:") else txt
        try:
            pdf = base64.b64decode(txt) if txt else b""
        except Exception:
            return None
        return pdf if pdf.startswith(b"%PDF") and len(pdf) <= 8 * 1024 * 1024 else None

    def _guardar_atpv(id_, placa, pdf):
        chave = ""
        if ARM and ARM.r2_ativo():
            try:
                chave = ARM.chave_nova(f"ATPV_{placa}_{id_}.pdf", pasta="comunicado")
                ARM.r2_gravar(chave, pdf, "application/pdf")
            except Exception:
                chave = ""
        _atualiza(id_, atpv_r2=chave, atpv_b64="" if chave else base64.b64encode(pdf).decode())

    def _guardar_comprovante(r):
        """Baixa o comprovante final da Carven e guarda (R2 ou banco). Devolve os bytes ou None."""
        st, b = carven("GET", f"/api/comunicacao-venda/comprovante/{r['protocolo']}", binario=True, amb=_amb_da_linha(r))
        if st != 200 or not isinstance(b, (bytes, bytearray)):
            return None, b
        pdf = bytes(b)
        if r["status"] == "transmitido" and r["situacao_cod"] in (5, 8):  # guarda só o comprovante final
            chave = ""
            if ARM and ARM.r2_ativo():
                try:
                    chave = ARM.chave_nova(f"COMUNICADO_{r['placa']}_{r['id']}.pdf", pasta="comunicado")
                    ARM.r2_gravar(chave, pdf, "application/pdf")
                except Exception:
                    chave = ""
            _atualiza(r["id"], r2_chave=chave, comprovante_b64="" if chave else base64.b64encode(pdf).decode())
        return pdf, None

    def _publico(r):
        return {k: r[k] for k in ("id", "ambiente", "placa", "vendedor_nome", "comprador_nome", "valor", "data_venda",
                                  "protocolo", "situacao_cod", "situacao", "status", "erro", "custo", "usuario",
                                  "criado", "transmitido", "transmitido_por", "os_numero")} | {"tem_atpv": bool(r.get("atpv_r2") or r.get("atpv_b64"))}

    def _sincronizar(r):
        """Busca a situação na Carven e grava."""
        if not r["protocolo"]:
            return r
        st, j = carven("GET", f"/api/comunicacao-venda/{r['protocolo']}", amb=_amb_da_linha(r))
        if st == 200 and isinstance(j, dict):
            s = j.get("situacao") or (j.get("dados") or {}).get("situacao") or {}
            cod = int(s.get("codigo") or 0) if isinstance(s, dict) else 0
            nome = _s(s.get("nome")) if isinstance(s, dict) else ""
            ue = j.get("ultimo_erro") or {}
            erro = _s(ue.get("descricacao") or ue.get("descricao")) if isinstance(ue, dict) else ""
            campos = {"situacao_cod": cod, "situacao": nome or SITUACOES.get(cod, "")}
            if cod == 7 or (erro and cod in (1, 3, 4)):
                campos["erro"] = erro[:400]
            if cod == 6:
                campos["status"] = "cancelado"
            _atualiza(r["id"], **campos)
            return _linha(r["id"])
        return r

    @app.route("/api/comunicado/ambiente", methods=["GET"])
    @login_required
    def cv_ambiente():
        if _sem_acesso():
            return jsonify(ok=False, erro="sem acesso"), 403
        ok = all(_chaves())
        teste = all(_chaves("teste")) and session.get("perfil") == "admin"
        return jsonify(ok=True, ambiente=_ambiente(), configurado=ok, custo=CUSTO, teste_disponivel=teste)

    @app.route("/api/comunicado/testar-login", methods=["GET"])
    @login_required
    def cv_testar_login():
        """Só o admin: confere se as chaves da Carven entram (não cadastra nem transmite nada)."""
        if session.get("perfil") != "admin":
            return jsonify(ok=False, erro="só admin"), 403
        amb = "teste" if request.args.get("teste") == "1" else None
        nome = "teste" if amb else _ambiente()
        try:
            _login(forcar=True, amb=amb)
            return jsonify(ok=True, ambiente=nome, msg="Login na Carven OK")
        except Exception as e:
            return jsonify(ok=False, ambiente=nome, erro=str(e)[:300])

    @app.route("/api/comunicado/cidade/<cep>", methods=["GET"])
    @login_required
    def cv_cidade(cep):
        try:
            ibge, nome, j = ibge_do_cep(cep)
        except Exception:
            ibge, nome, j = None, None, None
        if not ibge:
            return jsonify(ok=False, erro="CEP não encontrado")
        return jsonify(ok=True, ibge=ibge, cidade=nome, logradouro=j.get("logradouro", ""), bairro=j.get("bairro", ""))

    @app.route("/api/comunicado/municipio", methods=["GET"])
    @login_required
    def cv_municipio():
        """Cidade digitada à mão ('Anápolis/GO', 'Anapolis - GO', 'Anápolis GO'; sem UF = GO) -> código IBGE."""
        q = re.sub(r"\s+", " ", _s(request.args.get("q"))).strip()
        m = re.match(r"^(.*?)[\s/\-,]+([A-Za-z]{2})$", q)
        nome, uf = (m.group(1), m.group(2).upper()) if m else (q, "GO")
        try:
            ib, nm = ibge_do_municipio(nome, uf)
        except Exception:
            ib, nm = None, None
        if not ib and m:                      # "Santa Rita do Araguaia" não tem UF no fim: tenta GO com o texto todo
            try:
                ib, nm = ibge_do_municipio(q, "GO")
            except Exception:
                ib, nm = None, None
        if not ib:
            return jsonify(ok=False, erro=f"cidade não encontrada: {q} (escreva Cidade/UF, ex.: Anápolis/GO)")
        return jsonify(ok=True, ibge=ib, cidade=nm)

    @app.route("/api/comunicado/ler-atpv", methods=["POST"])
    @login_required
    def cv_ler_atpv():
        if _sem_acesso():
            return jsonify(ok=False, erro="sem acesso"), 403
        b64 = _s((request.get_json(silent=True) or {}).get("pdf_b64"))
        b64 = b64.split(",", 1)[1] if b64.startswith("data:") else b64
        try:
            pdf = base64.b64decode(b64)
        except Exception:
            return jsonify(ok=False, erro="Arquivo inválido."), 400
        if not pdf.startswith(b"%PDF"):
            return jsonify(ok=False, erro="Mande o PDF do ATPV-e (não foto)."), 400
        if len(pdf) > 8 * 1024 * 1024:
            return jsonify(ok=False, erro="Arquivo grande demais."), 400
        try:
            d = ler_atpv(pdf)
        except ValueError as e:
            return jsonify(ok=False, erro=str(e)), 200
        except Exception as e:
            return jsonify(ok=False, erro=f"Não consegui ler o PDF: {str(e)[:120]}"), 200
        # cidade da venda = município do vendedor (no ATPV-e o campo LOCAL costuma vir em branco)
        try:
            ib, nm = ibge_do_municipio(d["vendedor"].get("municipio"), d["vendedor"].get("uf"))
        except Exception:
            ib, nm = None, None
        d["venda_cidade"] = {"ibge": ib, "nome": nm}
        try:   # reserva para quando o CEP do comprador não existir no ViaCEP (CEP geral de cidade pequena)
            ib, nm = ibge_do_municipio(d["comprador"].get("municipio"), d["comprador"].get("uf"))
        except Exception:
            ib, nm = None, None
        d["comprador_cidade"] = {"ibge": ib, "nome": nm}
        return jsonify(ok=True, dados=d)

    @app.route("/api/comunicado/preencher", methods=["GET"])
    @login_required
    def cv_preencher():
        if _sem_acesso():
            return jsonify(ok=False, erro="sem acesso"), 403
        placa = re.sub(r"[^A-Z0-9]", "", _s(request.args.get("placa")).upper())
        if not PLACA_RE.match(placa):
            return jsonify(ok=False, erro="placa inválida"), 400
        out = {"placa": placa}
        with db() as cur:
            try:
                cur.execute("SELECT * FROM veiculos WHERE replace(upper(placa),'-','') = %s LIMIT 1", (placa,))
                v = cur.fetchone()
            except Exception:
                v = None
            if v:
                v = dict(v)
                out["renavam"] = _s(v.get("renavam"))
                out["ano_fabricacao"] = _s(v.get("ano_fab"))
                out["ano_modelo"] = _s(v.get("ano_mod"))
                anos = re.findall(r"\d{4}", _s(v.get("ano")))
                if anos and not out["ano_fabricacao"]:
                    out["ano_fabricacao"] = anos[0]
                    out["ano_modelo"] = anos[-1]
            cur.execute("""SELECT snap FROM atendimentos WHERE replace(upper(placa),'-','') = %s
                           ORDER BY id DESC LIMIT 1""", (placa,))
            a = cur.fetchone()
        s = (a or {}).get("snap") or {}
        if isinstance(s, str):
            try:
                s = json.loads(s)
            except Exception:
                s = {}
        if s:
            out["vendedor"] = {"nome": s.get("v_nome", ""), "doc": s.get("v_cpf", "")}
            out["comprador"] = {"nome": s.get("c_nome", ""), "doc": s.get("c_cpf", ""), "cep": s.get("c_cep", ""),
                                "logradouro": s.get("c_end", ""), "bairro": s.get("c_bairro", ""), "cidade": s.get("c_cidade", "")}
            out["valor"] = s.get("c_valor", "")
            anos = re.findall(r"\d{4}", _s(s.get("ve_ano")))
            if anos and not out.get("ano_fabricacao"):
                out["ano_fabricacao"] = anos[0]
                out["ano_modelo"] = anos[-1]
            out["do_atpv"] = True
        return jsonify(ok=True, dados=out)

    @app.route("/api/comunicado", methods=["POST"])
    @login_required
    def cv_registrar():
        if _sem_acesso():
            return jsonify(ok=False, erro="sem acesso"), 403
        b = request.get_json(silent=True) or {}
        payload, erros = montar_payload(b)
        if erros:
            return jsonify(ok=False, erro=" ".join(erros)), 400
        placa = payload["veiculo"]["placa"]
        amb = None
        if b.get("teste"):
            if session.get("perfil") != "admin":
                return jsonify(ok=False, erro="Modo teste é só do admin."), 403
            amb = "teste"
        with db(commit=True) as cur:
            cur.execute("""INSERT INTO comunicados_venda (ambiente, placa, vendedor_nome, comprador_nome, valor, data_venda,
                           payload, status, usuario, criado) VALUES (%s,%s,%s,%s,%s,%s,%s,'registrando',%s,%s) RETURNING id""",
                        ("teste" if amb else _ambiente(), placa, payload["vendedor"]["nome"], payload["comprador"]["nome"],
                         _brl(payload['venda']['valor']), payload["venda"]["data"],
                         json.dumps(payload, ensure_ascii=False), session.get("user_nome", ""),
                         _agora().strftime("%Y-%m-%d %H:%M:%S")))
            id_ = cur.fetchone()["id"]
            ex = b.get("extra") if isinstance(b.get("extra"), dict) else {}
            ex = {k: _s(ex.get(k))[:80] for k in ("marca_modelo", "chassi") if ex.get(k)}
            if ex:
                cur.execute("UPDATE comunicados_venda SET extra=%s WHERE id=%s", (json.dumps(ex, ensure_ascii=False), id_))
        if b.get("atpv_b64"):
            pdf_atpv = _pdf_b64(b.get("atpv_b64"))
            if pdf_atpv:
                try:
                    _guardar_atpv(id_, placa, pdf_atpv)
                except Exception as e:
                    print("comunicado: não guardou o ATPV", e)
        try:
            st, j = carven("POST", "/api/comunicacao-venda/inserir", payload, amb=amb)
        except CarvenErro as e:
            _atualiza(id_, status="erro", erro=str(e)[:400])
            return jsonify(ok=False, id=id_, erro=str(e)), 200
        except Exception as e:
            _atualiza(id_, status="erro", erro=f"Carven não respondeu: {str(e)[:150]}")
            return jsonify(ok=False, id=id_, erro="A Carven não respondeu. Tente de novo em instantes."), 200
        prot = _s(j.get("protocolo")) if isinstance(j, dict) else ""
        if st != 200 or not prot:
            m = _msg(j)
            if "API012" in m:
                with db() as cur:
                    cur.execute("""SELECT id, protocolo FROM comunicados_venda WHERE placa=%s AND status='registrado'
                                   AND protocolo <> '' AND id <> %s ORDER BY id DESC LIMIT 1""", (placa, id_))
                    ja = cur.fetchone()
                if ja:
                    m = (f"Já existe o protocolo {ja['protocolo']} desta placa registrado e não transmitido. "
                         f"Não registre de novo: na lista, clique em \"corrigir dados\" nele, ajuste e transmita. [{m}]")
                    _atualiza(id_, status="erro", erro=m[:500])
                    return jsonify(ok=False, id=id_, erro=m, corrigir_id=ja["id"]), 200
            _atualiza(id_, status="erro", erro=m)
            return jsonify(ok=False, id=id_, erro=m), 200
        alerta = _s(j.get("status")).lower() == "alerta"
        _atualiza(id_, protocolo=prot, status="registrado", situacao_cod=3 if alerta else 1,
                  situacao="Bloqueada (limite do comprador)" if alerta else "Cadastrada",
                  erro=_msg(j) if alerta else "")
        return jsonify(ok=True, id=id_, protocolo=prot, alerta=_msg(j) if alerta else "")

    @app.route("/api/comunicado/<int:id_>/alterar", methods=["POST"])
    @login_required
    def cv_alterar(id_):
        """Corrige os dados de um comunicado registrado e ainda não transmitido (PUT na Carven, mesmo protocolo).
        Usado quando a transmissão volta com erro (ex.: 'Data de emissão do CRV divergente da BIN') e a Carven
        pede para alterar algum campo antes de enviar de novo (API013). Diego, 09/12/2026 (NWF9012)."""
        if _sem_acesso():
            return jsonify(ok=False, erro="sem acesso"), 403
        r = _linha(id_)
        if not r or not r["protocolo"]:
            return jsonify(ok=False, erro="Comunicado não registrado."), 404
        if r["status"] != "registrado":
            return jsonify(ok=False, erro="Só dá para corrigir comunicado registrado e ainda não transmitido."), 400
        b = request.get_json(silent=True) or {}
        payload, erros = montar_payload(b)
        if erros:
            return jsonify(ok=False, erro=" ".join(erros)), 400
        if payload["veiculo"]["placa"] != r["placa"]:
            return jsonify(ok=False, erro=f"A placa não pode mudar na correção (protocolo da {r['placa']})."), 400
        try:
            st, j = carven("PUT", f"/api/comunicacao-venda/{r['protocolo']}", payload, amb=_amb_da_linha(r))
        except CarvenErro as e:
            return jsonify(ok=False, erro=str(e)[:400]), 200
        except Exception as e:
            return jsonify(ok=False, erro=f"A Carven não respondeu: {str(e)[:150]}"), 200
        if st != 200 or (isinstance(j, dict) and _s(j.get("status")).lower() == "erro"):
            return jsonify(ok=False, erro=_msg(j)), 200
        _atualiza(id_, payload=json.dumps(payload, ensure_ascii=False), vendedor_nome=payload["vendedor"]["nome"],
                  comprador_nome=payload["comprador"]["nome"], valor=_brl(payload["venda"]["valor"]),
                  data_venda=payload["venda"]["data"], erro="")
        ex = b.get("extra") if isinstance(b.get("extra"), dict) else {}
        ex = {k: _s(ex.get(k))[:80] for k in ("marca_modelo", "chassi") if ex.get(k)}
        if ex:
            _atualiza(id_, extra=json.dumps(ex, ensure_ascii=False))
        if b.get("atpv_b64") and not r.get("atpv_b64") and not r.get("atpv_r2"):
            pdf_atpv = _pdf_b64(b.get("atpv_b64"))
            if pdf_atpv:
                try:
                    _guardar_atpv(id_, r["placa"], pdf_atpv)
                except Exception as e:
                    print("comunicado: não guardou o ATPV", e)
        return jsonify(ok=True, id=id_, protocolo=r["protocolo"], msg=_msg(j) if isinstance(j, dict) else "")

    @app.route("/api/comunicado/<int:id_>/transmitir", methods=["POST"])
    @login_required
    def cv_transmitir(id_):
        if _sem_acesso():
            return jsonify(ok=False, erro="sem acesso"), 403
        r = _linha(id_)
        if not r or not r["protocolo"]:
            return jsonify(ok=False, erro="Comunicado não registrado."), 404
        if r["status"] in ("transmitido", "cancelado"):
            return jsonify(ok=True, ja=True, **_publico(r))
        try:
            st, j = carven("POST", f"/api/comunicacao-venda/transmitir/enviar/{r['protocolo']}", amb=_amb_da_linha(r))
        except Exception as e:
            return jsonify(ok=False, erro=f"A Carven não respondeu: {str(e)[:150]}"), 200
        if st != 200:
            m = _msg(j)
            try:
                r2 = _sincronizar(_linha(id_))          # traz o motivo real do Detran (ultimo_erro)
                if r2["erro"] and r2["erro"] not in m:
                    m = f"{r2['erro']} — corrija os dados (corrigir dados) e transmita de novo. [{m}]"
            except Exception:
                pass
            _atualiza(id_, erro=m[:500])
            return jsonify(ok=False, erro=m, corrigir=True), 200
        custo = "teste (não cobra)" if _nao_cobra(r["ambiente"]) else _brl(CUSTO)
        _atualiza(id_, status="transmitido", erro="", custo=custo, transmitido=_agora().strftime("%Y-%m-%d %H:%M:%S"),
                  transmitido_por=session.get("user_nome", ""))
        try:
            r = _sincronizar(_linha(id_))
        except Exception:
            r = _linha(id_)
        try:
            if not (r["r2_chave"] or r["comprovante_b64"]):
                _guardar_comprovante(r)
        except Exception as e:
            print("comunicado: comprovante fica para depois", e)
        return jsonify(ok=True, **_publico(r))

    @app.route("/api/comunicado/<int:id_>/atpv", methods=["POST"])
    @login_required
    def cv_anexar_atpv(id_):
        if _sem_acesso():
            return jsonify(ok=False, erro="sem acesso"), 403
        r = _linha(id_)
        if not r:
            return jsonify(ok=False, erro="não encontrado"), 404
        pdf = _pdf_b64((request.get_json(silent=True) or {}).get("pdf_b64"))
        if not pdf:
            return jsonify(ok=False, erro="Mande o PDF do ATPV-e."), 400
        try:   # confere se o ATPV é da mesma placa
            pl = re.sub(r"[^A-Z0-9]", "", (ler_atpv(pdf).get("placa") or "").upper())
            if pl and pl != r["placa"]:
                return jsonify(ok=False, erro=f"Esse ATPV-e é da placa {pl}, e o comunicado é da {r['placa']}."), 400
        except Exception:
            pass
        _guardar_atpv(id_, r["placa"], pdf)
        return jsonify(ok=True)

    @app.route("/comunicado/<int:id_>/atpv.pdf", methods=["GET"])
    @login_required
    def cv_atpv_pdf(id_):
        if _sem_acesso():
            return Response("Sem acesso.", 403, mimetype="text/plain")
        r = _linha(id_)
        pdf = None
        if r and r["atpv_r2"] and ARM:
            try:
                pdf = ARM.r2_ler(r["atpv_r2"])
            except Exception:
                pdf = None
        if not pdf and r and r["atpv_b64"]:
            pdf = base64.b64decode(r["atpv_b64"])
        if not pdf:
            return Response("ATPV-e não guardado neste comunicado.", 404, mimetype="text/plain; charset=utf-8")
        return Response(pdf, mimetype="application/pdf",
                        headers={"Content-Disposition": f'inline; filename="ATPV-e_{r["placa"]}.pdf"'})

    @app.route("/api/comunicado/<int:id_>/os-existentes", methods=["GET"])
    @login_required
    def cv_os_existentes(id_):
        if _sem_acesso():
            return jsonify(ok=False, erro="sem acesso"), 403
        r = _linha(id_)
        fn = app.config.get("OS_DA_PLACA")
        if not r or not fn:
            return jsonify(ok=True, lista=[])
        with db() as cur:
            return jsonify(ok=True, lista=fn(cur, r["placa"]))

    @app.route("/api/comunicado/<int:id_>/gerar-os", methods=["POST"])
    @login_required
    def cv_gerar_os(id_):
        if _sem_acesso():
            return jsonify(ok=False, erro="sem acesso"), 403
        r = _linha(id_)
        if not r or r["status"] != "transmitido":
            return jsonify(ok=False, erro="Só dá para gerar a OS de um comunicado transmitido."), 400
        if r["ambiente"] == "teste":
            return jsonify(ok=False, erro="Comunicado de TESTE não gera OS."), 400
        if r["os_numero"]:
            return jsonify(ok=True, numero=r["os_numero"], ja=True)
        fn = app.config.get("OS_DE_COMUNICADO")
        if not fn:
            return jsonify(ok=False, erro="Módulo de OS indisponível."), 500
        b = request.get_json(silent=True) or {}
        quem = "comprador" if b.get("cliente") == "comprador" else "vendedor"
        try:
            pl = json.loads(r["payload"] or "{}")
        except Exception:
            pl = {}
        try:
            ex = json.loads(r["extra"] or "{}")
        except Exception:
            ex = {}
        pe = pl.get(quem) or {}
        valor = _valor_brl(b.get("valor")) if _s(b.get("valor")) else 0
        os_exist = _so_dig(b.get("os_numero"))
        try:
            with db(commit=True) as cur:
                cur.execute("SELECT os_numero FROM comunicados_venda WHERE id=%s FOR UPDATE", (id_,))
                ja = cur.fetchone()
                if ja and ja["os_numero"]:
                    return jsonify(ok=True, numero=ja["os_numero"], ja=True)
                if os_exist:
                    inc = app.config.get("OS_INCLUIR_COMUNICADO")
                    if not inc:
                        return jsonify(ok=False, erro="Módulo de OS indisponível."), 500
                    numero = inc(cur, int(os_exist), {"valor": f"{(valor or 0):.2f}", "protocolo": r["protocolo"]})
                    cur.execute("UPDATE comunicados_venda SET os_numero=%s WHERE id=%s", (numero, id_))
                    return jsonify(ok=True, numero=numero, incluido=True)
                numero = fn(cur, {"placa": r["placa"], "cliente": {"nome": pe.get("nome"), "doc": pe.get("cpf") or pe.get("cnpj")},
                                  "valor": f"{(valor or 0):.2f}", "protocolo": r["protocolo"],
                                  "marca_modelo": ex.get("marca_modelo"), "chassi": ex.get("chassi"),
                                  "renavam": (pl.get("veiculo") or {}).get("renavam"),
                                  "ano_fab": (pl.get("veiculo") or {}).get("ano_fabricacao"),
                                  "ano_mod": (pl.get("veiculo") or {}).get("ano_modelo")})
                cur.execute("UPDATE comunicados_venda SET os_numero=%s WHERE id=%s", (numero, id_))
        except ValueError as e:
            return jsonify(ok=False, erro=str(e)), 400
        return jsonify(ok=True, numero=numero)

    @app.route("/api/comunicado/<int:id_>", methods=["GET"])
    @login_required
    def cv_status(id_):
        if _sem_acesso():
            return jsonify(ok=False, erro="sem acesso"), 403
        r = _linha(id_)
        if not r:
            return jsonify(ok=False, erro="não encontrado"), 404
        if r["protocolo"] and request.args.get("atualizar") != "0":
            try:
                r = _sincronizar(r)
            except Exception as e:
                print("comunicado: não atualizou a situação", e)
        d = _publico(r)
        try:
            d["dados"] = json.loads(r["payload"] or "{}")
        except Exception:
            d["dados"] = {}
        try:      # nome das cidades (o payload só tem o código IBGE) - para a tela de correção/conferência
            cc = ((d["dados"].get("comprador") or {}).get("endereco") or {}).get("cidade")
            cv = (d["dados"].get("venda") or {}).get("cidade")
            d["cidades"] = {"comprador": nome_do_ibge(cc), "venda": nome_do_ibge(cv) if cv != cc else nome_do_ibge(cc)}
        except Exception:
            d["cidades"] = {}
        return jsonify(ok=True, **d)

    @app.route("/api/comunicado/<int:id_>/motivos", methods=["GET"])
    @login_required
    def cv_motivos(id_):
        if _sem_acesso():
            return jsonify(ok=False, erro="sem acesso"), 403
        r = _linha(id_)
        if not r or not r["protocolo"]:
            return jsonify(ok=False, erro="não encontrado"), 404
        st, j = carven("GET", f"/api/comunicacao-venda/motivos-cancelamento/{r['protocolo']}", amb=_amb_da_linha(r))
        if st != 200:
            return jsonify(ok=False, erro=_msg(j)), 200
        return jsonify(ok=True, motivos=j.get("motivos") or [])

    @app.route("/api/comunicado/<int:id_>/cancelar", methods=["POST"])
    @login_required
    def cv_cancelar(id_):
        if _sem_acesso():
            return jsonify(ok=False, erro="sem acesso"), 403
        r = _linha(id_)
        if not r or not r["protocolo"]:
            return jsonify(ok=False, erro="não encontrado"), 404
        mot = _s((request.get_json(silent=True) or {}).get("id_motivo"))
        if not mot:
            return jsonify(ok=False, erro="Escolha o motivo do cancelamento."), 400
        st, j = carven("POST", f"/api/comunicacao-venda/transmitir/cancelar/{r['protocolo']}",
                       {"id_motivo_cancelamento": mot}, amb=_amb_da_linha(r))
        if st != 200:
            return jsonify(ok=False, erro=_msg(j)), 200
        _atualiza(id_, status="cancelado", situacao_cod=6, situacao="Cancelada")
        try:
            r = _sincronizar(_linha(id_))
        except Exception:
            r = _linha(id_)
        return jsonify(ok=True, **_publico(r))

    @app.route("/api/comunicado", methods=["GET"])
    @login_required
    def cv_lista():
        if _sem_acesso():
            return jsonify(ok=False, erro="sem acesso"), 403
        dia = _s(request.args.get("dia"))[:10]
        mes = _s(request.args.get("mes"))[:7]
        placa = re.sub(r"[^A-Z0-9]", "", _s(request.args.get("placa")).upper())
        admin = session.get("perfil") == "admin"
        func = _s(request.args.get("usuario")) if admin else ""
        cond, par = ["1=1"], []
        if func:
            cond.append("usuario = %s"); par.append(func)
        if not (dia or mes or placa or func):
            dia = _agora().strftime("%Y-%m-%d")
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", dia):
            cond.append("criado LIKE %s"); par.append(dia + "%")
        if re.fullmatch(r"\d{4}-\d{2}", mes):
            cond.append("criado LIKE %s"); par.append(mes + "%")
        if placa:
            cond.append("placa LIKE %s"); par.append("%" + placa + "%")
        with db() as cur:
            cur.execute(f"""SELECT id, ambiente, placa, vendedor_nome, comprador_nome, valor, data_venda, protocolo,
                            situacao_cod, situacao, status, erro, custo, usuario, criado, transmitido, transmitido_por, os_numero,
                            (COALESCE(atpv_r2,'') <> '' OR COALESCE(atpv_b64,'') <> '') AS tem_atpv
                            FROM comunicados_venda WHERE {' AND '.join(cond)} ORDER BY id DESC LIMIT 500""", par)
            itens = [dict(r) for r in cur.fetchall()]
        conta = lambda i: bool(i["transmitido"]) and i["ambiente"] == "producao"   # cancelado depois de transmitir também foi cobrado
        total = sum(_valor_brl(i["custo"]) or 0 for i in itens if conta(i))
        if not admin:
            for i in itens:
                i.pop("transmitido_por", None)
        return jsonify(ok=True, itens=_so_admin(itens, admin, None), total_custo=round(total, 2), admin=admin,
                       por_usuario=_por_usuario(itens, conta) if admin else None)

    @app.route("/comunicado/<int:id_>/comprovante.pdf", methods=["GET"])
    @login_required
    def cv_comprovante(id_):
        if _sem_acesso():
            return Response("Sem acesso.", 403, mimetype="text/plain")
        r = _linha(id_)
        if not r or not r["protocolo"]:
            return Response("Comunicado não encontrado.", 404, mimetype="text/plain")
        pdf = None
        if r["r2_chave"] and ARM:
            try:
                pdf = ARM.r2_ler(r["r2_chave"])
            except Exception:
                pdf = None
        if not pdf and r["comprovante_b64"]:
            pdf = base64.b64decode(r["comprovante_b64"])
        if not pdf:
            try:
                pdf, erro = _guardar_comprovante(r)
            except Exception as e:
                return Response(f"A Carven não respondeu: {str(e)[:150]}", 502, mimetype="text/plain")
            if not pdf:
                return Response("Comprovante ainda não disponível: " + _msg(erro), 409, mimetype="text/plain; charset=utf-8")
        return Response(pdf, mimetype="application/pdf",
                        headers={"Content-Disposition": f'inline; filename="comunicado_venda_{r["placa"]}.pdf"'})
