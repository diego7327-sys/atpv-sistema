"""Robô da Pesquisa Automática – roda no PC do escritório (Windows).

Por que no PC: o portal do Estado (Expresso) recusa acesso vindo de servidor de fora do Brasil.

O que faz, sozinho, enquanto o PC estiver ligado:
  - a cada 2 minutos avisa o sistema (atpv-sistema) que está ligado e pergunta se há trabalho;
  - "Consultar agora" de um processo  -> consulta esse processo na hora;
  - "Rodar agora" ou o horário que você escolheu na tela (ex.: 21:00) -> roda a fila do dia;
  - entra no Expresso pelo ID Goiás (CPF + senha), liga o Ajuste Expresso, consulta e
    devolve o resumo (Defesa / JARI / CETRAN, prazos, Diário Oficial) para o sistema.

Uso:
  python robo_local.py --configurar   (1ª vez: pede CPF, senha do ID Goiás e a chave do robô)
  pythonw robo_local.py               (roda escondido; o INSTALAR.bat já deixa no início do Windows)
  python robo_local.py --agora        (roda a fila uma vez, mostrando na tela)
  python robo_local.py --ver          (igual, com o navegador aparecendo)

Senha e chave ficam guardadas só neste PC, protegidas pelo Windows (DPAPI) – só o seu usuário
do Windows consegue abrir. Nada vai para o GitHub.
"""
import base64
import ctypes
import getpass
import json
import os
import socket
import sys
import time
import traceback
import urllib.request
from ctypes import wintypes
from datetime import datetime
from pathlib import Path

PASTA = Path(os.environ.get('APPDATA') or Path.home()) / 'RoboPesquisa'
PASTA.mkdir(parents=True, exist_ok=True)
ARQ_CFG = PASTA / 'config.json'
ARQ_LOG = PASTA / 'robo.log'
ARQ_ESTADO = PASTA / 'estado.json'
URL_PADRAO = 'https://atpv-sistema.onrender.com'
INTERVALO = 120  # segundos entre os avisos ao sistema


# ---------------- proteção da senha (Windows DPAPI) ----------------
class _BLOB(ctypes.Structure):
    _fields_ = [('cbData', wintypes.DWORD), ('pbData', ctypes.POINTER(ctypes.c_char))]


def _dpapi(dados, proteger):
    if os.name != 'nt':  # fora do Windows (teste): só base64
        return dados
    entrada = _BLOB(len(dados), ctypes.cast(ctypes.create_string_buffer(dados, len(dados)), ctypes.POINTER(ctypes.c_char)))
    saida = _BLOB()
    f = ctypes.windll.crypt32.CryptProtectData if proteger else ctypes.windll.crypt32.CryptUnprotectData
    if not f(ctypes.byref(entrada), None, None, None, None, 0, ctypes.byref(saida)):
        raise RuntimeError('Windows não conseguiu proteger/abrir a senha.')
    try:
        return ctypes.string_at(saida.pbData, saida.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(saida.pbData)


def _guarda(txt):
    return base64.b64encode(_dpapi(txt.encode('utf-8'), True)).decode()


def _abre(txt):
    return _dpapi(base64.b64decode(txt), False).decode('utf-8')


# ---------------- configuração ----------------
def configurar():
    print('=== Robô da Pesquisa Automática – configuração ===')
    cfg = ler_cfg(silencioso=True) or {}
    url = input(f'Endereço do sistema [{cfg.get("url") or URL_PADRAO}]: ').strip() or cfg.get('url') or URL_PADRAO
    cpf = input('CPF do ID Goiás (só números): ').strip()
    cpf = ''.join(c for c in cpf if c.isdigit())
    senha = getpass.getpass('Senha do ID Goiás (não aparece ao digitar): ')
    chave = input('Chave do robô (cole o ROBO_API_KEY do Render e aperte Enter): ').strip()
    faltou = [n for n, ok in (('CPF com 11 números', len(cpf) == 11), ('senha', bool(senha)), ('chave', bool(chave))) if not ok]
    if faltou:
        print('Faltou: %s. Rode de novo.' % ', '.join(faltou))
        sys.exit(1)
    ARQ_CFG.write_text(json.dumps({'url': url.rstrip('/'), 'cpf': _guarda(cpf), 'senha': _guarda(senha),
                                   'chave': _guarda(chave)}, indent=1), encoding='utf-8')
    try:
        os.chmod(ARQ_CFG, 0o600)  # só o dono lê
    except Exception:
        pass
    if os.name != 'nt':
        os.system('clear')  # tira a chave da tela
    print('Configuração salva (só o administrador do servidor lê o arquivo).')
    try:
        j = sistema(ler_cfg(), 'GET', '/api/robo/pesquisa/config?status=configurado')
        print('Sistema respondeu OK. Horário marcado na tela: %s' % j.get('horario'))
    except Exception as e:
        print('ATENÇÃO: o sistema não aceitou a chave ou está fora do ar: %s' % e)


def ler_cfg(silencioso=False):
    if not ARQ_CFG.exists():
        if silencioso:
            return None
        raise SystemExit('Robô não configurado. Rode: python robo_local.py --configurar')
    c = json.loads(ARQ_CFG.read_text(encoding='utf-8'))
    return {'url': c['url'], 'cpf': _abre(c['cpf']), 'senha': _abre(c['senha']), 'chave': _abre(c['chave'])}


def log(msg):
    linha = '%s  %s' % (datetime.now().strftime('%d/%m/%Y %H:%M:%S'), msg)
    try:
        if ARQ_LOG.exists() and ARQ_LOG.stat().st_size > 2_000_000:
            ARQ_LOG.replace(PASTA / 'robo_antigo.log')
        with open(ARQ_LOG, 'a', encoding='utf-8') as f:
            f.write(linha + '\n')
    except Exception:
        pass
    if sys.stdout:
        try:
            print(linha, flush=True)
        except Exception:
            pass


def estado():
    try:
        return json.loads(ARQ_ESTADO.read_text(encoding='utf-8'))
    except Exception:
        return {}


def salva_estado(e):
    ARQ_ESTADO.write_text(json.dumps(e), encoding='utf-8')


# ---------------- conversa com o sistema ----------------
def sistema(cfg, metodo, caminho, corpo=None, timeout=60):
    dados = json.dumps(corpo).encode('utf-8') if corpo is not None else None
    req = urllib.request.Request(cfg['url'] + caminho, method=metodo, data=dados,
                                 headers={'X-Api-Key': cfg['chave'], 'Content-Type': 'application/json',
                                          'Accept': 'application/json', 'User-Agent': 'RoboPesquisaPC/1.0'})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode('utf-8') or '{}')


