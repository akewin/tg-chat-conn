# Telecode AI para Windows

> Um bot exclusivo por pessoa, instalado no perfil do Windows. A interface inclui configuração, bandeja, diagnóstico, inicialização opcional com o Windows e atualização assinada. O aplicativo usa o [modo Desktop](README.md#continuar-uma-conversa-no-desktop) com um projeto de administração por vez e grupos independentes por projeto.

## Instalar e conectar

1. Use Windows 10 ou 11 x64 com .NET Framework 4.8 e o Codex Desktop conectado. Instale `TelecodeAI-Setup.exe` de uma fonte que você conhece e confira o SHA-256 recebido por um canal confiável. O pacote inclui Python e as bibliotecas do bot. O instalador atual não tem assinatura Authenticode. A assinatura das atualizações tem outra finalidade.
2. Abra **Telecode AI** no menu Iniciar. No [BotFather](https://t.me/BotFather), use `/newbot` e crie um bot só seu. Cole o token no campo protegido e clique em **Verificar bot**. O assistente rejeita bots com webhook. Não compartilhe o token e não mantenha outra instalação usando esse mesmo bot.
3. Clique em **Abrir Telegram e vincular**. Toque em **Iniciar** na conversa privada aberta pelo link temporário. Em até dois minutos o aplicativo deve identificar o pedido. Confirme no PC apenas se o ID do Telegram, a conta e o espaço do Codex estiverem corretos. Cancele se houver dúvida. O link sozinho não autoriza acesso.
4. Selecione a pasta local do projeto. O padrão é somente leitura. Para conversar pelo Telegram, marque **Permitir envios confirmados e tópicos privados**. Escolha se deseja iniciar com o Windows, manter as atualizações automáticas e configurar os hooks opcionais. Clique em **Salvar e iniciar**.
5. Abra o Telegram pelo painel. Use `/contas` para adicionar logins, definir apelidos e autorizar o envio por projeto no PC. Use `/conversas` para abrir a conversa original. Consulte os [comandos e permissões](COMANDOS.md), o [cadastro de contas](LIMITES.md) e o [guia de tópicos privados](TOPICOS.md). A disponibilidade de envio também depende de versões do Codex validadas para as travas.

## Usar a bandeja

Use os botões laterais para alternar entre **Meu bot**, **Contas e tópicos** e **Atualizações**. Em **Atualizações**, salve a preferência automática ou busque uma versão manualmente.

### Consumo no Windows

Em **Consumo**, escolha o gráfico, a conta e o período. Clique em **Gerar gráfico** e depois em **Salvar PNG**. Confira [como interpretar e exportar os gráficos](CONSUMO.md).

### Administrar contas, limites e tópicos no Windows

- Em **Contas → Reserva semanal**, informe o percentual, clique em **Salvar padrão** e confirme **Ativar reserva**. Para ajustar somente a conta selecionada, use **Aplicar % à conta**, **Usar padrão** ou **Liberar neste ciclo**. O valor 0 exclui a conta da proteção. Atualize os limites para conferir o saldo livre e a previsão de liberação. O ícone na bandeja informa mudanças quando os alertas estão ativos. Veja [Reserva semanal inteligente](LIMITES.md#reserva-semanal-inteligente).

Em **Contas e tópicos**, use as três abas sem precisar enviar comandos ao bot. O painel atua no projeto e no proprietário pareados. As consultas mantêm a conexão. Para gravar alterações o aplicativo pede uma parada segura, aguarda a fila ficar livre e volta a conectar se estava em execução. Se a parada for recusada, aguarde a tarefa terminar e tente novamente. Durante o cadastro o bot pode ficar pausado até a conclusão do login ou o tempo limite de dez minutos.

- **Reset geral · todas as contas** na aba Contas aceita uma data futura local, um horário com `UTC`, `PST`, `PDT` ou `PT` e avisos como `amanhã às 16h PT`. Escolha a margem, clique em **Revisar horário**, confira a conversão para a hora do PC e confirme **Aplicar a todas**. O botão **Remover** cancela só a previsão. A meta vale em todos os projetos. Confira as [regras do prazo geral](LIMITES.md#prazo-geral-para-reset-previsto).
- **Contas** permite conectar um espaço no navegador do PC ou copiar o link temporário, definir ou limpar o apelido, autorizar ou revogar envios e ativar a troca automática. O cadastro concede apenas consulta de limites. Reconectar o mesmo espaço substitui a sessão e exige nova autorização para enviar. Na lista de contas, use **Arquivar**, **Restaurar** ou **Remover**. Veja as [regras de arquivamento e remoção](COMANDOS.md#arquivar-restaurar-ou-remover-contas). A sessão do Desktop não é encerrada.
- **Usar no privado** requer retomada automática e permissão de envio. A seleção só muda se a mesma conversa e árvore de histórico puderem ser validadas na conta escolhida. Não envia mensagens. As contas dos tópicos são independentes.
- Em **Contas**, selecione a conta e escolha **Data fixa** (DD/MM/AAAA HH:MM no horário local), **Antecipar sempre** (1 a 167 horas) ou **Renovação real** para remover a meta. Clique em **Salvar prazo**. Se o prazo vencer com saldo, confira o restante da semana em **Limites**. Para recuperar uma data descartada por uma versão anterior, repita a última data fixa registrada nesse ciclo e salve. O mesmo [prazo de consumo](COMANDOS.md#prazo-de-consumo) pode ser administrado exclusivamente no Telegram.
- **Limites** apresenta a [capacidade geral e os alertas](LIMITES.md#capacidade-geral). Para consultar o histórico, abra **Consumo → Capacidade**. Logo abaixo dos saldos de cada conta, **Ritmo semanal** compara o consumo à meta até o prazo personalizado ou a renovação. O centro marca 1×. À esquerda, 0,75× · +20h indica que seriam necessárias mais 20h. À direita, 1,5× · −20h indica que o saldo pode acabar 20h antes. Consulte [como funciona a projeção](LIMITES.md#prazo-e-ritmo-por-conta). A tela consulta os perfis cadastrados ao abrir a aba e permite atualizar após um minuto. A leitura usa a mesma rotina de `/limites`, incluindo janelas de 5h e semanal, renovação, barras e resets bancados. Se a sessão expirar, reconecte a conta. A consulta não consome resets.
- **Tópicos** mostra os grupos do projeto selecionado. Escolha um grupo ou **Vincular outro grupo** e informe o ID negativo. O grupo precisa ser privado, apenas com você como proprietário e o bot como administrador com permissão de fixar e, se for um fórum, gerenciar tópicos. Confira o projeto e o destino na confirmação. Grupos comuns recebem uma conversa por vez. Em fóruns, pesquise pelo título e marque até cinco conversas por lote ou vincule um número existente. Escolha os modos **Codex → Telegram** e **Telegram → Codex** e clique em **Aplicar ao grupo** para salvar a conta padrão e os modos. Use **Importar conversas existentes** para incluir as sessões pendentes. Confirme a prévia e mantenha o bot ativo. Atualize o painel para acompanhar, pausar, retomar ou cancelar. Para trocar de conta, escolha o destino, a conta autorizada e **Usar conta escolhida**. Desvincular mantém mensagens e fixados. Se a criação falhar parcialmente, confira o grupo antes de repetir. Veja [Grupos privados por projeto](TOPICOS.md).

Fechar a janela mantém o processo ativo. Dê dois cliques no ícone ou abra o menu de contexto para mostrar o painel, parar ou iniciar o bot, buscar atualização ou sair. **Configurar** interrompe a conexão antes de editar o projeto. O aplicativo posterga uma parada se houver recibo, operação ou cadastro pendente. Confira `/status` e aguarde antes de repetir. Reiniciar o Windows, matar o processo ou desligar o computador pode interromper uma tarefa.

**Diagnóstico** mostra o estado do processo, a pasta selecionada e a presença do servidor do Codex e do diretório de extensões do VS Code. Ele não comprova o funcionamento de cada cliente. Se o vínculo falhar, verifique a sessão do Codex e o canal local com `codex app-server daemon version`. Se o bot tiver sido revogado por `/desparear`, pare e inicie o bot para refazer o vínculo.

Os [alertas do Desktop](COMANDOS.md#alertas-do-desktop) já vêm ativos. Os hooks complementares são opcionais. A instalação solicita confirmação e preserva configurações de hooks preexistentes. Se já existir outra definição em `~/.codex/hooks.json`, o assistente não a substitui. Revise o comando no Codex antes de confiar. Para remover os hooks do aplicativo, desmarque a opção antes de excluir a pasta do projeto. O aplicativo só remove uma configuração que corresponde integralmente à que ele gerou.

### Ciclos automáticos

Em **Contas e tópicos → Ciclos de 5h**, escolha **Usar inclusão manual** ou **Usar inclusão automática**. A troca mantém as contas selecionadas e o estado da agenda. No modo manual, use **Incluir na agenda** para cada nova conta. No automático, novas contas com envio autorizado entram sozinhas. Agendas novas começam pausadas e exigem **Ativar ciclos**. Em **Dias**, use 1 para domingo até 7 para sábado. Por exemplo, 23456 seleciona segunda a sexta e 17 seleciona o fim de semana. O botão **Atualizar** consulta os registros locais. A guia também permite retirar uma conta, pausar a agenda ou consultar os tokens medidos. As alterações pelo Windows usam a parada segura do bot. O [painel privado do Telegram](LIMITES.md#ciclos-automáticos-de-5h) compartilha a agenda e aceita alterações enquanto o bot está em execução.

## Desempenho dos envios

Em **Consumo → Desempenho dos envios → Consultar desempenho**, confira o resultado das últimas 24 horas e os tempos por etapa, também disponíveis em `/desempenho` no privado. A consulta usa o diário local, sem enviar um prompt nem consultar cotas. Confira [como interpretar as medições e a recuperação](CONVERSAS.md#entrega-e-recuperação).

## Conversas exclusivas por conta

Em **Contas e tópicos → Contas**, selecione uma conta autorizada e clique em **Conversa exclusiva**. A confirmação seleciona a conversa no privado. Para ler, use **/atualizar** no Telegram. Em **Tópicos**, confira o grupo com tópicos e a conta de envio antes de clicar em **Criar ou vincular tópico exclusivo**. Para criar em lote, use o [menu privado do Telegram](TOPICOS.md#tópicos-exclusivos-por-conta).

A seleção manual de outra conta e a prioridade automática ficam indisponíveis para esses vínculos. O botão **Salvar apelido** agenda a atualização do título no Codex e nos tópicos. O bot processa a alteração quando reconecta e o projeto está acessível. A exclusividade permanece registrada nas preferências assinadas do pareamento, mesmo ao desligar a retomada.

## Central de Segurança

Abra **Segurança** no Windows para controlar o bot instalado, inclusive grupos e tópicos. No privado, **/seguranca** mostra o nível ativo. Somente o PC permite mudar o nível e liberar sessões.

| Nível | Comportamento |
| --- | --- |
| Padrão | Nível inicial, inclusive na atualização. Mantém as preferências privadas e de cada grupo. |
| Protegido | Solicita proteção contra cópia e encaminhamento nas novas mensagens, omite prévias de respostas nos alertas e recusa mensagens privadas encaminhadas ou enviadas por outros bots. |
| Restrito | Inclui as proteções anteriores. Clique em **Liberar por 15 min** no PC. Encerrar o aplicativo cancela essa autorização. |

Selecione o nível, clique em **Aplicar nível** e confirme. As preferências voltam a valer no Padrão. Mensagens existentes e fixados antigos conservam a proteção original. A opção de cópia não impede fotografias nem torna a conversa um chat secreto. Consulte a [explicação do Telegram sobre chats na nuvem](https://telegram.org/faq#q-how-do-you-encrypt-data).

**Pausar 15 min** e **Pausar 1 hora** suspendem o bot e seus alertas com retomada automática no Padrão e no Protegido. **Bloquear até liberar** aguarda a liberação no PC. O bloqueio é salvo no perfil do Windows e preserva contas, pareamento e conversas. Se o bot estiver ocupado, a pausa ou troca será recusada. Aguarde a conclusão e tente novamente.

Ao abrir uma sessão restrita, retomar após bloqueio ou trocar de nível, o bot descarta as atualizações pendentes do Telegram, inclusive cliques e comandos. Confira os vínculos se fez mudanças no grupo durante a pausa. Ao expirar a sessão restrita, o bot bloqueia novos pedidos e publicações e tenta parar quando estiver livre. Pedidos já transmitidos podem ser concluídos. Confira **/status** após liberar novamente. Para revogar o pareamento, desvincule no PC ou envie **/desparear** no privado enquanto o bot estiver ativo.

### Execução pelo Telegram

1. Em **Meu bot → Configurar**, escolha a pasta exata do projeto e habilite o envio. Em **Contas**, autorize a conta para essa pasta. Use primeiro uma pasta descartável sem credenciais.
2. Em **Segurança → Execução pelo Telegram**, confira a pasta, escolha um modo e clique em **Aplicar ao projeto**. A mudança exige o bot livre. O aplicativo descarta atualizações recebidas durante a parada e volta a iniciar o bot se já estava ativo.
3. No privado, consulte **/seguranca** e confira o [fluxo de revisão](COMANDOS.md#desenvolver-pelo-telegram). Para revogar o acesso aos arquivos, volte a **Conversa**. Para suspender o bot, use o bloqueio na Central de Segurança.

| Modo | Operações do Telecode |
| --- | --- |
| 💬 Conversa | Padrão. Continua a sessão original por texto, sem a ferramenta de projeto. Também é o modo do script. |
| 🔎 Análise | Lista, pesquisa e lê arquivos de código e documentação em UTF-8. |
| 🛠 Desenvolvimento | Inclui Análise. Cria arquivos em pastas existentes ou substitui um trecho único por aprovação única no tópico autorizado ou no privado. Pode solicitar verificações e commits no Windows. |
| 📲 Desenvolvimento remoto | Inclui Desenvolvimento e permite aprovar cada comando listado pelo Telegram. O nível Restrito mantém os comandos no PC. |

**Ativação local por projeto.** Escolha Desenvolvimento remoto somente para pastas confiáveis. Quem controlar seu Telegram poderá autorizar execução com seus direitos, mesmo com a tela bloqueada. O PC precisa estar acordado, conectado e com o bot aberto. O nível Padrão usa o tópico autorizado ou o privado conforme a preferência em Permissões. O Protegido usa o privado. Para retirar a autorização remota, volte a Desenvolvimento ou Conversa no Windows.

**Revisão de comandos.** A aprovação vale uma vez por até 5 minutos e fica vinculada ao pedido, conta, conversa, turno, destino e mensagem. O bot verifica o executável e monitora alterações na árvore do projeto durante a revisão. Alterações detectadas, inclusive de outros processos, podem invalidar o pedido. Confira o estado em /status antes de solicitar outra revisão. O monitor não isola scripts, dependências externas, destinos de links nem arquivos alterados depois da última verificação. A auditoria registra o tipo de autorização e o resultado sem guardar o comando.

O modo é vinculado ao pareamento e à identidade da pasta. Vale para todas as contas já autorizadas nela, inclusive em tópicos e após troca automática. Não amplia permissões de conta ou acesso a outras conversas. As verificações do grupo e da sessão restrita continuam valendo. Uma troca de pasta, conta, turno ou conteúdo durante a revisão pode invalidar o pedido.

**Privacidade.** O código lido pode chegar ao provedor da conta escolhida e ao histórico da sessão. Trechos podem aparecer no Telegram. Toda revisão tem proteção de cópia. No nível Padrão, o código da revisão pode aparecer no tópico de origem do grupo privado autorizado. Escolha **Só privado** em Permissões para evitar isso. Nos níveis Protegido e Restrito, a revisão sempre ocorre no privado. Alterar o destino durante a revisão invalida a autorização. Se o grupo deixar de ser seguro, a edição é bloqueada. O filtro de nomes e credenciais é parcial. Use apenas projetos confiáveis, sem segredos em código ou documentação. Arquivos ocultos, links, caminhos fora da pasta e formatos fora da lista permitida ficam de fora. Limites por operação incluem arquivos de até 512.000 bytes e edições de até 16.000 caracteres somando caminho e trechos, com até 16 partes de revisão em 5 minutos. A gravação exige que o arquivo ainda corresponda à leitura inicial. O histórico de segurança identifica recusas por tamanho, trecho inexistente ou repetido, expiração e falhas do canal de eventos sem registrar os textos. A ferramenta não exclui arquivos nem cria diretórios.

**Comandos.** Não há terminal livre. O conjunto permitido inclui testes e builds Python, .NET e npm, além de git-check e commit de até dez arquivos rastreados alterados neste turno. O commit exige conteúdo inicial compatível com o HEAD e ausência de alterações preparadas nesses arquivos. Novos arquivos precisam ser adicionados pelo PC. Os comandos partem da raiz do projeto. Para .NET, se a raiz não tem solução ou projeto e a pasta backend tem solução, o comando aponta para backend. Confira o alvo na prévia. Builds têm até 15 minutos, testes até 30 minutos e git-check e commit até 60 segundos. O tempo efetivo do processo autorizado é descontado do relógio do turno. O tempo de revisão conta nos 15 minutos do turno e pode reduzir o prazo disponível. O Windows encerra a árvore iniciada pelo executor ao sair do Job. Um cancelamento não desfaz gravações ou efeitos externos. A ferramenta examina os últimos 128 KiB de saída combinada, em memória, e envia ao Codex e ao painel de aprovação apenas o código de saída, o tempo, até seis códigos reconhecidos e categorias fixas. Os códigos são indícios. A ausência de diagnóstico não significa sucesso. Dependências e ferramentas precisam estar instaladas.

**PostgreSQL de teste.** Em Segurança, escolha Desenvolvimento ou Desenvolvimento remoto, marque Permitir testes .NET com PostgreSQL local descartável e aplique ao projeto. A opção começa desabilitada. Instale localmente o PostgreSQL 16, 17 ou 18 em Program Files/PostgreSQL, com initdb, pg_ctl e postgres. O comando dotnet-postgres exige aprovação individual. Ele cria um cluster temporário em loopback com porta e senha aleatórias e disponibiliza SPOROS_TEST_POSTGRES apenas ao processo de teste e descendentes. O teste precisa consumir essa variável. O Telecode não fornece uma conexão existente nem garante que código de terceiros respeite a variável. Não aprove scripts desconhecidos. Se o processo do bot terminar abruptamente, a pasta temporária pode permanecer no PC.

**Antes de confirmar no Windows ou Telegram**, confira o comando e revise os scripts, hooks e alterações locais. Esses processos rodam com seus direitos no Windows, fora do isolamento do Codex, e podem acessar a rede ou arquivos fora do projeto. Um script pode iniciar outros processos. O prazo do processo principal não garante que eles terminem. Recuse se não puder validar o projeto ou o comando.

### Auditoria de acessos

A lista inclui mudanças de modo, consultas, aprovações, gravações, recusas e resultados de comandos. O registro local guarda hora e tipo do evento, sem código, comandos, caminhos ou identificadores. Aprovar uma operação e concluí-la são eventos distintos.

Em **Segurança → Auditoria de acessos → Atualizar**, confira horário local, origem e resultado da verificação de identidade. Uma identidade confirmada ainda precisa passar pelas verificações de projeto, grupo, tópico, sessão e envio. Uma recusa pode indicar uma falha de permissão do grupo.

O arquivo local **security.sqlite** guarda até 500 eventos de até 30 dias. A limpeza acontece a cada leitura ou registro. Não são incluídos nomes, IDs, mensagens, comandos, credenciais ou caminhos. A auditoria cobre os eventos recebidos pelo bot e as ações da Central. Ela não registra o período com o bot parado, não detecta o uso externo do token e pode ter lacunas se o disco estiver indisponível. Proteja sua sessão do Windows.

## Dados e migração

- Instalação por usuário em `%LOCALAPPDATA%\Programs\Telecode AI`. O token, o projeto e as opções ficam em `%LOCALAPPDATA%\TeleCodeAI\Windows\profile.bin`, protegidos com DPAPI do usuário atual. Essa proteção não isola programas que já executam com a mesma identidade do Windows. Use perfis do Windows separados.
- O processo local recebe o token por entrada padrão na operação normal. O pareamento e os recibos do aplicativo ficam em `%LOCALAPPDATA%\TeleCodeAI\Windows\data`. O catálogo de contas usa o escopo do pareamento e os logins usam o cofre do Windows. O histórico original continua no Codex.
- **Desvincular** revoga o pareamento local, remove o perfil salvo e desativa a inicialização automática. Para desinstalar, saia pelo menu da bandeja e use Aplicativos instalados do Windows. A desinstalação preserva os dados locais para uma reinstalação. Antes de entregar o PC a terceiros, desvincule o bot, encerre sessões e revogue as credenciais no provedor.

### Migrar do script para o aplicativo

1. No mesmo PC e usuário do Windows, aguarde a conclusão das tarefas, confira `/status` e encerre o bot antigo. Desative tarefas que o reiniciem. Mantenha o Desktop aberto. Não faça um novo pareamento.
2. Abra o aplicativo sem perfil prévio e clique em **Configuração encontrada · Migrar para o aplicativo**. O script atualizado guarda automaticamente a localização, o projeto, o modo e o identificador do escopo em `%LOCALAPPDATA%\TeleCodeAI\desktop-import.bin` protegido por DPAPI ao iniciar com projeto pareado. Sem essa indicação, clique em **Migrar do script neste PC**, escolha a pasta confiável que contém `run.py`, escolha o projeto original e confirme se usava `--allow-input`.
3. Confira o usuário do bot, o seu ID do Telegram, as pastas, a quantidade de contas e o modo. Cancele se algum dado for inesperado. A transferência lê apenas o token do `.env`, valida o pareamento e os registros assinados, verifica as filas e consulta o Telegram sem consumir mensagens. O código do clone não é executado. Um perfil de destino já configurado bloqueia a operação.
4. Confirme no PC. O aplicativo preserva o vínculo, abre o painel e conecta o bot. Verifique `/contas`, `/status` e `/topicos`. As contas continuam sujeitas à validade das sessões. A seleção só volta se a retomada estava habilitada e as validações ainda passam. O histórico, o cofre e os hooks existentes ficam no lugar. Mantenha o interpretador e os scripts usados pelos hooks externos. A opção de instalar hooks no painel gerencia apenas os criados pelo aplicativo.
5. A origem perde o pareamento ativo e recebe um marcador em `data/access_key.json.migrating`. O `.env` continua contendo o token. Depois de conferir o funcionamento do aplicativo, use **Segurança → Verificar pasta antiga** e escolha a pasta do script. Não reative o script antigo, não remova o marcador e não compartilhe a pasta. O instalador distribuído não contém seus dados.

Em caso de falha antes da publicação do perfil, o aplicativo tenta restaurar a chave original. Após interrupção abrupta, repita a migração a partir da mesma origem se o aplicativo ainda não tiver perfil. Não tente parear novamente nem mesclar perfis. Caso o aplicativo já abra o painel, confira a conexão e proteja eventuais arquivos residuais na origem. A transferência vale para o modo Desktop local. Não há importação do modo isolado ou de outro usuário do Windows.

### Remover a chave do script antigo

A Central verifica o perfil migrado com DPAPI, a correspondência do token, o pareamento, a origem desativada e as preferências. Confira o caminho antes de confirmar. O aplicativo revalida a operação e substitui o arquivo preservando os outros bytes. Arquivo ambíguo, chave diferente, pasta redirecionada ou migração incompleta impedem a remoção.

O processo não revoga o token e não apaga versões anteriores, backups ou cópias sincronizadas. Em caso de exposição, revogue a chave pelo [BotFather](https://core.telegram.org/bots/tutorial#obtain-your-bot-token) e refaça a configuração.

## Atualizações automáticas

A primeira verificação ocorre aproximadamente dois minutos após o início e depois a cada 12 horas, com o bot conectado. O botão **Buscar atualização** permite consultar manualmente. O canal é a última release pública do repositório GitHub definido ao compilar. O padrão é `akewin/tg-chat-conn`. Sem uma release compatível o aplicativo mantém a versão local. O cliente não envia o token, o projeto ou a conta ao serviço de atualização.

A assinatura RSA de 3072 bits com SHA-256 vincula o produto, o repositório, a versão, o tamanho e o hash do instalador. O cliente aceita somente versões superiores assinadas pela chave do publicador embutida no aplicativo. Confere o hash novamente antes de executar. Uma operação pendente adia a atualização por 15 minutos. A instalação silenciosa solicita que o Windows não reinicie e reabre o aplicativo na bandeja se o bot estava em funcionamento. Se o instalador externo falhar após a saída, reabra o aplicativo ou reinstale o pacote confiável. Não há reversão automática.

## Ícone do aplicativo e da bandeja

O [desenho principal](windows/TelecodeAI.svg) usa o robô com um terminal no visor. Para a bandeja em 16, 20 e 24 px, o [desenho pequeno](windows/TelecodeAI-small.svg) tem traços mais fortes e maior contraste.

Ao editar os vetores, exporte os PNGs com transparência, sem margem adicional. Use 1024 × 1024 para [TelecodeAI.png](windows/TelecodeAI.png) e 256 × 256 para [TelecodeAI-small.png](windows/TelecodeAI-small.png). A compilação usa esses PNGs diretamente.

O [Build.ps1](windows/Build.ps1) gera um único TelecodeAI.ico com dez tamanhos e o incorpora no executável e no instalador. A janela e a bandeja usam o mesmo arquivo instalado. Confira as miniaturas em fundos claro e escuro e execute a validação de interface com `-TestUI`.

## Compilar e publicar

Use Windows x64, PowerShell 7, Git, Python 3.14 x64 e .NET Framework 4.8. Na raiz do clone, prepare uma venv exclusiva para o build. As dependências de distribuição têm versões fixas em [requirements.lock](windows/requirements.lock). O [build](windows/Build.ps1) baixa o Python embarcado e o compilador Inno Setup, verifica seus hashes e usa somente os módulos do bot versionados, os arquivos da aplicação e os pacotes previstos. Os arquivos de build e distribuição ficam fora do Git.

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --only-binary=:all: -r windows\requirements.lock
.\windows\Build.ps1 -Version 1.0.0 -Repository 'SEU_USUARIO/SEU_REPOSITORIO' -NewPublisher -Test
```

Escolha um repositório público que você controla **antes de distribuir a primeira versão**. Use `-NewPublisher` apenas uma vez. A chave privada de publicação fica protegida por DPAPI em `%LOCALAPPDATA%\TelecodeAI\Publisher\release.key`. Ela é independente do bot e não acompanha o instalador. Preserve o perfil do publicador e um backup recuperável. A cópia isolada do arquivo não basta para descriptografar a chave em outro usuário ou computador. Se perder a chave, será preciso distribuir manualmente uma nova base confiável.

Para as versões seguintes, aumente a versão, mantenha o mesmo repositório e execute no perfil de publicação original.

```powershell
.\windows\Build.ps1 -Version 1.0.1 -Repository 'SEU_USUARIO/SEU_REPOSITORIO' -Test
```

O parâmetro `-Test` valida a assinatura, a rejeição de adulterações e versões antigas, a proteção do perfil, o canal com o Python embarcado e a navegação e a renderização das oito telas. Executa o instalador e uma reinstalação silenciosa em pasta temporária dentro de `build`, sem atalhos ou registro de desinstalação. Com o aplicativo aberto, `-TestUI` permite testar a interface sem executar o instalador. Antes de distribuir, execute o teste completo com `-Test` e o aplicativo fechado. Confira os testes Python do [guia de desenvolvimento](AGENTS.md#validação-no-windows) antes de distribuir.

Publique juntos `TelecodeAI-Setup.exe` e `TelecodeAI-Update.json` de `dist\<versão>` como ativos da mesma [release mais recente do GitHub](https://docs.github.com/en/repositories/releasing-projects-on-github/linking-to-releases). Preserve os nomes e não altere o executável após assinar o manifesto. Compilar não faz push nem publica releases. Para distribuição pública, configure a assinatura Authenticode do instalador antes de gerar o manifesto e valide as licenças do código e das dependências.

## Modelo por conversa e monitor ao vivo

Abra **Contas e tópicos → Modelo**, selecione uma conta autorizada, pesquise o título e marque a conversa. Clique em **Consultar modelos**, escolha modelo, esforço e duração e confirme em **Salvar preferência**. Esse fluxo funciona mesmo sem grupo. A gravação usa a parada segura da administração do Windows. Aplique **/atualizar** no Telegram para atualizar o fixado de um tópico aberto.

Em **Consumo**, o cartão superior acompanha o turno iniciado pelo Telegram. O aplicativo recebe o resumo numérico localmente, sem o texto da mensagem. Consulte as [métricas e limites de atribuição](CONSUMO.md#consumo-por-prompt).

## Recuperação de tópicos

Em **Contas e tópicos**, use **Criar tópicos bloqueados** para as pendências do lote concluído. Selecione um vínculo marcado com 🔒 e clique em **Recuperar histórico** para confirmar a conversa original pelo conector do Codex. [Condições para liberar o envio](TOPICOS.md#criar-tópicos-com-histórico-pendente).

## Prova de conceito da ponte local com o Windows bloqueado

> Experimento de 18/12/2026 com uma segunda instância do Codex Desktop, pacote 26.1212.5555.0. A ponte experimental não faz parte do Telecode AI 1.27.1.

### O que foi validado

A interface oficial abriu em uma pasta separada, com login Business temporário, projeto vazio e dois servidores locais verificados. O cliente de teste simulou o lado do Telegram. A janela ficou conectada à ponte com operações restritas. Os prompts partiram do controlador de teste pelo protocolo do servidor, sem digitação na interface.

1. O servidor do Desktop recebeu um código aleatório em uma conversa sintética. O primeiro turno terminou com o código esperado. Após uma interrupção do teste, o controlador retomou o histórico pelo ID original e conferiu a resposta antes de continuar.
2. Com a tela bloqueada, o controlador conferiu a conta, o projeto, a fila vazia, a ausência de turno ativo e os objetivos desativados. O servidor de origem cancelou sua própria inscrição e descarregou a conversa. O segundo servidor retomou a mesma sessão e devolveu o código acrescido de um sufixo, sem recebê-lo novamente.
3. Na volta, o servidor inicial retomou a conversa e acrescentou outro sufixo à resposta anterior. A verificação comparou arquivo físico, IDs, ordem, entradas e saídas dos três turnos. Houve três inícios e três conclusões em um único histórico, sem bifurcação ou resumo.

Na etapa de ida e volta, as 53 amostras da sessão do Windows indicaram tela bloqueada e conexão ativa. O controlador recusou uma solicitação com histórico desatualizado e duas tentativas simuladas de envio durante um turno. Esses testes cobrem o bloqueio dentro do controlador. Ainda é necessário exercitar clientes independentes e a edição simultânea na interface real.

### Diagnóstico e prevenção

- **ECONNREFUSED no endereço local.** O Desktop pode reiniciar ao carregar a conta. Manter a ponte independente do processo inicial durante um intervalo limitado e validar a origem de cada reconexão. Usar somente endereço local, canal exclusivo e verificação da instância, sessão do Windows e executável assinado. Não registrar credenciais nem o endereço completo do canal.
- **Autenticação ou gateway indisponível.** Ler a conta não basta para validar o acesso da interface. Preservar o fluxo oficial de autenticação e a leitura do estado do gateway apenas para o cliente verificado. Bloquear operações desconhecidas.
- **Configuração do Windows.** Distinguir consulta recusada de sandbox ainda não configurado. Expor o estado real de `windowsSandbox/readiness`. A prova usou somente leitura e ferramentas desativadas, sem instalar ou configurar o sandbox.
- **Objetivos.** Um servidor com objetivos desativados pode recusar `thread/goal/get`. Confirmar o estado explícito do recurso. Se estiver ativo, verificar o objetivo. Em caso de dúvida, impedir a transferência.
- **Interrupção provisória.** Na primeira execução, a leitura imediata por `thread/turns/list` indicou `interrupted`, mas o histórico registrou `task_complete` cerca de 3,2 segundos após o início. A releitura confirmou `completed` e a resposta exata. Aguardar `turn/completed` da conversa e do turno esperados e reconciliar o histórico. Se a confirmação falhar, preservar o recibo e impedir reenvio automático.
- **Encerramento.** Fechar a janela pode deixá-la na bandeja. Conferir os processos específicos do perfil isolado e a ausência de trabalho antes de encerrar o teste, sair da conta temporária e remover seus dados.

### Limites da prova

A ponte só cancelou inscrições que controlava desde a inicialização. Ela não liberou a trava de uma janela principal já aberta. As leituras e retomadas da conversa solicitadas pela interface ficaram bloqueadas durante a prova. Permanecem pendentes o fluxo completo com o bot real, a atualização visual do histórico, a disputa entre a interface e o Telegram e a recuperação após queda da ponte. Bloqueio de tela, suspensão e hibernação são estados distintos. Apenas o primeiro foi testado.

Não alterar arquivos de sessão, remover travas, arquivar conversas vinculadas ou interromper tarefas para transferir a escrita.

## Como o aplicativo escolhe o executor

Desde a 1.28.0, o [modo Conversa isolado](CONVERSAS.md#cli-gerenciada) prefere a CLI gerenciada em versões compatíveis. O próprio Telecode inicia o cliente oficial, sem janela de terminal. A autenticação da conta fica no servidor local daquele turno. Não é necessário fazer login separado na CLI. O modo integrado ao Desktop e os projetos com ferramentas usam o App Server diretamente.

A [integração de envio](tests/test_conversation_integration.py) exercita a troca de perfis, o recibo e a liberação da trava com identidades fictícias e modelo local. Os [testes do canal](tests/test_managed_cli.py) verificam recusas e desconexões. Para a validação de desenvolvimento, siga os [testes no Windows](AGENTS.md#validação-no-windows).

## Prova de conceito da CLI gerenciada

> Teste local com a CLI 0.179.0 no Windows. A versão 1.27.1 do aplicativo continua usando o transporte anterior.

### Como reproduzir sem gastar cota

Em um terminal de teste com o ambiente virtual do projeto preparado, execute na raiz do repositório.

```powershell
$env:TELECODEAI_CODEX_INTEGRATION = '1'
$env:TELEGRAM_BOT_TOKEN = '123456:TEST'
$env:BOT_CODEX_HOME = Join-Path ([IO.Path]::GetTempPath()) ('telecode-tests-' + [guid]::NewGuid().ToString('N'))
.\.venv\Scripts\python.exe -B -m unittest discover -s tests -p 'test_managed_cli_integration.py' -v
```

O [teste da CLI gerenciada](tests/test_managed_cli_integration.py) usa um modelo HTTP local e quatro processos de execução. Três turnos devem terminar e a tentativa concorrente deve falhar antes de chegar ao modelo. Um servidor posterior confere a leitura dos três turnos pelo segundo perfil.

- Usar dois diretórios `CODEX_HOME` descartáveis, um índice `CODEX_SQLITE_HOME` temporário comum e um diretório comum de travas de escrita. Compartilhar somente o índice não garante exclusividade. Nunca remover travas manualmente.
- Criar a conversa com `codex exec` e retomar por UUID com `codex exec resume`. Não usar `--last`. Enviar o texto pela entrada padrão e acompanhar os eventos JSON. Conferir o projeto, o arquivo físico, a conversa e a sequência exata dos turnos.
- Depois do término do processo, verificar a liberação antes de transferir a escrita. Uma resposta parcial, uma leitura provisória ou a ausência de trava sozinha não confirma conclusão. Em caso de dúvida, preservar o recibo e consultar o histórico antes de tentar novamente.

A CLI direta recusa pedidos de aprovação interativa no modo `exec` testado. Manter o fluxo existente de aprovações pelo servidor para ações que exigem revisão. O teste não habilita comandos no bot, não altera as contas cadastradas e não libera conversas que outro cliente mantém abertas.

### Validação com contas reais e Windows bloqueado em 18/12/2026

Em uma prova separada do teste local, dois perfis temporários da CLI 0.179.0 receberam logins oficiais distintos. O controlador conferiu a identidade e o espaço antes e depois de cada turno. Usou uma pasta de projeto vazia, permissões de leitura, ferramentas de execução desativadas e o modelo `gpt-6-luna` com esforço baixo.

| Turno | Plano no evento de consumo | Resultado conferido | Escrita após a saída |
| --- | --- | --- | --- |
| 1 | Business | Repetiu o código aleatório recebido | Livre |
| 2 | Pessoal | Recuperou o código original e acrescentou um sufixo | Livre |
| 3 | Business | Recuperou a resposta anterior e acrescentou outro sufixo | Livre |

O ciclo durou 17 segundos. As 85 amostras do Windows indicaram tela bloqueada. A CLI adquiriu a trava em cada turno e a liberou ao sair. O servidor releu as mensagens completas após cada processo. Os três turnos mantiveram o mesmo ID de conversa e o mesmo arquivo físico, com o conteúdo anterior intacto, sem bifurcação ou compactação. Ao final, a CLI encerrou os dois logins e a pasta temporária foi removida.

A prova usou uma conversa sintética. Trocar de espaço envia contexto ao espaço de destino, portanto cada perfil precisa de autorização para o projeto e para os dados da conversa. A prova não incluiu envio pelo Telegram, aprovação interativa, transferência de uma trava mantida pelo Desktop nem suspensão do computador.
