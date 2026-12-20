# Consumo de 14 dias

> O painel usa as cotas das contas cadastradas e a telemetria das conversas locais do projeto configurado. Não mede cobrança ou faturamento. Confira também [prazos e prioridade](LIMITES.md#prazo-e-ritmo-por-conta).


## Eficiência por pedido

No fim do turno, abra o bloco de tokens no Telegram ou confira a medição no Windows. As medições contam atualizações distintas de uso, não necessariamente chamadas individuais ao modelo. As ações contam identificadores de ferramentas observados no turno. O painel mostra a origem do modelo e do esforço e indica divergências conhecidas. Se o par informado pela conversa divergir do padrão retomado e estiver indisponível, o envio é bloqueado até escolher outro par. Uma escolha explícita prevalece.

O histórico original continua sendo usado. Mudanças na conta, no contexto ou nas ferramentas podem afetar o cache. Na prioridade automática, um empate exato favorece a conta atual se foi a última usada pelo Telegram na conversa nos últimos dez minutos. Não há garantia de reaproveitamento. Nos gráficos de tokens, o rodapé informa separadamente o consumo medido dos ciclos de 5h das contas selecionadas no período, sem somá-lo ao projeto.

## Consumo por prompt

O acompanhamento usa os eventos de uso do Codex para o turno iniciado pelo Telecode AI. Durante o processamento, observe a mensagem de envio ou **Consumo** no Windows. No Windows, as medições intermediárias aparecem no máximo a cada cinco segundos. No Telegram, o [painel ao vivo](COMANDOS.md#acompanhamento-em-tempo-real) confere mudanças a cada três segundos e, depois dos primeiros 30 segundos, atualiza o relógio em intervalos de 15 segundos. O painel respeita as pausas solicitadas pelo Telegram. Pode haver apenas um evento no final. A linha de conclusão encerra a medição e o estado do pedido continua disponível em **/status**.

O total inclui entrada, contexto reapresentado e saída das chamadas observadas. Cache faz parte da entrada e raciocínio faz parte da saída. O contexto indica a proporção aproximada da janela da última chamada. Um aviso aparece no painel ao atingir um milhão de tokens, incluindo cache. A opção de acompanhamento em Permissões vale para o próximo turno e não apaga o histórico.

Os tokens de 24h usam o índice local da conversa em blocos por hora e as medições dos envios recentes do bot, sem somar duas vezes o mesmo turno. Pode haver atraso da indexação e diferença na hora de corte. O indicador semanal compara leituras da mesma conta e do mesmo ciclo antes e após envios medidos pelo bot. É a soma das quedas observadas, sujeita a arredondamento, atraso do provedor e atividade simultânea. O Codex não fornece a fração exata da cota semanal atribuída a um prompt. O indicador não converte tokens em percentual.

Em **/consumo → Prompts** ou **Consumo → Prompts**, veja os seis maiores turnos e a média das quatro combinações de modelo e esforço mais frequentes. Turnos de sessões sem criador autorizado só aparecem com a opção de atribuição sem títulos ativa. Nenhum texto de prompt é necessário. Os títulos dos chats ficam visíveis na imagem.

## Metas

Em **/consumo → Metas** ou **Consumo → Metas** no Windows, as barras azuis mostram a meta de consumo semanal e as verdes mostram o consumo real em pontos percentuais. Filtre por conta ou some as contas do filtro. Veja [como o ritmo é calculado](LIMITES.md#metas-de-consumo).

Cada intervalo usa a meta registrada no início, com o prazo vigente e a espera conhecida pelas 5h. O gráfico divide o consumo proporcionalmente quando um intervalo atravessa a meia-noite. Soma apenas intervalos comparáveis de até seis horas no mesmo ciclo, sem aumento do saldo e com tempo útil. O traço marca falta de comparação. A série começa após duas leituras válidas a partir da versão 1.10.0. As leituras anteriores continuam disponíveis para estimar o ritmo.

## Capacidade

No privado, escolha **/consumo → Capacidade**. No Windows, escolha **Consumo → Capacidade → Gerar gráfico**. Compare os saldos médios de 5h e semanais em 7 ou 14 dias. Cada dia usa a última amostra completa registrada por conta no horário do PC, inclusive consumo fora do projeto. A fração abaixo do dia indica a cobertura. Um traço marca dias sem dados. O filtro usa o cadastro atual. As barras mostram o saldo observado, sem reconstruir permissões antigas ou somar resets. Confira a [capacidade utilizável agora](LIMITES.md#capacidade-geral) no painel de limites.

## Gerar e guardar

- No Windows, abra **Consumo**, escolha gráfico, conta e período e clique em **Gerar gráfico**. **Salvar PNG** grava a imagem exibida na pasta que você escolher. Ao mudar um filtro, gere o gráfico novamente.
- No privado do Telegram, use **/consumo** ou **/limites → Gráficos de consumo**. Toque em um gráfico, no filtro de conta ou no período para gerar outra imagem. Cada envio é uma mensagem nova. Busque `#consumo` para localizar as anteriores enquanto estiverem disponíveis no Telegram.
- Para baixar ou encaminhar, permita a cópia em **/menu → Permissões** e use **Exportar PNG**. A exportação gera uma leitura nova em resolução integral. A permissão vale também para outras mensagens indicadas no painel de permissões. O gráfico de chats inclui títulos, por isso confira a imagem antes de compartilhar. As imagens exportadas e mensagens do Telegram seguem a retenção escolhida nesses destinos.

## O que é medido

O horário é o do computador. O período inclui hoje, ainda incompleto, e os 6 ou 13 dias anteriores. O cartão de entrada inclui cache. A taxa de cache é a parcela reutilizada da entrada. Os tokens de raciocínio são informativos e não são somados novamente ao total.

| Gráfico | Como interpretar |
|---|---|
| Modelo, Esforço, Modelo + esforço | Barras diárias por categoria. Com mais de seis categorias, as cinco maiores aparecem em destaque e as demais em Outros. N/D indica campo ausente ou inválido. |
| Semanas | Semana anterior inteira e semana atual até hoje, a partir de segunda. A variação compara os mesmos dias da semana, incluindo o dia atual em andamento e o dia equivalente anterior completo. Sem base positiva não há percentual. |
| Chats | Dez conversas com mais tokens. O percentual usa o total de tokens do filtro, incluindo chats fora do ranking. O Codex não confirma a parcela da cota semanal consumida por um chat. |
| Contas | Participação em tokens das contas identificadas e dos turnos sem atribuição. O filtro individual permanece disponível para todos os perfis. |
| Horários | Soma dos tokens por dia da semana e hora local. |
| Cotas | Últimos percentuais de saldo semanal e de 5h observados em cada dia. Inclui uso fora do projeto. Traço indica falta de leitura. |
| Ciclos | Percentual utilizado e saldo observado nos 30 minutos anteriores ao horário de renovação semanal já passado. São até oito observações finais, com a antecedência em minutos. Pode haver consumo posterior à última leitura. |

As contas são independentes pelo par usuário e espaço, inclusive quando têm o mesmo endereço. A categoria da assinatura não altera o cálculo. As leituras de cota vêm dos painéis e do monitor de alertas quando ativo. Não há consultas extras ao provedor para gerar uma imagem. As cotas antigas sem amostras não podem ser reconstruídas a partir de tokens.

## Atribuição por conta e turno

Abra **Consumo → Contas** no Windows ou **/consumo → Contas** no privado do Telegram. A barra representa a participação nos tokens do projeto. **Prompts** mostra a conta e a confiança nos seis maiores turnos do filtro. O filtro por conta inclui estimativas. **Sem atribuição** reúne os dados desconhecidos. A estimativa não muda os limites oficiais, os alertas ou a prioridade.

| Situação | Evidência |
| --- | --- |
| Confirmada | O Telecode verificou a identidade antes e depois da execução e guardou um recibo local para a conversa e o turno exatos. O recibo prevalece sobre estimativas. |
| Estimada | Um único perfil elegível corresponde ao ciclo semanal e aos saldos observados nos eventos do turno. A janela de 5h também é comparada quando disponível no mesmo ciclo. |
| Desconhecida | Faltam sinais ou permissões, há conflito, ou mais de uma conta é compatível. O consumo permanece no total. |

O Desktop, o CLI e o VS Code podem gravar eventos na mesma sessão local. A análise considera a execução de cada turno, sem inferir a conta pelo cliente, pelo criador ou pelo perfil que está ativo agora. O cruzamento compara a primeira e a última amostra válida com a medição mais próxima de cada conta no mesmo ciclo semanal, tolerando até 60 segundos de diferença no horário de renovação. Leituras separadas por até um minuto toleram três pontos percentuais de diferença. As demais precisam respeitar a direção do consumo com um ponto de tolerância. Outras contas e atividades simultâneas podem produzir coincidências. A indicação estimada pode mudar quando novas amostras chegam.

Para incluir também sessões sem criador autorizado, ative **Cobertura** e depois **/consumo → Atribuição sem títulos → Ativar atribuição** no privado. Essa segunda permissão é separada por pareamento e projeto e vale nos dois aplicativos. O índice utiliza identificadores criptográficos de turno, horários, modelos, esforço, tokens e amostras de cotas. Os títulos e textos dessas sessões continuam ocultos. Desativar o cruzamento descarta o índice ampliado e mantém a opção de totais anônimos. A mudança não remove gráficos exportados.

O índice antigo é reconstruído gradualmente dos arquivos locais na primeira consulta. Enquanto aparecer **Leitura parcial**, faltam dados. O gráfico de 14 dias inclui hoje e os 13 dias anteriores no horário local. Uma conta sem amostras históricas suficientes pode permanecer desconhecida mesmo após a leitura completa.

## Cobertura e privacidade

Por padrão, os tokens vêm dos registros locais de sessões raiz não arquivadas do projeto, com criador vinculado ao Desktop pareado ou autorizado para o projeto. No privado, use **/consumo → Cobertura** para incluir ou excluir os totais anônimos do projeto no Windows e no Telegram. A preferência é assinada e vale para o projeto e pareamento atuais. Ao excluir, o aplicativo descarta o índice ampliado. Imagens salvas anteriormente permanecem nos respectivos destinos.

Os totais anônimos incluem sessões locais sem criador identificado ou autorizado. O leitor verifica o projeto no índice e nos metadados da sessão, inclusive quando um caminho antigo resolve para a pasta atual. Só aceita o arquivo original da árvore de sessões com ID correspondente, inclusive nomes com um segundo UUID. Por padrão, soma por hora, modelo e esforço em **Sem atribuição**. Essas sessões sempre ficam fora do ranking de chats. A opção não concede acesso para abrir conversas ou executar turnos.

O índice do Codex é aberto em modo somente leitura. O leitor verifica o arquivo original, identifica modelo e esforço no contexto do turno e calcula diferenças dos contadores acumulados. Em início ou reinício do contador utiliza a última contagem individual válida. Contadores repetidos não são somados. A conta criadora não prova quem executou os turnos seguintes.

Novos turnos concluídos pelo Telecode AI podem ser atribuídos à conta verificada antes e depois da execução. O vínculo usa resumos criptográficos de identificadores técnicos, sem gravar o texto das conversas. O painel não acessa outras máquinas. Arquivos ausentes, sessões não verificáveis e trechos ainda em processamento podem deixar os totais parciais. O primeiro carregamento pode exigir mais de uma atualização.

O histórico estatístico local usa o arquivo de previsões assinado do pareamento. As leituras de cota usam intervalo mínimo de 15 minutos no mesmo ciclo. A indexação de tokens começa após um minuto e se repete a cada 15 minutos com o bot livre, além das consultas manuais. O leitor avança por blocos, com orçamento de 64 MiB em segundo plano e 256 MiB ao gerar gráficos. Os títulos são consultados apenas para apresentação. O índice estatístico conserva contagens por hora, modelo, esforço, identificadores opacos e posição de leitura. O descarte dos dados vencidos ocorre ao processar novamente a conta ou o projeto. O painel não apaga os arquivos originais do Codex.
