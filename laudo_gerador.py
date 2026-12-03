"""
laudo_gerador.py (cópia de gerar_relatorio_leilao.py usada pelo sistema)
gerar_relatorio_leilao.py - Relatório de Leilão Completo (Diego Despachante)

Uso:
  python gerar_relatorio_leilao.py leilao.json saida.pdf [foto1.jpg ...] [--situacao situacao.json]
  situacao.json = BIN + débitos (proprietário, restrições, indicadores, monta, débitos)

Entrada: JSON da consulta "Leilão e Remarketing" da API Full (e, opcionalmente,
as fotos da consulta "Foto Leilão"). Saída: PDF A4 pronto para o cliente.
"""
import base64
import html
import json
import mimetypes
import sys
from datetime import datetime, timedelta, timezone

try:
    from zoneinfo import ZoneInfo
    TZ = ZoneInfo("America/Sao_Paulo")
except Exception:  # sem base de fusos: Brasília = UTC-3
    TZ = timezone(timedelta(hours=-3))
from pathlib import Path

AQUI = Path(__file__).parent
LOGO = AQUI / "logo.jpeg"

ESCRITORIO = {
    "nome": "Diego Despachante",
    "razao": "Caetano Despachante Ltda",
    "cnpj": "08.965.960/0001-06",
    "endereco": "Av. Brasil, 464, Vila Jussara, Anápolis-GO",
    "whatsapp": "(62) 99110-1506",
    "site": "despachantediego.com.br",
}

NI = {"", None, "NAO INFORMADO", "NÃO INFORMADO", "N/I", "N/C", "NC", "00000000000", "00", "01/01/0001"}

CHECKLIST_NOMES = [
    ("frente", "Frente"), ("traseira", "Traseira"), ("teto", "Teto"),
    ("lateralEsquerda", "Lateral esquerda"), ("lateralDireita", "Lateral direita"),
    ("interior", "Interior"), ("rodas", "Rodas"), ("airBag", "Airbag"),
    ("queimado", "Queimado"),
]


def v(x, vazio="Não informado"):
    """Valor pronto para exibir (escapado)."""
    if x is None or str(x).strip().upper() in NI:
        return f'<span class="ni">{vazio}</span>'
    return html.escape(str(x).strip())


def data_uri(caminho):
    if str(caminho).startswith(("http://", "https://", "data:")):
        return html.escape(str(caminho))
    p = Path(caminho)
    mime = mimetypes.guess_type(p.name)[0] or "image/jpeg"
    return f"data:{mime};base64,{base64.b64encode(p.read_bytes()).decode()}"


def nivel_score(score, letra):
    """Score do leilão: quanto MAIOR o número / pior a letra, maior o impacto."""
    try:
        n = int(str(score).strip())
    except ValueError:
        n = None
    letra = (letra or "").strip().upper()
    if n is None and not letra:
        return "neutro", "Sem classificação"
    if (n is not None and n >= 4) or letra in ("D", "E"):
        return "alto", "Impacto alto"
    if (n is not None and n == 3) or letra == "C":
        return "medio", "Impacto moderado"
    return "baixo", "Impacto baixo"


def barra(rotulo, valor, sufixo="%", invertido=False):
    try:
        n = max(0, min(100, float(str(valor).replace(",", "."))))
    except ValueError:
        return f'<div class="metric"><div class="m-rot">{rotulo}</div><div class="m-val ni">Não informado</div></div>'
    cor = "ok" if n >= 75 else ("aviso" if n >= 40 else "ruim")
    return f'''<div class="metric">
      <div class="m-rot">{rotulo}</div>
      <div class="m-val">{n:g}{sufixo}</div>
      <div class="bar"><div class="fill {cor}" style="width:{n}%"></div></div>
    </div>'''


ORIGENS = [
    (("SEGURO", "SEGURADORA", "SEGUROS", "PORTO", "HDI", "TOKIO", "MAPFRE", "ALLIANZ", "LIBERTY", "AZUL", "SURA", "BRADESCO AUTO", "YELUM"),
     "SINISTRO (SEGURADORA)", "Veículo indenizado pela seguradora: colisão, enchente/alagamento, incêndio ou roubo/furto recuperado."),
    (("BANCO", "FINANC", "CREDITO", "CRÉDITO", "AYMORE", "AYMORÉ", "SANTANDER", "BV ", "ITAU", "ITAÚ", "BRADESCO", "SAFRA", "PAN ", "OMNI", "CONSORCIO", "CONSÓRCIO", "LEASING"),
     "RETOMADA DE FINANCIAMENTO", "Veículo retomado por banco/financeira/consórcio por falta de pagamento."),
    (("DETRAN", "PATIO", "PÁTIO", "PREFEITURA", "POLICIA", "POLÍCIA", "RECEITA", "JUSTICA", "JUSTIÇA", "TRIBUNAL", "DER", "PRF"),
     "APREENSÃO / PÁTIO / ÓRGÃO PÚBLICO", "Veículo leiloado por órgão público (pátio, apreensão ou decisão judicial)."),
    (("LOCADORA", "LOCALIZA", "MOVIDA", "UNIDAS", "LOCAÇÃO", "LOCACAO", "RENT"),
     "RENOVAÇÃO DE FROTA", "Veículo de frota de locadora/empresa vendido em leilão."),
]


def origem_leilao(comitente):
    c = f" {str(comitente or '').upper()} "
    for chaves, nome, expl in ORIGENS:
        if any(k in c for k in chaves):
            return nome, expl
    return "NÃO IDENTIFICADA", "O comitente informado não permite identificar a origem."


def brl(n):
    try:
        return "R$ " + f"{float(n):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    except (TypeError, ValueError):
        return "Não informado"


def sim_nao(valor):
    if valor is None:
        return '<span class="ind ind-ni">Não informado</span>'
    return '<span class="ind ind-sim">SIM</span>' if valor else '<span class="ind ind-nao">NÃO</span>'


