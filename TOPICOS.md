# Grupos privados por projeto

> Disponível no modo Desktop com projeto e envio habilitados. Cada tópico aponta para uma conversa original do Codex e uma conta de envio autorizada. A administração e os alertas do Desktop continuam no privado. Consulte também os [comandos](COMANDOS.md) e as [travas de conversa](CONVERSAS.md#bloqueio-por-conversa).

## Separação de projetos

Cada grupo tem um único projeto. Um projeto aceita vários grupos. No Windows selecione a pasta em **Meu bot → Configurar**, mantenha o envio habilitado e autorize pelo menos uma conta para o projeto antes de escolher conversas. Em **Contas e tópicos → Tópicos**, selecione o grupo desejado ou **Vincular outro grupo** e informe o ID negativo do grupo. O aplicativo verifica as permissões e pede confirmação no PC. A administração mostra os grupos do projeto selecionado. Para gerenciar os demais, selecione a pasta correspondente.

Os novos vínculos guardam a pasta original nas preferências locais assinadas. Grupos já configurados continuam atendendo no respectivo projeto depois que a pasta do privado muda, desde que as permissões continuem válidas. Para vínculos anteriores à versão 1.3 sem caminho salvo, gerencie o grupo na pasta de origem antes de mudar de projeto. Uma pasta ausente ou redirecionada impede o acesso. Um grupo já vinculado não pode ser cadastrado simultaneamente em outro projeto. Desvincular não apaga o histórico do Telegram. Para não misturar históricos, use grupos distintos.

Em grupos sem tópicos, escolha uma única conversa pelo Windows ou pelo botão **Vincular conversa ao grupo** no privado. Para trocar de conversa, desvincule a atual primeiro. Em grupos com tópicos, todas as conversas precisam pertencer à mesma pasta. Os números de tópicos podem se repetir entre grupos sem compartilhar contas, botões ou confirmações. O filtro valida a pasta e a sessão original. Não classifica semanticamente as perguntas e não limita, por si só, o acesso do Codex a arquivos do computador.

## Autorizar o grupo

1. Crie um grupo privado exclusivo para você e o bot, se desejar habilite **Tópicos** e mantenha o grupo sem nome público, localização ou canal vinculado. Você precisa ser o proprietário. Não adicione terceiros, não compartilhe links de convite e revogue convites anteriores.
2. Adicione o bot como administrador com **Fixar mensagens** e, nos fóruns, **Gerenciar tópicos**. Se o Telegram impedir a adição, confira a opção de permitir grupos no BotFather. Pode manter o modo de privacidade ligado. [Permissões de tópicos](https://core.telegram.org/bots/api#createforumtopic) e [mensagens entregues a administradores](https://core.telegram.org/bots/faq#what-messages-will-my-bot-get).
3. No grupo ou no **Geral** do fórum, envie `/vincular` pela sua conta pareada, sem o modo de administrador anônimo. O bot envia a solicitação ao seu chat privado.
4. Em até cinco minutos, abra `/topicos` no privado. Confira o grupo, toque em **Autorizar no PC** e confirme no Windows em até 90 segundos. Confira nome, identificador e projeto. Recusar ou deixar expirar mantém o acesso bloqueado.

## Ativar ou desativar tópicos no Telegram

Ao detectar a conversão, o bot suspende o vínculo e avisa no privado. Toque em **Revisar migração** ou abra **/topicos** no projeto de origem. A verificação ocorre ao consultar o grupo e no rodízio de 90 segundos com a retomada ativa. Mantenha apenas você e o bot, com permissão de fixar mensagens e de gerenciar tópicos em fóruns.

- **Ao ativar tópicos**, escolha a conversa original e confira conta, título e projeto. O bot cria um tópico, publica o novo fixado e inicia a sincronização assistida se a retomada estiver ativa.
- **Ao desativar tópicos**, selecione a conversa que continuará no grupo inteiro. Os demais vínculos deixam de funcionar. Os históricos originais ficam no Codex e podem ser vinculados novamente pela pesquisa. Não há mesclagem de conversas.
- **Configurar manualmente** mantém o projeto e remove os vínculos de conversas após confirmação. Use essa opção se a conta estiver indisponível ou se quiser escolher outra sessão. Mensagens e fixados antigos ficam no Telegram.

A migração só reconhece mudança de ID informada por uma mensagem de serviço do Telegram. Confira os dois IDs e confirme também no PC. Se o evento não chegar, não há identificação pelo nome. Confira o grupo antigo e vincule o novo manualmente. Uma falha na criação do tópico bloqueia nova criação automática. Confira se ele já existe e, após a configuração manual, use **/vincular** dentro dele.

Durante a revisão, o bot mantém o cadastro anterior suspenso, descarta confirmações de envio e exige sessão e histórico originais válidos. A migração não inicia turnos. Conclua envios pendentes antes de confirmar. As regras de retenção de **Permissões** continuam valendo.

Se a migração ficar pausada por falta de permissões, confira o aviso no privado. No grupo, toque no nome → Editar → Administradores → bot. Habilite as permissões indicadas, salve e toque em **Verificar permissões** no privado. A verificação periódica avisa quando o grupo estiver pronto. A migração continua exigindo confirmação.

## Status dos tópicos

No privado, abra **/topicos → Administrar grupo → 🎨 Status**. Confira o grupo e o modo atual. Os dois botões de escolha mostram as outras opções.

- **Ícone oficial** é o padrão. O bot usa o espaço do ícone do Telegram, deixando o título livre. Ele prioriza as animações disponíveis no [catálogo oficial](https://core.telegram.org/bots/api#getforumtopiciconstickers).
- **Emoji no título** coloca o indicador no início do nome e devolve o ícone original.
- **Desativado** remove os indicadores do bot. Quem já tinha desativado a versão anterior continua com essa opção.

| Ícone oficial | No título | Situação |
| --- | --- | --- |
| 💬 | 🟢 | Disponível na última leitura, com saldo nas duas janelas e sem trava detectada. |
| ⚡ | ⚙️ | Execução identificada nessa conversa e conta. |
| ❓ | 🟡 | Pergunta ou pedido de atenção detectado pelo monitor do Desktop. |
| ✍️ | 🟠 | Aprovação pendente. Confira a solicitação no PC ou no privado do bot. |
| 💻 | 🔒 | Conversa em uso no PC. Consulte **/status** no tópico. |
| ❗ | 🔴 | Limite esgotado ou falha identificada. |
| ✅ | ✅ | Execução concluída. A próxima interação no tópico reavalia o estado. |
| 🔎 | ⚪ | Faltam dados recentes, há recibo a verificar ou o histórico precisa de recuperação. |

A legenda no painel acompanha o catálogo do Telegram. A reprodução de animações depende do cliente. A cobertura dos eventos do PC depende dos alertas do Desktop. O bot aproveita saldos de até dez minutos e verifica a trava local sem abrir a conversa. O indicador é informativo. As verificações de conta, projeto, sessão, permissões e participantes continuam obrigatórias.

### Configurar ícones em lote

Em **/topicos → Administrar grupo → 🎨 Status → Configurar ícones em lote**, confirme quais tópicos antigos usam o balão colorido padrão. O botão aparece no modo **Ícone oficial** com a retomada ativa e pelo menos um original desconhecido.

1. Confira o grupo e o projeto. Só entram tópicos cujo ícone original ainda não foi registrado.
2. Em **Selecionar exceções**, toque nos tópicos que usam emojis personalizados ou sobre os quais você tem dúvida. ✅ inclui e 🛡 preserva. As escolhas acompanham a navegação entre páginas.
3. Toque em **Revisar seleção** e confira as quantidades. Se todos usam balão padrão, você pode confirmar diretamente na primeira tela.
4. **Confirmar balão padrão** registra os selecionados. **Cancelar** sai sem aplicar a seleção. Um emoji incluído por engano poderá ser perdido. Se o vínculo ou o título mudar, abra a configuração novamente.

A atualização é gradual, com até uma edição a cada cinco segundos. As exceções continuam sem registro e podem ser revistas em outro lote. O bot não inicia conversas nem libera históricos pendentes.

### Como preservar o ícone original

O bot registra o ícone ao criar um tópico ou ao receber a criação pelo dono. Também reconhece as [edições do ícone pelo dono](https://core.telegram.org/bots/api#forumtopicedited) enquanto está ligado. Salva o identificador junto ao vínculo protegido no PC. Ao mudar de modo, o bot [restaura o emoji ou remove o emoji de status](https://core.telegram.org/bots/api#editforumtopic) para voltar ao balão colorido.

Em tópicos antigos, a API pode não informar o ícone atual. Se o bot desconhecer o original ou não puder restaurá-lo pelo catálogo, deixa o ícone intacto. Para registrar o original de um tópico antigo, confira primeiro o ícone no Telegram.

- **Balão colorido sem emoji** — no privado, abra **/topicos → Gerenciar vínculos → escolha o tópico → Registrar balão padrão**. Confirme apenas se estiver vendo o balão. Uma confirmação incorreta pode substituir um emoji personalizado.
- **Emoji personalizado** — com o bot ligado, edite o ícone no Telegram e selecione o emoji que deseja guardar como original. Se o Telegram não registrar uma edição ao escolher o mesmo ícone, desative o status, escolha outro ícone e volte ao desejado antes de reativar. Ícones fora do catálogo ficam preservados.

Se você editar o ícone com o bot desligado, ele poderá desconhecer a mudança. Faça as edições com o bot ligado. No modo de título, o bot protege os nomes personalizados, remove apenas seu próprio prefixo e pula nomes sem espaço para o emoji.

Se a retomada automática estiver desligada, o bot pausa os indicadores porque não poderá guardar o vínculo após reiniciar. Antes de desligar a retomada, desative o status e aguarde a restauração dos ícones.

A atualização automática alterna entre os grupos, prioriza execuções e faz até uma edição por ciclo de cinco segundos. Eventos curtos podem passar entre ciclos. O Telegram pode exibir avisos de edição e pedir mais tempo entre alterações. Antes de desvincular um grupo ou tópico, desative o status e aguarde a restauração. Depois de perder o vínculo ou a permissão, o bot interrompe as edições.

## Encontrar um tópico vinculado

No privado, abra **/topicos** e confira o grupo e o projeto. Toque em **🔎 Pesquisar** e envie parte do título. A busca percorre todas as páginas do grupo, exige todas as palavras e ignora acentos e maiúsculas. **🎛 Filtros** combina a pesquisa com uma conta e uma situação. Use **Limpar filtros** para voltar à lista completa. A pesquisa não envia o texto ao Codex.

Em **↗️ Abrir tópico**, escolha o título para ir ao tópico no Telegram. O [link direto](https://core.telegram.org/api/links#forum-topic-links) não concede acesso ao grupo, não envia mensagens e não altera a seleção privada. Em **🛠 Gerenciar vínculos**, escolha um tópico da página pelo nome. Confira a conta e escolha **Atualizar conta** ou **Desvincular tópico**. A atualização só aparece para a conversa selecionada no privado, quando o vínculo permite a troca. Ambas as ações pedem confirmação. **Voltar à lista** preserva a pesquisa, os filtros e a página enquanto houver resultados.

Em **⚙️ Administrar grupo**, ajuste a conta padrão, a sincronização, os tópicos exclusivos e as importações. Use **📚 Históricos e nomes** para pausar, retomar ou atualizar a leitura. Em **🛡 Segurança do grupo**, ajuste a cópia ou solicite a desvinculação do grupo. Nos grupos sem tópicos, **Segurança do grupo** fica na tela inicial e permite também desvincular apenas a conversa.

**Sem trava no PC** é uma verificação local e momentânea. A abertura do histórico e o envio continuam sujeitos à validação da conta e da conversa original. **Histórico pendente** identifica uma leitura incompleta. **Aguardando liberação** identifica um histórico verificado cujo envio ainda está bloqueado. A barra compara históricos verificados com o total em recuperação. Expanda **Detalhes da verificação** para conferir os turnos da leitura em andamento.

Se faltarem nomes antigos, toque em **Administrar grupo → Históricos e nomes → 🔄 Buscar nomes no Codex**. O bot consulta a lista de conversas das sessões autorizadas e usa o título do mesmo ID no projeto como alternativa ao nome do Telegram. Isso não renomeia tópicos nem lê mensagens. Conversas sem título ou indisponíveis podem continuar com identificação parcial. O nome recebido do Telegram tem prioridade, inclusive após uma renomeação.

## Pesquisar e vincular em lote

No privado, abra **/topicos → ➕ Novo tópico → 🔍 Conversas não vinculadas**. A lista consulta as conversas elegíveis do projeto na conta selecionada, sem incluir arquivadas ou exclusivas. Ela indica travas, sugestões, importações e conflitos conhecidos. Se um vínculo anterior for incerto, confira o grupo antes de criar outro tópico.

Com a conversa ocupada no PC, a criação exige que o Codex confirme os identificadores da conversa, da sessão e do turno. O tópico nasce com **🔒 Histórico pendente**. O envio aguarda a conferência do histórico original e a liberação da trava. Nenhuma tarefa é interrompida. Se o turno mudar durante a revisão, atualize a lista e revise novamente.

No Telegram, confira a conta padrão do grupo ou selecione uma conta autorizada em `/contas`. No privado, abra `/topicos`, confira o grupo e toque em **➕ Novo tópico → 🔎 Buscar conversa** no grupo com tópicos ou **🔎 Pesquisar e vincular** no grupo comum. Digite parte do título ou escolha **Listar recentes**. A busca ignora maiúsculas e acentos e exige todas as palavras. Confira o final do identificador quando houver títulos iguais. 🔗 identifica conversas já vinculadas. Marque até cinco conversas, toque em **Revisar seleção** e confira a conta antes de tocar em **Criar tópico** ou **Criar N tópicos**. Cada conversa marcada gera um tópico com o mesmo nome. Os painéis mostram o nome do tópico recebido do Telegram ou o título da conversa vinculada. Com a retomada ativa, os nomes são protegidos pela DPAPI do usuário do Windows nas preferências assinadas do vínculo. Se a proteção não estiver disponível, ficam apenas em memória. Sem nome disponível, o bot identifica o pedido como “Tópico solicitado” ou mostra o final do identificador da conversa vinculada para distinguir destinos. Os identificadores continuam internos. Uma nova pesquisa limpa a seleção.

No Windows, abra **Contas e tópicos → Tópicos**, escolha grupo e conta, digite o título e clique em **Pesquisar**. Deixe a busca vazia para listar recentes. Clique para marcar ou desmarcar e use **Criar tópicos**. A alteração aguarda o bot ficar livre. Um tópico já existente recebe uma conversa por vez.

Cada item passa por nova verificação da sessão, da árvore original, do grupo e da conta. Se uma criação falhar, o lote para e mantém os vínculos concluídos. Antes de repetir, confira se o Telegram criou um tópico sem vínculo. Nesse caso, use `/vincular` dentro dele. Um aviso de falha apenas no fixado permite usar `/atualizar` no próprio tópico.

## Tópicos exclusivos por conta

Em **/topicos** no privado, confira o grupo e toque em **Administrar grupo → 🔒 Tópicos exclusivos por conta**. Ative a retomada automática e autorize o envio para as contas desejadas no projeto. Escolha uma conta ou **Todas as contas restantes**. A confirmação mostra os destinos. Cada tópico publica o título e os limites no grupo.

Cada par de projeto e conta tem uma única [conversa exclusiva](COMANDOS.md#conversas-exclusivas). O grupo recebe um tópico vinculado à conversa existente ou a uma nova, inicialmente vazia. A importação e a sincronização automáticas não incluem essas conversas. Use a opção explícita nos outros grupos do projeto. Desvincular um tópico não exclui a conversa nem permite trocar sua conta.

O comando **/conta** mostra a conta fixa. Se o lote parar, reabra o menu para concluir as restantes. Caso o Telegram não tenha confirmado a criação, confira se o tópico existe antes de usar **/vincular** nele com a mesma conversa aberta no privado. Uma tentativa sem ID confirmado pelo Codex fica bloqueada para conferência no PC. O bot nunca adota uma conversa apenas por ter o mesmo título.

## Conta padrão por grupo

No privado, abra **/topicos**, confira o nome do grupo e a pasta, toque em **Administrar grupo → Conta padrão do grupo**, escolha uma conta autorizada no projeto e confirme. No Windows, em **Contas e tópicos → Tópicos**, selecione o grupo e a conta, ajuste as duas direções e clique em **Aplicar ao grupo**. Uma conta de sincronização da versão anterior passa a ser a conta padrão daquele grupo. Se a sessão mudar, configure novamente. Para remover o padrão, use **Conta padrão do grupo → Remover padrão e voltar ao manual**.

A conta padrão é usada na sincronização e na importação. Ela também aparece pré-selecionada no Windows e na pesquisa de conversas do grupo pelo Telegram. O vínculo explícito da conversa já aberta no privado usa a conta indicada na confirmação. Alterar o padrão preserva as contas dos tópicos existentes. Para trocar só uma delas, envie **/conta** no tópico e confirme ali mesmo. A seleção do Desktop permanece independente.

Os painéis usam o nome atual do grupo. A autorização continua ligada ao ID do Telegram e à pasta do projeto. O número completo ainda aparece no cadastro e em verificações de migração. Nomes repetidos na lista podem receber os últimos dígitos para identificação.

## Sincronização por grupo

Mantenha a retomada automática habilitada. No privado, abra **/topicos → Administrar grupo → Sincronização**. Os modos são independentes. **Assistida** pede confirmação no privado, **Automática** dispensa a confirmação de criação e **Manual** mantém somente os vínculos iniciados por você. O primeiro envio de texto sempre exige confirmação. No Windows, escolha os modos nos dois seletores antes de aplicar ao grupo.

### Codex → Telegram

Escolha o modo diretamente em **Sincronização**. A partir desse momento, novas conversas com título, data de criação e turno legível no projeto podem gerar tópicos. O padrão é assistido. A sugestão vale sete dias e só pode ser confirmada uma vez. Sem padrão configurado, a sugestão pode usar a conta do primeiro tópico, a seleção local ou uma conta autorizada. Confira a conta antes de aceitar. Ativar o automático confirma a conta e permite publicar o título e os limites no grupo.

O monitor percorre um grupo a cada 90 segundos, com até uma sugestão ou criação por ciclo livre. Durante uma importação, a descoberta de novas sessões naquele grupo aguarda o término ou o cancelamento do lote. Alterar o modo de saída ou a conta reinicia a data de corte e encerra sugestões anteriores. Para conversas antigas, use a importação ou a pesquisa.

### Telegram → Codex

Em **Sincronização → Novos tópicos → Codex**, escolha o modo. Crie um tópico pelo próprio Telegram enquanto o bot estiver conectado, usando sua conta pareada, sem administrador anônimo. O Geral fica de fora. Em modo assistido, confira o grupo, o projeto, o título e a conta no privado. Toque em **Criar conversa** em até dez minutos. Reiniciar o bot descarta essa confirmação. Para usar uma conversa existente, escolha **Ignorar** e envie **/vincular** dentro do tópico livre.

No automático, o bot usa a conta padrão autorizada. Se encontrar um título semelhante, pede confirmação no privado. O nome nunca identifica uma sessão existente. O Codex local cria a conversa vazia na pasta do grupo e recebe o título como nome, sem iniciar um turno. A conversa pode demorar a aparecer na lista do Desktop até a primeira mensagem. Aguarde a liberação do Codex, confira **/atualizar** e envie seu texto no tópico. O modelo só recebe a mensagem após confirmação. O vínculo usa o histórico original, sem cópias ou resumos.

A descoberta depende da mensagem de serviço de criação. Tópicos antigos, eventos perdidos durante uma parada e criações de outros usuários não iniciam conversas. Renomear ou fechar um tópico não apaga o histórico do Codex. Se houver uma falha, confira o grupo e o Desktop antes de vincular uma sessão manualmente.

## Importar conversas existentes

1. Configure a conta padrão e abra **/topicos → Administrar grupo → Importar conversas existentes** no privado. No Windows, use **Tópicos → Importar conversas existentes**.
2. Confira o grupo, a conta e a contagem. O privado também permite percorrer a prévia por páginas. A confirmação inclui todas as páginas. O limite de cinco continua valendo apenas para a seleção manual.
3. Mantenha o bot ativo. A fila processa um item por ciclo livre, com intervalo mínimo de 12 segundos. No Telegram, a mensagem que confirma o início do lote é atualizada após cada item. A barra mede conversas verificadas, incluindo as ignoradas e pendentes. Para consultar os contadores sem executar o próximo item, use **/topicos → Administrar grupo → Gerenciar importação → Atualizar progresso**. Se o aviso tiver sido apagado, a próxima atualização poderá criar outro. Em **Gerenciar importação** ou no painel atualizado do Windows, você pode pausar, retomar ou cancelar. Um item bloqueado pode ser ignorado ao retomar. Os tópicos concluídos são mantidos.
4. Em caso de resposta incerta, confira se o tópico existe e use **/vincular** nele. Ao retomar, a fila pula tentativas incertas para evitar duplicação. Para trocar a conta padrão, conclua ou cancele primeiro a importação.

Entram as sessões visíveis para a conta na pasta autorizada. Arquivadas, efêmeras, filhas e subagentes ficam de fora. A fila compara os IDs originais por grupo, confere o título novamente e registra a tentativa antes de pedir um tópico. Sessões desvinculadas com tópico anterior conhecido e possíveis colisões com tópicos livres detectados pelo bot ficam para revisão. Tópicos criados fora da observação do bot podem não ser conhecidos. Vincule esses tópicos antes da importação. Títulos iguais em conversas diferentes podem gerar tópicos homônimos.

A fila de importação guarda identificadores, contadores e verificadores no arquivo assinado para retomar após reiniciar. A fila não guarda os títulos, mensagens ou autorizações de envio. Desativar a retomada remove a fila e a configuração de sincronização salvas. O bot não envia mensagens antigas ao grupo durante a importação.

## Criar ou vincular um tópico

1. No privado, escolha o perfil de envio em `/contas`. Conceda a permissão do projeto no PC se necessário. Em `/conversas`, abra o histórico original na conta escolhida.
2. Toque em **Criar ou vincular tópico** ou abra `/topicos`.
3. Escolha **Novo tópico → Criar tópico da conversa** e confira o título e a conta. Ao confirmar, o bot cria o tópico com o nome da sessão e fixa os saldos de 5h e semanal com um botão. O título é ajustado ao limite do Telegram. Na próxima leitura com atualização do fixado, o bot acompanha mudanças do título nos tópicos criados por ele nesta versão. Tópicos preexistentes mantêm o próprio nome.
4. Para aproveitar um tópico que você criou, envie `/vincular` dentro dele antes de abrir `/topicos` no privado. Selecione **Vincular ao tópico** e confirme. O Geral fica fora dos vínculos. Se a criação der erro ou demorar, confira o grupo e o painel antes de repetir. Se o tópico já existir sem vínculo, use esse mesmo procedimento.

O vínculo usa o identificador e a árvore da conversa, inclusive quando duas sessões têm nomes iguais. O bot não cria cópia da conversa nem resume o contexto. Cada conversa pode ter um único tópico naquele grupo. O bot lista oito vínculos por página, sem o antigo teto de 32. Continuam valendo as restrições do Telegram. Use **Trocar de grupo** em `/topicos` para trocar o grupo administrado no projeto. Para trocar a conta de apenas um tópico, selecione o novo perfil em `/contas`, reabra a mesma conversa e use **/topicos → Gerenciar vínculos → nome do tópico → Atualizar conta**. A troca automática do chat privado não muda os perfis dos tópicos.

## Sugestões de comandos

Digite `/` no grupo privado autorizado. Para mudar o [idioma das sugestões e da ajuda](COMANDOS.md#idioma-dos-comandos), envie `/idioma` no privado. Use qualquer uma das duas grafias no grupo, inclusive com o sufixo do próprio bot, como `/ajuda@nome_do_bot`. O Telecode AI cadastra as sugestões [somente para o proprietário pareado naquele grupo](https://core.telegram.org/bots/api#botcommandscopechatmember). A lista é comum aos tópicos, mas as respostas usam o vínculo da conversa de origem. O menu é registrado na autorização e na migração. Grupos existentes recebem o menu durante a verificação periódica ou ao abrir o grupo em **/topicos** no privado.

| Português | English | Ação |
| --- | --- | --- |
| `/modo` | `/mode` | Escolhe o executor da conversa vinculada. |
| `/modelo` | `/model` | Escolhe modelo e esforço da conversa original deste tópico. |
| `/atualizar` | `/refresh` | Atualiza a conversa e o fixado. |
| `/acompanhar` | `/watch` | Ativa o [aviso persistente](CONVERSAS.md#acompanhar-sem-arquivar) e a liberação automática após a verificação da conversa original. |
| `/cancelar_aviso` | `/unwatch` | Encerra o acompanhamento neste tópico, sem alterar a conversa ou a conta. |
| `/liberar` | `/release` | Verifica a conversa e, se necessário, prepara a restauração pelo mesmo tópico. |
| `/historico` | `/history` | Mostra o último turno e a navegação pelo histórico. |
| `/status` | `/status` | Mostra o estado da conversa e do envio. |
| `/limites` | `/usage` | Consulta os limites somente da conta vinculada e atualiza o fixado. Aguarde um minuto entre consultas no mesmo vínculo. |
| `/conta` | `/account` | Mostra a conta e permite escolher o modo e o perfil autorizado no próprio tópico. |
| `/vincular` | `/link` | Solicita o vínculo no privado. |
| `/ajuda` | `/help` | Exibe a ajuda do grupo, inclusive no Geral. |

Para trocar de conta, use **/conta** na conversa vinculada, escolha uma conta já autorizada no projeto e confirme. O bot verifica a árvore do histórico original e altera apenas aquele vínculo. A troca preserva a seleção privada, as outras conversas, a conta de sincronização e o Desktop. O próximo envio confirmado poderá compartilhar o histórico com a conta escolhida. A administração global permanece no privado em **/contas**.

Use **/conta → 🌐 Seguir global** para acompanhar a [conta definida no privado](COMANDOS.md#conta-global). Cada tópico exige adesão explícita. A mudança vale no próximo pedido e preserva os demais modos.

Em **/conta**, as alternativas autorizadas aparecem em ordem de prioridade. Escolha **⚡ Sempre usar a mais prioritária** no tópico para [reavaliar a conta a cada pedido](COMANDOS.md#prioridade-por-conversa). Essa preferência pertence só ao vínculo selecionado. Use **📌 Manter a conta atual** ou escolha outra conta manualmente para voltar ao modo fixo. Use **🔄 Trocar ao esgotar** para mudar somente quando uma das janelas estiver zerada. A troca é avaliada entre pedidos, nunca durante um turno. O bot não repete pedidos automaticamente. Históricos pendentes precisam concluir a verificação antes da troca.

### Históricos recuperados no Windows

O executor usa o login isolado autorizado no tópico e retoma o ID original. Uma prova antiga vinculada à sessão do Desktop pode exigir nova auditoria em segundo plano. Use `/historico` para conferir o progresso e `/liberar` após a verificação.

Para conversas derivadas, o executor localiza as origens pelo identificador do arquivo, inclusive as compactadas e arquivadas. O Windows protege esses arquivos contra abertura para escrita enquanto os vínculos temporários existem. Os vínculos são removidos ao fechar os identificadores do processo. O arquivo ativo permanece no local original sob a trava do Codex. Os segmentos compactados anteriores da própria conversa são identificados pelo arquivo e podem ser lidos mesmo sob a trava da conversa. O acompanhamento persistente pode revalidar a leitura enquanto aguarda a liberação, sem enviar mensagens ao Codex. Se outra conversa de origem estiver ocupada, o bot só aceita seu segmento anterior compactado quando o índice local, o projeto, a sessão e a referência direta do arquivo atual coincidirem. O bot confere essa relação novamente durante a leitura. Origens ativas sem essa prova, ambíguas, fora do projeto ou em outro volume impedem a retomada. Aguarde o término da atividade e use `/atualizar`. Nunca apague arquivos nem remova travas manualmente.

O bot solicita a remoção das sugestões ao desvincular o grupo, mudar de ID ou revogar o pareamento. Se a API estiver inacessível, sugestões antigas podem continuar visíveis. A autorização de cada operação é verificada separadamente.

## Conversar no grupo

- Abra o fixado ou envie `/atualizar` ou `/historico` para consultar o turno atual. Use os botões de paginação para ler as demais partes e os turnos anteriores. O bot publica o histórico somente sob demanda.
- Envie texto e confira a mensagem respondida, a conta e a conversa antes de tocar em **Enviar**. O grupo aceita uma confirmação por tópico, válida por até dez minutos. Uma nova mensagem de texto nesse tópico substitui o rascunho. Texto encaminhado e comandos administrativos são ignorados.
- Use `/status` para ver o envio e os limites da conta. A resposta volta para o mesmo tópico. Em caso de dúvida, confira `/status` e `/atualizar` antes de repetir um pedido. O executor e os recibos são comuns a todos os tópicos e ao privado. Aguarde a conclusão de um envio antes de começar outro.
- Para liberar a conversa, use `/liberar` no próprio tópico. Para gerenciar perfis ou revisar um recibo, abra a mesma conta e conversa no privado. O Desktop e o VS Code podem permanecer abertos. O bot não troca a conta ativa do Desktop.
- O fixado é atualizado na consulta, na troca de conta do tópico e após a resposta. `/limites` no privado reaproveita os saldos nos tópicos já abertos desde a inicialização. Após reiniciar, o primeiro acesso revalida a conta e a sessão original. Desativar a retomada em **Permissões** apaga os vínculos de tópicos salvos em disco e os mantém na memória até o encerramento. Confirmações não são restauradas.

## Arquivar, restaurar e renomear

Com a retomada automática ativa, o bot acompanha os tópicos vinculados mesmo com a criação de novos tópicos em modo manual. O ciclo de 90 segundos alterna os grupos e verifica uma mudança por vez. O índice local indica mudanças e a conta vinculada precisa confirmá-las no conector. O bot adia alterações enquanto há envio, rascunho ou liberação em andamento.

O arquivamento precisa persistir por pelo menos cinco minutos. O bot fecha o tópico sem apagar mensagens e avisa no privado. O indicador 📦 depende do modo e do catálogo do Telegram. Ao restaurar a conversa original, só reabre tópicos que ele fechou. Preserve títulos próprios editando o nome no Telegram. A sincronização de nome segue do Codex para o Telegram.

Se a sessão sumir do índice e das duas listagens da conta, o bot avisa no privado. A ausência pode ser temporária. Abra **/topicos → Gerenciar vínculos → conversa → Revisar ausência** para manter, confirmar a exclusão no Desktop e fechar, desvincular ou excluir o tópico. Excluir exige nova confirmação e permissão para apagar mensagens. A exclusão é irreversível no Telegram e não altera o Codex. Falha de autenticação, de consulta ou mudança da sessão impede a ação.

## Privacidade e revogação

O bot confere o grupo, o dono, a quantidade de membros e as permissões ao acessar o tópico e antes de publicar, retomar e enviar. Uma falha de verificação bloqueia a operação. Ao detectar participantes extras ou perda das condições de acesso, o bot desfaz o vínculo. Para voltar, corrija a configuração e autorize o grupo novamente. Uma tarefa já iniciada pode terminar no Codex. Confira o resultado no PC se a entrega for bloqueada.

A verificação e a publicação são chamadas separadas da API. Uma entrada simultânea ou o acesso posterior ao histórico podem expor conteúdo. Um administrador recebe mensagens do grupo. O bot protege as próprias mensagens contra encaminhamento, mas não controla as mensagens dos participantes, capturas de tela ou o histórico visível a futuros membros. Evite conteúdo sensível e mantenha o grupo exclusivo.

Em `/topicos`, use **Gerenciar vínculos** para remover um vínculo individual ou **Administrar grupo → Segurança do grupo** para desvincular o grupo inteiro com confirmação. `/desparear` no privado revoga o pareamento. As mensagens e os fixados anteriores ficam no Telegram. Apague-os manualmente se necessário antes de compartilhar o grupo. O arquivo de preferências assinado guarda identificadores, provas de conta e sessão e referências dos fixados e as pastas autorizadas. O nome do tópico ou o título alternativo é gravado somente cifrado no Windows. Rascunhos e conteúdos das conversas não são gravados nesse arquivo.

## Pendências de importação

Em **/topicos → Administrar grupo → Gerenciar importação**, retome um lote pausado. A partir da versão 1.10.1, se o Codex informar que falta o arquivo de origem durante a leitura inicial, o item fica pendente e o lote continua. Use **Ver pendências** para consultar as posições no lote, 30 por página. A lista fica vinculada à conta e ao projeto, sem copiar históricos.

Ao final, toque em **Tentar novamente apenas as pendentes** ou use **Tentar apenas pendentes** no Windows. Cada tentativa verifica o grupo, a conta, o título e o vínculo novamente. Encerrar o lote descarta a lista e preserva os tópicos criados.

### Criar tópicos com histórico pendente

No privado, abra **/topicos → Administrar grupo → Gerenciar importação → Criar tópicos das pendentes** quando o lote terminar. Confira o grupo, o projeto e a quantidade antes de confirmar. No Windows, use **Contas e tópicos → Criar tópicos bloqueados**. A opção vale para o lote pendente inteiro, inclusive lotes salvos antes da versão 1.11.1. O bot confere cada título e a conta padrão, ignora vínculos existentes e não importa conversas arquivadas.

O título ficará visível no grupo. Cada tópico ganha um fixado **🔒 Histórico pendente**. O bloqueio sobrevive à reinicialização. Não há rascunhos, fila de mensagens para reprodução posterior ou troca de conta do tópico durante o bloqueio. Se faltar o fixado, use **/atualizar** nele.

Quando o original voltar a abrir no Codex, toque em **🔄 Recuperar** no fixado ou selecione o tópico no Windows e use **Recuperar histórico**. No Telegram aguarde um minuto entre tentativas. A verificação consulta o conector oficial em modo de leitura. Confere grupo, projeto, sessão, conta, conversa, origem, presença do turno registrado, estabilidade do arquivo e sequência completa dos turnos com seus itens. Uma falha, tempo excedido ou conversa ocupada mantém o bloqueio. A recuperação não repara arquivos ausentes nem reconstrói mensagens. Com sucesso, o mesmo tópico recebe o fixado normal e cada novo envio continua exigindo confirmação.

Se o Codex continuar sem localizar a origem, confira se a conversa abre no Desktop. A presença do arquivo atual não comprova que a cadeia do histórico está íntegra. O bot não recria conversas nem edita o índice para recuperar a origem. Falhas de permissão, sessão, integridade ou confirmação de criação pausam a fila. Se o tópico já existe, confira o grupo e use **/vincular** nele.

### Leitura automática pelo Desktop a partir da versão 1.12.0

Em **/topicos**, acompanhe o progresso. Para atualizar, pausar ou retomar a leitura, abra **Administrar grupo**. A pausa descarta o resultado da página em andamento. O bot usa o canal local do Desktop em modo somente leitura, uma página por vez, quando a restauração está habilitada, o grupo é privado e autorizado e o bot está livre. Mantenha ativa no Desktop a mesma conta e espaço do tópico. O bot nunca alterna o login do PC.

Cada página exige o vínculo original, autorização para o projeto, a sessão isolada correspondente, o mesmo arquivo, árvore, origem e turno conhecido. O bot compara os IDs e estados ordenados dos turnos com os itens completos. Registra posição, cursor, contadores e uma impressão da revisão nas preferências assinadas, sem gravar o texto da conversa. Uma revisão diferente reinicia a verificação. Se o Desktop estiver em outra conta, a leitura dessa conta aguarda 90 segundos. Outras falhas adiam a tentativa por dez minutos e permitem avançar para outro tópico. Respostas grandes ou demoradas reduzem a página. Uma leitura longa pode levar horas.

Após a verificação, envie **/historico** dentro do tópico. A leitura revalida a sessão e mostra apenas mensagens do usuário e do Codex sob demanda. O histórico armazenado pode incluir compactações feitas anteriormente pelo próprio Codex. Não há geração de resumos, cópia de arquivos, troca de login ou execução de turnos.

### Continuar uma conversa verificada na versão 1.12.1

A contagem de turnos verificados confirma a leitura de uma versão do histórico. O envio exige conferir novamente a versão, a conta e a trava do PC. Uma mudança pode exigir nova leitura mesmo que a contagem continue igual. Durante essa conferência, **/status**, **/atualizar** e **/topicos** no tópico mostram a situação, a contagem disponível e eventuais pausas. A administração por **/topicos** continua no privado. Uma mensagem escrita enquanto o envio está bloqueado precisa ser reenviada depois da liberação.

Selecione no Codex Desktop a mesma conta e o mesmo espaço do tópico. Use **/status** para conferir a conta e a trava de escrita. No tópico, envie **/atualizar** e toque em **🔓 Liberar** no fixado. Se houver uma tarefa ativa, aguarde o término e consulte **/status**. Se a trava persistir sem tarefa ativa confirmada, o botão acompanha a liberação natural por até dois minutos, sem arquivar, interromper ou enviar mensagens ao Codex. Feche só a aba da conversa se estiver ociosa e houver uma aba separada. Trocar de conversa pode manter a trava. Quando ela cair, o bot revalida o vínculo, a conta e o histórico original. Para continuar aguardando sem acessar o PC, toque em **🔔 Avisar quando livre** ou envie `/acompanhar`. Para usar o arquivamento manual, toque em **📦 Preparar liberação pelo PC** ou envie `/liberar`. Siga a [liberação assistida](CONVERSAS.md#liberar-conversa-do-pc) sem sair do tópico. Se a origem mudou, consulte **/status** no próprio tópico. O botão **🔄 Progresso** acompanha a nova verificação. Quando o histórico estiver confirmado, o fixado volta a oferecer **🔓 Liberar**. Quando o tópico estiver disponível, digite a mensagem e confira o pedido antes de tocar em **Enviar**.

A liberação não envia prompts. O executor local usa o perfil nativo e a sessão autorizada do tópico para validar a identidade. A cada envio, exige o último turno, projeto, ID, origem, arquivo e revisão esperados, fila vazia e trava exclusiva. A retomada ocorre pelo ID original. Não há envio pela fila genérica, resumo gerado pelo bot, cópia de credenciais ou troca automática de conta nesse fluxo. Se o servidor local e a janela divergirem, o envio fica suspenso.

### Cópia por grupo

Use [Cópia de mensagens](COMANDOS.md#cópia-de-mensagens) no privado. O padrão é protegido. A mudança afeta mensagens novas, mantém a verificação de participantes e não altera a preferência do privado.
