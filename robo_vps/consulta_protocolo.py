"""Robô: Consultar Processo Detran (Protocolo) no Portal Expresso – DETRAN-GO.

Entra com o login gov.br do Diego (CPF e senha das variáveis de ambiente do Render),
abre "Consultar Processo Detran (Protocolo)", liga o Ajuste Expresso, consulta cada
número e devolve o resumo (Defesa / JARI / CETRAN, prazos, Diário Oficial).

Variáveis de ambiente (Render > robo-detran > Environment):
    GOVBR_CPF     CPF só números
    GOVBR_SENHA   senha do gov.br
    GOVBR_SESSAO  (opcional) arquivo onde guardar a sessão, padrão /tmp/sessao_govbr.json

Uso:
    from consulta_protocolo import consultar_lote
    resultados = consultar_lote(['262500000214524', '252500000089641'])
    for r in resultados: print(r['texto'])

Regras:
  - Nunca imprime nem grava a senha.
  - Se o gov.br pedir captcha, código de verificação ou autorização, o robô PARA e
    devolve o erro (não tenta burlar).
"""
import os
import re
import time
from pathlib import Path

from playwright.sync_api import sync_playwright, TimeoutError as PWTimeout

from resumo_processo import resumir

AQUI = Path(__file__).parent
JS_AJUSTE = (AQUI / 'ajuste_expresso.js').read_text(encoding='utf-8')
JS_EXTRATOR = (AQUI / 'extrator.js').read_text(encoding='utf-8')

URL_SERVICO = 'https://www.go.gov.br/servicos/servico/consultar-processo-detran-protocolo'
URL_MEUS = 'https://www.go.gov.br/servicos-digitais/detran/consulta-de-processos/meus-processos'
SESSAO = os.environ.get('GOVBR_SESSAO', '/tmp/sessao_govbr.json')


TRILHA = []


def _marca(page, passo):
    from urllib.parse import urlsplit
    u = urlsplit(page.url)
    TRILHA.append('%s>%s%s' % (passo, u.netloc.replace('www.go.gov.br', 'go'), u.path[-40:]))
    del TRILHA[:-25]


class LoginBloqueado(Exception):
    """gov.br pediu algo que só o Diego pode fazer (captcha, código, autorização)."""


def _visivel(page, papel_nome, timeout):
    loc = page.get_by_role('button', name=papel_nome, exact=True).first
    try:
        loc.wait_for(state='visible', timeout=timeout)
        return loc
    except PWTimeout:
        return None


def _checa_bloqueio(page):
    html = page.content().lower()
    if 'validar o hcaptcha' in html or ('hcaptcha' in html and page.locator('iframe[src*="hcaptcha"]:visible').count()):
        raise LoginBloqueado('gov.br pediu captcha – entre manualmente uma vez no Chrome e tente de novo.')
    if any(s in html for s in ('verificação em duas etapas', 'código de verificação', 'digite o código')):
        raise LoginBloqueado('gov.br pediu código de verificação (duas etapas).')
    if 'autorizar' in html and 'sso.acesso.gov.br' in page.url and 'authorize' in page.url:
        raise LoginBloqueado('gov.br pediu autorização de compartilhamento – autorize uma vez manualmente.')


def _login_govbr(page):
    cpf = os.environ['GOVBR_CPF'].strip()
    senha = os.environ['GOVBR_SENHA']
    _checa_bloqueio(page)
    page.locator('#accountId').fill(cpf)
    page.locator('#enter-account-id').click()
    page.locator('#password').wait_for(state='visible', timeout=20000)
    _checa_bloqueio(page)
    page.locator('#password').fill(senha)
    page.locator('#submit-button').click()
    try:
        page.wait_for_url('**go.gov.br/**', timeout=40000, wait_until='commit')
    except PWTimeout:
        _checa_bloqueio(page)
        raise LoginBloqueado('Login gov.br não concluiu (senha errada ou tela diferente).')


