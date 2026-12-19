<p align="center">
  <img src="docs/images/telecode-ai.svg" alt="Telecode AI — Comece no Codex. Continue pelo Telegram." width="100%">
</p>

<p align="center">
  <a href="#início-no-windows"><strong>Primeiros passos</strong></a> ·
  <a href="#limites-de-várias-contas">Limites</a> ·
  <a href="#comandos-do-telegram">Comandos</a> ·
  <a href="#grupos-e-tópicos">Tópicos</a> ·
  <a href="#arquitetura-do-modo-desktop">Arquitetura</a> ·
  <a href="#executar-pelo-código-fonte">Código-fonte</a> ·
  <a href="CHANGELOG.md">Novidades</a>
</p>

# Telecode AI

O **Telecode AI** conecta o Codex do seu PC a um bot privado do Telegram. Abra uma conversa que começou no computador, confira o último turno e continue do celular. Ao voltar ao PC, retome a mesma sessão pelo ID original.

![Prévia do menu principal e dos tópicos do projeto fictício Aurora](docs/images/telegram.png)

<p align="center"><sub>Prévia local de <code>/menu</code> e <code>/topicos</code> com textos e botões gerados pelo bot. O visual varia conforme o cliente do Telegram.</sub></p>

| Quero… | Comece por aqui |
| --- | --- |
| 💬 Continuar uma conversa | Use `/conversas` para abrir o histórico e `/status` para conferir a conta e o envio. |
| 👤 Separar trabalho e uso pessoal | Cadastre os espaços em `/contas`. A escolha do Telegram preserva o login ativo no Codex Desktop. |
| 📊 Planejar o consumo | Confira os saldos em `/limites` e compare as duas últimas semanas em `/consumo`. |
| 🗂 Organizar um projeto | Use `/topicos` para vincular uma conversa por tópico, cada uma com sua conta e mensagem fixada. |
| 🔔 Saber quando o PC liberar a conversa | Envie `/acompanhar` na conversa selecionada e aguarde o aviso. |

## Início no Windows

### Aplicativo para Windows

Use **Windows 10 ou 11 x64**, .NET Framework 4.8 e o Codex Desktop conectado. O PC precisa ficar ligado, com acesso à internet e o Telecode AI em execução. Fechar a janela mantém o aplicativo na bandeja.

