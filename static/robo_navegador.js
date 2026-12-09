/* Robô Processos – roda na aba do Expresso (go.gov.br), no Chrome do Diego, com o login dele.
   Aberto pelo botão dos favoritos. Pega a fila no atpv-sistema, consulta um processo por vez
   nesta aba (como se fosse na mão) e devolve os dados ao sistema, que monta o resumo. */
(function () {
  if (window.__roboProc) { window.__roboProc.mostrar(); return; }
  var SIS = 'https://atpv-sistema.onrender.com';
  var me = document.currentScript || document.querySelector('script[data-token][src*="robo_navegador"]');
  var TOKEN = (me && me.getAttribute('data-token')) || '';
  var AJUSTE = (() => {
  // "Ajuste Expresso" (v3) embutido no robô.
  // O portal perde os dados que passa de uma tela para outra (o resultado da consulta
  // abre vazio ou mostra os dados de quem está logado). Este ajuste guarda esses dados
  // na navegação e devolve para a tela quando ela pede.
  let R = null;
  for (const e of document.querySelectorAll('*')) {
    const c = e.__ngContext__;
    if (Array.isArray(c)) {
      for (const v of c) {
        if (v && typeof v === 'object') {
          const r = v.router || v._router;
          if (r && typeof r.getCurrentNavigation === 'function') { R = r; break; }
        }
      }
    }
    if (R) break;
  }
  if (!R) return 'sem-roteador';
  const P = Object.getPrototypeOf(R);
  if (P.__fixExp3) return 'ja-ligado';
  const S = {};
  const sch = P.scheduleNavigation;
  P.scheduleNavigation = function (u, a, b, x, y) {
    try {
      if (x && x.state && Object.keys(x.state).length) {
        let p = this.serializeUrl(u).split('?')[0];
        if (p.charAt(0) !== '/') p = '/' + p;
        S[p] = x.state;
      }
    } catch (e) {}
    return sch.call(this, u, a, b, x, y);
  };
  const o = P.getCurrentNavigation;
  P.getCurrentNavigation = function () {
    const c = o.call(this);
    if (c) return c;
    const st = S[location.pathname];
    if (st) return { id: 0, extras: { state: st }, trigger: 'imperative', previousNavigation: null };
    if (/\/exibir-/.test(location.pathname)) {
      const l = this.lastSuccessfulNavigation;
      if (l && l.extras && l.extras.state) return l;
    }
    return c;
  };
  P.__fixExp3 = 1;
  return 'ligado';
});
  var EXTRATOR = (() => {
  // Lê a tela "Dados do processo" do Expresso e devolve os dados estruturados.
  const t = document.body.innerText;
  const i = t.indexOf('Dados do processo');
  if (i < 0) return null;
  let j = t.indexOf('\nTrâmites', i);
  if (j < 0) j = t.length;
  const s = t.slice(i, j).replace(/\r/g, '');
  const campo = (rot) => {
    const m = s.match(new RegExp(rot + ':?[ \\t]*(?:\\n[ \\t]*)*([^\\n]*)'));
    const v = m ? m[1].trim() : '';
    return /^(Observação|Notificações|Assunto|Data de cadastro|Situação|Resultado|Setor atual|Tipo de recurso)/.test(v) ? '' : v;
  };
  const secao = (a, b) => {
    const x = s.indexOf(a);
    if (x < 0) return '';
    const y = b ? s.indexOf(b, x + a.length) : -1;
    return s.slice(x + a.length, y < 0 ? s.length : y);
  };
  const linhas = (txt) => txt.split('\n')
    .filter(l => l.includes('\t'))
    .map(l => l.split('\t').map(c => c.trim()))
    .filter(c => c.some(x => /\d/.test(x)));
  const notificacoes = linhas(secao('Notificações', 'Andamentos do Processo'))
    .map(c => ({ data: c[0] || '', tipo: c[1] || '', limite: c[2] || '', ar: c[3] || '' }));
  const andamentos = linhas(secao('Andamentos do Processo', 'Informações Adicionais'))
    .map(c => ({ numero: c[0] || '', data: c[1] || '', assunto: c[2] || '', status: c[3] || '', resultado: c[4] || '' }));
  const info = secao('Informações Adicionais', null).replace(/\s+/g, ' ').trim();
  return {
    numero: campo('N.\\s*do Processo'),
    interessado: campo('Interessado'),
    assunto: campo('Assunto'),
    cadastro: campo('Data de cadastro'),
    situacao: campo('Situação'),
    resultado: campo('Resultado'),
    setor: campo('Setor atual'),
    notificacoes,
    andamentos,
    info: /não possui/i.test(info) ? '' : info.slice(0, 600)
  };
});
  var parar = false, rodando = false, timer = null;

  // ---------- painel ----------
  var box = document.createElement('div');
  box.style.cssText = 'position:fixed;right:16px;bottom:16px;z-index:2147483647;width:340px;max-width:calc(100vw - 32px);' +
    'background:#fff;color:#111;border:2px solid #0f766e;border-radius:14px;box-shadow:0 10px 30px rgba(0,0,0,.25);' +
    'font:13px/1.4 system-ui,Segoe UI,Arial;padding:12px 14px';
  box.innerHTML = '<div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px">' +
    '<b style="color:#0f766e">🤖 Robô Processos</b><span id="rp-x" style="cursor:pointer;font-size:18px">×</span></div>' +
    '<div id="rp-st" style="margin-bottom:8px">Pronto.</div>' +
    '<div id="rp-ctl" style="display:flex;gap:6px;flex-wrap:wrap;align-items:center">' +
    '<button id="rp-ja" style="background:#0f766e;color:#fff;border:0;border-radius:8px;padding:6px 10px;cursor:pointer">▶ Começar agora</button>' +
    '<span>ou às</span><input id="rp-h" type="time" value="21:00" style="width:90px">' +
    '<button id="rp-ag" style="border:1px solid #0f766e;color:#0f766e;background:#fff;border-radius:8px;padding:6px 10px;cursor:pointer">Agendar</button>' +
    '</div><div id="rp-log" style="margin-top:8px;max-height:160px;overflow:auto;font-size:12px;color:#374151"></div>';
  document.body.appendChild(box);
  var $ = function (id) { return box.querySelector('#' + id); };
  function st(t) { $('rp-st').innerHTML = t; }
  function log(t) { var d = document.createElement('div'); d.textContent = new Date().toLocaleTimeString('pt-BR').slice(0, 5) + '  ' + t; $('rp-log').prepend(d); }
  $('rp-x').onclick = function () { if (rodando && !confirm('Parar o robô?')) return; parar = true; clearTimeout(timer); box.remove(); delete window.__roboProc; };
  window.__roboProc = { mostrar: function () { box.style.display = 'block'; } };

  // ---------- sistema ----------
  function sis(metodo, caminho, corpo) {
    return fetch(SIS + caminho, { method: metodo, headers: { 'Content-Type': 'application/json', 'X-Pesq-Token': TOKEN },
      body: corpo ? JSON.stringify(corpo) : undefined, mode: 'cors' })
      .then(function (r) { return r.json().then(function (j) { if (!r.ok) throw new Error(j.erro || ('erro ' + r.status)); return j; }); });
  }
  function aviso(status, rodou) { return sis('POST', '/api/robo/pesquisa/config', rodou ? { status: status, rodou: rodou } : { status: status }).catch(function () { return {}; }); }

  // ---------- tela ----------
  var dorme = function (ms) { return new Promise(function (r) { setTimeout(r, ms); }); };
  function botao(txt) {
    return Array.prototype.find.call(document.querySelectorAll('button,a,[role=button]'), function (b) {
      return b.offsetParent !== null && b.innerText && b.innerText.trim().toLowerCase() === txt.toLowerCase();
    });
  }
  async function espera(fn, ms) { var t = Date.now(); while (Date.now() - t < ms) { var v = fn(); if (v) return v; await dorme(400); } return null; }
  function fechaAlerta() { var ok = botao('OK'); if (ok) { ok.click(); return true; } return false; }
  function precisaLogin() { return /Login necessário/i.test(document.body.innerText) || !!botao('Entrar com gov.br'); }

  var URL_MEUS = '/servicos-digitais/detran/consulta-de-processos/meus-processos';
  function roteador() {
    var els = document.querySelectorAll('*');
    for (var i = 0; i < els.length; i++) {
      var c = els[i].__ngContext__;
      if (Array.isArray(c)) for (var j = 0; j < c.length; j++) {
        var v = c[j]; if (v && typeof v === 'object') { var r = v.router || v._router; if (r && typeof r.navigateByUrl === 'function') return r; }
      }
    }
    return null;
  }
  function pronto() { return /meus-processos/.test(location.pathname) && botao('Realizar consulta'); }
  async function telaConsulta() {
    for (var k = 0; k < 4; k++) {
      fechaAlerta();
      if (pronto()) return true;
      if (precisaLogin()) throw new Error('O Expresso pediu login de novo. Entre e clique no botão outra vez.');
      var r = roteador();
      if (r) { try { r.navigateByUrl(URL_MEUS); } catch (e) {} }   // volta para a lista sem recarregar a página
      else if (/exibir-processo/.test(location.pathname)) history.back();
      else { var ac = botao('Acessar'); if (ac) ac.click(); }
      await espera(function () { fechaAlerta(); return pronto(); }, 15000);
    }
    if (pronto()) return true;
    throw new Error('Abra o "Consultar Processo Detran (Protocolo)" e clique no botão de novo.');
  }

  async function digita(campo, numero) {
    // 1º jeito: como se fosse colado/digitado (funciona com a máscara do campo)
    campo.focus(); campo.select();
    try { document.execCommand('insertText', false, numero); } catch (e) {}
    await dorme(300);
    if (campo.value.replace(/\D/g, '') === numero) return;
    // 2º jeito: tecla por tecla
    var set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
    campo.focus(); set.call(campo, ''); campo.dispatchEvent(new Event('input', { bubbles: true }));
    for (var i = 0; i < numero.length; i++) {
      campo.dispatchEvent(new KeyboardEvent('keydown', { key: numero[i], bubbles: true }));
      set.call(campo, campo.value + numero[i]);
      campo.dispatchEvent(new InputEvent('input', { bubbles: true, data: numero[i], inputType: 'insertText' }));
      campo.dispatchEvent(new KeyboardEvent('keyup', { key: numero[i], bubbles: true }));
      await dorme(40);
    }
    campo.dispatchEvent(new Event('change', { bubbles: true }));
    campo.dispatchEvent(new Event('blur', { bubbles: true }));
    await dorme(300);
    if (campo.value.replace(/\D/g, '') !== numero) throw new Error('Não consegui digitar o número no campo.');
  }

  async function consultaUm(numero) {
    if (!(await telaConsulta())) throw new Error('Tela de consulta não abriu.');
    try { AJUSTE(); } catch (e) {}
    botao('Realizar consulta').click();
    var campo = await espera(function () { var c = document.querySelector('input[placeholder="000000000000000"]'); return c && c.offsetParent !== null ? c : null; }, 10000);
    if (!campo) throw new Error('Campo do nº do processo não apareceu.');
    await digita(campo, numero);
    await dorme(600);
    var achou = null;
    for (var k = 0; k < 4 && !achou; k++) {
      var b = botao('Consultar'); if (b) b.click();
      achou = await espera(function () {
        if (/exibir-processo/.test(location.pathname) && /N.\s*do Processo/i.test(document.body.innerText)) return 'ok';
        if (/Processo não encontrado|não foram encontrados/i.test(document.body.innerText) && !/exibir-processo/.test(location.pathname)) return 'nao';
        return null;
      }, 8000);
    }
    if (achou !== 'ok') { fechaAlerta(); return null; }
    await dorme(800);
    var d = EXTRATOR();
    if (d && !d.numero) d.numero = numero;
    return d;
  }

  // ---------- rodada ----------
  async function rodar() {
    if (rodando) return;
    rodando = true; parar = false;
    $('rp-ctl').innerHTML = '<button id="rp-p" style="border:1px solid #b91c1c;color:#b91c1c;background:#fff;border-radius:8px;padding:6px 10px;cursor:pointer">■ Parar</button>';
    $('rp-p').onclick = function () { parar = true; st('Parando depois deste processo…'); };
    var ok = 0, er = 0;
    try {
      st('Pegando a lista no sistema…');
      var cfg = await sis('GET', '/api/robo/pesquisa/config');
      var fila = (await sis('GET', '/api/robo/pesquisa/fila?limite=' + (cfg.maximo || 40))).itens || [];
      if (!fila.length) { st('✔ Nada para consultar hoje.'); log('Fila vazia.'); await aviso('Chrome: nada para consultar', new Date().toLocaleString('pt-BR').slice(0, 17)); return; }
      var nums = {}; fila.forEach(function (it) { (nums[it.numero] = nums[it.numero] || []).push(it); });
      var lista = Object.keys(nums), i = 0;
      for (; i < lista.length && !parar; i++) {
        var n = lista[i], cli = nums[n][0].cliente || '';
        st('Consultando ' + (i + 1) + ' de ' + lista.length + ': <b>' + n + '</b> ' + cli);
        aviso('Chrome consultando ' + (i + 1) + ' de ' + lista.length);
        var corpo;
        try {
          var d = await consultaUm(n);
          corpo = { dados: d };
          log(n + ': ' + (d ? 'ok' : 'não encontrado'));
          ok++;
        } catch (e) {
          corpo = { erro: String(e.message || e).slice(0, 400) };
          log(n + ': ' + corpo.erro); er++;
          if (/login|Abra o/.test(corpo.erro)) { parar = true; }
        }
        for (var j = 0; j < nums[n].length; j++) {
          try { await sis('POST', '/api/robo/pesquisa/' + nums[n][j].id + '/dados', corpo); } catch (e2) { log('Não gravou no sistema: ' + e2.message); }
        }
        await dorme(3000);
      }
      var fim = new Date().toLocaleString('pt-BR').slice(0, 17) + ' – ' + ok + ' ok, ' + er + ' com erro (pelo Chrome)';
      await aviso('última rodada ' + fim, fim);
      st((parar ? '■ Parado. ' : '✔ Terminou. ') + ok + ' consultado(s), ' + er + ' com erro. Os resumos já estão no sistema.');
    } catch (e) {
      st('⚠ ' + (e.message || e)); log('ERRO: ' + (e.message || e));
    } finally {
      rodando = false;
      $('rp-ctl').innerHTML = '<button id="rp-ja" style="background:#0f766e;color:#fff;border:0;border-radius:8px;padding:6px 10px;cursor:pointer">▶ Rodar de novo</button>';
      $('rp-ja').onclick = rodar;
    }
  }

  function agendar() {
    var h = $('rp-h').value || '21:00', p = h.split(':'), agora = new Date(), alvo = new Date();
    alvo.setHours(+p[0], +p[1], 0, 0);
    if (alvo <= agora) alvo.setDate(alvo.getDate() + 1);
    clearTimeout(timer);
    timer = setTimeout(rodar, alvo - agora);
    st('⏰ Agendado para ' + h + (alvo.getDate() !== agora.getDate() ? ' de amanhã' : '') + '. Deixe esta aba aberta e o PC ligado.');
    aviso('Chrome agendado para ' + h);
  }

  $('rp-ja').onclick = rodar;
  $('rp-ag').onclick = agendar;
  if (!TOKEN) { st('⚠ Botão sem chave. Pegue o botão de novo no sistema.'); return; }
  sis('GET', '/api/robo/pesquisa/config').then(function (c) {
    if (c.horario) $('rp-h').value = c.horario;
    st('Pronto. ' + (c.pedidos ? c.pedidos + ' consulta(s) pedida(s) esperando. ' : '') + 'Clique em começar ou agende.');
  }).catch(function (e) { st('⚠ Sistema não respondeu: ' + e.message); });
})();