def _login_idgoias(page):
    """Tela de login do Portal Expresso (ID Goiás – sso.acesso.go.gov.br): CPF + senha."""
    cpf = os.environ['GOVBR_CPF'].strip()
    senha = os.environ['GOVBR_SENHA']
    _checa_bloqueio(page)
    campo_cpf = page.locator('#usernameUserInput, input[name="usernameUserInput"], input[name="username"], '
                             'input[autocomplete="username"]').first
    try:
        campo_cpf.wait_for(state='visible', timeout=8000)
    except PWTimeout:
        campo_cpf = page.locator('form input:visible:not([type=password]):not([type=checkbox]):not([type=hidden])').first
    campo_cpf.fill(cpf)
    page.locator('input[type=password]:visible').first.fill(senha)
    lembrar = page.get_by_label(re.compile('Lembre', re.I))
    try:
        if lembrar.count() and not lembrar.first.is_checked():
            lembrar.first.check(timeout=3000)
    except Exception:
        pass
    page.locator('form').get_by_role('button', name=re.compile(r'^\s*Entrar\s*$', re.I)).first.click()
    try:
        page.wait_for_url(lambda u: 'sso.acesso.go.gov.br' not in u, timeout=40000, wait_until='commit')
    except PWTimeout:
        _checa_bloqueio(page)
        txt = ' '.join(page.inner_text('body').split()).lower()
        if any(k in txt for k in ('inválid', 'invalid', 'incorret', 'tentativas')):
            raise LoginBloqueado('ID Goiás recusou o login (CPF ou senha). Confira GOVBR_CPF / GOVBR_SENHA no Render.')
        raise LoginBloqueado('Login do ID Goiás não concluiu.')


def _onde(page):
    """Diagnóstico sem dados sensíveis: endereço (sem parâmetros) + começo do texto da tela."""
    from urllib.parse import urlsplit
    try:
        u = urlsplit(page.url)
        txt = ' '.join(page.inner_text('body', timeout=3000).split())[:80]
        bts = page.evaluate("""() => [...document.querySelectorAll(
                '[role=dialog] button,[role=dialog] a,.cdk-overlay-container button,.cdk-overlay-container a,[class*=modal] button,[class*=modal] a,[class*=dialog] button')]
            .filter(e => e.offsetParent !== null && e.innerText.trim())
            .map(e => 'MODAL:' + e.innerText.trim().replace(/\\s+/g, ' ').slice(0, 30)).slice(0, 15)
            .concat([...document.querySelectorAll('button,a,[role=button]')]
            .filter(e => e.offsetParent !== null && e.innerText.trim())
            .map(e => e.innerText.trim().replace(/\\s+/g, ' ').slice(0, 20)).slice(5, 9)).join(' | ')""")
    except Exception:
        u, txt, bts = urlsplit(page.url), '', ''
    return '[tela: %s%s | abas: %d | botões: %s | texto: %s]' % (u.netloc, u.path, len(page.context.pages), bts, txt)


def _abrir_meus_processos(page):
    try:
        _abrir_meus_processos0(page)
    except LoginBloqueado:
        raise
    except Exception as e:
        try:
            page.screenshot(path=os.path.join(os.environ.get('APPDATA') or '/tmp', 'RoboPesquisa', 'erro_tela.png') if os.name == 'nt' else '/tmp/pesq_erro.png')
        except Exception:
            pass
        raise RuntimeError('%s %s trilha: %s' % (str(e).split('\n')[0][:150], _onde(page), ' | '.join(TRILHA)))


def _certificados():
    """Certificado A1 do Diego que o robô já tem no Render (CERT_PFX_B64 / CERT_SENHA).
    Outro certificado: PESQ_CERT=CERT2 (usa CERT2_PFX_B64 / CERT2_SENHA)."""
    import base64
    pref = (os.environ.get('PESQ_CERT') or 'CERT').strip()
    b64 = os.environ.get(pref + '_PFX_B64') or ''
    if not b64:
        return []
    pfx = base64.b64decode(''.join(b64.split()))
    cert = {'pfx': pfx, 'passphrase': os.environ.get(pref + '_SENHA') or ''}
    return [dict(cert, origin=o) for o in ('https://certificado.sso.acesso.gov.br', 'https://sso.acesso.gov.br')]


