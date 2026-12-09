"""Resumo do processo consultado no Expresso (Consultar Processo Detran - Protocolo).

Recebe o dicionário lido da tela (extrator.js) e devolve:
  - situação geral (em andamento / arquivado / cancelado + resultado)
  - Defesa, JARI e CETRAN: lançado? nº, data, situação/resultado; se não lançado, o prazo (aberto ou vencido)
  - publicações no Diário Oficial
  - alertas de prazo curto
"""
from datetime import date, timedelta

FERIADOS = {date(*d) for d in [
    (2024, 1, 1), (2024, 2, 12), (2024, 2, 13), (2024, 3, 29), (2024, 4, 21), (2024, 5, 1), (2024, 5, 30),
    (2024, 9, 7), (2024, 10, 12), (2024, 11, 2), (2024, 11, 15), (2024, 11, 20), (2024, 12, 25),
    (2025, 1, 1), (2025, 3, 3), (2025, 3, 4), (2025, 4, 18), (2025, 4, 21), (2025, 5, 1), (2025, 6, 19),
    (2025, 9, 7), (2025, 10, 12), (2025, 11, 2), (2025, 11, 15), (2025, 11, 20), (2025, 12, 25),
    (2026, 1, 1), (2026, 2, 16), (2026, 2, 17), (2026, 4, 3), (2026, 4, 21), (2026, 5, 1), (2026, 6, 4),
    (2026, 9, 7), (2026, 10, 12), (2026, 11, 2), (2026, 11, 15), (2026, 11, 20), (2026, 12, 25),
    (2027, 1, 1), (2027, 2, 8), (2027, 2, 9), (2027, 3, 26), (2027, 4, 21), (2027, 5, 1), (2027, 5, 27),
    (2027, 9, 7), (2027, 10, 12), (2027, 11, 2), (2027, 11, 15), (2027, 11, 20), (2027, 12, 25),
]}

ALERTA_DIAS = 15  # prazo aberto com até X dias vira alerta


def dia_util(d):
    while d.weekday() >= 5 or d in FERIADOS:
        d += timedelta(days=1)
    return d


def ler_data(s):
    try:
        d, m, a = (int(x) for x in s.strip().split('/'))
        return date(a, m, d)
    except Exception:
        return None


def fmt(d):
    return d.strftime('%d/%m/%Y') if d else '-'


def corrigir_data(texto, limite):
    """O portal mostra algumas datas como mês/dia. Escolhe a leitura coerente com o limite."""
    try:
        a, b, ano = (int(x) for x in texto.split('/'))
    except Exception:
        return None, False
    cand = []
    for dd, mm, inv in ((a, b, False), (b, a, True)):
        try:
            cand.append((date(ano, mm, dd), inv))
        except ValueError:
            pass
    if not cand:
        return None, False
    if not limite:
        return cand[0]
    ok = [c for c in cand if 0 <= (limite - c[0]).days <= 130]
    if ok:
        ok.sort(key=lambda c: abs((limite - c[0]).days - 55))
        return ok[0]
    return cand[0]


def tipo_notificacao(t):
    t = t.upper()
    if 'INSTAURACAO' in t:
        return 'INST'
    if 'APLICACAO DE PENALIDADE' in t:
        return 'PEN'
    if 'RECURSO JARI' in t:
        return 'JARI_RES'
    return 'OUTRA'


def tipo_peticao(t):
    t = t.upper()
    if 'CETRAN' in t:
        return 'CETRAN'
    if 'JARI' in t:
        return 'JARI'
    if 'DEFESA' in t:
        return 'DEFESA'
    return 'OUTRO'


FASES = [
    # (notificação que abre o prazo, petição que responde, nome)
    ('INST', 'DEFESA', 'Defesa'),
    ('PEN', 'JARI', 'Recurso JARI'),
    ('JARI_RES', 'CETRAN', 'Recurso CETRAN'),
]


def lanc(fase):
    return 'LANÇADA' if fase.startswith('Defesa') else 'LANÇADO'


def faltam(d):
    return 'vence hoje' if d == 0 else ('falta 1 dia' if d == 1 else f'faltam {d} dias')