Se você já recebeu o `TelecodeAI-Setup.exe`, confira a origem e o SHA-256 antes de instalar. O pacote inclui Python e as dependências. Para obter o instalador a partir deste repositório, consulte [Compilar e publicar](WINDOWS.md#compilar-e-publicar). Também é possível [executar pelo código-fonte](#executar-pelo-código-fonte).

1. **Crie seu bot.** No [BotFather](https://t.me/BotFather), envie `/newbot`. Cole o token no campo protegido do aplicativo e clique em **Verificar bot**.
2. **Confirme sua identidade.** Clique em **Abrir Telegram e vincular** e toque em **Iniciar** no chat privado. Confira no PC o ID do Telegram, a conta e o espaço do Codex antes de aceitar.
3. **Escolha o projeto.** Selecione a pasta local. O acesso inicial é somente leitura. Para responder pelo celular, marque **Permitir envios confirmados e tópicos privados**.
4. **Clique em Salvar e iniciar.** Abra o chat privado do bot e envie `/menu`.

![Configuração do projeto no Windows com a opção de envios confirmados marcada](docs/images/projeto.png)

> [!IMPORTANT]
> Cada pessoa deve usar seu próprio bot. Mantenha apenas uma instância por token. Se você já usa o script, siga a [migração para o aplicativo](WINDOWS.md#migrar-do-script-para-o-aplicativo) para preservar o pareamento.

## Continuar uma conversa no Desktop

Por exemplo, você estava revisando a **Busca de produtos** no PC e quer continuar pelo celular.

1. Abra `/contas` no privado. Toque em **Adicionar conta** e conclua o login no PC. Para enviar, escolha a opção de autorização no PC e confirme o projeto e o espaço no Windows.
2. Volte a `/contas` e toque em **Usar** na conta desejada. Em `/conversas` abra **Busca de produtos**. Confira o último turno e a linha **Envio**.
3. Com a conversa disponível, digite sua mensagem. Confira o destino e toque em **Enviar e receber esta resposta** ou **Enviar e consultar manualmente**.
4. Use `/status` para conferir o resultado. Quando a execução terminar, volte à conversa original no PC.

A mensagem fixada mostra o título, a disponibilidade, os saldos e um botão contextual. Durante a execução pelo bot, ⚙️ aparece ao lado do saldo e **📊 Progresso** abre o estado do pedido. A segunda linha identifica a conta pelo apelido ou número. Toque na linha do modelo e esforço para conferir os tokens das últimas 24h e a variação semanal. O Desktop e o VS Code podem continuar abertos em outras conversas.

| Estado | Como prosseguir |
| --- | --- |
| 🟢 Disponível | Confira a conta. O bot verifica a sessão novamente antes de enviar. |
| 🔒 Em uso no PC | Aguarde o turno terminar. Use `/acompanhar` para receber um aviso ou `/liberar` para abrir a liberação assistida. Só arquive no PC se o painel orientar. |
| ⚪ Disponibilidade não confirmada | Confira a conversa no PC e tente `/atualizar`. Se já enviou um pedido, verifique `/status` antes de repetir. |

O bot usa o App Server do Codex para retomar a sessão original. Não cria outra conversa a partir de um resumo. O próprio Codex ainda pode compactar o contexto. Veja [como a sincronização funciona](CONVERSAS.md) e [como liberar uma conversa](CONVERSAS.md#liberar-conversa-do-pc).

## Contas, modelos e consumo

### Trocar de conta

O primeiro login dá acesso aos **limites**. O envio de mensagens exige autorização separada para cada projeto. Ao trocar de perfil, conclua os envios pendentes e use **Verificar conversa original** para voltar à mesma sessão. A troca descarta rascunhos.

| Contas e permissões | Modelo e esforço |
| :---: | :---: |
| [![Conta de demonstração com apelido e autorização de envio](docs/images/contas.png)](docs/images/contas.png) | [![Seleção de conversa para consultar modelos no Windows](docs/images/modelo.png)](docs/images/modelo.png) |
| Defina apelidos e prazos em **Contas e tópicos**. | Escolha a conversa na guia **Modelo** ou use `/modelo`. |

No privado, **/contas → Opções de contas** reúne apelidos, prazos, arquivamento e permissões quando o envio está habilitado. A [troca automática](COMANDOS.md#troca-automática-por-limite) é opcional. Em modo de leitura, `/contas` identifica o login do servidor local, que pode diferir do login da janela do Desktop.

### Limites de várias contas

No privado, abra **/limites** para comparar as contas. As barras mostram quanto ainda está **disponível** nas janelas de 5 horas e de 7 dias. O painel geral também separa o saldo médio da parcela que você pode usar agora no projeto.

[![Três contas com 60% de saldo semanal e 60 horas até o prazo. Aurora tem risco de sobra, Atlas está na meta e Lume pode esgotar a cota 20 horas antes.](docs/images/limites.svg)](docs/images/limites.svg)

<p align="center"><sub>Simulação com dados fictícios. Selecione a imagem para ampliar.</sub></p>

Com **60% de saldo e 60 horas úteis**, a meta é consumir **1 ponto percentual por hora**. O centro da escala marca esse ritmo. Se o uso continuar igual, veja o que muda em cada conta.

| Conta | Ritmo observado | Como interpretar |
| --- | --- | --- |
| 🟡 Aurora | **0,75× · +20h** | Em 60h, sobrariam 15% da cota semanal. Seriam necessárias mais 20h para consumir esse saldo. |
| 🟢 Atlas | **1× · ideal** | A cota deve acabar junto com o prazo. |
| 🟠 Lume | **1,5× · −20h** | A cota deve acabar em 40h. Se precisar trabalhar até o prazo, considere usar Aurora primeiro. |

O prazo padrão é a renovação semanal. Em [**/contas**](COMANDOS.md#prazo-de-consumo), escolha uma data para este ciclo ou antecipe a meta toda semana. Isso muda a previsão e a prioridade de uso. A data real da renovação continua a mesma.

- **Para planejar o dia**, expanda **Detalhes e metas**. Compare a meta com o consumo observado e confira as renovações, os resets bancados e a sobra prevista.
- **Para entender a previsão**, veja [como o ritmo é calculado](LIMITES.md#prazo-e-ritmo-por-conta). O indicador usa leituras das últimas 24h ou o histórico da conta quando a amostra recente é insuficiente. A estimativa considera esperas pela janela de 5h.
- **Para acompanhar sem abrir o painel**, mantenha os [alertas do Desktop](COMANDOS.md#alertas-do-desktop) ativos. O bot pode avisar no privado sobre saldo baixo e risco de sobra semanal.

### Histórico de consumo

<p align="center">
  <a href="docs/images/consumo.png"><img src="docs/images/consumo.png" width="560" alt="Gráfico de demonstração com 14 dias de tokens por modelo e esforço"></a><br>
  <sub>Gráfico exportado pelo Telecode AI com dados fictícios. Cada cor representa uma combinação de modelo e esforço.</sub>
</p>

Use `/consumo` para comparar semanas, explorar o ranking de conversas e salvar um PNG. Os gráficos distinguem atribuições confirmadas, estimadas e desconhecidas. Tokens observados e percentual da cota são medidas diferentes. Consulte [Consumo](CONSUMO.md) e [Limites](LIMITES.md).

## Grupos e tópicos

**Um projeto por grupo. Uma conversa por tópico.** A administração global fica no privado. Um grupo sem tópicos comporta uma conversa vinculada.

1. Crie um grupo privado com apenas você e o bot. Seja o proprietário e dê ao bot permissão de administrador para **Fixar mensagens** e, se usar tópicos, **Gerenciar tópicos**.
2. Envie `/vincular` no grupo ou no **Geral**. No privado, abra `/topicos` e confirme **Autorizar no PC**.
3. Para abrir uma conversa existente em um novo tópico, escolha **Novo tópico → Buscar conversa**. Para usar um tópico que já existe, envie `/vincular` dentro dele e confirme no privado.
4. Para trazer várias conversas, configure a **Conta padrão do grupo** em **Administrar grupo** e escolha **Importar conversas existentes**.

No tópico, use `/conta` para escolher uma conta fixa, trocar ao esgotar o saldo ou reavaliar a prioridade a cada pedido, conforme as opções disponíveis. A escolha vale apenas para esse vínculo.

Em **Administrar grupo → Sincronização**, escolha como tratar novas conversas e novos tópicos em cada direção. O modo assistido pede confirmação. Consulte [vínculos, importação e sincronização](TOPICOS.md).

## Comandos do Telegram

**Digite em português ou inglês.** No privado, abra **/menu → 🌐 Idioma** ou envie `/idioma`. No modo automático, as sugestões e a ajuda acompanham o idioma do Telegram, com português como padrão. Os demais painéis continuam em português. Os exemplos deste guia usam português. As tabelas abaixo trazem os comandos equivalentes em inglês. O antigo `/quota` continua funcionando.

Apenas o proprietário pareado recebe sugestões no privado e nos grupos autorizados. Veja [como mudar o idioma](COMANDOS.md#idioma-dos-comandos).

### Chat privado do Desktop

| Português | English | O que faz |
| --- | --- | --- |
| `/idioma` | `/language` | Escolhe o idioma das sugestões e da ajuda no privado e nos grupos autorizados. |
| `/iniciar` · `/menu` · `/ajuda` | `/start` · `/menu` · `/help` | Abre o menu ou a ajuda. Antes do pareamento, `/iniciar` informa seu ID. |
| `/id` | `/id` | Mostra o ID do Telegram para conferir no PC. |
| `/conversas` | `/chats` | Lista as conversas disponíveis no projeto. |
| `/atualizar` · `/historico` | `/refresh` · `/history` | Reabre o último turno e atualiza a disponibilidade. |
| `/status` | `/status` | Confere conversa, conta, envio e limites da seleção atual. |
| `/modelo` | `/model` | Escolhe o modelo e o esforço da conversa. |
| `/esforco` | `/effort` | Troca o esforço sem mudar o modelo. Exemplo **/esforco alto**. |
| `/acompanhar` · `/cancelar_aviso` | `/watch` · `/unwatch` | Ativa ou cancela o aviso de conversa livre. O cancelamento não interrompe a execução. |
| `/liberar` | `/release` | Verifica a trava e orienta a liberação pelo PC. |
| `/contas` | `/accounts` | Gerencia logins, apelidos, autorizações, prazos e troca de conta. |
| `/limites` | `/usage` | Compara os limites das contas e mostra as renovações. |
| `/renovacoes` | `/resets` | Consulta o histórico de recargas e configura avisos. |
| `/consumo` | `/consumption` | Abre gráficos, filtros e exportação. |
| `/topicos` | `/topics` | Gerencia grupos, vínculos, importações e sincronização. |
| `/seguranca` | `/security` | Consulta o nível de proteção e o modo de acesso ao projeto. |
| `/desparear` | `/lock` | Revoga o pareamento. O próximo acesso exige novo vínculo e autorizações no PC. |

A seleção de modelo, os avisos de disponibilidade, a liberação e os tópicos dependem do modo Desktop com envio habilitado. Para consultar as mudanças de versão, abra **/menu → Novidades**.

### Dentro do grupo

| Português | English | Escopo |
| --- | --- | --- |
| `/modo` | `/mode` | Alterna entre o executor isolado e a integração ao Desktop após confirmação. |
| `/vincular` · `/ajuda` | `/link` · `/help` | Solicita o vínculo no privado ou mostra a ajuda do grupo. |
| `/conta` · `/limites` | `/account` · `/usage` | Escolhe a conta da conversa ou consulta os limites dela. Use `/contas` no privado para administrar todas. |
| `/esforco` | `/effort` | Muda só o esforço da conversa. Use **/esforco max 1x** apenas para o próximo envio, se disponível. |
| `/modelo` · `/status` | `/model` · `/status` | Ajusta o modelo ou verifica o envio da conversa vinculada. |
| `/historico` · `/atualizar` | `/history` · `/refresh` | Consulta o histórico ou atualiza a conversa e a mensagem fixada. |
| `/acompanhar` · `/cancelar_aviso` · `/liberar` | `/watch` · `/unwatch` · `/release` | Gerencia a disponibilidade da conversa neste tópico. |

Veja o [guia de comandos e permissões](COMANDOS.md) para os detalhes de cada fluxo.

## Arquitetura do modo Desktop

O **bot roda no seu PC**. O aplicativo Windows inicia e supervisiona o processo Python. É esse processo que busca mensagens no Telegram, consulta o Codex e devolve o resultado. Por isso, o PC precisa estar ligado e conectado, mesmo quando você usa apenas o celular.

[![O bot Python liga a Bot API do Telegram ao aplicativo Windows. Ele consulta o Codex App Server para limites e conversas e usa SQLite para as métricas locais.](docs/images/arquitetura.svg)](docs/images/arquitetura.svg)

### Caminho de uma mensagem

1. **Windows → Python.** O [aplicativo WPF em C#](windows/Runtime.cs) executa a [ponte Python](windows/bridge.py) com o runtime incluído no instalador. A ponte recebe a configuração em JSON pela entrada padrão e devolve eventos pela saída padrão. O token fica fora da linha de comando.
2. **Telegram → bot.** O [serviço Python](run.py) usa `python-telegram-bot` para buscar atualizações da Bot API por HTTPS com *long polling*. A conexão parte do PC, dispensando uma porta pública para receber mensagens. O bot verifica o remetente e, em grupos, o vínculo do projeto e da conversa.
3. **Bot → Codex.** O serviço usa JSON-RPC para consultar o App Server. O caminho depende da operação e das permissões do perfil.
4. **Bot → Telegram.** O bot envia o resultado pela Bot API. Durante uma execução, ele pode editar a mensagem de acompanhamento com o progresso e os tokens observados.

| Operação | O que acontece no PC |
| --- | --- |
| `/limites` | O [cliente de limites](core/usage_rpc.py) usa `codex app-server --stdio` para consultar `account/rateLimits/read` por perfil, sem trocar o login do Desktop. O envio de mensagens exige autorização separada. |
| `/conversas` e `/historico` | O [proxy local](core/desktop_rpc.py) usa WebSocket para consultar o servidor do Desktop. A leitura com `thread/read` preserva o ID da conversa. |
| Enviar uma mensagem | Após validar o projeto, o perfil e a disponibilidade da conversa, o [executor](core/conversation_rpc.py) retoma a sessão original com `thread/resume` e inicia o turno com `turn/start`. Uma conversa ocupada permanece protegida pela [trava por conversa](CONVERSAS.md#liberar-conversa-do-pc). |
| `/consumo` e previsões | O [histórico de consumo](CONSUMO.md) usa SQLite local. As amostras de saldo alimentam as [metas e projeções](core/usage_goals.py). O banco de métricas guarda estatísticas sem o texto das conversas. |

O [aplicativo](WINDOWS.md) protege o token com a DPAPI do usuário do Windows. Outros programas executados com essa mesma identidade podem acessar o perfil.

## Segurança e privacidade

> [!WARNING]
> O texto aberto ou enviado pelo bot passa pelo Telegram. Ao mudar de conta, o contexto original pode ser compartilhado com o espaço escolhido. Confira o destino antes de confirmar. A filtragem de credenciais é parcial.

<details>
<summary><strong>Ver a Central de Segurança e os níveis de acesso</strong></summary>

![Central de Segurança do aplicativo com opções de pausa e bloqueio](docs/images/seguranca.png)

No Windows, **Segurança → Execução pelo Telegram** controla o acesso de cada projeto. **Conversa** é o padrão. **Análise** permite consultar arquivos. **Desenvolvimento** permite propor alterações com revisão. Consulte [permissões de execução](WINDOWS.md#execução-pelo-telegram) antes de habilitá-las.

</details>

- O aplicativo guarda o token no perfil protegido do usuário do Windows. Mantenha o perfil, o `.env` e os arquivos de sessão fora do Git.
- Os [alertas do Desktop](COMANDOS.md#alertas-do-desktop) vêm ativos e podem mostrar o título de outra conversa autorizada. As prévias da resposta vêm desativadas.
- Permitir cópia no privado também libera encaminhamento, inclusive de painéis com e-mails. Confira as [opções de privacidade](COMANDOS.md#cópia-de-mensagens).
- Para uma pausa temporária, use a [Central de Segurança](WINDOWS.md#central-de-segurança). Reserve `/desparear` para revogar o acesso.

## Executar pelo código-fonte

Para desenvolvimento no Windows, use Git, PowerShell, Python 3.14 x64 e o Codex Desktop com o App Server disponível. Os passos abaixo usam um bot próprio de desenvolvimento. **Não use o mesmo token do aplicativo instalado.**

```powershell
git clone https://github.com/DiegoPiovezana/telecode_ai.git
Set-Location telecode_ai
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --only-binary=:all: -r windows\requirements.lock
if (-not (Test-Path -LiteralPath .env)) { Copy-Item .env.example .env }
```

Abra o `.env` local e preencha `TELEGRAM_BOT_TOKEN`. No primeiro terminal, substitua o caminho pelo projeto permitido e inicie em leitura.

```powershell
.\.venv\Scripts\python.exe run.py --desktop --project "C:\Projetos\Aurora"
```

Envie `/id` no privado e execute o pareamento em **outro terminal**, na mesma pasta. Confira o ID no PC. Também é possível abrir [parear_bot.pyw](parear_bot.pyw).

```powershell
.\.venv\Scripts\python.exe run.py --pair
```

Para habilitar o envio de texto, encerre a instância de leitura quando estiver livre e execute o comando abaixo. Use o mesmo caminho do primeiro terminal.

```powershell
.\.venv\Scripts\python.exe run.py --desktop --project "C:\Projetos\Aurora" --allow-input
```

<details>
<summary><strong>Outros comandos locais</strong></summary>

Execute na raiz do clone. O script de verificação procura a instância de código-fonte desta pasta.

| PowerShell | Finalidade |
| --- | --- |
| `.\.venv\Scripts\python.exe run.py --help` | Exibir os argumentos disponíveis. |
| `.\.venv\Scripts\python.exe run.py --register-account` | Autorizar a leitura do login local. |
| `.\.venv\Scripts\python.exe run.py --usage-login` | Conectar um espaço para consulta de limites. |
| `.\.venv\Scripts\python.exe run.py --usage-check` | Consultar limites no PC sem publicar no Telegram. |
| `.\.venv\Scripts\python.exe run.py --unpair` | Revogar o pareamento local. |
| `.\iniciar_bot.ps1 -Project 'C:\Projetos\Aurora' -AllowInput` | Iniciar em segundo plano com confirmação de envio. |
| `.\iniciar_bot.ps1 -CheckOnly` | Consultar o processo do script. |

</details>

## Perfil isolado

Este modo usa logins e conversas independentes do Desktop e aceita tarefas com anexos. O diretório padrão é `data/codex-home/`. Encerre a outra instância antes de iniciar.

```powershell
.\.venv\Scripts\python.exe run.py --isolated
```

Para um primeiro pareamento exclusivo desse modo, use `run.py --isolated --pair` com o mesmo Python da pasta `.venv`. Confira a pasta de trabalho antes de aprovar ações.

### Comandos do modo isolado

<details>
<summary><strong>Ver comandos de sessões, arquivos, fila e contas</strong></summary>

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

</details>

## Testes

Em um terminal de teste, use um token fictício e um perfil temporário. Para incluir as integrações locais do Codex, defina `$env:TELECODEAI_CODEX_INTEGRATION = '1'` antes de executar a suíte.

```powershell
$env:TELEGRAM_BOT_TOKEN = '123456:TEST'
$env:BOT_CODEX_HOME = Join-Path ([IO.Path]::GetTempPath()) ('telecode-tests-' + [guid]::NewGuid().ToString('N'))
.\.venv\Scripts\python.exe -B -m unittest discover -s tests
```

Veja [orientações de desenvolvimento](AGENTS.md) e [formatação de mensagens](FORMATACAO-TELEGRAM.md). As capturas do Windows foram geradas com a interface WPF em modo de teste. A prévia do bot e o gráfico usam apenas dados fictícios.
