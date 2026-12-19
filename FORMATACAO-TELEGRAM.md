# Como formatar mensagens do Telegram

> Antes de criar ou alterar mensagens do Telecode AI, use este guia para escolher a estrutura, o espaçamento e o caminho de envio. A referência é a leitura em uma tela estreita, com fonte grande.

## Comandos em dois idiomas

Os [nomes dos comandos](core/command_names.py) têm identificadores internos em inglês. O [catálogo do Telegram](bot/i18n.py) define descrições e ajuda por modo. Inclua novos comandos no catálogo e somente nos menus autorizados. Use `aliases` para os handlers e `canonical` para interpretar o comando, preservando argumentos e texto das conversas. Nunca traduza identificadores de callback, IDs, apelidos ou mensagens do usuário.

O [registro por idioma](bot/command_menus.py) usa o chat privado do proprietário ou o membro verificado do grupo. A opção automática envia as listas `pt` e `en` mais a padrão em português. A escolha manual substitui as três listas sem mudar as permissões. Ao adicionar um idioma, cubra o registro e a remoção em [test_i18n.py](tests/test_i18n.py).

Monte dicas do aplicativo com `command_ref("accounts")` no momento da resposta. Use `instructions(TEMPLATE)` apenas para modelos constantes antes de inserir valores dinâmicos. Nos guias em português, prefira `/contas` e reserve `/accounts` para a coluna em inglês. Mantenha os comandos fora de código, links e blocos pré-formatados.

Os [painéis Rich Text](bot/telegram_rich.py) com instruções podem usar a detecção do Telegram. Ao misturar instruções e conversa original, passe o histórico como `body`. O [formato nativo](bot/desktop_ui.py) usa entidades `bot_command` com posições UTF-16 apenas fora desse conteúdo. Um aviso temporário de botão não aceita entidades. Para ações tocáveis, prefira uma mensagem ou um teclado no chat autorizado.

## Comece pela informação que muda a decisão

Escreva primeiro o que aconteceu, o que exige atenção e qual é a próxima ação. Deixe cálculos, explicações e diagnósticos depois. Uma confirmação precisa mostrar o destino e o efeito da ação antes dos botões.

| Elemento | Como apresentar |
| --- | --- |
| Título | Use uma linha curta. Nos painéis e alertas, use H3 para o título e H4 para as seções. Evite H1 em todas as mensagens. |
| Campos do mesmo assunto | Uma quebra (`\n`) entre linhas. Mantenha rótulo, valor e unidade juntos. |
| Mudança de assunto | Uma linha vazia (`\n\n`) entre blocos. Faça o mesmo antes de avisos, instruções e ações. |
| Entidades independentes | Separe contas ou seções extensas com `"\n\n" + DIVIDER + "\n\n"`. Reserve a divisória para mudanças reais de contexto. |
| Renovação e expiração | Comece outra linha com o verbo. Mantenha tempo restante e data juntos quando a tela mostrar ambos. |
| Ênfase | Destaque o estado ou rótulo. Use itálico para contexto secundário e código para conteúdo técnico. Evite parágrafos inteiros em negrito. |
| Estado | Combine ícone e texto. Diferencie saldo zerado, saldo desconhecido e conversa ocupada. |
| Botões | Nomeie a ação com um verbo. Se houver várias ações, coloque a principal primeiro. Agrupe configurações em submenus e mostre ações destrutivas apenas após a escolha do destino. Ao voltar de uma lista filtrada, preserve a pesquisa e a página. Combine na mesma linha apenas botões curtos e relacionados. |

Use o ponto médio (`·`) para relacionar valores curtos. Se a linha acumular assunto, estado, porcentagem, prazo e horário, divida-a. Evite alinhar colunas com espaços ou tabulações. Confira se nenhuma data, unidade ou porcentagem ficou solta na linha seguinte.

## Acompanhamento de um pedido

