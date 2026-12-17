/* comunicado_venda.js - dentro da aba CONSULTAS: sub-aba "Comunicado de venda" (API Carven).
   Passo 1: registrar na Carven (não cobra, gera protocolo). Passo 2: conferir e transmitir (R$ 20). */
(function () {
  var TXT_REG = '1. Conferir e registrar na Carven (não cobra)', AMB = null, atual = null, EDIT = null;
  function $(id) { return document.getElementById(id); }
  function esc(s) { return String(s == null ? '' : s).replace(/[&<>"]/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]; }); }
  function brl(n) { return 'R$ ' + Number(n || 0).toLocaleString('pt-BR', { minimumFractionDigits: 2, maximumFractionDigits: 2 }); }
  function dig(v) { return String(v || '').replace(/\D/g, ''); }
  function api(url, metodo, corpo) {
    return fetch(url, { method: metodo || 'GET', credentials: 'same-origin',
      headers: corpo ? { 'Content-Type': 'application/json' } : {}, body: corpo ? JSON.stringify(corpo) : undefined })
      .then(function (r) { return r.json(); });
  }
  function mDoc(v) {
    v = dig(v).slice(0, 14);
    if (v.length <= 11) return v.replace(/^(\d{3})(\d)/, '$1.$2').replace(/^(\d{3})\.(\d{3})(\d)/, '$1.$2.$3').replace(/\.(\d{3})(\d)/, '.$1-$2');
    return v.replace(/^(\d{2})(\d)/, '$1.$2').replace(/^(\d{2})\.(\d{3})(\d)/, '$1.$2.$3').replace(/\.(\d{3})(\d)/, '.$1/$2').replace(/(\d{4})(\d)/, '$1-$2');
  }
  function mCep(v) { v = dig(v).slice(0, 8); return v.replace(/^(\d{5})(\d)/, '$1-$2'); }
  function campo(id, rot, extra, larg) {
    return '<div class="fg" style="margin:0;' + (larg ? 'flex:' + larg + ';' : '') + 'min-width:120px"><label>' + rot + '</label><input id="' + id + '" ' + (extra || '') + '></div>';
  }
  var UFS = 'AC AL AM AP BA CE DF ES GO MA MG MS MT PA PB PE PI PR RJ RN RO RR RS SC SE SP TO'.split(' ');

  function montar() {
    var barra = document.querySelector('#fc-consultas .em-barra');
    var tela = $('fc-consultas');
    if (!barra || !tela) return false;
    if ($('cv-sec')) return true;
    var bt = document.createElement('button');
    bt.setAttribute('data-s', 'comunicado'); bt.textContent = '📝 Comunicado de venda';
    barra.appendChild(bt);
    var sec = document.createElement('div'); sec.id = 'cv-sec'; sec.style.display = 'none';
    sec.innerHTML =
      '<style>.cv-g{display:flex;flex-wrap:wrap;gap:10px;margin-bottom:12px}.cv-t{font-size:12px;font-weight:700;color:var(--acc);text-transform:uppercase;letter-spacing:.06em;margin:14px 0 8px}' +
      '.cv-amb{padding:8px 12px;border-radius:8px;font-size:12.5px;margin-bottom:12px}.cv-amb.h{background:rgba(255,190,60,.12);border:1px solid var(--warn);color:var(--warn)}' +
      '.cv-amb.p{background:rgba(0,200,140,.08);border:1px solid var(--acc);color:var(--acc)}.cv-amb.x{background:rgba(255,80,80,.08);border:1px solid var(--red);color:var(--red)}' +
      '.cv-conf{border:1px solid var(--acc);border-radius:10px;padding:14px;margin-top:12px;background:var(--surf2)}' +
      '.cv-bx{border:1px solid;border-left-width:5px;border-radius:10px;padding:4px 12px 2px;margin-bottom:12px}' +
      '.cv-bx .cv-t{margin-top:8px}' +
      '.cv-bx.ve{border-color:#3b82f6;background:rgba(59,130,246,.07)}.cv-bx.ve .cv-t{color:#60a5fa}' +
      '.cv-bx.vd{border-color:#f59e0b;background:rgba(245,158,11,.07)}.cv-bx.vd .cv-t{color:#fbbf24}' +
      '.cv-bx.cp{border-color:#10b981;background:rgba(16,185,129,.07)}.cv-bx.cp .cv-t{color:#34d399}' +
      '.cv-bx.vn{border-color:#a855f7;background:rgba(168,85,247,.07)}.cv-bx.vn .cv-t{color:#c084fc}' +
      '.cv-os{border:1px solid var(--acc);border-radius:10px;padding:12px 14px;margin-top:10px;display:flex;gap:12px;align-items:flex-end;flex-wrap:wrap;background:var(--surf2)}</style>' +
      '<div class="fb"><div class="fb-title">📝 Comunicado de venda · Carven (custo ' + brl(20) + ' por comunicado transmitido)</div>' +
      '<div id="cv-amb" class="cv-amb">Carregando...</div>' +
      '<div class="cv-g" style="align-items:flex-end">' +
      campo('cv-placa', 'Placa', 'maxlength="8" placeholder="ABC1D23" style="font-family:var(--mono);font-size:18px;letter-spacing:.1em;text-transform:uppercase;width:150px"') +
      '<button class="btn-sec" id="cv-puxar" style="height:42px">↓ Puxar do ATPV / OS</button>' +
      '<button class="btn-main" id="cv-ler" style="height:42px">📎 Ler ATPV-e (PDF)</button>' +
      '<button class="btn-sec" id="cv-limpar" style="height:42px;color:var(--red);border-color:var(--red)">🧹 Limpar dados</button><input type="file" id="cv-arq" accept="application/pdf,.pdf" style="display:none">' +
      '<span id="cv-puxou" style="font-size:12px;color:var(--mut)"></span></div>' +
      '<div class="cv-bx ve"><div class="cv-t">🚗 Veículo e CRV / ATPV</div><div class="cv-g">' +
      campo('cv-renavam', 'Renavam', 'maxlength="11"') + campo('cv-afab', 'Ano fab.', 'maxlength="4" style="width:80px"') +
      campo('cv-amod', 'Ano mod.', 'maxlength="4" style="width:80px"') +
      campo('cv-crv', 'Nº do CRV/ATPV', 'maxlength="15"') + campo('cv-codseg', 'Código de segurança', 'maxlength="15"') +
      campo('cv-via', 'Via', 'maxlength="2" style="width:60px" value="1"') + campo('cv-demis', 'Data de emissão', 'type="date"') +
      '<div class="fg" style="margin:0"><label>UF emissão</label><select id="cv-ufemis">' + UFS.map(function (u) { return '<option' + (u === 'GO' ? ' selected' : '') + '>' + u + '</option>'; }).join('') + '</select></div></div>' +
      '</div><div class="cv-bx vd"><div class="cv-t">📤 Vendedor (proprietário atual)</div><div class="cv-g">' +
      campo('cv-vdoc', 'CPF/CNPJ', 'maxlength="18"') + campo('cv-vnome', 'Nome', '', 3) + '</div></div>' +
      '<div class="cv-bx cp"><div class="cv-t">📥 Comprador</div><div class="cv-g">' +
      campo('cv-cdoc', 'CPF/CNPJ', 'maxlength="18"') + campo('cv-cnome', 'Nome', '', 3) + '</div><div class="cv-g">' +
      campo('cv-ccep', 'CEP', 'maxlength="9" style="width:110px"') + campo('cv-clog', 'Rua / logradouro', '', 3) +
      campo('cv-cnum', 'Número', 'style="width:90px"') + campo('cv-ccomp', 'Complemento', '', 1) + campo('cv-cbai', 'Bairro', '', 2) +
      '<div class="fg" style="margin:0;min-width:150px"><label>Cidade</label><input id="cv-ccid" readonly tabindex="-1" style="opacity:.8"></div></div></div>' +
      '<div class="cv-bx vn"><div class="cv-t">🤝 Venda</div><div class="cv-g">' +
      campo('cv-data', 'Data da venda (digitar)', 'type="date"') + campo('cv-valor', 'Valor (R$)', 'placeholder="0,00" style="width:130px"') +
      '<div class="fg" style="margin:0;min-width:200px"><label>Cidade da venda <a href="#" id="cv-vana" style="color:var(--acc);font-weight:400">usar Anápolis/GO</a></label><input id="cv-vcid" placeholder="ex.: Anápolis/GO" title="Pode digitar a cidade (Cidade/UF) e apertar Enter"><div id="cv-vmsg" style="font-size:11px;min-height:13px"></div></div></div></div>' +
      '<button class="btn-main" id="cv-reg" style="height:42px">1. Conferir e registrar na Carven (não cobra)</button>' +
      '<div id="cv-msg" style="margin-top:12px;font-size:13px;min-height:18px"></div><div id="cv-conf"></div></div>' +
      '<div class="fb"><div class="fb-title">Comunicados de hoje</div>' +
      '<div style="overflow:auto"><table class="ll-tab"><thead><tr><th>Hora</th><th>Placa</th><th>Vendedor → Comprador</th><th>Protocolo</th><th>Situação</th><th class="ll-quem">Quem</th><th>Custo</th><th></th></tr></thead>' +
      '<tbody id="cv-lista"></tbody></table></div></div>' +
      '<div class="fb"><div class="fb-title">📚 Histórico de comunicados</div>' +
      '<div class="ll-linha" style="margin-bottom:10px">' + campo('cv-h-dia', 'Dia', 'type="date"') + campo('cv-h-mes', 'Mês', 'type="month"') +
      campo('cv-h-placa', 'Placa', 'maxlength="8" style="text-transform:uppercase;width:120px"') +
      '<div class="fg cv-adm" style="margin:0;display:none"><label>Funcionário</label><select id="cv-h-func"><option value="">Todos</option></select></div>' +
      '<button class="btn-main" id="cv-h-btn" style="height:38px">Buscar</button></div>' +
      '<div id="cv-h-resumo" style="font-size:12px;color:var(--mut);margin-bottom:6px">Escolha o dia, o mês ou a placa e clique em Buscar.</div>' +
      '<div style="overflow:auto"><table class="ll-tab"><thead><tr><th>Data</th><th>Placa</th><th>Vendedor → Comprador</th><th>Protocolo</th><th>Situação</th><th class="ll-quem">Quem</th><th>Custo</th><th></th></tr></thead>' +
      '<tbody id="cv-hist"></tbody></table></div></div>';
    tela.appendChild(sec);

    barra.querySelectorAll('button').forEach(function (b) {
      b.addEventListener('click', function () {
        if (b === bt) {
          barra.querySelectorAll('button').forEach(function (o) { o.classList.toggle('on', o === bt); });
          ['ll-sec-laudo', 'em-sec', 'cpf-sec'].forEach(function (id) { var s = $(id); if (s) s.style.display = 'none'; });
          sec.style.display = '';
          ambiente(); lista(); funcs();
        } else sec.style.display = 'none';
      });
    });
    // barras criadas depois (ex.: Consulta CPF) também precisam esconder esta seção
    new MutationObserver(function () {
      barra.querySelectorAll('button').forEach(function (b) {
        if (b !== bt && !b._cv) { b._cv = 1; b.addEventListener('click', function () { sec.style.display = 'none'; }); }
      });
    }).observe(barra, { childList: true });
    barra.querySelectorAll('button').forEach(function (b) { b._cv = 1; });

    $('cv-placa').addEventListener('input', function () { this.value = this.value.toUpperCase().replace(/[^A-Z0-9]/g, ''); });
    $('cv-placa').addEventListener('keydown', function (e) { if (e.key === 'Enter') puxar(); });
    $('cv-puxar').onclick = puxar;
    $('cv-limpar').onclick = function () { if (confirm('Limpar todos os campos do comunicado?')) limpar(); };
    $('cv-ler').onclick = function () { $('cv-arq').value = ''; $('cv-arq').click(); };
    $('cv-arq').addEventListener('change', function () { if (this.files && this.files[0]) lerAtpv(this.files[0]); });
    ['cv-vdoc', 'cv-cdoc'].forEach(function (id) { $(id).addEventListener('input', function () { this.value = mDoc(this.value); }); });
    ['cv-renavam', 'cv-afab', 'cv-amod', 'cv-via', 'cv-crv', 'cv-codseg'].forEach(function (id) { $(id).addEventListener('input', function () { this.value = dig(this.value); }); });
    $('cv-ccep').addEventListener('input', function () { this.value = mCep(this.value); if (dig(this.value).length === 8) cep('c'); });
    $('cv-reg').onclick = registrar;
    $('cv-vcid').addEventListener('change', function () { cidadeVenda(); });
    $('cv-vcid').addEventListener('keydown', function (e) { if (e.key === 'Enter') { e.preventDefault(); cidadeVenda(); } });
    $('cv-vcid').addEventListener('input', function () { VERR = true; $('cv-vmsg').textContent = 'aperte Enter para conferir'; $('cv-vmsg').style.color = 'var(--warn)'; });
    $('cv-vana').onclick = function (e) { e.preventDefault(); $('cv-vcid').value = 'Anápolis/GO'; cidadeVenda('Anápolis/GO'); };
    $('cv-h-btn').onclick = historico;
    $('cv-h-func').addEventListener('change', historico);
    $('cv-h-dia').addEventListener('change', function () { if (this.value) $('cv-h-mes').value = ''; });
    $('cv-h-mes').addEventListener('change', function () { if (this.value) $('cv-h-dia').value = ''; });
    return true;
  }

  var VERR = false, IBGE = { c: null, v: null }, VFIX = false, CFB = null, EXTRA = {}, ATPV = null;
  function limpar() {
    ['cv-placa', 'cv-renavam', 'cv-afab', 'cv-amod', 'cv-crv', 'cv-codseg', 'cv-demis', 'cv-vdoc', 'cv-vnome', 'cv-cdoc', 'cv-cnome',
     'cv-ccep', 'cv-clog', 'cv-cnum', 'cv-ccomp', 'cv-cbai', 'cv-ccid', 'cv-data', 'cv-valor', 'cv-vcid'].forEach(function (id) { if ($(id)) $(id).value = ''; });
    $('cv-via').value = '1'; $('cv-ufemis').value = 'GO';
    IBGE = { c: null, v: null }; VFIX = false; CFB = null; EXTRA = {}; ATPV = null; atual = null; VERR = false; if ($('cv-vmsg')) $('cv-vmsg').textContent = '';
    sairCorrecao();
    $('cv-puxou').textContent = ''; $('cv-conf').innerHTML = ''; msg('');
    $('cv-placa').focus();
  }
  // ── Corrigir dados de um comunicado registrado e não transmitido (mesmo protocolo, PUT na Carven) ──
  function isoData(d) { var m = String(d || '').match(/^(\d{2})\/(\d{2})\/(\d{4})$/); return m ? m[3] + '-' + m[2] + '-' + m[1] : String(d || ''); }
  function sairCorrecao() {
    EDIT = null;
    var b = $('cv-reg'); if (b) { b.textContent = (emTeste() ? '1. Registrar no TESTE da Carven (não cobra)' : TXT_REG); b.style.background = ''; }
    if ($('cv-placa')) $('cv-placa').readOnly = false;
  }
  function corrigir(id) {
    api('/api/comunicado/' + id + '?atualizar=1').then(function (r) {
      if (!r.ok) { msg('✗ ' + esc(r.erro || 'não encontrado'), 'erro'); return; }
      if (r.status !== 'registrado') { msg('Esse comunicado não está mais "registrado" (situação: ' + esc(r.situacao || r.status) + ').', 'erro'); return; }
      var d = r.dados || {}, ve = d.veiculo || {}, crv = ve.crv || {}, v = d.vendedor || {}, c = d.comprador || {}, e = c.endereco || {}, vd = d.venda || {};
      function por(id_, val) { if ($(id_)) $(id_).value = (val == null ? '' : val); }
      por('cv-placa', ve.placa); por('cv-renavam', ve.renavam); por('cv-afab', ve.ano_fabricacao); por('cv-amod', ve.ano_modelo);
      por('cv-crv', crv.numero); por('cv-codseg', crv.codigo_seguranca); por('cv-via', crv.numero_via || 1);
      por('cv-demis', isoData(crv.data_emissao)); if (crv.uf_emissao) $('cv-ufemis').value = crv.uf_emissao;
      por('cv-vdoc', mDoc(v.cpf || v.cnpj)); por('cv-vnome', v.nome);
      por('cv-cdoc', mDoc(c.cpf || c.cnpj)); por('cv-cnome', c.nome);
      por('cv-ccep', mCep(e.cep)); por('cv-clog', e.logradouro); por('cv-cnum', e.numero); por('cv-ccomp', e.complemento); por('cv-cbai', e.bairro);
      por('cv-data', isoData(vd.data)); por('cv-valor', vd.valor != null ? Number(vd.valor).toLocaleString('pt-BR', { minimumFractionDigits: 2 }) : '');
      IBGE = { c: e.cidade || null, v: vd.cidade || e.cidade || null }; VFIX = !!(vd.cidade && vd.cidade !== e.cidade); CFB = null; ATPV = null; VERR = false; $('cv-vmsg').textContent = '';
      try { EXTRA = r.extra ? (typeof r.extra === 'string' ? JSON.parse(r.extra) : r.extra) : {}; } catch (x) { EXTRA = {}; }
      var nc = (r.cidades || {}).comprador, nv = (r.cidades || {}).venda;
      $('cv-ccid').value = nc || ('cód. IBGE ' + (e.cidade || '?')); $('cv-vcid').value = nv || nc || ('cód. IBGE ' + (vd.cidade || '?'));
      EDIT = { id: id, protocolo: r.protocolo, placa: ve.placa };
      $('cv-placa').readOnly = true;
      var b = $('cv-reg'); b.textContent = '1. Salvar correção na Carven (protocolo ' + r.protocolo + ')'; b.style.background = 'var(--warn)';
      $('cv-conf').innerHTML = '';
      msg('✏ <b>Corrigindo o protocolo ' + esc(r.protocolo) + '</b> (' + esc(ve.placa) + '). ' +
        (r.erro ? 'Motivo do Detran/Carven: <b style="color:var(--red)">' + esc(r.erro) + '</b>. ' : '') +
        'Corrija o campo errado acima e clique em <b>Salvar correção</b>; depois transmita. ' +
        '<a href="#" id="cv-sair-corr" style="color:var(--mut)">cancelar correção</a>', 'warn');
      $('cv-sair-corr').onclick = function (ev) { ev.preventDefault(); limpar(); };
      window.scrollTo({ top: $('cv-sec').offsetTop, behavior: 'smooth' });
    }).catch(function (e) { msg('✗ ' + esc(e.message), 'erro'); });
  }
  function salvarCorrecao() {
    var b = $('cv-reg'); if (b.disabled || !EDIT) return;
    if (!$('cv-data').value) { msg('Digite a <b>data da venda</b>.', 'erro'); $('cv-data').focus(); return; }
    var id = EDIT.id; b.disabled = true; msg('⏳ Salvando a correção na Carven (protocolo ' + esc(EDIT.protocolo) + ')...');
    var corpo = dados(); if (ATPV && ATPV.placa === $('cv-placa').value) corpo.atpv_b64 = ATPV.b64;
    api('/api/comunicado/' + id + '/alterar', 'POST', corpo).then(function (j) {
      b.disabled = false; lista();
      if (!j.ok) { msg('✗ Não corrigiu: ' + esc(j.erro), 'erro'); return; }
      sairCorrecao();
      msg('✓ Dados corrigidos na Carven (mesmo protocolo ' + esc(j.protocolo) + '). Confira e transmita.', 'ok');
      mostrarConferir(id);
    }).catch(function (e) { b.disabled = false; msg('✗ ' + esc(e.message), 'erro'); });
  }
  function linkCorrigir(id) {
    var a = $('cv-msg') && $('cv-msg').querySelector('a[data-corr]');
    if (a) a.onclick = function (ev) { ev.preventDefault(); corrigir(id); };
  }

  function lerAtpv(arq) {
    if (!/\.pdf$/i.test(arq.name) && arq.type !== 'application/pdf') { msg('Escolha o PDF do ATPV-e.', 'erro'); return; }
    $('cv-puxou').textContent = '⏳ lendo o ATPV-e...';
    var fr = new FileReader();
    fr.onload = function () {
      api('/api/comunicado/ler-atpv', 'POST', { pdf_b64: fr.result }).then(function (j) {
        if (!j.ok) { $('cv-puxou').textContent = ''; msg('✗ ' + esc(j.erro), 'erro'); return; }
        var d = j.dados, c = d.comprador || {}, v = d.vendedor || {}, crv = d.crv || {}, avisos = [];
        function por(id, val) { if (val) $(id).value = val; }
        por('cv-placa', d.placa); por('cv-renavam', d.renavam); por('cv-afab', d.ano_fabricacao); por('cv-amod', d.ano_modelo);
        por('cv-crv', crv.numero); por('cv-codseg', crv.codigo_seguranca); por('cv-demis', crv.data_emissao);
        if (crv.uf_emissao) $('cv-ufemis').value = crv.uf_emissao;
        if (!dig($('cv-via').value)) $('cv-via').value = '1';
        por('cv-vdoc', mDoc(v.doc)); por('cv-vnome', (v.nome || '').toUpperCase());
        por('cv-cdoc', mDoc(c.doc)); por('cv-cnome', (c.nome || '').toUpperCase());
        $('cv-clog').value = (c.logradouro || '').toUpperCase(); $('cv-cnum').value = c.numero || '';
        $('cv-ccomp').value = (c.complemento || '').toUpperCase(); $('cv-cbai').value = (c.bairro || '').toUpperCase();
        if (d.valor) $('cv-valor').value = String(d.valor).replace(/[^\d,\.]/g, '');
        $('cv-data').value = ''; avisos.push('digite a <b>data da venda</b>');
        CFB = (d.comprador_cidade && d.comprador_cidade.ibge) ? d.comprador_cidade : null;
        EXTRA = { marca_modelo: d.marca_modelo || '', chassi: d.chassi || '' };
        ATPV = { placa: d.placa || '', b64: fr.result };   // o PDF vai junto ao registrar e fica guardado com o comunicado
        var vc = d.venda_cidade || {};
        if (vc.ibge) { VFIX = true; IBGE.v = vc.ibge; $('cv-vcid').value = vc.nome; }
        else { VFIX = false; IBGE.v = null; $('cv-vcid').value = ''; }
        if (c.cep) { $('cv-ccep').value = mCep(c.cep); cep('c'); } else avisos.push('o ATPV-e não traz o <b>CEP do comprador</b>');
        if (!c.numero) avisos.push('confira o <b>número</b> do endereço do comprador');
        $('cv-puxou').textContent = '✓ dados lidos do ATPV-e' + (d.marca_modelo ? ' · ' + d.marca_modelo : '');
        $('cv-conf').innerHTML = '';
        msg('Confira tudo antes de registrar' + (avisos.length ? ': ' + avisos.join('; ') + '.' : '.'), avisos.length ? 'warn' : 'ok');
      }).catch(function () { $('cv-puxou').textContent = ''; msg('✗ erro ao ler o arquivo', 'erro'); });
    };
    fr.readAsDataURL(arq);
  }
  // Cidade da venda digitada à mão (Cidade/UF) -> código IBGE
  function cidadeVenda(txt) {
    var el = $('cv-vcid'), m = $('cv-vmsg'), t = (txt != null ? txt : el.value).trim();
    if (!t) { VERR = false; VFIX = false; IBGE.v = null; m.textContent = 'sem cidade: vai a do comprador'; m.style.color = 'var(--mut)'; return; }
    VERR = true; m.textContent = 'buscando...'; m.style.color = 'var(--mut)';
    api('/api/comunicado/municipio?q=' + encodeURIComponent(t)).then(function (j) {
      if (el.value.trim() !== t && txt == null) return;
      if (!j.ok) { VERR = true; IBGE.v = null; m.textContent = '✗ ' + (j.erro || 'cidade não encontrada'); m.style.color = 'var(--err,#e55)'; return; }
      VERR = false; VFIX = true; IBGE.v = j.ibge; el.value = j.cidade; m.textContent = '✓ cidade conferida'; m.style.color = 'var(--ok,#3c6)';
    }).catch(function () { VERR = true; m.textContent = '✗ erro ao buscar a cidade'; m.style.color = 'var(--err,#e55)'; });
  }
  function cep(q) {
    var el = $('cv-ccep'), cid = $('cv-ccid');
    var c = dig(el.value);
    cid.value = 'buscando...'; IBGE[q] = null;
    api('/api/comunicado/cidade/' + c).then(function (j) {
      if (dig(el.value) !== c) return;
      if (!j.ok) {
        if (q === 'c' && CFB) { IBGE.c = CFB.ibge; cid.value = CFB.nome; if (!VFIX) { IBGE.v = CFB.ibge; $('cv-vcid').value = CFB.nome; } return; }   // cidade escrita no ATPV-e
        cid.value = 'CEP não encontrado'; return;
      }
      IBGE[q] = j.ibge; cid.value = j.cidade;
      if (q === 'c') {
        if (!$('cv-clog').value && j.logradouro) $('cv-clog').value = j.logradouro.toUpperCase();
        if (!$('cv-cbai').value && j.bairro) $('cv-cbai').value = j.bairro.toUpperCase();
        if (!VFIX) { IBGE.v = j.ibge; $('cv-vcid').value = j.cidade; }
      }
    }).catch(function () { cid.value = 'erro ao buscar o CEP'; });
  }

  var funcsOk = false;
  function funcs() {
    if (funcsOk) return;
    api('/api/consultas/funcionarios').then(function (j) {
      if (!j || !j.ok) return;
      funcsOk = true;
      document.querySelectorAll('.cv-adm').forEach(function (e) { e.style.display = ''; });
      $('cv-h-func').innerHTML = '<option value="">Todos</option>' + j.funcionarios.map(function (n) { return '<option>' + esc(n) + '</option>'; }).join('');
    }).catch(function () {});
  }

  function ambiente() {
    api('/api/comunicado/ambiente').then(function (j) {
      AMB = j; var b = $('cv-amb');
      if (!j.configurado) { b.className = 'cv-amb x'; b.innerHTML = '⚠ Chaves da Carven não configuradas no Render (CARVEN_CLIENT_ID e CARVEN_CLIENT_SECRET).'; }
      else if (j.ambiente === 'homologacao') { b.className = 'cv-amb h'; b.innerHTML = '🧪 <b>AMBIENTE DE TESTE (homologação)</b> — nada é comunicado de verdade e não cobra.'; }
      else { b.className = 'cv-amb p'; b.innerHTML = '✅ <b>Produção</b> — o comunicado vai de verdade para o órgão e custa ' + brl(j.custo) + ' ao transmitir.'; }
      if (j.teste_disponivel) {
        b.innerHTML += '<label style="display:block;margin-top:6px;font-weight:700;cursor:pointer"><input type="checkbox" id="cv-teste"> 🧪 Modo teste (homologação da Carven) — só admin, não vai para o órgão e não cobra</label>';
        $('cv-teste').onchange = function () {
          $('cv-reg').textContent = this.checked ? '1. Registrar no TESTE da Carven (não cobra)' : TXT_REG;
          b.style.outline = this.checked ? '3px solid var(--warn)' : '';
        };
      }
    }).catch(function () {});
  }

  function msg(t, tipo) {
    var m = $('cv-msg'); if (!m) return;
    m.style.color = tipo === 'erro' ? 'var(--red)' : tipo === 'ok' ? 'var(--acc)' : tipo === 'warn' ? 'var(--warn)' : 'var(--txt)';
    m.innerHTML = t;
  }

  function puxar() {
    var placa = $('cv-placa').value;
    if (!/^[A-Z]{3}[0-9][A-Z0-9][0-9]{2}$/.test(placa)) { msg('Placa inválida.', 'erro'); return; }
    $('cv-puxou').textContent = 'buscando...';
    api('/api/comunicado/preencher?placa=' + placa).then(function (j) {
      if (!j.ok) { $('cv-puxou').textContent = j.erro || 'não achou'; return; }
      var d = j.dados, n = 0;
      function por(id, v) { if (v && !$(id).value) { $(id).value = v; n++; } }
      por('cv-renavam', dig(d.renavam)); por('cv-afab', d.ano_fabricacao); por('cv-amod', d.ano_modelo);
      if (d.vendedor) { por('cv-vdoc', mDoc(d.vendedor.doc)); por('cv-vnome', (d.vendedor.nome || '').toUpperCase()); }
      if (d.comprador) {
        por('cv-cdoc', mDoc(d.comprador.doc)); por('cv-cnome', (d.comprador.nome || '').toUpperCase());
        por('cv-clog', (d.comprador.logradouro || '').toUpperCase()); por('cv-cbai', (d.comprador.bairro || '').toUpperCase());
        if (d.comprador.cep && !$('cv-ccep').value) { $('cv-ccep').value = mCep(d.comprador.cep); n++; cep('c'); }
      }
      if (d.valor && !$('cv-valor').value) { $('cv-valor').value = String(d.valor).replace(/[^\d,\.]/g, ''); n++; }
      $('cv-puxou').textContent = n ? ('✓ ' + n + ' campo(s) preenchido(s)' + (d.do_atpv ? ' do último ATPV' : '') + ' — confira tudo, principalmente o número e a rua do comprador.') : 'Nada encontrado no sistema para essa placa.';
    }).catch(function () { $('cv-puxou').textContent = 'erro ao buscar'; });
  }

  function dados() {
    return {
      vendedor: { doc: $('cv-vdoc').value, nome: $('cv-vnome').value },
      comprador: { doc: $('cv-cdoc').value, nome: $('cv-cnome').value, endereco: {
        cep: $('cv-ccep').value, logradouro: $('cv-clog').value, numero: $('cv-cnum').value,
        complemento: $('cv-ccomp').value, bairro: $('cv-cbai').value, cidade_ibge: IBGE.c } },
      venda: { data: $('cv-data').value, valor: $('cv-valor').value, cidade_ibge: VERR ? null : (IBGE.v || IBGE.c) },
      extra: { marca_modelo: EXTRA.marca_modelo || '', chassi: EXTRA.chassi || '' },
      veiculo: { placa: $('cv-placa').value, renavam: $('cv-renavam').value, ano_fabricacao: $('cv-afab').value, ano_modelo: $('cv-amod').value,
        crv: { numero: $('cv-crv').value, codigo_seguranca: $('cv-codseg').value, numero_via: $('cv-via').value,
               data_emissao: $('cv-demis').value, uf_emissao: $('cv-ufemis').value } }
    };
  }

  function emTeste() { var t = $('cv-teste'); return !!(t && t.checked); }

  function registrar() {
    if (EDIT) { salvarCorrecao(); return; }
    var b = $('cv-reg'); if (b.disabled) return;
    if (AMB && !AMB.configurado && !emTeste()) { msg('Chaves da Carven não configuradas no Render.', 'erro'); return; }
    if (!$('cv-data').value) { msg('Digite a <b>data da venda</b>.', 'erro'); $('cv-data').focus(); return; }
    b.disabled = true; msg('⏳ Registrando na Carven' + (emTeste() ? ' (TESTE)' : '') + '...'); $('cv-conf').innerHTML = '';
    var corpo = dados(); if (emTeste()) corpo.teste = true;
    if (ATPV && ATPV.placa === $('cv-placa').value) corpo.atpv_b64 = ATPV.b64;
    api('/api/comunicado', 'POST', corpo).then(function (j) {
      b.disabled = false; lista();
      if (!j.ok) {
        if (j.corrigir_id) { msg('✗ ' + esc(j.erro) + ' — <a href="#" data-corr="1" style="color:var(--acc);font-weight:700">corrigir dados agora</a>', 'erro'); linkCorrigir(j.corrigir_id); return; }
        msg('✗ ' + esc(j.erro), 'erro'); return;
      }
      msg('');
      if (j.alerta) msg('⚠ ' + esc(j.alerta), 'warn');
      mostrarConferir(j.id);
    }).catch(function (e) { b.disabled = false; msg('✗ ' + esc(e.message), 'erro'); });
  }

  function mostrarConferir(id) {
    api('/api/comunicado/' + id + '?atualizar=0').then(function (r) {
      atual = r; var d = r.dados || {}, ve = d.veiculo || {}, crv = ve.crv || {}, v = d.vendedor || {}, c = d.comprador || {}, e = c.endereco || {}, vd = d.venda || {};
      var prod = r.ambiente === 'producao';
      $('cv-conf').innerHTML = '<div class="cv-conf"><div style="font-weight:700;margin-bottom:8px">✓ Registrado na Carven · protocolo <span style="font-family:var(--mono);color:var(--acc)">' + esc(r.protocolo) + '</span> — ainda NÃO foi transmitido. Confira:</div>' +
        '<div style="font-size:13px;line-height:1.7">' +
        '<b>Veículo:</b> ' + esc(ve.placa) + ' · Renavam ' + esc(ve.renavam) + ' · ' + esc(ve.ano_fabricacao) + '/' + esc(ve.ano_modelo) + '<br>' +
        '<b>CRV/ATPV:</b> nº ' + esc(crv.numero) + ' · cód. segurança ' + esc(crv.codigo_seguranca) + ' · via ' + esc(crv.numero_via) + ' · emitido ' + esc(crv.data_emissao) + '/' + esc(crv.uf_emissao) + '<br>' +
        '<b>Vendedor:</b> ' + esc(v.nome) + ' · ' + esc(mDoc(v.cpf || v.cnpj)) + '<br>' +
        '<b>Comprador:</b> ' + esc(c.nome) + ' · ' + esc(mDoc(c.cpf || c.cnpj)) + '<br>' +
        '<b>Endereço:</b> ' + esc(e.logradouro) + ', ' + esc(e.numero) + (e.complemento ? ' ' + esc(e.complemento) : '') + ' · ' + esc(e.bairro) + ' · CEP ' + esc(mCep(e.cep)) + ' · ' + esc((r.cidades || {}).comprador || $('cv-ccid').value) + '<br>' +
        '<b>Venda:</b> ' + esc(vd.data) + ' · ' + brl(vd.valor) + ' · ' + esc((r.cidades || {}).venda || $('cv-vcid').value || $('cv-ccid').value) + '</div>' +
        '<div style="display:flex;gap:10px;margin-top:12px;flex-wrap:wrap">' +
        '<button class="btn-main" id="cv-tx">2. Transmitir comunicado' + (prod ? ' (' + brl(20) + ')' : ' (teste)') + '</button>' +
        '<button class="btn-sec" id="cv-corr" style="color:var(--warn);border-color:var(--warn)">✏ Corrigir dados</button>' +
        '<span style="font-size:12px;color:var(--mut);align-self:center">Se algo estiver errado (ou o Detran recusou), clique em Corrigir dados — não registre de novo: o protocolo continua o mesmo.</span></div>' +
        (r.erro ? '<div style="margin-top:8px;font-size:12.5px;color:var(--red)">Último erro: ' + esc(r.erro) + '</div>' : '') + '</div>';
      $('cv-tx').onclick = function () { transmitir(id, prod); };
      $('cv-corr').onclick = function () { corrigir(id); };
    });
  }

  function transmitir(id, prod) {
    if (!confirm('Transmitir o comunicado de venda da placa ' + (atual && atual.placa) + '?' + (prod ? '\nCusto R$ 20,00 (Carven).' : '\n(ambiente de teste)'))) return;
    var b = $('cv-tx'); b.disabled = true; b.textContent = '⏳ Transmitindo...';
    api('/api/comunicado/' + id + '/transmitir', 'POST').then(function (j) {
      lista();
      if (!j.ok) { b.disabled = false; b.textContent = '2. Transmitir de novo';
        msg('✗ Não transmitiu: ' + esc(j.erro) + (j.corrigir ? ' — <a href="#" data-corr="1" style="color:var(--acc);font-weight:700">corrigir dados</a>' : ''), 'erro');
        if (j.corrigir) linkCorrigir(id); return; }
      $('cv-conf').innerHTML = '';
      msg('✓ Comunicado transmitido · situação: <b>' + esc(j.situacao || '—') + '</b> · <a href="/comunicado/' + id + '/comprovante.pdf" target="_blank" style="color:var(--acc)">abrir comprovante</a>' +
        (j.situacao_cod === 5 ? '' : ' (se a situação ainda não for "Comunicada", clique em ↻ na lista daqui a pouco)'), 'ok');
      if (j.ambiente !== 'teste') quadroOS(id, j);
    }).catch(function (e) { b.disabled = false; b.textContent = '2. Transmitir comunicado'; msg('✗ ' + esc(e.message), 'erro'); });
  }

  function abrirOS(n) {
    if (typeof modulo === 'function' && typeof osAbrir === 'function') { modulo('os'); osAbrir(n); }
    else alert('Abra a OS ' + n + ' em Ordens de Serviço.');
  }
  function quadroOS(id, r) {
    if (r.os_numero) { $('cv-conf').innerHTML = '<div class="cv-os">🧾 Comunicado na OS <b>' + r.os_numero + '</b> · <a href="#" id="cv-os-abrir" style="color:var(--acc)">abrir OS</a></div>';
      $('cv-os-abrir').onclick = function (e) { e.preventDefault(); abrirOS(r.os_numero); }; return; }
    api('/api/comunicado/' + id + '/os-existentes').then(function (ex) {
      var lst = (ex && ex.lista) || [];
      var opcoes = lst.map(function (o, i) {
        return '<label style="display:block;padding:6px 8px;border:1px solid var(--bord,#333);border-radius:8px;margin-bottom:6px;cursor:pointer">' +
          '<input type="radio" name="cv-os-dest" value="' + o.numero + '"' + (i === 0 ? ' checked' : '') + '> Incluir na <b>OS ' + o.numero + '</b> · ' +
          esc(o.tipo || 'sem tipo') + ' · ' + esc(o.cliente) + ' · ' + esc(o.status) + ' · ' + esc(o.data) + '</label>';
      }).join('');
      $('cv-conf').innerHTML = '<div class="cv-os" style="display:block"><div style="font-weight:700;margin-bottom:8px">🧾 OS do comunicado (' + esc(r.placa) + ')</div>' +
        (lst.length ? '<div style="font-size:12.5px;color:var(--warn);margin-bottom:6px">Essa placa já tem OS cadastrada — escolha onde incluir o comunicado:</div>' + opcoes : '') +
        '<label style="display:block;padding:6px 8px;border:1px solid var(--bord,#333);border-radius:8px;margin-bottom:10px;cursor:pointer">' +
        '<input type="radio" name="cv-os-dest" value=""' + (lst.length ? '' : ' checked') + '> Criar <b>OS nova</b> para o ' +
        '<select id="cv-os-cli"><option value="vendedor">vendedor — ' + esc(r.vendedor_nome) + '</option><option value="comprador">comprador — ' + esc(r.comprador_nome) + '</option></select></label>' +
        '<div style="display:flex;gap:12px;align-items:flex-end;flex-wrap:wrap"><div class="fg" style="margin:0"><label>Valor cobrado pelo comunicado (R$)</label><input id="cv-os-val" placeholder="0,00" style="width:120px"></div>' +
        '<button class="btn-main" id="cv-os-bt" style="height:40px">Confirmar</button><span id="cv-os-msg" style="font-size:12px"></span></div></div>';
      $('cv-os-bt').onclick = function () {
        var b = this, sel = document.querySelector('input[name="cv-os-dest"]:checked'), dest = sel ? sel.value : '';
        b.disabled = true; $('cv-os-msg').textContent = '⏳ ' + (dest ? 'incluindo na OS ' + dest : 'gerando OS') + '...';
        api('/api/comunicado/' + id + '/gerar-os', 'POST', { cliente: $('cv-os-cli').value, valor: $('cv-os-val').value, os_numero: dest }).then(function (j) {
          if (!j.ok) { b.disabled = false; $('cv-os-msg').textContent = '✗ ' + j.erro; return; }
          lista(); quadroOS(id, { os_numero: j.numero });
        }).catch(function () { b.disabled = false; $('cv-os-msg').textContent = '✗ erro'; });
      };
    });
  }

  function corSit(r) {
    if (r.status === 'erro') return '<span class="ll-er" title="' + esc(r.erro) + '">não registrou</span>';
    if (r.status === 'registrado') return '<span style="color:var(--warn)">registrado, falta transmitir</span>';
    var s = esc(r.situacao || r.status);
    if (r.situacao_cod === 5 || r.situacao_cod === 8) return '<span class="ll-ok">' + s + '</span>';
    if (r.situacao_cod === 7 || r.situacao_cod === 3 || r.situacao_cod === 4) return '<span class="ll-er">' + s + '</span>';
    return s;
  }
  function linhas(itens, soHora) {
    return itens.map(function (r) {
      var d = soHora ? (r.criado || '').slice(11, 16) : (r.criado || '').replace(/^(\d{4})-(\d{2})-(\d{2}) (\d{2}:\d{2}).*/, '$3/$2/$1 $4');
      var acoes = [];
      if (r.protocolo) acoes.push('<a href="#" data-a="atu" data-id="' + r.id + '" title="Atualizar situação" style="color:var(--acc)">↻</a>');
      if (r.status === 'registrado') acoes.push('<a href="#" data-a="conf" data-id="' + r.id + '" style="color:var(--acc)">conferir/transmitir</a>');
      if (r.status === 'registrado') acoes.push('<a href="#" data-a="corr" data-id="' + r.id + '" style="color:var(--warn)">corrigir dados</a>');
      if (r.status === 'transmitido') acoes.push('<a href="/comunicado/' + r.id + '/comprovante.pdf" target="_blank" style="color:var(--acc)">comprovante</a>');
      if (r.protocolo) acoes.push(r.tem_atpv ? '<a href="/comunicado/' + r.id + '/atpv.pdf" target="_blank" style="color:var(--acc)">ATPV</a>'
        : '<a href="#" data-a="anx" data-id="' + r.id + '" style="color:var(--warn)">anexar ATPV</a>');
      if (r.status === 'transmitido' && r.ambiente !== 'teste') acoes.push(r.os_numero ? '<a href="#" data-a="os" data-n="' + r.os_numero + '" style="color:var(--acc);font-weight:700">OS ' + r.os_numero + '</a>'
        : '<a href="#" data-a="gos" data-id="' + r.id + '" style="color:var(--acc)">gerar OS</a>');
      if (r.status === 'transmitido' && r.situacao_cod !== 6) acoes.push('<a href="#" data-a="canc" data-id="' + r.id + '" style="color:var(--red)">cancelar</a>');
      return '<tr><td>' + d + (r.ambiente === 'homologacao' || r.ambiente === 'teste' ? ' <span title="teste" style="font-size:10px;color:var(--warn)">TESTE</span>' : '') + '</td>' +
        '<td style="font-family:var(--mono)">' + esc(r.placa) + '</td><td style="font-size:12px">' + esc(r.vendedor_nome) + ' → ' + esc(r.comprador_nome) + '</td>' +
        '<td style="font-family:var(--mono);font-size:12px">' + esc(r.protocolo || '') + '</td><td>' + corSit(r) +
        (r.erro ? '<div style="font-size:11px;color:var(--mut)">' + esc(r.erro).slice(0, 140) + '</div>' : '') + '</td>' +
        '<td class="ll-quem">' + esc(r.usuario || '') + (r.transmitido_por && r.transmitido_por !== r.usuario ? '<div style="font-size:11px;color:var(--mut)">transmitiu: ' + esc(r.transmitido_por) + '</div>' : '') + '</td><td>' + esc(r.custo || '') + '</td><td style="white-space:nowrap">' + acoes.join(' · ') + '</td></tr>';
    }).join('');
  }
  function ligar(tb) {
    $(tb).querySelectorAll('a[data-a]').forEach(function (a) {
      a.onclick = function (e) {
        e.preventDefault(); var id = a.getAttribute('data-id'), q = a.getAttribute('data-a');
        if (q === 'atu') { a.textContent = '…'; api('/api/comunicado/' + id).then(function () { lista(); if ($('cv-hist').children.length) historico(); }); }
        if (q === 'conf') { mostrarConferir(id); window.scrollTo({ top: $('cv-sec').offsetTop, behavior: 'smooth' }); }
        if (q === 'canc') cancelar(id);
        if (q === 'corr') corrigir(id);
        if (q === 'os') abrirOS(Number(a.getAttribute('data-n')));
        if (q === 'anx') anexarAtpv(id);
        if (q === 'gos') api('/api/comunicado/' + id + '?atualizar=0').then(function (r) { quadroOS(id, r); window.scrollTo({ top: $('cv-conf').offsetTop - 80, behavior: 'smooth' }); });
      };
    });
  }
  function anexarAtpv(id) {
    var inp = document.createElement('input'); inp.type = 'file'; inp.accept = 'application/pdf,.pdf';
    inp.onchange = function () {
      var f = inp.files && inp.files[0]; if (!f) return;
      var fr = new FileReader();
      fr.onload = function () {
        api('/api/comunicado/' + id + '/atpv', 'POST', { pdf_b64: fr.result }).then(function (j) {
          if (!j.ok) alert('Não anexou: ' + j.erro); lista(); if ($('cv-hist').children.length) historico();
        });
      };
      fr.readAsDataURL(f);
    };
    inp.click();
  }
  function cancelar(id) {
    api('/api/comunicado/' + id + '/motivos').then(function (j) {
      if (!j.ok || !(j.motivos || []).length) { alert('Não carregou os motivos de cancelamento: ' + (j.erro || 'nenhum motivo')); return; }
      var txt = j.motivos.map(function (m, i) { return (i + 1) + ' - ' + m.nome; }).join('\n');
      var n = parseInt(prompt('Motivo do cancelamento (digite o número):\n' + txt), 10);
      if (!n || !j.motivos[n - 1]) return;
      if (!confirm('Cancelar o comunicado? Motivo: ' + j.motivos[n - 1].nome)) return;
      api('/api/comunicado/' + id + '/cancelar', 'POST', { id_motivo: j.motivos[n - 1].id_motivo_cancelamento }).then(function (r) {
        if (!r.ok) alert('Não cancelou: ' + r.erro); lista();
      });
    });
  }
  function quem(tb, admin) { var t = $(tb); if (t) t.closest('table').querySelectorAll('.ll-quem').forEach(function (c) { c.style.display = admin ? '' : 'none'; }); }
  function lista() {
    api('/api/comunicado').then(function (j) {
      var it = j.itens || [];
      $('cv-lista').innerHTML = it.length ? linhas(it, true) : '<tr><td colspan="8" style="color:var(--mut)">Nenhum comunicado hoje.</td></tr>';
      ligar('cv-lista'); quem('cv-lista', j.admin);
    }).catch(function () {});
  }
  function historico() {
    var q = [], dia = $('cv-h-dia').value, mes = $('cv-h-mes').value, placa = $('cv-h-placa').value.toUpperCase().replace(/[^A-Z0-9]/g, '');
    if (dia) q.push('dia=' + dia);
    if (mes) q.push('mes=' + mes);
    if (placa) q.push('placa=' + placa);
    if ($('cv-h-func').value) q.push('usuario=' + encodeURIComponent($('cv-h-func').value));
    if (!q.length) { $('cv-h-resumo').textContent = 'Escolha o dia, o mês ou a placa.'; return; }
    api('/api/comunicado?' + q.join('&')).then(function (j) {
      var it = j.itens || [], tx = it.filter(function (r) { return r.status === 'transmitido'; }).length;
      $('cv-h-resumo').innerHTML = '<b>' + it.length + '</b> registro(s) · <b>' + tx + '</b> transmitido(s) · custo total <b>' + brl(j.total_custo) + '</b>' +
        (window.ccPorUsuario ? window.ccPorUsuario(j.por_usuario, 'comunicado(s)') : '');
      $('cv-hist').innerHTML = it.length ? linhas(it, false) : '<tr><td colspan="8" style="color:var(--mut)">Nada encontrado.</td></tr>';
      ligar('cv-hist'); quem('cv-hist', j.admin);
    });
  }

  var tent = 0;
  (function esperar() { if (!montar() && tent++ < 80) setTimeout(esperar, 250); })();
})();
