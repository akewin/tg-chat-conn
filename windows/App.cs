using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Threading;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Markup;
using System.Windows.Threading;
using Forms = System.Windows.Forms;

namespace Telecode {
    sealed partial class Shell {
        readonly Window window = (Window)XamlReader.Parse(Updates.Resource("screen"));
        readonly Forms.NotifyIcon tray = new Forms.NotifyIcon();
        readonly DispatcherTimer timer = new DispatcherTimer();
        readonly Forms.ToolStripMenuItem toggle = new Forms.ToolStripMenuItem();
        Profile profile;
        Worker worker;
        TaskCompletionSource<bool> stopping;
        bool locked, closing, ready, retry;
        DateTime checkAt = DateTime.UtcNow.AddMinutes(2);
        DateTime retryAt;
        string page;
        T Find<T>(string name) where T : class { return (T)window.FindName(name); }
        TextBlock Label(string name) { return Find<TextBlock>(name); }
        Button Btn(string name) { return Find<Button>(name); }
        CheckBox Box(string name) { return Find<CheckBox>(name); }
        void Bind(string name, Func<Task> handler) { Btn(name).Click += async (s,e) => await Run(handler); }
        void Say(string text) { Label("Status").Text = text; }
        void Open() { window.Show(); window.WindowState = WindowState.Normal; window.Activate(); }
        void Link(string destination) {
            try { Process.Start(new ProcessStartInfo("https://t.me/" + destination) { UseShellExecute = true }); }
            catch (Exception) { Say("Não foi possível abrir o Telegram. Confira seu navegador padrão."); }
        }
        bool Confirm(string text) {
            return MessageBox.Show(window, text, "Telecode AI", MessageBoxButton.YesNo,
                                   MessageBoxImage.Question, MessageBoxResult.No) == MessageBoxResult.Yes;
        }
        void Info(string text) { MessageBox.Show(window, text, "Telecode AI", MessageBoxButton.OK, MessageBoxImage.Information); }

        static readonly string[] Tabs = { "Home", "Accounts", "Charts", "Security", "Versions" };
        bool Dashboard { get { return Array.IndexOf(Tabs, page) >= 0; } }
        void Navigation() {
            foreach (string tab in Tabs) {
                Btn("Go" + tab).Click += async (s,e) => {
                    if (!Dashboard || locked || closing) return;
                    Show(tab);
                    if (tab == "Security") await Run(ReadHistory);
                    if (tab == "Charts") await Run(LoadChart);
                    if (tab == "Accounts") await Run(LoadAccounts);
                };
            }
        }
        void Show(string target) {
            page = target;
            foreach (FrameworkElement item in Find<Grid>("Pages").Children)
                item.Visibility = item.Name == page ? Visibility.Visible : Visibility.Collapsed;
            bool home = page == "Home";
            Find<ScrollViewer>("PageScroll").ScrollToTop();
            Label("Section").Text = Dashboard ? "PAINEL" : "CONFIGURAÇÃO";
            Find<StackPanel>("Menu").Visibility = Dashboard ? Visibility.Visible : Visibility.Collapsed;
            Label("Nav").Visibility = Dashboard ? Visibility.Collapsed : Visibility.Visible;
            foreach (string tab in Tabs) {
                var button = Btn("Go" + tab);
                bool selected = page == tab;
                button.Background = selected ? System.Windows.Media.Brushes.LightSeaGreen : System.Windows.Media.Brushes.Transparent;
                button.Foreground = selected ? System.Windows.Media.Brushes.Black : System.Windows.Media.Brushes.White;
            }
            Label("Nav").Text =
                (page == "Bot" ? "●" : "✓") + "   01   Seu bot\n" +
                (page == "Pair" ? "●" : page == "Bot" ? "○" : "✓") + "   02   Pareamento\n" +
                (page == "Project" ? "●" : "○") + "   03   Projeto";
            if (page == "Bot") Say("Você precisa do Telegram e do Codex Desktop conectado neste computador.");
            if (page == "Pair") {
                Label("BotName").Text = "@" + profile.Name;
                Say("Confirme apenas o vínculo que você iniciou.");
            }
            if (page == "Project") {
                Find<TextBox>("Folder").Text = profile.Project ?? "";
                Box("Input").IsChecked = profile.Input;
                Box("Startup").IsChecked = Profile.Startup;
                Box("Auto").IsChecked = profile.Auto;
                Box("Hooks").IsChecked = profile.Hooks;
                Btn("Cancel").Visibility = String.IsNullOrEmpty(profile.Project) ? Visibility.Collapsed : Visibility.Visible;
                Say("A leitura é o padrão. A conta ativa do Codex Desktop será preservada.");
            }
            if (page == "Accounts") Say("As alterações aguardam o bot ficar livre e pausam a conexão temporariamente.");
            if (page == "Security") ShowSecurity();
            if (page == "Versions") {
                var releases = Updates.Resource("changes").Replace("\r","").Split(new [] {"\n## "}, StringSplitOptions.None);
                var past = Find<StackPanel>("PastVersions");
                past.Children.Clear();
                for (int i=1; i<releases.Length; i++) {
                    var parts = releases[i].Trim().Split(new [] {'\n'}, 2);
                    string body = parts[1].Trim().Replace("- ", "• ").Replace("\n", "\n\n");
                    if (i==1) {
                        Label("LatestTitle").Text = parts[0];
                        Label("LatestBody").Text = body;
                    } else {
                        past.Children.Add(new Expander { Header=parts[0], Margin=new Thickness(8),
                            Content=new TextBlock {Text=body, TextWrapping=TextWrapping.Wrap, Margin=new Thickness(10)} });
                    }
                }
                Box("Automatic").IsChecked = profile.Auto;
                Label("Installed").Text = "Versão instalada · " + Updates.Current;
                Say("As preferências de atualização são salvas neste computador.");
            }
            if (home) {
                Label("Identity").Text = "@" + profile.Name + "    ·    " + (profile.Input ? "Envios com confirmação" : "Somente leitura");
                Label("Destination").Text = profile.Project;
                Label("Updates").Text = profile.Auto ? "Atualizações automáticas ativadas" : "Atualizações manuais";
                Say("Fechar esta janela mantém o aplicativo na bandeja do Windows.");
            }
            Refresh();
        }

