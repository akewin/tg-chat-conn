# Telecode AI

## 1.37.1 · Consulta de limites

- O aviso distingue falhas de comunicação, sessões expiradas e problemas de acesso à conta.
- Quando a consulta volta a funcionar, o Telegram mostra os saldos de 5h e semanal, mesmo que a conta continue esgotada.

## 1.37.0 · Aprovações e execuções demoradas

- Revise em até 5 minutos. Se um comando expirar, solicite uma nova revisão no Telegram sem repetir o prompt.
- Acompanhe a execução na mesma mensagem. Builds têm até 15 minutos e testes até 30 minutos.
- Veja códigos de erro e causas reconhecidas sem expor os logs. No Windows, habilite por projeto os testes .NET com PostgreSQL descartável.

## 1.36.0 · Eficiência por pedido

- Confira medições, ações de ferramentas e origem do modelo no painel de consumo. Os gráficos de tokens separam os ciclos automáticos.
- O bot preserva o modelo e esforço informados pela conversa, respeita escolhas explícitas e aproveita os resumos públicos já disponíveis.
- A ferramenta permite leituras menores e várias substituições no mesmo arquivo com uma revisão completa.

## 1.35.0 · Desenvolvimento remoto

- Ative por projeto no Windows para aprovar verificações, builds e commits pelo Telegram. O nível Restrito mantém a confirmação de comandos no PC.
- Consulte /top3 no privado ou veja as recomendações nos alertas de esgotamento.
- A ferramenta de projeto descreve as operações disponíveis sem impor como continuar após uma recusa.

## 1.34.2 · Aprovações no Desktop

- O bot confirma a espera antes de avisar e atualiza a mensagem original ao detectar o encerramento do pedido.

## 1.34.1 · Tempo até a renovação

- Quando a semana esgota, veja quanto falta para a renovação semanal e, se houver, para um possível reset global anterior. O cálculo usa a hora do anúncio, sem descontar a margem de consumo.
- Os alertas mostram o tempo até a renovação das 5h quando ainda há saldo semanal.

## 1.34.0 · Reserva semanal inteligente

- Após uma recarga semanal observada, o agendador volta a verificar as contas elegíveis sem aguardar o vencimento anterior. Tentativas pendentes continuam protegidas.
- Proteja até 15% da semana para a última janela de 5h. Ative em Opções de contas no privado ou em Contas no Windows.
- Escolha um padrão e exceções por conta. O Telecode reduz a reserva se faltar tempo útil e considera os prazos antecipados e o ritmo das contas.
- Receba avisos de bloqueio e liberação. Libere manualmente até a próxima renovação semanal, sem mudar a regra dos ciclos seguintes.

## 1.33.3 · Prazo individual após o reset

- A conta mantém a data fixa futura mesmo ao zerar o saldo ou mudar de ciclo.
- Se a previsão geral antecipar a meta, o prazo individual volta a valer quando a recarga antecipada for identificada na conta ou quando a previsão expirar.

## 1.33.2 · Histórico de conversas ramificadas

- Ao abrir um alerta com uma conta autorizada no perfil isolado, o bot pode recuperar as origens arquivadas da conversa e repetir a leitura uma vez.
- O leitor verifica os arquivos compactados e os pontos de corte da ramificação. A recuperação não repete envios nem aprova ações.

## 1.33.1 · Horário do Pacífico no reset geral

- Cole o anúncio no Telegram privado ou no Windows. O editor entende expressões como “tomorrow by 4pm PST” e “amanhã às 16h PT”.
- Confira a origem, o horário UTC e a conversão para o PC antes de aplicar a meta. Em horários ambíguos de PT, informe PST, PDT ou UTC.

## 1.33.0 · Prazo geral para reset previsto

- Defina uma meta temporária para todas as contas pelo Telegram ou pelo Windows. Antecipe o consumo em 30, 60 ou 120 minutos se desejar.
- Cole no editor do Telegram um alerta com horário UTC e confira a data local antes de aplicar.
- As metas individuais continuam salvas. A previsão expira sem alterar saldos, resgatar créditos ou gerar tarefas.

