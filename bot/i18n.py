"""Catálogo de comandos. Identificadores internos estáveis, nomes públicos por idioma."""
from telegram import BotCommand

from core.telegram_settings import isolated_epoch, isolated_language, preferences
from core.command_names import DEFAULT, LANGUAGES, NAMES, aliases, canonical, locale, use_language


def select_isolated_language(gate, owner, user):
    lang = locale(isolated_language(gate, owner, isolated_epoch(gate, owner)), user)
    use_language(lang)
    return lang


def select_language(gate, owner, user=None, scope=None):
    from core.usage_profiles import scope_for
    scope = scope or scope_for(gate, owner)
    if user is not None and user.id == owner:
        gate.telegram_locale = (scope, locale("auto", user))
    return background_language(gate, scope, preferences(gate, owner, scope))


def background_language(gate, scope, settings):
    """Alertas e tarefas sem Update usam o último idioma recebido deste pareamento."""
    setting = settings.get("language", "auto")
    last = getattr(gate, "telegram_locale", None)
    lang = last[1] if setting == "auto" and isinstance(last, tuple) and last[0] == scope else locale(setting)
    use_language(lang)
    return lang


def preference(gate, owner, scope):
    return preferences(gate, owner, scope).get("language", "auto")


_COMMON = {
    "effort": ("⚡ Alterar esforço sem trocar o modelo", "⚡ Change reasoning effort only"),
    "model": ("🧠 Modelo e esforço da conversa", "🧠 Conversation model and reasoning effort"),
    "watch": ("🔔 Avisar quando a conversa ficar livre", "🔔 Notify me when this chat becomes available"),
    "unwatch": ("🔕 Parar de acompanhar esta conversa", "🔕 Stop watching this chat"),
    "release": ("🔓 Liberar envio da conversa no PC", "🔓 Release this chat on the PC"),
    "refresh": ("🔄 Atualizar conversa e disponibilidade", "🔄 Refresh the chat and availability"),
    "history": ("💬 Consultar histórico", "💬 View chat history"),
    "status": ("📊 Conversa, envio e limites da conta", "📊 Chat, request status and account limits"),
    "top3": ("🏆 Contas recomendadas para o projeto", "🏆 Recommended project accounts"),
    "usage": ("📊 Limites, renovações e resets", "📊 Usage limits, renewals and resets"),
    "accounts": ("👤 Gerenciar contas", "👤 Manage accounts"),
    "chats": ("💬 Escolher uma conversa", "💬 Choose a chat"),
    "language": ("🌐 Idioma dos comandos e da ajuda", "🌐 Language for commands and help"),
    "help": ("❔ Como usar o bot", "❔ How to use the bot"),
    "id": ("🪪 Consultar meu ID do Telegram", "🪪 Show my Telegram ID"),
    "lock": ("🔐 Revogar meu acesso a este bot", "🔐 Revoke my access to this bot"),
    "start": ("🏠 Abrir o menu inicial", "🏠 Open the main menu"),
    "menu": ("🏠 Menu principal", "🏠 Main menu"),
    "topics": ("🗂 Grupos privados e tópicos", "🗂 Private groups and topics"),
    "performance": ("⏱ Desempenho e entregas em 24h", "⏱ Performance and deliveries in 24h"),
    "consumption": ("📈 Histórico de tokens e gráficos", "📈 Token history and charts"),
    "cycles": ("⏱️ Ciclos automáticos de 5h", "⏱️ Automatic 5-hour cycles"),
    "resets": ("🔄 Histórico e avisos de resets", "🔄 Reset history and alerts"),
    "security": ("🛡 Nível de proteção e bloqueio", "🛡 Protection level and lock status"),
    "mode": ("🖥 Escolher executor isolado ou Desktop", "🖥 Choose isolated or Desktop execution"),
    "account": ("👤 Escolher a conta desta conversa", "👤 Choose the account for this chat"),
    "link": ("🔗 Solicitar vínculo no privado", "🔗 Request a link in the private chat"),
    "new": ("➕ Criar conversa ou tarefa", "➕ Create a chat or task"),
    "resume": ("▶️ Retomar conversa", "▶️ Resume a chat"),
    "stop": ("⏹ Parar tarefa atual", "⏹ Stop the current task"),
    "active": ("💬 Trocar de conversa ativa", "💬 Switch active chats"),
    "draft": ("📝 Revisar texto, fotos e áudios", "📝 Review text, photos and audio"),
    "send": ("📤 Abrir rascunho para enviar tudo junto", "📤 Open a draft to send everything together"),
    "voice": ("🎙 Enviar áudio ao Codex", "🎙 Send audio to Codex"),
    "queue": ("📥 Adicionar mensagem à fila", "📥 Queue a message"),
    "steer": ("🧭 Orientar tarefa em andamento", "🧭 Guide a running task"),
    "login": ("🔑 Gerar link de login do ChatGPT", "🔑 Create a ChatGPT login link"),
    "cancel_login": ("❌ Cancelar o login em andamento", "❌ Cancel the current login"),
    "projects": ("📁 Escolher projeto", "📁 Choose a project"),
    "cd": ("📂 Trocar pasta", "📂 Change folder"),
    "bankedreset": ("🎟 Consultar ou usar uma renovação guardada", "🎟 View or use a banked reset"),
}
DESKTOP_COMMANDS = ("menu", "chats", "accounts", "topics", "model", "effort", "status", "refresh", "history",
                    "usage", "top3", "consumption", "performance", "resets", "cycles", "watch", "unwatch", "release", "security",
                    "language", "help", "id", "lock")
