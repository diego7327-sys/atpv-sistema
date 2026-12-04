/* emissao_docs.js - dentro da aba CONSULTAS: sub-aba "Emissão de documentos" (CRLV-e em PDF).
   Mostra os estados disponíveis com o PREÇO DE CUSTO de cada documento.               */
(function () {
  var ESTADOS = [], ufSel = null, rodando = false;
  function $(id) { return document.getElementById(id); }
  function esc(s) { return String(s == null ? '' : s).replace(/[&<>"]/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]; }); }
  function brl(n) { return 'R$ ' + Number(n || 0).toFixed(2).replace('.', ','); }
  function api(url, metodo, corpo) {
    return fetch(url, { method: metodo || 'GET', credentials: 'same-origin',
      headers: corpo ? { 'Content-Type': 'application/json' } : {}, body: corpo ? JSON.stringify(corpo) : undefined })
      .then(function (r) { return r.json(); });
  }

  function montar() {
    var tela = $('fc-consultas');
    if (!tela) return false;
    if ($('em-sec')) return true;
    // separa o que já existe (laudo) numa seção e cria a barra de sub-abas
    var secLaudo = document.createElement('div'); secLaudo.id = 'll-sec-laudo';
    [].slice.call(tela.children).forEach(function (c) { if (c.tagName !== 'STYLE') secLaudo.appendChild(c); });
    var barra = document.createElement('div');
    barra.className = 'em-barra';
    barra.innerHTML = '<button data-s="laudo" class="on">🔎 Laudo de leilão</button><button data-s="emissao">📄 Emissão de documentos</button>';
    var sec = document.createElement('div'); sec.id = 'em-sec'; sec.style.display = 'none';
    sec.innerHTML =
      '<style>' +
      '.em-barra{display:flex;gap:8px;margin-bottom:16px;border-bottom:1px solid var(--bord)}' +
      '.em-barra button{background:none;border:0;border-bottom:2px solid transparent;color:var(--mut);padding:10px 14px;font-size:14px;font-weight:600;cursor:pointer;font-family:var(--font)}' +
      '.em-barra button.on{color:var(--acc);border-bottom-color:var(--acc)}' +
      '.em-ufs{display:grid;grid-template-columns:repeat(auto-fill,minmax(170px,1fr));gap:10px;margin:6px 0 16px}' +
      '.em-uf{border:1px solid var(--bord);border-radius:10px;padding:10px 12px;cursor:pointer;background:var(--surf2)}' +
      '.em-uf.on{border-color:var(--acc);box-shadow:0 0 0 1px var(--acc) inset}' +
      '.em-uf .s{font-family:var(--mono);font-weight:700;font-size:18px}.em-uf .n{font-size:12px;color:var(--mut)}' +
      '.em-uf .c{font-family:var(--mono);color:var(--acc);font-size:13px;margin-top:6px}.em-uf .d{font-size:10.5px;color:var(--mut);margin-top:2px}' +
      '</style>' +
      '<div class="fb"><div class="fb-title">📄 Emissão de CRLV-e · estados que emitem na hora (custo de cada documento)</div>' +
      '<div class="em-ufs" id="em-ufs">Carregando...</div>' +
      '<div class="ll-linha" id="em-form" style="display:none">' +
      '<div class="fg" style="margin:0"><label>Placa</label><input id="em-placa" maxlength="8" placeholder="ABC1D23" style="font-family:var(--mono);font-size:18px;letter-spacing:.1em;text-transform:uppercase;width:160px"></div>' +
      '<div class="fg em-extra" style="margin:0"><label>Renavam</label><input id="em-renavam" maxlength="11" placeholder="00000000000" style="width:150px"></div>' +
      '<div class="fg em-extra" style="margin:0"><label>CPF/CNPJ do proprietário</label><input id="em-doc" maxlength="18" style="width:180px"></div>' +
      '<button class="btn-main" id="em-btn" style="height:42px">Emitir CRLV-e</button>' +
      '</div><div id="em-msg" style="margin-top:12px;font-size:13px;min-height:18px"></div></div>' +
      '<div class="fb"><div class="fb-title">Emissões de hoje</div>' +
      '<div style="overflow:auto"><table class="ll-tab"><thead><tr><th>Hora</th><th>UF</th><th>Placa</th><th>Resultado</th><th class="ll-quem">Quem</th><th>Custo</th><th></th></tr></thead>' +
      '<tbody id="em-lista"></tbody></table></div></div>' +
      '<div class="fb"><div class="fb-title">📚 Histórico de emissões</div>' +
      '<div class="ll-linha" style="margin-bottom:10px">' +
      '<div class="fg" style="margin:0"><label>Dia</label><input type="date" id="em-h-dia"></div>' +
      '<div class="fg" style="margin:0"><label>Mês</label><input type="month" id="em-h-mes"></div>' +
      '<div class="fg" style="margin:0"><label>Placa</label><input id="em-h-placa" maxlength="8" style="text-transform:uppercase;width:130px"></div>' +
      '<div class="fg ll-adm" style="margin:0;display:none"><label>Funcionário</label><select id="em-h-func"><option value="">Todos</option></select></div>' +
      '<button class="btn-main" id="em-h-btn" style="height:38px">Buscar</button></div>' +
      '<div id="em-h-resumo" style="font-size:12px;color:var(--mut);margin-bottom:6px">Escolha o dia, o mês ou a placa e clique em Buscar.</div>' +
      '<div style="overflow:auto"><table class="ll-tab"><thead><tr><th>Data</th><th>UF</th><th>Placa</th><th>Resultado</th><th class="ll-quem">Quem</th><th>Custo</th><th></th></tr></thead>' +
      '<tbody id="em-hist"></tbody></table></div></div>';
    tela.insertBefore(barra, tela.firstChild);
    // quadro de saldos (só aparece para o admin)
    var sa = document.createElement('div'); sa.id = 'sa-box'; sa.style.display = 'none';
    tela.insertBefore(sa, barra);
    var bt = document.querySelector('.modbtn[data-mod="consultas"]');
    if (bt) bt.addEventListener('click', saldos);
    saldos();
    tela.appendChild(secLaudo);
    tela.appendChild(sec);
    barra.querySelectorAll('button').forEach(function (b) {
      b.onclick = function () {
        barra.querySelectorAll('button').forEach(function (o) { o.classList.toggle('on', o === b); });
        var em = b.getAttribute('data-s') === 'emissao';
        secLaudo.style.display = em ? 'none' : '';
        sec.style.display = em ? '' : 'none';
        if (em) { carregarEstados(); emLista(); }
      };
    });
    $('em-btn').onclick = emitir;
    $('em-placa').addEventListener('input', function () { this.value = this.value.toUpperCase().replace(/[^A-Z0-9]/g, ''); });
    $('em-placa').addEventListener('keydown', function (e) { if (e.key === 'Enter') emitir(); });
    $('em-h-btn').onclick = emHistorico;
    $('em-h-func').addEventListener('change', emHistorico);
    if (window.ccFuncs) window.ccFuncs();
    $('em-h-dia').addEventListener('change', function () { if (this.value) $('em-h-mes').value = ''; });
    $('em-h-mes').addEventListener('change', function () { if (this.value) $('em-h-dia').value = ''; });
    return true;
  }

  function saldos() {
    var box = $('sa-box'); if (!box) return;
    fetch('/api/saldos-api', { credentials: 'same-origin' }).then(function (r) {
      if (r.status === 403) { box.style.display = 'none'; return null; }
      return r.json();
    }).then(function (j) {
      if (!j || !j.ok) return;
      box.style.display = '';
      box.innerHTML = '<div class="fb" style="margin-bottom:12px"><div class="fb-title" style="display:flex;justify-content:space-between;align-items:center">' +
        '<span>💰 Saldo das APIs <span style="color:var(--mut);font-weight:400;text-transform:none;letter-spacing:0">— só você vê</span></span>' +
        '<button class="btn-sec" id="sa-atual" style="padding:4px 12px;font-size:11px">↻ Atualizar</button></div>' +
        '<div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:12px">' +
        j.saldos.map(function (x) {
          var baixo = x.saldo != null && x.saldo < 30;
          var q = (x.quando || '').replace(/^(\d{4})-(\d{2})-(\d{2}) (\d{2}:\d{2}).*/, '$3/$2 $4');
          var info = x.saldo == null ? 'Saldo aparece depois da 1ª consulta paga.' :
            (x.ao_vivo ? 'Atualizado agora' : 'Último saldo informado pela API em ' + q);
          return '<div style="border:1px solid ' + (baixo ? 'var(--red)' : 'var(--bord)') + ';border-radius:10px;padding:12px 14px;background:var(--surf2)">' +
            '<div style="display:flex;justify-content:space-between;align-items:center"><b>' + esc(x.nome) + '</b>' +
            '<a href="' + x.recarga + '" target="_blank" class="btn-main" style="padding:5px 12px;font-size:12px;text-decoration:none">+ Colocar crédito</a></div>' +
            '<div style="font-family:var(--mono);font-size:24px;font-weight:700;margin:6px 0;color:' + (baixo ? 'var(--red)' : 'var(--acc)') + '">' +
            (x.saldo == null ? '—' : brl(x.saldo)) + '</div>' +
            '<div style="font-size:11px;color:' + (baixo ? 'var(--red)' : 'var(--mut)') + '">' + (baixo ? '⚠ Saldo baixo — recarregue. ' : '') + esc(info) + '</div>' +
            '<div style="font-size:11px;color:var(--mut);margin-top:4px">Usada em: ' + esc(x.usa) + '</div></div>';
        }).join('') + '</div></div>';
      $('sa-atual').onclick = saldos;
    }).catch(function () {});
  }

  function carregarEstados() {
    if (ESTADOS.length) return;
    api('/api/emissao/estados').then(function (j) {
      ESTADOS = j.estados || [];
      $('em-ufs').innerHTML = ESTADOS.map(function (e) {
        var pede = e.campos.length ? 'placa + Renavam + CPF/CNPJ' : 'só a placa';
        return '<div class="em-uf" data-uf="' + e.uf + '"><div class="s">' + e.uf + '</div><div class="n">' + esc(e.nome) + '</div>' +
          '<div class="c">Custo ' + brl(e.custo) + '</div><div class="d">' + pede + '</div></div>';
      }).join('');
      $('em-ufs').querySelectorAll('.em-uf').forEach(function (c) {
        c.onclick = function () {
          ufSel = ESTADOS.filter(function (e) { return e.uf === c.getAttribute('data-uf'); })[0];
          $('em-ufs').querySelectorAll('.em-uf').forEach(function (o) { o.classList.toggle('on', o === c); });
          $('em-form').style.display = '';
          document.querySelectorAll('.em-extra').forEach(function (x) { x.style.display = ufSel.campos.length ? '' : 'none'; });
          $('em-btn').textContent = 'Emitir CRLV-e ' + ufSel.uf + ' (' + brl(ufSel.custo) + ')';
          msg('');
          $('em-placa').focus();
        };
      });
    }).catch(function () { $('em-ufs').textContent = 'Não carregou os estados.'; });
  }

  function msg(t, tipo) {
    var m = $('em-msg'); if (!m) return;
    m.style.color = tipo === 'erro' ? 'var(--red)' : tipo === 'ok' ? 'var(--acc)' : tipo === 'warn' ? 'var(--warn)' : 'var(--txt)';
    m.innerHTML = t;
  }

  function emitir() {
    if (rodando || !ufSel) return;
    var placa = $('em-placa').value.toUpperCase().replace(/[^A-Z0-9]/g, '');
    var ren = $('em-renavam').value.replace(/\D/g, ''), doc = $('em-doc').value.replace(/\D/g, '');
    if (!/^[A-Z]{3}[0-9][A-Z0-9][0-9]{2}$/.test(placa)) { msg('Placa inválida.', 'erro'); return; }
    if (ufSel.campos.length) {
      if (ren.length < 9) { msg('Informe o Renavam.', 'erro'); return; }
      if (doc.length !== 11 && doc.length !== 14) { msg('Informe o CPF ou CNPJ do proprietário.', 'erro'); return; }
    }
    if (!confirm('Emitir o CRLV-e ' + ufSel.uf + ' da placa ' + placa + '?\nCusto ' + brl(ufSel.custo) + '.')) return;
    rodando = true; $('em-btn').disabled = true;
    msg('⏳ Emitindo o CRLV-e ' + ufSel.uf + ' da ' + placa + '...');
    api('/api/emissao/crlv', 'POST', { uf: ufSel.uf, placa: placa, renavam: ren, documento: doc }).then(function (j) {
      if (!j.ok) throw new Error(j.erro || 'erro');
      if (j.repetida) msg('Essa placa já foi emitida há poucos minutos — abrindo o mesmo documento (não cobrou de novo).', 'warn');
      acompanhar(j.id, 0);
    }).catch(function (e) { fim(); msg('✗ ' + esc(e.message), 'erro'); });
  }
  function acompanhar(id, n) {
    api('/api/emissao/' + id).then(function (j) {
      if (j.status === 'ok') {
        fim(); emLista();
        msg('✓ CRLV-e emitido — <a href="/emissao/' + id + '.pdf" target="_blank" style="color:var(--acc)">abrir PDF</a>', 'ok');
        window.open('/emissao/' + id + '.pdf', '_blank');
      } else if (j.status === 'erro') {
        fim(); emLista(); msg('✗ Não emitiu: ' + esc(j.erro), 'erro');
      } else if (n > 80) {
        fim(); msg('Está demorando. Veja na lista abaixo daqui a pouco (não emita de novo para não pagar duas vezes).', 'warn');
      } else setTimeout(function () { acompanhar(id, n + 1); }, 3000);
    }).catch(function () { setTimeout(function () { acompanhar(id, n + 1); }, 4000); });
  }
  function fim() { rodando = false; var b = $('em-btn'); if (b) b.disabled = false; }

  function linhas(itens, soHora) {
    return itens.map(function (r) {
      var d = soHora ? (r.criado || '').slice(11, 16) : (r.criado || '').replace(/^(\d{4})-(\d{2})-(\d{2}) (\d{2}:\d{2}).*/, '$3/$2/$1 $4');
      var res = r.status === 'ok' ? '<span class="ll-ok">EMITIDO</span>'
        : r.status === 'erro' ? '<span class="ll-er" title="' + esc(r.erro) + '">não emitido</span>' : '⏳ emitindo';
      var ab = r.status === 'ok' ? '<a href="/emissao/' + r.id + '.pdf" target="_blank" style="color:var(--acc)">abrir PDF</a>' : '';
      return '<tr><td>' + d + '</td><td>' + esc(r.uf) + '</td><td style="font-family:var(--mono)">' + esc(r.placa) + '</td><td>' + res +
        (r.status === 'erro' ? '<div style="font-size:11px;color:var(--mut)">' + esc(r.erro).slice(0, 120) + '</div>' : '') +
        '</td><td class="ll-quem">' + esc(r.usuario || '') + '</td><td>' + esc(r.status === 'ok' ? r.custo : '') + '</td><td>' + ab + '</td></tr>';
    }).join('');
  }
  function emLista() {
    api('/api/emissao').then(function (j) {
      var it = j.itens || [];
      $('em-lista').innerHTML = it.length ? linhas(it, true) : '<tr><td colspan="7" style="color:var(--mut)">Nenhuma emissão hoje.</td></tr>';
      if (window.ccQuem) window.ccQuem('em-lista', j.admin);
    }).catch(function () {});
  }
  function emHistorico() {
    var q = [], dia = $('em-h-dia').value, mes = $('em-h-mes').value, placa = $('em-h-placa').value.toUpperCase().replace(/[^A-Z0-9]/g, '');
    if (dia) q.push('dia=' + dia);
    if (mes) q.push('mes=' + mes);
    if (placa) q.push('placa=' + placa);
    if ($('em-h-func').value) q.push('usuario=' + encodeURIComponent($('em-h-func').value));
    if (!q.length) { $('em-h-resumo').textContent = 'Escolha o dia, o mês ou a placa.'; return; }
    api('/api/emissao?' + q.join('&')).then(function (j) {
      var it = j.itens || [], ok = it.filter(function (r) { return r.status === 'ok'; }).length;
      $('em-h-resumo').innerHTML = '<b>' + it.length + '</b> pedido(s) · <b>' + ok + '</b> emitido(s) · custo total <b>' + brl(j.total_custo) + '</b>' +
        (window.ccPorUsuario ? window.ccPorUsuario(j.por_usuario, 'emitido(s)') : '');
      $('em-hist').innerHTML = it.length ? linhas(it, false) : '<tr><td colspan="7" style="color:var(--mut)">Nada encontrado.</td></tr>';
      if (window.ccQuem) window.ccQuem('em-hist', j.admin);
    });
  }

  // espera a aba Consultas existir (ela é criada pelo laudo_leilao.js)
  var tent = 0;
  (function esperar() { if (!montar() && tent++ < 50) setTimeout(esperar, 200); })();
})();