def _entrar_no_servico(page):
    """Página do serviço -> Acessar. Se já estiver logado, vai para meus-processos."""
    page.goto(URL_SERVICO, wait_until='domcontentloaded')
    acessar = _visivel(page, 'Acessar', 20000)
    if not acessar:
        raise RuntimeError('Botão Acessar não apareceu na página do serviço.')
    try:
        page.wait_for_load_state('networkidle', timeout=15000)
    except PWTimeout:
        pass
    time.sleep(2)
    _marca(page, 'antes-acessar')
    paginas_antes = len(page.context.pages)
    acessar.click()
    for _ in range(10):
        time.sleep(1)
        if len(page.context.pages) > paginas_antes or 'meus-processos' in page.url:
            break
    _marca(page, 'depois-acessar')
    if len(page.context.pages) > paginas_antes:  # abriu em outra aba
        nova = page.context.pages[-1]
        try:
            nova.wait_for_load_state('domcontentloaded', timeout=20000)
        except PWTimeout:
            pass
        _marca(nova, 'nova-aba')
        url = nova.url
        nova.close()
        if url and url.startswith('http'):
            page.goto(url, wait_until='domcontentloaded')
            _marca(page, 'foi-nova-aba')


def _fecha_alerta(page):
    """Depois do login pelo ID Goiás o Expresso mostra 'Alerta – dados não encontrados'. É só dar OK."""
    try:
        ok = page.get_by_role('button', name=re.compile(r'^\s*OK\s*$', re.I)).first
        if ok.is_visible():
            ok.click()
            time.sleep(1)
            return True
    except Exception:
        pass
    return False


def _pronto(page):
    if 'meus-processos' not in page.url:
        return False
    _fecha_alerta(page)
    try:
        return page.get_by_role('button', name='Realizar consulta').first.is_visible()
    except Exception:
        return False


def _abrir_meus_processos0(page):
    """Garante a tela 'meus-processos' logada.
    Login: Acessar -> "Entrar com ID Goiás" (CPF + senha, sem captcha) -> alerta "dados não encontrados" -> OK.
    O "Entrar com gov.br" (senha ou certificado) tem hCaptcha invisível que barra o robô; não usa."""
    page.goto(URL_MEUS, wait_until='domcontentloaded')
    fim = time.time() + 15
    while time.time() < fim:
        if _pronto(page):
            return
        time.sleep(1.5)
    _entrar_no_servico(page)
    idgo = page.locator('button, a, [role=button]').filter(has_text=re.compile(r'ID\s*Goi', re.I)).first
    try:
        idgo.wait_for(state='visible', timeout=15000)
        idgo.click()
        page.wait_for_url(lambda u: 'acesso.go.gov.br' in u or 'meus-processos' in u, timeout=30000, wait_until='commit')
        if 'sso.acesso.go.gov.br' in page.url:
            page.wait_for_load_state('domcontentloaded')
            _login_idgoias(page)
        _marca(page, 'pos-login')
    except PWTimeout:
        pass  # sem a janela de login: já estava logado
    # depois do login o portal demora a carregar; vai tentando: OK no alerta, Acessar de novo se precisar
    fim = time.time() + 150
    ultimo_acessar = time.time()
    visto = ''
    while time.time() < fim:
        if _pronto(page):
            return
        if page.url != visto:
            visto = page.url
            _marca(page, 'espera')
        # deixa o "redirect-login" terminar sozinho (até 90 s); só depois tenta o Acessar de novo
        if 'meus-processos' not in page.url and 'redirect-login' not in page.url \
                and time.time() - ultimo_acessar > 30:
            ultimo_acessar = time.time()
            _entrar_no_servico(page)
        elif 'redirect-login' in page.url and time.time() - ultimo_acessar > 90:
            ultimo_acessar = time.time()
            _entrar_no_servico(page)
        time.sleep(2)
    raise RuntimeError('Login feito, mas a tela de consulta de processos não abriu.')


