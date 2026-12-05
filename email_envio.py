"""
email_envio.py - envio de e-mail pelo Resend (domínio despachantediego.com.br, verificado em 05/12/2026).

Usado para mandar documentos (CRLV-e, e depois as consultas) para o e-mail de cada vendedor.

Variáveis no Render (atpv-sistema):
  RESEND_API_KEY   (obrigatória)  chave criada no painel do Resend, só com permissão de envio.
  EMAIL_RESPONDER  (recomendada)  para onde vai a resposta do vendedor (o e-mail do Diego).
  EMAIL_REMETENTE  (opcional)     padrão: "Diego Despachante <documentos@despachantediego.com.br>"
  EMAIL_COPIA      (opcional)     cópia oculta de todo envio.
                                  Atenção: no plano grátis cada cópia conta como mais 1 e-mail (100/dia).
"""
import base64
import json
import os
import re
import urllib.error
import urllib.request

API = "https://api.resend.com/emails"
REMETENTE_PADRAO = "Diego Despachante <documentos@despachantediego.com.br>"
EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")


def email_valido(e):
    return bool(EMAIL_RE.match((e or "").strip()))


def configurado():
    return bool((os.environ.get("RESEND_API_KEY") or "").strip())


def enviar(para, assunto, html, anexos=None, texto=None):
    """para: e-mail (str) ou lista. anexos: [(nome_arquivo, bytes)]. Devolve (ok, id_ou_erro)."""
    chave = (os.environ.get("RESEND_API_KEY") or "").strip()
    if not chave:
        return False, "RESEND_API_KEY não configurada no Render"
    lista = [p.strip() for p in ([para] if isinstance(para, str) else para) if p and p.strip()]
    if not lista or not all(email_valido(p) for p in lista):
        return False, "e-mail inválido"
    corpo = {
        "from": os.environ.get("EMAIL_REMETENTE") or REMETENTE_PADRAO,
        "to": lista,
        "subject": assunto,
        "html": html,
    }
    responder = (os.environ.get("EMAIL_RESPONDER") or "").strip()
    if email_valido(responder):
        corpo["reply_to"] = responder
    if texto:
        corpo["text"] = texto
    copia = (os.environ.get("EMAIL_COPIA") or "").strip()
    if copia and email_valido(copia) and copia.lower() not in [p.lower() for p in lista]:
        corpo["bcc"] = [copia]
    if anexos:
        corpo["attachments"] = [{"filename": n, "content": base64.b64encode(b).decode()} for n, b in anexos]
    req = urllib.request.Request(API, method="POST", data=json.dumps(corpo).encode("utf-8"),
                                 headers={"Authorization": "Bearer " + chave,
                                          "Content-Type": "application/json",
                                          "User-Agent": "atpv-sistema/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            d = json.loads(r.read().decode("utf-8") or "{}")
            return True, d.get("id", "")
    except urllib.error.HTTPError as e:
        try:
            d = json.loads(e.read().decode("utf-8") or "{}")
            msg = d.get("message") or d.get("name") or str(e.code)
        except Exception:
            msg = str(e.code)
        return False, f"Resend {e.code}: {msg}"[:300]
    except Exception as e:
        return False, str(e)[:300]


def _esc(s):
    return (str(s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))


def modelo(titulo, saudacao_nome, linhas):
    """HTML simples e limpo (abre bem no Gmail/Outlook/celular). 'linhas' já vêm escapadas."""
    itens = "".join(f"<p style='margin:0 0 10px'>{l}</p>" for l in linhas)
    ola = f"Olá, {_esc(saudacao_nome)}!" if saudacao_nome else "Olá!"
    return f"""<div style="font-family:Arial,Helvetica,sans-serif;font-size:15px;color:#1d2230;max-width:560px">
<div style="background:#0d0f14;color:#00d4aa;padding:14px 18px;border-radius:10px 10px 0 0;font-weight:bold;font-size:17px">
{_esc(titulo)}</div>
<div style="border:1px solid #e2e5ec;border-top:0;padding:18px;border-radius:0 0 10px 10px">
<p style="margin:0 0 12px">{ola}</p>{itens}
<p style="margin:16px 0 0;color:#6b7280;font-size:13px">Diego Despachante — Anápolis/GO<br>
Para falar com o escritório, é só responder este e-mail.</p>
</div></div>"""