        void Refresh() {
            string state = worker == null ? (retry ? "Aguardando reconexão" : "Bot parado") :
                            (ready ? "Bot conectado" : "Conectando…");
            if (Blocked) state = worker == null ? "Acesso bloqueado" : "Sessão expirada";
            if (page == "Security") RefreshSecurity();
            Label("State").Text = state;
            string text = worker == null ? "Iniciar bot" : "Parar bot";
            if (Blocked) text = "Abrir Segurança";
            Btn("Toggle").Content = toggle.Text = text;
            toggle.Enabled = Dashboard && !locked;
            tray.Text = "Telecode AI · " + state;
        }
        async Task Run(Func<Task> operation) {
            if (locked || closing) return;
            locked = true;
            Find<StackPanel>("Menu").IsEnabled = Find<Grid>("Pages").IsEnabled = false;
            Find<ProgressBar>("Working").Visibility = Visibility.Visible;
            Refresh();
            try { await operation(); }
            catch (Exception) { Say("Operação não concluída. Confira o acesso ao Windows, ao Codex e à rede."); }
            finally {
                locked = false;
                if (!closing) {
                    Find<StackPanel>("Menu").IsEnabled = Find<Grid>("Pages").IsEnabled = true;
                    Find<ProgressBar>("Working").Visibility = Visibility.Hidden;
                    Refresh();
                }
            }
        }

        void Explain(string code) {
            switch (code) {
                case "WEBHOOK": Say("Esse bot usa webhook. Crie um bot exclusivo no BotFather."); break;
                case "OTHER": Say("Já há um proprietário cadastrado. Volte ao bot original e revogue o vínculo."); break;
                case "EXPIRED": Say("Link expirado. Clique em Abrir Telegram para gerar outro."); break;
                case "CANCEL": Say("Pareamento cancelado."); break;
                case "CODEX": Say("Abra o Codex Desktop e confirme o login no App Server antes de repetir."); break;
                case "BUSY": Say("Há trabalho pendente. Aguarde e confira /status no Telegram."); break;
                case "DUPLICATE": Say("Outra instância já usa este bot. Encerre-a antes de continuar."); break;
                case "PROJECT": Say("Pasta indisponível ou redirecionada. Confira a configuração."); break;
                case "UNPAIRED": Show("Pair"); Say("Confirme de novo seu vínculo com o Telegram."); Open(); break;
                default: Say("Não foi possível conectar. Confira o token, o Codex Desktop e a conexão com a internet."); break;
            }
        }

