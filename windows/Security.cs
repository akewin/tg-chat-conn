using System;
using System.IO;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows.Controls;
using Forms = System.Windows.Forms;

namespace Telecode {
    sealed partial class Shell {
        // A autorização restrita não sobrevive ao encerramento do aplicativo.
        long sessionEnd;
        static long Now { get { return DateTimeOffset.UtcNow.ToUnixTimeSeconds(); } }
        static string LocalTime(long when) {
            return DateTimeOffset.FromUnixTimeSeconds(when).LocalDateTime.ToString("dd/MM HH:mm:ss");
        }
        bool Blocked {
            get { return profile.PauseUntil != 0 || (profile.Protection == 2 && sessionEnd <= Now); }
        }
        static readonly string[] Levels = { "Padrão", "Protegido", "Restrito" };
        static readonly string[] LevelButtons = { "Standard", "Protected", "Strict" };
        void BindSecurity() {
            Bind("Pause15", () => Pause(15));
            Bind("Pause60", () => Pause(60));
            Bind("PauseManual", () => Pause(0));
            Bind("ResumeAccess", () => Resume(false));
            Bind("ReadAudit", ReadHistory);
            Bind("ApplyProtection", ApplyLevel);
            Bind("CleanLegacy", CleanLegacy);
            Bind("SaveMode", ChangeMode);
        }
        void ShowSecurity() {
            Find<RadioButton>(LevelButtons[profile.Protection]).IsChecked = true;
            Btn("CleanLegacy").IsEnabled = profile.Migrated;
            Say("Somente neste PC você pode liberar o acesso ou mudar o nível.");
        }
        void RefreshSecurity() {
            string state = profile.PauseUntil < 0 ? "Bloqueado até liberação" :
                profile.PauseUntil > 0 ? "Pausa até " + LocalTime(profile.PauseUntil) :
                Blocked ? "Aguardando liberação" :
                sessionEnd > 0 ? "Até " + LocalTime(sessionEnd) :
                worker == null ? "Bot parado" : ready ? "Conectado" : "Conectando…";
            Label("SecurityState").Text = Levels[profile.Protection] + "   ·   " + state;
            var show = System.Windows.Visibility.Visible;
            var hide = System.Windows.Visibility.Collapsed;
            Btn("ResumeAccess").Visibility = Blocked ? show : hide;
            Btn("ResumeAccess").IsEnabled = worker == null;
            Btn("Pause15").Visibility = Btn("Pause60").Visibility = Blocked || profile.Protection == 2 ? hide : show;
            Btn("PauseManual").Visibility = Blocked ? hide : show;
            Btn("ResumeAccess").Content = profile.Protection == 2 ? "Liberar por 15 min" : "Liberar no PC";
            Btn("Pause15").IsEnabled = Btn("Pause60").IsEnabled = profile.Protection != 2 && worker != null;
            Btn("PauseManual").IsEnabled = !Blocked;
        }
        async Task<string> SecurityRequest(string op, string root = null) {
            using (var child = new Worker(profile, "security", null, new { op = op, root = root }))
                return await child.Read(null);
        }
        async Task ChangeMode() {
            int level = Find<ComboBox>("ProjectMode").SelectedIndex;
            if (level < 0) return;
            bool postgres = level >= 2 && Find<CheckBox>("PostgresTests").IsChecked == true;
            if (level > 0 && !profile.Input) { Info("Habilite o envio em Meu bot → Configurar."); return; }
            if (!Confirm("Aplicar " + ModeNames[level] + " para todas as contas autorizadas em\n" + profile.Project +
                (level == 0 ? "\n\nAcesso a arquivos desativado." :
                 "\n\nO código lido pode ser enviado à conta do Codex e ao Telegram. A filtragem de segredos é parcial." +
                 (level == 3 ? "\n\nQuem controlar seu Telegram poderá aprovar testes, builds e commits com seus direitos no Windows, inclusive com a tela bloqueada. Scripts e hooks podem acessar arquivos e rede fora da pasta. No nível Restrito, comandos exigem confirmação no PC." : level == 2 ? " Edições aprovadas podem mudar código executável. Revise os arquivos antes de executá-los." : "")) +
                (postgres ? "\n\nPermitir testes com banco PostgreSQL temporário e senha descartável, após aprovação de cada execução." : "") +
                "\n\nConfirme apenas para projetos confiáveis.")) return;
            bool restart = worker != null;
            if (!await Stop()) return;
            try {
                SavePolicy(profile.Protection, profile.PauseUntil, true);
                using (var child = new Worker(profile, "security", null, new { op = "set_mode", level = level, postgres = postgres })) {
                    if (await child.Read(null) != "MODE|" + level) {
                        Info("Não foi possível confirmar o modo. Confira a pasta, o pareamento e a fila.");
                        return;
                    }
                }
                await ReadHistory();
                Say("Modo aplicado ao projeto.");
            } finally { if (restart) Start(); }
        }
        static readonly string[] ModeNames = { "Conversa", "Análise", "Desenvolvimento", "Desenvolvimento remoto" };
        async Task ReadHistory() {
            Label("ExecutionFolder").Text = profile.Project;
#if TEST
            string mode = "MODE|0";
#else
            string mode = await SecurityRequest("project_mode");
#endif
            Find<CheckBox>("PostgresTests").IsChecked = mode.EndsWith("|PG", StringComparison.Ordinal);
            if (mode.EndsWith("|PG", StringComparison.Ordinal)) mode = mode.Substring(0, mode.Length - 3);
            int level = Array.FindIndex(ModeNames, name => mode == "MODE|" + Array.IndexOf(ModeNames, name));
            Find<ComboBox>("ProjectMode").SelectedIndex = level;
            Label("ActiveMode").Text = level < 0 ? "Confira o acesso à pasta" : "Configurado · " + ModeNames[level];
            var events = Find<ListBox>("Events");
            events.ItemsSource = null;
            Label("AuditTotals").Text = "Auditoria indisponível";
#if TEST
            await Task.CompletedTask;
            string result = "AUDIT|[\"2 eventos · 1 recusa\",\"16/12  13:48:02    Privado · identidade confirmada\",\"16/12  13:25:17    Grupo · acesso recusado\"]";
#else
            string result = await SecurityRequest("history");
#endif
            if (!result.StartsWith("AUDIT|", StringComparison.Ordinal)) return;
            var rows = new JavaScriptSerializer().Deserialize<string[]>(result.Substring(6));
            Label("AuditTotals").Text = rows[0];
            events.ItemsSource = new ArraySegment<string>(rows, 1, rows.Length-1);
        }
        async Task Record(string op) {
            try {
                if (await SecurityRequest(op) != "RECORDED") throw new InvalidDataException();
                if (page == "Security") await ReadHistory();
            } catch { Say("Confira o estado do acesso. Auditoria indisponível."); }
        }
        void SavePolicy(int level, long pause, bool discard) {
            int old = profile.Protection;
            long before = profile.PauseUntil;
            bool pending = profile.DiscardPending;
            profile.Protection = level;
            profile.PauseUntil = pause;
            profile.DiscardPending = discard || pending;
            try { profile.Save(); }
            catch {
                profile.Protection = old;
                profile.PauseUntil = before;
                profile.DiscardPending = pending;
                throw;
            }
        }
#if TEST
        internal void TestProtection() {
            ReadHistory().GetAwaiter().GetResult();
            if (Find<ComboBox>("ProjectMode").Items.Count != 4 || Find<ComboBox>("ProjectMode").SelectedIndex != 0 ||
                !Label("ActiveMode").Text.Contains("Conversa")) throw new InvalidDataException("Modos do projeto");
            SavePolicy(1, Now+900, true);
            var reloaded = Profile.Load();
            if (!Blocked || !reloaded.DiscardPending || reloaded.Protection != 1 ||
                reloaded.PauseUntil <= Now) throw new InvalidDataException("Pausa não persistiu");
            SavePolicy(2, 0, true);
            if (!Blocked) throw new InvalidDataException("Sessão sem autorização");
            sessionEnd = Now+900;
            if (Blocked) throw new InvalidDataException("Sessão não liberada");
            sessionEnd = Now-1;
            if (!Blocked) throw new InvalidDataException("Sessão expirada");
            sessionEnd = 0;
            SavePolicy(0, -1, true);
            if (!Blocked) throw new InvalidDataException("Bloqueio manual");
            SavePolicy(0, 0, true);
            if (Blocked) throw new InvalidDataException("Liberação manual");
            Profile.Forget();
        }
#endif
        async Task ApplyLevel() {
            int level = Array.FindIndex(LevelButtons, id => Find<RadioButton>(id).IsChecked == true);
            if (level < 0 || level == profile.Protection) { Say("O nível selecionado já está ativo."); return; }
            if (!Confirm("Aplicar " + Levels[level] + " a todos os chats? O bot só será parado se estiver livre.\n\n" +
                (level == 2 ? "O acesso ficará bloqueado até a liberação no PC." :
                "Suas preferências anteriores continuam salvas. Confirmações pendentes serão descartadas."))) return;
            bool restart = worker != null;
            if (!await Stop()) return;
            SavePolicy(level, profile.PauseUntil, true);
            sessionEnd = 0;
            if (restart && !Blocked) Start();
            else Say("Nível aplicado. Confira o acesso antes de iniciar o bot.");
            await Record(new [] { "standard", "protected", "strict" }[level]);
        }
        async Task Pause(int minutes) {
            if (!Confirm("Bloquear o acesso de todos os chats e suspender os alertas? A fila do Telegram será descartada ao voltar. O pareamento será preservado.")) return;
            if (!await Stop()) return;
            SavePolicy(profile.Protection, minutes == 0 ? -1 : Now + 60*minutes, true);
            sessionEnd = 0;
            Say("Telegram bloqueado. O pareamento foi preservado.");
            await Record("pause");
        }
        async Task Resume(bool automatic) {
            if (worker != null || !Blocked) return;
            if (automatic && (profile.PauseUntil <= 0 || profile.PauseUntil > Now)) return;
            if (!automatic && !Confirm("Liberar o Telegram neste PC e descartar mensagens e botões pendentes?")) return;
            SavePolicy(profile.Protection, 0, true);
            if (profile.Protection == 2 && !automatic) sessionEnd = Now + 900;
            if (!Blocked) Start();
            await Record(sessionEnd > 0 ? "grant" : "resume");
        }
        async Task EndSession() {
            Refresh();
            if (worker != null && (!ready || !await Stop(true))) return;
            sessionEnd = 0;
            Say("Sessão expirada. Para continuar, libere o acesso em Segurança.");
            await Record("timeout");
        }
        async Task CleanLegacy() {
            using (var picker = new Forms.FolderBrowserDialog { Description = "Pasta antiga com run.py e .env" }) {
                if (picker.ShowDialog() != Forms.DialogResult.OK) return;
                string root = picker.SelectedPath;
                if (await SecurityRequest("check", root) != "VERIFIED") {
                    Info("Limpeza não autorizada. Verifique a origem da migração, a chave antiga e o pareamento. Se a chave já foi removida, não há nada a fazer.");
                    return;
                }
                if (!Confirm("Migração e pareamento conferidos. Remover somente TELEGRAM_BOT_TOKEN de\n" +
                    Path.Combine(root, ".env") + "?\n\nA chave permanece válida no aplicativo Windows.")) return;
                if (await SecurityRequest("clean", root) == "CLEANED") {
                    Say("Token antigo removido. As demais configurações foram preservadas.");
                    await ReadHistory();
                } else Info("Não foi possível confirmar a limpeza. Confira o arquivo local.");
            }
        }
    }
}
