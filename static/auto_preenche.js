/* auto_preenche.js - digitou a placa ou o CPF, puxa os dados (API Full).
   Vale para: Ordem de Serviço, ATPV-e (vendedor, procurador, comprador, contratante),
   Recursos de Multa/Suspensão de CNH.
   - Só consulta quando o cadastro do próprio sistema não preencheu (não gasta à toa).
   - CPF digitado sem o zero da frente (10 dígitos) é corrigido; CPF inválido não é consultado.
   - Nunca apaga o que já foi digitado: só preenche campos vazios.                          */
(function () {
  var CPF_GRUPOS = [
    { cpf: 'nc-cpf_cnpj', nome: 'nc-nome', nasc: 'nc-nasc' },      // Ordem de Serviço
    { cpf: 'v_cpf', nome: 'v_nome', nasc: 'v_nasc' },              // ATPV - vendedor
    { cpf: 'p_cpf', nome: 'p_nome', nasc: 'p_nasc' },              // ATPV - procurador
    { cpf: 'c_cpf', nome: 'c_nome', nasc: 'c_nasc' },              // ATPV - comprador
    { cpf: 'ct_cpf', nome: 'ct_nome' },                            // ATPV - contratante
    { cpf: 'ag_cpf', nome: 'ag_cli', sexo: 'ag_sexo' },            // Recursos de multa / CNH
    { cpf: 'rec-f-cpf', nome: 'rec-f-cliente' }
  ];
  var PLACA_GRUPOS = [
    { placa: 'nv-placa', chassi: 'nv-chassi', modelo: 'nv-modelo', cor: 'nv-cor',
      ano_fab: 'nv-ano_fab', ano_mod: 'nv-ano_mod', renavam: 'nv-renavam', combustivel: 'nv-combustivel',
      municipio: 'nv-municipio' },                                   // Ordem de Serviço
    { placa: 've_placa', chassi: 've_chassi', modelo: 've_modelo', ano: 've_ano' }  // ATPV - veículo
  ];
  var consultando = {};

  function el(id) { return id ? document.getElementById(id) : null; }
  function vazio(id) { var e = el(id); return !e || !String(e.value || '').trim(); }
  function por(id, v, forcar) {
    var e = el(id);
    if (!e || !v || (!forcar && String(e.value || '').trim())) return;
    e.value = v;
    e.dispatchEvent(new Event('input', { bubbles: true }));
    e.dispatchEvent(new Event('change', { bubbles: true }));
  }
  function porSexo(id, g) {
    var s = el(id);
    if (!s || !g || s.tagName !== 'SELECT' || (s.value && s.value !== '—' && s.selectedIndex > 0)) return;
    var o = [].slice.call(s.options).find(function (x) {
      return (x.value + x.text).trim().toUpperCase().indexOf(g.toUpperCase()) === 0 ||
             x.text.trim().toUpperCase().indexOf(g === 'M' ? 'MASC' : 'FEM') === 0;
    });
    if (o) { s.value = o.value; s.dispatchEvent(new Event('change', { bubbles: true })); }
  }
  function aviso(campoId, texto, cor) {
    var e = el(campoId); if (!e) return;
    var id = campoId + '-auto';
    var a = el(id);
    if (!a) {
      a = document.createElement('div');
      a.id = id;
      a.style.cssText = 'font-size:12px;margin-top:4px;font-weight:600';
      e.insertAdjacentElement('afterend', a);
    }
    a.style.color = cor || '#9aa4b2';
    a.textContent = texto || '';
  }
  function get(url) {
    return fetch(url, { credentials: 'same-origin' }).then(function (r) { return r.json(); });
  }
  function cpfValido(c) {
    if (!/^\d{11}$/.test(c) || /^(\d)\1{10}$/.test(c)) return false;
    for (var t = 9; t < 11; t++) {
      var s = 0;
      for (var i = 0; i < t; i++) s += +c[i] * (t + 1 - i);
      if (((s * 10) % 11) % 10 !== +c[t]) return false;
    }
    return true;
  }

  // ── VEÍCULO: placa -> chassi, marca/modelo, cor, ano fab./mod. ──
  function placaSaiu(g) {
    var p = String((el(g.placa) || {}).value || '').toUpperCase().replace(/[^A-Z0-9]/g, '');
    var k = g.placa + p;
    if (!/^[A-Z]{3}[0-9][A-Z0-9][0-9]{2}$/.test(p) || consultando[k]) return;
    consultando[k] = 1;
    setTimeout(function () {   // espera o cadastro do próprio sistema preencher primeiro
      if (!vazio(g.chassi) || !vazio(g.modelo)) { delete consultando[k]; return; }
      aviso(g.placa, 'Buscando dados da placa...');
      get('/api/auto/placa/' + p).then(function (j) {
        if (!j.ok) { aviso(g.placa, 'Placa não encontrada na consulta - preencha manualmente.', '#e0a400'); return; }
        var d = j.dados;
        por(g.chassi, d.chassi); por(g.modelo, d.modelo); por(g.cor, d.cor);
        por(g.ano_fab, d.ano_fab); por(g.ano_mod, d.ano_mod);
        if (g.renavam) por(g.renavam, d.renavam); if (g.combustivel) por(g.combustivel, d.combustivel); if (g.municipio) por(g.municipio, d.municipio);
        if (g.ano && d.ano_fab) por(g.ano, d.ano_fab + (d.ano_mod ? '/' + d.ano_mod : ''));
        aviso(g.placa, '✓ Dados do veículo preenchidos - confira.', '#2fbf71');
      }).catch(function () {
        aviso(g.placa, 'Consulta indisponível - preencha manualmente.', '#e0a400');
      }).then(function () { delete consultando[k]; });
    }, 900);
  }

  // ── PESSOA: CPF -> nome, nascimento, sexo, situação na Receita, óbito ──
  function cpfSaiu(g) {
    var campo = el(g.cpf);
    var c = String((campo || {}).value || '').replace(/\D/g, '');
    if (c.length < 9 || c.length > 11) return;                       // CNPJ o sistema já trata
    if (c.length < 11) {                                              // perdeu o zero da frente
      var c11 = ('00' + c).slice(-11);
      if (!cpfValido(c11)) { aviso(g.cpf, 'CPF incompleto (' + c.length + ' números) - confira.', '#e0a400'); return; }
      c = c11;
      por(g.cpf, c, true);
    }
    var k = g.cpf + c;
    if (consultando[k]) return;
    if (!cpfValido(c)) { aviso(g.cpf, 'CPF inválido - confira os números.', '#e0a400'); return; }
    consultando[k] = 1;
    setTimeout(function () {
      var temNome = !vazio(g.nome);
      if (temNome && (!g.nasc || !vazio(g.nasc))) { delete consultando[k]; return; }   // já cadastrado
      aviso(g.cpf, 'Consultando CPF...');
      get('/api/auto/cpf/' + c).then(function (j) {
        if (!j.ok) { aviso(g.cpf, 'CPF não encontrado na consulta - preencha manualmente.', '#e0a400'); return; }
        var d = j.dados;
        if (!temNome) por(g.nome, d.nome);
        var n = el(g.nasc);
        if (n) por(g.nasc, n.type === 'date' ? d.nasc_iso : d.nasc);
        if (g.sexo) porSexo(g.sexo, d.genero);
        if (d.obito) {
          aviso(g.cpf, '⚠ ATENÇÃO: consta ÓBITO' + (d.ano_obito ? ' (' + d.ano_obito + ')' : '') +
                ' - situação na Receita: ' + (d.situacao || '-'), '#ff5c5c');
        } else if (d.situacao && d.situacao !== 'REGULAR') {
          aviso(g.cpf, '⚠ CPF ' + d.situacao + ' na Receita Federal', '#ff5c5c');
        } else {
          aviso(g.cpf, '✓ ' + (d.nome || 'CPF') + ' - regular na Receita', '#2fbf71');
        }
      }).catch(function () {
        aviso(g.cpf, 'Consulta indisponível - preencha manualmente.', '#e0a400');
      }).then(function () { delete consultando[k]; });
    }, 900);
  }

  function saiu(ev) {
    var id = ev.target && ev.target.id;
    if (!id) return;
    for (var i = 0; i < PLACA_GRUPOS.length; i++) if (PLACA_GRUPOS[i].placa === id) return placaSaiu(PLACA_GRUPOS[i]);
    for (var j = 0; j < CPF_GRUPOS.length; j++) if (CPF_GRUPOS[j].cpf === id) return cpfSaiu(CPF_GRUPOS[j]);
  }
  // escuta os campos mesmo quando a tela é montada depois (delegação)
  document.addEventListener('change', saiu, true);
  document.addEventListener('focusout', saiu, true);
})();
