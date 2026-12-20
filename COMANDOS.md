# Comandos do Telecode AI

> Administre o bot no chat privado pareado. Nos tópicos vinculados, use texto, `/status`, `/atualizar` ou `/historico`. O pedido de vínculo começa com `/vincular` no grupo. O modo Desktop é o padrão. Confira [como instalar e parear](README.md#início-no-windows) e [como funcionam os perfis de limites](LIMITES.md).

## Idioma dos comandos

A escolha vale para o proprietário pareado, inclusive nos grupos vinculados. No chat privado, use **/menu → 🌐 Idioma** no modo Desktop ou digite `/idioma` ou `/language`. A preferência é salva no PC e continua após reiniciar o bot. Um novo pareamento começa em **Automático**. No modo isolado, o idioma é salvo separadamente, sem exigir uma conta autorizada para o Desktop. Em **Automático**, alertas sem uma interação recente usam o último idioma recebido do proprietário desde a inicialização ou português se ainda não houve interação.

| Escolha | Português | English |
| --- | --- | --- |
| Seguir o Telegram | `/idioma auto` | `/language auto` |
| Português | `/idioma pt` | `/language pt` |
| English | `/idioma en` | `/language en` |

As sugestões e a ajuda usam um idioma por vez. O padrão para idiomas ainda sem tradução é português. Os demais painéis e o aplicativo Windows continuam em português. As duas grafias funcionam em qualquer idioma e preservam os argumentos. Os atalhos antigos, inclusive `/quota` para limites, continuam válidos. A lista de sugestões evita repetir atalhos da mesma função.

Nos grupos use `/conta` para a conversa vinculada. A administração de todas as contas e a escolha de idioma ficam no privado. O Telegram pode levar algum tempo para atualizar a lista. Se houver falha de rede, abra `/menu` no privado e consulte o grupo por `/topicos` após restabelecer a conexão.

## Telegram no modo Desktop

| Português | English | O que faz |
| --- | --- | --- |
| `/idioma` | `/language` | Escolhe o idioma das sugestões e da ajuda no privado e nos grupos autorizados. |
| `/esforco` | `/effort` | Altera só o esforço do modelo atual. |
| `/modelo` | `/model` | Configura o modelo e o esforço da conversa. |
| `/ciclos` | `/cycles` | Configura os [ciclos automáticos de 5h](LIMITES.md#ciclos-automáticos-de-5h) por conta, somente no privado com envio habilitado. |
| `/renovacoes` | `/resets` | Consulta o histórico de recargas e configura avisos. |
| `/id` | `/id` | Mostra seu ID e o botão de cópia para parear no PC. |
| `/iniciar` · `/menu` | `/start` · `/menu` | Abre Conversas, Contas, Limites, Ajuda e [Permissões](#cópia-de-mensagens). |
| `/topicos` | `/topics` | Permite [pesquisar, filtrar e abrir tópicos vinculados](TOPICOS.md#encontrar-um-tópico-vinculado). Revisa a [conversão do grupo](TOPICOS.md#ativar-ou-desativar-tópicos-no-telegram), permite definir a conta padrão, [importar conversas](TOPICOS.md#importar-conversas-existentes) e configurar a sincronização nos dois sentidos dos [grupos privados por projeto](TOPICOS.md) no Desktop com envio habilitado. |
| `/conversas` | `/chats` | Abre o submenu de conversas originais do projeto. |
| `/ajuda` | `/help` | Mostra os atalhos do Desktop. |
| `/atualizar` · `/historico` | `/refresh` · `/history` | Reabre o turno mais recente e atualiza o [indicador de disponibilidade](CONVERSAS.md#como-continuar-a-conversa-aberta). |
| `/acompanhar` | `/watch` | No privado ou no tópico, acompanha a conversa até o PC liberá-la. O bot também pode ativar o aviso ao encontrar uma trava antes do envio. O rascunho aguarda revisão por até 10 minutos em memória. O [aviso persistente](CONVERSAS.md#acompanhar-sem-arquivar) sobrevive ao reinício do bot. |
| `/cancelar_aviso` | `/unwatch` | Cancela somente o acompanhamento de disponibilidade da conversa atual nesse chat. |
| `/modo` | `/mode` | Em um tópico ou grupo vinculado, confirma a integração ao [perfil local do Desktop](CONVERSAS.md#modo-integrado-ao-desktop) ou a volta ao executor isolado. |
| `/liberar` | `/release` | No privado ou no próprio tópico, verifica a sessão e oferece a [restauração assistida](CONVERSAS.md#liberar-conversa-do-pc). Aguarde o painel antes de arquivar no PC. |
| **🔓 Liberar conversa do PC** | — | Aparece no último turno concluído quando há uma trava. Confirme para acompanhar a liberação e conferir o histórico. Se a trava persistir, use a [liberação assistida](CONVERSAS.md#liberar-conversa-do-pc). |
| `/status` | `/status` | Exibe título, conta, situação do envio e limites da conta vinculada à conversa. No tópico, permite [revisar recibos e continuar tarefas interrompidas](CONVERSAS.md#retomar-um-turno-interrompido). Use `/limites` para comparar contas e ver as datas e horas de renovação. |
| `/contas` | `/accounts` | Mostra o total, os saldos por situação e os e-mails confirmados. Permite cadastrar contas, editar apelidos e configurar a troca automática. Com entrada habilitada permite autorizar, selecionar ou revogar o perfil por projeto. Em leitura, mostra a conta do servidor local. |
| `/desempenho` | `/performance` | No privado, mostra o resultado dos envios automáticos e os tempos por etapa nas últimas 24 horas. Consulte [entrega e recuperação](CONVERSAS.md#entrega-e-recuperação). |
| `/consumo` | `/consumption` | Abre [gráficos de tokens, cotas e comparativo semanal](CONSUMO.md) com filtros e exportação PNG no privado. |
| `/limites` | `/usage` | Consulta os espaços em paralelo. Exibe [disponibilidade, barras de saldo e vencimentos](LIMITES.md#disponibilidade-e-prioridade). |
| `/seguranca` | `/security` | Mostra o [modo do projeto](WINDOWS.md#execução-pelo-telegram), o nível, a duração da sessão restrita e como acessar a [Central de Segurança](WINDOWS.md#central-de-segurança) pelo PC. |
| `/desparear` | `/lock` | Revoga o pareamento e interrompe o acesso pelo Telegram. Para retomar, pareie no PC e autorize de novo os espaços desejados. |

Com a entrada habilitada, siga o [passo a passo para conversar](CONVERSAS.md). Se o painel exibir **Leitura**, toque em **Escolher conta de envio** ou use `/contas`. Autorize o perfil no PC se necessário, toque em **Usar Conta N** e volte por **Verificar conversa original**. Desktop e VS Code podem ficar abertos em outras conversas. Depois da resposta automática, digite a próxima mensagem diretamente no privado ou no tópico. Se o bot oferecer **📝 Revisar rascunho**, aguarde a liberação e toque no botão para voltar à confirmação. O [rascunho](CONVERSAS.md#rascunho-e-troca-automática) expira em dez minutos. O bot não tenta reenviar automaticamente.

Nos grupos autorizados, consulte as [sugestões de comandos](TOPICOS.md#sugestões-de-comandos). Use `/conta` para a conta da conversa e `/contas` no privado para a administração global.

## Metas e cobertura

No privado, **/limites** e **/quota** começam no modo **Compacto**. O cabeçalho compara os limites de 5h e semanal das contas com leitura válida. **Disponível** inclui todo o saldo restante. **Usável agora** mostra a parte desse saldo que pode ser usada no projeto neste momento. **Consumido** mostra o que já foi gasto. Toque em **Capacidade e previsões** ou em **Detalhes e metas** de uma conta para expandir os dados da consulta sem consultar novamente. Os botões **📊 Detalhado** e **📋 Compacto** atualizam a consulta e salvam a preferência para o próximo acesso, inclusive após reiniciar o bot. Em grupos, **/limites** continua restrito à conta vinculada.

Em **/limites** confira a meta por hora e por dia, o ritmo real e a sobra prevista. Abra **/consumo → Metas** para comparar os dias. Em **/consumo → Cobertura** confirme se deseja somar estatísticas anônimas das demais sessões locais do projeto nos dois aplicativos. Em **/consumo → Contas** e **Prompts**, confira a [atribuição confirmada, estimada ou desconhecida](CONSUMO.md#atribuição-por-conta-e-turno). Para cruzar as cotas de sessões sem criador autorizado, confirme também **Atribuição sem títulos**. Confira [cobertura e privacidade](CONSUMO.md#cobertura-e-privacidade).

## Capacidade das contas

Use **/limites → Alerta geral** para escolher o percentual e **/consumo → Capacidade** para comparar os saldos registrados. Consulte o [cálculo do painel geral](LIMITES.md#capacidade-geral).

## Modelo e esforço por conversa

Com uma conta autorizada, abra uma conversa em **/conversas** e use **/modelo** no privado ou no próprio tópico. Escolha o modelo e, se necessário, o esforço oferecido pelo Codex e toque em **Fixar na conversa** ou **Apenas próximo envio**. A preferência vale para o mesmo projeto e a mesma árvore da conversa, inclusive ao trocar de conta. Um envio aceito consome a opção temporária e restaura a preferência fixa anterior. **Padrão do Codex** remove ambas. Sem preferência, vale a configuração resolvida pelo Codex ao retomar. O modelo informado pelo histórico pode diferir do padrão da sessão de envio.

Use **/esforco** para aplicar um nível com um toque. Toque primeiro em **📌 Nesta conversa** para mudar para **1️⃣ Só o próximo envio**. Atalhos como **/esforco alto**, **/esforco max 1x** e **/effort xhigh** preservam o modelo. **/esforco auto** fixa o nível padrão anunciado para o modelo atual. Máximo e Extra alto são níveis distintos. Se o modelo atual não puder ser confirmado, selecione-o em **/modelo**.

O catálogo é consultado na conta escolhida. A oferta não garante acesso nem saldo. Se o modelo deixar de estar no catálogo da conta de envio, o bot recusa a seleção antes de enviar. Se o pedido for recusado pelo provedor, confira **/status** antes de repetir. Alterar uma preferência não abre um turno nem reescreve mensagens. O próprio Codex pode registrar o modelo usado no histórico.

## Acompanhamento em tempo real

O recibo identifica a **conta usada** e indica a troca automática quando o destino mudou. O tempo ao lado do título é o da medição. A **espera total** vai do recebimento do pedido pelo bot até a preparação do recibo e inclui verificações, tempo para confirmar, execução e consulta da resposta. Uma indicação de próxima conta vale para o próximo pedido.

No detalhe dos tokens, a porcentagem em cache usa a entrada como base. Por exemplo, de 143.839 tokens de entrada, 143.810 em cache deixam 29 sem cache. A barra representa a ocupação do contexto da última chamada. Uma variação semanal indetectável pode refletir a precisão do indicador.

No modo Desktop, a confirmação do pedido vira um painel no privado ou no tópico. A primeira linha mostra a atividade atual e o tempo decorrido. Logo abaixo, 👤 identifica a conta que recebeu o pedido pelo apelido e tipo. Sem apelido, aparece o número da conta e o tipo. O rodapé reúne modelo, esforço e até duas etapas anteriores. O bot verifica mudanças a cada três segundos. Depois de meio minuto, o relógio avança a cada 15 segundos, mas uma mudança de atividade ou de medição pode aparecer antes.

O ícone acompanha a etapa do pedido. ⚙️ indica execução, 🧠 análise, 🔎 pesquisa e ✍️ escrita. ✋ indica que uma ação do projeto aguarda aprovação e o texto informa se ela deve ser feita no tópico, no privado ou no PC. Quando o Codex informa falha ou interrupção, ⚠️ aparece no recibo. O Telegram reproduz a animação no próprio cliente. A reprodução no cabeçalho pode variar. Se o formato for recusado, o bot mantém os ícones comuns e os textos.

- **💭 Resumo do Codex** abre a última seção pública completa e aprovada pelo filtro de privacidade. Quando outra seção fica pronta, o painel substitui a anterior. Textos parciais e raciocínio interno ficam de fora. O bot não solicita geração extra de resumo. Se não houver resumo disponível, o painel continua mostrando a atividade e o consumo.
- **⚡ Total de tokens** abre entrada e saída. O cache já faz parte da entrada e os tokens de raciocínio já fazem parte da saída. Quando disponíveis, o bloco também mostra o contexto da última chamada e a variação semanal da conta. Essa variação pode incluir outras conversas da mesma conta. A medição pode chegar só no fim. A indicação de contagem parcial e o alerta de consumo alto ficam visíveis mesmo com o bloco fechado.

O tamanho da fonte do rodapé e a apresentação dos blocos dependem do cliente do Telegram. Sem Rich Text, o bot usa citações expansíveis e itálico.

Em **/menu → Permissões → Acompanhamento**, escolha **🙈 Ocultar resumos** para manter só os indicadores ou **⏸ Desativar acompanhamento** para parar as atualizações. Ambos vêm ativos no nível padrão. Níveis reforçados da Central de Segurança ocultam os resumos. Confira a opção antes de enviar. A filtragem reduz o risco de exposição, mas o texto pode mencionar o projeto e fica visível no Telegram enquanto publicado.

Ao terminar, o bot retira o resumo e as etapas da confirmação. Os detalhes da medição continuam disponíveis no total de tokens. A resposta automática chega separadamente. Se você escolheu consultar manualmente ou a edição falhar, confira **/status**. O Telecode não grava os resumos no histórico de consumo e não altera o contexto da conversa. Essas edições não apagam cópias nem garantem a remoção de uma prévia já enviada.

Veja [como interpretar as medições](CONSUMO.md#consumo-por-prompt).

## Status dos tópicos

No privado, abra **/topicos → Administrar grupo → 🎨 Status**. O padrão é **Ícone oficial** com preferência por animações. Também é possível escolher **Emoji no título** ou **Desativado** para cada grupo. Para vários tópicos antigos, use [Configurar ícones em lote](TOPICOS.md#configurar-ícones-em-lote) e marque as exceções antes de confirmar. Veja a [legenda e como registrar o ícone original de tópicos antigos](TOPICOS.md#status-dos-tópicos).

## Tópicos com envio bloqueado

Em **/topicos → Administrar grupo → Gerenciar importação**, use **Criar tópicos das pendentes** para gerar os vínculos bloqueados. Use **🔄 Recuperar** no fixado para validar cada conversa. O painel mostra a leitura automática, com pausa por grupo e atualização do progresso. Depois da conferência, use `/historico` no tópico para navegar pelos turnos. [Requisitos e limites da recuperação](TOPICOS.md#criar-tópicos-com-histórico-pendente).

## Menu e mensagem fixada

Em **/contas**, consulte no topo a conta de envio, a quantidade de contas por situação e o saldo médio. Com a troca automática ativa, veja também a próxima conta prevista. Cada conta tem um bloco separado com e-mail, permissão do projeto e disponibilidade. A renovação fica abaixo do saldo na tabela quando há uma previsão.

Os painéis, alertas, históricos e respostas seguem o [guia de formatação com Rich Text](FORMATACAO-TELEGRAM.md). Em **/limites**, abra **Detalhes e metas** no modo compacto ou **Metas e previsão de consumo** no detalhado para conferir o ritmo real e as metas de 1h, 5h, 24h e 48h. Os avisos de risco ficam visíveis mesmo com a seção fechada. Se a API recusar o formato, o bot usa texto com destaques e mantém os botões. O fixado continua compacto.

Digite `/` para ver as sugestões no chat privado pareado. Abra `/menu` e toque em **💬 Conversas**. Ao abrir ou atualizar uma conversa, o fixado mostra primeiro o saldo de 5h e depois o semanal, por exemplo **🟢 45% / 25% · Planejamento**. Se o saldo esgotar, aparece **🟠 5h 0% · 2h35** ou **🔴 7d 0% · 2d3h** antes do título. O título é encurtado conforme o espaço restante em 32 caracteres. Um traço indica saldo sem confirmação. O círculo representa o saldo da conta. Durante uma execução confirmada pelo bot, ⚙️ aparece ao lado do saldo e **📊 Progresso** abre o estado do envio. 🔒 indica ocupação no PC ou um envio pendente sem execução local confirmada. Por exemplo, **🟢🔒 45% / 25% · Planejamento** indica saldo disponível com a conversa bloqueada. O botão único indica se é possível abrir a conversa, conferir o estado, escolher conta, acompanhar um envio ou iniciar a liberação. O indicador reflete a última verificação. Use /atualizar para consultar novamente. Uma conversa livre não fica reservada.

No fixado, **💬 Abrir** abre a conversa disponível. Se o último turno terminou e a trava permanece no PC, **🔓 Liberar** abre a [confirmação no privado](CONVERSAS.md#liberar-conversa-do-pc). Nos tópicos, **🔓 Liberar** acompanha a trava por até dois minutos. Toque em **📦 Preparar liberação pelo PC** ou use `/liberar` no próprio tópico para iniciar a conferência sem esperar. Nenhum desses botões interrompe tarefas ou força o arquivamento.

Na segunda linha, 👤 identifica a conta de envio do privado ou do próprio tópico. Sem apelido, aparece o número da conta. **Leitura** indica que ainda não há conta de envio selecionada. Toque na linha do apelido, modelo e esforço para abrir os tokens observados na conversa nas últimas 24h e a variação aproximada da cota semanal da conta. Se o Telegram recusar o formato, toque na área oculta para revelar os valores disponíveis. **1×** indica uma preferência temporária. **—** indica falta de dados. A variação inclui apenas janelas de envio medidas pelo bot e pode incluir consumo simultâneo de outras conversas.

O fixado acompanha a troca de conta, o fim dos turnos iniciados pelo Telegram e as consultas de limites por `/limites` ou `/quota`. A consulta de limites reaproveita o saldo da conta selecionada. A atualização automática do saldo no fixado respeita um intervalo de 30 segundos. A medição do turno pode fazer uma consulta adicional no final para comparar a cota semanal. Respostas próximas são agrupadas. A atualização do fixado é independente dos [alertas do Desktop](#alertas-do-desktop).

Ao trocar de conversa, o bot atualiza a mesma mensagem. Ao reiniciar, o bot tenta retomar a seleção e atualizar o fixado. Se o Telegram recusar a fixação, os comandos continuam funcionando. Ao revogar o pareamento, o bot solicita a remoção das sugestões privadas e desafixa somente a própria mensagem.

Os atalhos principais funcionam sem temporizador. Durante a execução do bot, os botões de leitura dos últimos 32 painéis podem ser usados por até 24 horas com o mesmo pareamento, projeto e sessão. O bot confere novamente o acesso e o histórico. Botões antigos que perderam a referência oferecem uma volta ao menu. Envios, cadastros e mudanças de permissão exigem o painel atual, de uso único, com validade máxima de 10 minutos. A [liberação de conversa](CONVERSAS.md#liberar-conversa-do-pc) possui prazos menores.

### Desenvolver pelo Telegram

No privado, consulte **/seguranca**. O modo do projeto aparece também na confirmação de envio. No fixado, 💬 indica Conversa, 🔎 Análise e 🛠 Desenvolvimento e 📲 Desenvolvimento remoto. Para mudar, use [Segurança no Windows](WINDOWS.md#execução-pelo-telegram).

Com Desenvolvimento habilitado, abra a conversa em **/conversas** ou no tópico já vinculado. Exemplo de pedido para um projeto de teste com um arquivo de exemplo.

> Leia exemplo.py, troque apenas o texto de boas-vindas para “Olá” e solicite a verificação git-check.

1. Confira a conta, o projeto e a conversa antes de enviar. No nível Padrão, aprove no tópico de origem do grupo privado autorizado. Em **Permissões do Telegram → Aprovações**, alterne entre **No tópico** e **Só privado**. Nos níveis Protegido e Restrito, em grupos sem tópicos e em conversas privadas, a revisão aparece no privado. Verifique o caminho e cada trecho removido ou inserido.
2. Use **Revisar próxima parte** até o fim e escolha **Aprovar uma vez** ou **Recusar** em até 5 minutos no total. Só a última parte permite gravar a edição inteira. Confira a confirmação de gravação. Se faltar confirmação, confira o arquivo antes de repetir. Sem aprovação, essa edição não é aplicada. Cada gravação aprovada é independente. Recusar a próxima não desfaz as anteriores.
3. Para aprovar comandos pelo celular, ative **Segurança → Execução pelo Telegram → Desenvolvimento remoto → Aplicar ao projeto** no Windows. O bot mostra o comando exato e o aviso de risco no destino de revisão. Confira o código antes de tocar em **Aprovar uma vez** em até 5 minutos. O tempo restante é atualizado aproximadamente a cada 30 segundos. Se o prazo do comando acabar, use **Revisar novamente** em até 1 minuto. O botão abre uma nova revisão de uso único se ainda houver tempo no turno e a pasta continuar válida. A execução exige nova aprovação. A mensagem acompanha o tempo de execução e recebe o resultado com códigos de erro reconhecidos. No Desenvolvimento comum ou no nível Restrito, o comando exige confirmação no PC em até 90 segundos.

O bot encaminha o texto digitado sem acrescentar instruções de comportamento. A descrição da ferramenta informa as operações, os limites e as aprovações exigidas. Uma recusa vale para aquela proposta. Você pode escrever “continue” ou especificar a alteração desejada na mesma conversa. Cada gravação exige aprovação própria. A ferramenta pode agrupar de duas a oito substituições sem sobreposição no mesmo arquivo. A prévia inclui todas e a decisão vale para o conjunto. Se o original mudar ou um trecho falhar, nenhuma delas é gravada. A aprovação de uma edição não autoriza testes, builds ou commits.

Esses botões atendem somente ao pedido iniciado pelo bot. Avisos de outras janelas do Codex continuam exigindo ação no PC.

### Contas recomendadas

Use **/top3** no privado para consultar até três contas autorizadas para envio no projeto, na ordem da troca automática. Cada linha mostra o saldo semanal disponível e um fator de prioridade. A consulta não troca a conta. Nos avisos de esgotamento, o bot exclui a conta esgotada e usa medições dos últimos cinco minutos e meio.

## Alertas do Desktop

Após duas falhas consecutivas na consulta de uma conta, o monitor avisa no privado. Falhas de comunicação são verificadas novamente pelo bot. Se a sessão expirou, reconecte o espaço no PC. Se a identidade não foi confirmada, confira a conta e o espaço em /contas. Dados incompletos geram um aviso sem pedir login. Após um alerta entregue, a primeira leitura válida dos dois saldos no monitor gera um aviso de recuperação, mesmo com saldo zerado. O monitor mantém esse estado em memória até reiniciar ou mudar o pareamento.

O bot inicia com alertas ativos. Abra **/menu → 🔐 Permissões → Alertas do Desktop → 🔕 Desativar alertas** para silenciar o monitor ou **🔔 Ativar alertas** para voltar a receber avisos. A escolha fica nas preferências assinadas do pareamento. Desativar preserva as respostas solicitadas, o acompanhamento de envios e a seleção atual.

- **Contas** — aproximadamente a cada cinco minutos o bot consulta os perfis cadastrados, inclusive os de limites. A primeira medição estabelece a referência. Há aviso quando o saldo de 5h ou semanal zera ou quando duas consultas seguidas não conseguem confirmar a disponibilidade. Uma conta sem perfil independente depende da sessão local correspondente. A verificação aguarda o fim de uma execução do bot. A primeira renovação antecipa a consulta só da conta afetada. Cada janela tem um aviso separado com os dois saldos, inclusive se a outra ainda estiver zerada. Ajuste os avisos em **/renovacoes**. **🟢 Cota disponível novamente** exige saldo positivo confirmado nas duas janelas e uso permitido pelo Codex.
- **Conversas** — com projeto definido, o bot confere o último turno das conversas originais autorizadas aproximadamente a cada cinco segundos. Avisa sobre conclusão, interrupção, falha e limites de uso ou contexto. Durante um objetivo ativo, aguarda a conclusão do objetivo para avisar sucesso. Também informa bloqueio e limites de uso ou de orçamento de tokens. O título do chat abre o aviso privado. Abaixo dele aparecem o resultado, a orientação quando houver uma ação pendente e o projeto. Os recibos em acompanhamento ficam com o fluxo de envio.
- **Prévias opcionais** — em **/menu → 🔐 Permissões → Alertas do Desktop → 👁 Ativar prévias**, permita incluir até 180 caracteres do início da resposta final nos avisos de execução ou objetivo concluído. A opção começa desativada e vale para as conversas autorizadas do pareamento, inclusive de outras contas. Para voltar a receber apenas o aviso, toque em **🙈 Desativar prévias**. O texto já enviado ao Telegram permanece no chat e pode aparecer na tela bloqueada.
- **Quando a prévia é omitida** — o conector precisa confirmar a conta, o projeto, a conversa, a execução concluída e uma resposta explicitamente marcada como final. Sem confirmação, com leitura demorada ou com indícios de conteúdo sensível, o aviso segue sem o trecho. A filtragem é parcial. Falhas, interrupções, perguntas e aprovações usam orientações curtas, sem reproduzir comandos, erros internos ou pedidos do usuário.
- **Perguntas e aprovações** — o canal local do Codex é consultado aproximadamente a cada 30 segundos. Como o canal pode não enxergar outra janela, o monitor também verifica novos registros locais das conversas identificadas como Codex Desktop e autorizadas no projeto. Ele detecta chamadas de ferramentas de pergunta ou atenção. Lê o cabeçalho e trechos recentes dos arquivos de sessão modificados em modo somente leitura, sem guardar ou enviar o conteúdo das linhas. Perguntas em texto livre podem passar sem aviso. Responda ou aprove no PC. O alerta não concede autorização.
- **💬 Abrir conversa** — verifica o pareamento, a pasta, a permissão e a visibilidade atual do ID. Abre a leitura do turno original no Telegram sem trocar a conta nem o fixado. Ao abrir, o painel anterior de confirmação deixa de valer. Quando a conta de envio coincide, **📌 Selecionar conversa** permite tornar essa conversa ativa.

O [hook local do Codex](https://learn.chatgpt.com/docs/hooks) pode complementar o canal quando o Desktop roda em outro processo. Revise no Codex os eventos **PermissionRequest** e **PreToolUse** do Telecode AI. O segundo é restrito a ferramentas de pergunta compatíveis. O hook não interpreta perguntas em texto livre. O Codex entrega a entrada da chamada localmente. O script isolado descarta os argumentos, não responde ao pedido e grava somente o hash do turno, o tipo e o horário na caixa local do projeto. O monitor exige turno em andamento e autorização de leitura. Para aprovações, o hook apenas antecipa a consulta. O bot exige duas confirmações de espera pelo Codex com pelo menos cinco segundos de intervalo. Se o canal não enxergar a janela, não haverá aviso de aprovação. Durante a execução do monitor, o bot agrupa a espera contínua por conversa, turno e conta e edita o aviso ao confirmar o fim da pendência. O encerramento não indica se a ação foi aceita ou recusada.

A caixa fica em `%LOCALAPPDATA%\TeleCodeAI\alerts`, separada dos históricos do Codex. O monitor descarta sinais com mais de dois minutos. Sem renovação pelo bot, a gravação para em até 75 segundos. Para desligar a integração no próprio Codex, desative os dois hooks nas configurações de Hooks. Para silenciar os alertas do bot use Permissões no Telegram.

O monitor funciona enquanto o bot e o PC estão ligados. Consultas periódicas podem perder eventos breves ou intermediários. A fila de avisos fica em memória, com até 100 entradas e até cinco envios por ciclo, com pausa de 15 segundos em lotes cheios. O bot evita repetir um estado contínuo e não repete entregas incertas. Com pareamento novo, a preferência volta ao padrão.

### Retomada automática

No modo Desktop, escolha uma vez a conta em /contas e a conversa em /conversas. A retomada vem ativa. No próximo reinício, confira o fixado ou /status. Se estiver livre, digite uma nova mensagem e confirme o envio. Use /atualizar se o turno mudou. Um envio pendente continua em acompanhamento pelo recibo, sem repetição automática.

Em **/menu → 🔐 Permissões → ⏸ Desativar retomada**, o bot apaga a seleção salva e mantém o uso atual. **▶️ Ativar retomada** volta a guardar a seleção atual. A opção de cópia é independente.

O PC guarda o ID da conversa e verificadores assinados da conta, sessão, projeto e origem da conversa. O registro não contém títulos, mensagens, credenciais, rascunhos ou confirmações. O bot confere o pareamento e o modo, valida a sessão e as permissões atuais, procura a conversa original no projeto e lê o turno mais recente. Em caso de falha, confira /contas e /conversas. O bot não escolhe outra conta de envio. Um novo pareamento não recupera a seleção anterior.

## Arquivar, restaurar ou remover contas

No privado com envio habilitado, abra **/contas → Opções de contas → Gerenciar contas**, escolha a conta pelo apelido e tipo, confira o endereço mascarado e confirme a ação. No Windows use **Contas e tópicos → Contas**. As ações valem para a sessão isolada do Telecode AI em todos os projetos. O pareamento, o acesso independente do Desktop e as conversas originais permanecem intactos.

- **Arquivar** mantém a sessão isolada e o apelido, suspende as consultas de limites, tira a conta da troca automática, limpa sua seleção e revoga as permissões de envio em todos os projetos.
- **Restaurar** fica em **Opções de contas → Arquivadas** no Telegram ou na própria lista do Windows. Reativa as consultas se a sessão ainda estiver válida. Autorize os envios novamente no PC. Se o login expirou, restaure antes de reconectar.
- **Remover** retira o cadastro isolado e tenta encerrar a sessão correspondente. Se o encerramento não puder ser confirmado, o painel avisa. Para cadastrar novamente, faça novo login. O histórico de consumo e as preferências associadas à identidade seguem a retenção normal. Se houver um acesso independente pelo servidor local, ele pode continuar visível.

Antes de arquivar ou remover, conclua os envios, troque a conta dos tópicos vinculados e ajuste a sincronização dos grupos para outra conta ou para o modo manual. Para remover uma conta com envios autorizados, revogue os envios em cada projeto ou arquive primeiro. Nenhuma dessas ações exclui a conta da OpenAI.

## Reserva semanal

No privado, abra **/contas → Opções de contas → ❄️ Reserva semanal**. Use **Ajustar percentual padrão** para escolher de 1 a 15% e **Ativar reserva → Confirmar** para incluir as contas atuais e futuras. Começa desativada, com padrão de 3%.

Selecione uma conta para definir um teto próprio, excluir com 0%, voltar ao padrão ou confirmar **🔓 Liberar neste ciclo**. Se o botão não aparecer, consulte **/limites** e confira se a proteção está ativa e se o vencimento semanal foi identificado. O próximo ciclo volta a usar a regra salva. Alterar o percentual individual também encerra a liberação manual.

Acompanhe o saldo livre e o horário estimado em **/limites**. Ao atingir a reserva, a troca automática pode escolher outra conta autorizada. Em uma conversa exclusiva, libere a reserva ou aguarde. Confira [os cálculos e as limitações](LIMITES.md#reserva-semanal-inteligente).

## Prazo de consumo

**🌐 Reset geral** fica no privado em **/contas → Opções de contas → 🎯 Prazos de consumo**. Toque em **Definir previsão**, informe uma data futura no formato `DD/MM/AAAA HH:MM` do PC ou acrescente `UTC`, `PST`, `PDT` ou `PT`. Também é possível colar no editor um aviso como `tomorrow by 4pm PST` ou `Codex reset by Dec 20, 00:00 UTC`. Sem ano, o horário deve estar nos próximos sete dias. O bot não abre links nem usa o percentual de confiança para tomar decisões.

Revise a conversão do horário de origem para o horário do PC, escolha **Sem margem**, **30**, **60** ou **120 minutos** de antecipação e toque em **Aplicar a todas**. Confira o resultado em /limites. Para cancelar uma previsão já aplicada, use **Remover previsão → Confirmar remoção**. Só há uma previsão ativa por pareamento e ela não substitui os prazos individuais. Veja as [regras do prazo geral](LIMITES.md#prazo-geral-para-reset-previsto).

No chat privado do bot, acesse **/contas → Opções de contas → 🎯 Prazos de consumo → conta**. Todo o ajuste pode ser feito pelo Telegram com o bot em execução, sem abrir o painel do Windows ou confirmar no PC.

- **📅 Data fixa** aceita uma data futura no horário do PC, por exemplo `21/12/2026 18:30`. Uma data futura permanece salva mesmo se o saldo zerar ou a cota renovar antes dela. Se a data passar e houver saldo semanal, a conta mantém prioridade enquanto estiver disponível.
- Para recuperar um prazo apagado por uma versão anterior, selecione **📅 Data fixa** e digite novamente a última data e hora registradas para essa conta no ciclo atual. A recuperação exige uma amostra local dessa meta, saldo semanal e nenhuma outra meta ativa. A atualização por si só não restaura datas removidas.
- **🔁 Antecipação recorrente** aceita de 1 a 167 horas. Envie `24` para antecipar a meta em um dia toda semana.
- **Remover prazo** volta a usar a renovação real. Escolher outro modo substitui a meta. **Cancelar** preserva a anterior.

Responda em até cinco minutos. A resposta durante a edição fica fora da conversa do Codex. Consulte a prioridade em /contas e a [previsão de consumo](LIMITES.md#prazo-e-ritmo-por-conta) em /limites. Os avisos de risco seguem a preferência de alertas em Permissões.

## Conversas exclusivas

Abra **/conversas** ou **/contas → Opções de contas → 🔒 Conversas exclusivas**. Escolha a conta autorizada e confirme **Criar ou abrir no privado**. A primeira vez cria uma conversa vazia no Codex com o apelido da conta. As próximas abrem a mesma conversa neste projeto. Nenhum prompt é enviado durante a criação.

Para levar a conversa ao grupo, use **/topicos → Administrar grupo → 🔒 Tópicos exclusivos por conta**. Escolha uma conta ou todas as restantes e confira o grupo antes de confirmar. Consulte os [detalhes de criação e retomada](TOPICOS.md#tópicos-exclusivos-por-conta).

A conta fica fixa no Telecode AI. A escolha manual, a prioridade por conversa e a troca por esgotamento não podem substituir a conta de uma conversa exclusiva. Para usar outra, abra outra conversa. Se a autorização for revogada, o envio fica bloqueado. O Codex Desktop e outros clientes externos não são controlados por essa regra.

Ao alterar o apelido pelo Telegram ou pelo Windows, o bot atualiza a conversa, os tópicos vinculados e os fixados correspondentes. Remover o apelido restaura o nome padrão da conta. Os identificadores e o histórico são mantidos. Se a conversa estiver em uso ou o Telegram não confirmar a alteração, o bot tenta de novo nos ciclos de sincronização usando o apelido mais recente.

## Conta global

No privado, abra **/contas → Opções de contas → 🌐 Conta global**, escolha o perfil e confirme. No tópico, use **/conta → 🌐 Seguir global**. No privado, abra a conversa em **/conversas** e toque em **🌐 Seguir global**. Confirme em cada conversa. A seleção do privado e os vínculos dos tópicos são independentes.

Mudar a conta global só afeta os vínculos que você marcou. A conta exibida pode continuar sendo a anterior até o próximo pedido. O bot confere a autorização no projeto, o saldo e o histórico original antes de enviar. Se o destino mudar durante a revisão, confirme novamente. Sem acesso, o envio fica bloqueado. Para sair, toque em **📌 Manter a conta atual**. No privado volta a valer a regra do projeto.

## Prioridade por conversa

No privado, escolha uma conta autorizada, abra a conversa em **/conversas** e toque em **⚡ Sempre usar a mais prioritária → ✅ Ativar nesta conversa**. Volte à conversa para escrever. No tópico, use **/conta** e confirme a preferência ali mesmo. Escolha uma conta para fixá-la, **Trocar ao esgotar** para manter a atual até zerar uma janela ou **Sempre usar a mais prioritária** para reavaliar a cada pedido. Somente contas autorizadas para o projeto participam. Conversas exclusivas permanecem fixas. No Windows, abra **Contas e tópicos** e use a opção da conversa privada atual ou do tópico selecionado.

A lista de contas da conversa segue a [prioridade de uso](LIMITES.md#disponibilidade-e-prioridade), mesmo com a visualização alfabética em /limites. A conta exibida é a atual. A cada rascunho e confirmação, o bot confere os saldos das contas autorizadas e a compatibilidade com a conversa original. A prioridade pode mudar com saldo restante. Se mudar durante a revisão, confirme o novo destino. O bot nunca repete o pedido.

A comparação volta a ocorrer depois da resposta, quando o recibo for encerrado e a conversa continuar livre. Em consulta manual, abra **/status** para receber a resposta. Se a seleção mudar ou faltar uma verificação, a próxima tentativa volta a conferir a prioridade. Sem destino elegível, nada é enviado. Use **/atualizar** antes do próximo pedido privado.

No privado, a preferência depende da retomada automática e fica associada ao projeto, ID e árvore da conversa. Desativar a retomada apaga essas preferências. Escolher outra conta manualmente ou tocar em **📌 Manter a conta atual** desativa a prioridade naquela conversa e volta a aplicar a regra do projeto. A preferência de cada tópico é independente.

## Troca automática por limite

Em `/contas`, o total e os contadores abrangem todas as páginas. **Disponíveis** têm saldo nas duas janelas. **Esgotadas** têm pelo menos uma janela zerada. **Não verificadas** aparecem quando faltam dados para classificar. O saldo inclui perfis **Só limites**, que não podem receber mensagens.

Com envio habilitado no PC, abra **/contas → 🔁 Ativar troca automática → ✅ Ativar neste projeto**. A opção começa desligada e fica salva por pareamento e projeto. Para desligar, toque em **⏸ Desativar troca automática**. Selecione a conta inicial normalmente.

Com a troca ativa, **⏭️ Próxima conta** mostra a primeira alternativa autorizada com uso permitido e saldo confirmado nas duas janelas. É uma previsão com os dados da consulta. Na troca, o bot revalida os limites e o acesso à conversa original e pode escolher outra alternativa.

O bot verifica a conta ao preparar e confirmar um envio. Também verifica após uma resposta automática se a consulta do fixado detectar saldo zero, o recibo estiver encerrado e a seleção continuar a mesma. Não há monitoramento contínuo. Se a janela de 5h ou semanal zerar, a [prioridade de uso](LIMITES.md#disponibilidade-e-prioridade) determina a ordem das alternativas, mesmo na visualização alfabética.

Só entram contas autorizadas no projeto, com sessão verificada, uso permitido, saldo nas duas janelas e acesso à mesma conversa livre e ao mesmo turno. O bot informa a troca e exige confirmação para enviar ao novo destino. Sem alternativa válida, a seleção é mantida. Confira `/limites` e `/contas`. Nenhum pedido é repetido, nenhum reset é consumido e a seleção do Desktop permanece intacta.

## Cópia de mensagens

Em **/menu → Permissões → Central de Segurança**, confira o nível ativo. Protegido e Restrito bloqueiam a cópia das novas mensagens e as prévias dos alertas. As opções individuais abaixo voltam a valer no Padrão.

Por padrão, as mensagens do Desktop ficam protegidas. Para copiar, abra `/menu` → **🔐 Permissões** → **📋 Permitir cópia e encaminhamento**. Toque em **🔄 Reabrir conversa**, use `/atualizar` ou consulte `/limites` novamente. A seleção e a cópia do texto são feitas no aplicativo do Telegram.

A permissão vale para todas as contas no privado pareado, incluindo menus, mensagens de sistema, alertas, erros, confirmações, fixado, históricos, respostas, gráficos e limites. O [Telegram](https://core.telegram.org/bots/api#sendmessage) também permite salvar e encaminhar essas mensagens. Isso inclui os e-mails completos de `/contas` e da edição de apelidos. Confira o conteúdo antes de encaminhar. Cada grupo tem uma preferência independente. No privado, abra **/topicos → Administrar grupo → Segurança do grupo → Cópia no grupo → Confirmar cópia**. Para revogar, toque em **Cópia no grupo → Confirmar proteção**. A escolha vale para novas mensagens em todos os tópicos desse grupo, incluindo avisos, históricos e respostas. O Telegram pode impor restrições adicionais. Fixados e mensagens anteriores conservam a proteção original. O botão **Copiar ID** em `/id` funciona independentemente dessa preferência.

Para voltar à proteção, toque em **🔒 Bloquear cópia** no mesmo menu. A mudança só vale para mensagens abertas depois dela. Quando a proteção muda, o bot envia uma nova mensagem porque a [edição de texto](https://core.telegram.org/bots/api#editmessagetext) preserva a proteção original. Mensagens já entregues conservam a configuração que tinham. Reabra o painel desejado pelo comando correspondente. Ao atualizar a conversa ativa, o bot substitui o próprio fixado se a proteção mudou e preserva os demais fixados. Um novo pareamento volta ao padrão protegido.

### Apelidos

Confira o endereço completo em `/contas`. Com o envio habilitado, abra **Opções de contas**. Toque em **✏️ Apelidos**, escolha a conta e confira o e-mail verificado, o tipo e o apelido atual. Se aparecer **Sem apelido**, você está definindo o primeiro nome. Digite o novo apelido em até 5 minutos. Por exemplo, use **Casa** e **Trabalho**. Comece com uma letra e use até 20 caracteres, incluindo espaços, hífen e sublinhado. Para voltar à identificação numérica, selecione a conta e toque em **Remover apelido**.

O bot consulta os perfis para ordenar antes da paginação e confere a identidade do usuário e do espaço antes de mostrar o endereço. **E-mail indisponível** indica que não havia uma sessão confirmada para o endereço. Confira o login no PC e atualize Contas. Os demais painéis identificam a conta pelo apelido ou **Conta N** e pelo tipo de espaço. Essa regra se aplica aos rótulos do bot e preserva o texto original das conversas.

O apelido identifica o usuário e o espaço juntos. Duas contas com o mesmo e-mail podem ter apelidos distintos. Os nomes ficam no PC e sobrevivem ao reinício do bot. Um novo pareamento começa com preferências novas. O nome não altera a identidade ou os direitos da conta.

Em **Contas** ou **Limites**, toque em **🔤 Ordenar por apelido** ou **⚡ Prioridade de uso**. A escolha vale para os dois painéis durante a sessão do bot. Ao reiniciar, o bot volta à prioridade de uso. Confira [como a prioridade é calculada](LIMITES.md#disponibilidade-e-prioridade).

A consulta de limites não muda a conversa, o destino de envio ou a conta do Codex. O botão **📊 Limites** aparece no menu principal e em **Contas**.

## Adicionar uma conta a partir do Telegram

1. Abra `/contas` e toque em **➕ Adicionar conta**. O pedido vale apenas para limites.
2. Escolha **Edge**, **Chrome**, **Firefox** ou **Brave** para abrir uma janela normal. Para uma janela privada, use **🕶 Navegador padrão · anônimo**. O bot confere novamente o padrão HTTPS do Windows ao abrir. Se for incompatível, use **📋 Copiar link no PC**. O menu lista os navegadores encontrados nas pastas padrão do Windows. Confirme o destino no computador em até 90 segundos.
3. Se escolheu copiar, aguarde **📋 Link copiado no PC** e cole na barra de endereço do navegador do mesmo computador em até 90 segundos. Uma janela normal pode usar uma sessão já aberta. Confira o usuário e escolha o espaço **Pessoal** ou **Business**. Se estiver na conta errada, cancele e repita com outro perfil ou uma janela privada.
4. Confira a máscara e o tipo de espaço na segunda janela do Windows. Confirme em até 90 segundos para permitir que o Telegram pareado consulte os limites.
5. Toque em **👤 Contas** para conferir o novo cadastro. Para o mesmo e-mail com dois espaços, repita o processo uma vez para cada espaço. Para outro usuário do mesmo espaço Business, faça um novo login com esse usuário. As duas cotas ficam separadas. Reconectar a mesma combinação de usuário e espaço substitui a sessão correspondente e exige autorizar as conversas novamente.

O login deve terminar em menos de 10 minutos. Se o botão expirar, abra `/contas` novamente. Nunca cole senha, URL de retorno, chave ou código no Telegram.

O link de login fica no PC. Copiar substitui a área de transferência, que pode ser lida por outros programas. O bot pede ao Windows a [exclusão do histórico e da sincronização](https://learn.microsoft.com/en-us/windows/win32/dataxchg/clipboard-formats) e tenta remover a cópia ao concluir, cancelar ou completar 90 segundos. Uma cópia posterior é preservada. Essa opção é independente da permissão de copiar mensagens do Telegram.

**Só limites** indica que o bot não ganhou acesso às conversas desse espaço pelo cadastro. Para autorizar conversas, siga [Trocar de conta](README.md#trocar-de-conta). No modo de envio, o ✅ indica a seleção do Telegram. No modo de leitura, indica o servidor local. A janela do aplicativo pode usar outra conta.

## Comandos no PC

Execute na raiz do projeto com o ambiente preparado. Os comandos de cadastro e diagnóstico terminam sem iniciar outra instância do bot.

| PowerShell | Finalidade |
| --- | --- |
| `.\.venv\Scripts\python.exe run.py --pair` | Parear o proprietário do Telegram com o login de conversas do PC. Um novo pareamento invalida os vínculos anteriores. |
| `.\.venv\Scripts\python.exe run.py --register-account` | Autorizar a leitura do login do servidor local. Para escolher um executor, use `/contas`. Também disponível em [registrar_conta.cmd](registrar_conta.cmd). |
| `.\.venv\Scripts\python.exe run.py --usage-login` | Conectar um espaço diretamente no PC. Também disponível em [configurar_uso.cmd](configurar_uso.cmd). |
| `.\.venv\Scripts\python.exe run.py --usage-check` | Ver o relatório no console, sem publicar no Telegram. |
| `.\.venv\Scripts\python.exe run.py --unpair` | Revogar o pareamento localmente. |
| `.\.venv\Scripts\python.exe run.py --desktop` | Iniciar em leitura. Adicione `--project "C:\projeto"` para filtrar a pasta. |
| `.\iniciar_bot.ps1 -Project 'C:\projeto' -AllowInput` | Iniciar em segundo plano com envio de texto por conta e confirmação para essa pasta. |
| `.\iniciar_bot.ps1 -CheckOnly` | Verificar se há um processo do bot. |

## Modo isolado

O comando `.\.venv\Scripts\python.exe run.py --isolated` inicia o perfil separado. Encerre a outra instância antes de usá-lo. Esse modo tem seus próprios logins e conversas.

| Português | English | Finalidade |
| --- | --- | --- |
| `/idioma` | `/language` | Escolhe o idioma das sugestões e da ajuda no privado e nos grupos autorizados. |
| `/iniciar` · `/ajuda` · `/id` · `/desparear` | `/start` · `/help` · `/id` · `/lock` | Menu, ajuda, ID e revogação. |
| `/entrar` · `/cancelar_login` · `/contas` | `/login` · `/cancel_login` · `/accounts` | Login, cancelamento e gerenciamento de sessões do perfil isolado. |
| `/limites` · `/renovacao` | `/usage` · `/bankedreset` | Consultar cotas e, pelo último comando, gerenciar uma renovação guardada. O Desktop só permite consulta. |
| `/projetos` · `/pasta` | `/projects` · `/cd` | Selecionar o projeto. |
| `/nova` · `/retomar` · `/conversas` · `/sessoes` · `/ativas` | `/new` · `/resume` · `/chats` · `/sessions` · `/active` | Criar, retomar ou alternar conversas. |
| `/rascunho` · `/enviar` · `/voz` | `/draft` · `/send` · `/voice` | Preparar texto, anexos e áudio. |
| `/modelo` · `/fila` · `/orientar` · `/parar` · `/cancelar` | `/model` · `/queue` · `/steer` · `/stop` · `/cancel` | Escolher o modelo, gerenciar a fila, orientar ou interromper uma tarefa. |

## Novidades e consulta rápida

No privado, abra **/menu → ✨ Novidades** para ver a versão mais recente e navegar pelas anteriores. O Windows mostra o mesmo [histórico](CHANGELOG.md) em **Atualizações**.

Em **/contas**, o painel reutiliza o status por até cinco segundos após a leitura. Ele confere a identidade a cada abertura. Use **/limites** para solicitar uma consulta atualizada. O cache serve apenas para exibição.