def montar_html(dados, fotos, sit=None):
    sit = sit or {}
    ind = dict(sit.get("indicadores") or {})
    if sit.get("gravame"):
        ind["alienacaoFiduciaria"] = bool(sit["gravame"].get("temGravame"))
    if sit.get("rouboFurto"):
        ind["rouboFurto"] = bool(sit["rouboFurto"].get("existeOcorrencia"))
    resp = dados.get("dados", {}).get("resposta", {})
    ret = dados.get("dados", {}).get("retorno", {})
    L = ret.get("leilao", {}) or {}
    R = ret.get("remarketing", {}) or {}
    registros = L.get("registrosLeilao") or []
    tem_leilao = bool(L.get("existeRegistro")) or bool(registros)
    tem_remk = bool(R.get("existeRegistro"))
    placa = (L.get("placa") or resp.get("parametro") or "").upper()
    nivel, nivel_txt = nivel_score(L.get("score"), L.get("scorePontuacao"))
    emitido = datetime.now(TZ).strftime("%d/%m/%Y %H:%M")
    logo = f'<img class="logo" src="{data_uri(LOGO)}">' if LOGO.exists() else ""

    if tem_leilao:
        selo = f'''<div class="selo alerta">
          <div class="selo-ic">!</div>
          <div><div class="selo-t">CONSTA REGISTRO DE LEILÃO</div>
          <div class="selo-s">{len(registros) or 1} passagem(ns) encontrada(s) em base de leiloeiros</div></div></div>'''
    else:
        selo = '''<div class="selo limpo">
          <div class="selo-ic">✓</div>
          <div><div class="selo-t">NADA CONSTA EM LEILÃO</div>
          <div class="selo-s">Nenhum registro encontrado nas bases consultadas</div></div></div>'''

    data_consulta = resp.get("dataConsulta") or emitido
    limitacao_html = f'''<div class="limite-box"><div class="lb-t">LIMITAÇÃO DA CONSULTA</div>
      Este relatório reflete <b>exclusivamente</b> as informações existentes nas bases consultadas em <b>{html.escape(data_consulta)}</b>
      (emitido em {emitido}). As bases de leilão e de sinistro são privadas, alimentadas por leiloeiros, comitentes e seguradoras, e podem
      receber registros <b>com atraso</b> ou ser atualizadas depois desta data. Por isso, o resultado <b>"NADA CONSTA" não garante</b> que o
      veículo nunca tenha passado por leilão, sinistro ou restrição, e informações incluídas nas bases <b>após a data da consulta</b> não
      alteram o resultado deste relatório. O emissor apenas repassa os dados das bases consultadas, sem responsabilidade pelo conteúdo delas
      nem por fatos registrados posteriormente, e não recomenda nem desaconselha a compra ou a venda do veículo: essa decisão e a
      responsabilidade pelo negócio são exclusivamente do comprador e do vendedor. Para uma nova verificação, é necessária uma nova consulta.</div>'''

    veiculo = [
        ("Placa", placa), ("Chassi", L.get("chassi")), ("Renavam", sit.get("renavam") or L.get("renavam")),
        ("Marca/Modelo", L.get("modelo")), ("Ano fab./modelo", f'{L.get("anoFabricacao","")}/{L.get("anoModelo","")}'.strip("/")),
        ("Cor", L.get("cor")), ("Combustível", L.get("combustivel")),
        ("Segmento", " · ".join(x for x in [L.get("segmento"), L.get("subSegmento")] if x)),
        ("Situação do chassi", L.get("situacaoChassi")), ("Motor", L.get("motor")),
        ("Câmbio", L.get("numeroCaixaCambio")), ("Carroceria", L.get("numeroCarroceria")),
    ]
    grade_veic = "".join(f'<div class="cel"><div class="rot">{r}</div><div class="val">{v(x)}</div></div>' for r, x in veiculo)

    linhas_leilao = ""
    for i, reg in enumerate(registros, 1):
        linhas_leilao += f'''<div class="reg">
          <div class="reg-top"><span class="reg-n">Leilão {i}</span>
            <span class="reg-data">{v(reg.get("dataLeilao"))}</span></div>
          <div class="reg-grid">
            <div><div class="rot">Comitente (quem vendeu)</div><div class="val forte">{v(reg.get("comitente"))}</div></div>
            <div><div class="rot">Leiloeiro</div><div class="val">{v(reg.get("leiloeiro"))}</div></div>
            <div><div class="rot">Lote</div><div class="val">{v(reg.get("lote"))}</div></div>
            <div><div class="rot">Condição do veículo</div><div class="val">{v(reg.get("condicoesVeiculo"))}</div></div>
            <div><div class="rot">Motor</div><div class="val">{v(reg.get("condicoesMotor"))}</div></div>
            <div><div class="rot">Câmbio</div><div class="val">{v(reg.get("condicoesCambio"))}</div></div>
            <div><div class="rot">Mecânica</div><div class="val">{v(reg.get("condicoesMecanica"))}</div></div>
            <div><div class="rot">Situação do chassi no leilão</div><div class="val">{v(reg.get("situacaoChassi"))}</div></div>
          </div>
          <div class="obs"><b>Observação:</b> {v(reg.get("observacao"), "Sem observação")}</div>
        </div>'''
    if not linhas_leilao:
        linhas_leilao = '<div class="vazio">Nenhuma passagem por leilão encontrada.</div>'

    ck = L.get("checkList") or {}
    def ck_item(chave, nome):
        val = ck.get(chave)
        if val is None or str(val).strip().upper() in NI:
            cls, txt = "ck-ni", "Não informado"
        elif str(val).strip().upper() in ("NAO", "NÃO", "OK", "SEM AVARIA", "N"):
            cls, txt = "ck-ok", "Sem avaria"
        else:
            cls, txt = "ck-av", html.escape(str(val))
        return f'<div class="ck {cls}"><div class="ck-n">{nome}</div><div class="ck-v">{txt}</div></div>'
    checklist = "".join(ck_item(c, n) for c, n in CHECKLIST_NOMES)
    ck_obs = ck.get("obs")

    if fotos:
        galeria = '<div class="fotos">' + "".join(
            f'<figure><img src="{data_uri(f)}"><figcaption>Foto {i}</figcaption></figure>'
            for i, f in enumerate(fotos, 1)) + "</div>"
    else:
        galeria = ('<div class="vazio">Fotos do leilão não disponíveis para este veículo nas bases consultadas '
                   'no momento da emissão.</div>')

    # ---- origem e monta ----
    comitentes = [r.get("comitente") for r in registros if r.get("comitente") and str(r.get("comitente")).strip().upper() not in NI | {"NAO INFORMADO"}]
    # com mais de um leilão, vale a origem mais grave (seguradora > órgão público > financeira > frota)
    _grav = ["SINISTRO", "APREENSÃO", "RETOMADA", "RENOVAÇÃO", "NÃO"]
    _cands = sorted(((origem_leilao(c), c) for c in comitentes),
                    key=lambda x: next((i for i, g in enumerate(_grav) if x[0][0].startswith(g)), 9))
    (orig_nome, orig_expl), _com_orig = _cands[0] if _cands else (origem_leilao(""), "")
    if _com_orig:
        comitentes = [_com_orig] + [c for c in comitentes if c != _com_orig]
    _csv_m = str((sit.get("csv") or {}).get("monta") or "").strip()
    monta = (sit.get("monta") or ((_csv_m + " MONTA") if _csv_m else "")).strip().upper().replace("MONTA MONTA", "MONTA")
    niveis = [("PEQUENA MONTA", "Dano leve, sem comprometer a estrutura. Volta a circular normalmente."),
              ("MÉDIA MONTA", "Dano estrutural reparável. Exige Certificado de Segurança Veicular (CSV) para voltar a circular."),
              ("GRANDE MONTA", "Perda total / irrecuperável. Não pode voltar a circular — só peças (baixa definitiva).")]
    pt = sit.get("perdaTotal") or {}
    pt_nada = bool(pt) and not pt.get("possuiPerdaTotal")
    if pt.get("possuiPerdaTotal") and not monta:
        monta = "GRANDE MONTA"
    # sem monta oficial (CSV/Detran): usa a indicação do score do leilão ("pequenos/médios/grandes danos")
    monta_indicada = False
    desc_score = str(L.get("descricaoPontuacao") or "").upper().replace("É", "E")
    if not monta and desc_score:
        for chave, nome in (("PEQUENO", "PEQUENA MONTA"), ("MEDIO", "MÉDIA MONTA"), ("GRANDE", "GRANDE MONTA")):
            if chave in desc_score:
                monta, monta_indicada = nome, True
                break
    def cx(nome, txt):
        ativo = monta and monta.replace("MEDIA", "MÉDIA") == nome
        selo = ""
        if nome == "GRANDE MONTA" and pt:
            selo = ('<div class="mt-selo ok">Perda total: NADA CONSTA</div>' if pt_nada
                    else '<div class="mt-selo ruim">CONSTA PERDA TOTAL</div>')
        cls = (" on ruim" if nome != "PEQUENA MONTA" else " on") if ativo else ""
        return f'<div class="monta{cls}"><div class="mt-n">{nome}</div><div class="mt-t">{txt}</div>{selo}</div>'
    monta_html = '<div class="montas">' + "".join(cx(n, t) for n, t in niveis) + "</div>"
    monta_vermelha = bool(monta) and ("MÉDIA" in monta.replace("MEDIA", "MÉDIA") or "GRANDE" in monta)
    if pt_nada and not monta:
        monta_html += ('<div class="obs"><b>Grande monta / perda total:</b> <span class="ok-t"><b>nada consta</b></span> — sem registro '
                       'de indenização integral. <b>Pequena ou média monta:</b> <span class="ni">não informada pelas bases consultadas.</span></div>')
    elif _csv_m:
        monta_html += ('<div class="obs' + (' ruim' if monta_vermelha else '') + '"><b>Classificação de monta:</b> <b>' + html.escape(monta) + '</b> — <b>oficial</b>, conforme o '
                       'Certificado de Segurança Veicular (CSV) do veículo.</div>')
    elif monta_indicada:
        monta_html += (f'<div class="obs{" ruim" if monta_vermelha else ""}"><b>Classificação de monta:</b> <b>{html.escape(monta)}</b> indicada pelo score do leilão '
                       f'(<b>{html.escape(str(L.get("descricaoPontuacao")))}</b>). A confirmação oficial é pelo Certificado de Segurança '
                       'Veicular (CSV) / vistoria do Detran.</div>')
    elif not monta:
        monta_html += ('<div class="obs"><b>Classificação de monta:</b> <span class="ni">não informada pelas bases consultadas '
                       'para este veículo.</span> A classificação oficial é feita pelo Detran após a vistoria do sinistro.</div>')
    origem_html = ""
    if tem_leilao:
        origem_cls = " ruim" if orig_nome.startswith("SINISTRO") else ""
        origem_html = f'''<div class="origem{origem_cls}"><div class="or-r">Origem do leilão</div>
          <div class="or-n">{html.escape(orig_nome)}</div><div class="or-t">{html.escape(orig_expl)}
          {(" Comitente: <b>" + html.escape(comitentes[0]) + "</b>.") if comitentes else ""}</div></div>'''

    # ---- situação atual / restrições ----
    situacao_html = ""
    if sit and (sit.get("proprietario") or sit.get("situacao") or sit.get("indicadores")):
        restr = [r for r in (sit.get("restricoes") or []) if r and r.upper() != "NADA CONSTA"]
        situacao_html = f'''<div class="grade g3">
          <div class="cel"><div class="rot">Proprietário atual</div><div class="val">{v(sit.get("proprietario"))}</div></div>
          <div class="cel"><div class="rot">Município / UF</div><div class="val">{v(sit.get("municipio"))} - {v(sit.get("uf"))}</div></div>
          <div class="cel"><div class="rot">Situação</div><div class="val">{v(sit.get("situacao"))}</div></div>
          <div class="cel"><div class="rot">Licenciamento</div><div class="val">{v(sit.get("situacaoLicenciamento"))} · pago {v(sit.get("anoLicenciamentoPago"))}</div></div>
          <div class="cel"><div class="rot">Licenciamento válido até</div><div class="val">{v(sit.get("licenciamentoValidoAte"))}</div></div>
          <div class="cel"><div class="rot">Restrições no Detran</div><div class="val">{", ".join(html.escape(r) for r in restr) if restr else "NADA CONSTA"}</div></div>
        </div>
        <div class="inds">
          <div>Sinistro registrado {sim_nao(ind.get("indicadorSinistro"))}</div>
          <div>Recuperado de sinistro {sim_nao(ind.get("recuperadoSinistro"))}</div>
          <div>Roubo / furto {sim_nao(ind.get("rouboFurto"))}</div>
          <div>Alienação fiduciária {sim_nao(ind.get("alienacaoFiduciaria"))}</div>
          <div>Renajud (bloqueio judicial) {sim_nao(ind.get("renajud"))}</div>
          <div>Multas Renainf {sim_nao(ind.get("renainf"))}</div>
          <div>Intenção de venda {sim_nao(ind.get("intencaoVenda"))}</div>
          <div>Comunicado de venda {sim_nao(ind.get("comunicadoVenda"))}</div>
          <div>Recall pendente {sim_nao(ind.get("recall"))}</div>
        </div>'''

    deb = sit.get("debitos") or {}
    debitos_html = ""
    if deb:
        def lin(n, k):
            val = deb.get(k) or "0,00"
            cls = "zero" if val in ("0,00", "0", "") else "tem"
            return f'<tr><td>{n}</td><td class="{cls}">R$ {html.escape(str(val))}</td></tr>'
        total = deb.get("valorTotalDebitos") or "0,00"
        debitos_html = f'''<table class="deb"><tbody>
          {lin("IPVA", "ipva")}{lin("Licenciamento", "licenciamento")}{lin("Multas", "multas")}{lin("Seguro / DPVAT", "seguro")}
          <tr class="tot"><td>TOTAL DE DÉBITOS</td><td>R$ {html.escape(str(total))}</td></tr></tbody></table>
          <div class="obs">{"<b>Veículo sem débitos</b> na data da consulta." if not deb.get("existemDebitos") else "Débitos sujeitos a atualização (juros e multa) até o pagamento."}</div>'''

    # ---- valor de mercado (FIPE x percentual do leilão) ----
    fipe = sit.get("fipe") or {}
    valor_html = ""
    if fipe.get("valor"):
        valor_html = f'''<div class="valores um">
          <div class="vl destaque"><div class="rot">Tabela FIPE ({html.escape(fipe.get("mesReferencia",""))})</div>
            <div class="vl-n">{brl(float(fipe["valor"]))}</div>
            <div class="vl-s">{html.escape(fipe.get("modelo",""))} · cód. {html.escape(fipe.get("codigo",""))} · ano modelo {html.escape(str(fipe.get("anoModelo","")))}</div></div>
        </div>'''

    # ---- bases consultadas ----
    bases = sit.get("basesLeilao") or []
    bases_html = ""
    if bases:
        bases_html = '<table class="bases"><tbody>' + "".join(
            f'<tr><td>{html.escape(b.get("base",""))}</td><td>{html.escape(b.get("resultado",""))}</td>'
            f'<td>{"<span class=\'ind ind-sim\'>CONSTA</span>" if b.get("temRegistro") else "<span class=\'ind ind-nao\'>NADA CONSTA</span>"}</td></tr>'
            for b in bases) + "</tbody></table>"

    # ---- gravame e roubo/furto detalhados ----
    grav = sit.get("gravame") or {}
    rf = sit.get("rouboFurto") or {}
    det_html = ""
    if grav or rf:
        if grav.get("temGravame"):
            g_txt = (f'<b class="forte">FINANCIADO</b> — {v(grav.get("financeiraNome"))}, contrato {v(grav.get("numeroContrato"))}, '
                     f'desde {v(grav.get("dataGravame"))}')
        else:
            g_txt = '<b class="ok-t">Sem financiamento ativo</b> (base SNG)'
        ocs = rf.get("ocorrencias") or []
        if rf.get("existeOcorrencia") or ocs:
            r_txt = '<b class="forte">CONSTA OCORRÊNCIA</b>: ' + "; ".join(
                html.escape(f'B.O. {o.get("boletim","")} em {o.get("data","")} - {o.get("municipio","")}') for o in ocs)
        else:
            r_txt = '<b class="ok-t">Nenhuma ocorrência</b> de roubo ou furto (nem recuperado/devolvido)'
        det_html = f'''<div class="grade g2">
          <div class="cel"><div class="rot">Gravame / financiamento</div><div class="val">{g_txt}</div></div>
          <div class="cel"><div class="rot">Histórico de roubo e furto</div><div class="val">{r_txt}</div></div></div>'''

    # ================== PACOTES (simples / compra_segura / premium) ==================
    pacote = (sit.get("pacote") or "completo").lower()
    TITULOS = {"simples": "LAUDO DE LEILÃO · SIMPLES", "compra_segura": "LAUDO COMPRA SEGURA",
               "premium": "LAUDO COMPRA SEGURA · PREMIUM", "completo": "RELATÓRIO DE LEILÃO COMPLETO"}
    titulo_doc = TITULOS.get(pacote, TITULOS["completo"])
    csv = sit.get("csv") or {}
    sinistro_seg = bool(ind.get("indicadorSinistro")) or any(
        "SINISTRO" in str(b.get("base", "")).upper() and b.get("temRegistro") for b in bases)
    monta_of = (str(csv.get("monta") or "").upper().replace("MEDIA", "MÉDIA"))
    monta_final = (monta_of + " MONTA").replace("MONTA MONTA", "MONTA") if monta_of else monta
    restr_list = [r for r in (sit.get("restricoes") or []) if r and r.upper() != "NADA CONSTA"]

    # ---- veredito (semáforo) ----
    motivos, cor = [], "verde"
    def piora(nova):
        nonlocal cor
        ordem = {"verde": 0, "amarelo": 1, "vermelho": 2}
        if ordem[nova] > ordem[cor]:
            cor = nova
    if rf.get("existeOcorrencia") or ind.get("rouboFurto"):
        motivos.append("Consta ocorrência de roubo/furto."); piora("vermelho")
    if "GRANDE" in (monta_final or ""):
        motivos.append("Grande monta: não pode voltar a circular."); piora("vermelho")
    if ind.get("renajud"):
        motivos.append("Bloqueio judicial (Renajud)."); piora("vermelho")
    if csv and str(csv.get("resultado") or "").upper().startswith("REPROV"):
        motivos.append("CSV reprovado."); piora("vermelho")
    if tem_leilao:
        com = comitentes[0] if comitentes else ""
        motivos.append(f"Passou por leilão ({orig_nome.lower()}{' – ' + com.title() if com else ''})."); piora("amarelo")
    if sinistro_seg:
        motivos.append("Consta indício de sinistro em seguradora (seguro acionado/indenização)."); piora("amarelo")
    if "MÉDIA" in (monta_final or ""):
        motivos.append("Média monta: exige CSV aprovado para circular regularizado."); piora("amarelo")
    if grav.get("temGravame"):
        motivos.append("Veículo financiado (gravame ativo)."); piora("amarelo")
    if restr_list:
        motivos.append("Restrições no Detran: " + ", ".join(restr_list) + "."); piora("amarelo")
    if deb.get("existemDebitos"):
        motivos.append(f"Débitos em aberto: R$ {deb.get('valorTotalDebitos')}."); piora("amarelo")
    if not motivos:
        motivos.append("Nenhum registro de leilão, sinistro, roubo/furto ou restrição nas bases consultadas.")
    VEREDITOS = {"verde": ("NADA CONSTA NAS BASES CONSULTADAS", "Nenhum registro relevante encontrado nas bases, na data da consulta."),
                 "amarelo": ("CONSTAM REGISTROS — ATENÇÃO", "Foram encontrados os registros abaixo nas bases consultadas."),
                 "vermelho": ("CONSTAM REGISTROS GRAVES", "Foram encontrados registros que podem impedir a circulação ou a transferência do veículo.")}
    vt, vs = VEREDITOS[cor]
    # ---- deságio de mercado conforme a origem do leilão ----
    FAIXAS = [("FROTA", 10, 20, "Financiamento ou Frota (bancos, locadoras, órgãos públicos)",
               "Veículos sem batidas graves, retomados por falta de pagamento ou renovação de frota. Geralmente são aceitos por seguradoras e mantêm boa liquidez."),
              ("PEQUENA", 15, 25, "Pequena Monta (seguradoras – danos leves)",
               "Passaram por roubo/furto sem danos estruturais ou colisões leves. Não costuma constar restrição permanente no documento."),
              ("MEDIA", 30, 40, "Média Monta (seguradoras – sinistrados)",
               "Sofreram batidas relevantes e exigem vistoria (CSV) para voltar a rodar. Consta a observação \"Sinistro/Recuperado\" no documento, dificultando seguro e financiamento."),
              ("PATIO", 20, 35, "Pátio / Detran (apreensão administrativa)",
               "Apreendidos por multas ou licenciamento atrasado. Podem ter desgaste por ficarem muito tempo parados.")]
    m_up = (monta or "").replace("MEDIA", "MÉDIA")
    cat = None
    if tem_leilao:
        if "MÉDIA" in m_up or "GRANDE" in m_up:
            cat = "MEDIA"
        elif orig_nome.startswith("SINISTRO"):
            cat = "PEQUENA" if "PEQUENA" in m_up else "MEDIA"
        elif orig_nome.startswith(("RETOMADA", "RENOVAÇÃO")):
            cat = "FROTA"
        elif orig_nome.startswith("APREENSÃO"):
            cat = "PATIO"
    faixa = next((f for f in FAIXAS if f[0] == cat), None)
    preco_html = ""
    if fipe.get("valor"):
        preco_html = (f'<div class="vd-preco"><div class="rot">Tabela FIPE</div><div class="vd-pn">{brl(float(fipe["valor"]))}</div>'
                      f'<div class="vl-s">{html.escape(fipe.get("mesReferencia",""))} · referência</div></div>')
    desagio_html = ""
    if tem_leilao:
        linhas_f = "".join(
            f'<tr class="{"atual" if f[0] == cat else ""}"><td><b>{html.escape(f[3])}</b></td><td class="pct">{f[1]}% a {f[2]}%{"+" if f[0] == "MEDIA" else ""}</td>'
            f'<td>{html.escape(f[4])}</td></tr>' for f in FAIXAS)
        faixa_txt = ""
        if faixa:
            faixa_txt = (f'<div class="obs ruim-borda">Pelo histórico consultado, a referência de mercado para este tipo de leilão é '
                         f'<b>{html.escape(faixa[3])}</b>: deságio praticado de '
                         f'<b>{faixa[1]}% a {faixa[2]}%</b> abaixo da Tabela FIPE (referência geral de mercado, não é avaliação deste veículo).</div>')
        desagio_html = f'''<div class="entenda" style="margin-bottom:6px">Não existe uma porcentagem fixa por lei, mas o mercado aplica um
          <b>deságio que varia entre 10% e 30% (podendo chegar a 40% ou mais)</b> abaixo da Tabela FIPE, dependendo da origem do leilão.
          O motivo pelo qual o veículo foi leiloado define a faixa de desvalorização aplicada na compra e na revenda:</div>
          <table class="desagio"><tbody><tr class="cab"><td>Tipo / origem do leilão</td><td>Desvalorização média</td><td>Principais características</td></tr>
          {linhas_f}</tbody></table>{faixa_txt}
          <div class="entenda" style="margin-top:6px"><b>Fatores que alteram essa porcentagem</b><br>
          • <b>Liquidez do modelo:</b> carros muito procurados (ex.: Civic, Corolla, populares econômicos) sofrem o desconto mínimo (perto de 10%) se forem apenas de financiamento; carros de baixa procura perdem bem mais valor.<br>
          • <b>Aceitação de seguro:</b> se o histórico de sinistro fizer as seguradoras recusarem a apólice ou cobrarem muito mais caro, o comprador exigirá um desconto maior.<br>
          • <b>Estado de conservação e laudo:</b> um laudo cautelar aprovado, que comprove a estrutura original intacta, ajuda a segurar o preço perto do teto de mercado para veículos de leilão.</div>'''
    veredito_html = (f'<div class="veredito vd-{cor}"><div class="vd-luz"><span class="l1"></span><span class="l2"></span><span class="l3"></span></div>'
                     f'<div class="vd-txt"><div class="vd-t">{vt}</div><div class="vd-s">{vs}</div>'
                     f'<ul>{"".join("<li>" + html.escape(m) + "</li>" for m in motivos)}</ul></div>{preco_html}</div>')

    risco_html = (f'''<h2>Análise de risco do leilão</h2>
<div class="risco">
  <div class="score {nivel}"><div class="n">{v(L.get("scorePontuacao"), "–")}</div>
    <div class="l">Score do leilão · {nivel_txt}</div></div>
  {barra("Aceitação em seguradoras", L.get("aceitaVeiculo"))}
  {barra("Valor sobre a tabela de referência", L.get("percentualSobreRef"))}
  <div class="metric txt"><div class="m-rot">Exigência de vistoria especial</div>
    <div class="m-val">{v(L.get("exigenciaVistoriaEspecial"))}</div></div>
</div>''') if tem_leilao else ""

    # ---- o que exigir do vendedor ----
    exigir = []
    if "MÉDIA" in (monta_final or "") or sinistro_seg:
        exigir.append("<b>CSV aprovado</b> (Certificado de Segurança Veicular) e as notas fiscais do conserto.")
    if tem_leilao:
        exigir.append("<b>Laudo cautelar</b> em vistoria credenciada (estrutura, longarinas, colunas, airbags).")
    if str(L.get("exigenciaVistoriaEspecial") or "").upper().startswith("MAIOR"):
        exigir.append("<b>Vistoria especial</b> que o Detran pode exigir na transferência.")
    if grav.get("temGravame"):
        exigir.append("<b>Carta de quitação</b> do financiamento e baixa do gravame.")
    if ind.get("comunicadoVenda"):
        exigir.append("<b>Comprador indicado na comunicação de venda</b> já registrada.")
    if deb.get("existemDebitos"):
        exigir.append(f"<b>Débitos em aberto</b> (R$ {deb.get('valorTotalDebitos')}): quem paga é combinado entre as partes.")
    if (sit.get("proprietarios") or []) and len(sit.get("proprietarios")) >= 4:
        exigir.append("Muitos donos em pouco tempo: <b>histórico de manutenção</b>.")
    exigir.append("<b>ATPV-e assinado</b> e conferência de chassi e motor no veículo.")
    exigir_html = ('<ol class="exigir">' + "".join(f"<li>{x}</li>" for x in exigir) + "</ol>"
                   '<div class="obs" style="margin-top:6px"><b>Este relatório não recomenda nem desaconselha a compra ou a venda do veículo.</b> '
                   'A decisão de fechar o negócio, o preço e as condições são de <b>responsabilidade exclusiva do comprador e do vendedor</b>.</div>')

    # ---- CSV ----
    csv_html = ""
    if csv:
        csv_html = f'''<div class="grade g4c">
          <div class="cel"><div class="rot">Nº do CSV</div><div class="val">{v(csv.get("numero"))}</div></div>
          <div class="cel"><div class="rot">Tipo</div><div class="val">{v(csv.get("tipo"))}</div></div>
          <div class="cel"><div class="rot">Monta oficial</div><div class="val forte">{v(monta_of + " MONTA" if monta_of else "", "Ver o documento do CSV")}</div></div>
          <div class="cel"><div class="rot">Resultado / data</div><div class="val">{v(csv.get("resultado"))} · {v(csv.get("data"))}</div></div>
          <div class="cel"><div class="rot">Inspeção (ITL)</div><div class="val">{v(csv.get("itl"))}</div></div>
          <div class="cel"><div class="rot">Município</div><div class="val">{v(csv.get("municipio"))}</div></div></div>
          ''' + (f'<div class="csv-img"><img src="{html.escape(csv["imagem"])}"></div>' if csv.get("imagem") else
                 '<div class="obs">Consta CSV registrado para o veículo; o detalhamento não foi disponibilizado pela base consultada.</div>')
    elif pacote in ("compra_segura", "premium"):
        csv_html = '<div class="vazio">Não existe CSV registrado para este veículo.</div>'

    # ---- histórico de proprietários ----
    props = sit.get("proprietarios") or []
    prop_html = ""
    if props:
        def _lin(i, p):
            if p.get("nome") or p.get("data"):
                return (f'<tr><td>{i}º</td><td><b>{html.escape(p.get("nome",""))}</b><br><span class="ni">{html.escape(p.get("tipo",""))}'
                        f'{" · " + html.escape(p.get("documento","")) if p.get("documento") else ""}</span></td>'
                        f'<td>{html.escape(p.get("municipio",""))}{" - " if p.get("municipio") and p.get("uf") else ""}{html.escape(p.get("uf",""))}</td>'
                        f'<td>{html.escape(p.get("data","") or p.get("periodo",""))}</td></tr>')
            return (f'<tr><td>{i}º</td><td>{html.escape(p.get("tipo",""))}</td><td>{html.escape(p.get("uf",""))}</td>'
                    f'<td>{html.escape(p.get("periodo",""))}</td></tr>')
        prop_html = ('<table class="bases"><tbody><tr><td><b>#</b></td><td><b>Proprietário</b></td><td><b>Município / UF</b></td>'
                     '<td><b>Transferência</b></td></tr>' + "".join(_lin(i, p) for i, p in enumerate(props, 1)) + "</tbody></table>"
                     f'<div class="obs">{len(props)} registro(s) de transferência encontrados, do mais recente para o mais antigo. '
                     'Documentos de pessoa física vêm mascarados pela própria base.</div>')
    elif pacote == "premium":
        prop_html = '<div class="vazio">Nenhum registro de transferência encontrado na base consultada.</div>'

    # ---- serviços + validação ----
    ajuda_html = ('<div class="ajuda"><div class="aj-t">Precisa de ajuda com este veículo?</div>'
                  '<div class="aj-l">Transferência · Regularização com CSV · Vistoria · Baixa de gravame · Recurso de multa · Comunicação de venda</div>'
                  f'<div class="aj-c">Fale com o {ESCRITORIO["nome"]}: WhatsApp <b>{ESCRITORIO["whatsapp"]}</b></div></div>')
    id_val = sit.get("idValidacao") or resp.get("idConsulta") or ""
    qr_html = ""
    if id_val:
        try:
            import qrcode, io
            buf = io.BytesIO()
            qrcode.make(f"https://{ESCRITORIO['site']}/laudo/{id_val}", box_size=3, border=1).save(buf, format="PNG")
            qr_html = (f'<div class="valida"><img src="data:image/png;base64,{base64.b64encode(buf.getvalue()).decode()}">'
                       f'<div>Autenticidade: aponte a câmera para o QR Code ou acesse<br><b>{ESCRITORIO["site"]}/laudo/{html.escape(id_val)}</b>'
                       f'<br>Código do laudo: <b>{html.escape(id_val)}</b></div></div>')
        except Exception:
            qr_html = ""
    marca_dagua = ('<div class="marca">MODELO · DADOS ILUSTRATIVOS</div>' if sit.get("modelo_ilustrativo") else "")
    PACOTE_INFO = {"simples": "Leilão com score, indício de sinistro, monta indicada e FIPE.",
                   "compra_segura": "Leilão, sinistro, CSV, situação no Detran, gravame, roubo/furto, recall, débitos e FIPE.",
                   "premium": "Tudo do Compra Segura + histórico de proprietários + fotos do leilão."}
    pacote_txt = PACOTE_INFO.get(pacote, "")

    remk = ('<div class="pill ruim">Consta registro de remarketing</div>' if tem_remk
            else '<div class="pill ok">Sem registros de remarketing</div>')

    return f'''<!doctype html><html lang="pt-BR"><head><meta charset="utf-8">
<style>
@page {{ size: A4; margin: 14mm 13mm 16mm; }}
* {{ box-sizing: border-box; }}
body {{ font-family: "DejaVu Sans", Arial, sans-serif; color:#1b2433; font-size:9pt; margin:0; }}
.topo {{ display:flex; align-items:center; gap:12px; border-bottom:3px solid #0b2a55; padding-bottom:8px; }}
.logo {{ width:58px; height:58px; border-radius:8px; object-fit:cover; }}
.esc {{ flex:1; }} .esc-n {{ font-size:15pt; font-weight:700; color:#0b2a55; }}
.esc-s {{ font-size:8pt; color:#5b6678; }}
.doc {{ text-align:right; }} .doc-t {{ font-size:12.5pt; font-weight:700; color:#0b2a55; letter-spacing:.3px; }}
.doc-s {{ font-size:7.8pt; color:#5b6678; }}
.placa {{ display:inline-block; margin-top:4px; border:2px solid #1b2433; border-radius:5px; padding:1px 10px;
  font-weight:700; font-size:12pt; letter-spacing:2px; background:#fff; }}
.placa::before {{ content:"BRASIL"; display:block; font-size:5.5pt; letter-spacing:1px; background:#0b3d91; color:#fff;
  margin:0 -10px 1px; text-align:center; border-radius:2px 2px 0 0; }}
.selo {{ display:flex; gap:12px; align-items:center; border-radius:10px; padding:9px 14px; margin:10px 0 2px; }}
.selo.alerta {{ background:#fdecec; border:1.5px solid #d93636; }} .selo.limpo {{ background:#e8f6ee; border:1.5px solid #1f9d55; }}
.selo-ic {{ width:34px; height:34px; border-radius:50%; color:#fff; font-weight:700; font-size:18pt; display:flex;
  align-items:center; justify-content:center; flex:none; }}
.alerta .selo-ic {{ background:#d93636; }} .limpo .selo-ic {{ background:#1f9d55; }}
.selo-t {{ font-weight:700; font-size:12.5pt; }} .alerta .selo-t {{ color:#b42323; }} .limpo .selo-t {{ color:#16753f; }}
.selo-s {{ font-size:8.5pt; color:#444; }}
h2 {{ break-after:avoid; page-break-after:avoid; font-size:9.8pt; color:#0b2a55; text-transform:uppercase; letter-spacing:.6px; margin:8px 0 4px;
  border-left:4px solid #f2b705; padding-left:7px; }}
.grade {{ display:grid; grid-template-columns:repeat(4,1fr); gap:0; border:1px solid #d5dbe5; border-radius:8px; overflow:hidden; }}
.cel {{ padding:5px 8px; border-right:1px solid #e3e7ee; border-bottom:1px solid #e3e7ee; }}
.rot {{ font-size:7pt; color:#6b7587; text-transform:uppercase; letter-spacing:.3px; }}
.val {{ font-size:9.3pt; font-weight:600; margin-top:1px; word-break:break-word; }} .forte {{ color:#b42323; }}
.ni {{ color:#9aa3b2; font-weight:400; font-style:italic; }}
.risco {{ display:grid; grid-template-columns:1.1fr 1fr 1fr 1fr; gap:8px; }}
.score {{ border-radius:10px; padding:10px; text-align:center; color:#fff; }}
.score.alto {{ background:#c62828; }} .score.medio {{ background:#e08a00; }} .score.baixo {{ background:#2e7d32; }} .score.neutro {{ background:#78839a; }}
.score .n {{ font-size:20pt; font-weight:700; line-height:1; }} .score .l {{ font-size:8pt; margin-top:3px; }}
.metric {{ border:1px solid #d5dbe5; border-radius:10px; padding:8px 9px; }}
.m-rot {{ font-size:7.2pt; color:#6b7587; text-transform:uppercase; }} .m-val {{ font-size:13pt; font-weight:700; margin:2px 0 5px; }}
.bar {{ height:6px; background:#e7ebf1; border-radius:4px; overflow:hidden; }}
.fill {{ height:100%; }} .fill.ok {{ background:#2e7d32; }} .fill.aviso {{ background:#e08a00; }} .fill.ruim {{ background:#c62828; }}
.metric.txt .m-val {{ font-size:10pt; }}
.reg {{ border:1px solid #d5dbe5; border-radius:10px; padding:9px 10px; margin-bottom:8px; page-break-inside:avoid; }}
.reg-top {{ display:flex; justify-content:space-between; margin-bottom:6px; }}
.reg-n {{ background:#0b2a55; color:#fff; border-radius:4px; padding:1px 8px; font-weight:700; font-size:8.5pt; }}
.reg-data {{ font-weight:700; }}
.reg-grid {{ display:grid; grid-template-columns:repeat(4,1fr); gap:6px 10px; }}
.obs {{ margin-top:6px; font-size:8.5pt; color:#444; border-top:1px dashed #d5dbe5; padding-top:5px; }}
.cklist {{ display:grid; grid-template-columns:repeat(3,1fr); gap:5px; }}
.ck {{ border-radius:7px; padding:4px 8px; border:1px solid; display:flex; justify-content:space-between; gap:6px; }}
.ck-n {{ font-size:8pt; font-weight:700; }} .ck-v {{ font-size:8pt; }}
.ck-ok {{ background:#eef8f1; border-color:#9fd3b2; }} .ck-av {{ background:#fdecec; border-color:#eba3a3; }}
.ck-ni {{ background:#f4f6f9; border-color:#e0e4eb; color:#7c8597; }}
.pill {{ display:inline-block; border-radius:20px; padding:4px 12px; font-weight:700; font-size:9pt; }}
.pill.ok {{ background:#e8f6ee; color:#16753f; }} .pill.ruim {{ background:#fdecec; color:#b42323; }}
.fotos {{ display:grid; grid-template-columns:repeat(3,1fr); gap:6px; }}
.fotos figure {{ margin:0; border:1px solid #d5dbe5; border-radius:8px; overflow:hidden; page-break-inside:avoid; }}
.fotos img {{ width:100%; height:120px; object-fit:cover; display:block; }}
.fotos figcaption {{ font-size:7pt; color:#6b7587; padding:2px 6px; }}
.vazio {{ border:1px dashed #c7cfdb; border-radius:8px; padding:8px; color:#6b7587; text-align:center; font-style:italic; }}
.entenda {{ background:#f6f8fb; border-radius:10px; padding:7px 11px; font-size:7.8pt; line-height:1.4; page-break-inside:avoid; }}
.entenda b {{ color:#0b2a55; }}
.valores {{ display:grid; grid-template-columns:repeat(3,1fr); gap:8px; }}
.vl {{ border:1px solid #d5dbe5; border-radius:10px; padding:8px 10px; }}
.vl-n {{ font-size:14pt; font-weight:700; margin:2px 0; }} .vl-s {{ font-size:7.4pt; color:#6b7587; }}
.vl.destaque {{ border:2px solid #0b2a55; background:#f3f6fb; }} .vl.perda .vl-n {{ color:#b42323; }}
.bases {{ width:100%; border-collapse:collapse; font-size:8.6pt; }}
.bases td {{ padding:4px 8px; border-bottom:1px solid #e3e7ee; }} .bases td:last-child {{ text-align:right; white-space:nowrap; }}
.g2 {{ grid-template-columns:repeat(2,1fr); margin-top:6px; }}
.ok-t {{ color:#16753f; }}
.bloco {{ page-break-inside:avoid; break-inside:avoid; }}
.origem {{ border:1.5px solid #0b2a55; border-radius:10px; padding:7px 12px; margin:6px 0 0; background:#f3f6fb; }}
.or-r {{ font-size:7pt; color:#6b7587; text-transform:uppercase; }} .or-n {{ font-size:12pt; font-weight:700; color:#0b2a55; }}
.or-t {{ font-size:8.2pt; color:#333; }}
.montas {{ display:grid; grid-template-columns:repeat(3,1fr); gap:6px; }}
.monta {{ border:1px solid #d5dbe5; border-radius:8px; padding:6px 8px; background:#fafbfd; color:#8a93a3; }}
.monta.on {{ background:#fff4e0; border:2px solid #e08a00; color:#1b2433; }}
.mt-selo {{ margin-top:4px; font-size:7.4pt; font-weight:700; border-radius:4px; padding:1px 6px; display:inline-block; }}
.mt-selo.ok {{ background:#e8f6ee; color:#16753f; }} .mt-selo.ruim {{ background:#fdecec; color:#b42323; }}
.mt-n {{ font-weight:700; font-size:9pt; }} .mt-t {{ font-size:7.6pt; }}
.g3 {{ grid-template-columns:repeat(3,1fr); }}
.inds {{ display:grid; grid-template-columns:repeat(3,1fr); gap:4px 10px; margin-top:6px; font-size:8.3pt; }}
.inds > div {{ display:flex; justify-content:space-between; border-bottom:1px dotted #d5dbe5; padding:2px 0; }}
.ind {{ font-weight:700; font-size:7.8pt; padding:0 6px; border-radius:4px; }}
.ind-nao {{ background:#e8f6ee; color:#16753f; }} .ind-sim {{ background:#fdecec; color:#b42323; }} .ind-ni {{ color:#9aa3b2; }}
.deb {{ width:100%; border-collapse:collapse; font-size:9pt; }}
.deb td {{ padding:4px 8px; border-bottom:1px solid #e3e7ee; }} .deb td:last-child {{ text-align:right; font-weight:700; }}
.deb .zero {{ color:#16753f; }} .deb .tem {{ color:#b42323; }}
.deb .tot td {{ background:#0b2a55; color:#fff; font-weight:700; }}
.aviso-legal {{ font-size:6.8pt; color:#6b7587; margin-top:6px; line-height:1.35; }}
.veredito {{ display:flex; gap:12px; align-items:stretch; border-radius:10px; padding:9px 12px; border:2px solid; }}
.vd-verde {{ background:#e8f6ee; border-color:#1f9d55; }} .vd-amarelo {{ background:#fff6e0; border-color:#e08a00; }}
.vd-vermelho {{ background:#fdecec; border-color:#d93636; }}
.vd-luz {{ background:#1b2433; border-radius:16px; padding:5px; display:flex; flex-direction:column; gap:4px; justify-content:center; }}
.vd-luz span {{ width:16px; height:16px; border-radius:50%; background:#3a4558; display:block; }}
.vd-vermelho .l1 {{ background:#ff4d4d; }} .vd-amarelo .l2 {{ background:#ffc233; }} .vd-verde .l3 {{ background:#3ddc84; }}
.vd-txt {{ flex:1; }} .vd-t {{ font-size:14pt; font-weight:800; }} .vd-s {{ font-size:8.4pt; color:#333; }}
.vd-verde .vd-t {{ color:#16753f; }} .vd-amarelo .vd-t {{ color:#a85f00; }} .vd-vermelho .vd-t {{ color:#b42323; }}
.veredito ul {{ margin:4px 0 0 14px; padding:0; font-size:8.4pt; }}
.vd-preco {{ min-width:150px; background:#fff; border:1.5px solid #0b2a55; border-radius:10px; padding:8px 10px; text-align:center;
  display:flex; flex-direction:column; justify-content:center; }}
.vd-pn {{ font-size:14pt; font-weight:800; color:#0b2a55; }}
.csv-img {{ margin-top:6px; border:1px solid #d9dee7; border-radius:6px; padding:4px; break-inside:avoid; }}
.csv-img img {{ width:100%; display:block; }}
.exigir {{ margin:0; padding-left:18px; font-size:8.6pt; line-height:1.5; }}
.g4c {{ grid-template-columns:repeat(3,1fr); }}
.ajuda {{ border:1.5px dashed #0b2a55; border-radius:10px; padding:8px 12px; margin-top:8px; text-align:center; page-break-inside:avoid; }}
.aj-t {{ font-weight:800; color:#0b2a55; font-size:10.5pt; }} .aj-l {{ font-size:8.4pt; margin:2px 0; }} .aj-c {{ font-size:9pt; }}
.valida {{ display:flex; gap:10px; align-items:center; margin-top:8px; font-size:7.6pt; color:#444; page-break-inside:avoid; }}
.valida img {{ width:62px; height:62px; }}
.marca {{ position:fixed; top:40%; left:-5%; width:110%; text-align:center; transform:rotate(-28deg); font-size:46pt; font-weight:800;
  color:rgba(200,40,40,.10); z-index:0; pointer-events:none; }}
.origem.ruim {{ background:#fdecec; border-color:#d93636; }} .origem.ruim .or-n {{ color:#b42323; }}
.monta.on.ruim {{ background:#fdecec; border:2px solid #d93636; color:#7a1414; }} .monta.on.ruim .mt-n {{ color:#b42323; }}
.obs.ruim {{ color:#b42323; border-top-color:#eba3a3; }} .obs.ruim b {{ color:#b42323; }}
.obs.ruim-borda {{ border:1.5px solid #d93636; background:#fdecec; border-radius:8px; padding:6px 9px; color:#7a1414; margin-top:6px; }}
.desagio {{ width:100%; border-collapse:collapse; font-size:8pt; }}
.desagio td {{ padding:4px 7px; border-bottom:1px solid #e3e7ee; vertical-align:top; }}
.desagio .cab td {{ background:#0b2a55; color:#fff; font-weight:700; }}
.desagio .pct {{ white-space:nowrap; font-weight:700; }}
.desagio tr.atual td {{ background:#fdecec; color:#7a1414; }}
.aviso-box {{ border:2px solid #e08a00; background:#fff8e8; border-radius:10px; padding:8px 11px; margin-top:6px; font-size:8.2pt; line-height:1.45; page-break-inside:avoid; }}
.ab-t {{ font-weight:800; color:#a85f00; margin-bottom:2px; }}
.limite-box {{ border:2px solid #0b2a55; background:#f3f6fb; border-radius:10px; padding:8px 11px; margin-top:8px; font-size:8pt; line-height:1.45; page-break-inside:avoid; }}
.lb-t {{ font-weight:800; color:#0b2a55; margin-bottom:2px; }}
.valores.um {{ grid-template-columns:1fr; }}
.rodape {{ position:fixed; bottom:-10mm; left:0; right:0; font-size:7.2pt; color:#6b7587; border-top:1px solid #d5dbe5;
  padding-top:3px; display:flex; justify-content:space-between; }}
</style></head><body>
<div class="topo">
  <div class="esc"><div class="esc-n">RELATÓRIO DE LEILÃO VEICULAR</div>
    <div class="esc-s">Histórico de leilão, sinistro e situação do veículo</div></div>
  <div class="doc"><div class="doc-t">Placa consultada</div>
    <div class="doc-s">Emitido em {emitido} · Consulta {html.escape(resp.get("dataConsulta",""))}</div>
    <div class="placa">{html.escape(placa)}</div></div>
</div>

{marca_dagua}
{selo}
{limitacao_html if not tem_leilao else ""}
<div class="bloco"><h2>Resumo da consulta</h2>{veredito_html}</div>
{origem_html}

<h2>Dados do veículo</h2>
<div class="grade">{grade_veic}</div>

{('<div class="bloco"><h2>Valor de referência (FIPE)</h2>' + valor_html + '''<div class="aviso-box"><div class="ab-t">⚠ AVISO IMPORTANTE — CARÁTER INFORMATIVO</div>
  O valor da Tabela FIPE e as porcentagens de deságio apresentados são <b>apenas referências gerais de mercado</b> e
  <b>não constituem avaliação, laudo de preço ou valor de venda</b> deste veículo. O deságio praticado pode variar de 10% a 30%
  (ou mais) conforme estado de conservação, liquidez do modelo, aceitação de seguro e laudo cautelar.
  <b>O valor da negociação é definido exclusivamente entre comprador e vendedor.</b> Este relatório não fixa, sugere nem garante
  preço de compra ou venda, e não recomenda nem desaconselha o negócio.</div>''' + '</div>') if valor_html else ''}

{risco_html}

<h2>Classificação do dano (monta)</h2>
{monta_html}

{('<div class="bloco"><h2>Quanto um veículo de leilão desvaloriza</h2>' + desagio_html + '</div>') if desagio_html else ''}

{('<div class="bloco"><h2>Certificado de Segurança Veicular (CSV)</h2>' + csv_html + '</div>') if csv_html else ''}

<h2>Passagens por leilão</h2>
{linhas_leilao}

<div class="bloco"><h2>Checklist de avarias (vistoria do leilão)</h2>
<div class="cklist">{checklist}</div></div>
{"" if (ck_obs is None or str(ck_obs).strip().upper() in NI) else f'<div class="obs"><b>Observação da vistoria:</b> {html.escape(str(ck_obs))}</div>'}

<h2>Bases de leilão consultadas</h2>
{bases_html or remk}

{('<div class="bloco"><h2>Situação atual no Detran</h2>' + situacao_html + det_html + '</div>') if situacao_html else ''}

{('<div class="bloco"><h2>Débitos do veículo</h2>' + debitos_html + '</div>') if debitos_html else ''}

{('<div class="bloco"><h2>Histórico de proprietários</h2>' + prop_html + '</div>') if prop_html else ''}

{('<h2>Fotos do leilão</h2>' + galeria) if (pacote in ("premium", "completo") or fotos) else ''}

<div class="bloco"><h2>Pontos que costumam ser conferidos nesse tipo de negociação</h2>{exigir_html}</div>

<h2>Entenda este relatório</h2>
<div class="entenda">
  <b>Comitente</b> é quem colocou o veículo no leilão. Quando é uma <b>seguradora</b>, normalmente o carro foi
  recuperado de sinistro (batida, enchente, roubo/furto recuperado) e a indenização foi paga ao dono anterior.<br>
  <b>Score / pontuação</b> mede o impacto do histórico de leilão: quanto pior a letra, maior a desvalorização e a
  dificuldade de revenda.<br>
  <b>Aceitação em seguradoras</b> é o percentual estimado de seguradoras que aceitam fazer seguro do veículo.<br>
  <b>Valor sobre a tabela</b> indica quanto o veículo tende a valer em relação à tabela de referência (ex.: 90% = cerca de 10% abaixo).<br>
  <b>Vistoria especial</b>: com "maior probabilidade", o Detran pode exigir vistoria de segurança (CSV) em transferências.
</div>
{limitacao_html if tem_leilao else ""}
<div class="aviso-legal">
  Relatório com finalidade exclusivamente informativa sobre o histórico do veículo nas bases consultadas; não se destina a definir o
  valor de venda, que é livremente negociado entre as partes, nem recomenda ou desaconselha a compra ou a venda; a decisão e a
  responsabilidade pelo negócio são exclusivamente do comprador e do vendedor. Não substitui a vistoria presencial, o laudo cautelar nem a consulta aos
  órgãos oficiais. Consulta realizada em {html.escape(data_consulta)} · ID: {html.escape(resp.get("idConsulta","") or str(sit.get("idValidacao","")))}.
</div>

</body></html>'''


