/* auto_preenche.js - Cadastro da OS: digitou a placa ou o CPF, puxa os dados (API Full).
   - Só consulta quando o campo ficou VAZIO depois do cadastro do próprio sistema
     (se o cliente/veículo já existe no sistema, não gasta consulta).
   - Nunca apaga o que já foi digitado: só preenche campos vazios.            */
(function () {
  var consultando = {};

  function el(id) { return document.getElementById(id); }
  function vazio(id) { var e = el(id); return e && !String(e.value || '').trim(); }
  function por(id, v) {
    var e = el(id);
    if (!e || !v || String(e.value || '').trim()) return;
    e.value = v;
    e.dispatchEvent(new Event('input', { bubbles: true }));
    e.dispatchEvent(new Event('change', { bubbles: true }));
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

  // ── VEÍCULO: placa -> chassi, marca/modelo, cor, ano fab./mod. ──
  function placaSaiu() {
    var p = String((el('nv-placa') || {}).value || '').toUpperCase().replace(/[^A-Z0-9]/g, '');
    if (!/^[A-Z]{3}[0-9][A-Z0-9][0-9]{2}$/.test(p) || consultando['p' + p]) return;
    consultando['p' + p] = 1;
    // espera o cadastro do próprio sistema preencher primeiro
    setTimeout(function () {
      if (!vazio('nv-chassi') || !vazio('nv-modelo')) { delete consultando['p' + p]; return; }   // já cadastrado
      aviso('nv-placa', 'Buscando dados da placa...');
      get('/api/auto/placa/' + p).then(function (j) {
        if (!j.ok) { aviso('nv-placa', 'Placa não encontrada na consulta - preencha manualmente.', '#e0a400'); return; }
        var d = j.dados;
        por('nv-chassi', d.chassi); por('nv-modelo', d.modelo); por('nv-cor', d.cor);
        por('nv-ano_fab', d.ano_fab); por('nv-ano_mod', d.ano_mod);
        aviso('nv-placa', '✓ Dados do veículo preenchidos - confira.', '#2fbf71');
      }).catch(function () {
        aviso('nv-placa', 'Consulta indisponível - preencha manualmente.', '#e0a400');
      }).then(function () { delete consultando['p' + p]; });
    }, 900);
  }

  // ── CLIENTE: CPF -> nome, nascimento, situação na Receita, óbito ──
  function cpfSaiu() {
    var c = String((el('nc-cpf_cnpj') || {}).value || '').replace(/\D/g, '');
    if (c.length !== 11 || consultando['c' + c]) return;          // CNPJ o sistema já consulta
    consultando['c' + c] = 1;
    setTimeout(function () {
      var jaTemNome = !vazio('nc-nome');
      if (jaTemNome && !vazio('nc-nasc')) { delete consultando['c' + c]; return; }   // cliente já cadastrado
      aviso('nc-cpf_cnpj', 'Consultando CPF...');
      get('/api/auto/cpf/' + c).then(function (j) {
        if (!j.ok) { aviso('nc-cpf_cnpj', 'CPF não encontrado na consulta - preencha manualmente.', '#e0a400'); return; }
        var d = j.dados;
        if (!jaTemNome) por('nc-nome', d.nome);
        var n = el('nc-nasc');
        if (n) por('nc-nasc', n.type === 'date' ? d.nasc_iso : d.nasc);
        if (d.obito) {
          aviso('nc-cpf_cnpj', '⚠ ATENÇÃO: consta ÓBITO' + (d.ano_obito ? ' (' + d.ano_obito + ')' : '') +
                ' - situação na Receita: ' + (d.situacao || '-'), '#ff5c5c');
        } else if (d.situacao && d.situacao !== 'REGULAR') {
          aviso('nc-cpf_cnpj', '⚠ CPF ' + d.situacao + ' na Receita Federal', '#ff5c5c');
        } else {
          aviso('nc-cpf_cnpj', '✓ CPF regular na Receita' + (d.situacao ? '' : ' (sem informação)'), '#2fbf71');
        }
      }).catch(function () {
        aviso('nc-cpf_cnpj', 'Consulta indisponível - preencha manualmente.', '#e0a400');
      }).then(function () { delete consultando['c' + c]; });
    }, 900);
  }

  // escuta os campos mesmo quando o formulário é montado depois (delegação)
  document.addEventListener('change', function (ev) {
    var id = ev.target && ev.target.id;
    if (id === 'nv-placa') placaSaiu();
    else if (id === 'nc-cpf_cnpj') cpfSaiu();
  }, true);
  document.addEventListener('focusout', function (ev) {
    var id = ev.target && ev.target.id;
    if (id === 'nv-placa') placaSaiu();
    else if (id === 'nc-cpf_cnpj') cpfSaiu();
  }, true);
})();