## 1.32.0 · Sincronização de tópicos

- O bot fecha tópicos de conversas arquivadas e reabre os que ele mesmo fechou quando a conversa volta ao Desktop.
- Títulos personalizados no Telegram são preservados. Sessões ausentes exigem revisão no privado antes de fechar ou excluir um tópico.

## 1.31.0 · Conversas não vinculadas

- Confira no privado quais conversas ainda estão sem tópico e os motivos conhecidos.
- Crie tópicos de conversas em uso no PC com envio bloqueado até validar o histórico original.

## 1.30.4 · Verificação antes do envio

- Se o Windows falhar temporariamente ao consultar os processos ou ler o Codex, o bot repete a verificação uma vez, sem reenviar a mensagem.
- O aviso distingue arquivo ausente, bloqueio de leitura, acesso negado e mudança do executável. Uma conversa livre ainda exige validação no momento da confirmação.

## 1.30.1 · Conversas vinculadas

- O acompanhamento pode liberar uma conversa enquanto o PC trabalha em outra quando o vínculo usa um segmento anterior já protegido contra escrita.
- Se o índice mudar e a origem deixar de ser confirmada, o envio continua bloqueado. Nenhum pedido é reenviado.

## 1.30.0 · Revisão de edições no tópico

- Aprove edições no tópico de origem ou mantenha as revisões no privado em Permissões. Verificações e commits continuam no PC.
- Revise edições de até 16.000 caracteres em partes. A última aprovação autoriza uma única gravação.
- O recibo e a auditoria distinguem recusas de edição e falhas de comunicação com o Codex.

## 1.29.0 · Entrega e desempenho

- O bot busca respostas pendentes no histórico original após falhas ou reinícios, sem reenviar o pedido ao Codex.
- A resposta chega antes da comparação de cota e da atualização do fixado. Consulte /status se o Telegram não confirmar a entrega.
- Veja tempos de preparação, execução e entrega em /desempenho no privado ou na guia Consumo do Windows.

## 1.28.1 · Prazos vencidos com saldo

- Uma conta com prazo vencido e saldo semanal ganha prioridade assim que as 5h permitem o uso.
- O aviso de vencimento chega mesmo após um alerta de risco. Consulte o saldo restante em /limites.
- Se uma versão anterior apagou o prazo, informe novamente a última data fixa registrada no ciclo atual para recuperá-la.

## 1.28.0 · CLI gerenciada

- O modo Conversa prefere a CLI compatível para enviar pelo perfil isolado, com a conta escolhida e o histórico original.
- Cada envio encerra sua própria sessão ao terminar. Se outro cliente mantiver a trava, use /acompanhar.
- Análise e Desenvolvimento continuam com as permissões e aprovações do projeto. Se houver dúvida sobre um envio, confira /status antes de repetir.

## 1.27.1 · Conexão com o Codex

- O bot repete a busca pelo servidor antes de abrir uma conexão no Windows. Nenhum pedido é reenviado.
- Se o caminho principal estiver indisponível, o bot confere a versão e o SHA-256 da alternativa selecionada pelo Codex.
- Avisos distintos indicam instalação ausente, indisponibilidade ou versão alternativa não validada.

## 1.27.0 · Históricos vinculados

- Retome conversas que usam segmentos compactados anteriores quando a cadeia original puder ser comprovada.
- Consulte /status para identificar origens ocupadas. Ao tentar liberar o envio, o bot acompanha o bloqueio e avisa quando a validação terminar.
- Veja o progresso da leitura no fixado. Nenhuma mensagem é reenviada.

## 1.26.1 · Envio pelo Telegram

- Compatibilidade verificada com o executável oficial do daemon Codex 0.179.0 para Windows x64.
- Consulte /status para distinguir a preparação, o envio e a resposta do Codex.
- Se a preparação falhar antes do envio, revise o diagnóstico e o rascunho. O bot exige uma nova confirmação.

## 1.26.0 · Conversas independentes

