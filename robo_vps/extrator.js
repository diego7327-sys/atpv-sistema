() => {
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
    numero: campo('N° do Processo'),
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
}