No [painel ao vivo](bot/live_progress.py), edite a confirmação original. Mostre a atividade atual e o relógio em negrito ou texto normal. Na linha seguinte, fora dos blocos recolhíveis, use 👤 e o título da conta confirmada para o pedido (`route.title`). A seleção atual pode ter mudado. Em [Rich Messages](https://core.telegram.org/bots/api#rich-message-formatting-options), use dois blocos independentes de detalhes fechados por padrão, com a última seção pública completa do resumo e a decomposição do total. O número e a indicação de medição parcial pertencem ao título do bloco de consumo. Mantenha avisos, erros e instruções de recuperação fora dos blocos.

Para animar a atividade, use somente os identificadores fixos de [activity_icons.py](bot/activity_icons.py) com `<tg-emoji>` e o emoji comum correspondente. O [Telegram](https://core.telegram.org/bots/api#rich-message-formatting-options) renderiza a animação. Não agende edições para simular quadros. O fixado só mostra a engrenagem com recibo em andamento e tarefa ativa da mesma conta, conversa e pedido. No acompanhamento, escolha o ícone pelos eventos públicos e retire a animação do recibo final. A alternativa com entidades mantém o emoji comum. Não repita o envio em caso de timeout.

Use [rodapé](https://core.telegram.org/bots/api#inputrichblockfooter) para modelo, esforço e atividades anteriores. Como alternativa, use itálico e citações expansíveis com offsets UTF-16. Preserve as regras de privacidade, a conferência do destino e o intervalo de edição. Nunca envie fragmentos do resumo em formação. Remova o texto transitório no recibo e não deduza sucesso do encerramento da medição. Confira os dois formatos em [test_live_progress.py](tests/test_live_progress.py).

## Exemplo de painel com progresso

O texto base também precisa funcionar quando a API recusar o Rich Text. Este exemplo usa os mesmos blocos na criação e na atualização do aviso.

```python
from bot.telegram_rich import content

blocos = [
    "🗂 Sincronização de tópicos",
    "📁 Projeto de exemplo",
    "🔵 Em andamento · 60%\n▰▰▰▰▰▰▱▱▱▱  12 de 20",
    "✅ Tópicos criados · 10\n⏭ Ignorados · 1\n🕓 Pendências · 1",
    "⚠️ Uma conversa aguarda verificação.\nA importação continua com as demais.",
    "Abra /topicos para revisar a pendência.",
]
texto = "\n\n".join(blocos)
html = content(texto)
```

O formatador cria um título, agrupa os campos e destaca o aviso. Passe `texto` ao painel. A variável `html` serve para inspecionar a saída em teste. Passar HTML como se fosse o texto base faria as tags aparecerem na mensagem.

## Contas, limites e status

- Em `/contas`, apresente primeiro projeto, conta de envio, contadores, saldo médio, troca automática e ordenação. Mostre a próxima conta apenas quando a troca estiver ativa. Preserve a paginação.
- Em cada conta, separe identificação, permissão, disponibilidade e limites. O e-mail completo só aparece na listagem e na edição de apelidos no privado autorizado. Nos demais painéis use apelido e tipo.
- Na tabela de saldos, prefira duas colunas. Na primeira, identifique a janela. Na segunda, coloque o disponível em destaque e a renovação na linha de baixo. Quando uma janela estiver esgotada, dê prioridade ao prazo que bloqueia o uso.
- Em `/limites`, deixe saldo, barra, renovação, validade dos resets e avisos de risco visíveis. Recolha metas e previsões em `<details>` com `<summary>` descritivo. Separe meta, ritmo observado, amostra e previsão. Use uma linha por horizonte de consumo.
- Em `/status`, identifique conversa, conta e situação do envio antes dos limites. Separe a resposta original do cabeçalho. Reserve data e hora de renovação para a tela de limites.

### Painéis com várias contas ou tópicos

No painel de tópicos, use `topics_html` para mostrar os modos de sincronização em duas linhas de tabela. Mantenha a porcentagem e o total de históricos verificados visíveis. Recolha apenas a contagem técnica dos turnos. Mostre pendências e bloqueios no grupo ou tópico correspondente, com uma linha em branco entre tópicos. A navegação usa apenas os IDs validados do grupo e do tópico. Nunca derive URLs do título.

Use uma única separação entre blocos. Em listas repetidas, evite acrescentar `<br>` entre parágrafos e cabeçalhos que já têm margens. Agrupe o título do tópico, os avisos de bloqueio e a conta na mesma seção. Não oculte avisos, pedidos de confirmação ou permissões.

Siga o [exemplo compacto de limites](LIMITES.md#o-que-aparece). Use barras de 10 segmentos no compacto e 20 nos detalhes. Mantenha o percentual numérico junto da barra. Omita apenas resets confirmados como zero. Com a semana zerada, mostre só a renovação semanal na prévia. O detalhe mantém as duas janelas.

Nos detalhes de limites, use uma quebra explícita entre assuntos, inclusive antes do título da tabela e depois da tabela. Alguns clientes quase não separam parágrafos. Mantenha barra, saldo e renovação juntos e preserve o espaçamento compacto na prévia.

Use `EXPAND` apenas para seções recolhíveis geradas pelo bot em `/limites`. O texto anterior precisa bastar para decidir qual conta usar. A alternativa sem Rich Text oferece o botão Detalhado. Verifique a tabela de metas com e sem ritmo observado e não inclua dados de outras contas nos grupos.

## Respostas do Codex e histórico

Ao redigir uma resposta destinada ao Telegram, use a estrutura mais simples que permita ler e comparar os dados. Separe títulos, parágrafos, listas, citações, tabelas e código com uma linha vazia. Mantenha consecutivas as linhas de uma mesma tabela ou lista.

```markdown
## Resultado da verificação

Os três serviços passaram nos testes.

| Serviço | Resultado |
| --- | --- |
| Backend | ✅ 199/199 |
| Central | ✅ 75/75 |
| Infraestrutura | ✅ 27/27 |

> A publicação ainda depende de confirmação.

### Próximos passos

- [x] Conferir o pacote
- [ ] Validar no Telegram
```

- Nas respostas do Codex, o Telegram exibe `#` como H2 e `##` como H3. Os demais níveis descem um nível até H6. Escreva Markdown normalmente e deixe o ajuste para o formatador.
- O interpretador de respostas reconhece títulos com um a seis `#`, `**negrito**`, código entre crases, blocos cercados por três crases ou tils, citações com `> `, listas, numeração e tarefas com `- [ ]` ou `- [x]`. Use poucos níveis e um item por linha. Uma caixa marcada representa estado visual, sem executar ações.
- Para tabelas, inclua cabeçalho, linha de separação e o mesmo número de células por linha. Escape uma barra vertical literal com `\|`. Prefira duas ou três colunas curtas. Divida comparações largas em blocos ao redigir uma resposta nova.
- O bot gera `<table bordered striped>`, sem `compact`. Ao paginar, repita os títulos das colunas e mantenha cada linha inteira quando couber. Acima de 20 colunas, o formatador local usa a apresentação em campos. Preserve todos os dados na alternativa textual.
- Preserve literalmente as falas do usuário, o código e a ordem dos turnos. As regras editoriais orientam novas mensagens. Nunca reescreva, resuma ou corte o histórico para fazê-lo caber. Pagine com `body_pages`.
- O bot controla as tags e os atributos. HTML bruto, âncoras, botões ou comandos embutidos no conteúdo recebido não autorizam interação. Para uma estrutura nova, implemente o mapeamento e a alternativa textual no formatador e cubra ambos com testes.

## Alertas de execução

No privado, abra com o título da conversa. Use um bloco separado para o resultado, outro para a prévia opcional ou a orientação e o último para o projeto. Mantenha o botão **💬 Abrir conversa** abaixo da mensagem.

```text
💬 Relatório de vendas

✅ Execução concluída

📝 Prévia da resposta
Os dados foram conferidos. As três regiões atingiram a meta.

📁 Projeto de exemplo
```

Exiba a prévia como citação. Use somente a resposta final verificada da mesma execução quando a pessoa [ativou as prévias](COMANDOS.md#alertas-do-desktop). Para falha, interrupção, limite, bloqueio ou pedido de atenção, mostre a situação específica e o próximo passo. Nunca use um erro bruto, uma fala do usuário, o registro de uma ferramenta ou uma resposta anterior como prévia.

## Exceção para a mensagem fixada

Mantenha o [fixado de conversa](COMANDOS.md#menu-e-mensagem-fixada) com duas linhas quando recolhido. A primeira prioriza estado, limites e título dinâmico. Na segunda, use o apelido da conta vinculada à conversa, o modo, o modelo e o esforço como título de um único bloco de detalhes. Dentro dele, mostre tokens em 24h e variação semanal em linhas separadas. Se o formato for recusado, use spoiler somente nos valores medidos e preserve o apelido visível.

```text
🟢🔒 45% / 25% · Planejamento
👤 Estúdio · 🛠 Modelo-A · Alto
```

O círculo representa o saldo. O cadeado representa ocupação ou envio pendente sem execução confirmada. Durante a execução, substitua o cadeado pela engrenagem. Reutilize `pin_card` e `pin_state` de [private_menu.py](bot/private_menu.py) e `pin_metrics` de [prompt_usage.py](core/prompt_usage.py). Use um único botão contextual com um emoji e até nove caracteres de texto, como **💬 Abrir**, **🔄 Verificar** ou **🔓 Monitorar**. Evite repetir o estado no botão, pois o cabeçalho do Telegram pode cortar o rótulo. Abra histórico e confirmações em outro painel. Em tópicos, preserve `pin=True` na criação do fixado. Nunca inclua e-mail, trecho da conversa ou botão que execute um envio no fixado.

## Onde implementar

| Necessidade | Caminho existente |
| --- | --- |
| Painel privado com navegação | [desktop_panels.py](bot/desktop_panels.py) com `panel`. Use `body=` para a página original e `limits=True` para os detalhes de limites. |
| Aviso privado ou edição | [desktop_ui.py](bot/desktop_ui.py) com `send_panel`, `edit` e `styled`. Use [topic_import.py](bot/topic_import.py) como exemplo de atualização pelo ID. |
| Contas e limites | [conversation_accounts.py](bot/conversation_accounts.py), [desktop_usage.py](bot/desktop_usage.py) e [limit_cards.py](bot/limit_cards.py) montam os dados e o texto base. |
| Rich Text | [telegram_rich.py](bot/telegram_rich.py) concentra `content`, `panel_html`, `accounts_html`, `limits_html`, `rich_body` e o transporte. |
| Conversa e histórico em grupo | [topic.py](bot/topic.py) com `Topic.post` e [history_audit.py](bot/history_audit.py) para leitura verificada. Revalide grupo, tópico, vínculo e proteção antes de publicar, inclusive na alternativa textual. |

Ao renomear títulos ou mudar emojis, confira as condições de `content`, `accounts_html` e `limits_html`. Elas reconhecem textos específicos, como `👤 Minhas contas`, `5h · ` e `🎯 Meta de consumo semanal`. Uma troca de rótulo pode desativar a tabela ou esconder um aviso dentro de uma seção recolhida.

Use `literal` para valores dinâmicos e `inline` para os trechos já classificados. Preserve os offsets UTF-16 das entidades, inclusive junto de emojis. Não aplique Markdown geral ao texto do usuário nem injete conteúdo externo em atributos. Mensagens curtas podem continuar em texto simples.

Mantenha o mesmo destino, teclado e proteção de cópia nos dois formatos. Se a proteção mudou, envie uma nova mensagem conforme o fluxo existente. Deixe os auxiliares de transporte decidirem quando recorrer à alternativa textual. Um timeout, erro de permissão ou destino inválido não autoriza repetir um envio.

## Verificação antes de entregar

1. Confira o texto base e o HTML gerado com dados fictícios. Verifique nomes longos, acentos, emojis, `<`, `>`, `&`, saldos desconhecidos e prazos vencidos.
2. Em largura de celular, procure campos grudados, datas isoladas e tabelas largas. Confira a seção recolhida e expandida. O risco e a próxima ação devem permanecer visíveis.
3. Teste a primeira página, uma continuação e a última. Verifique se os títulos se repetem quando necessário, sem duplicar ou perder conteúdo.
4. Confira criação e edição, proteção de cópia, destino dos botões, falha de formato e timeout. Em grupos, teste também perda de permissão entre tentativas.
5. Confirme que o fixado permanece curto e com um botão, tanto no privado quanto no tópico. Nenhum painel aberto pelo botão deve substituir o fixado.

Na raiz do projeto, use um PowerShell de teste com o ambiente virtual preparado. O comando abaixo executa os [testes de apresentação](tests/test_telegram_presentation.py) sem enviar mensagens reais.

```powershell
$env:TELEGRAM_BOT_TOKEN = '123456:TEST'
$env:BOT_CODEX_HOME = Join-Path ([System.IO.Path]::GetTempPath()) ('telecode-tests-' + [guid]::NewGuid().ToString('N'))
.\.venv\Scripts\python.exe -B -m unittest discover -s tests -p 'test_telegram_presentation.py'
```

Para alterações na navegação, limites ou tópicos, execute também os testes correspondentes de [menu](tests/test_desktop_menu.py), [limites](tests/test_desktop_usage.py) e [grupos](tests/test_forum.py). Diferencie prévia local, transporte simulado e conferência visual no Telegram. Siga as [orientações do projeto](AGENTS.md) para a validação e a ativação.
