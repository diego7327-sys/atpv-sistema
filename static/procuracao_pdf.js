/* procuracao_pdf.js — modelo da PROCURAÇÃO (intenção de venda / emissão ATPV-e), uma folha só.
   Usado pelo ATPV (templates/index.html) e pela página do link do cliente (templates/preencher.html).
   Depende de: window.jspdf, g(campo), getCfg(), quemAssina(); preenche ASSIN_POS e PDF_LAYOUT. */
var ASSIN_POS = (typeof ASSIN_POS !== 'undefined') ? ASSIN_POS : null;
var PDF_LAYOUT = (typeof PDF_LAYOUT !== 'undefined') ? PDF_LAYOUT : null;
function montarPDF(){
  var cfg=getCfg(); var d=new Date();
  var ms=['Jan','Fev','Mar','Abr','Mai','Jun','Jul','Ago','Set','Out','Nov','Dez'];
  var dt=d.getDate().toString().padStart(2,'0')+'/'+ms[d.getMonth()]+'/'+d.getFullYear();
  var {jsPDF}=window.jspdf;
  var doc=new jsPDF({unit:'mm',format:'a4'});
  var W=210,ML=20,TW=170,y=20;
  function lnE(){doc.setDrawColor(26,26,46);doc.setLineWidth(0.8);doc.line(ML,y,ML+TW,y);doc.setLineWidth(0.3);y+=5;}
  function lnC(){doc.setDrawColor(190,190,190);doc.setLineWidth(0.3);doc.line(ML,y,ML+TW,y);y+=4;}
  function bar(t){doc.setFillColor(26,26,46);doc.roundedRect(ML,y,TW,5.8,1.5,1.5,'F');doc.setFont('helvetica','bold');doc.setFontSize(7.5);doc.setTextColor(255,255,255);doc.text(t,W/2,y+4.1,{align:'center'});doc.setTextColor(30,30,30);y+=8.6;}
  function cam(lb,val,x,cy,w){doc.setFont('helvetica','normal');doc.setFontSize(7);doc.setTextColor(120,120,120);doc.text(lb,x,cy);doc.setFontSize(9.5);doc.setTextColor(25,25,25);doc.text((val&&val.trim())?val:'_'.repeat(Math.max(4,Math.floor(w/2.2))),x,cy+4.5,{maxWidth:w});return cy+9;}
  function par(txt,x,cy,w,sz){doc.setFont('helvetica','normal');doc.setFontSize(sz||8.5);doc.setTextColor(40,40,40);var lines=doc.splitTextToSize(txt,w);doc.text(lines,x,cy);return cy+lines.length*3.9+1.5;}
  // Quando quem assina é um procurador, o documento ganha um bloco a mais.
  // O espaço entre as linhas encolhe um pouco para tudo continuar em 1 página.
  var A=quemAssina(), repTxt='';
  var LN = A.proc ? 8.5 : 9.6;             // passo de uma linha de campos
  doc.setFont('helvetica','bold');doc.setFontSize(13);doc.setTextColor(26,26,46);doc.text('PROCURAÇÃO',W/2,y,{align:'center'});y+=5.4;
  doc.setFontSize(9);doc.setTextColor(80,80,80);doc.text('INTENÇÃO DE VENDA E EMISSÃO ATPV-E',W/2,y,{align:'center'});y+=6;lnE();
  bar('DADOS DO PROPRIETÁRIO / VENDEDOR (OUTORGANTE)');
  cam('Nome completo',g('v_nome'),ML,y,108);cam('CPF / CNPJ',g('v_cpf'),ML+112,y,58);y+=LN;
  cam('RG',g('v_rg'),ML,y,38);cam('Órgão exp.',g('v_rg_org'),ML+42,y,35);cam('Estado civil',g('v_ecivil'),ML+81,y,89);y+=LN;
  cam('Endereço',g('v_end'),ML,y,108);cam('Bairro',g('v_bairro'),ML+112,y,58);y+=LN;
  if(A.proc){
    // Com o bloco do procurador o documento cresce, então o e-mail do
    // proprietário entra na mesma linha em vez de ocupar uma só dele.
    cam('Município / UF',g('v_cidade'),ML,y,44);cam('CEP',g('v_cep'),ML+46,y,28);
    cam('Celular',g('v_cel'),ML+76,y,38);cam('E-mail',g('v_email'),ML+116,y,54);y+=LN+0.4;lnC();
  } else {
    cam('Município / UF',g('v_cidade'),ML,y,58);cam('CEP',g('v_cep'),ML+62,y,34);cam('Celular',g('v_cel'),ML+100,y,70);y+=9.6;
    cam('E-mail',g('v_email'),ML,y,TW);y+=10;lnC();
  }

  if(A.proc){
    bar('REPRESENTADO POR PROCURADOR (QUEM ASSINA ESTE INSTRUMENTO)');
    cam('Nome completo do procurador',g('p_nome'),ML,y,108);cam('CPF',g('p_cpf'),ML+112,y,58);y+=LN;
    cam('RG',g('p_rg'),ML,y,34);cam('Órgão exp.',g('p_rg_org'),ML+38,y,30);
    cam('Celular',g('p_cel'),ML+72,y,40);cam('E-mail',g('p_email'),ML+116,y,54);y+=LN-0.6;
    if(g('p_instr')){
      doc.setFont('helvetica','normal');doc.setFontSize(7);doc.setTextColor(120,120,120);
      doc.text('Instrumento de mandato:',ML,y);
      doc.setFontSize(7.6);doc.setTextColor(25,25,25);
      doc.text(g('p_instr')+(g('p_instr_data')?', de '+g('p_instr_data'):''),ML+30,y,{maxWidth:TW-30});
      y+=3.4;
    }
    lnC();
    repTxt = 'O outorgante acima, neste ato representado por seu procurador '+
             (g('p_nome')||'—')+', CPF '+(g('p_cpf')||'—')+', nomeia como procurador: ';
  }

  y=par((repTxt || 'Nomeia como procurador: ')+cfg.nome+', código '+cfg.cod+', sito à '+cfg.end+' — CEP: '+cfg.cep+', para representá-lo junto ao DETRAN/GO para INCLUSÃO DE INTENÇÃO DE VENDA ou CANCELAMENTO ATPV e/ou EMISSÃO DA ATPV-E do veículo abaixo, podendo para tanto praticar quaisquer atos necessários para o fiel cumprimento deste Mandato, o que desde já fica dado por firme e valioso.',ML,y,TW,8.5);y+=2.5;
  bar('DADOS DO VEÍCULO');
  cam('Marca / Modelo',g('ve_modelo'),ML,y,108);cam('Ano fabricação / Modelo',g('ve_ano'),ML+112,y,58);y+=LN;
  cam('Placa',g('ve_placa'),ML,y,52);cam('Chassi',g('ve_chassi'),ML+56,y,TW-56);y+=LN+1.4;
  bar('DADOS DO COMPRADOR');
  y=par('Declaro que os dados abaixo são verdadeiros, assumindo inteira responsabilidade, isentando o despachante de qualquer infortúnio.',ML,y,TW,A.proc?7.4:8);y+=A.proc?0.5:2;
  cam('Nome completo do comprador',g('c_nome'),ML,y,108);cam('CPF / CNPJ',g('c_cpf'),ML+112,y,58);y+=LN;
  cam('RG',g('c_rg'),ML,y,52);cam('Valor da venda',g('c_valor'),ML+56,y,114);y+=LN;
  cam('Endereço completo',g('c_end'),ML,y,108);cam('Bairro',g('c_bairro'),ML+112,y,58);y+=LN;
  cam('Cidade / UF',g('c_cidade'),ML,y,58);cam('CEP',g('c_cep'),ML+62,y,34);cam('E-mail',g('c_email'),ML+100,y,70);y+=LN+1.4;
  lnC();y+=4;
  doc.setFont('helvetica','normal');doc.setFontSize(9);doc.setTextColor(50,50,50);doc.text(cfg.cidade+', '+dt,ML,y);

  // ── Mede o bloco de encerramento antes de desenhar e encaixa acima do rodapé ──
  // Assim a declaração e o carimbo nunca invadem o rodapé, e o espaço que sobra
  // vira folga para a assinatura do cliente.
  var decTxt='Declaro, sob as penas da lei, que a assinatura aposta neste instrumento foi colhida em '+
             'conformidade com o procedimento adotado, assumindo a responsabilidade civil e criminal '+
             'pelas informações e atos declaratórios aqui consignados, nos limites da atuação profissional.';
  // Com procurador o documento é mais longo: a declaração e o carimbo ficam
  // lado a lado em vez de um sob o outro, e assim tudo continua em 1 página.
  var cbW=70, cbH=21;
  var ladoALado = A.proc;
  var decW = ladoALado ? TW-cbW-6 : TW;
  var cbX  = ladoALado ? ML+decW+6 : (W-cbW)/2;
  doc.setFont('helvetica','normal');doc.setFontSize(7.2);
  var decLin=doc.splitTextToSize(decTxt,decW-10);
  var decH=7+decLin.length*3.1;

  // Rótulo sob a linha de assinatura. Com procurador ele ganha uma segunda
  // linha (CPF e de quem ele é procurador), que entra na conta do espaço.
  var subLin=[];
  if(A.proc){
    doc.setFont('helvetica','normal');doc.setFontSize(6.5);
    subLin=doc.splitTextToSize('CPF '+(g('p_cpf')||'—')+' — na qualidade de procurador de '+
                               ((g('v_nome')||'').toUpperCase()), TW/2-8);
  }
  var rotH=4+subLin.length*2.9;            // rótulo + linhas extras do procurador
  var meioH = ladoALado ? Math.max(decH,cbH) : decH+3.5+cbH;
  var fimH=rotH+5+meioH+3+10.4;            // rótulo + folga + declaração/carimbo + assinatura
  var TOPO_RODAPE=281.5;                   // o rodapé do documento começa em 285
  // Folga acima da linha: a assinatura do cliente é desenhada aí. Com
  // procurador o documento é mais longo, então a folga mínima é menor.
  var folga=A.proc?6:8;
  // Diagnóstico de layout: diz se o conteúdo coube na página sem apertar.
  PDF_LAYOUT = {y_antes_assinatura:+y.toFixed(1), fim_bloco:+(Math.max(y+folga,TOPO_RODAPE-fimH)+fimH).toFixed(1),
                limite:TOPO_RODAPE, folga_sobrando:+((TOPO_RODAPE-fimH)-(y+folga)).toFixed(1)};
  y=Math.max(y+folga, TOPO_RODAPE-fimH);

  doc.setDrawColor(120,120,120);doc.setLineWidth(0.3);doc.line(W/2+8,y,ML+TW,y);

  // Marca invisível que diz à ZapSign onde colocar a assinatura do cliente.
  // Texto branco sobre fundo branco: não aparece no documento impresso.
  var assX1=W/2+8, assX2=ML+TW, assY=y, H=297;
  doc.setFont('helvetica','normal'); doc.setFontSize(8); doc.setTextColor(255,255,255);
  var anc='<<signer1>>', ancW=doc.getTextWidth(anc);
  doc.text(anc, assX1+((assX2-assX1)-ancW)/2, assY-2.5);
  doc.setTextColor(0,0,0);

  // Guarda onde a linha ficou, em porcentagem da página, para mandar à ZapSign.
  ASSIN_POS = {
    page: 0,
    relative_position_left:   +((assX1 / W) * 100).toFixed(2),
    relative_position_bottom: +(((H - assY) / H) * 100).toFixed(2),
    relative_size_x: +((((assX2-assX1) * 0.62) / W) * 100).toFixed(2),
    relative_size_y: 9.42
  };

  doc.setTextColor(100,100,100);
  if(A.proc){
    doc.setFontSize(7.2);
    doc.text('Assinatura do Procurador — '+((g('p_nome')||'').toUpperCase()),W/2+8,y+3.6,{maxWidth:TW/2});
    doc.setFontSize(6.5);doc.setTextColor(130,130,130);
    doc.text(subLin,W/2+8,y+6.6);
  } else {
    doc.setFontSize(7.5);
    doc.text('Assinatura do Outorgante (Proprietário Vendedor)',W/2+8,y+4);
  }
  y+=rotH+5;

  // ── BLOCO DO DESPACHANTE (declaração + carimbo + assinatura) ──
  // Escreve o texto centralizado encolhendo a fonte até caber na largura pedida.
  function txtFit(t,cx,cy,maxW,sz,min){
    t=(t||'').toString();
    doc.setFontSize(sz);
    while(sz>(min||4) && doc.getTextWidth(t)>maxW){ sz-=0.2; doc.setFontSize(sz); }
    doc.text(t,cx,cy,{align:'center'});
  }

  // Declaração
  var yDec=y;
  doc.setDrawColor(190,190,190);doc.setLineWidth(0.3);
  doc.roundedRect(ML,yDec,decW,decH,1.5,1.5,'D');
  doc.setFont('helvetica','bold');doc.setFontSize(7);doc.setTextColor(40,40,40);
  doc.text('DECLARAÇÃO DO DESPACHANTE',ML+5,yDec+4.6);
  doc.setFont('helvetica','normal');doc.setFontSize(7.2);doc.setTextColor(50,50,50);
  doc.text(decLin,ML+5,yDec+8.4);
  // Lado a lado: o carimbo sobe para a altura da declaração.
  y = ladoALado ? yDec : yDec+decH+3.5;

  // Carimbo: atesto em cima, assinatura no meio, nome e código embaixo da linha
  doc.setDrawColor(70,70,70);doc.setLineWidth(0.4);
  doc.rect(cbX,y,cbW,cbH,'D');
  doc.setFont('helvetica','normal');doc.setFontSize(4.6);doc.setTextColor(30,30,30);
  var atesto=['ATESTO SOB AS PENAS DA LEI CIVIL E CRIMINAL',
              'QUE A ASSINATURA NA PROCURAÇÃO É',
              A.proc ? 'DE PRÓPRIO PUNHO DO PROCURADOR.' : 'DE PRÓPRIO PUNHO DO OUTORGANTE.'];
  atesto.forEach(function(l,i){ doc.text(l,cbX+cbW/2,y+3.4+i*2.5,{align:'center'}); });
  if(cfg.assinatura){
    // 'FAST' comprime a imagem dentro do PDF: o arquivo final fica pequeno
    // o bastante para subir no sistema do DETRAN.
    try{ doc.addImage(cfg.assinatura,'PNG',cbX+21,y+8.9,28,7,'assinDesp','FAST'); }
    catch(e){ try{ doc.addImage(cfg.assinatura,'PNG',cbX+21,y+8.9,28,7); }catch(e2){} }
  }
  doc.setDrawColor(70,70,70);doc.setLineWidth(0.25);
  doc.line(cbX+6,y+16.2,cbX+cbW-6,y+16.2);
  doc.setFont('helvetica','bold');
  txtFit((cfg.nome||'').toUpperCase(),cbX+cbW/2,y+18.5,cbW-10,5.2,3.4);
  doc.setFont('helvetica','normal');doc.setFontSize(4.8);
  doc.text('CÓD.: '+(cfg.cod||'—'),cbX+cbW/2,y+20.4,{align:'center'});
  y = (ladoALado ? yDec+meioH : y+cbH) + 3;

  // Linha de assinatura do despachante
  doc.setDrawColor(110,110,110);doc.setLineWidth(0.3);
  doc.line(W/2-38,y,W/2+38,y);y+=3.2;
  doc.setFont('helvetica','normal');doc.setFontSize(6.2);doc.setTextColor(110,110,110);
  doc.text('ASSINATURA DO DESPACHANTE',W/2,y,{align:'center'});y+=3.6;
  doc.setFont('helvetica','bold');doc.setTextColor(30,30,30);
  txtFit((cfg.nome||'')+(cfg.cnpj?', CNPJ: '+cfg.cnpj:''),W/2,y,TW,7.6,5);y+=3.4;
  doc.setFont('helvetica','normal');doc.setFontSize(6.5);doc.setTextColor(90,90,90);
  doc.text('Cód. interno: '+(cfg.cod||'—'),W/2,y,{align:'center'});

  y=285;doc.setDrawColor(190,190,190);doc.setLineWidth(0.3);doc.line(ML,y,ML+TW,y);y+=4;
  doc.setFont('helvetica','oblique');doc.setTextColor(150,150,150);
  txtFit(cfg.nome+' — Código DETRAN '+cfg.cod+' — '+cfg.end+' — CEP '+cfg.cep,W/2,y,TW,7,4.2);
  return doc;
}

