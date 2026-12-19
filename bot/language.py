"""Escolha local do idioma dos comandos. Válida apenas no privado pareado."""
import asyncio

from telegram.error import TelegramError

from bot.i18n import LANGUAGES, locale, preference, use_language
from bot.private_menu import register_private
from core.desktop_rpc import DesktopError
from core.telegram_settings import copy_allowed, isolated_epoch, isolated_language as isolated_choice, set_language
from core.usage_profiles import scope_for, verify_scope


async def _update_menus(context, gate, owner, scope):
    data = context.bot_data
    data["commands_owner"] = await register_private(context.bot, gate, data["private_commands"])
    ready = data["commands_owner"] == owner
    forum = data.get("forum")
    if forum:
        from bot.group_commands import register, registered_chats
        from bot.forum import inspect_group
        for chat in registered_chats(gate, owner):
            verify_scope(gate, owner, scope)
            try:
                target = forum.target(owner, chat)
                group = target.load(owner)
                if not group or group.get("migration"):
                    ready = False
                    continue
                await inspect_group(context.bot, owner, chat, plain=group.get("plain", False))
                if not await register(target, owner, group):
                    ready = False
            except (DesktopError, OSError, TelegramError, TimeoutError):
                ready = False
    return ready


async def language_panel(update, context, gate, value=None, expected=None):
    owner = update.effective_user.id
    isolated = "desktop" not in context.bot_data
    binding = isolated_epoch if isolated else scope_for
    scope = binding(gate, owner)
    if expected is not None:
        verify_scope(gate, owner, expected)
    if "desktop" in context.bot_data:
        context.user_data.pop("target", None)
    current = (isolated_choice if isolated else preference)(gate, owner, scope)
    ready = True
    valid = value in (*LANGUAGES, "auto")
    if valid and (value != current or context.bot_data.get("commands_owner") != owner):
        if value != current:
            (isolated_choice if isolated else set_language)(gate, owner, scope, value)
            current = value
        # Evitar prender a fila de atualizações quando houver muitos grupos.
        try:
            async with asyncio.timeout(15):
                ready = await _update_menus(context, gate, owner, scope)
        except TimeoutError:
            context.bot_data.pop("commands_owner", None)
            ready = False
    if binding(gate, owner) != scope:
        raise DesktopError("Pareamento alterado.")
    lang = locale(current, update.effective_user)
    use_language(lang)
    english = lang == "en"
    options = [("auto", "Automatic" if english else "Automático"), ("pt", "Português"), ("en", "English")]
    selected = dict(options)[current]
    if current == "auto":
        selected += " · " + dict(options)[lang]
    text = (f"🌐 Command language\n\n✓ {selected}\n\nSuggestions and help follow this setting. "
            "Both command languages always work. Other panels are still in Portuguese."
            if english else
            f"🌐 Idioma dos comandos\n\n✓ {selected}\n\nA escolha vale para sugestões e ajuda. "
            "Você pode digitar comandos nos dois idiomas. Os demais painéis continuam em português.")
    if not ready:
        text += ("\n\n⏳ Saved. Some suggestions are pending." if english else
                 "\n\n⏳ Idioma salvo. Algumas sugestões aguardam atualização.")
    if (value is not None and not valid) or "desktop" not in context.bot_data:
        text += ("\n\n/language pt · /language en · /language auto" if english else
                 "\n\n/idioma pt · /idioma en · /idioma auto")
    if "desktop" not in context.bot_data:
        from bot.desktop_ui import styled
        return await update.message.reply_text(text, protect_content=not copy_allowed(gate, owner), **styled(text))
    from bot.desktop_panels import panel
    from bot.desktop_ui import HOME
    buttons = [(("✓ " if code == current else "") + label, ("language", code, scope)) for code, label in options]
    return await panel(update, context, text, buttons + [HOME])


async def isolated_language(update, context):
    from core.access_key import AccessGate
    await language_panel(update, context, AccessGate(), " ".join(context.args).lower() or None)