        void SetupEvent(string result, Worker child) {
            string[] fields = result.Split('|');
            if (fields[0] == "BOT") profile.Name = fields[1];
            if (fields[0] == "LINK") {
                Say("No Telegram, toque em Iniciar. Aguardando por até dois minutos…");
                Link(profile.Name + "?start=" + fields[1]);
            }
            if (fields[0] == "CONFIRM") {
                Open();
                bool ok = Confirm("Autorizar exclusivamente este usuário do Telegram neste PC?\n\nID " +
                    fields[1] + "\nCodex · " + fields[2] + " · " + fields[3] +
                    "\n\nO histórico aberto e os alertas passarão pelo Telegram. Confira se os dados são seus.");
                child.Write(ok ? "YES" : "NO");
            }
        }

        async Task Import() {
            var hint = Profile.Suggestion();
            if (hint == null) {
                using (var dialog = new Forms.FolderBrowserDialog { ShowNewFolderButton = false }) {
                    dialog.Description = "Selecione a pasta confiável do Telecode AI que contém run.py e .env";
                    if (dialog.ShowDialog() != Forms.DialogResult.OK) return;
                    hint = new Profile { Source = dialog.SelectedPath };
                    dialog.Description = "Selecione o projeto original autorizado no Codex";
                    if (dialog.ShowDialog() != Forms.DialogResult.OK) return;
                    hint.Project = dialog.SelectedPath;
                    hint.Input = Confirm("O script usava --allow-input neste projeto?\n\n" + hint.Project +
                        "\n\nSim mantém envios confirmados e tópicos já autorizados. Não usa somente leitura.");
                }
            }
            Say("Verificando o pareamento, as contas e os envios pendentes…");
            var result = await Worker.Request(hint, "import", (line, child) => {
                if (!line.StartsWith("IMPORT|")) return;
                var parts = line.Split('|');
                Open();
                bool ok = Confirm("Transferir @" + parts[1] + " para o aplicativo Windows?\n\n" +
                    "Seu ID no Telegram deve ser " + parts[2] + "\nContas de limites · " + parts[3] +
                    "\nOrigem · " + hint.Source + "\nProjeto · " + hint.Project +
                    "\nModo · " + (hint.Input ? "Envios confirmados e tópicos" : "Somente leitura") +
                    "\n\nConfirme apenas se reconhecer todos os dados. O script perderá o vínculo. " +
                    "As permissões e os hooks atuais serão preservados.");
                child.Write(ok ? "YES" : "NO");
            });
            if (result == "IMPORTED" || result == "CLEANUP") {
                profile = Profile.Load();
                Find<PasswordBox>("Token").Clear();
                Show("Home");
                if (result == "CLEANUP") Info("Perfil transferido. Proteja a cópia residual data\\access_key.json.migrating na origem.");
                Start();
            } else if (result == "OCCUPIED") Say("Já existe um perfil ou vínculo no destino. Nenhum dado foi substituído.");
            else if (result == "FAILED" || result == "CHANGED")
                Say("Migração interrompida. Confira o projeto, a permissão, o vínculo e a rede. Repita a migração.");
            else if (result == "CANCEL") Say("Migração cancelada. Nenhuma alteração nesta tentativa.");
            else Explain(result);
        }

        async Task Verify() {
            profile.Token = Find<PasswordBox>("Token").Password.Trim();
            Say("Verificando o bot no Telegram…");
            string result = await Worker.Request(profile, "verify", SetupEvent);
            if (result.StartsWith("BOT|")) {
                Find<PasswordBox>("Token").Clear();
                Show("Pair");
            } else Explain(result);
        }
        async Task Pair() {
            Say("Preparando o vínculo…");
            string result = await Worker.Request(profile, "pair", SetupEvent);
            if (result != "PAIRED") { Explain(result); return; }
            profile.Save();
            Show("Project");
        }
        void Browse() {
            using (var dialog = new Forms.FolderBrowserDialog {
                Description = "Escolha a pasta do projeto autorizado no Codex", ShowNewFolderButton = false
            }) {
                if (dialog.ShowDialog() == Forms.DialogResult.OK) Find<TextBox>("Folder").Text = dialog.SelectedPath;
            }
        }