def _consultar_um(page, numero):
    _abrir_meus_processos(page)
    _fecha_alerta(page)
    page.evaluate(JS_AJUSTE)  # Ajuste Expresso SEMPRE antes de consultar
    page.get_by_role('button', name='Realizar consulta').first.click()
    campo = page.locator('input[placeholder="000000000000000"]:visible').first
    campo.wait_for(timeout=10000)
    campo.click()
    campo.type(numero, delay=40)  # digita como gente (o campo tem máscara)
    time.sleep(0.6)
    for _ in range(4):
        page.get_by_role('button', name='Consultar', exact=True).first.click()
        try:
            page.wait_for_function(
                """() => (location.pathname.endsWith('exibir-processo') && /N.\\s*do Processo/i.test(document.body.innerText))
                        || /Processo não encontrado|não foram encontrados/i.test(document.body.innerText)""",
                timeout=8000)
            break
        except PWTimeout:
            continue
    if 'exibir-processo' not in page.url:
        return None  # não encontrado
    time.sleep(0.8)
    return page.evaluate(JS_EXTRATOR)


def consultar_lote(numeros, headless=True, pausa=2.0, antes=None, ao_concluir=None, hoje=None):
    """Consulta uma lista de números. Devolve uma lista de resumos (ver resumo_processo.resumir).

    antes(numero)          -> chamado antes de cada consulta (ex.: esperar o robô do SNA ficar livre)
    ao_concluir(numero, r) -> chamado logo depois de cada consulta (ex.: mandar o resultado ao sistema)
    """
    saida = []
    with sync_playwright() as p:
        nav = p.chromium.launch(headless=headless, args=['--disable-dev-shm-usage', '--no-sandbox'])
        ctx = nav.new_context(storage_state=SESSAO if os.path.exists(SESSAO) else None, locale='pt-BR',
                              viewport={'width': 1366, 'height': 900}, timezone_id='America/Sao_Paulo')
        page = ctx.new_page()

        def _rede(tipo, url, status=''):
            from urllib.parse import urlsplit
            u = urlsplit(url)
            if 'go.gov.br' in u.netloc:
                TRILHA.append('REDE-%s %s %s%s' % (tipo, status, u.netloc.split('.')[0], u.path[-45:]))
                del TRILHA[:-25]
        page.on('requestfailed', lambda r: _rede('FALHOU', r.url, (r.failure or '')[:40]))
        page.on('response', lambda r: _rede('HTTP', r.url, r.status) if r.status >= 400 else None)
        page.on('pageerror', lambda e: TRILHA.append('JSERRO %s' % str(e)[:80]))
        try:
            for n in numeros:
                n = ''.join(ch for ch in str(n) if ch.isdigit())
                if len(n) != 15:
                    saida.append({'numero': n, 'encontrado': False, 'erro': 'número fora do padrão (15 dígitos)', 'texto': f'{n}: número fora do padrão'})
                    continue
                if antes:
                    antes(n)
                try:
                    r = resumir(_consultar_um(page, n), hoje=hoje)
                    r.setdefault('numero', n)
                except LoginBloqueado as e:
                    r = {'numero': n, 'encontrado': False, 'bloqueado': True, 'erro': str(e), 'texto': f'Robô parado: {e}'}
                    saida.append(r)
                    if ao_concluir:
                        ao_concluir(n, r)
                    break  # sem login não adianta continuar
                except Exception as e:  # erro do portal: registra e segue
                    r = {'numero': n, 'encontrado': False, 'erro': f'{type(e).__name__}: {e}'[:1500], 'texto': f'{n}: erro na consulta ({type(e).__name__})'}
                saida.append(r)
                if ao_concluir:
                    ao_concluir(n, r)
                ctx.storage_state(path=SESSAO)  # guarda a sessão para não logar toda hora
                time.sleep(pausa)  # sem pressa: não sobrecarregar o portal
        finally:
            nav.close()
    return saida


if __name__ == '__main__':
    import sys
    nums = [a for a in sys.argv[1:] if not a.startswith('--')] or ['262500000214524']
    for r in consultar_lote(nums, headless='--ver' not in sys.argv):
        print(r['texto'], '\n')
