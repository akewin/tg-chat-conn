using System;
using System.Linq;
using System.IO;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Web.Script.Serialization;

namespace Telecode {
    public sealed class Choice {
        public bool cycle { get; set; }
        public bool exclusive { get; set; }
        public bool priority { get; set; }
        public bool canPrioritize { get; set; }
        public bool recovery { get; set; }
        public bool archived { get; set; }
        public bool linked { get; set; }
        public string id { get; set; }
        public string name { get; set; }
        public string refId { get; set; }
        public string mode { get; set; }
        public string reserveInfo { get; set; }
        public string reserveEnd { get; set; }
        public string deadline { get; set; }
        public string kind { get; set; }
        public string label { get; set; }
        public bool active { get; set; }
        public bool granted { get; set; }
        public string Title { get { return name + " · " + kind + (archived ? " · Arquivada" : ""); } }
    }
    public sealed class PaceData {
        public int? position { get; set; }
        public string color { get; set; }
        public string label { get; set; }
        public int windowLines { get; set; }
        public string warning { get; set; }
    }
    public sealed class PanelData {
        public string reserveInfo { get; set; }
        public bool reserveOn { get; set; }
        public int reservePercent { get; set; }
        public string forecast { get; set; }
        public bool hasForecast { get; set; }
        public string cycleHours { get; set; }
        public bool cycleManual { get; set; }
        public bool cycleEnabled { get; set; }
        public string cycleLog { get; set; }
        public string cycleDetails { get; set; }
        public int threshold { get; set; }
        public string summary { get; set; }
        public double[][] bars { get; set; }
        public string sync { get; set; }
        public string reverse { get; set; }
        public string importStatus { get; set; }
        public bool retryPending { get; set; }
        public bool paused { get; set; }
        public string syncId { get; set; }
        public string image { get; set; }
        public string revision { get; set; }
        public string message { get; set; }
        public string group { get; set; }
        public string cursor { get; set; }
        public bool linked { get; set; }
        public Choice[] groups { get; set; }
        public bool plain { get; set; }
        public string project { get; set; }
        public bool restoring { get; set; }
        public bool privateExclusive { get; set; }
        public bool privateReady { get; set; }
        public bool privatePriority { get; set; }
        public bool automatic { get; set; }
        public Choice[] rows { get; set; }
        public Choice[] archived { get; set; }
        public Choice[] topics { get; set; }
        public Choice[] browsers { get; set; }
        public Choice[] chats { get; set; }
        public int[] ranking { get; set; }
        public string[] limits { get; set; }
        public PaceData[] paces { get; set; }
    }
    sealed partial class Shell {
        PanelData panel;
        string cursor, quotaRevision, groupId;
        DateTime lastQuery;
        string[] rankedRefs = new string[0];
        const string PriorityConsent = "Sempre escolher a conta mais prioritária nesta conversa? A cada pedido, o histórico original poderá ser compartilhado com a conta autorizada exibida na confirmação. A conta pode mudar após cada resposta.";
        void RankAccounts() {
            var sorted = panel.rows.OrderBy(r => {
                int idx = Array.IndexOf(rankedRefs, r.refId);
                return idx < 0 ? Int32.MaxValue : idx;
            }).ToArray();
            foreach (string name in new [] {"AccountList", "TopicAccount", "ModelAccount"}) {
                var current = Selected(name);
                var list = name == "AccountList" ? sorted.Concat(panel.archived ?? new Choice[0]).ToArray() :
                    sorted.Where(r => r.granted).ToArray();
                var combo = ListBoxFor(name);
                if (combo.Items.Cast<Choice>().SequenceEqual(list)) continue;
                combo.ItemsSource = list;
                combo.SelectedItem = list.Contains(current) ? current : list.FirstOrDefault();
            }
        }
        bool loading;
        ComboBox ListBoxFor(string name) { return Find<ComboBox>(name); }
        Choice Selected(string name) { return ListBoxFor(name).SelectedItem as Choice; }
        string Input(string name) { return Find<TextBox>(name).Text.Trim(); }