- Consulte e use outros tópicos mesmo com um recibo pendente em outra conversa. O bot mantém uma execução por vez.
- Após uma interrupção confirmada, o bot verifica o histórico e a fila antes de encerrar o recibo. Use /status para revisar e confirmar a continuação na sessão original.
- Botões antigos de recibo renovam a consulta. Avisos identificam o tópico e a conta. Falhas de verificação dos processos do Windows têm diagnóstico específico.

## 1.25.0 · Ciclos automáticos de 5h

- Configure os ciclos em /ciclos no privado ou em Contas e tópicos → Ciclos de 5h no Windows. A automação começa desativada.
- Autorize cada conta e escolha os dias e horários. O bot verifica a janela antes de enviar OK em uma sessão temporária com GPT-6 Luna em esforço baixo. A solicitação consome cota.
- Consulte as tentativas e os tokens medidos por 90 dias. Falhas e resumos diários usam os alertas privados.

## 1.24.1 · Retomada de tarefas interrompidas

- Use /status no tópico para verificar um recibo pendente e encerrar apenas o registro local após confirmar a interrupção.
- Escolha Revisar pedido para conferir o histórico ou Continuar tarefa para preparar um novo turno na conversa original. O envio exige confirmação.
- Nos novos incidentes, o painel indica a etapa em que o acompanhamento falhou quando essa informação está disponível.

## 1.24.0 · Diagnóstico e aviso de disponibilidade

- Confira em /status o aplicativo associado à trava, os sinais de atividade e os vínculos com worktrees.
- Se o PC bloquear o pedido, o bot acompanha a conversa e avisa após revalidar o envio. Use /cancelar_aviso para parar.
- O rascunho fica em memória por até dez minutos. Revise e confirme para enviar. Nenhuma tarefa é interrompida.

## 1.23.0 · Conversa contínua no Telegram

- Digite a próxima mensagem no privado sem precisar de /atualizar, inclusive após uma troca automática de conta.
- Revise o rascunho se a conversa ficar ocupada ou mudar antes da confirmação. Cada envio continua exigindo sua autorização.
- Confira a conta usada, a troca automática, a espera total, a entrada sem cache e o percentual em cache no recibo do pedido.

## 1.22.0 · Integração ao perfil do Desktop

- Use /modo no tópico para escolher o perfil local do Desktop ou voltar ao executor isolado, que continua sendo o padrão.
- A integração exige conta fixa, mesmo usuário e espaço, sessão validada e permissão para o projeto. Não altera o login do Desktop.
- A conversa precisa estar livre. Use /acompanhar para receber um aviso quando a trava cair e o histórico for confirmado.

## 1.21.2 · Verificação de conversas derivadas

- A leitura pode prosseguir quando o PC usa outro segmento da conversa de origem e o índice confirma a ligação direta com o arquivo compactado.
- O arquivo ativo da origem continua livre para o PC. A conversa do tópico precisa estar livre e verificada antes do envio.

## 1.21.1 · Histórico de conversas longas

- O bot reconhece segmentos compactados da própria conversa e distingue arquivos antigos de ciclos reais.
- O envio continua bloqueado enquanto o PC mantém a trava de escrita. Use /acompanhar para receber um aviso no tópico.
- A liberação informa quando falta uma origem ou outra conversa está ocupada.

## 1.21.0 · Conta por tópico

- Use /conta no tópico para fixar uma conta, trocar ao esgotar ou priorizar a cada pedido.
- Conversas recuperadas usam o perfil autorizado do tópico. O Desktop mantém a conta ativa.
- O histórico pode passar por nova verificação antes da primeira liberação.

## 1.20.0 · Aviso de conversa disponível

- Toque em 🔔 Avisar quando livre ou use /acompanhar no privado ou no tópico. O acompanhamento continua após reiniciar o aplicativo.
- Quando o PC liberar a conversa, o bot verifica o histórico original, atualiza o fixado e avisa no Telegram. Nenhum pedido é reenviado.
- Use /cancelar_aviso para parar de acompanhar a conversa.

## 1.19.1 · Liberação de conversas

