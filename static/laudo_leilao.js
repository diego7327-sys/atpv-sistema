/* laudo_leilao.js - aba CONSULTAS (laudo de leilão pela placa).
   Cria o botão "Consultas" no menu e a tela, sem mexer no resto do sistema.
   O nome do pacote só aparece aqui dentro; o laudo do cliente não mostra.        */
(function () {
  var PACOTES = [
    { id: 'simples', nome: 'Simples', custo: '≈ R$ 13,20', ativo: true,
      itens: 'Leilão com score · indício de sinistro · monta indicada · FIPE' },
    { id: 'compra_segura', nome: 'Compra Segura', custo: '≈ R$ 23,70', ativo: true,
      itens: 'Simples + CSV · situação no Detran · gravame · roubo/furto · recall · débitos' },
    { id: 'premium', nome: 'Premium', custo: '≈ R$ 28,70', ativo: true,
      itens: 'Compra Segura + histórico de proprietários + fotos do leilão (quando a base tiver)' }
  ];
  var escolhido = 'simples', rodando = false;

  function $(id) { return document.getElementById(id); }
  function esc(s) { return String(s == null ? '' : s).replace(/[&<>"]/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]; }); }
  function api(url, metodo, corpo) {
    return fetch(url, { method: metodo || 'GET', credentials: 'same-origin',
      headers: corpo ? { 'Content-Type': 'application/json' } : {}, body: corpo ? JSON.stringify(corpo) : undefined })
      .then(function (r) { return r.json(); });
  }

  function montar() {
    if ($('fc-consultas')) return;
    // botão no menu, depois de "Relatórios"
    var rel = document.querySelector('.modbtn[data-mod="relatorios"]');
    if (!rel) return;
    var bt = document.createElement('button');
    bt.className = 'modbtn'; bt.setAttribute('data-mod', 'consultas');
    bt.innerHTML = '<span class="mod-ico">🔎</span> Consultas';
    bt.onclick = function () { modulo('consultas'); llLista(); setTimeout(function () { $('ll-placa').focus(); }, 50); };
    rel.parentNode.insertBefore(bt, rel.nextSibling);

    // tela
    var irmao = $('fc-relatorios');
    var tela = document.createElement('div');
    tela.id = 'fc-consultas'; tela.className = 'ftc fields';
    var cards = PACOTES.map(function (p) {
      return '<div class="ll-card' + (p.ativo ? '' : ' off') + (p.id === escolhido ? ' on' : '') + '" data-p="' + p.id + '">' +
        '<div class="ll-n">' + p.nome + (p.ativo ? '' : ' <span class="ll-tag">em preparação</span>') + '</div>' +
        '<div class="ll-i">' + p.itens + '</div><div class="ll-c">Custo ' + p.custo + '</div></div>';
    }).join('');
    tela.innerHTML =
      '<style>' +
      '.ll-cards{display:grid;grid-template-columns:repeat(3,1fr);gap:12px;margin:6px 0 16px}' +
      '@media(max-width:800px){.ll-cards{grid-template-columns:1fr}}' +
      '.ll-card{border:1px solid var(--bord);border-radius:10px;padding:14px;cursor:pointer;background:var(--surf2);transition:border-color .15s}' +
      '.ll-card.on{border-color:var(--acc);box-shadow:0 0 0 1px var(--acc) inset}' +
      '.ll-card.off{opacity:.45;cursor:not-allowed}' +
      '.ll-n{font-weight:700;font-size:15px;margin-bottom:6px}.ll-i{font-size:12px;color:var(--mut);line-height:1.45}' +
      '.ll-c{font-size:11px;margin-top:8px;color:var(--acc);font-family:var(--mono)}' +
      '.ll-tag{font-size:10px;font-weight:600;background:var(--warn);color:#000;border-radius:4px;padding:1px 6px;margin-left:4px}' +
      '.ll-linha{display:flex;flex-wrap:wrap;gap:12px;align-items:flex-end}' +
      '#ll-placa{font-family:var(--mono);font-size:20px!important;letter-spacing:.12em;text-transform:uppercase;width:180px!important}' +
      '#ll-msg{margin-top:12px;font-size:13px;min-height:18px}' +
      '.ll-tab{width:100%;border-collapse:collapse;font-size:12.5px}.ll-tab td,.ll-tab th{padding:7px 8px;border-bottom:1px solid var(--bord);text-align:left}' +
      '.ll-tab th{font-size:10px;text-transform:uppercase;letter-spacing:.08em;color:var(--mut)}' +
      '.ll-ok{color:var(--acc)}.ll-er{color:var(--red)}.ll-al{color:var(--red);font-weight:700}' +
      '</style>' +
      '<div class="fb"><div class="fb-title">🔎 Consultas · Laudo de leilão</div>' +
      '<div class="ll-cards">' + cards + '</div>' +
      '<div class="ll-linha">' +
      '<div class="fg" style="margin:0"><label>Placa</label><input id="ll-placa" maxlength="8" placeholder="ABC1D23" autocomplete="off"></div>' +
      '<button class="btn-main" id="ll-btn" style="height:44px">Consultar</button>' +
      '<label style="display:flex;gap:6px;align-items:center;font-size:12px;color:var(--mut);cursor:pointer">' +
      '<input type="checkbox" id="ll-teste"> Modo teste (grátis, dados fictícios)</label>' +
      '</div><div id="ll-msg"></div></div>' +
      '<div class="fb"><div class="fb-title">Consultas de hoje</div>' +
      '<div style="overflow:auto"><table class="ll-tab"><thead><tr><th>Hora</th><th>Placa</th><th>Pacote</th><th>Resultado</th><th class="ll-quem">Quem</th><th>Custo</th><th></th></tr></thead>' +
      '<tbody id="ll-lista"><tr><td colspan="7">Carregando...</td></tr></tbody></table></div></div>' +
      '<div class="fb"><div class="fb-title">📚 Histórico de consultas (ficam guardadas com data e hora)</div>' +
      '<div class="ll-linha" style="margin-bottom:10px">' +
      '<div class="fg" style="margin:0"><label>Dia</label><input type="date" id="ll-h-dia"></div>' +
      '<div class="fg" style="margin:0"><label>Mês</label><input type="month" id="ll-h-mes"></div>' +
      '<div class="fg" style="margin:0"><label>Placa</label><input id="ll-h-placa" maxlength="8" placeholder="ABC1D23" style="text-transform:uppercase;width:130px"></div>' +
      '<div class="fg ll-adm" style="margin:0;display:none"><label>Funcionário</label><select id="ll-h-func"><option value="">Todos</option></select></div>' +
      '<button class="btn-main" id="ll-h-btn" style="height:38px">Buscar</button>' +
      '<button class="btn-sec" id="ll-h-limpa" style="height:38px">Limpar</button>' +
      '</div><div id="ll-h-resumo" style="font-size:12px;color:var(--mut);margin-bottom:6px">Escolha o dia, o mês ou a placa e clique em Buscar.</div>' +
      '<div style="overflow:auto"><table class="ll-tab"><thead><tr><th>Data</th><th>Placa</th><th>Pacote</th><th>Resultado</th><th class="ll-quem">Quem</th><th>Custo</th><th></th></tr></thead>' +
      '<tbody id="ll-hist"></tbody></table></div></div>';
    if (irmao && irmao.parentNode) irmao.parentNode.insertBefore(tela, irmao.nextSibling);
    else document.querySelector('.app').appendChild(tela);

    tela.querySelectorAll('.ll-card').forEach(function (c) {
      c.onclick = function () {
        var p = PACOTES.filter(function (x) { return x.id === c.getAttribute('data-p'); })[0];
        if (!p.ativo) { msg('O pacote ' + p.nome + ' ainda está em preparação.', 'warn'); return; }
        escolhido = p.id;
        tela.querySelectorAll('.ll-card').forEach(function (o) { o.classList.toggle('on', o === c); });
      };
    });
    $('ll-btn').onclick = consultar;
    $('ll-h-btn').onclick = llHistorico;
    $('ll-h-func').addEventListener('change', llHistorico);
    ccFuncs();
    $('ll-h-limpa').onclick = function () { $('ll-h-dia').value = ''; $('ll-h-mes').value = ''; $('ll-h-placa').value = '';
      $('ll-hist').innerHTML = ''; $('ll-h-resumo').textContent = 'Escolha o dia, o mês ou a placa e clique em Buscar.'; };
    $('ll-h-dia').addEventListener('change', function () { if (this.value) $('ll-h-mes').value = ''; });
    $('ll-h-mes').addEventListener('change', function () { if (this.value) $('ll-h-dia').value = ''; });
    $('ll-h-placa').addEventListener('keydown', function (e) { if (e.key === 'Enter') llHistorico(); });
    $('ll-placa').addEventListener('keydown', function (e) { if (e.key === 'Enter') consultar(); });
    $('ll-placa').addEventListener('input', function () { this.value = this.value.toUpperCase().replace(/[^A-Z0-9]/g, ''); });
  }

  function msg(t, tipo) {
    var m = $('ll-msg'); if (!m) return;
    m.style.color = tipo === 'erro' ? 'var(--red)' : tipo === 'ok' ? 'var(--acc)' : tipo === 'warn' ? 'var(--warn)' : 'var(--txt)';
    m.innerHTML = t;
  }

  function consultar() {
    if (rodando) return;
    var placa = $('ll-placa').value.toUpperCase().replace(/[^A-Z0-9]/g, '');
    var teste = $('ll-teste').checked;
    if (!/^[A-Z]{3}[0-9][A-Z0-9][0-9]{2}$/.test(placa)) { msg('Placa inválida.', 'erro'); return; }
    var p = PACOTES.filter(function (x) { return x.id === escolhido; })[0];
    if (!teste && !confirm('Consultar a placa ' + placa + ' no pacote ' + p.nome + '?\nCusto ' + p.custo + ' de crédito das APIs.')) return;
    rodando = true; $('ll-btn').disabled = true;
    msg('⏳ Consultando ' + placa + '... pode levar até 1 minuto.');
    api('/api/laudo-leilao', 'POST', { placa: placa, pacote: escolhido, teste: teste }).then(function (j) {
      if (!j.ok) throw new Error(j.erro || 'erro');
      if (j.repetida) msg('Essa placa já foi consultada há poucos minutos — abrindo o mesmo laudo (não cobrou de novo).', 'warn');
      acompanhar(j.id, 0);
    }).catch(function (e) { fim(); msg('✗ ' + esc(e.message), 'erro'); });
  }

  function acompanhar(id, n) {
    api('/api/laudo-leilao/' + id).then(function (j) {
      if (j.status === 'ok') {
        fim(); llLista();
        msg('✓ Laudo pronto: <b>' + esc(j.resultado) + '</b> — <a href="/laudo-leilao/' + id + '" target="_blank" style="color:var(--acc)">abrir laudo</a>', 'ok');
        window.open('/laudo-leilao/' + id, '_blank');
      } else if (j.status === 'erro') {
        fim(); llLista(); msg('✗ ' + esc(j.erro), 'erro');
      } else if (n > 60) {
        fim(); msg('A consulta está demorando. Veja na lista abaixo em alguns minutos (não consulte de novo para não pagar duas vezes).', 'warn');
      } else setTimeout(function () { acompanhar(id, n + 1); }, 3000);
    }).catch(function () { setTimeout(function () { acompanhar(id, n + 1); }, 4000); });
  }
  function fim() { rodando = false; var b = $('ll-btn'); if (b) b.disabled = false; }

  var NOMES = { simples: 'Simples', compra_segura: 'Compra Segura', premium: 'Premium' };
  function brl(n) { return 'R$ ' + Number(n || 0).toFixed(2).replace('.', ','); }
  function linhas(itens, soHora) {
    return itens.map(function (r) {
      var d = soHora ? (r.criado || '').slice(11, 16)
        : (r.criado || '').replace(/^(\d{4})-(\d{2})-(\d{2}) (\d{2}:\d{2}).*/, '$3/$2/$1 $4');
      var res = r.status === 'ok' ? '<span class="' + (/CONSTA LEIL|SINISTRO/.test(r.resultado) ? 'll-al' : 'll-ok') + '">' + esc(r.resultado) + '</span>'
        : r.status === 'erro' ? '<span class="ll-er" title="' + esc(r.erro) + '">erro — não emitido</span>' : '⏳ processando';
      var ab = r.status === 'ok' ? '<a href="/laudo-leilao/' + r.id + '" target="_blank" style="color:var(--acc)">abrir</a>' : '';
      var custo = r.teste ? '—' : esc(r.custo ? (/^R\$/.test(r.custo) ? r.custo : brl(String(r.custo).replace(',', '.'))) : '');
      return '<tr><td>' + d + '</td><td style="font-family:var(--mono)">' + esc(r.placa) + '</td><td>' + (NOMES[r.pacote] || esc(r.pacote)) +
        (r.teste ? ' <span class="ll-tag">teste</span>' : '') + '</td><td>' + res + '</td><td class="ll-quem">' + esc(r.usuario || '') + '</td><td>' + custo + '</td><td>' + ab + '</td></tr>';
    }).join('');
  }

  function llLista() {
    api('/api/laudo-leilao').then(function (j) {
      var tb = $('ll-lista'); if (!tb) return;
      if (!j.itens || !j.itens.length) { tb.innerHTML = '<tr><td colspan="7" style="color:var(--mut)">Nenhuma consulta hoje.</td></tr>'; return; }
      tb.innerHTML = linhas(j.itens, true);
      ccQuem('ll-lista', j.admin);
    }).catch(function () {});
  }

  function llHistorico() {
    var q = [], dia = $('ll-h-dia').value, mes = $('ll-h-mes').value,
        placa = $('ll-h-placa').value.toUpperCase().replace(/[^A-Z0-9]/g, '');
    if (dia) q.push('dia=' + dia);
    if (mes) q.push('mes=' + mes);
    if (placa) q.push('placa=' + placa);
    if ($('ll-h-func').value) q.push('usuario=' + encodeURIComponent($('ll-h-func').value));
    if (!q.length) { $('ll-h-resumo').textContent = 'Escolha o dia, o mês ou a placa.'; return; }
    $('ll-h-resumo').textContent = 'Buscando...';
    api('/api/laudo-leilao?' + q.join('&')).then(function (j) {
      var it = j.itens || [];
      var ok = it.filter(function (r) { return r.status === 'ok' && !r.teste; }).length;
      $('ll-h-resumo').innerHTML = '<b>' + it.length + '</b> consulta(s) encontrada(s) · <b>' + ok + '</b> laudo(s) emitido(s) · custo total <b>' + brl(j.total_custo) + '</b>' +
        (it.length >= 500 ? ' (mostrando as 500 mais recentes)' : '') + ccPorUsuario(j.por_usuario, 'laudo(s)');
      $('ll-hist').innerHTML = it.length ? linhas(it, false) : '<tr><td colspan="7" style="color:var(--mut)">Nada encontrado.</td></tr>';
      ccQuem('ll-hist', j.admin);
    }).catch(function () { $('ll-h-resumo').textContent = 'Erro ao buscar.'; });
  }
  window.llLista = llLista;

  // ── "Quem fez": só o admin vê (o servidor nem manda o nome para os outros) ──
  function ccQuem(tbodyId, admin) {
    var tb = $(tbodyId); if (!tb) return;
    var tab = tb.closest('table');
    tab.querySelectorAll('.ll-quem').forEach(function (c) { c.style.display = admin ? '' : 'none'; });
  }
  function ccPorUsuario(por, rotulo) {
    if (!por) return '';
    var nomes = Object.keys(por).sort(function (a, b) { return por[b].qtd - por[a].qtd; });
    if (!nomes.length) return '';
    return '<div style="margin-top:6px;display:flex;flex-wrap:wrap;gap:8px">' + nomes.map(function (n) {
      return '<span style="border:1px solid var(--bord);border-radius:6px;padding:3px 9px;background:var(--surf2)">👤 <b>' + esc(n) + '</b>: ' +
        por[n].qtd + ' ' + rotulo + ' · ' + brl(por[n].custo) + '</span>';
    }).join('') + '</div>';
  }
  function ccFuncs() {
    api('/api/consultas/funcionarios').then(function (j) {
      if (!j || !j.ok) return;
      document.querySelectorAll('.ll-adm').forEach(function (e) { e.style.display = ''; });
      ['ll-h-func', 'em-h-func'].forEach(function (id) {
        var s = $(id); if (!s) return;
        s.innerHTML = '<option value="">Todos</option>' + j.funcionarios.map(function (n) { return '<option>' + esc(n) + '</option>'; }).join('');
      });
    }).catch(function () {});
  }
  window.ccQuem = ccQuem; window.ccPorUsuario = ccPorUsuario; window.ccFuncs = ccFuncs;

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', montar); else montar();
})();
