# SISTEMA ATPV E AJUSTES — Documento do projeto

Atualizado em 07/12/2026. Este arquivo guarda tudo que foi decidido e feito para não se perder entre conversas.

## 1. O que é

Sistema web do escritório **Diego Despachante / Caetano Despachante Ltda** (Anápolis-GO).
- Produção: https://atpv-sistema.onrender.com (Render, Postgres)
- Código: GitHub `diego7327-sys/atpv-sistema` (Flask + Postgres, Python)
- Arquivos principais: `app.py` (ATPV-e, agenda/recursos, relatórios, login), `os_modulo.py` (Ordens de Serviço, financeiro, fiscal), `templates/index.html` (tela principal e ATPV), `templates/os_modulo.html` (tela das OS), `requirements.txt` (precisa ter `openpyxl`).

## 2. Regras de trabalho (não quebrar)

1. **Tudo novo é feito só no ramo `teste-os-bitdesp`** e testado (Postgres local + Playwright, com prints para o Diego). Só sobe para o `main`/produção depois do **"pode subir"** do Diego para aquela mudança.
2. O site de produção só é olhado (leitura), nunca alterado direto.
3. Prévia para o Diego testar: artifact "Prévia — Ordens de Serviço" (dados de exemplo em memória; recarregar a página apaga os testes).
4. Um passo de cada vez, com validação do Diego entre os passos. Respostas em português, curtas e diretas.
5. Nunca colocar o telefone antigo **(62) 3321-0040** em nenhum material. Celular principal (62) 99110-1506; escritório (62) 99267-3252.
6. Cliente nunca vê custo/margem. Lucro só o Diego ou quem ele autorizar. Funcionário só **informa** recebimento; **baixa** só quem tem permissão.
7. Não gravar senhas, tokens ou chaves em arquivos do projeto nem em commits, nem mostrar no chat. Chaves ficam só nas variáveis do Render.
8. Commits terminam com `Co-Authored-By: Claude ...` e o link da sessão.
9. **"NÃO PODE PERDER NADA DO QUE JÁ ESTÁ SALVO"**: migrações só aditivas (`ADD COLUMN IF NOT EXISTS`), nada é apagado de verdade.
10. Lojas/concessionárias (perfil empresa): só ATPV, sem valores, salvam antes de imprimir, nunca excluem. Relatórios e extratos só admin.

## 3. Numeração e integração (decisões do Diego)

- **Toda OS nova começa em 40000** (veículos, ATPV, recursos). O número do BitDesp fica só para consultar processos antigos (campo "Nº OS BitDesp").
- **Cada ATPV (cada placa) = uma OS**, não importa quem paga. Entra nos relatórios da garagem/concessionária, com opção de tirar a OS do relatório (ex.: cliente desistiu e foi feito outro ATPV).
- **Valor do ATPV é decidido em cada um** (não existe valor padrão). Sem valor o sistema leva direto ao campo "Valor do serviço". Botão **🎁 Cortesia** = OS concluída com R$ 0,00 e motivo CORTESIA.
- ATPVs antigos: só daqui para frente; cadastros de clientes e veículos que já existem são mantidos.
- **Agenda de Prazos** passou a se chamar **Recursos de Multa e Suspensão de CNH** e cria OS (valor, entrada, cortesia, ou vincular a OS existente).
- A aba antiga de recursos (tabela `processos`) **saiu do menu em 30/11, mas os dados ficam guardados** no banco.

## 4. O que já está pronto no ramo de teste