        async Task Save() {
            var folder = Find<TextBox>("Folder").Text.Trim();
            if (folder.Length < 4 || folder[1] != ':' || folder[2] != '\\' || !Directory.Exists(folder)
                || Path.GetPathRoot(folder) == folder) {
                Say("Selecione uma pasta de projeto local existente."); return;
            }
            folder = Path.GetFullPath(folder).TrimEnd('\\');
            bool hooks = Box("Hooks").IsChecked == true;
            if (profile.Hooks && (!hooks || folder != profile.Project)) {
                if (!Confirm("Remover somente a configuração de hooks criada por esta instalação para o projeto anterior?")) return;
                if (await Worker.Request(profile, "remove") != "REMOVED") {
                    Say("Hooks alterados ou indisponíveis. Revise a configuração local do Codex."); return;
                }
                profile.Hooks = false;
            }
            groupId = null;
            profile.Project = folder;
            profile.Input = Box("Input").IsChecked == true;
            profile.Auto = Box("Auto").IsChecked == true;
            if (hooks && !profile.Hooks && Confirm("Instalar os hooks PermissionRequest e PreToolUse no Codex?\n\n" +
                folder + "\n\nA integração é opcional. A configuração existente será preservada.")) {
                string result = await Worker.Request(profile, "hooks");
                profile.Hooks = result == "HOOKS";
                Info(profile.Hooks ? "Revise os dois hooks nas configurações do Codex." :
                    "Hooks não instalados. Confira se já há uma configuração no Codex. Os demais alertas continuam disponíveis.");
            }
            profile.Save();
            Profile.Startup = Box("Startup").IsChecked == true;
            Show("Home");
            Start();
        }

        void Start() {
            if (worker != null || !Dashboard) return;
            retry = false;
            ready = false;
            if (Blocked) { Refresh(); Say("Telegram bloqueado. Abra Segurança para liberar o acesso."); return; }
            worker = new Worker(profile, "run", null, new {
                level = profile.Protection, until = sessionEnd, pause = profile.PauseUntil,
                discard = profile.DiscardPending
            });
            Refresh();
            Say("Aguardando a conexão com o Telegram…");
            Watch(worker);
        }
        async void Watch(Worker child) {
            string result = "FAILED";
            try {
                result = await child.Read((line, sender) => {
                    if (line.StartsWith("PROMPT|", StringComparison.Ordinal) && line.Length < 4096)
                        Label("PromptLive").Text = new System.Web.Script.Serialization.JavaScriptSerializer().Deserialize<string>(line.Substring(7));
                    int surplus;
                    if (tray.Visible && line.StartsWith("SURPLUS|", StringComparison.Ordinal)
                        && Int32.TryParse(line.Substring(8), out surplus) && surplus >= 0 && surplus <= 10000)
                        tray.ShowBalloonTip(5000, "Telecode AI", String.Format(
                            "Sobra prevista de {0:0.##} pp da cota semanal no prazo. Confira as metas em Limites.",
                            surplus / 100.0), Forms.ToolTipIcon.Warning);
                    if (tray.Visible && line.StartsWith("OVERDUE|", StringComparison.Ordinal)
                        && Int32.TryParse(line.Substring(8), out surplus) && surplus >= 0 && surplus <= 10000)
                        tray.ShowBalloonTip(5000, "Telecode AI", String.Format(
                            "Prazo vencido com {0:0.##}% da cota semanal disponível. Confira a conta em Limites.",
                            surplus / 100.0), Forms.ToolTipIcon.Warning);
                    if (line == "SURPLUS" && tray.Visible)
                        tray.ShowBalloonTip(5000, "Telecode AI", "Risco de sobra semanal. Confira a meta por hora e o ritmo real em Limites.", Forms.ToolTipIcon.Warning);
                    if ((line == "RESERVED" || line == "RELEASED") && tray.Visible)
                        tray.ShowBalloonTip(5000, "Telecode AI · Reserva semanal",
                            (line == "RESERVED" ? "Saldo reservado." : "Saldo liberado.") +
                            " Confira a conta em Limites.", Forms.ToolTipIcon.Info);
                    if (line == "CAPACITY" && tray.Visible)
                        tray.ShowBalloonTip(5000, "Telecode AI", "Capacidade baixa. Confira os limites das contas.", Forms.ToolTipIcon.Warning);
                    if (line == "READY") {
                        ready = true;
                        if (profile.DiscardPending) {
                            profile.DiscardPending = false;
                            try { profile.Save(); } catch { profile.DiscardPending = true; }
                        }
                        Say("Bot ativo. Feche a janela para continuar usando a bandeja.");
                        Refresh();
                    }
                    if (line == "BUSY" && stopping != null) stopping.TrySetResult(false);
                });
            } catch (Exception) { result = "FAILED"; }
            child.Dispose();
            Label("PromptLive").Text = "Monitor pausado.";
            worker = null;
            ready = false;
            if (stopping != null) {
                stopping.TrySetResult(true);
                Say("Bot parado. Suas configurações foram preservadas.");
            } else {
                retry = result == "FAILED" || result == "READY";
                retryAt = DateTime.UtcNow.AddMinutes(2);
                Explain(result);
            }
            Refresh();
        }