def aviso(cfg, status, rodou=None):
    corpo = {'status': status}
    if rodou:
        corpo['rodou'] = rodou
    return sistema(cfg, 'POST', '/api/robo/pesquisa/config', corpo)


# ---------------- rodada ----------------
def rodar(cfg, so_pedidos=False, limite=40, mostrar=False):
    os.environ['GOVBR_CPF'] = cfg['cpf']
    os.environ['GOVBR_SENHA'] = cfg['senha']
    os.environ['GOVBR_SESSAO'] = str(PASTA / 'sessao_expresso.json')
    from consulta_protocolo import consultar_lote  # noqa: E402

    caminho = '/api/robo/pesquisa/fila?limite=%d%s' % (limite, '&so_pedidos=1' if so_pedidos else '')
    itens = sistema(cfg, 'GET', caminho).get('itens') or []
    if not itens:
        log('Nada para consultar (%s).' % ('pedidos' if so_pedidos else 'fila do dia'))
        return 0, 0
    por_numero = {}
    for it in itens:
        por_numero.setdefault(str(it['numero']), []).append(it['id'])
    log('Início: %d processo(s) (%s)' % (len(por_numero), 'pedidos' if so_pedidos else 'fila do dia'))
    feitos = {'ok': 0, 'erro': 0}

    def antes(numero):
        try:
            aviso(cfg, 'consultando %s (%d de %d)' % (numero, feitos['ok'] + feitos['erro'] + 1, len(por_numero)))
        except Exception:
            pass

    def ao_concluir(numero, r):
        feitos['ok' if r.get('encontrado') or not r.get('erro') else 'erro'] += 1
        log('%s: %s' % (numero, 'ok' if r.get('encontrado') else (r.get('erro') or 'não encontrado')[:300]))
        for aid in por_numero.get(numero, []):
            try:
                sistema(cfg, 'POST', '/api/robo/pesquisa/%s' % aid, r)
            except Exception as e:
                log('Não consegui gravar %s no sistema: %s' % (numero, e))

    consultar_lote(list(por_numero), headless=not mostrar, pausa=3.0, antes=antes, ao_concluir=ao_concluir,
                   hoje=datetime.now().date())
    log('Fim: %d ok, %d com erro' % (feitos['ok'], feitos['erro']))
    return feitos['ok'], feitos['erro']


def passou_do_horario(horario, agora):
    try:
        h, m = (int(x) for x in (horario or '21:00').split(':'))
    except ValueError:
        h, m = 21, 0
    return (agora.hour, agora.minute) >= (h, m)


def laco():
    trava = socket.socket()
    try:
        trava.bind(('127.0.0.1', 47611))  # impede 2 robôs ao mesmo tempo
    except OSError:
        log('Já existe um robô rodando neste PC. Saindo.')
        return
    log('Robô ligado. Pasta: %s' % PASTA)
    status = 'ligado, aguardando'
    while True:
        try:
            cfg = ler_cfg()  # relê sempre (se trocar a senha, vale na hora)
            c = aviso(cfg, status)
            e = estado()
            agora = datetime.now()
            hoje = agora.strftime('%Y-%m-%d')
            if c.get('pedidos'):
                ok, er = rodar(cfg, so_pedidos=True)
                status = 'consultas pedidas feitas às %s (%d ok, %d erro)' % (datetime.now().strftime('%H:%M'), ok, er)
            elif c.get('rodar_agora') or (c.get('ativo') and e.get('ultima_rodada') != hoje
                                          and passou_do_horario(c.get('horario'), agora)):
                motivo = 'rodar agora' if c.get('rodar_agora') else 'horário %s' % c.get('horario')
                aviso(cfg, 'rodada começou (%s)' % motivo)
                ok, er = rodar(cfg, limite=int(c.get('maximo') or 40))
                e['ultima_rodada'] = hoje
                salva_estado(e)
                fim = '%s – %d ok, %d com erro' % (datetime.now().strftime('%d/%m/%Y %H:%M'), ok, er)
                status = 'última rodada ' + fim
                aviso(cfg, status, rodou=fim)
        except Exception as ex:
            status = 'erro: %s' % str(ex)[:200]
            log('ERRO: %s\n%s' % (ex, traceback.format_exc()[-1500:]))
        time.sleep(INTERVALO)


if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).parent))
    if '--configurar' in sys.argv:
        configurar()
    elif '--agora' in sys.argv or '--ver' in sys.argv:
        c = ler_cfg()
        rodar(c, limite=int(sistema(c, 'GET', '/api/robo/pesquisa/config').get('maximo') or 40), mostrar='--ver' in sys.argv)
    else:
        laco()