**Ordens de Serviço (modelo BitDesp)**
- Nova OS com veículo, cliente e responsável na mesma tela (blocos coloridos), tipo de processo, taxas/débitos/despesas, desconto, acréscimo, honorário, total e adiantado.
- Orçamento que vira OS (mesmas cores da OS; tipo de processo no bloco Serviços).
- Documento da OS no modelo BitDesp (A4), aba Requerimentos (6 modelos em PDF com carimbo e assinatura), pendências com atalhos.
- **Documentos do cliente** (aba 📁 Documentos da OS e ficha do cliente): CNH, RG, CPF, comprovante de endereço, contrato social, cartão CNPJ, procuração assinada etc. — PDF ou foto (vários de uma vez; foto é reduzida), com validade (aviso de VENCIDO) e observação. Ficam no cadastro (`cliente_documentos` + `arquivos`) e aparecem em todas as OS do cliente (e do responsável). Mostra o que falta (CNH, RG, comprovante). Apagar: só admin ou quem enviou.
- **Armazenamento no Cloudflare R2** (`armazenamento.py`): conta Cloudflare do Diego, bucket privado `diego-despachante-documentos` com trava "nunca-apagar-documentos" (retenção indefinida), token de conta `sistema-atpv` (Object Read & Write só nesse bucket). Variáveis no Render: `R2_ACCOUNT_ID`, `R2_BUCKET`, `R2_ACCESS_KEY`, `R2_SECRET_KEY`. Com elas, todo arquivo novo (documentos, comprovantes, NFS-e) vai para o R2; sem elas ou se o R2 falhar, fica no banco. Tabela `arquivos` ganhou `storage` (db/r2), `chave`, `excluido_em`. Nada é apagado de verdade: apagar documento do cliente vai para a lixeira (admin vê e restaura na ficha do cliente). Em Financeiro → Cadastros há o quadro "☁ Armazenamento" com o status e o botão para levar os arquivos antigos do banco para o R2 (cada um é conferido antes de sair do banco). Precisa de `boto3` no requirements. **Situação em 30/11:** R2 ativado (plano grátis 10 GB), bucket, trava e token criados; as 4 variáveis já estão salvas no Render (serviço atpv-sistema, https://dashboard.render.com/web/srv-d7jtgdqqqhas7393a4rg/env). A produção só passa a usar o R2 depois da subida.
- Requerimentos da OS (6 modelos): cada um tem **✍ Enviar para assinatura (link)** — mesmo fluxo ZapSign do ATPV (nível, copiar link, WhatsApp, conferir). Os links ficam na tabela `os_assinaturas` e aparecem na aba Requerimentos com a situação (⏳/✅).
- Botão Voltar para a tela de origem (cliente, veículos, financeiro, ATPV, recursos).
- Painel: OS abertas hoje/ontem/mês e por quem; relatório por funcionário (OS e orçamentos por dia/mês, aprovadas, concluídas, canceladas, faturamento, honorários, lucro — PDF e Excel).
- Relatório do cliente/garagem com placa, marca/modelo e chassi (PDF deitado e Excel), filtros e "☑ Escolher OS" para excluir OS.

**Financeiro e fiscal**
- Item REPASSE (dinheiro de terceiros: DUA, taxas DETRAN, vistoria) x HONORÁRIO (serviço do escritório).
- Recebimento em dinheiro/PIX/cartão (maquininhas **SICREDI, STONE, LISTO** — Listo cai no **BRADESCO**), parcelamento no cartão (retorno padrão R6, honorário padrão 0).
- Pagamento de taxa pelo valor real do DUA (diferença vira honorário); pagar todas as taxas pendentes de uma vez com comprovante.
- NFS-e por OS (anexo PDF/XML), lista de OS sem nota; recibo PDF (taxas pelo valor do DUA, honorário somado).
- Relatório do contador (Excel e PDF): regime **competência** (data da nota ou conclusão) ou **caixa** (data do recebimento) escolhido em Configurações; notas contam pela data de emissão.
- Regime de caixa: **taxas primeiro** (o dinheiro recebido cobre primeiro as taxas; o que sobra é honorário).
- **Conferência DIMP** por maquininha: bruto, repasse documentado, receita com nota, adiantamento (amarelo, DUA ainda não pago), diferença sem explicação (vermelho).
- Adiantamento parado há mais de 60 dias: alerta com 3 saídas — pagar a taxa, devolver ao cliente (com comprovante) ou reconhecer como receita.
- OS cancelada com dinheiro recebido: devolver (com comprovante) ou reter (vira receita e entra na lista sem nota).
- Importar extrato OFX/CSV (banco e relatório da maquininha) com conciliação automática e manual.

**ATPV-e integrado**
- Salvar histórico cria a OS (tipo ATPV). No histórico aparecem "OS nº" e "💰 Receber"; o status do ATPV (pendente/pago/cancelado/cortesia) vem da OS.
- Por que a OS de ATPV não tem Repasse: o valor do ATPV é todo serviço do escritório (honorário). Repasse só aparece se lançar taxa de terceiro.
- Só entra no Extrato do Financeiro quando o recebimento é registrado.
- Busca única: Vendedor, Comprador, Procurador, Contratante e Veículo procuram no cadastro do ATPV, nos clientes das OS e nos clientes de recursos/agenda; escolher a placa já preenche o vendedor com o proprietário.

**Recursos de Multa e Suspensão de CNH (antiga Agenda de Prazos)**
- Campos novos: CPF/CNPJ do cliente (com busca), placa, quadro "💰 Ordem de Serviço" (valor ★, 🎁 Cortesia, entrada recebida agora, "já existe OS? nº").
- Ao salvar cria a OS (40000+); se tiver entrada, abre na hora o recebimento com o valor preenchido.
- Tipo da OS automático: Recurso de Multa, Suspensão de CNH, Cassação de CNH, Transferência ou Outros. Despachante parceiro vira responsável pela OS.
- Lista mostra "OS 40xxx" e "💰 Receber" em cada processo.
- Campos (28/11): nº e **data do protocolo**, **data que vence** (aviso ⏰ na lista: vermelho vencido, laranja até 5 dias), **órgão autuador**, **autos de infração (AIT)** — vários, colar separados por vírgula, observação grande.
- **Dados para a procuração** (sexo, RG/órgão, CNH/UF, CEP com busca, endereço, nº, complemento, bairro, cidade, e-mail) e botão **📄 Gerar procuração em PDF** no modelo "Instrumento particular de mandato – processos administrativos de trânsito" (texto muda para suspensão/cassação ou multa, feminino/masculino, lista os AITs). Os dados completam o cadastro do cliente da OS.
- Botão **✍ Enviar para assinatura (link)**: mesmo fluxo do ATPV (ZapSign, escolha do nível, copiar link / WhatsApp / conferir status). O link fica guardado no processo (`assinatura_token/url/status`) e a lista mostra ✍⏳ / ✍✅.
- Qualificação do OUTORGADO da procuração fica em **Configurações → Procuração de recursos** (`rec_outorgado`, `rec_outorgado_end`; `**negrito**`).
- **Pesquisa automática**: marcar no processo + frequência (dia útil/semana/15 dias/mês) + próxima data. Para o robô: `GET /api/agenda/pesquisa/fila` (o que pesquisar hoje) e `POST /api/agenda/<id>/pesquisa {resultado}` (grava o resultado e agenda a próxima). O robô ainda não foi instalado.

## 4b. Atualizações de 01 a 07/12/2026 (todas já em produção)

**Ordens de Serviço / orçamentos**
- Orçamento: placa puxa só o veículo; não troca o dono da placa; **não conta como OS** (fora de "OS abertas hoje" e das somas); **Extrato de orçamentos** (viraram / não viraram, conversão, impressão, abrir e voltar) com **busca por placa, nome, CPF/CNPJ ou nº em qualquer data**.
- Orçamento sai **sem PIX** na imagem/mensagem (checkbox "Incluir PIX" desmarcado; OS continua com PIX).
- "Quem pediu/contato" fica só na OS (não vem da placa nem grava no veículo).
- Documentos do cliente: **uso contínuo** (CNH, contrato social, endereço) x **só desta OS**.
- Botão **📋 Copiar imagem** na aba Ordem de Serviço (copia a OS como imagem para colar no WhatsApp).
- CNPJ puxa razão social e endereço da Receita (BrasilAPI) — aba Cadastro completa sozinha quando o CNPJ está sem endereço (falta clicar Salvar).
- Aba Requerimentos: cartão **Procuração ATPV-e** — abre o ATPV-e com vendedor (cliente da OS) e veículo preenchidos; ao salvar liga na **mesma OS** (`os_vincular`), sem OS nova nem item novo. RG não é mais obrigatório no aviso "Falta no cadastro".
- Tabela de serviços (produção): ANTT INCLUSÃO R$ 320, ANTT 1º CADASTRO (sem valor), TRANSFERÊNCIA NOME R$ 335 (taxa 332), TRANSFERÊNCIA DE MUNICÍPIO R$ 75 (taxa DETRAN).
- Relatórios: filtro Parceiro, abrir OS e voltar, ficha do parceiro.

**ATPV-e**
- **Toda OS de ATPV nasce Em andamento** (cortesia mantém motivo CORTESIA). Salvar histórico com um clique (botão "Salvando…"); histórico com 🔄 Atualizar + automático a cada 5 min.
- **Link para o cliente preencher a procuração** (`link_cliente.py`, `templates/preencher.html`, rotas `/preencher/<token>`): o escritório só gera o link (48h); o cliente digita a placa (até 3 consultas), CPF/CNPJ primeiro com 🔍 Buscar (até 4 consultas), envia; vira "preenchido pelo cliente – aguardando conferência"; a conferência cria a OS e registra quem corrigiu o quê. Depois de enviar, o cliente já assina (ZapSign) com aviso "se não for o vendedor, não assine — encaminhe pelo WhatsApp" e passo a passo com ADICIONAR SELFIE.
- Assinatura sem e-mail não trava (`blank_email`) — vale para ATPV e requerimentos; na tela aparece "sem e-mail — não precisa".
- Aba Assinaturas abre no dia, com seta e período; hora de Brasília.

**Integração com a IA do WhatsApp (claude-whatsapp-diego)**
- `POST /api/integracao/link-cliente` com cabeçalho `X-Api-Key` = variável **`ATPV_LINK_API_KEY`** (no Render, grupo de ambiente **integracao-atpv-whatsapp**, ligado aos dois serviços; valor nunca no chat). Respostas: 401 chave inválida, 400 placa inválida, 404 placa não encontrada, 422 veículo de outro estado, 503 integração desligada; sucesso traz `link`, `placa`, `modelo`, `ano`, `expira`.

**Alfa (assistente do sistema)**
- Entende OS = O.S. = ordem de serviço = "cadastre este serviço"; ANTT INCLUSÃO x 1º CADASTRO (pergunta se só disserem ANTT).
- Lê anexos (CRLV-e, ATPV-e, CNH, comprovante) e cria OS completa; cliente CNPJ novo vem com endereço da Receita.
- Resposta vazia/cortada: pede de novo 1 vez (max_tokens 4000); se refizer a OS na mesma resposta, mostra só o último cartão.
- Anotação em OS ligada a processo de Recursos vai para a **observação do processo** (AITs como texto, sem mexer no campo AIT).
- Print com Ctrl+V cola em qualquer lugar do painel do Alfa.

**Outros módulos (de outras conversas, já no ar)**
- Consultas (laudo de leilão, Compra Segura, Premium, Consulta CPF, histórico, saldo das APIs), emissão de documentos/CRLV-e por estado, Comunicado de venda (Carven), tela /crlv para lojas, Boletos (DUA pelo robô do SNA), Certificados digitais (vencimento e senha criptografada), vendedores das lojas, atendimento avulso.

**Em avaliação:** Asaas (conta PJ; atividade de despachante aceita) para Pix por OS com baixa automática via webhook — integração só depois da conta aprovada e da chave sandbox no Render.

## 4c. Aba "✍ Assinar documento pronto" (08/12/2026 — ramo `assinar-documento-pronto`, aguardando o "pode subir")

- Pedido do Diego: qualquer procuração/requerimento já pronto (PDF feito fora do sistema) → colocar o arquivo, quem assina e o **celular (obrigatório)** → gerar o link da ZapSign igual ao do ATPV.
- `assinar_documento.py` (tabela `assin_documentos`), usa `app.config['ASSIN_CRIAR']` e `app.config['ZAPSIGN']`; o aviso da ZapSign (`/api/zapsign-webhook`) também atualiza esses documentos (gancho `ASSIN_DOC_WEBHOOK`).
- Tela: botão no menu ao lado de Recursos; PDF até 10 MB; nível de comprovação (padrão selfie, exige CPF); o link abre a mesma janela do ATPV (WhatsApp com passo a passo, copiar, conferir). Lista do dia com busca por data/nome/celular/CPF, situação e "Baixar assinado". Loja/concessionária não vê nem acessa.

## 5. Produção

- **30/11/2026: subiu para a produção** (main = 9c45183). Antes: ensaio com cópia do banco (nenhum dado antigo mudou) e cópia de segurança no Neon (projeto atpv-sistema → branch `backup-antes-subida-2026-11-30`, sem apagar automático). Conferido no ar: histórico do ATPV (1186) e agenda (83) preservados, clientes antigos sincronizados nas OS, R2 conectado.
- 30/11/2026 (tarde): etapa 3 no ar (main = f29956e). Produção = ramo `teste-os-bitdesp` igual ao `main`.
- 07/12/2026: tudo da seção 4b no ar. Subidas: `git rebase origin/main` + `git push HEAD:main`, esperar ~3 min e conferir no site.
- Como subir: trabalhar no `teste-os-bitdesp`, testar, pedir o ok do Diego e fazer fast-forward do `main` (o Render publica sozinho em ~1 min).
- Banco: Neon (conta GitHub do Diego), projeto `atpv-sistema`, branch `production`.
- Voltar atrás, se precisar: Render → Deploys → Rollback no deploy anterior (o banco novo continua compatível, só tem tabelas/colunas a mais).

## 6. Pendências (em ordem)

1. ~~Etapa 3: tirar "Recursos (antigo)" do menu~~ (feito 30/11: botão escondido; tabela `processos` intacta no banco).
2. Validar tudo com o Diego no uso real.
3. ~~Preencher Configurações → Procuração de recursos (OUTORGADO) na produção~~ (feito 30/11). Próximas subidas: conferir `openpyxl` e `boto3` no `requirements.txt`, cópia de segurança no Neon antes, migrações rodam sozinhas (tabela `migracoes`).
4. Testar o importador de extrato com arquivos reais do banco e das maquininhas.
5. Instalar o robô da pesquisa automática (consome a fila de pesquisa).
6. Asaas: quando a conta for aprovada, integrar Pix por OS (cobrança com nº da OS + webhook que lança o recebimento).
7. Servidor do WhatsApp (claude-whatsapp-diego): conferir que lê `ATPV_LINK_API_KEY` e manda no `X-Api-Key`.
8. Valor do ANTT 1º CADASTRO na tabela de serviços (Diego vai passar).

## 7. Observações técnicas

- Migrações controladas pela tabela `migracoes` (ex.: `os_fiscal_v3`, `os_fiscal_v4`, `os_func_v1`, `os_num_40000`).
- Ganchos entre módulos em `app.config`: `OS_DE_ATPV` (aceita `os_vincular`), `OS_ATPV_VALOR`, `OS_ATPV_APAGADO`, `OS_DE_AGENDA`, `OS_ATPV_ATUALIZA`, `AUTO_PLACA`, `AUTO_CPF`, `ASSIN_CRIAR`.
- Tabelas novas: `atpv_links` (link do cliente), `atpv_correcoes`; `atendimentos` ganhou `origem`, `conferencia`; `cliente_documentos.so_os`.
- Tabela `agenda` ganhou `os_id`, `placa`, `cliente_cpf`.
- Existe no repositório um arquivo `templates/index .html` (com espaço no nome) que não é usado — avaliar remoção junto com a subida.