        async Task<bool> Stop(bool quiet = false) {
            retry = false;
            if (worker == null) return true;
            if (!ready) { Open(); Say("Aguarde o fim da conexão para parar o bot."); return false; }
            stopping = new TaskCompletionSource<bool>(TaskCreationOptions.RunContinuationsAsynchronously);
            try {
                worker.Write("STOP");
                var completed = await Task.WhenAny(stopping.Task, Task.Delay(20000));
                if (completed == stopping.Task && await stopping.Task) return true;
                if (!quiet) { Explain("BUSY"); Open(); }
                return false;
            } finally { stopping = null; }
        }

        async Task Toggle() {
            if (Blocked) { Open(); Show("Security"); await ReadHistory(); }
            else if (worker == null) Start();
            else await Stop();
        }
        async Task Revoke() {
            if (!Confirm("Desvincular este Telegram, revogar o acesso e remover o token salvo neste computador?")) return;
            if (!await Stop()) return;
            if (profile.Hooks && await Worker.Request(profile, "remove") != "REMOVED")
                Info("O arquivo de hooks mudou. Revise-o nas configurações do Codex.");
            var r = await Worker.Request(profile, "unpair");
            if (r != "REMOVED" && r != "UNPAIRED") { Explain(r); return; }
            Profile.Startup = false;
            sessionEnd = 0;
            Profile.Forget();
            profile = new Profile { Auto = true };
            Show("Bot");
        }
        void Diagnostics() {
            string home = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), ".codex");
            Info("Telecode AI " + Updates.Current + "\n\n" +
                "Telegram · " + Label("State").Text + "\nProjeto · " +
                (Directory.Exists(profile.Project) ? "pasta acessível" : "pasta indisponível") +
                "\nCodex · " + (File.Exists(Path.Combine(home, @"packages\app-server-daemon\current\bin\codex.exe"))
                   ? "App Server instalado" : "App Server não encontrado") +
                "\nVS Code · " + (Directory.Exists(Path.Combine(Path.GetDirectoryName(home), @".vscode\extensions"))
                   ? "pasta de extensões detectada" : "não detectado") +
                "\nHooks · " + (profile.Hooks ? "configurados pelo aplicativo, confira a confiança no Codex" : profile.Migrated ? "externos preservados, confira no Codex" : "opcionais") +
                "\n\nO bot verifica a compatibilidade e a trava da conversa antes de cada envio.");
        }

        async Task Update(bool manual) {
            checkAt = DateTime.UtcNow.AddHours(12);
            bool resume = false;
            var label = Label("Result");
            try {
                label.Text = "Consultando versões assinadas…";
                var item = await Updates.Check();
                if (item == null) { label.Text = "Você está com a versão atual."; return; }
                label.Text = "Baixando versão " + item.Version + "…";
                var path = await Updates.Stage(item, Path.Combine(Profile.Root, "Updates"));
                bool wasRunning = worker != null;
                if (!await Stop()) {
                    checkAt = DateTime.UtcNow.AddMinutes(15);
                    label.Text = "Atualização adiada até o bot ficar livre."; return;
                }
                resume = wasRunning;
                using (var input = File.OpenRead(path)) {
                    item.Match(input);
                    Process.Start(new ProcessStartInfo(path,
                        "/VERYSILENT /NORESTART /SUPPRESSMSGBOXES /NOCLOSEAPPLICATIONS /AUTOUPDATE=1" +
                        (wasRunning ? "" : " /STAYSTOPPED=1")) {
                        UseShellExecute = false, WorkingDirectory = Path.GetDirectoryName(path)
                    });
                }
                Exit();
            } catch (FileNotFoundException) { label.Text = "Canal de atualização sem versão publicada."; }
            catch (Exception) {
                label.Text = "Atualização não aplicada. Verifique a rede e a assinatura da versão.";
                if (manual) Open();
            } finally {
                Label("Updates").Text = label.Text;
                if (resume && !closing && worker == null) Start();
            }
        }

        void Exit() {
            closing = true;
            timer.Stop();
            tray.Visible = false;
            tray.Dispose();
            Application.Current.Shutdown();
        }
