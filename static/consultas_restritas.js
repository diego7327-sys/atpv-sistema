/* consultas_restritas.js - dentro da aba CONSULTAS: sub-aba "Consultas restritas" (API FetchBrasil).
   Usada só quando as outras APIs não resolverem. Admin e funcionários (lojas não veem).            */
(function () {
  var CAT = [], rodando = false;
  function $(id) { return document.getElementById(id); }
  function esc(s) { return String(s == null ? '' : s).replace(/[&<>"]/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]; }); }
  function brl(n) { return 'R$ ' + Number(n || 0).toFixed(2).replace('.', ','); }
  function api(url, metodo, corpo) {
    return fetch(url, { method: metodo || 'GET', credentials: 'same-origin',
      headers: corpo ? { 'Content-Type': 'application/json' } : {}, body: corpo ? JSON.stringify(corpo) : undefined })
      .then(function (r) { return r.json(); });
  }
  function atual() { var k = $('rs-api').value; for (var i = 0; i < CAT.length; i++) if (CAT[i].api === k) return CAT[i]; return null; }

  function montar() {
    var barra = document.querySelector('#fc-consultas .em-barra');
    var tela = $('fc-consultas');
    if (!barra || !tela) return false;
    if ($('rs-sec')) return true;
    var bt = document.createElement('button');
    bt.setAttribute('data-s', 'restritas'); bt.textContent = '🔒 Consultas restritas';
    barra.appendChild(bt);
    var sec = document.createElement('div'); sec.id = 'rs-sec'; sec.style.display = 'none';
    sec.innerHTML =
      '<style>.rs-res{border:1px solid var(--acc);border-radius:10px;padding:12px 14px;margin-top:12px;background:var(--surf2)}' +
      '.rs-res table{width:100%;border-collapse:collapse;font-size:12.5px}.rs-res td{padding:3px 6px;border-bottom:1px solid var(--brd,rgba(255,255,255,.08));vertical-align:top}' +
      '.rs-res td.k{color:var(--mut);white-space:nowrap;width:1%}.rs-res td.v{font-family:var(--mono);word-break:break-word}</style>' +
      '<div class="fb"><div class="fb-title">🔒 Consultas restritas · FetchBrasil — usar só quando as outras consultas não resolverem</div>' +
      '<div id="rs-aviso" style="font-size:12.5px;margin-bottom:10px;color:var(--warn)"></div>' +
      '<div class="ll-linha">' +
      '<div class="fg" style="margin:0;flex:2;min-width:280px"><label>Consulta</label><select id="rs-api"></select></div>' +
      '<div class="fg" style="margin:0;min-width:180px"><label id="rs-vlab">Placa</label><input id="rs-valor" maxlength="20" style="font-family:var(--mono);font-size:17px;text-transform:uppercase"></div>' +
      '</div><div class="ll-linha" style="margin-top:8px">' +
      '<div class="fg" id="rs-xbox" style="margin:0;flex:1;min-width:220px;display:none"><label>Parâmetros extras</label><input id="rs-extra" placeholder="ex.: numero_atpve=251680425235193"></div>' +
      '<div class="fg" style="margin:0;flex:2;min-width:220px"><label>Motivo</label><input id="rs-motivo" maxlength="200" placeholder="ex.: OS 1234 · cliente Fulano · API Full não trouxe"></div>' +
      '<button class="btn-main" id="rs-btn" style="height:42px">Consultar</button></div>' +
      '<div style="font-size:11px;color:var(--mut);margin-top:8px">Dados pessoais: uso só para o serviço informado no motivo. Não repassar a terceiros. A consulta fica registrada.</div>' +
      '<div id="rs-msg" style="margin-top:12px;font-size:13px;min-height:18px"></div><div id="rs-out"></div></div>' +
      '<div class="fb"><div class="fb-title">📋 Colar resposta da FetchBrasil (consulta feita no painel deles)</div>' +
      '<div style="font-size:12px;color:var(--mut);margin-bottom:8px">Copie todo o texto que o painel devolveu (o que começa com <b>{</b>) e cole aqui. Não faz consulta nem gasta crédito: só transforma o texto em PDF.</div>' +
      '<textarea id="rs-cola" rows="5" spellcheck="false" placeholder="Cole aqui o JSON da FetchBrasil…" style="width:100%;box-sizing:border-box;font-family:var(--mono);font-size:11.5px;resize:vertical"></textarea>' +
      '<div class="ll-linha" style="margin-top:8px"><button class="btn-main" id="rs-cola-btn" style="height:38px">📄 Gerar PDF</button>' +
      '<button id="rs-cola-limpa" style="height:38px">Limpar</button></div>' +
      '<div id="rs-cola-msg" style="margin-top:10px;font-size:13px;min-height:18px"></div><div id="rs-cola-out"></div></div>' +
      '<div class="fb"><div class="fb-title">Consultas restritas de hoje</div>' +
      '<div style="overflow:auto"><table class="ll-tab"><thead><tr><th>Hora</th><th>Consulta</th><th>Valor</th><th>Motivo</th><th>Resultado</th><th class="ll-quem">Quem</th><th>Custo</th><th></th></tr></thead>' +
      '<tbody id="rs-lista"></tbody></table></div></div>' +
      '<div class="fb"><div class="fb-title">📚 Histórico das consultas restritas</div>' +
      '<div class="ll-linha" style="margin-bottom:10px">' +
      '<div class="fg" style="margin:0"><label>Dia</label><input type="date" id="rs-h-dia"></div>' +
      '<div class="fg" style="margin:0"><label>Mês</label><input type="month" id="rs-h-mes"></div>' +
      '<div class="fg" style="margin:0"><label>Placa / CPF / chassi</label><input id="rs-h-valor" maxlength="20" style="width:170px;text-transform:uppercase"></div>' +
      '<div class="fg rs-adm" style="margin:0;display:none"><label>Funcionário</label><select id="rs-h-func"><option value="">Todos</option></select></div>' +
      '<button class="btn-main" id="rs-h-btn" style="height:38px">Buscar</button></div>' +
      '<div id="rs-h-resumo" style="font-size:12px;color:var(--mut);margin-bottom:6px">Escolha o dia, o mês ou o valor e clique em Buscar.</div>' +
      '<div style="overflow:auto"><table class="ll-tab"><thead><tr><th>Data</th><th>Consulta</th><th>Valor</th><th>Motivo</th><th>Resultado</th><th class="ll-quem">Quem</th><th>Custo</th><th></th></tr></thead>' +
      '<tbody id="rs-hist"></tbody></table></div></div>';
    tela.appendChild(sec);

    bt.addEventListener('click', function () {
      barra.querySelectorAll('button').forEach(function (o) { o.classList.toggle('on', o === bt); });
      Array.prototype.forEach.call(tela.children, function (s) { if (s !== sec && s !== barra && s.id && /sec/.test(s.id)) s.style.display = 'none'; });
      ['ll-sec-laudo', 'em-sec', 'cpf-sec', 'cv-sec'].forEach(function (id) { var s = $(id); if (s) s.style.display = 'none'; });
      sec.style.display = '';
      catalogo(); lista(); funcs();
    });
    function ligarOutros() {
      barra.querySelectorAll('button').forEach(function (b) {
        if (b !== bt && !b._rs) { b._rs = 1; b.addEventListener('click', function () { sec.style.display = 'none'; }); }
      });
    }
    ligarOutros();
    new MutationObserver(ligarOutros).observe(barra, { childList: true });

    $('rs-api').addEventListener('change', trocou);
    $('rs-valor').addEventListener('input', function () { this.value = this.value.toUpperCase(); });
    $('rs-motivo').addEventListener('keydown', function (e) { if (e.key === 'Enter') consultar(); });
    $('rs-btn').onclick = consultar;
    $('rs-h-btn').onclick = historico;
    $('rs-h-func').addEventListener('change', historico);
    $('rs-h-dia').addEventListener('change', function () { if (this.value) $('rs-h-mes').value = ''; });
    $('rs-h-mes').addEventListener('change', function () { if (this.value) $('rs-h-dia').value = ''; });
    $('rs-cola-btn').onclick = colar;
    $('rs-cola-limpa').onclick = function () {
      $('rs-cola').value = ''; $('rs-cola-msg').innerHTML = ''; $('rs-cola-out').innerHTML = '';
      if (urlCola) { URL.revokeObjectURL(urlCola); urlCola = null; }
    };
    return true;
  }

  // ---- Colar resposta do painel da FetchBrasil → PDF (tudo no navegador) ----
  var urlCola = null;
  function acharPdf(o) {
    if (typeof o === 'string') {
      var s = o.replace(/\s+/g, '');
      return (s.length > 1000 && /^JVBER/.test(s)) ? s : null;
    }
    if (o && typeof o === 'object') {
      var ks = Object.keys(o);
      ks.sort(function (a, b) { return (/pdf/i.test(b) ? 1 : 0) - (/pdf/i.test(a) ? 1 : 0); });
      for (var i = 0; i < ks.length; i++) { var r = acharPdf(o[ks[i]]); if (r) return r; }
    }
    return null;
  }
  function colar() {
    var m = $('rs-cola-msg'), out = $('rs-cola-out'), t = $('rs-cola').value.trim();
    out.innerHTML = '';
    if (urlCola) { URL.revokeObjectURL(urlCola); urlCola = null; }
    if (!t) { m.innerHTML = '<span style="color:var(--warn)">Cole o texto da FetchBrasil primeiro.</span>'; return; }
    var i = t.indexOf('{'), f = t.lastIndexOf('}'), j;
    try { j = JSON.parse(i >= 0 && f > i ? t.slice(i, f + 1) : t); }
    catch (e) { m.innerHTML = '<span style="color:var(--err,#e55)">✗ O texto não está completo. Copie tudo, do primeiro <b>{</b> até o último <b>}</b>.</span>'; return; }
    var ac = j.api_central || {};
    if (ac.success === false) { m.innerHTML = '<span style="color:var(--err,#e55)">✗ A FetchBrasil não trouxe o documento: ' + esc(ac.message || ac.error || 'sem detalhe') + '</span>'; return; }
    var b64 = acharPdf(j);
    var nome = ((ac.api_utilizada || 'consulta') + '_' + (ac.query_fornecida || '')).replace(/[^A-Za-z0-9_-]+/g, '_').replace(/_+$/, '');
    var dados = achatar(j, '', []).filter(function (c) { return !/^JVBER/.test(c[1]) || c[1].length < 200; }).slice(0, 400);
    var h = '<div class="rs-res"><div style="font-weight:700;margin-bottom:8px">' + esc(ac.api_utilizada || 'Resposta') + (ac.query_fornecida ? ' · ' + esc(ac.query_fornecida) : '');
    if (b64) {
      var bin;
      try { bin = atob(b64); } catch (e) { m.innerHTML = '<span style="color:var(--err,#e55)">✗ O PDF dentro do texto está cortado. Copie de novo, completo.</span>'; return; }
      var bytes = new Uint8Array(bin.length);
      for (var k = 0; k < bin.length; k++) bytes[k] = bin.charCodeAt(k);
      urlCola = URL.createObjectURL(new Blob([bytes], { type: 'application/pdf' }));
      h += ' · <a href="' + urlCola + '" target="_blank" style="color:var(--acc)">📄 abrir PDF</a>' +
        ' · <a href="' + urlCola + '" download="' + esc(nome) + '.pdf" style="color:var(--acc)">⬇ baixar PDF</a>';
      m.innerHTML = '<span class="ll-ok">PDF gerado</span> <span style="color:var(--mut);font-size:12px">(' + Math.round(bytes.length / 1024) + ' KB · não fica salvo no histórico)</span>';
      window.open(urlCola, '_blank');
    } else {
      m.innerHTML = '<span style="color:var(--warn)">Essa resposta não tem PDF — mostrando os dados abaixo.</span>';
    }
    h += '</div>' + (dados.length ? '<table>' + dados.map(function (c) { return '<tr><td class="k">' + esc(c[0]) + '</td><td class="v">' + esc(c[1]) + '</td></tr>'; }).join('') + '</table>' : '');
    out.innerHTML = h + '</div>';
  }

  function catalogo() {
    if (CAT.length) return;
    api('/api/restritas/catalogo').then(function (j) {
      if (!j.ok) return;
      CAT = j.itens;
      $('rs-aviso').textContent = j.configurado ? '' : '⚠ Token da FetchBrasil não configurado no Render (FETCHBRASIL_TOKEN). As consultas ainda não funcionam.';
      var grupos = {}, ordem = [];
      CAT.forEach(function (c) { if (!grupos[c.grupo]) { grupos[c.grupo] = []; ordem.push(c.grupo); } grupos[c.grupo].push(c); });
      $('rs-api').innerHTML = ordem.map(function (g) {
        return '<optgroup label="' + esc(g) + '">' + grupos[g].map(function (c) {
          return '<option value="' + esc(c.api) + '">' + esc(c.nome) + ' — ' + brl(c.preco) + '</option>';
        }).join('') + '</optgroup>';
      }).join('');
      var go = CAT.filter(function (c) { return c.api === 'CRLV-GO'; })[0];
      if (go) $('rs-api').value = go.api;
      trocou();
    }).catch(function () {});
  }
  function trocou() {
    var c = atual(); if (!c) return;
    $('rs-vlab').textContent = c.param_txt;
    $('rs-valor').placeholder = { placa: 'ABC1D23', chassi: '9BW...', renavam: '00000000000', cpf: 'só números', documento: 'CPF ou CNPJ', motor: 'nº do motor', auto: 'nº do auto' }[c.param] || '';
    var temX = /extra/i.test(c.nome);
    $('rs-xbox').style.display = temX ? '' : 'none';
    if (!temX) $('rs-extra').value = '';
    $('rs-btn').textContent = 'Consultar (' + brl(c.preco) + ')';
  }

  var funcsOk = false;
  function funcs() {
    if (funcsOk) return;
    api('/api/consultas/funcionarios').then(function (j) {
      if (!j || !j.ok) return;
      funcsOk = true;
      document.querySelectorAll('.rs-adm').forEach(function (e) { e.style.display = ''; });
      $('rs-h-func').innerHTML = '<option value="">Todos</option>' + j.funcionarios.map(function (n) { return '<option>' + esc(n) + '</option>'; }).join('');
    }).catch(function () {});
  }
  function msg(t, tipo) {
    var m = $('rs-msg'); if (!m) return;
    m.style.color = tipo === 'erro' ? 'var(--red)' : tipo === 'ok' ? 'var(--acc)' : tipo === 'warn' ? 'var(--warn)' : 'var(--txt)';
    m.innerHTML = t;
  }

  function consultar() {
    if (rodando) return;
    var c = atual(); if (!c) { msg('Escolha a consulta.', 'erro'); return; }
    var valor = $('rs-valor').value.trim(), motivo = $('rs-motivo').value.trim();
    if (!valor) { msg('Digite ' + c.param_txt.toLowerCase() + '.', 'erro'); $('rs-valor').focus(); return; }
    if (motivo.length < 3) { msg('Informe o motivo da consulta.', 'erro'); $('rs-motivo').focus(); return; }
    if (!confirm('Consulta restrita: ' + c.nome + '\n' + c.param_txt + ': ' + valor + '\nCusto ' + brl(c.preco) + ' (FetchBrasil).')) return;
    rodando = true; $('rs-btn').disabled = true; $('rs-out').innerHTML = '';
    msg('⏳ Consultando ' + esc(c.nome) + '...');
    api('/api/restritas', 'POST', { api: c.api, valor: valor, extra: $('rs-xbox').style.display === 'none' ? '' : $('rs-extra').value, motivo: motivo }).then(function (j) {
      if (!j.ok) throw new Error(j.erro || 'erro');
      if (j.repetida) msg('Essa mesma consulta foi feita há poucos minutos — abrindo o resultado (não cobrou de novo).', 'warn');
      acompanhar(j.id, 0);
    }).catch(function (e) { fim(); msg('✗ ' + esc(e.message), 'erro'); });
  }
  function acompanhar(id, n) {
    api('/api/restritas/' + id).then(function (j) {
      if (j.status === 'ok') { fim(); lista(); msg('✓ Consulta pronta.', 'ok'); mostrar(j); }
      else if (j.status === 'erro') { fim(); lista(); msg('✗ Não consultou: ' + esc(j.erro), 'erro'); }
      else if (n > 60) { fim(); msg('Está demorando. Veja na lista abaixo daqui a pouco (não consulte de novo para não pagar duas vezes).', 'warn'); }
      else setTimeout(function () { acompanhar(id, n + 1); }, 3000);
    }).catch(function () { setTimeout(function () { acompanhar(id, n + 1); }, 4000); });
  }
  function fim() { rodando = false; var b = $('rs-btn'); if (b) b.disabled = false; }

  function achatar(o, pre, out) {
    if (o === null || o === undefined || o === '') return out;
    if (Array.isArray(o)) { o.forEach(function (x, i) { achatar(x, pre + '[' + (i + 1) + ']', out); }); return out; }
    if (typeof o === 'object') { Object.keys(o).forEach(function (k) { if (k !== 'api_central') achatar(o[k], pre ? pre + ' › ' + k : k, out); }); return out; }
    out.push([pre, String(o)]); return out;
  }
  function mostrar(j) {
    var campos = achatar(j.resultado, '', []).slice(0, 400);
    var h = '<div class="rs-res"><div style="font-weight:700;margin-bottom:8px">' + esc(j.nome) + ' · ' + esc(j.valor) +
      (j.tem_pdf ? ' · <a href="/restritas/' + j.id + '.pdf" target="_blank" style="color:var(--acc)">📄 abrir PDF</a>' : '') +
      ' · <a href="/restritas/' + j.id + '.json" target="_blank" style="color:var(--mut)">JSON completo</a></div>';
    h += campos.length ? '<table>' + campos.map(function (c) { return '<tr><td class="k">' + esc(c[0]) + '</td><td class="v">' + esc(c[1]) + '</td></tr>'; }).join('') + '</table>'
      : '<div style="color:var(--mut)">A consulta não trouxe dados.</div>';
    $('rs-out').innerHTML = h + '</div>';
    if (j.tem_pdf) window.open('/restritas/' + j.id + '.pdf', '_blank');
  }

  function linhas(itens, soHora) {
    return itens.map(function (r) {
      var d = soHora ? (r.criado || '').slice(11, 16) : (r.criado || '').replace(/^(\d{4})-(\d{2})-(\d{2}) (\d{2}:\d{2}).*/, '$3/$2/$1 $4');
      var res = r.status === 'ok' ? '<span class="ll-ok">PRONTA</span>'
        : r.status === 'erro' ? '<span class="ll-er" title="' + esc(r.erro) + '">não consultou</span>' : '⏳ consultando';
      var ab = r.status === 'ok' ? '<a href="#" data-rs="' + r.id + '" style="color:var(--acc)">ver</a>' +
        (r.tem_pdf ? ' · <a href="/restritas/' + r.id + '.pdf" target="_blank" style="color:var(--acc)">PDF</a>' : '') : '';
      return '<tr><td>' + d + '</td><td style="font-size:12px">' + esc(r.nome) + '</td><td style="font-family:var(--mono)">' + esc(r.valor) +
        (r.extra ? '<div style="font-size:10.5px;color:var(--mut)">' + esc(r.extra) + '</div>' : '') + '</td>' +
        '<td style="font-size:12px">' + esc(r.motivo || '') + '</td><td>' + res +
        (r.status === 'erro' ? '<div style="font-size:11px;color:var(--mut)">' + esc(r.erro).slice(0, 120) + '</div>' : '') +
        '</td><td class="ll-quem">' + esc(r.usuario || '') + '</td><td>' + esc(r.status === 'ok' ? r.custo : '') + '</td><td style="white-space:nowrap">' + ab + '</td></tr>';
    }).join('');
  }
  function ligar(tb) {
    $(tb).querySelectorAll('a[data-rs]').forEach(function (a) {
      a.onclick = function (e) {
        e.preventDefault();
        api('/api/restritas/' + a.getAttribute('data-rs')).then(function (j) {
          if (j.ok) { mostrar(j); window.scrollTo({ top: $('rs-sec').offsetTop, behavior: 'smooth' }); }
        });
      };
    });
  }
  function quem(tb, admin) { var t = $(tb); if (t) t.closest('table').querySelectorAll('.ll-quem').forEach(function (c) { c.style.display = admin ? '' : 'none'; }); }
  function lista() {
    api('/api/restritas').then(function (j) {
      var it = j.itens || [];
      $('rs-lista').innerHTML = it.length ? linhas(it, true) : '<tr><td colspan="8" style="color:var(--mut)">Nenhuma consulta restrita hoje.</td></tr>';
      quem('rs-lista', j.admin); ligar('rs-lista');
    }).catch(function () {});
  }
  function historico() {
    var q = [], dia = $('rs-h-dia').value, mes = $('rs-h-mes').value, v = $('rs-h-valor').value.trim();
    if (dia) q.push('dia=' + dia);
    if (mes) q.push('mes=' + mes);
    if (v) q.push('valor=' + encodeURIComponent(v));
    if ($('rs-h-func').value) q.push('usuario=' + encodeURIComponent($('rs-h-func').value));
    if (!q.length) { $('rs-h-resumo').textContent = 'Escolha o dia, o mês ou o valor.'; return; }
    api('/api/restritas?' + q.join('&')).then(function (j) {
      var it = j.itens || [], ok = it.filter(function (r) { return r.status === 'ok'; }).length;
      $('rs-h-resumo').innerHTML = '<b>' + it.length + '</b> pedido(s) · <b>' + ok + '</b> pronta(s) · custo total <b>' + brl(j.total_custo) + '</b>' +
        (window.ccPorUsuario ? window.ccPorUsuario(j.por_usuario, 'consulta(s)') : '');
      $('rs-hist').innerHTML = it.length ? linhas(it, false) : '<tr><td colspan="8" style="color:var(--mut)">Nada encontrado.</td></tr>';
      quem('rs-hist', j.admin); ligar('rs-hist');
    });
  }

  var tent = 0;
  (function esperar() { if (!montar() && tent++ < 80) setTimeout(esperar, 250); })();
})();