GROUP_COMMANDS = ("mode", "watch", "unwatch", "release", "refresh", "history", "status",
                  "model", "effort", "usage", "account", "link", "help")
ISOLATED_COMMANDS = ("start", "draft", "send", "voice", "new", "resume", "chats", "stop", "active",
                     "model", "queue", "steer", "accounts", "login", "cancel_login", "projects",
                     "cd", "usage", "bankedreset", "language", "help", "id", "lock")
_GROUP = {
    "usage": ("🔋 Limites da conta vinculada", "🔋 Linked account limits"),
    "refresh": ("🔄 Atualizar conversa e fixado", "🔄 Refresh chat and pinned message"),
    "help": ("❓ Ajuda do grupo", "❓ Group help"),
}


def menu(keys, lang):
    index = LANGUAGES.index(lang)
    group = keys == GROUP_COMMANDS
    return [BotCommand(NAMES[lang][key], (_GROUP.get(key, _COMMON[key]) if group else _COMMON[key])[index])
            for key in keys]


def help_text(keys, lang):
    group = keys == GROUP_COMMANDS
    if group:
        intro = ("🗂 Group commands\n\nUse /link to request a link. Manage accounts and permissions in private."
                 if lang == "en" else
                 "🗂 Comandos do grupo\n\nUse /vincular para solicitar um vínculo. Gerencie contas e permissões no privado.")
    elif keys == ISOLATED_COMMANDS:
        intro = ("📖 Codex on Telegram\n\nStart with /new [request] or continue with /resume [id]. "
                 "Review your draft before sending.\n\nUse /cd <path> to change folders, /queue <request> "
                 "to queue work and /steer <instruction> to guide a running task."
                 if lang == "en" else
                 "📖 Codex no Telegram\n\nComece com /nova [pedido] ou continue com /retomar [id]. "
                 "Revise o rascunho antes de enviar.\n\nUse /pasta <caminho> para mudar de pasta, /fila <pedido> "
                 "para enfileirar um pedido e /orientar <instrução> para orientar a tarefa em andamento.")
    elif "release" in keys:
        intro = ("❔ Using Telecode AI\n\n👤 Choose an account in /accounts. Sign in on the PC and authorize the project."
                 "\n\n💬 Open the original chat in /chats. Check availability with /refresh. "
                 "If the PC is using it, check /release."
                 "\n\n🟢 Type your message, review the destination and confirm. Check /status before retrying."
                 "\n\n🗂 Use /topics to create topics and manage links. Open Permissions in /menu for copying and alerts."
                 if lang == "en" else
                 "❔ Como continuar no Telegram\n\n👤 Escolha a conta em /contas. Entre no PC e autorize o projeto."
                 "\n\n💬 Abra o histórico original em /conversas. Confira a disponibilidade em /atualizar. "
                 "Se o PC estiver usando a conversa, consulte /liberar."
                 "\n\n🟢 Digite a mensagem, confira o destino e confirme. Consulte /status antes de repetir."
                 "\n\n🗂 Use /topicos para criar tópicos e gerenciar vínculos. Configure cópia e alertas em /menu → Permissões.")
    else:
        intro = ("❔ Using Telecode AI\n\nChoose a chat with /chats. Use /refresh to see the latest turn."
                 if lang == "en" else
                 "❔ Como consultar uma conversa\n\nEscolha o histórico em /conversas. Use /atualizar para ver o último turno.")
    hint = ("Commands work in English and Portuguese." if lang == "en" else
            "Os comandos funcionam em português e inglês.")
    return "\n\n".join([intro, hint, *(f"/{c.command} · {c.description}" for c in menu(keys, lang))])