- Use /liberar no privado ou no tópico para conferir a sessão antes de arquivar.
- Se o PC mantiver a trava, aguarde as instruções, arquive a conversa ociosa no Desktop e confirme a restauração no Telegram em até 3 minutos.
- O bot confere a conta e o histórico original antes de liberar o envio.

## 1.19.0 · Consumo por conta e turno

- Em Consumo, abra Contas ou Prompts para distinguir contas confirmadas, estimadas e desconhecidas.
- No privado, use /consumo para ativar a atribuição sem títulos e reprocessar até 14 dias de dados locais.
- Acompanhe a verificação do histórico em /status no tópico e use os novos submenus para gerenciar vínculos.

## 1.18.0 · Acompanhamento em tempo real

- Acompanhe os pedidos do Telegram na própria mensagem de envio, no privado ou no tópico.
- Veja a atividade atual, as etapas recentes, o tempo decorrido e os tokens confirmados pelo Codex.
- Expanda o resumo em itálico quando o modelo disponibilizar uma seção pública do raciocínio.
- Em Permissões, oculte os resumos ou desligue o acompanhamento. A proteção reforçada oculta os resumos.

## 1.17.0 · Conversas exclusivas por conta

- Em /conversas ou /contas, crie ou abra uma conversa exclusiva por conta e projeto.
- Em /topicos, escolha uma conta ou todas as restantes. O bot reutiliza a conversa original e evita tópicos duplicados.
- No Windows, use Conversa exclusiva em Contas ou Criar ou vincular tópico exclusivo na guia Tópicos.
- Alterar o apelido renomeia a conversa e seus tópicos. A conta permanece fixa mesmo quando o saldo acaba.

## 1.16.0 · Prioridade por conversa

- Escolha as contas por ordem de prioridade no Telegram e no Windows.
- Ative ⚡ Sempre usar a mais prioritária na conversa privada ou pelo /conta de um tópico.
- A conta pode mudar após uma resposta, mesmo com saldo restante. Se o destino mudar durante a revisão, confirme de novo antes do envio.
- Consultas de prioridade feitas no mesmo segundo preservam a ordem das leituras para evitar avisos repetidos de renovação.
- Mantenha a conta fixa nos outros tópicos e preserve a regra de troca por esgotamento do projeto no privado.

## 1.15.0 · Execução por projeto

- Em Segurança no Windows, escolha Conversa, Análise ou Desenvolvimento para a pasta configurada.
- Revise cada edição no privado. Testes, builds e commits disponíveis exigem confirmação no computador.
- Consulte o modo em /seguranca e confira os registros locais de operações e recusas.
- Tópicos aparecem pelo nome e as renovações de 5h e semanal têm alertas separados.

## 1.14.0 · Central de Segurança

- Em Segurança no Windows, pause o Telegram por 15 minutos, uma hora ou até liberar no PC. O pareamento é preservado.
- Escolha Padrão, Protegido ou Restrito. Consulte o nível no privado com /seguranca. A sessão restrita exige liberação local por 15 minutos.
- Consulte acessos e recusas sem conteúdo das mensagens. Confira a migração e remova a chave antiga do arquivo .env.

## 1.13.0 · Resets e evolução do saldo

- Abra /renovacoes no privado para consultar até 90 dias de eventos por conta e ajustar os avisos por tipo.
- Veja as recargas nos gráficos de tokens e compare os saldos de 5h e semanal no Windows e no Telegram.
- Metas, previsões e prioridade usam o novo saldo. O uso de créditos é uma estimativa e o bot não resgata créditos.

## 1.12.4 · Liberação assistida de conversas

- Em tópicos recuperados, use /status para distinguir tarefa ativa, atividade desconhecida e trava de escrita no PC.
- Toque em Liberar envio para acompanhar a trava por até dois minutos. Ao liberar, o bot confere a sessão original novamente. Cada envio ainda exige confirmação.

## 1.12.3 · Contas e painéis mais fáceis de ler