        async Task<PanelData> Admin(string op, string value = "", Choice account = null, Choice chat = null, string modelQuery = null) {
#if TEST
            await Task.CompletedTask;
            if (op == "performance") return new PanelData { summary="Tempos · mediana e P95" };
            if (op == "chats") return new PanelData { chats = new [] {
                new Choice { id="one", name="Melhorias de desempenho" }, new Choice { id="two", name="Expedição" }
            }};
            if (op == "models") return new PanelData { cursor="demo",
                summary="Modelo A · Alto · 24h 153.740 tk · Δ7d ≈2%",
                rows=new [] {new Choice { id="demo/0", name="Modelo A · Alto" }} };
            if (op == "charts") return new PanelData {
                image = Convert.ToBase64String(File.ReadAllBytes(Path.Combine(AppDomain.CurrentDomain.BaseDirectory,"..","chart-0.png"))),
                rows = new [] { new Choice { refId="all", name="Todas as contas" } }
            };
            var demo = new Choice { name="Trabalho", mode="lead", deadline="24", kind="Business", id="a", granted=true, label="t***@example.org" };
            return new PanelData { rows=new []{demo,new Choice {name="Casa",kind="Pessoal",id="b"}},
                archived=new []{new Choice{name="Estudos",kind="Pessoal",id="c",archived=true}},
                topics=new []{new Choice{name="Tópico 7 · Trabalho",canPrioritize=true}}, privateReady=true, browsers=new []{new Choice{name="Edge"}},
                cycleHours="07:00 03:00 1234567", cycleDetails="Nenhuma conta autorizada para ciclos.",
                linked=true, restoring=true, group="-1001234567890", project="Exemplo",
                groups=new []{new Choice{id="-1001234567890", name="Projeto Exemplo"},new Choice{id="new",name="＋ Vincular outro grupo"}}, revision="demo",
                threshold=20, summary="📊 Capacidade geral\nLeituras · 2/2  ·  Usáveis no projeto · 1\n🟩 Usável agora  🟨 Bloqueado  ⬜ Consumido\n\n⏳ 5h · 65% livre · 35% consumido\n🟩🟩\n40% usável · 25% bloqueado\n\n📆 Semanal · 70% livre · 30% consumido\n🟩🟩\n45% usável · 25% bloqueado\n\n🎯 Metas de consumo semanal\npp = pontos percentuais · soma das cotas\nTodas · 2/2 com tempo útil\n3 pp/h · 72 pp/dia equivalentes\nPróximas 24h · 72 pp\nReal · 2 de 3 pp/h · 2/2 medidas\nSobra prevista nos prazos · 14 pp",
                bars=new [] {new double[]{40,25,35},new double[]{45,25,30}},
                paces=new [] { new PaceData { windowLines=5, position=3, color="yellow", label="0,75× · +16h" }, null },
                ranking=new [] {0,1}, limits=new []{"🟢 Disponível\n5h · 80% disponível · renova em 3h (15/12 09:00)\n▰▰▰▰▰▰▰▰▱▱\nSemanal · 90% disponível · renova em 3d (18/12 06:00)\n▰▰▰▰▰▰▰▰▰▱\nResets bancados · 0\n🎯 Prazo de consumo em 2d (17/12 06:00)\n📈 Ritmo observado · 71,1h para 100%","Limites indisponíveis"} };
#else
            var options = new { group=groupId,
                reverse=op=="sync" ? new []{"assist","auto","manual"}[ListBoxFor("ReverseMode").SelectedIndex] : null, query=op=="chats" ? (modelQuery ?? Input("ChatQuery")) : "",
                threads=op=="batch" ? PickedChats().Select(c=>c.id).ToArray() : null, refId=account == null ? null : account.refId,
                mode=new []{"off","fixed","lead"}[Math.Max(0,ListBoxFor("DeadlineMode").SelectedIndex)], op=op, value=value, revision=panel == null ? null : panel.revision,
                account=account == null ? null : account.id, thread=chat == null ? null : chat.id };
            using (var child = new Worker(profile, "admin", null, options)) {
                string result = await child.Read(null);
                if (result.StartsWith("NOTICE|")) { Info(result.Substring(7)); return null; }
                if (!result.StartsWith("DATA|")) { Info("Operação não confirmada. Verifique o cadastro e a conexão."); return null; }
                return new JavaScriptSerializer().Deserialize<PanelData>(result.Substring(5));
            }
#endif
        }
        void Fill(string name, Choice[] rows) {
            var box = ListBoxFor(name);
            box.ItemsSource = rows;
            box.SelectedIndex = rows.Length > 0 ? 0 : -1;
        }
        async Task LoadAccounts() {
            var previous = Selected("AccountList");
            loading = true;
            Label("Counts").Text = "Consultando cadastro local…";
            Find<TabControl>("ManageTabs").IsEnabled = false;
            try {
                panel = await Admin("panel");
                if (panel == null) { Label("Counts").Text = "Cadastro indisponível"; return; }
                var all = panel.rows.Concat(panel.archived ?? new Choice[0]).ToArray();
                Label("Counts").Text = "Ativas · " + panel.rows.Length + "      Com envio · " +
                    panel.rows.Count(x=>x.granted) + "      Arquivadas · " + (all.Length-panel.rows.Length);
                Fill("AccountList",all);
                Label("ReserveInfo").Text = panel.reserveInfo;
                Btn("ReserveToggle").Content = panel.reserveOn ? "Desativar reserva" : "Ativar reserva";
                Find<TextBox>("ReservePercent").Text = (panel.reservePercent > 0 ? panel.reservePercent : 3).ToString();
                Label("ForecastInfo").Text = panel.forecast ?? "Sem previsão ativa";
                Btn("ClearForecast").IsEnabled = panel.hasForecast;
                Find<TextBox>("ForecastTime").Clear();
                var hours = panel.cycleHours.Split(' ');
                Find<TextBox>("CycleStart").Text = hours[0];
                Find<TextBox>("CycleEnd").Text = hours[1];
                Find<TextBox>("CycleDays").Text = hours[2];
                int totalCycles = panel.rows.Count(x=>x.cycle);
                Label("CycleState").Text = (panel.cycleEnabled ? "Ativados" : "Pausados") + "   ·   " +
                    (totalCycles == 0 ? "Nenhuma conta incluída" : totalCycles == 1 ? "1 conta" : totalCycles + " contas");
                Label("CycleDetails").Text = panel.cycleDetails;
                Label("CycleLog").Text = panel.cycleLog;
                Label("CycleModeInfo").Text = panel.cycleManual ?
                    "Inclusão manual · escolha as novas contas na lista abaixo." :
                    "Inclusão automática · novas contas com envio autorizado entram na agenda.";
                Btn("CycleMode").Content = panel.cycleManual ? "Usar inclusão automática" : "Usar inclusão manual";
                Btn("CycleMode").IsEnabled = profile.Input;
                Btn("CyclePower").Content = panel.cycleEnabled ? "Pausar ciclos" : "Ativar ciclos";
                Btn("CyclePower").IsEnabled = profile.Input && (panel.cycleEnabled || panel.rows.Any(x=>x.cycle));
                Btn("CycleSave").IsEnabled = profile.Input;
                Fill("CycleAccount",panel.rows.Where(x=>x.granted).ToArray());
                CycleSelection();
                if (previous != null && all.Any(x=>x.id==previous.id))
                    ListBoxFor("AccountList").SelectedItem = all.First(x=>x.id==previous.id);
                Details();
                Fill("Browser",panel.browsers);
                Btn("Add").IsEnabled = panel.browsers.Length > 0;
                Btn("PrivatePriority").Visibility = panel.privateReady ? Visibility.Visible : Visibility.Collapsed;
                Btn("PrivatePriority").Content = panel.privatePriority ? "Desativar prioridade no privado" : "Prioridade automática no privado";
                Btn("Switch").Content = panel.automatic ? "Desativar troca automática" : "Ativar troca automática";
                Btn("Switch").IsEnabled = profile.Input;
                ListBoxFor("Threshold").SelectedIndex = panel.threshold/10;
                groupId = panel.linked ? panel.group : "new";
                Fill("GroupList",panel.groups);
                ListBoxFor("GroupList").SelectedItem = panel.groups.First(g=>g.id==groupId);
                Label("Topics").Text = "Projeto · " + panel.project;
                Label("TopicHelp").Text = !profile.Input ? "Habilite os envios em Meu bot → Configurar." :
                    !panel.linked ? "Informe o ID negativo de um grupo privado só com você e o bot. Você deve ser o dono. Autorize o bot a fixar mensagens e, se houver tópicos, a gerenciá-los." :
                    !panel.restoring ? "Ative a retomada automática para vincular conversas." :
                    panel.plain ? "Grupo sem tópicos. Vincule uma conversa deste projeto ao grupo inteiro." :
                    "Selecione a conta e a conversa deste projeto. O título e os saldos aparecerão no grupo.";
                Btn("CreateTopic").Content = panel.plain ? "Vincular conversa ao grupo" : "Criar tópico com o nome da conversa";
                Find<StackPanel>("ExistingTopic").Visibility = panel.plain ? Visibility.Collapsed : Visibility.Visible;
                Label("LinkedTopics").Text = panel.plain ? "Conversa do grupo" : "Tópicos vinculados";
                Btn("Detach").Content = panel.plain ? "Desvincular conversa" : "Desvincular tópico";
                Find<TextBox>("GroupId").Text = "";
                Find<TextBox>("GroupId").Visibility = panel.linked ? Visibility.Collapsed : Visibility.Visible;
                Find<TextBox>("GroupId").IsReadOnly = panel.linked;
                Btn("GroupAction").Content = panel.linked ? "Desvincular grupo" : "Vincular grupo";
                Btn("GroupAction").IsEnabled = panel.linked || profile.Input;
                Find<StackPanel>("TopicTools").Visibility = panel.linked ? Visibility.Visible : Visibility.Collapsed;
                Fill("TopicAccount",panel.rows.Where(r=>r.granted).ToArray());
                Fill("ModelAccount",panel.rows.Where(r=>r.granted).ToArray());
                ResetModels(true);
                Find<StackPanel>("SyncTools").Visibility = panel.plain ? Visibility.Collapsed : Visibility.Visible;
                var syncAccount = panel.rows.FirstOrDefault(r=>r.granted && r.id==panel.syncId);
                if (syncAccount != null) ListBoxFor("TopicAccount").SelectedItem = syncAccount;
                ListBoxFor("SyncMode").SelectedIndex = panel.sync=="auto" ? 1 : panel.sync=="manual" ? 2 : 0;
                ListBoxFor("ReverseMode").SelectedIndex = panel.reverse=="auto" ? 1 : panel.reverse=="manual" ? 2 : 0;
                Label("SyncLabel").Text = "Conta padrão · " + (syncAccount!=null ? syncAccount.Title :
                    panel.syncId!=null ? "Confira a autorização" : "Não definida");
                bool importing = !String.IsNullOrEmpty(panel.importStatus);
                Label("ImportStatus").Text = panel.importStatus ?? "";
                Btn("ImportAll").Content = panel.retryPending ? "Tentar apenas pendentes" : importing ? (panel.paused ? "Retomar" : "Pausar") : "Importar conversas existentes";
                Btn("ImportAll").IsEnabled = importing || (profile.Input && panel.restoring && syncAccount != null);
                Btn("ReserveImport").Visibility = panel.retryPending && profile.Input && panel.restoring ? Visibility.Visible : Visibility.Collapsed;
                Btn("SkipImport").Visibility = panel.paused ? Visibility.Visible : Visibility.Collapsed;
                Btn("CancelImport").Visibility = importing ? Visibility.Visible : Visibility.Collapsed;
                Btn("SaveSync").IsEnabled = profile.Input && panel.restoring;
                Fill("TopicList",panel.topics);
                ClearChats();
                Btn("Detach").IsEnabled = panel.topics.Length > 0;
                TopicActions();
                Btn("Chats").IsEnabled = Selected("TopicAccount") != null && profile.Input && panel.restoring;
                if (quotaRevision != panel.revision) Find<StackPanel>("QuotaRows").Children.Clear();
                Find<TabControl>("ManageTabs").IsEnabled = true;
                if (rankedRefs.Length > 0) RankAccounts();
                if (Find<TabControl>("ManageTabs").SelectedIndex == 1 ||
                    (panel.rows.Length > 1 && DateTime.UtcNow >= lastQuery.AddSeconds(60))) await Limits();
            } finally { loading = false; }
        }
        void Details() {
            var row = Selected("AccountList");
            bool managed = row != null && !String.IsNullOrEmpty(row.id);
            bool ok = managed && !row.archived;
            Btn("ArchiveAccount").IsEnabled = Btn("ForgetAccount").IsEnabled = managed;
            Btn("ArchiveAccount").Content = managed && row.archived ? "Restaurar" : "Arquivar";
            Find<TextBox>("Alias").IsEnabled = ok;
            Find<TextBox>("Deadline").IsEnabled = row != null && !row.archived;
            Label("Details").Text = row == null ? "Conecte uma conta abaixo." : row.label + "   ·   " +
                (row.archived ? "Arquivada · consultas e envio suspensos" : !ok ? "Servidor do Desktop" : row.active ? "Selecionada no privado" : row.granted ? "Envio autorizado" : "Somente limites");
            Find<TextBox>("Alias").Text = ok && !row.name.StartsWith("Conta ") ? row.name : "";
            Label("ReserveAccount").Text = row == null ? "Escolha uma conta" : row.Title + " · " + row.reserveInfo;
            Btn("ReserveIndividual").IsEnabled = Btn("ReserveInherit").IsEnabled = row != null && !row.archived;
            Btn("ReserveRelease").IsEnabled = row != null && !row.archived && !String.IsNullOrEmpty(row.reserveEnd);
            var mode = ListBoxFor("DeadlineMode");
            mode.SelectedIndex = row == null ? 0 : row.mode == "fixed" ? 1 : row.mode == "lead" ? 2 : 0;
            Find<TextBox>("Deadline").Text = row == null ? "" : row.deadline ?? "";
            mode.IsEnabled = Btn("SaveDeadline").IsEnabled = row != null && !row.archived;
            Btn("Rename").IsEnabled = ok;
            Btn("ExclusivePrivate").IsEnabled = ok && row.granted && panel.restoring && profile.Input;
            Btn("SelectPrivate").IsEnabled = Btn("ExclusivePrivate").IsEnabled && !panel.privateExclusive;
            Btn("Grant").IsEnabled = ok && (profile.Input || row.granted);
            Btn("Grant").Content = ok && row.granted ? "Revogar envio" : "Autorizar envio";
        }
        internal static DockPanel QuotaLine(string line) {
            // O WPF pode desenhar emojis em preto. Use o marcador do painel como chave.
            var color = Colors.SlateGray;
            foreach (var marker in new [] { "🟢", "🟠", "🔴", "⚪", "❄️" }) {
                if (!line.StartsWith(marker, StringComparison.Ordinal)) continue;
                if (marker == "❄️") color = Colors.SteelBlue;
                if (marker == "🟢") color = Color.FromRgb(0, 145, 97);
                if (marker == "🟠") color = Color.FromRgb(224, 112, 0);
                if (marker == "🔴") color = Color.FromRgb(210, 47, 66);
                line = line.Substring(marker.Length).TrimStart();
                break;
            }
            var row = new DockPanel { Margin = new Thickness(0,6,0,0) };
            row.Children.Add(new System.Windows.Shapes.Ellipse { Width=11, Height=11, Fill=new SolidColorBrush(color),
                VerticalAlignment=VerticalAlignment.Top, Margin=new Thickness(0,5,8,0) });
            row.Children.Add(new TextBlock { Text=line, TextWrapping=TextWrapping.Wrap,
                FontWeight=FontWeights.SemiBold, Foreground=Brushes.DarkSlateGray });
            return row;
        }
        internal static Border PaceLine(PaceData pace) {
            var color = pace.color == "green" ? Color.FromRgb(0,139,104) :
                        pace.color == "yellow" ? Color.FromRgb(223,164,12) :
                        pace.color == "orange" ? Color.FromRgb(228,107,15) :
                        pace.color == "red" ? Color.FromRgb(205,48,66) : Colors.SlateGray;
            var ink = new SolidColorBrush(color);
            var row = new WrapPanel();
            row.Children.Add(new TextBlock { Text="Ritmo semanal", Foreground=Brushes.DarkSlateGray,
                FontWeight=FontWeights.SemiBold, Margin=new Thickness(0,0,14,0), VerticalAlignment=VerticalAlignment.Center });
            if (pace.position.HasValue) {
                var scale = new Grid { Width=144, Height=22, Margin=new Thickness(0,0,14,0) };
                scale.Children.Add(new Border { Height=3, Margin=new Thickness(8,0,8,0),
                    Background=Brushes.LightSteelBlue, CornerRadius=new CornerRadius(2) });
                for (int tick=0; tick<9; tick++) {
                    scale.ColumnDefinitions.Add(new ColumnDefinition());
                    var mark = new Border { Width=2, Height=tick==4 ? 18 : 8,
                        Background=tick==4 ? Brushes.DarkSlateGray : Brushes.LightSteelBlue };
                    Grid.SetColumn(mark, tick);
                    scale.Children.Add(mark);
                }
                Grid.SetColumnSpan(scale.Children[0], 9);
                var dot = new System.Windows.Shapes.Ellipse { Width=15, Height=15, Fill=ink,
                    Stroke=Brushes.White, StrokeThickness=2 };
                Grid.SetColumn(dot, pace.position.Value);
                scale.Children.Add(dot);
                row.Children.Add(scale);
            } else {
                row.Children.Add(new System.Windows.Shapes.Ellipse { Width=10, Height=10, Fill=ink,
                    VerticalAlignment=VerticalAlignment.Center, Margin=new Thickness(0,0,6,0) });
            }
            row.Children.Add(new TextBlock { Text=pace.label, FontWeight=FontWeights.SemiBold,
                Foreground=Brushes.MidnightBlue, VerticalAlignment=VerticalAlignment.Center, TextWrapping=TextWrapping.Wrap });
            return new Border { Child=row, CornerRadius=new CornerRadius(6), Padding=new Thickness(10,6,10,6),
                Margin=new Thickness(0,8,0,8), Background=new SolidColorBrush(Color.FromRgb(239,245,251)),
                ToolTip="O centro marca a meta (1×) até o prazo da conta ou a renovação semanal.\n" +
                        "+ indica tempo extra necessário. − indica quanto antes o saldo pode acabar." };
        }
        internal static StackPanel AccountLimits(string title, string text, PaceData pace) {
            var body = new StackPanel();
            body.Children.Add(new TextBlock { Text=title, FontSize=16, FontWeight=FontWeights.SemiBold });
            var lines = text.Split('\n');
            body.Children.Add(QuotaLine(lines[0].TrimEnd()));
            int split = pace == null ? lines.Length : pace.windowLines;
            if (split > 1)
                body.Children.Add(new TextBlock { Text=String.Join("\n",lines.Skip(1).Take(split-1)),
                    TextWrapping=TextWrapping.Wrap, Foreground=Brushes.DarkSlateGray });
            if (pace != null) {
                body.Children.Add(PaceLine(pace));
                if (!String.IsNullOrEmpty(pace.warning))
                    body.Children.Add(new TextBlock { Text=pace.warning, TextWrapping=TextWrapping.Wrap,
                        Foreground=Brushes.Firebrick, FontWeight=FontWeights.SemiBold });
                if (split < lines.Length)
                    body.Children.Add(new TextBlock { Text=String.Join("\n",lines.Skip(split)),
                        TextWrapping=TextWrapping.Wrap, Foreground=Brushes.DarkSlateGray });
            }
            return body;
        }
        async Task Limits() {
            var rows = Find<StackPanel>("QuotaRows");
            if (panel == null) return;
            if (DateTime.UtcNow < lastQuery.AddSeconds(60)) {
                if (rows.Children.Count > 0 && quotaRevision == panel.revision) return;
                Say("Aguarde um minuto entre consultas de limites.");
                if (rows.Children.Count == 0) Label("QuotaTime").Text = "Aguarde um minuto e clique em Atualizar.";
                return;
            }
            lastQuery = DateTime.UtcNow;
            Label("QuotaTime").Text = "Consultando limites das contas…";
            var result = await Admin("limits");
            if (result == null || result.limits.Length != panel.rows.Length) {
                Label("QuotaTime").Text = "Sem atualização. Confira as sessões."; return;
            }
            rows.Children.Clear();
            quotaRevision = panel.revision;
            rankedRefs = result.ranking.Select(i => panel.rows[i].refId).ToArray();
            RankAccounts();
            if (!String.IsNullOrEmpty(result.summary)) {
                var card = new StackPanel();
                var colors = new [] {Brushes.SeaGreen, Brushes.Goldenrod, Brushes.LightSlateGray};
                int index = 0;
                foreach (string line in result.summary.Split('\n')) {
                    if (line.StartsWith("🟩 Usável")) {
                        var legend = new WrapPanel();
                        string[] keys = {"● Usável agora", "● Bloqueado", "● Consumido"};
                        for (int k=0;k<3;k++) legend.Children.Add(new TextBlock {Text=keys[k],
                            Margin=new Thickness(0,6,16,0), Foreground=colors[k], FontWeight=FontWeights.SemiBold});
                        card.Children.Add(legend);
                    } else if (line.StartsWith("🟩") || line.StartsWith("🟨") || line.StartsWith("⬜")) {
                        var bar = new Grid { Height=12, Margin=new Thickness(0,6,0,6) };
                        foreach(double value in result.bars[index++]) {
                            int k = bar.ColumnDefinitions.Count;
                            bar.ColumnDefinitions.Add(new ColumnDefinition {Width=new GridLength(value, GridUnitType.Star)});
                            var part = new Border { Background=colors[k] };
                            Grid.SetColumn(part,k);
                            bar.Children.Add(part);
                        }
                        card.Children.Add(bar);
                    } else {
                        bool title = line.StartsWith("🎯") || line.StartsWith("📊") || line.StartsWith("⏳") || line.StartsWith("📆") || line.StartsWith("📈");
                        card.Children.Add(new TextBlock {Text=line, TextWrapping=TextWrapping.Wrap, FontSize=title ? 16 : 14,
                            FontWeight=title ? FontWeights.SemiBold : FontWeights.Normal, Foreground=Brushes.DarkSlateGray});
                    }
                }
                rows.Children.Add(new Border { Style=(Style)window.FindResource("Card"), Child=card });
            }
            foreach (int i in result.ranking) {
                var body = AccountLimits(panel.rows[i].Title, result.limits[i], result.paces[i]);
                rows.Children.Add(new Border { Style=(Style)window.FindResource("Card"), Child=body });
            }
            Label("QuotaTime").Text = rows.Children.Count == 0 ? "Nenhuma conta cadastrada." :
                "Ordem de prioridade · Atualizado às " + DateTime.Now.ToString("HH:mm:ss");
        }
        ListBox ChatBox { get { return Find<ListBox>("ChatList"); } }
        Choice[] PickedChats() { return ChatBox.SelectedItems.Cast<Choice>().ToArray(); }
        void UpdatePicked() {
            var picked = PickedChats();
            bool plain = panel != null && panel.plain;
            bool valid = panel != null && picked.Length>0 && picked.Length <= (plain ? 1 : 5) &&
                (!plain || panel.topics.Length==0) && !picked.Any(c=>c.linked);
            Btn("Attach").IsEnabled = valid && picked.Length==1;
            Btn("CreateTopic").IsEnabled = valid;
            Btn("CreateTopic").Content = plain ? "Vincular conversa ao grupo" :
                (picked.Length>1 ? "Criar " + picked.Length + " tópicos" : "Criar tópico");
            Label("Picked").Text = picked.Any(c=>c.linked) ? "Retire as conversas já vinculadas (🔗)." :
                "Selecionadas · " + picked.Length + (plain ? "/1" : "/5") + "   ·   Clique para marcar ou desmarcar.";
        }
        void ClearChats() {
            cursor = "";
            ChatBox.ItemsSource = new Choice[0];
            UpdatePicked();
            Btn("More").Visibility = Visibility.Collapsed;
            Find<TextBox>("TopicId").Clear();
        }
        string modelCursor, modelProof;
        ListBox ModelChats { get { return Find<ListBox>("ModelChats"); } }
        void ResetModels(bool clear) {
            if (clear) {
                modelCursor = null;
                ModelChats.ItemsSource = new Choice[0];
            }
            modelProof = null;
            Btn("ModelMore").IsEnabled = !String.IsNullOrEmpty(modelCursor);
            Btn("ModelLoad").IsEnabled = ModelChats.SelectedItem != null;
            Btn("ModelSave").IsEnabled = false;
            Label("ModelInfo").Text = "Selecione uma conversa e consulte os modelos.";
            Fill("ModelPairs", new Choice[0]);
        }
        async Task SearchModels(bool more) {
            var account = Selected("ModelAccount");
            if (account == null) { Say("Escolha uma conta autorizada."); return; }
            var result = await Admin("chats",more ? modelCursor : "", account, null, Input("ModelQuery"));
            if (result == null) return;
            var old = ModelChats.ItemsSource as Choice[];
            ModelChats.ItemsSource = more ? old.Concat(result.chats).ToArray() : result.chats;
            modelCursor = result.cursor;
            ResetModels(false);
            if (ModelChats.Items.Count == 0) Say("Nenhuma conversa encontrada para esta conta.");
        }
        async Task LoadModels() {
            var chat = ModelChats.SelectedItem as Choice;
            if (chat == null) return;
            var result = await Admin("models","",Selected("ModelAccount"),chat);
            if (result == null || chat != ModelChats.SelectedItem) return;
            Label("ModelInfo").Text = result.summary;
            Fill("ModelPairs",result.rows);
            modelProof = result.cursor;
            Btn("ModelSave").IsEnabled = !String.IsNullOrEmpty(modelProof);
        }
        async Task SaveModel() {
            var chat = ModelChats.SelectedItem as Choice;
            var pair = Selected("ModelPairs");
            int mode = ListBoxFor("ModelMode").SelectedIndex;
            if (chat == null || modelProof == null || (mode != 2 && pair == null)) return;
            string value = mode == 2 ? modelProof + "/0/auto" : pair.id + (mode == 1 ? "/once" : "/fixed");
            await Change("model_save",value,Selected("ModelAccount"),chat,
                "Aplicar a " + chat.name + " · " + (mode == 2 ? "Padrão do Codex" : pair.name) + "?");
        }
        async Task Chats(bool more) {
            var result = await Admin("chats", more ? cursor : "", Selected("TopicAccount"));
            if (result == null) return;
            var picked = PickedChats();
            var previous = ChatBox.ItemsSource as Choice[];
            ChatBox.ItemsSource = more ? previous.Concat(result.chats).GroupBy(c=>c.id).Select(g=>g.First()).ToArray() : result.chats;
            if (more) foreach(var c in picked) ChatBox.SelectedItems.Add(c);
            if (more && result.chats.Length>0) ChatBox.ScrollIntoView(result.chats[0]);
            cursor = result.cursor;
            Btn("More").Visibility = String.IsNullOrEmpty(cursor) ? Visibility.Collapsed : Visibility.Visible;
            UpdatePicked();
            if (ChatBox.Items.Count == 0) Label("Picked").Text = "Nenhuma conversa encontrada neste projeto.";
        }
        void CycleSelection() {
            var row = Selected("CycleAccount");
            Btn("CycleToggle").IsEnabled = profile.Input && row != null;
            Btn("CycleToggle").Content = row != null && row.cycle ? "Retirar da agenda" : "Incluir na agenda";
        }
        const string CycleConsent = "\n\nEnvia OK automaticamente com GPT-6 Luna em esforço baixo, mesmo com o Windows bloqueado. Consome cota de 5h e semanal em sessão temporária.";
        async Task Change(string op, string value="", Choice account=null, Choice chat=null, string question=null) {
            if (question != null && !Confirm(question)) return;
            bool resume = worker != null;
            if (resume && !await Stop()) return;
            string feedback = null;
            try {
                Say(op=="add" ? "Conclua o login no PC e confirme o espaço. O bot aguardará o fim do cadastro." :
                    "Aguarde a conclusão e confira se há uma confirmação no PC.");
                var result = await Admin(op,value,account,chat);
                if (result != null) {
                    feedback = result.message;
                    if (op == "group") groupId = value;
                    if (op == "unlink") groupId = null;
                }
                if (result != null || op != "deadline") await LoadAccounts();
            } finally { if (resume && !closing) Start(); }
            if (feedback != null) {
                Say(feedback);
                if (feedback != "Alteração salva.") Info(feedback);
            }
        }
        byte[] chartPng;
        void ClearChart() {
            chartPng = null;
            Btn("SaveChart").IsEnabled = false;
            Find<Image>("ChartImage").Source = null;
        }
        async Task LoadChart() {
            ClearChart();
            int mode = ListBoxFor("ChartMode").SelectedIndex;
            var days = ListBoxFor("ChartDays");
            if (mode == 3) days.SelectedIndex = 0;
            days.Visibility = mode == 12 ? Visibility.Collapsed : Visibility.Visible;
            days.IsEnabled = mode != 3 && mode != 12;
            var selected = Selected("ChartAccount");
            Say("Lendo apenas estatísticas locais do projeto e saldos registrados…");
            var result = await Admin("charts", mode + (days.SelectedIndex == 1 ? "/7" : "/14"), selected);
            if (result == null) {
                Fill("ChartAccount", new Choice[0]);
                Say("Não foi possível carregar o consumo. Atualize o gráfico.");
                return;
            }
            Fill("ChartAccount",result.rows);
            if (selected != null)
                ListBoxFor("ChartAccount").SelectedItem = result.rows.FirstOrDefault(x=>x.refId==selected.refId);
            var png = Convert.FromBase64String(result.image);
            var image = new System.Windows.Media.Imaging.BitmapImage();
            using (var stream = new MemoryStream(png)) {
                image.BeginInit();
                image.CacheOption = System.Windows.Media.Imaging.BitmapCacheOption.OnLoad;
                image.StreamSource = stream;
                image.EndInit();
            }
            Find<Image>("ChartImage").Source = image;
            chartPng = png;
            Btn("SaveChart").IsEnabled = true;
            Say("O ranking inclui títulos de chats. Confira o conteúdo antes de compartilhar o PNG.");
        }
        async Task LoadDeliveryStats() {
            var stats = Label("DeliveryStats");
            stats.Text = "Consultando os últimos envios…";
            var result = await Admin("performance");
            stats.Text = result == null ? "Desempenho indisponível." : result.summary;
        }
        void BindCharts() {
            Bind("DrawChart",LoadChart);
            Bind("DeliveryRefresh",LoadDeliveryStats);
            foreach (string id in new []{"ChartAccount","ChartDays","ChartMode"})
                ListBoxFor(id).SelectionChanged += (s,e)=>{
                    if (locked || page != "Charts") return;
                    ClearChart();
                    var days = ListBoxFor("ChartDays");
                    days.Visibility = ListBoxFor("ChartMode").SelectedIndex == 12 ? Visibility.Collapsed : Visibility.Visible;
                    days.IsEnabled = ListBoxFor("ChartMode").SelectedIndex != 3 && ListBoxFor("ChartMode").SelectedIndex != 12;
                    if (!days.IsEnabled) days.SelectedIndex = 0;
                    Say("Clique em Gerar gráfico para aplicar os filtros.");
                };
            Btn("SaveChart").Click += (s,e)=>{
                if (chartPng == null || locked) return;
                var dialog = new Microsoft.Win32.SaveFileDialog {
                    FileName="Consumo-" + DateTime.Now.ToString("yyyy-MM-dd-HHmmss") + ".png",
                    Filter="Imagem PNG|*.png", AddExtension=true, OverwritePrompt=true };
                if (dialog.ShowDialog(window) == true) {
                    try { File.WriteAllBytes(dialog.FileName,chartPng); Say("Gráfico salvo em PNG."); }
                    catch (Exception) { Say("Não foi possível salvar. Confira a pasta de destino."); }
                }
            };
        }
        void TopicActions() {
            var topic = Selected("TopicList");
            bool pending = topic != null && topic.recovery;
            Btn("RecoverTopic").Visibility = pending ? Visibility.Visible : Visibility.Collapsed;
            Btn("RecoverTopic").IsEnabled = pending && profile.Input && panel.restoring;
            Btn("TopicPriority").IsEnabled = topic != null && topic.canPrioritize;
            Btn("TopicPriority").Content = topic != null && topic.priority ? "Manter conta atual" : "Sempre usar a mais prioritária";
            Btn("ExclusiveTopic").IsEnabled = !panel.plain && Selected("TopicAccount") != null && profile.Input && panel.restoring;
            Btn("Change").IsEnabled = topic != null && !topic.exclusive && !pending && Selected("TopicAccount") != null && profile.Input && panel.restoring;
        }
        void BindAdmin() {
            ListBoxFor("TopicList").SelectionChanged += (s,e) => { if (panel != null) TopicActions(); };
            BindCharts();
            ListBoxFor("DeadlineMode").SelectionChanged += (s,e)=>{
                int mode = ListBoxFor("DeadlineMode").SelectedIndex;
                var field = Find<TextBox>("Deadline");
                field.Clear();
                field.IsEnabled = mode > 0;
                Label("DeadlineHint").Text = mode == 1 ? "DD/MM/AAAA HH:MM · horário local do PC" :
                    mode == 2 ? "De 1 a 167 horas antes da renovação semanal" : "Sem antecipação. Salve para remover um prazo.";
            };
            Bind("ClearForecast",()=>Change("forecast_clear","",null,null,
                "Remover a previsão geral e manter os prazos individuais?"));
            Bind("ReserveToggle",()=>Change("reserve","toggle",null,null,panel.reserveOn ?
                "Desativar a reserva em todos os projetos?" :
                "Ativar a reserva em todos os projetos para contas atuais e futuras? " + panel.reserveInfo +
                "\nAs exceções individuais permanecem. Outros aplicativos ainda podem consumir o saldo."));
            Bind("ReserveDefault",()=>Change("reserve","set|"+Input("ReservePercent"),null,null,
                "Definir o padrão de "+Input("ReservePercent")+"% sem mudar as exceções individuais?"));
            Bind("ReserveIndividual",()=>Change("reserve","individual|"+Input("ReservePercent"),Selected("AccountList"),null,
                "Aplicar "+Input("ReservePercent")+"% a "+Selected("AccountList").Title+" e cancelar uma eventual liberação manual?"));
            Bind("ReserveInherit",()=>Change("reserve","inherit",Selected("AccountList"),null,
                "Voltar ao padrão e cancelar a liberação manual de "+Selected("AccountList").Title+"?"));
            Bind("ReserveRelease",()=>Change("reserve","release|"+Selected("AccountList").reserveEnd,Selected("AccountList"),null,
                "Liberar a reserva de "+Selected("AccountList").Title+" até a próxima renovação semanal?"));
            Bind("SaveForecast",async ()=>{
                var date = Input("ForecastTime");
                var margin = new []{0,30,60,120}[Math.Max(0,ListBoxFor("ForecastMargin").SelectedIndex)];
                var review = await Admin("forecast_preview", date+"|"+margin);
                if (review == null || String.IsNullOrEmpty(review.cursor)) return;
                await Change("forecast_set",review.cursor,null,null,
                    review.summary+"\n\nAplicar a todas as contas ativas, inclusive futuras, em todos os projetos?\n\n" +
                    "A previsão substitui a anterior e expira no horário informado. Prazos individuais anteriores prevalecem.");
            });
            Bind("SaveDeadline",()=>Change("deadline",Input("Deadline"),Selected("AccountList")));
            ListBoxFor("GroupList").SelectionChanged += async (s,e)=>{
                var selected = Selected("GroupList");
                if (loading || locked || selected == null || selected.id == groupId) return;
                groupId = selected.id;
                await Run(LoadAccounts);
            };
            ListBoxFor("AccountList").SelectionChanged += (s,e)=>Details();
            ListBoxFor("TopicAccount").SelectionChanged += (s,e)=>ClearChats();
            ChatBox.SelectionChanged += (s,e)=>UpdatePicked();
            Find<TextBox>("ChatQuery").TextChanged += (s,e)=>ClearChats();
            UpdatePicked();
            var tabs = Find<TabControl>("ManageTabs");
            tabs.SelectionChanged += async (s,e)=>{
                if (e.OriginalSource == tabs && !loading && panel != null && (tabs.SelectedIndex == 1 ||
                    (tabs.SelectedIndex >= 2 && panel.rows.Length > 1 && DateTime.UtcNow >= lastQuery.AddSeconds(60))))
                    await Run(Limits);
            };
            Bind("Reload",LoadAccounts);
            ListBoxFor("CycleAccount").SelectionChanged += (s,e)=>CycleSelection();
            Bind("CycleToggle",async ()=>{
                var row = Selected("CycleAccount");
                if (row != null) await Change(row.cycle ? "cycle_remove" : "cycle_add",account:row,
                    question:row.cycle ? "Retirar " + row.Title + " da agenda?" : "Incluir " + row.Title + "?" + CycleConsent);
            });
            Bind("CycleMode",()=>Change(panel.cycleManual ? "cycle_auto" : "cycle_manual",
                question:"Manter a seleção e o estado da agenda? " + (panel.cycleManual ?
                    "Novas contas autorizadas entrarão automaticamente." + CycleConsent :
                    "Você escolherá manualmente as novas contas.")));
            Bind("CyclePower",()=>Change(panel.cycleEnabled ? "cycle_pause" : "cycle_start",
                question:panel.cycleEnabled ? "Pausar ciclos?" : "Ativar ciclos nas contas selecionadas?\n" + Label("CycleModeInfo").Text + "\nAgenda " + panel.cycleHours + "?" + CycleConsent));
            Bind("CycleSave",()=>Change("cycle_hours",Input("CycleStart")+" "+Input("CycleEnd")+" "+Input("CycleDays"),
                question:"Aplicar os novos horários às contas autorizadas?" + CycleConsent));
            ListBoxFor("ModelAccount").SelectionChanged += (s,e)=>ResetModels(true);
            Find<TextBox>("ModelQuery").TextChanged += (s,e)=>ResetModels(true);
            ModelChats.SelectionChanged += (s,e)=>ResetModels(false);
            Bind("ModelSearch",()=>SearchModels(false));
            Bind("ModelMore",()=>SearchModels(true));
            Bind("ModelLoad",LoadModels);
            Bind("ModelSave",SaveModel);
            Bind("Chats",()=>Chats(false));
            Bind("More",()=>Chats(true));
            Bind("Add",()=>Change("add",Selected("Browser").id,null,null,
                "Conectar um espaço para limites? Reconectar o mesmo espaço substitui a sessão e exige nova autorização de envio. Se escolher copiar, o link privado substituirá a área de transferência."));
            Bind("Rename",()=>Change("rename",Input("Alias"),Selected("AccountList")));
            Bind("PrivatePriority",()=>Change("private_priority", "", null, null,
                panel.privatePriority ? null : "Conversa atual do privado. " + PriorityConsent));
            Bind("TopicPriority",()=>Change("topic_priority", Selected("TopicList").id, null, null,
                Selected("TopicList").priority ? null : Selected("TopicList").name + ". " + PriorityConsent));
            Bind("ExclusivePrivate",()=>Change("exclusive_private", "", Selected("AccountList"), null,
                "Criar ou abrir no privado a conversa exclusiva de " + Selected("AccountList").Title +
                "? A conta será fixa neste projeto. Nenhum prompt será enviado."));
            Bind("ExclusiveTopic",()=>Change("exclusive_topic", "", Selected("TopicAccount")));
            Bind("SelectPrivate",()=>Change("select","",Selected("AccountList"),null,
                "Usar " + Selected("AccountList").Title + " no privado? A próxima mensagem confirmada poderá compartilhar o contexto original da conversa com essa conta e espaço."));
            Bind("Grant",()=>Change("permission","",Selected("AccountList")));
            Bind("ArchiveAccount",()=>{
                var item = Selected("AccountList");
                return Change(item.archived ? "restore" : "archive","",item,null,item.archived ?
                    "Restaurar " + item.Title + " para consultar limites? O envio continuará desautorizado." :
                    "Arquivar " + item.Title + "? A sessão será mantida, as consultas serão suspensas e o envio será revogado em todos os projetos. Para voltar a enviar, será necessária nova autorização.");
            });
            Bind("ForgetAccount",()=>Change("remove","",Selected("AccountList"),null,
                "Remover a sessão de limites de " + Selected("AccountList").Title + "? Revogue os envios antes ou arquive a conta. Será necessário novo login para reconectar. O Desktop continuará conectado."));
            Bind("Switch",()=>Change("switch","",null,null,
                panel.automatic ? "Desativar a troca automática de conta?" : "Ativar a troca automática entre contas autorizadas quando o limite acabar?"));
            Bind("GroupAction",()=>Change(panel.linked ? "unlink" : "group",Input("GroupId"),null,null,
                panel.linked ? "Desvincular o grupo e todos os tópicos? As mensagens e fixados permanecerão no Telegram." : null));
            Bind("SaveThreshold",()=>Change("threshold",(ListBoxFor("Threshold").SelectedIndex*10).ToString()));
            Bind("ImportAll",()=>String.IsNullOrEmpty(panel.importStatus) ? Change("import") :
                Change("control", panel.retryPending ? "retry" : panel.paused ? "resume" : "pause"));
            Bind("ReserveImport",()=>Change("control","reserve",null,null,
                "Criar tópicos bloqueados para as pendências? Os títulos ficarão visíveis no grupo. O envio só será permitido após recuperar o histórico de cada conversa."));
            Bind("RecoverTopic",()=>Change("recover",Selected("TopicList").id,null,null,
                "Conferir o histórico original deste tópico e liberar o vínculo se a verificação for concluída? Nenhum pedido será enviado ao Codex."));
            Bind("SkipImport",()=>Change("control","skip"));
            Bind("CancelImport",()=>Change("control","cancel",null,null,"Cancelar a importação? Os tópicos criados serão mantidos."));
            Bind("SaveSync",()=>Change("sync",new []{"assist","auto","manual"}[ListBoxFor("SyncMode").SelectedIndex],Selected("TopicAccount")));
            Bind("CreateTopic",()=>PickedChats().Length>1 ? Change("batch","",Selected("TopicAccount")) :
                Change("create","",Selected("TopicAccount"),PickedChats().Single()));
            Bind("Attach",()=>Change("attach",Input("TopicId"),Selected("TopicAccount"),PickedChats().Single()));
            Bind("Change",()=>Change("change",Selected("TopicList").id,Selected("TopicAccount")));
            Bind("Detach",()=>Change("detach",Selected("TopicList").id,null,null,
                "Desvincular " + Selected("TopicList").name + "? As mensagens e fixados permanecerão no Telegram."));
        }
    }
}