#if TEST
        internal Shell(Profile demo) { LoadIcon(); Navigation(); BindAdmin(); BindSecurity(); profile = demo; Label("Version").Text = "Versão " + Updates.Current; }
        internal void TestNavigation() {
            Show("Home");
            foreach (var tab in new [] { "Accounts", "Security", "Versions", "Home" }) {
                Btn("Go" + tab).RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
                if (page != tab || !Dashboard || Find<StackPanel>(tab).Visibility != Visibility.Visible)
                    throw new InvalidDataException();
            }
        }
        internal FrameworkElement Preview(string target) {
            if (target == "Cycles" || target == "Limits" || target == "Topics" || target == "Models") {
                Show("Accounts");
                Find<TabControl>("ManageTabs").SelectedIndex = target == "Limits" ? 1 : target == "Models" ? 3 : target == "Cycles" ? 4 : 2;
            } else Show(target);
            if (target == "Security") ReadHistory().GetAwaiter().GetResult();
            if (target == "Topics") {
                Chats(false).GetAwaiter().GetResult();
                ChatBox.SelectAll();
                if (PickedChats().Length != 2 || !Btn("CreateTopic").IsEnabled || Btn("Attach").IsEnabled)
                    throw new InvalidDataException("Seleção de tópicos inválida");
            }
            if (target == "Models") {
                SearchModels(false).GetAwaiter().GetResult();
                ModelChats.SelectedIndex = 0;
                LoadModels().GetAwaiter().GetResult();
                if (!Btn("ModelSave").IsEnabled) throw new InvalidDataException("Modelo indisponível");
            }
            if (target == "Charts") {
                Label("PromptLive").Text = "Processando · 1min 48s · Modelo A · Alto\n153.740 tokens\nEntrada 145.320 · cache 132.000\nSaída 8.420 · raciocínio 5.210";
                LoadChart().GetAwaiter().GetResult();
                LoadDeliveryStats().GetAwaiter().GetResult();
                if (!Label("DeliveryStats").Text.Contains("P95"))
                    throw new InvalidDataException("Diagnóstico de entrega indisponível");
            }
            if (target == "Accounts") {
                LoadAccounts().GetAwaiter().GetResult();
                var list = ListBoxFor("AccountList");
                list.SelectedIndex = list.Items.Count - 1;
                if (!Selected("AccountList").archived || Btn("SelectPrivate").IsEnabled || Btn("Grant").IsEnabled ||
                    Btn("SaveDeadline").IsEnabled || (string)Btn("ArchiveAccount").Content != "Restaurar")
                    throw new InvalidDataException("Permissões de conta arquivada inválidas");
                list.SelectedIndex = 0;
            }
            if (target == "Accounts") Find<TabControl>("ManageTabs").SelectedIndex = 0;
            return (FrameworkElement)window.Content;
        }
