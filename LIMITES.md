# Consultas de limites no Desktop

> Para conectar contas e usar o painel, siga o [guia de comandos](COMANDOS.md). Este documento descreve a origem dos dados, os limites de segurança e o diagnóstico no PC.

## Ciclos automáticos de 5h

A primeira solicitação que usa a franquia de 5h após o vencimento inicia a próxima janela nos [planos com esse limite](https://help.openai.com/en/articles/20001516-managing-usage-with-gpt-6-astra-in-chatgpt-and-codex). Iniciar antes pode adiantar a próxima renovação e consome parte do saldo semanal. A franquia semanal permanece a mesma.

1. Abra **/ciclos** e confira a inclusão de contas. **Usar inclusão manual** mantém as participantes e deixa as próximas de fora até você adicioná-las em **Gerenciar contas**. **Usar inclusão automática** mantém a seleção atual e inclui as próximas contas autorizadas para envio no projeto. As contas que já estavam de fora continuam fora até você incluí-las. Perfis apenas de consulta nunca participam. Trocar o modo não ativa nem pausa os ciclos. Agendas novas começam pausadas com inclusão automática. A agenda manual da 1.25.0 mantém o modo manual, a seleção, os horários e o estado de ativação.
2. O padrão é das 07h às 03h do dia seguinte, todos os dias, no horário do PC. Use `/ciclos 07:30 22:00 23456` para segunda a sexta ou `/ciclos 07:30 22:00 17` para o fim de semana. Use 1 para domingo, 2 para segunda, 3 para terça, 4 para quarta, 5 para quinta, 6 para sexta e 7 para sábado. Omitir os dias seleciona todos. Confirme a alteração. Na agenda noturna, a madrugada pertence ao dia de início.
3. Escolha **Ativar ciclos** e confirme. O bot verifica a elegibilidade periodicamente enquanto estiver ligado. O Windows pode estar bloqueado. Durante suspensão, desligamento ou bloqueio do Telecode AI, os ciclos ficam parados. Ao voltar, o bot verifica a janela atual e descarta os horários perdidos.
4. Confira **Histórico e consumo** ou **Contas e tópicos → Ciclos de 5h** no Windows. Para interromper os próximos pedidos, use **Pausar** ou retire a conta. Revogar o envio ou arquivar suspende a participação. Ao reautorizar o mesmo usuário e espaço, a conta volta se estiver na lista manual ou se a inclusão for automática e ela não tiver sido excluída. As exclusões ficam vinculadas ao pareamento e ao projeto.

### Diagnóstico dos ciclos

- O bot usa a conta autorizada no cofre, uma pasta vazia e um turno temporário com o texto fixo `OK`, GPT-6 Luna e esforço baixo. Não abre o projeto, não usa /compact, não troca o perfil ativo do Desktop e não cria tópico. O modelo precisa estar disponível na conta. Os ciclos não resgatam resets.
- Um saldo de 100% também pode indicar uma janela em uso. Duas leituras espaçadas devem indicar vencimento móvel, próximo a cinco horas de cada consulta. O bot só confirma o início se o vencimento se estabilizar depois do turno. Esse sinal é empírico e pode mudar. Uso simultâneo em outro cliente pode iniciar a janela no intervalo entre a consulta e o envio.
- Uma janela ativa aguarda a renovação. Uso comum indisponível, modelo ausente, planos sem as duas janelas, créditos extras disponíveis ou desconhecidos, semanal com 1% ou menos e dados inconclusivos impedem o envio. A proteção se baseia no estado informado pelo servidor. Não existe reserva atômica de cota com outros clientes.
- Uma execução em andamento adia os ciclos de todas as contas. Um recibo pendente adia apenas a conta do envio. Confira /status na conversa do envio original. A tentativa é registrada antes do turno e impede outra solicitação por 5h e 10 segundos, inclusive após falha ou reinício. A única exceção exige envio anterior confirmado, recarga semanal antecipada observada em leituras próximas sem queda ou aumento de créditos, recuperação das 5h para 100% e nova confirmação de janela móvel. A previsão sozinha nunca basta. Com saldo semanal positivo observado após o esgotamento, o agendador reavalia a conta na próxima rodada dentro do horário autorizado, sem esperar a data antiga. As rodadas são sequenciais e aguardam o bot livre. **Sem confirmação** indica que o resultado não foi comprovado.
- As tentativas e medições disponíveis ficam separadas por 90 dias no registro local assinado de consumo. As estatísticas de tokens das conversas não incluem sessões efêmeras. O saldo oficial já reflete o uso da automação. Com alertas do Desktop ligados, o privado recebe falhas, com repetição limitada, e um resumo do dia anterior quando houver tentativas nas contas selecionadas.

## Capacidade geral

Abra **/limites** no privado ou **Contas e tópicos → Limites** no Windows. O painel usa a mesma consulta dos cartões individuais. A fração de leituras mostra quantas contas têm os dois saldos conhecidos entre as cadastradas e não arquivadas. Falhas e janelas vencidas sem atualização ficam fora da média. Cada perfil tem o mesmo peso, inclusive quando um endereço tem espaços Pessoal e Business. A equivalência em contas é uma soma de percentuais dividida por 100. Planos diferentes podem oferecer quantidades distintas de tokens.

- Verde indica a parcela usável agora. A conta precisa ter uma sessão de envio autorizada para o projeto, uso ordinário liberado e saldo positivo nas duas janelas. A trava de uma conversa específica ainda pode impedir o envio.
- Amarelo representa o saldo restante que não atende a esses critérios. Cinza ou branco representa o percentual consumido. No Telegram, cada segmento vale aproximadamente dez pontos. Confira os valores numéricos para saldos pequenos.
- Um semanal zerado tem precedência na contagem de esgotadas. Os resets bancados aparecem separados do saldo e nunca são consumidos pela consulta.
- A autonomia soma as horas de uso semanal restante das contas usáveis, uma após a outra. Usa o ritmo estimado de cada perfil, com referência inicial de 48 horas e histórico de até 14 dias. Não prevê pausas por limite de 5h, novos gastos fora do projeto ou recargas. A projeção de 5, 24 e 48 horas simula outra situação, com consumo zero e reposição integral nas renovações conhecidas.
- **/contas** resume as médias. No privado, **/status** reaproveita por até cinco minutos o resumo da última consulta de limites no mesmo projeto e pareamento. O fixado e os tópicos continuam restritos à conta vinculada.

### Alerta geral

Em **/limites → Alerta geral** ou **Limites → Alerta de capacidade → Salvar**, escolha de 10% a 50% em passos de dez ou desative. A preferência é compartilhada e começa desativada. Mantenha os alertas do Desktop ligados. O monitor usa leituras recentes de todas as contas e exige ao menos um perfil autorizado. Se qualquer janela usável chegar ao patamar, o bot avisa no privado e o aplicativo solicita uma notificação na bandeja. A exibição depende das configurações do Windows. O aviso pode voltar quando ambas ultrapassarem o patamar em mais de cinco pontos e uma delas cair novamente. A tentativa fica registrada mesmo se o Telegram não confirmar a entrega. Os avisos individuais de risco de sobra continuam independentes.

## O que aparece

Cada espaço mostra o [apelido](COMANDOS.md#apelidos) ou **Conta N** e o tipo confirmado pelo Codex. Consulte o endereço completo em `/contas`. O painel diferencia espaços Pessoal e Business mesmo quando os endereços coincidem. Exemplo fictício em horário local do PC.

```text
🟢 Casa · Pessoal
⭐ Selecionada
⏳ 5h ███████░░░ 73% · 1h15
📆 7d ████░░░░░░ 41% · 3d2h
🎟 Resets bancados · 1
⏰ Expira em 1d
▸ Detalhes e metas

🟠 Trabalho · Business
🔒 Só limites
Limite 5h esgotado
⏳ 5h ░░░░░░░░░░ 0% · 2h
📆 7d ██████░░░░ 60% · 5d
▸ Detalhes e metas
```

## Reserva semanal inteligente

A reserva começa desativada. Ao ativar, o padrão de 3% vale para contas atuais e futuras de todos os projetos do pareamento. Cada conta pode herdar o padrão, ter um teto de 1 a 15 pontos percentuais da cota semanal ou ficar de fora com 0%. As preferências individuais continuam salvas ao desativar o recurso. Veja [como configurar no Telegram](COMANDOS.md#reserva-semanal) e [no Windows](WINDOWS.md#administrar-contas-limites-e-tópicos-no-windows).

O prazo efetivo é o menor entre a renovação, a meta individual e a previsão geral com margem ainda aplicável. A partir da próxima renovação de 5h informada pelo Codex, o Telecode projeta janelas consecutivas de cinco horas. A última começa estritamente antes do prazo. Se a renovação das 5h coincidir com o prazo ou cair depois dele, a reserva é liberada agora. A hora projetada pode mudar quando uma janela não é iniciada imediatamente. A liberação não agenda um envio.

O saldo protegido é o menor entre o saldo semanal, o teto configurado e a quantidade estimada que cabe no tempo útil da última janela. O cálculo começa com 15 pontos por cinco horas e usa a proporção observada nos últimos 14 dias. Quando disponíveis, o ritmo histórico da conta e a média das últimas 24 horas reduzem esse teto. Por exemplo, entre as 21h e um prazo às 23h, o teto inicial é de 6 pontos. Uma meta de 3% protege 3 pontos, uma de 10% protege no máximo 6.

Para janelas finais sobrepostas, o bot divide a velocidade somada das contas com observações recentes entre as concorrentes. Se a medição de ritmo estiver incompleta, reparte a estimativa de uma janela. Usa os últimos dados já observados de cada conta por até 30 minutos, por isso a primeira consulta pode ser parcial. O valor é recalculado nas próximas leituras. A liberação manual vale apenas para o vencimento semanal verificado. Uma nova renovação reativa a regra.

Ao atingir a reserva, a conta deixa de disputar envios automáticos e o ciclo de 5h não inicia o turno de abertura. Uma conta fixa ou exclusiva continua vinculada e exige liberação para usar o saldo protegido. Na última janela, a conta elegível recebe prioridade adicional, preservando a precedência de prazos já vencidos. O gráfico de capacidade marca em roxo a parte reservada nas amostras coletadas desde a ativação. O saldo protegido não conta como gasto.

O Telecode verifica a cota antes do turno. Um pedido pode gastar mais que o saldo livre, e o Desktop, o VS Code e outros clientes podem usar a mesma conta. A reserva não interrompe tarefas, não resgata créditos e não constitui uma trava do provedor. O monitor de alertas usa a preferência existente de avisos de contas e pode demorar até a próxima consulta para perceber uma transição.

## Disponibilidade e prioridade

No privado, **Compacto** é a visualização inicial. A cor indica o saldo das janelas, sem conceder autorização de envio. ⭐ identifica a conta selecionada no privado, ⚡ a primeira elegível na ordem de prioridade e 🔜 a próxima candidata à troca automática quando aplicável. A conta selecionada e a ordem de exibição são independentes. O relógio ⏰ destaca resets que expiram em até 48 horas.

Abra **Detalhes e metas** em uma conta ou use **Detalhado** para ver todas as datas. As projeções da coluna **No ritmo atual** usam a amostra recente, descontam a espera pelas 5h e param no prazo ou no esgotamento do saldo. O travessão indica amostra insuficiente. Os alertas ficam visíveis mesmo com os detalhes recolhidos. Se o Telegram rejeitar o Rich Text, use **Detalhado** para ler os dados em texto simples.

No Telegram, cada conta tem um bloco com o saldo disponível, a renovação de cada janela e os resets bancados. Com a semana esgotada, aparece a contagem até a renovação semanal. Se houver uma previsão global anterior ainda válida para a conta, aparece também o tempo até a possível recarga, sem descontar a margem de consumo. No fixado, `🌐?` indica essa previsão. A contagem das 5h só aparece com saldo semanal disponível. As metas de 1h, 5h, 24h e 48h indicam o consumo acumulado desejado desde a consulta, em pontos percentuais da cota semanal. Compare cada prazo separadamente, sem somar os valores.

Nos detalhes de `/limites` e `/quota`, as duas janelas mostram o tempo restante e a data e hora da renovação no horário do PC sempre que o Codex informa os prazos. Em `/status`, a consulta fica restrita à conta da conversa e mostra apenas tempos relativos. Os limites são compartilhados pelas conversas dessa conta.

O painel resumido de `/contas` segue estas regras.

- 🔴 Semanal esgotado tem precedência, mesmo se as duas janelas esgotarem. Só aparece a renovação semanal.
- 🟠 Com saldo semanal e 5h esgotado, aparecem os prazos de renovação de 5h e semanal.
- 🟢 Com saldo nas duas janelas, o painel mostra os percentuais restantes e os prazos de 5h e semanal, mesmo quando faltam mais de 48 horas.
- 🎟️ Se houver resets bancados disponíveis, aparece o tempo até o primeiro vencimento ou um aviso de validade indisponível.
- ⚪ Uma sessão inválida ou dados incompletos impedem confirmar a disponibilidade. A autorização de envio por projeto permanece separada do saldo.

Em `/contas` e `/limites`, a ordem por prioridade coloca primeiro as contas disponíveis com prazo personalizado vencido e saldo semanal. Entre contas nessa situação, ou entre as demais disponíveis, vale a menor margem. A margem é o tempo até a meta da conta menos o tempo estimado para consumir o saldo semanal. A previsão começa em 48 horas para 100%. Uma conta com 75% de saldo e 30 horas restantes tem margem de −6 horas e vem antes de uma conta com margem positiva.

Se o próximo reset bancado disponível expira em menos de 48 horas, subtrai também a diferença entre 48 horas e o tempo até o vencimento. O menor resultado vem primeiro. Em empate, ganha o maior saldo de 5h, depois o semanal. As esgotadas aparecem em seguida por ordem de renovação e as desconhecidas ficam no fim. A [troca automática](COMANDOS.md#troca-automática-por-limite) usa essa prioridade entre contas elegíveis. Ordenar por apelido ignora acentos e caixa. A ordem não seleciona uma conta nem usa resets.

### Metas de consumo

Abra **/limites** no privado ou **Limites** no Windows. A meta usa o saldo semanal em pontos percentuais (pp) dividido pelas horas disponíveis até o prazo da conta ou a renovação, o que vier primeiro. Se as 5h acabaram, desconta a espera conhecida. Sem tempo útil, o saldo restante aparece como sobra. Uma sobra no prazo antecipado ainda pode ser aproveitada antes da renovação real.

Com 60% restantes e 12 horas úteis, a meta é de 5 pp/h. A taxa diária equivalente é de 120 pp/dia, mas a meta para as próximas 24h é de apenas 60 pp. As metas de 1, 5, 24 e 48 horas respeitam a espera e o saldo atual. O cálculo pressupõe consumo uniforme, sem novas pausas, novas recargas ou aplicação de resets bancados.

O total soma as taxas individuais das contas com metas calculáveis. O painel distingue o conjunto autorizado no projeto quando há outras contas. Para a comparação real, entram somente perfis com ao menos duas horas medidas nas últimas 24 horas. A taxa real divide as quedas de saldo pelo tempo observado, incluindo pausas e ignorando aumentos, trocas de ciclo e lacunas acima de seis horas. O consumo pode incluir outros projetos. Percentuais de contas diferentes têm peso igual e não equivalem a quantidades fixas de tokens.

A sobra prevista usa o ritmo dinâmico abaixo, com referência inicial de 48h e suavização. Por isso pode divergir da comparação com as últimas 24h. O aviso de risco segue **Permissões → Alertas do Desktop** e o controle de repetição por conta e prazo. O Telegram privado detalha a meta e a bandeja mostra a previsão sem identificar a conta. Confira o [gráfico de metas](CONSUMO.md#metas).

### Prazo geral para reset previsto

No Telegram privado e no Windows, cole o aviso ou digite a data e a hora. PST usa UTC−8 e PDT usa UTC−7. PT segue o horário de Los Angeles na data indicada. Para horas repetidas ou inexistentes durante as mudanças de horário, informe PST, PDT ou UTC.

“Hoje” e “amanhã” (também “today” e “tomorrow”) usam a data no fuso indicado no momento da leitura. Confira a data ao colar avisos antigos. Se houver uma data explícita junto de uma referência relativa, a explícita prevalece. Por exemplo, `Dec 20, 00:00 UTC` equivale a 19/12 às 21h em Brasília em 2026. Duas datas explícitas exigem escolher uma. Revise a origem, UTC e o horário local antes de confirmar. A confirmação mantém o instante da prévia mesmo que o dia mude.

Uma previsão é uma meta de planejamento, sem garantia de recarga. Ela vale até o instante previsto para todas as contas ativas do pareamento, inclusive as ativadas nesse período, em todos os projetos. Contas sem leitura semanal válida não recebem projeções. A previsão não concede acesso a contas, não ativa a troca automática e não cria tarefas.

A prioridade, as metas de consumo, os gráficos de ritmo e os alertas usam o prazo mais próximo entre a renovação semanal, a meta individual e o horário previsto menos a margem escolhida. Se ainda houver saldo quando a margem começar, a meta geral fica vencida até o horário previsto. Depois, as contas seguem suas próprias metas e renovações, mesmo se o anúncio não se concretizar.

Uma recarga semanal antecipada detectada entre duas leituras próximas após configurar a previsão, sem variação no número de créditos, encerra a meta geral apenas para essa conta. É uma inferência local. A renovação de 5h, o recebimento de créditos e o uso identificado de um reset bancado não encerram a meta geral. Nenhum saldo real é alterado pelo Telecode.

### Prazo e ritmo por conta

No Windows, abra **Contas e tópicos → Limites** e veja **Ritmo semanal** abaixo dos saldos de cada conta. No Telegram, em **/limites**, a linha `🎯 ───●┼──── 🟡 0,75× · +20h` compara o ritmo observado à meta da conta. O centro representa 1×. À esquerda há risco de sobra e à direita o saldo pode acabar cedo. Verde indica até 10% de diferença, amarelo e laranja indicam desvios e vermelho destaca extremos ou capacidade insuficiente. **+20h** indica que faltariam vinte horas para consumir o saldo no prazo. **−20h** indica esgotamento vinte horas antes. O sinal positivo representa uma projeção, sem transferência de saldo para a semana seguinte.

A meta divide o saldo semanal pelo tempo útil até o prazo personalizado ou a renovação semanal, descontando a espera se a janela de 5h estiver esgotada. A linha usa o ritmo das últimas 24h com pelo menos duas horas observadas. Se faltar essa amostra, usa a previsão histórica da conta quando disponível. Sem dados suficientes, aguarda histórico. As previsões detalhadas e a prioridade usam o ritmo suavizado de até 14 dias e podem divergir do ritmo recente.

Como estimativa inicial, uma janela de 5h completa equivale a 15 pontos percentuais da semana. A proporção passa a usar as quedas de saldo observadas na conta nos últimos 14 dias quando há pelo menos três intervalos com consumo e 100 pontos de 5h acumulados. Só entram pares com a mesma renovação de 5h registrada e o mesmo ciclo semanal, sem aumento de saldo. A previsão inclui esperas de 5h. A sobra mínima supõe uso integral das janelas que começam antes do prazo, sem gastar resets bancados.

O dono pode definir a meta [no Telegram](COMANDOS.md#prazo-de-consumo) ou [no Windows](WINDOWS.md#administrar-contas-limites-e-tópicos-no-windows). A meta vale para a conta em todos os projetos do pareamento. Sem antecipação vale a renovação semanal. A data fixa futura permanece salva mesmo com saldo zero ou mudança de ciclo. Se o reset geral antecipar a meta, a data individual volta a valer assim que a recarga for identificada nessa conta ou a previsão expirar. Uma data já vencida termina ao zerar o saldo semanal ou mudar de ciclo. A antecipação recorrente subtrai de 1 a 167 horas de cada renovação e continua no ciclo seguinte.

Se o prazo vencer com saldo semanal, o painel mostra quanto resta e mantém a prioridade. Se a janela de 5h estiver esgotada, a conta aguarda a renovação das 5h para voltar a disputar o próximo envio. A configuração de cada conversa e as permissões de envio continuam valendo. Para desistir da meta, remova ou substitua o prazo. A data de renovação exibida é sempre a real.

Antes de reunir 24 horas de intervalos úteis no [histórico de 14 dias](CONSUMO.md), a previsão usa até 48 horas de observações do ciclo atual, com intervalo mínimo de 15 minutos entre amostras. Após pelo menos 6 horas, três quedas e cinco pontos percentuais consumidos, divide as horas decorridas pela fração consumida. Por exemplo, 30 pontos em 6 horas sugerem 20 horas para 100%. Para consumo baixo ou esporádico, após 12 horas com média de duas amostras ou mais por hora, acrescenta seis horas fictícias no ritmo inicial para suavizar a previsão. O resultado fica entre 5 e 168 horas. Uma recarga ou mudança de ciclo reinicia a série curta.

Com 24 horas úteis, o cálculo combina as taxas de consumo semanal das últimas 24 horas (50%), de 1 a 3 dias (25%), de 3 a 7 dias (15%) e de 7 a 14 dias (10%). Usa o ponto médio de cada intervalo e redistribui os pesos entre faixas com ao menos duas horas observadas. Desconsidera intervalos maiores que seis horas, recargas, trocas de ciclo e períodos que começaram sem saldo. Suaviza faixas com menos de três quedas ou cinco pontos de consumo com seis horas no ritmo inicial. Essa projeção alimenta a prioridade, a previsão dos alertas e a ordem das alternativas na troca automática.

Se o tempo necessário ultrapassar o disponível, o painel sinaliza risco de sobrar saldo. A previsão inclui a espera conhecida pela renovação de 5h quando essa janela está zerada. O bônus do reset bancado só afeta a ordem. A projeção considera as pausas e todo o uso refletido no saldo, inclusive fora do Telegram. Mudanças de rotina e leituras esparsas podem reduzir a precisão.

Com [alertas ativos](COMANDOS.md#alertas-do-desktop), o monitor aproveita as consultas periódicas, normalmente a cada cinco minutos. Envia o aviso no privado do dono conforme a [preferência de cópia](COMANDOS.md#cópia-de-mensagens) e registra separadamente o risco antes do prazo e o vencimento com saldo. O primeiro aviso não silencia o segundo. Reiniciar o bot conserva os registros de entrega. A entrega depende do bot em execução e de uma leitura válida antes da renovação. O bot nunca cria tarefas para esgotar saldo.

## Dados consultados

- O bot consulta `account/rateLimits/read` do [Codex App Server](https://learn.chatgpt.com/docs/app-server) com `excludeResetCreditDetails=false` nos painéis e usa o grupo `codex`. As janelas são identificadas pela duração de 300 e 10.080 minutos. O saldo é 100 menos o percentual utilizado, limitado a 0–100%.
- O relógio do PC converte `resetsAt` para data e hora locais. O tempo restante arredonda para o próximo minuto. Um prazo vencido aguarda atualização do servidor.
- A contagem vem de `rateLimitResetCredits.availableCount`. A validade é o menor `expiresAt` futuro dos créditos com estado `available`. O painel indica quando há saldo sem prazo informado. Os identificadores dos créditos ficam fora das mensagens. Zero é um valor informado. Dados ausentes aparecem como indisponíveis. O Desktop não oferece resgate de reset.
- As consultas acontecem sob demanda e pelo monitor de alertas, com até quatro perfis simultâneos e prazo de 25 segundos por consulta. Uma sessão inválida não esconde o resultado das demais. O arquivo local assinado por registro em `%LOCALAPPDATA%\TeleCodeAI\usage\*.pace.sqlite` contém identificadores opacos, meta, horários, amostras dos saldos semanal e de 5h, controle do aviso e [estatísticas de consumo](CONSUMO.md). A janela é limpa nas próximas leituras. Não contém conversas, e-mails nem credenciais. A assinatura protege a integridade e não criptografa o arquivo.
- Sem perfil exclusivo, apenas o espaço já autorizado e identificado no servidor local pode fornecer os próprios limites. Outros espaços pedem cadastro. Quando todos estão conectados, a consulta dispensa o proxy de conversas.

**Sessão de limites** indica o login feito no navegador para este painel. **Servidor de conversas** indica que a leitura veio do proxy local. O horário no cabeçalho permite identificar uma consulta antiga. Se o aplicativo mostrar outro saldo, confira se o usuário e o espaço selecionados são os mesmos. Dois usuários podem acessar o mesmo espaço Business. O bot conserva a origem de cada leitura e não combina saldos.

## Acesso e armazenamento

O usuário pareado inicia o cadastro por um botão temporário no privado. O Windows solicita consentimento antes de abrir o navegador ou copiar o link no PC e novamente antes de publicar o vínculo. O assistente local `--usage-login` oferece a mesma [escolha de navegador ou cópia local](COMANDOS.md#adicionar-uma-conta-a-partir-do-telegram). O retorno OAuth é tratado pelo Codex no próprio computador. Não envie o endereço ao bot.

Cada login usa um `CODEX_HOME` exclusivo em `%LOCALAPPDATA%\TeleCodeAI\usage\profiles` e exige [armazenamento de credenciais pelo sistema operacional](https://learn.chatgpt.com/docs/auth) com `cli_auth_credentials_store="keyring"`. O bot recusa um perfil com `auth.json` ou `config.toml` na raiz e verifica se o servidor abriu a pasta esperada. A confirmação do cadastro exige reabrir a sessão em outro processo e validar a identidade e a cota.

A autorização de leitura é aplicada pelo código do bot. O login do Codex é uma sessão normal do usuário. Proteja o computador e o usuário do Windows. Os dados exibidos no chat passam pelo Telegram. Os relatórios seguem a [permissão de cópia](COMANDOS.md#cópia-de-mensagens).

O índice de limites contém identificadores opacos, e-mails mascarados e tipos. Uma assinatura HMAC liga o índice ao pareamento. A atualização usa um arquivo temporário e substituição atômica. O bot revalida o usuário, o espaço, a sessão e a conta dos limites antes de publicar. O cadastro não chama a seleção de conta do Desktop e não altera a fila das conversas. A autorização adicional em [Contas para conversas](CONVERSAS.md) inclui no índice assinado um identificador da pasta permitida. Reconectar o perfil exige autorizá-lo novamente.

`/desparear` e `--unpair` retiram o acesso do bot. Um novo pareamento exige cadastrar os espaços de novo. A revogação do pareamento não encerra as sessões locais nem apaga mensagens já recebidas. Em cancelamento após iniciar o login ou ao substituir um vínculo, o bot tenta desconectar somente o perfil de limites descartado. Uma falha de limpeza gera aviso local. Não execute logout no perfil principal para corrigir um problema do bot.

## Diagnóstico

| Sintoma | Verificação |
| --- | --- |
| O espaço não aparece | Abra `/contas` e adicione o espaço pretendido. Confira a máscara e o tipo no PC. |
| O bot mostra uma conta diferente da janela do Codex | Com entrada habilitada, `/contas` marca o perfil escolhido no Telegram. Em leitura indica o servidor local. Confira o espaço antes de confirmar qualquer envio. `/limites` funciona independentemente da seleção da janela. |
| O navegador não abre | Confira o Windows desbloqueado, o diálogo local, Edge ou Chrome e o App Server instalado pelo Codex. Use [configurar_uso.cmd](configurar_uso.cmd) para iniciar diretamente no PC. |
| O cadastro expirou ou há outro em andamento | Volte a `/contas`. Aguarde o término do cadastro em curso. Existe um intervalo mínimo de 30 segundos entre pedidos de abertura pelo Telegram. |
| Ocorreu falha de login, troca de perfil ou sessão expirada | Use `--usage-check` no PC. Se necessário, reconecte o espaço afetado. Não copie credenciais entre perfis. |
| O índice não passa na validação | Preserve os arquivos e confira o pareamento e as permissões no PC. Não desative a validação nem edite a assinatura. |
| Só uma janela ou a contagem está indisponível | O Codex pode omitir esse campo. Atualize posteriormente. Não trate a ausência como saldo zero. |

## Histórico de resets

No privado, abra **/renovacoes** para paginar as detecções por conta e escolher os avisos em **Configurar avisos** ou **Permissões → Alertas do Desktop → Avisos de resets**. Os alertas gerais precisam estar ativos. Os avisos de 5h e semanal começam ativos, respeitando escolhas já salvas. Cada renovação informa os dois saldos e a disponibilidade, mesmo com o outro limite esgotado. Renovações simultâneas geram duas mensagens. Se nenhum aviso específico for enviado, a recuperação da conta ainda pode gerar o aviso geral.

No Telegram em **/consumo** e no Windows em **Consumo**, escolha **Resets · 90 dias** ou **Evolução do saldo** e filtre pela conta. Os gráficos diários de tokens por modelo e esforço marcam em laranja apenas aumentos do saldo semanal classificados como recarga antecipada ou reset bancado provável, com até 30 minutos entre leituras. Renovações normais, aumentos só na janela de 5h e mudanças de origem indeterminada continuam no histórico, sem ponto laranja. A regra vale também ao gerar novamente gráficos antigos. As cotas podem incluir outros projetos. O PNG pode ser exportado.

A partir da primeira leitura completa de cada conta, o monitor compara saldo, vencimentos e número de créditos. As leituras vêm das consultas normais, geralmente a cada cinco minutos com os alertas ativos. O horário indica detecção. Não há resgate de créditos, reprodução de conversas ou investigação retroativa. O armazenamento local assinado mantém os eventos por até 90 dias e as amostras de saldo por 14 dias, com descarte ao acessar a conta.

Uma subida até um minuto antes do vencimento ou depois dele é compatível com renovação normal. Uma recarga antecipada junto com a queda de um crédito ainda válido sugere reset bancado. A queda sem recarga no vencimento sugere expiração. Intervalos superiores a 30 minutos tornam a origem da recarga indeterminada. Duas mudanças entre leituras podem se compensar. Uma detecção pode incluir vários tipos. Avisos recentes são reservados antes do envio para evitar repetição após reinício. Uma falha de entrega pode deixar o evento visível apenas no histórico.

O consumo observado soma quedas semanais em intervalos válidos. O aproveitamento estimado divide esse consumo pelo consumo mais o último saldo observado. Uma recarga de 90 pontos após consumir 90 e um novo consumo de 60 resultam em 150 pontos consumidos de 190 observados. As previsões excluem os saltos positivos. A meta e a prioridade consideram o saldo atualizado, o prazo e os créditos restantes. Uma conta sem saldo em qualquer janela continua inelegível.