def resumir(dados, hoje=None):
    hoje = hoje or date.today()
    if not dados:
        return {'encontrado': False, 'texto': 'Processo não encontrado no Expresso.', 'alertas': []}

    notifs = []
    for n in dados.get('notificacoes', []):
        lim = ler_data(n.get('limite', ''))
        d, inv = corrigir_data(n.get('data', ''), lim)
        ar = n.get('ar', '')
        notifs.append({
            'tipo': tipo_notificacao(n.get('tipo', '')), 'descricao': n.get('tipo', ''),
            'data': d, 'data_invertida_no_portal': inv, 'limite': lim,
            'diario_oficial': 'DIARIO OFICIAL' in ar.upper(), 'ar': ar,
        })
    peticoes = []
    for a in dados.get('andamentos', []):
        peticoes.append({
            'tipo': tipo_peticao(a.get('assunto', '')), 'numero': a.get('numero', ''),
            'data': ler_data(a.get('data', '')), 'assunto': a.get('assunto', ''),
            'situacao': a.get('status', ''), 'resultado': a.get('resultado', ''),
        })

    situacao = (dados.get('situacao') or '').upper()
    resultado = (dados.get('resultado') or '').upper()
    assunto = (dados.get('assunto') or '').upper()
    eh_peticao = tipo_peticao(assunto) in ('DEFESA', 'JARI', 'CETRAN') and not assunto.startswith('PROCESSO')

    fases, alertas = [], []
    if not eh_peticao and situacao != 'CANCELADO':
        for k_not, k_pet, nome in FASES:
            ns = [n for n in notifs if n['tipo'] == k_not and n['limite']]
            ps = sorted([p for p in peticoes if p['tipo'] == k_pet and p['data']], key=lambda p: p['data'])
            if not ns and not ps:
                continue
            lim = max(n['limite'] for n in ns) if ns else None
            lim_u = dia_util(lim) if lim else None
            f = {'fase': nome, 'limite': fmt(lim), 'limite_util': fmt(lim_u)}
            if ps:
                p = ps[0]
                f.update(lancado=True, numero=p['numero'], data=fmt(p['data']),
                         situacao=p['situacao'], resultado=p['resultado'],
                         no_prazo=(lim_u is None or p['data'] <= lim_u))
            else:
                aberto = lim_u is not None and lim_u >= hoje
                f.update(lancado=False, prazo_aberto=aberto,
                         dias=(lim_u - hoje).days if aberto else None)
                if aberto and f['dias'] <= ALERTA_DIAS:
                    alertas.append(f"{nome} vence em {fmt(lim)} ({faltam(f['dias'])}) e não foi {lanc(nome).lower()}")
            fases.append(f)

    do = [{'notificacao': n['descricao'], 'data': fmt(n['data']), 'limite': fmt(n['limite'])}
          for n in notifs if n['diario_oficial']]

    # ---- texto resumido ----
    L = [f"Processo {dados.get('numero')} – {dados.get('interessado')}",
         f"{dados.get('assunto')}",
         f"Situação: {situacao or '-'} | Resultado: {resultado or '-'} | Setor: {dados.get('setor') or '-'}"]
    if situacao == 'CANCELADO':
        L.append('Processo CANCELADO pelo DETRAN – não há prazo a cumprir.')
    for f in fases:
        if f['lancado']:
            ok = 'no prazo' if f['no_prazo'] else f"FORA DO PRAZO (limite {f['limite']})"
            L.append(f"{f['fase']}: {lanc(f['fase'])} nº {f['numero']} em {f['data']} ({ok}) – {f['situacao']} / {f['resultado']}")
        elif f['prazo_aberto']:
            L.append(f"{f['fase']}: NÃO {lanc(f['fase'])} – prazo até {f['limite']} ({faltam(f['dias'])})")
        else:
            L.append(f"{f['fase']}: NÃO {lanc(f['fase'])} – prazo VENCIDO em {f['limite']}")
    for d in do:
        L.append(f"Diário Oficial: {d['notificacao'].title()} publicada em {d['data']} (limite {d['limite']})")
    for a in alertas:
        L.append(f"⚠ {a}")

    return {
        'encontrado': True, 'numero': dados.get('numero'), 'interessado': dados.get('interessado'),
        'assunto': dados.get('assunto'), 'situacao': situacao, 'resultado': resultado,
        'setor': dados.get('setor'), 'fases': fases, 'diario_oficial': do, 'alertas': alertas,
        'texto': '\n'.join(L),
    }