#endif
        void LoadIcon() {
            var path = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "TelecodeAI.ico");
            var frames = new System.Windows.Media.Imaging.IconBitmapDecoder(new Uri(path),
                System.Windows.Media.Imaging.BitmapCreateOptions.PreservePixelFormat,
                System.Windows.Media.Imaging.BitmapCacheOption.OnLoad).Frames;
            var largest = frames[0];
            foreach (var frame in frames) if (frame.PixelWidth > largest.PixelWidth) largest = frame;
            window.Icon = largest;
            ((FrameworkElement)window.Content).DataContext = largest;
            tray.Icon = new System.Drawing.Icon(path, Forms.SystemInformation.SmallIconSize);
        }
        public Shell(bool hidden) {
            profile = Profile.Load();
            LoadIcon();
            Label("Version").Text = "Versão " + Updates.Current;
            var menu = new Forms.ContextMenuStrip();
            menu.Items.Add("Abrir Telecode AI", null, (s,e) => Open());
            toggle.Click += async (s,e) => await Run(Toggle);
            menu.Items.Add(toggle);
            menu.Items.Add("Buscar atualização", null, async (s,e) => {
                Open();
                if (Dashboard) { Show("Versions"); await Run(() => Update(true)); }
            });
            menu.Items.Add(new Forms.ToolStripSeparator());
            menu.Items.Add("Sair", null, async (s,e) => {
                if (locked) { Open(); return; }
                await Run(async () => { if (await Stop()) Exit(); });
            });
            tray.ContextMenuStrip = menu;
            tray.DoubleClick += (s,e) => Open();
            tray.Visible = true;
            window.Closing += (s,e) => { if (!closing) { e.Cancel = true; window.Hide(); } };
            Btn("Father").Click += (s,e) => Link("BotFather");
            Btn("Telegram").Click += (s,e) => Link(profile.Name);
            Btn("Browse").Click += (s,e) => Browse();
            Btn("Back").Click += (s,e) => Show("Bot");
            Btn("Cancel").Click += (s,e) => { Show("Home"); Start(); };
            Btn("Diagnostics").Click += (s,e) => Diagnostics();
            Bind("Import", Import);
            if (Profile.Suggestion() != null)
                Btn("Import").Content = "Configuração encontrada · Migrar para o aplicativo →";
            Bind("Verify", Verify);
            Bind("Connect", Pair);
            Bind("Save", Save);
            Bind("Toggle", Toggle);
            Bind("Revoke", Revoke);
            Navigation();
            BindAdmin();
            BindSecurity();
            Bind("CheckNow", () => Update(true));
            Bind("SaveAuto", () => {
                bool previous = profile.Auto;
                profile.Auto = Box("Automatic").IsChecked == true;
                try { profile.Save(); }
                catch { profile.Auto = previous; Box("Automatic").IsChecked = previous; throw; }
                Say(profile.Auto ? "Atualizações automáticas ativadas." : "Atualizações automáticas desativadas.");
                return Task.CompletedTask;
            });
            Bind("Update", () => { Show("Versions"); return Update(true); });
            Bind("Settings", async () => { if (await Stop()) Show("Project"); });
            timer.Interval = TimeSpan.FromSeconds(5);
            timer.Tick += async (s,e) => {
                if (!Dashboard || locked) return;
                if (page == "Security") RefreshSecurity();
                if (profile.PauseUntil > 0 && profile.PauseUntil <= Now) {
                    await Run(() => Resume(true));
                    return;
                }
                if (profile.Protection == 2 && sessionEnd > 0 && sessionEnd <= Now) {
                    await Run(EndSession);
                    return;
                }
                if (retry && DateTime.UtcNow >= retryAt) await Run(() => { Start(); return Task.CompletedTask; });
                if (profile.Auto && ready && DateTime.UtcNow >= checkAt) await Run(() => Update(false));
            };
            timer.Start();
            Show(String.IsNullOrEmpty(profile.Token) ? "Bot" : String.IsNullOrEmpty(profile.Project) ? "Project" : "Home");
            if (!hidden || !Dashboard) Open();
            if (page == "Home") window.Dispatcher.BeginInvoke((Action)Start);
        }

        public void Restore() { window.Dispatcher.BeginInvoke((Action)Open); }
    }

    static class Program {
        [STAThread]
        static int Main(string[] args) {
            try {
                if (args.Length == 1 && args[0] == "--uninstall") {
                    Profile.Startup = false;
                    var config = Profile.Load();
                    if (config.Hooks && Worker.Request(config, "remove").GetAwaiter().GetResult() == "REMOVED") {
                        config.Hooks = false;
                        config.Save();
                    }
                    return 0;
                }
                bool first;
                using (var mutex = new Mutex(true, @"Local\TelecodeAI.Windows", out first))
                using (var show = new EventWaitHandle(false, EventResetMode.AutoReset, @"Local\TelecodeAI.Show")) {
                    if (!first) { show.Set(); return 0; }
                    var app = new Application { ShutdownMode = ShutdownMode.OnExplicitShutdown };
                    var shell = new Shell(args.Length == 1 && args[0] == "--tray");
                    ThreadPool.RegisterWaitForSingleObject(show, (state, timeout) => shell.Restore(), null, -1, false);
                    return app.Run();
                }
            } catch (Exception) {
                if (args.Length == 1 && args[0] == "--uninstall") return 1;
                MessageBox.Show("Não foi possível iniciar o Telecode AI. Confira o perfil do Windows e a instalação.",
                                "Telecode AI", MessageBoxButton.OK, MessageBoxImage.Error);
                return 1;
            }
        }
    }
}
