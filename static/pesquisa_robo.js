/* Pesquisa automática (robô do Expresso) – tela Recursos de Multa e Suspensão de CNH
   - painel "Novidades da pesquisa automática" no topo da aba
   - botão "Consultar agora" e resumo completo dentro do processo */
(function () {
  function esc(s) { return String(s == null ? '' : s).replace(/[&<>"]/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]; }); }
  function api(url, metodo) {
    return fetch(url, { method: metodo || 'GET', headers: { 'Content-Type': 'application/json' } })
      .then(function (r) { return r.json().then(function (j) { if (!r.ok) throw new Error(j.erro || 'Erro'); return j; }); });
  }
  function aviso(msg, tipo) { if (typeof showAlert === 'function') showAlert(msg, tipo || 'ok'); else alert(msg); }

  // ---------- painel de novidades ----------
  function caixa() {
    var b = document.getElementById('pr-novidades');
    if (b) return b;
    var fc = document.getElementById('fc-agenda'); if (!fc) return null;
    var wrap = fc.querySelector('.ag-wrap');
    b = document.createElement('div'); b.id = 'pr-novidades';
    b.style.cssText = 'display:none;margin:0 0 14px;border:1px solid var(--acc,#00d4aa);border-radius:12px;padding:12px 14px;background:var(--surf,#161920);color:var(--txt,#e8eaf0)';
    fc.insertBefore(b, wrap || fc.firstChild);
    return b;
  }
  var CSS_OK = false;
  function css() {
    if (CSS_OK) return; CSS_OK = true;
    var st = document.createElement('style');
    st.textContent =
      '#pr-novidades table{width:100%;border-collapse:collapse;font-size:12.5px}' +
      '#pr-novidades th{text-align:left;color:var(--mut,#6b7280);font-weight:600;padding:6px 6px;border-bottom:1px solid var(--bord,#2a2f3a);white-space:nowrap}' +
      '#pr-novidades td{padding:7px 6px;border-bottom:1px solid var(--bord,#2a2f3a);vertical-align:top}' +
      '#pr-novidades tr.pr-det td{background:var(--surf2,#1e2229);white-space:pre-line;color:var(--txt,#e8eaf0)}' +
      '.pr-chip{display:inline-block;padding:2px 7px;border-radius:999px;font-size:11.5px;font-weight:600;white-space:nowrap;margin:1px 0}' +
      '.pr-ok{background:rgba(0,212,170,.15);color:#00d4aa}.pr-ruim{background:rgba(255,71,87,.15);color:#ff6b78}' +
      '.pr-and{background:rgba(0,153,255,.15);color:#4db8ff}.pr-prazo{background:rgba(255,165,2,.18);color:#ffb733}' +
      '.pr-nada{color:var(--mut,#6b7280)}.pr-sub{color:var(--mut,#6b7280);font-size:11.5px}' +
      '#pr-novidades button{background:var(--surf2,#1e2229);color:var(--txt,#e8eaf0);border:1px solid var(--bord,#2a2f3a);border-radius:7px;padding:3px 8px;cursor:pointer;font-size:12px;margin:1px}';
    document.head.appendChild(st);
  }
  function dm(d) { return (d || '').slice(0, 5); }
  function fase(f) {
    if (!f) return '<span class="pr-nada">—</span>';
    if (f.lancado) {
      var r = ((f.resultado || '') + ' ' + (f.situacao || '')).toUpperCase(), cls = 'pr-and', txt = 'Em andamento';
      if (/INDEFERIDO|IMPROVIDO/.test(r)) { cls = 'pr-ruim'; txt = 'Indeferido'; }
      else if (/DEFERIDO|PROVIDO/.test(r)) { cls = 'pr-ok'; txt = 'Deferido'; }
      else if (/ARQUIVADO/.test(r)) { cls = 'pr-nada'; txt = 'Arquivado'; }
      return '<span class="pr-chip ' + cls + '">' + txt + '</span>' +
        (f.no_prazo === false ? ' <span class="pr-chip pr-ruim">fora do prazo</span>' : '') +
        '<div class="pr-sub">lançado ' + dm(f.data) + '</div>';
    }
    if (f.prazo_aberto) return '<span class="pr-chip pr-prazo">⏳ até ' + dm(f.limite) + '</span><div class="pr-sub">' + (f.dias === 0 ? 'vence hoje' : f.dias + ' dia(s)') + ' · não lançado</div>';
    return '<span class="pr-chip pr-ruim">✗ vencido ' + dm(f.limite) + '</span>';
  }
  function situ(x) {
    var s = (x.situacao || '').toUpperCase(), r = (x.resultado || '').toUpperCase();
    var cls = s === 'CANCELADO' ? 'pr-ruim' : s === 'ARQUIVADO' ? (r === 'DEFERIDO' ? 'pr-ok' : 'pr-nada') : 'pr-and';
    return s ? '<span class="pr-chip ' + cls + '">' + esc(s.charAt(0) + s.slice(1).toLowerCase()) + '</span>' : '';
  }
  window.prNovidades = function () {
    var b = caixa(); if (!b) return; css();
    api('/api/agenda/pesquisa/novidades').then(function (j) {
      var it = j.itens || [];
      if (!it.length) { b.style.display = 'none'; b.innerHTML = ''; return; }
      var nov = it.filter(function (x) { return x.pesq_novidade; }).length;
      var h = '<div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:8px;flex-wrap:wrap">' +
        '<b style="color:var(--txt,#e8eaf0)">🔎 Novidades da pesquisa automática (' + it.length + ')</b>' +
        (nov > 1 ? '<button type="button" onclick="prVistoTodos()">✓ Marcar todos como vistos</button>' : '') + '</div>' +
        '<div style="overflow-x:auto"><table><thead><tr><th>Cliente / processo</th><th>Situação</th><th>Defesa</th><th>JARI</th><th>CETRAN</th><th>Avisos</th><th></th></tr></thead><tbody>';
      it.forEach(function (x) {
        var F = {}; (x.fases || []).forEach(function (f) { F[f.fase] = f; });
        var erro = !x.pesq_novidade && x.pesq_erro;
        var av = (x.alertas || []).length ? '<span class="pr-chip pr-prazo" title="' + esc((x.alertas || []).join(' | ')) + '">⚠ ' + x.alertas.length + '</span> ' : '';
        if (x.diario) av += '<span class="pr-chip pr-nada" title="Publicação no Diário Oficial">📰 DO</span>';
        h += '<tr><td><b>' + esc(x.cliente_nome) + '</b><div class="pr-sub">' + esc(x.processo) + (x.os ? ' · OS ' + esc(x.os) : '') + ' · ' + esc(x.pesq_ultima || '') + '</div></td>' +
          (erro ? '<td colspan="5"><span class="pr-chip pr-ruim">⚠ erro</span> <span class="pr-sub">' + esc(x.pesq_erro).slice(0, 160) + '</span></td>'
                : '<td>' + situ(x) + '</td><td>' + fase(F['Defesa']) + '</td><td>' + fase(F['Recurso JARI']) + '</td><td>' + fase(F['Recurso CETRAN']) + '</td><td>' + (av || '<span class="pr-nada">—</span>') + '</td>') +
          '<td style="white-space:nowrap"><button type="button" onclick="prDet(' + x.id + ',this)">▸ Ver</button><button type="button" onclick="prAbrir(' + x.id + ')">Abrir</button>' +
          (x.pesq_novidade ? '<button type="button" title="Marcar como visto" onclick="prVisto(' + x.id + ')">✓</button>' : '') + '</td></tr>' +
          '<tr class="pr-det" id="pr-det-' + x.id + '" style="display:none"><td colspan="7">' + esc(erro ? x.pesq_erro : x.pesq_resultado) + '</td></tr>';
      });
      b.innerHTML = h + '</tbody></table></div>'; b.style.display = 'block';
    }).catch(function () { });
  };
  window.prDet = function (id, bt) {
    var r = document.getElementById('pr-det-' + id); if (!r) return;
    var ab = r.style.display === 'none'; r.style.display = ab ? 'table-row' : 'none'; bt.textContent = ab ? '▾ Fechar' : '▸ Ver';
  };
  window.prVistoTodos = function () {
    if (!confirm('Marcar todas as novidades como vistas?')) return;
    fetch('/api/agenda/pesquisa/visto-todos', { method: 'POST', headers: { 'Content-Type': 'application/json' } }).then(prNovidades);
  };
  // ---------- barra do robô (só admin): horário, ligar/desligar, rodar agora ----------
  function barra() {
    var b = document.getElementById('pr-robo');
    if (b) return b;
    var fc = document.getElementById('fc-agenda'); if (!fc) return null;
    b = document.createElement('div'); b.id = 'pr-robo';
    b.style.cssText = 'display:none;margin:0 0 10px;border:1px solid var(--bord,#2a2f3a);border-radius:12px;padding:10px 14px;background:var(--surf,#161920);color:var(--txt,#e8eaf0);font-size:13px';
    var nov = caixa();
    fc.insertBefore(b, nov || fc.firstChild);
    return b;
  }
  window.prRobo = function () {
    var b = barra(); if (!b) return;
    api('/api/agenda/pesquisa/config').then(function (c) {
      var rodando = c.online && /consultando|agendado/i.test(c.status || ''); var on = rodando ? '<span style="color:#00d4aa">● ' + esc(c.status) + '</span> · ' : '';
      b.innerHTML = '<div style="display:flex;flex-wrap:wrap;gap:10px;align-items:center">' +
        '<b style="color:var(--txt,#e8eaf0)">🤖 Robô Processos</b>' +
        '<span>Horário padrão</span><input type="time" id="pr-hora" value="' + esc(c.horario || '21:00') + '" style="width:110px">' +
        '<span>até</span><input type="number" id="pr-max" min="1" max="150" value="' + esc(c.maximo || 40) + '" style="width:70px"><span>processos</span>' +
        '<button type="button" class="btn-sm" onclick="prRoboSalvar()">Salvar</button>' +
        '<button type="button" class="btn-sm" onclick="prBotao()">🔖 Botão do Chrome</button>' +
        '</div><div id="pr-botao"></div><div style="margin-top:6px;color:var(--txt,#e8eaf0);opacity:.85">' + on +
        (c.ultima_rodada ? 'Última rodada: ' + esc(c.ultima_rodada) : 'Ainda não rodou') +
        (c.pedidos ? ' · ' + c.pedidos + ' consulta(s) pedida(s) esperando' : '') +
        '</div>';
      b.style.display = 'block';
    }).catch(function () { b.style.display = 'none'; });
  };
  window.prBotao = function () {
    api('/api/agenda/pesquisa/botao').then(function (j) {
      var d = document.getElementById('pr-botao');
      d.innerHTML = '<div style="margin-top:8px;padding:10px;border:1px dashed var(--acc,#0f766e);border-radius:10px">' +
        '<b>Arraste este botão para a barra de favoritos do Chrome:</b> ' +
        '<a id="pr-bm" style="display:inline-block;margin:6px 8px;padding:6px 12px;border-radius:8px;background:#0f766e;color:#fff;text-decoration:none;font-weight:600">🤖 Robô Processos</a>' +
        '<div style="font-size:12px;color:var(--mut,#6b7280)">Para usar: abra o Expresso em <b>Consultar Processo Detran (Protocolo)</b> já logado e clique no botão. ' +
        'Ele consulta a fila na sua aba e manda os resumos para cá. Não compartilhe este botão (ele tem a chave do robô).</div></div>';
      var a = document.getElementById('pr-bm'); a.href = j.bookmarklet;
      a.onclick = function (e) { e.preventDefault(); aviso('Arraste o botão para a barra de favoritos (não clique aqui).', 'err'); };
    }).catch(function (e) { aviso(e.message, 'err'); });
  };
  window.prRoboSalvar = function () {
    api2('/api/agenda/pesquisa/config', { horario: document.getElementById('pr-hora').value,
      maximo: document.getElementById('pr-max').value })
      .then(function () { aviso('✓ Salvo'); prRobo(); }).catch(function (e) { aviso(e.message, 'err'); });
  };
  window.prRoboAgora = function () {
    api2('/api/agenda/pesquisa/config', { rodar_agora: true })
      .then(function (c) { aviso(c.online ? 'Rodada pedida: o robô começa em até 2 minutos.' : 'Rodada pedida: começa quando o PC do robô ligar.'); prRobo(); })
      .catch(function (e) { aviso(e.message, 'err'); });
  };
  function api2(url, corpo) {
    return fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(corpo) })
      .then(function (r) { return r.json().then(function (j) { if (!r.ok) throw new Error(j.erro || 'Erro'); return j; }); });
  }

  window.prVisto = function (id) { api('/api/agenda/' + id + '/pesquisa/visto', 'POST').then(prNovidades).catch(function (e) { aviso(e.message, 'err'); }); };
  window.prAbrir = function (id) {
    if (typeof agEditar !== 'function' || !window.AG) { aviso('Abra a aba Recursos de Multa e Suspensão de CNH.', 'err'); return; }
    var abre = function () { agEditar(id); var f = document.querySelector('#fc-agenda .ag-form') || document.getElementById('fc-agenda'); if (f) f.scrollIntoView({ behavior: 'smooth' }); };
    if (AG.itens && AG.itens[id]) { abre(); return; }
    api('/api/agenda/' + id).then(function (reg) { AG.itens = AG.itens || {}; AG.itens[reg.id] = reg; abre(); })
      .catch(function (e) { aviso('Não consegui abrir: ' + e.message, 'err'); });
  };

  // ---------- dentro do processo ----------
  function resumoBox() {
    var r = document.getElementById('ag-pesq-res'); if (!r) return;
    r.style.whiteSpace = 'pre-line';
    if (!document.getElementById('pr-agora')) {
      var bt = document.createElement('button');
      bt.type = 'button'; bt.id = 'pr-agora'; bt.className = 'btn-sm';
      bt.style.cssText = 'margin-top:8px'; bt.textContent = '🔎 Consultar agora no Expresso';
      bt.onclick = prAgora;
      r.parentNode.insertBefore(bt, r.nextSibling);
    }
  }
  function prAgora() {
    var id = (document.getElementById('ag_id') || {}).value;
    if (!id) { aviso('Salve o processo antes de consultar.', 'err'); return; }
    var bt = document.getElementById('pr-agora'); bt.disabled = true; bt.textContent = 'Consultando…';
    api('/api/agenda/' + id + '/pesquisa/agora', 'POST').then(function (j) {
      aviso(j.msg || 'Consultando…');
      setTimeout(function () { bt.disabled = false; bt.textContent = '🔎 Consultar agora no Expresso'; recarregar(id); }, 150000);
    }).catch(function (e) { bt.disabled = false; bt.textContent = '🔎 Consultar agora no Expresso'; aviso(e.message, 'err'); });
  }
  function recarregar(id) {
    if (typeof agCarregar !== 'function') return;
    Promise.resolve(agCarregar()).then(function () {
      if (String((document.getElementById('ag_id') || {}).value) === String(id) && window.AG && AG.itens && AG.itens[id]) agEditar(id, true);
    });
  }

  // liga nas funções da tela sem mexer nelas
  function ligar() {
    if (typeof agCarregar === 'function' && !agCarregar.__pr) {
      var c0 = agCarregar;
      agCarregar = function () { var p = c0.apply(this, arguments); prNovidades(); prRobo(); return p; };
      agCarregar.__pr = true;
    }
    if (typeof agEditar === 'function' && !agEditar.__pr) {
      var e0 = agEditar;
      agEditar = function () { var x = e0.apply(this, arguments); resumoBox(); return x; };
      agEditar.__pr = true;
    }
    resumoBox();
    if (document.getElementById('fc-agenda')) { prNovidades(); prRobo(); }
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', ligar); else ligar();
})();