- Veja a conta de envio, o resumo dos saldos e a próxima conta da troca automática no topo de /contas.
- Confira cada conta em um bloco separado. A renovação aparece abaixo do saldo de cada limite.
- Os painéis, alertas e históricos ganharam mais espaço entre seções. As tabelas usam linhas mais altas e o fixado mantém um único botão.

## 1.12.2 · Limites e respostas com Rich Text

- Consulte /limites para ver os limites e expandir as metas e a previsão de consumo.
- Leia tabelas, títulos, citações e listas nas respostas do Codex.

## 1.12.1 · Continuar conversas recuperadas

- Use /atualizar e toque em Liberar envio no tópico verificado. O bot confere o perfil do Desktop e a sessão autorizada, preserva o ID original e pede confirmação para cada envio.
- Em /topicos no privado, escolha se deseja permitir cópia e encaminhamento das novas mensagens de cada grupo. A proteção vem ativada.
- Os avisos diferenciam conversa em uso, conta divergente e histórico alterado.

## 1.12.0 · Recuperação automática de históricos

- Acompanhe os turnos conferidos em /topicos. Pause ou retome a leitura em segundo plano por grupo.
- Abra /historico no tópico para consultar o histórico verificado pelo Desktop, sem criar outra conversa ou gerar resumos.
- O envio continua protegido até a conta do tópico confirmar a retomada da sessão original.

## 1.11.1 · Tópicos com histórico pendente

- Crie tópicos bloqueados para conversas pendentes em Gerenciar importação ou no Windows.
- Use Recuperar histórico no fixado ou no Windows para conferir a conversa original. O envio e a troca de conta ficam bloqueados até a verificação terminar com sucesso.
- A recuperação não envia prompts, não recria conversas e não reproduz mensagens antigas no grupo.

## 1.11.0 · Modelo e consumo por prompt

- Escolha modelo e esforço em /modelo ou na guia Modelo do Windows. Fixe na conversa ou use uma vez.
- Acompanhe tokens no Telegram e em Consumo no Windows. Veja entrada, cache, saída e raciocínio.
- O fixado mostra a seleção, os tokens observados em 24h e a variação semanal estimada da conta durante os envios.
- Veja o cadeado ao lado do saldo no fixado. O botão oferece liberação no privado ou acompanhamento no tópico quando o turno terminou.
- Acompanhe a importação de tópicos na mesma mensagem. Em Gerenciar importação, atualize o progresso e veja as pendências separadamente.
- Em Prompts, compare os maiores consumos e a média por modelo e esforço.

## 1.10.1 · Importação com pendências

- O lote continua quando o Codex não encontra o histórico original. Confira o relatório e tente de novo só as pendências.
- Falhas de segurança, autenticação e criação de tópicos pausam o lote com a etapa indicada.
- Contas reaproveita os limites por 5 segundos no Telegram. A identidade continua sendo verificada.
- As novidades agora aparecem no menu do Telegram e em Atualizações no Windows.

## 1.10.0 · Metas de consumo

- Compare o ritmo real com a meta por hora e por dia. Veja a previsão de sobra e receba alertas.
- O gráfico Metas compara os dias. A opção Cobertura permite incluir totais anônimos do projeto.

## 1.9.0 · Capacidade geral

- Veja saldo livre, bloqueado e consumido nas janelas de 5h e semanal, com previsões e alerta geral.

## 1.8.0 · Grupos e conversas

- Escolha a conta padrão do grupo, importe conversas existentes e sincronize tópicos nos dois sentidos.

## 1.7.2 · Painel de tópicos

- Identifique as conversas pelo título e receba orientações quando faltarem permissões na migração.

## 1.7.1 · Comandos no grupo

- Acesse sugestões de comandos exclusivas do proprietário.

## 1.7.0 · Migração de grupos

- Converta vínculos entre grupos com e sem tópicos com confirmação.

## 1.6.1 · Gestão de contas

- Arquive, restaure ou remova contas no Windows e no Telegram.

## 1.6.0 · Busca e vínculo

- Pesquise conversas e vincule várias em lote.

## 1.5.0 · Histórico

- Consulte 14 dias de consumo e exporte gráficos por modelo, esforço e conversa.