def gerar_pdf(json_path, saida, fotos=(), situacao_path=None):
    from playwright.sync_api import sync_playwright
    dados = json.loads(Path(json_path).read_text(encoding="utf-8"))
    sit = json.loads(Path(situacao_path).read_text(encoding="utf-8")) if situacao_path else None
    doc = montar_html(dados, list(fotos), sit)
    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page()
        pg.set_content(doc, wait_until="load")
        rodape = (f'<div style="font-size:7px;color:#6b7587;width:100%;padding:0 13mm;display:flex;'
                  f'justify-content:space-between;font-family:Arial"><span>Relatório de leilão veicular</span><span>Página '
                  f'<span class="pageNumber"></span>/<span class="totalPages"></span></span></div>')
        pg.pdf(path=str(saida), format="A4", print_background=True, display_header_footer=True,
               header_template="<span></span>", footer_template=rodape,
               margin={"top": "12mm", "bottom": "14mm", "left": "13mm", "right": "13mm"})
        b.close()
    return saida


if __name__ == "__main__":
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    args = sys.argv[3:]
    sit = None
    if "--situacao" in args:
        i = args.index("--situacao"); sit = args[i + 1]; args = args[:i] + args[i + 2:]
    gerar_pdf(sys.argv[1], sys.argv[2], args, sit)
    print("PDF gerado:", sys.argv[2])
