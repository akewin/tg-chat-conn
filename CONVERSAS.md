# Escolher a conta da conversa pelo Telegram

> Para continuar uma conversa original do Codex, use o bot Desktop pareado com uma pasta e `--allow-input`. Consulte [preparação](README.md#continuar-uma-conversa-no-desktop) e [todos os comandos](COMANDOS.md). A escolha do Telegram não altera a conta ativa do aplicativo.

## Primeiro acesso

1. No chat privado do bot, abra `/contas`. Se a conta não estiver listada, toque em **➕ Adicionar conta** e conclua o [login local](COMANDOS.md#adicionar-uma-conta-a-partir-do-telegram). Em [Apelidos](COMANDOS.md#apelidos), escolha o nome que substituirá **Conta N** nas telas do Telegram.
2. Toque em **Autorizar Conta N no PC**. No computador, confira a máscara, o tipo de espaço e o caminho do projeto. Só aceite se puder compartilhar o conteúdo das conversas desse projeto com o espaço escolhido. A pergunta do Windows expira em 90 segundos.
3. Volte a `/contas` e toque em **Usar Conta N**. O ✅ passa a indicar a conta de execução do Telegram. O nome da conta do servidor local de leitura e a conta da janela do Desktop podem ser diferentes.
4. Abra `/conversas` e escolha a conversa pelo título. Se você já a tinha selecionado, **Verificar conversa original** confere o ID, a árvore da sessão e o provedor. Se a conversa não aparecer, confira o projeto e a conta original.

## Como continuar a conversa aberta

Se o cabeçalho mostrar **Leitura**, a conta exibida identifica o servidor que abriu o histórico. Para enviar, toque em **Escolher conta de envio**. Se aparecer **Autorizar Conta N no PC**, conclua a autorização e abra `/contas` novamente. Toque em **Usar Conta N** e depois em **Verificar conversa original**. Confira o título da conversa e a linha **Envio** com a conta e o tipo de espaço escolhidos.

| Indicador no último turno | Próximo passo |
| --- | --- |
| 🟢 Disponível | A conversa estava livre na consulta. Com **Envio** e a conta correta, digite a mensagem no chat privado do bot e confirme o destino. |
| 🔒 Em uso no PC | Termine o turno e saia dessa conversa no cliente que a mantém aberta. Toque em **Atualizar disponibilidade**. Se a trava continuar, use [🔓 Liberar conversa do PC](#liberar-conversa-do-pc). |
| ⚪ Disponibilidade não confirmada | A leitura continua disponível. Confira o estado e o histórico original no PC e use `/atualizar` antes de digitar. |

O indicador é uma consulta pontual ao abrir ou atualizar o último turno. Ele leva em conta o estado, a fila e a trava nativa da conversa. A consulta não retoma a conversa, não reserva o envio e não cria vínculos no perfil. O bot confere novamente a exclusividade na confirmação. Uma mudança de conta, de turno ou de ocupação pode impedir o envio mesmo depois de um indicador verde.

## CLI gerenciada

A partir da 1.28.0, o Telecode usa a CLI gerenciada nos envios em modo **Conversa** com perfil isolado, tanto no privado quanto em grupos e tópicos. Continue escolhendo a conta e confirmando o envio como antes. A troca de conta vale para o próximo turno e pode enviar o contexto original ao espaço escolhido. Autorize somente contas que possam receber os dados do projeto.

| Situação | Caminho de envio |
| --- | --- |
| Conversa isolada com o executável 0.179.0 validado | CLI gerenciada por turno |
| Análise ou Desenvolvimento | App Server com o canal de ferramentas e as aprovações do projeto |
| Integração explícita ao Desktop | App Server no perfil local confirmado |
| Outra versão reconhecida pelo Telecode, sem suporte validado ao protocolo da CLI | App Server pelo perfil autorizado |
| Executável desconhecido, conta divergente ou trava ocupada | Envio bloqueado |

O modo gerenciado usa `codex exec resume` com o UUID original. A opção `--remote` aponta somente para um canal temporário em `127.0.0.1`, autenticado para uma conexão. O cliente recebe o texto pela entrada padrão. O App Server local do perfil autorizado mantém a mesma trava entre a retomada, as verificações finais e o envio com o identificador do recibo. Isso preserva a correlação da resposta em `/status`, inclusive se o cliente sair após o aceite. O bot encerra os processos daquele turno ao final.

Se a preparação for recusada, confira a conversa e revise o rascunho antes de confirmar novamente. Se o envio puder ter começado, consulte `/status`. Não há reenvio automático por outro executor. Uma conversa ainda aberta para escrita em outro cliente continua protegida. Use `/acompanhar` para aguardar a liberação.

A [prova com o Windows bloqueado](WINDOWS.md#prova-de-conceito-da-cli-gerenciada) exercitou a CLI direta com uma conversa sintética. A integração de produção usa o canal autenticado para acrescentar as verificações do Telecode. O computador precisa continuar ligado e sem suspensão.

## Modo integrado ao Desktop

O executor isolado é o padrão. Para usar o perfil local do Codex no Windows, escolha a conta fixa do tópico em **/conta**, abra **/modo** no mesmo tópico e toque em **Confirmar integração** em até dois minutos. Em um grupo sem tópicos, use os comandos no grupo vinculado. Para sair, use **/modo → Voltar ao isolado**. A mudança vale só para esse vínculo e invalida confirmações anteriores. Os avisos persistentes permanecem ativos.

- O perfil local é o que o servidor do Codex no Windows consegue confirmar. Pode divergir da seleção visível na janela. O login local e o login separado autorizado devem identificar o mesmo usuário e espaço. O bot não troca a conta no PC. Se o login local mudar, volte ao isolado e faça uma nova confirmação.
- A integração usa um processo do Codex iniciado em segundo plano no perfil local para retomar o ID original. Cada envio exige confirmação no Telegram. O Telecode confere conta, projeto, permissões, último turno, arquivos de origem, fila e exclusividade da escrita. O terminal continua desativado. Use o modo isolado para voltar à troca automática de contas.
- **A trava continua valendo.** A janela pode manter uma conversa ociosa carregada. A fila compartilhada não permite exigir que a conta e o último turno continuem os mesmos ao executar. Por isso o Telecode não deposita pedidos nessa fila. Use **/acompanhar**, aguarde o aviso, confira **/atualizar** e só então envie o pedido. A validação de históricos recuperados continua obrigatória.
- O fluxo não depende de cliques ou de uma janela desbloqueada. Com o Windows bloqueado, mantenha a sessão iniciada, o PC acordado e conectado, o bot ativo e os logins válidos. O bloqueio do Telecode em **/desparear** continua valendo. Se uma etapa exigir confirmação local ou novo login, aguarde o acesso ao computador.

## Liberar conversa do PC

### Retomar um turno interrompido

Um recibo pendente impede novos envios na própria conversa. As outras conversas vinculadas continuam acessíveis, mesmo em outra conta. O executor mantém uma tarefa por vez e as operações globais de cadastro, migração e saída segura continuam verificando todos os recibos.

O bot revisa interrupções durante o acompanhamento e em /status. Com a restauração automática habilitada, também revisa em segundo plano os recibos de tópicos com vínculo único, inclusive após reiniciar. A primeira consulta ocorre após pelo menos 30 segundos. Se a verificação falhar, uma nova tentativa pode ocorrer após cinco minutos. Um rascunho ou painel de confirmação recente adia a revisão.

O encerramento automático exige aceite do envio, mesma conta e árvore original, identificador do pedido, último turno interrompido sem resposta final, registro terminal estável, fila vazia e ausência de objetivo ou continuação pendente. O bot mantém a trava do Desktop. Um botão vencido consulta a conversa novamente sem executar a ação antiga. Só uma nova confirmação pode iniciar a continuação.

### Diagnóstico de interrupções no Windows

Em /status, **Verificando** indica preparação local. **Enviando** indica uma tentativa de iniciar o turno. Apenas após o aceite o bot informa que o Codex está respondendo. Se a preparação falhar, confira o motivo e use **Revisar rascunho** em até dez minutos da mensagem original. O texto fica em memória. Se o pedido já pode ter chegado ao Codex, confira o recibo antes de qualquer nova tentativa.

Desde a 1.27.1, se o executável principal do servidor estiver indisponível no Windows, o Telecode repete a busca duas vezes antes de consultar a versão indicada em `auto-update-version`. A alternativa deve estar em `releases` no mesmo pacote gerenciado, sem redirecionamento e com versão e SHA-256 reconhecidos. O bot não procura alternativas no PATH do Windows, não troca o perfil e não repete o envio. A trava de escrita da conversa é conferida separadamente.

Se o diagnóstico indicar uma worktree ausente, confira o diretório de execução das conversas e compare os anexos com `git worktree list --porcelain`. Um anexo antigo pode ser compartilhado por várias conversas. Sua ausência não prova perda do histórico nem autoriza remover o vínculo ou arquivar a origem.

### Origem ausente ao abrir uma conversa ramificada

Desde a 1.33.2, se o Codex informar que falta uma origem ao listar turnos no perfil isolado de uma conta autorizada, o Telecode verifica as dependências indicadas por `history_base` no projeto. A consulta pode vir do botão de um alerta privado. O leitor procura o ID exato de cada segmento em `sessions` e `archived_sessions`, inclusive em arquivos `.jsonl.zst`. O caminho da última parte no índice pode ser diferente da parte usada pela ramificação.

O processo mantém vínculos temporários protegidos contra escrita, verifica os fluxos compactados e os limites em bytes e repete somente a consulta de turnos uma vez. Não altera o índice, não desarquiva a origem e não repete o pedido. Uma origem ambígua, ausente, em uso sem prova de estabilidade ou inválida impede a recuperação. A cadeia aceita até 64 arquivos contando o alvo e até 4 GiB de dados descompactados para verificação. Se a leitura falhar, confira /status antes de repetir o pedido. A aprovação solicitada no Desktop continua independente da leitura do alerta.

Na 1.27.0, em tópicos com histórico recuperado, use /status para conferir as origens e toque em Liberar envio para validar a retomada. Se a origem estiver ocupada, o bot indica o nome quando disponível no mesmo grupo e acompanha a liberação com a retomada automática habilitada. Use /cancelar_aviso para parar. Consultar o estado não cria um aviso.

Uma origem pode depender de vários segmentos anteriores da mesma sessão. Em outra conversa ocupada, um segmento numerado ainda sem compressão exige proteção contra escrita, tamanho suficiente e prova de que o arquivo ativo é outro e descende dele. Os intermediários sem compressão também precisam estar protegidos. O executor percorre até 64 segmentos, confere o índice local, o projeto, a sessão, os vínculos e os arquivos originais. Uma origem ainda aberta para escrita continua bloqueada. O acompanhamento não arquiva conversas, não encerra tarefas e não envia pedidos.

A versão 1.30.0 reconhece também o executável assinado do VS Code 26.1215.40051 x64. A [trava](https://github.com/openai/codex/blob/rust-v0.179.0-alpha.5.1/codex-rs/rollout/src/writer_lock.rs) e a [retomada](https://github.com/openai/codex/blob/rust-v0.179.0-alpha.5.1/codex-rs/thread-store/src/local/live_writer.rs) coincidem com as da 0.179.0. A disputa em perfis temporários confirmou um único escritor e a sequência original de turnos com Desktop, VS Code e daemon. Essa admissão não altera o executor escolhido.

A partir da 1.26.1, a lista de versões aceitas também inclui o daemon 0.179.0 x64. A assinatura da OpenAI e o SHA-256 foram conferidos. A [trava de escrita](https://github.com/openai/codex/blob/rust-v0.179.0/codex-rs/rollout/src/writer_lock.rs) separa a aquisição por conversa e acrescenta uma operação de reparo. A [retomada](https://github.com/openai/codex/blob/rust-v0.179.0/codex-rs/thread-store/src/local/live_writer.rs) continua protegida. Os testes conferiram a disputa com Desktop e VS Code e os turnos originais recebidos pelo modelo simulado.

**Conversa disponível e aviso “Nada enviado”**

O indicador verde registra que a conversa estava livre na consulta. Ao confirmar, o bot também precisa identificar o executor e verificar os executáveis do Codex em execução no Windows. Em caso de falha, confira `/status` na mesma conversa. Se o pedido não foi aceito e o rascunho ainda estiver disponível, revise-o antes de confirmar novamente. Se houver recibo pendente, verifique o recibo antes de repetir o pedido.

O acompanhamento confere os processos do Codex a cada cinco segundos. O código antigo registrava apenas a etapa de verificação de processos. A partir da 1.26.0 o recibo diferencia tempo excedido, executor ausente, caminho indisponível, versão não validada, falha de leitura e inventário inválido. Desde a versão 1.30.4, uma falha temporária ao iniciar a consulta, listar processos, obter o caminho ou ler o executável permite uma segunda consulta completa após 250 ms. Arquivo ausente e conflito de compartilhamento têm avisos próprios. Acesso negado ao arquivo, mudança de identidade durante a leitura e versão desconhecida bloqueiam a operação imediatamente. Se a validação falhar, o bot interrompe o acompanhamento e mantém as proteções. Nenhum prompt é repetido.

Para revisar manualmente, abra o tópico original. Se o Codex recebeu o pedido e registrou uma interrupção antes da resposta final, pode já haver trabalho parcial. Evite reenviar o prompt.

1. No tópico original, abra **/status** e toque em **🔎 Verificar recibo**. O aviso também pode aparecer no fim do acompanhamento. Se o botão vencer, abra **/status** novamente.
2. Confira a conta e a conversa. **✅ Encerrar recibo** remove apenas o recibo local. A confirmação exige o mesmo pedido e turno, evento terminal de interrupção no arquivo original, conta autorizada, fila vazia e ausência de outra execução. Se o Codex Desktop mantiver a trava, o bot também confere a origem no índice local, a fila persistente, os objetivos e as continuações pendentes. Encerrar o recibo preserva a trava. Novos envios e retomadas aguardam a liberação.
3. Use **📝 Revisar pedido** para ler o turno original e digitar uma nova orientação. Para continuar, escolha **🔄 Continuar tarefa**, confira a instrução, a conta e as permissões e toque em **✅ Enviar continuação**. Só essa última ação solicita um novo turno. O botão apresenta a mensagem “Continue a tarefa interrompida de onde parou.” Verifique efeitos externos antes de repetir operações.
4. Se o recibo já foi encerrado, **/status** oferece a continuação enquanto a interrupção verificada ainda for o último turno e o envio estiver disponível. Os botões de recibo valem por dois minutos e são de uso único.

Se o envio nunca foi confirmado e o último turno está concluído, confira no PC se a tarefa chegou a executar antes de assumir o encerramento manual. Esse fluxo não oferece continuação automática. Se o vínculo, o histórico, a conta ou o estado da execução não puderem ser validados, o recibo permanece pendente. No privado, use **/status** e **Revisar recibo local** na conta e na conversa do envio. Após encerrar um recibo de interrupção confirmada, **📝 Revisar pedido** abre o histórico com a opção **🔄 Continuar tarefa**. Confira a instrução antes de autorizar o novo turno.

A etapa registrada em novos incidentes indica onde a verificação falhou. A causa pode exigir investigação. Recibos antigos não contêm esse diagnóstico. O bot não grava o prompt no recibo, não arquiva a conversa e não altera a worktree.

### Acompanhar sem arquivar

Quando uma mensagem encontra a conversa ocupada antes do envio, o Telecode tenta ativar o aviso automaticamente com a retomada habilitada. O diagnóstico informa a trava de escrita, a atividade conhecida, filas, objetivos e vínculos. O Windows pode identificar o aplicativo quando há um único processo reconhecido com o arquivo da trava aberto. Se a identificação for inconclusiva, o bot informa a incerteza. Caminhos e identificadores de processo ficam no PC.

O diagnóstico da worktree distingue diretório ausente, presença dos metadados Git e estado não confirmado. Também pode indicar quantas conversas compartilham o vínculo. Uma pasta ausente pode indicar um vínculo antigo. Isso não autoriza arquivar, desvincular, recriar a pasta ou ignorar a trava.

O rascunho fica somente na memória do bot por até 10 minutos desde a mensagem original. Reiniciar o bot descarta esse texto. Mantenha a mensagem original intacta e use **Revisar rascunho** antes de confirmar. Se expirar, envie o texto novamente depois do aviso. Um pedido de acompanhamento já salvo pode continuar após a expiração.

No privado, selecione a conta autorizada e abra a conversa. No grupo, entre no tópico vinculado. Envie **/acompanhar** ou toque em **🔔 Avisar quando livre**. Se estiver no painel de arquivamento, escolha **🔔 Aguardar sem arquivar** antes de arquivar. Mantenha a retomada automática habilitada em Permissões.

- Pode mudar de conversa no Telegram e reiniciar o Telecode AI. O pedido fica nas preferências assinadas do pareamento, sem textos, rascunhos, títulos ou autorização de envio. Cada tópico é independente do privado.
- Com o bot em execução, o Windows é consultado periodicamente. Com a trava ativa, a nova consulta ocorre em cerca de 12 segundos, sem abrir uma sessão do Codex por tentativa. Com mais conversas, envios ou indisponibilidade do servidor, a espera pode ser maior.
- Quando a trava desaparece, o bot confere a conta, a sessão, o projeto, a árvore original, o turno mais recente e a fila. Em tópicos recuperados, também exige a verificação do histórico pelo conector nativo. Mantenha o espaço correto selecionado no Desktop. Uma mudança no histórico pode exigir nova auditoria.
- A confirmação de disponibilidade atualiza o fixado da conversa ativa e envia o aviso no destino que pediu o acompanhamento. Se estiver em outra conversa no privado, abra a original em **/conversas**. Revise o saldo e o último turno. O bot nunca envia o texto anterior automaticamente. A disponibilidade é momentânea e o envio continua exigindo confirmação.
- Use **/atualizar** para consultar, **/cancelar_aviso** na mesma conversa para parar ou desative a retomada para remover todos os pedidos. Se trocar o vínculo ou a conta no tópico, peça o acompanhamento novamente.

O acompanhamento continua enquanto o Desktop mantém a trava. Não há prazo para o PC liberar a sessão. O bot não interrompe tarefas nem arquiva, desarquiva ou remove travas nesse modo. Para a alternativa com intervenção no PC, siga as instruções abaixo.

### No tópico ou grupo vinculado

Envie `/liberar` no próprio tópico ou grupo. Se o fixado mostrar **🔓 Liberar**, você também pode tocar nele para acompanhar a liberação natural por até 2 minutos. A opção **📦 Preparar liberação pelo PC** abre a conferência sem esperar o prazo. Um histórico ainda pendente mostra o progresso. Para conversas recuperadas, mantenha a conta e o espaço do tópico ativos no Codex Desktop.

1. **Aguarde o painel 📦 Liberação pelo PC antes de arquivar.** Confira o projeto, a conta e o título. Se houver ambiguidade, atividade, terminal em uso, automação, fila ou conversas vinculadas, cancele.
2. Se a sessão estiver ociosa, escolha **⋯ → Arquivar** no Codex Desktop apenas nessa conversa. A posição na barra lateral pode mudar.
3. Em até 3 minutos, toque em **✅ Já arquivei · restaurar** na mesma mensagem do Telegram. O bot revalida o vínculo e os participantes e solicita a restauração do ID original pela API local. Se a confirmação falhar ou expirar, verifique as arquivadas e restaure pelo PC.
4. Aguarde o fixado atualizado. Se o histórico mudou, consulte `/status` e aguarde a nova conferência. Quando a conversa estiver disponível, confira a conta e o saldo, digite sua mensagem e confirme o envio.

A confirmação vale uma vez e só no grupo, tópico, mensagem e vínculo de origem. O bot não remove arquivos de trava, não arquiva outras sessões e não repete mensagens. A restauração verificada pode alterar a hora de modificação do arquivo. Para reaproveitar a auditoria, o bot exige o mesmo conteúdo, a mesma identidade do arquivo, a mesma sessão nativa e a mesma sequência de turnos e estados.

### No privado

Deixe o Desktop e o VS Code abertos nas outras conversas. Escolha a conta de envio em `/contas` e abra a conversa desejada em `/conversas`. Se o último turno estiver concluído e o Windows confirmar a trava, envie `/liberar` ou toque em **🔓 Liberar conversa do PC**. Se houver um envio em acompanhamento, consulte `/status` antes.

1. Confira o projeto, a conversa e a conta. Toque em **Confirmar e acompanhar** em até 60 segundos. **Cancelar** volta ao histórico.
2. Aguarde até 2 minutos no mesmo painel ou toque em **Verificar agora**. Se o PC soltar a trava, o bot confere o histórico e mostra **🟢 Disponível**. Toque em **Continuar conversa original** e confira a linha **Envio** antes de escrever. Nada é enviado automaticamente.
3. Se a trava persistir, toque em **Trava persistente · liberar no PC**. Você pode escolher essa opção já na primeira confirmação. Essa opção exige uma conta autorizada para o projeto. Aguarde a tela **Liberação assistida** antes de arquivar, pois o bot precisa registrar a identidade do arquivo original enquanto a conversa ainda está visível.
4. No Desktop, confira novamente se é a conversa certa e se está ociosa. Se houver título ambíguo, tarefa, terminal ativo, mensagem na fila, automação ou conversa vinculada, cancele. O [Codex pode arquivar conversas filhas junto com a principal](https://learn.chatgpt.com/docs/app-server#archive-a-thread). Se estiver tudo livre, abra o menu da conversa e escolha **Arquivar**. A posição na barra lateral pode mudar.
5. No mesmo painel do Telegram, toque em **Já arquivei · confirmar restauração** em até 3 minutos. O bot confere a conversa arquivada, solicita ao servidor local a restauração daquele ID e verifica a integridade de novo. Só prossiga com **🟢 Disponível**. Se aparecer outra trava, aguarde e use `/atualizar`.

### Segurança e confirmação

**Se o painel expirar, o bot reiniciar ou a confirmação falhar**, confira a lista de conversas e as arquivadas no PC. Se a original continuar arquivada, desarquive-a pelo Desktop. Volte por `/conversas` e confira o último turno. Não repita o arquivamento para recuperar uma confirmação perdida.

O [cancelamento de inscrição do App Server](https://learn.chatgpt.com/docs/app-server#unsubscribe-from-a-loaded-thread) vale para a conexão que fez o pedido. Os 60 segundos de inatividade padrão contam depois que a última conexão sai da conversa. Trocar de aba pode deixar o Desktop inscrito. Outro processo não consegue retirar essa inscrição com segurança. O bot nunca arquiva por conta própria, encerra aplicativos ou remove arquivos de trava. O PC é necessário quando o cliente mantém a conversa carregada.

### O que o bot confere

O pedido existe em memória e vale para o proprietário pareado, o painel, o projeto, a conta, a sessão e o último turno selecionado. A confirmação é de uso único. Abrir outra conversa ou usar `/desparear` invalida o pedido. O bot verifica a fila, o objetivo, os vínculos de criação e anexos registrados no índice nativo, os recibos de envio e a trava do Windows. O estado de terminais e tarefas em outro cliente exige conferência no PC.

A verificação compara o ID da conversa, a sessão, o provedor, o último turno, o caminho, a identidade do arquivo, o tamanho e o SHA-256 do conteúdo. A restauração pode atualizar os horários do arquivo e da conversa. O bot preserva as demais verificações e recusa dados ausentes ou incompatíveis. Os índices do Codex são consultados em modo de leitura. Somente o servidor local original pode receber `thread/unarchive`. O bot não copia, reescreve nem resume o histórico.

## Para enviar

1. Deixe o PC ligado com o bot em execução. Conclua o trabalho na conversa escolhida e libere-a no PC, inclusive em terminais e automações. O Codex Desktop e o VS Code podem continuar abertos em outras conversas. Trocar de aba pode deixar a anterior carregada por algum tempo.
2. Abra o último turno da conversa. **Turno anterior** serve para leitura. Volte ao turno recente antes de escrever.
3. Digite o texto. Confira a conta, o tipo, o título e o projeto. Se o destino estiver errado, cancele. O envio poderá levar o contexto original, inclusive conteúdo anterior, para outra conta ou organização.
4. Escolha **Enviar e receber esta resposta** ou **Enviar e consultar manualmente**. Se faltar a confirmação de entrega, use `/status` antes de repetir. O tempo máximo de execução do bot é de 15 minutos.
5. Após a resposta automática, digite a próxima mensagem diretamente. Na consulta manual, confira primeiro **/status**. O bot valida de novo o destino e a disponibilidade antes de enviar. Use **/atualizar** se quiser reler o último turno.

### Rascunho e troca automática

- Se a conversa ficar ocupada, aguarde a liberação e toque em **📝 Revisar rascunho**. O botão só prepara outra confirmação. Se o último turno mudar no privado, confira o trecho recente antes de revisar.
- Cada confirmação vale uma vez. Uma mudança automática de conta antes do envio exige conferir o novo destino. A conta indicada como próxima depois da resposta pode mudar de novo até a confirmação.
- O bot mantém só o rascunho atual em memória por até dez minutos desde a digitação. Revisões não renovam o prazo. Cancelar, abrir outro painel, escrever outro pedido, trocar de vínculo ou reiniciar pode descartar o texto. No grupo, a mensagem de origem deve continuar íntegra no mesmo tópico.
- Se a entrega ficou incerta, consulte **/status** antes de repetir. O bot não reenvia sozinho. A conversa original permanece no Codex com as mesmas verificações de acesso e de bloqueio.

Para alternar, termine o envio anterior, escolha outra conta autorizada em `/contas` e use **Verificar conversa original**. Rascunhos anteriores à seleção são descartados. A troca por limite ou prioridade depende do modo escolhido e de uma conta autorizada para o projeto. Uma recusa do Codex ou uma sessão expirada não autoriza repetir o envio.

## Permissões

| Ação | Efeito |
| --- | --- |
| Cadastrar pelo `/contas` | Cria um perfil para cotas. Não habilita envios. |
| Autorizar no PC pelo `/contas` | Permite usar o perfil nas conversas da pasta indicada. Outra pasta exige nova confirmação. |
| Escolher a conta | Vale até mudar de conta, revogar ou ativar a [prioridade por conversa](COMANDOS.md#prioridade-por-conversa) ou ocorrer uma [troca automática por limite](COMANDOS.md#troca-automática-por-limite) habilitada por você. A [retomada automática](COMANDOS.md#retomada-automática) exige nova verificação a cada reinício. |
| **Permissões do projeto** → **Revogar** | Retira a autorização do perfil para esse projeto após a confirmação no PC, mantendo a consulta de limites. |
| Reconectar um perfil | Substitui a sessão de limites daquele usuário e espaço. Autorize conversas de novo. |
| `/desparear` | Revoga o pareamento e interrompe o executor do bot. Não desfaz um envio já aceito nem apaga mensagens no Telegram. |

Use o chat privado apenas para conteúdo apropriado ao Telegram. Não envie chaves, segredos ou material que não possa circular no espaço de destino. O login usa o cofre do Windows. A confirmação local é independente da aprovação de cada mensagem.

## Entrega e recuperação

No privado com **Enviar e receber esta resposta** e nos tópicos, o recibo de execução e o diário de entrega são criados juntos. Após a conclusão o bot consulta o turno original pelo identificador do pedido, confere a conta, o projeto e o destino e publica a resposta antes de atualizar a comparação semanal e o fixado. **Enviar e consultar manualmente** continua sob demanda e fica fora das métricas de entrega automática.

Se a leitura falhar ou o bot reiniciar antes de publicar, ele tenta recuperar a resposta por até uma hora a partir da confirmação. O intervalo aumenta até cinco minutos. No privado, a retomada automática e a seleção original salva são necessárias para a recuperação em segundo plano. Em grupos, o vínculo, a versão, o tópico e as permissões precisam continuar válidos. O processo nunca cria outro turno. Em caso de recusa por excesso de solicitações, respeita a espera indicada pelo Telegram.

Se a conexão cair durante a publicação ou faltar confirmação após reinício, o Telegram pode já ter aceitado a mensagem. O bot não publica outra cópia automaticamente. Confira `/status` e leia o original em `/historico`. Isso também vale quando a entrega expirar ou a seleção mudar.

Em **/desempenho**, a preparação vai da confirmação até o aceite do Codex, a execução vai até a observação do fim do turno e a entrega termina no aceite do Telegram. Aceite não indica leitura no celular. A mediana e o P95 usam apenas etapas com as duas marcas de tempo válidas, inclusive o tempo de recuperação. O diário guarda identificadores técnicos, assinaturas, estados, contadores e horários no SQLite dos recibos, sem textos ou títulos. A cada nova reserva automática são descartados registros com mais de 14 dias.

## Recuperação

- **Conversa em uso** — nada foi enviado. Libere a conversa nos clientes que ainda a mantêm carregada e aguarde. Toque em **Atualizar conversa** ou use `/atualizar`, confira o último turno e envie o texto de novo. Para continuar em outro assunto, toque em **Escolher outra conversa**. O bot não desconecta outros clientes nem repete a confirmação.
- **Versão ou trava não confirmada** — os envios ficam bloqueados até a verificação da instalação no PC. A consulta do histórico continua disponível. Não apague arquivos de trava nem crie vínculos manualmente. Se um perfil antigo tiver sua própria pasta de travas, o bot a preserva. Depois de concluir as operações, reconecte o perfil e autorize o novo cadastro em `/contas`.
- **Outra sessão, projeto, provedor ou histórico incompatível** — o envio é recusado. Confira a pasta autorizada e volte ao perfil original. O bot não cria uma cópia para contornar a recusa.
- **Sem confirmação do envio** — não repita o texto. Use `/status`. Se a retomada estiver desativada ou falhar, selecione a mesma conta e a mesma conversa para consultar o recibo. Se o resultado continuar incerto, confira o turno original antes de encerrar o recibo no botão de revisão.
- **Saldo insuficiente ou sessão inválida** — consulte `/limites`. Escolha outra conta autorizada ou reconecte a anterior e autorize as conversas pelo PC.

## Como a sincronização funciona

O [App Server do Codex](https://learn.chatgpt.com/docs/app-server) permite retomar uma conversa armazenada por ID. Na versão testada, 0.177.4, o pedido de fila `thread/queue/add` não define o usuário de execução. Outro cliente pode consumir essa fila. O bot usa `thread/resume` e `turn/start` no processo do perfil escolhido. `CODEX_HOME` aponta para a sessão autorizada. `CODEX_SQLITE_HOME` aponta para o armazenamento nativo do PC. O bot não modifica diretamente a base de conversas nem edita arquivos de histórico.

O fluxo exige conversa paginada, arquivo local original, provedor OpenAI, mesmo projeto e último turno concluído. Ele verifica usuário, espaço, sessão, cota, pasta, ID, fila e revisão. O padrão é Conversa, sem acesso a arquivos. No aplicativo Windows, [Análise e Desenvolvimento](WINDOWS.md#execução-pelo-telegram) permitem operações específicas por uma ferramenta local do Telecode. O terminal do Codex fica desabilitado. Se a ferramenta ou a trava exclusiva da sessão original não puder ser confirmada, o envio com acesso ao projeto é recusado. O bot não envia resumos ou histórico reconstruído. O Codex controla sua própria janela de contexto e pode fazer compactação interna.

## Bloqueio por conversa

O histórico pode aparecer atualizado enquanto outro processo mantém contexto anterior em memória. Por isso o bot usa o [bloqueio nativo do Codex](https://github.com/openai/codex/blob/rust-v0.177.4/codex-rs/rollout/src/writer_lock.rs) para que só um processo por vez possa escrever no mesmo ID. Na primeira tentativa de envio autorizada, o bot cria no perfil selecionado uma junção do Windows apenas para a pasta `thread-writer-locks` do Codex local. Ela permanece no perfil e não inclui autenticação, configuração nem sessões. Consultar limites, escolher a conta e ler o histórico não criam o vínculo.

Na [retomada](https://github.com/openai/codex/blob/rust-v0.177.4/codex-rs/thread-store/src/local/live_writer.rs#L89-L100), o próprio App Server adquire a trava antes de carregar o contexto. O bot confere a pasta e o bloqueio efetivo do arquivo da conversa após a retomada, imediatamente antes do envio e durante o acompanhamento. O processo do perfil encerra ao fim da execução. Os recibos evitam repetir um pedido sem confirmação. O bot mantém um envio por vez e permite que os editores trabalhem nas demais conversas.

Para [novos tópicos](TOPICOS.md#sincronização-por-grupo), o conector nativo cria apenas uma sessão vazia e define o nome no ID recém-criado. O Codex pode omitir sessões sem turnos na listagem. Apenas o vínculo de origem correspondente permite a leitura direta de uma sessão vazia com ID raiz, arquivo original e projeto verificados. Na primeira retomada, o registro local de configuração pode acrescentar um único evento `thread_settings_applied`. O executor verifica o hash do prefixo, a identidade do arquivo, o projeto, o provedor e as permissões do registro. Qualquer outro acréscimo interrompe o envio. O teste de integração confere a primeira mensagem e a leitura posterior no histórico original.

O mecanismo é interno ao Codex. A validação em [conversation_lock.py](core/conversation_lock.py) reconhece os executáveis Windows x64 testados das versões 0.177.1, 0.177.3, 0.177.4, 0.178.0-alpha.5, 0.178.0 e 0.179.0 pelo SHA-256. A versão exibida no aplicativo, por si só, não autoriza o envio. Para o daemon 0.178.0, a assinatura da OpenAI foi validada e o [código da trava](https://github.com/openai/codex/blob/rust-v0.178.0/codex-rs/rollout/src/writer_lock.rs) coincidiu com o da 0.177.4. A disputa entre processos e o contexto recebido pelo modelo foram testados com sessões descartáveis. A primeira conferência pode levar até 5 min quando há várias instalações no PC. O bot reaproveita os resultados enquanto os arquivos permanecem iguais. Se o tempo acabar, o pedido é recusado antes da retomada. Use clientes locais no mesmo perfil padrão do Windows. Não aponte outros perfis para o mesmo índice com pastas de travas independentes. Clientes personalizados, gravações externas e outros computadores estão fora dessa proteção.

### Codex Desktop 26.1212.5555.0 no Windows

O pacote da Microsoft Store contém o executável x64 0.178.0-alpha.5 com assinatura válida da OpenAI. As nove seções do executável coincidiram com as da extensão do VS Code 26.1212.42035. Os arquivos têm assinaturas distintas e cada um exige seu próprio SHA-256 na lista. O [código da trava](https://github.com/openai/codex/blob/rust-v0.178.0-alpha.5/codex-rs/rollout/src/writer_lock.rs) e a [retomada da escrita](https://github.com/openai/codex/blob/rust-v0.178.0-alpha.5/codex-rs/thread-store/src/local/live_writer.rs#L92-L110) coincidiram com os da versão 0.178.0.

Para validar uma atualização, confira a procedência, a assinatura e a implementação. No [ambiente de testes descartável](AGENTS.md#validação-no-windows), indique os executáveis conferidos do Desktop, do VS Code e da CLI. Execute primeiro `test_simultaneous_resume_has_one_writer_and_preserves_turns` antes de aceitar um novo hash. O teste verifica a trava no Windows, exige um único vencedor entre três tentativas simultâneas no mesmo ID e confere cada mensagem na requisição seguinte ao modelo local. Um executável desconhecido deve continuar bloqueando o envio até ser validado.

A [integração](tests/test_conversation_integration.py) mantém processos locais em outras conversas, verifica a sequência Desktop → Telegram → VS Code → Desktop, confere o contexto recebido pelo modelo simulado e disputa a retomada do mesmo ID. Os testes de [travas](tests/test_conversation_lock.py) e [permissões](tests/test_conversation_accounts.py) cobrem desvios de pasta, exclusividade, consentimento, troca de identidade, recibos e falhas.
