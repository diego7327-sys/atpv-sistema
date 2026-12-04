/* consulta_cpf.js - dentro da aba CONSULTAS: sub-aba "Consulta CPF" (CPF Ultra Premium, PDF da API Full).
   Entra na barra de sub-abas criada pelo emissao_docs.js.                                          */
(function () {
  var CUSTO = 2.65, rodando = false;
  function $(id) { return document.getElementById(id); }
  function esc(s) { return String(s == null ? '' : s).replace(/[&<>"]/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]; }); }
  function brl(n) { return 'R$ ' + Number(n || 0).toFixed(2).replace('.', ','); }
  function api(url, metodo, corpo) {
    return fetch(url, { method: metodo || 'GET', credentials: 'same-origin',
      headers: corpo ? { 'Content-Type': 'application/json' } : {}, body: corpo ? JSON.stringify(corpo) : undefined })
      .then(function (r) { return r.json(); });
  }
  function mascara(v) {
    v = v.replace(/\D/g, '').slice(0, 11);
    return v.replace(/^(\d{3})(\d)/, '$1.$2').replace(/^(\d{3})\.(\d{3})(\d)/, '$1.$2.$3').replace(/\.(\d{3})(\d)/, '.$1-$2');
  }
  function cpfOk(c) {
    if (c.length !== 11 || /^(\d)\1+$/.test(c)) return false;
    for (var n = 9; n <= 10; n++) {
      var s = 0; for (var i = 0; i < n; i++) s += +c[i] * (n + 1 - i);
      if ((s * 10) % 11 % 10 !== +c[n]) return false;
    }
    return true;
  }

  function montar() {
    var barra = document.querySelector('#fc-consultas .em-barra');
    var tela = $('fc-consultas');
    if (!barra || !tela) return false;
    if ($('cpf-sec')) return true;
    var bt = document.createElement('button');
    bt.setAttribute('data-s', 'cpf'); bt.textContent = '👤 Consulta CPF';
    barra.appendChild(bt);
    var sec = document.createElement('div'); sec.id = 'cpf-sec'; sec.style.display = 'none';
    sec.innerHTML =
      '<div class="fb"><div class="fb-title">👤 Consulta CPF completa · localizar proprietário (custo ' + brl(CUSTO) + ')</div>' +
      '<div class="ll-linha">' +
      '<div class="fg" style="margin:0"><label>CPF</label><input id="cpf-num" maxlength="14" placeholder="000.000.000-00" style="font-family:var(--mono);font-size:18px;width:200px"></div>' +
      '<div class="fg" style="margin:0;flex:1;min-width:220px"><label>Motivo</label><input id="cpf-motivo" maxlength="200" placeholder="ex.: assinatura ATPV · OS 1234"></div>' +
      '<button class="btn-main" id="cpf-btn" style="height:42px">Consultar (' + brl(CUSTO) + ')</button>' +
      '</div><div style="font-size:11px;color:var(--mut);margin-top:8px">Dados pessoais: uso só para o motivo informado. Não repassar a terceiros. A consulta fica registrada.</div>' +
      '<div id="cpf-msg" style="margin-top:12px;font-size:13px;min-height:18px"></div></div>' +
      '<div class="fb"><div class="fb-title">Consultas de hoje</div>' +
      '<div style="overflow:auto"><table class="ll-tab"><thead><tr><th>Hora</th><th>CPF</th><th>Nome</th><th>Motivo</th><th>Resultado</th><th class="ll-quem">Quem</th><th>Custo</th><th></th></tr></thead>' +
      '<tbody id="cpf-lista"></tbody></table></div></div>' +
      '<div class="fb"><div class="fb-title">📚 Histórico de consultas CPF</div>' +
      '<div class="ll-linha" style="margin-bottom:10px">' +
      '<div class="fg" style="margin:0"><label>Dia</label><input type="date" id="cpf-h-dia"></div>' +
      '<div class="fg" style="margin:0"><label>Mês</label><input type="month" id="cpf-h-mes"></div>' +
      '<div class="fg" style="margin:0"><label>CPF</label><input id="cpf-h-cpf" maxlength="14" style="width:150px"></div>' +
      '<div class="fg cpf-adm" style="margin:0;display:none"><label>Funcionário</label><select id="cpf-h-func"><option value="">Todos</option></select></div>' +
      '<button class="btn-main" id="cpf-h-btn" style="height:38px">Buscar</button></div>' +
      '<div id="cpf-h-resumo" style="font-size:12px;color:var(--mut);margin-bottom:6px">Escolha o dia, o mês ou o CPF e clique em Buscar.</div>' +
      '<div style="overflow:auto"><table class="ll-tab"><thead><tr><th>Data</th><th>CPF</th><th>Nome</th><th>Motivo</th><th>Resultado</th><th class="ll-quem">Quem</th><th>Custo</th><th></th></tr></thead>' +
      '<tbody id="cpf-hist"></tbody></table></div></div>';
    tela.appendChild(sec);

    // troca de sub-aba: as outras seções ficam escondidas quando esta abre, e vice-versa
    barra.querySelectorAll('button').forEach(function (b) {
      b.addEventListener('click', function () {
        var meu = b === bt;
        if (meu) {
          barra.querySelectorAll('button').forEach(function (o) { o.classList.toggle('on', o === bt); });
          ['ll-sec-laudo', 'em-sec'].forEach(function (id) { var s = $(id); if (s) s.style.display = 'none'; });
          sec.style.display = '';
          lista(); funcs();
        } else {
          sec.style.display = 'none';
        }
      });
    });
    $('cpf-num').addEventListener('input', function () { this.value = mascara(this.value); });
    $('cpf-h-cpf').addEventListener('input', function () { this.value = mascara(this.value); });
    $('cpf-motivo').addEventListener('keydown', function (e) { if (e.key === 'Enter') consultar(); });
    $('cpf-btn').onclick = consultar;
    $('cpf-h-btn').onclick = historico;
    $('cpf-h-func').addEventListener('change', historico);
    $('cpf-h-dia').addEventListener('change', function () { if (this.value) $('cpf-h-mes').value = ''; });
    $('cpf-h-mes').addEventListener('change', function () { if (this.value) $('cpf-h-dia').value = ''; });
    return true;
  }

  var funcsOk = false;
  function funcs() {
    if (funcsOk) return;
    api('/api/consultas/funcionarios').then(function (j) {
      if (!j || !j.ok) return;
      funcsOk = true;
      document.querySelectorAll('.cpf-adm').forEach(function (e) { e.style.display = ''; });
      $('cpf-h-func').innerHTML = '<option value="">Todos</option>' + j.funcionarios.map(function (n) { return '<option>' + esc(n) + '</option>'; }).join('');
    }).catch(function () {});
  }

  function msg(t, tipo) {
    var m = $('cpf-msg'); if (!m) return;
    m.style.color = tipo === 'erro' ? 'var(--red)' : tipo === 'ok' ? 'var(--acc)' : tipo === 'warn' ? 'var(--warn)' : 'var(--txt)';
    m.innerHTML = t;
  }

  function consultar() {
    if (rodando) return;
    var cpf = $('cpf-num').value.replace(/\D/g, ''), motivo = $('cpf-motivo').value.trim();
    if (!cpfOk(cpf)) { msg('CPF inválido.', 'erro'); return; }
    if (motivo.length < 3) { msg('Informe o motivo da consulta.', 'erro'); $('cpf-motivo').focus(); return; }
    if (!confirm('Consultar o CPF ' + mascara(cpf) + '?\nCusto ' + brl(CUSTO) + '.')) return;
    rodando = true; $('cpf-btn').disabled = true;
    msg('⏳ Consultando o CPF ' + mascara(cpf) + '... (pode levar até 1 minuto)');
    api('/api/consulta-cpf', 'POST', { cpf: cpf, motivo: motivo }).then(function (j) {
      if (!j.ok) throw new Error(j.erro || 'erro');
      if (j.repetida) msg('Esse CPF já foi consultado há poucos minutos — abrindo o mesmo relatório (não cobrou de novo).', 'warn');
      acompanhar(j.id, 0);
    }).catch(function (e) { fim(); msg('✗ ' + esc(e.message), 'erro'); });
  }
  function acompanhar(id, n) {
    api('/api/consulta-cpf/' + id).then(function (j) {
      if (j.status === 'ok') {
        fim(); lista();
        msg('✓ Consulta pronta' + (j.nome ? ' — ' + esc(j.nome) : '') + ' · <a href="/consulta-cpf/' + id + '.pdf" target="_blank" style="color:var(--acc)">abrir PDF</a>', 'ok');
        window.open('/consulta-cpf/' + id + '.pdf', '_blank');
      } else if (j.status === 'erro') {
        fim(); lista(); msg('✗ Não consultou: ' + esc(j.erro), 'erro');
      } else if (n > 80) {
        fim(); msg('Está demorando. Veja na lista abaixo daqui a pouco (não consulte de novo para não pagar duas vezes).', 'warn');
      } else setTimeout(function () { acompanhar(id, n + 1); }, 3000);
    }).catch(function () { setTimeout(function () { acompanhar(id, n + 1); }, 4000); });
  }
  function fim() { rodando = false; var b = $('cpf-btn'); if (b) b.disabled = false; }

  function linhas(itens, soHora) {
    return itens.map(function (r) {
      var d = soHora ? (r.criado || '').slice(11, 16) : (r.criado || '').replace(/^(\d{4})-(\d{2})-(\d{2}) (\d{2}:\d{2}).*/, '$3/$2/$1 $4');
      var res = r.status === 'ok' ? '<span class="ll-ok">PRONTA</span>'
        : r.status === 'erro' ? '<span class="ll-er" title="' + esc(r.erro) + '">não consultou</span>' : '⏳ consultando';
      var ab = r.status === 'ok' ? '<a href="/consulta-cpf/' + r.id + '.pdf" target="_blank" style="color:var(--acc)">abrir PDF</a>' : '';
      return '<tr><td>' + d + '</td><td style="font-family:var(--mono)">' + esc(r.cpf_fmt) + '</td><td>' + esc(r.nome || '') + '</td>' +
        '<td style="font-size:12px">' + esc(r.motivo || '') + '</td><td>' + res +
        (r.status === 'erro' ? '<div style="font-size:11px;color:var(--mut)">' + esc(r.erro).slice(0, 120) + '</div>' : '') +
        '</td><td class="ll-quem">' + esc(r.usuario || '') + '</td><td>' + esc(r.status === 'ok' ? r.custo : '') + '</td><td>' + ab + '</td></tr>';
    }).join('');
  }
  function quem(tb, admin) {
    var t = $(tb); if (!t) return;
    t.closest('table').querySelectorAll('.ll-quem').forEach(function (c) { c.style.display = admin ? '' : 'none'; });
  }
  function lista() {
    api('/api/consulta-cpf').then(function (j) {
      var it = j.itens || [];
      $('cpf-lista').innerHTML = it.length ? linhas(it, true) : '<tr><td colspan="8" style="color:var(--mut)">Nenhuma consulta hoje.</td></tr>';
      quem('cpf-lista', j.admin);
    }).catch(function () {});
  }
  function historico() {
    var q = [], dia = $('cpf-h-dia').value, mes = $('cpf-h-mes').value, cpf = $('cpf-h-cpf').value.replace(/\D/g, '');
    if (dia) q.push('dia=' + dia);
    if (mes) q.push('mes=' + mes);
    if (cpf) q.push('cpf=' + cpf);
    if ($('cpf-h-func').value) q.push('usuario=' + encodeURIComponent($('cpf-h-func').value));
    if (!q.length) { $('cpf-h-resumo').textContent = 'Escolha o dia, o mês ou o CPF.'; return; }
    api('/api/consulta-cpf?' + q.join('&')).then(function (j) {
      var it = j.itens || [], ok = it.filter(function (r) { return r.status === 'ok'; }).length;
      $('cpf-h-resumo').innerHTML = '<b>' + it.length + '</b> pedido(s) · <b>' + ok + '</b> pronta(s) · custo total <b>' + brl(j.total_custo) + '</b>' +
        (window.ccPorUsuario ? window.ccPorUsuario(j.por_usuario, 'consulta(s)') : '');
      $('cpf-hist').innerHTML = it.length ? linhas(it, false) : '<tr><td colspan="8" style="color:var(--mut)">Nada encontrado.</td></tr>';
      quem('cpf-hist', j.admin);
    });
  }

  // espera a barra de sub-abas (criada pelo emissao_docs.js)
  var tent = 0;
  (function esperar() { if (!montar() && tent++ < 80) setTimeout(esperar, 250); })();
})();
