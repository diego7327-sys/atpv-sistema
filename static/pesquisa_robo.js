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
    b.style.cssText = 'display:none;margin:0 0 14px;border:1px solid var(--acc,#2563eb);border-radius:12px;padding:12px 14px;background:var(--card,#fff)';
    fc.insertBefore(b, wrap || fc.firstChild);
    return b;
  }
  window.prNovidades = function () {
    var b = caixa(); if (!b) return;
    api('/api/agenda/pesquisa/novidades').then(function (j) {
      var it = j.itens || [];
      if (!it.length) { b.style.display = 'none'; b.innerHTML = ''; return; }
      var h = '<div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:8px">' +
        '<b>🔎 Novidades da pesquisa automática (' + it.length + ')</b></div>';
      it.forEach(function (x) {
        var erro = !x.pesq_novidade && x.pesq_erro;
        h += '<div style="border-top:1px solid var(--bd,#e5e7eb);padding:8px 0">' +
          '<div style="display:flex;justify-content:space-between;gap:8px;flex-wrap:wrap">' +
          '<span><b>' + esc(x.cliente_nome) + '</b> · ' + esc(x.processo) + (x.os ? ' · OS ' + esc(x.os) : '') +
          ' <span style="color:var(--mut,#6b7280);font-size:12px">' + esc(x.pesq_ultima) + '</span></span>' +
          '<span style="display:flex;gap:6px">' +
          '<button type="button" class="btn-sm" onclick="prAbrir(' + x.id + ')">Abrir</button>' +
          (x.pesq_novidade ? '<button type="button" class="btn-sm" onclick="prVisto(' + x.id + ')">✓ Visto</button>' : '') +
          '</span></div>' +
          '<div style="white-space:pre-line;font-size:12.5px;margin-top:4px;' + (erro ? 'color:var(--red,#dc2626)' : '') + '">' +
          esc(erro ? '⚠ ' + x.pesq_erro : x.pesq_resultado) + '</div></div>';
      });
      b.innerHTML = h; b.style.display = 'block';
    }).catch(function () { });
  };
  // ---------- barra do robô (só admin): horário, ligar/desligar, rodar agora ----------
  function barra() {
    var b = document.getElementById('pr-robo');
    if (b) return b;
    var fc = document.getElementById('fc-agenda'); if (!fc) return null;
    b = document.createElement('div'); b.id = 'pr-robo';
    b.style.cssText = 'display:none;margin:0 0 10px;border:1px solid var(--bd,#e5e7eb);border-radius:12px;padding:10px 14px;background:var(--card,#fff);font-size:13px';
    var nov = caixa();
    fc.insertBefore(b, nov || fc.firstChild);
    return b;
  }
  window.prRobo = function () {
    var b = barra(); if (!b) return;
    api('/api/agenda/pesquisa/config').then(function (c) {
      var on = c.online ? '<span style="color:#16a34a">● Robô rodando agora</span> · ' : '';
      b.innerHTML = '<div style="display:flex;flex-wrap:wrap;gap:10px;align-items:center">' +
        '<b>🤖 Robô Processos</b>' +
        '<span>Horário padrão</span><input type="time" id="pr-hora" value="' + esc(c.horario || '21:00') + '" style="width:110px">' +
        '<span>até</span><input type="number" id="pr-max" min="1" max="150" value="' + esc(c.maximo || 40) + '" style="width:70px"><span>processos</span>' +
        '<button type="button" class="btn-sm" onclick="prRoboSalvar()">Salvar</button>' +
        '<button type="button" class="btn-sm" onclick="prBotao()">🔖 Botão do Chrome</button>' +
        '</div><div id="pr-botao"></div><div style="margin-top:6px;color:var(--mut,#6b7280)">' + on +
        (c.ultima_rodada ? 'Última rodada: ' + esc(c.ultima_rodada) : 'Ainda não rodou') +
        (c.pedidos ? ' · ' + c.pedidos + ' consulta(s) pedida(s) esperando' : '') +
        (c.status && c.online ? ' · ' + esc(c.status) : '') + '</div>';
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
    if (typeof agEditar === 'function' && window.AG && AG.itens && AG.itens[id]) { agEditar(id); window.scrollTo({ top: 0, behavior: 'smooth' }); }
    else aviso('Abra o processo pela lista (ele pode estar em outra aba/filtro).', 'err');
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
