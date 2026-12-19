"""Sugestões exclusivas do proprietário e troca local da conta de um único vínculo."""
import asyncio
import logging
import time
import secrets
from types import SimpleNamespace

from telegram import BotCommandScopeChatMember, InlineKeyboardButton, InlineKeyboardMarkup

from core.command_names import command_ref, instructions
from bot.command_menus import clear, publish
from bot.i18n import GROUP_COMMANDS, preference
from bot.conversation_accounts import PRIORITY_INFO, PRIORITY_OFF, PRIORITY_ON, ranked_granted
from bot.desktop_panels import panel
from bot.desktop_ui import HOME, send_panel
from bot.selection import account_proof, snapshot
from core.desktop_rpc import DesktopError
from core.usage_profiles import verify_scope

logger = logging.getLogger(__name__)
STALE = "Vínculo alterado. Use /conta novamente na conversa de origem."


def registered_chats(gate, owner):
    from core.telegram_settings import preferences, forums
    from core.usage_profiles import scope_for
    try:
        return tuple(forums(preferences(gate, owner, scope_for(gate, owner))))
    except Exception:
        return ()  # Uma preferência ilegível nunca impede a revogação local.


async def unregister(bot, owner, chat):
    await clear(bot, BotCommandScopeChatMember(chat, owner))


async def register(forum, owner, group):
    # O chamador acabou de validar grupo, administrador e proprietário.
    language = preference(forum.gate, owner, forum.scope)
    key = (owner, forum.scope, group["chat"], group["key"], language)
    now = time.monotonic()
    if forum.menu_key == key and now < forum.menu_due:
        return forum.menu_ready
    forum.menu_key, forum.menu_due, forum.menu_ready = key, now + 90, False

    def check():
        verify_scope(forum.gate, owner, key[1])
        current = forum.binding(owner, group["key"])
        if current["chat"] != group["chat"] or current.get("migration"):
            raise DesktopError(instructions(STALE))

    try:
        async with asyncio.timeout(10):
            await publish(forum.bot, BotCommandScopeChatMember(group["chat"], owner),
                          GROUP_COMMANDS, language, check)
        if forum.menu_key == key:
            forum.menu_due, forum.menu_ready = now + 86400, True
            return True
    except Exception as exc:
        try:
            check()
        except DesktopError:
            await unregister(forum.bot, owner, group["chat"])
        logger.warning("Registro das sugestões pendente (%s)", type(exc).__name__)
    return False


def labels(forum, owner):
    return {account_proof(forum.desktop, owner, forum.scope, route): route
            for route in forum.desktop.routes(owner) if route.granted}


async def account(topic, context, query=None):
    forum, owner = topic.forum, topic.owner
    await forum.check(owner, topic.key)
    if forum.binding(owner, topic.key, topic.topic, topic.version).get("desktop_mode"):
        from bot.topic_mode import FIXED
        if query:
            return await query.answer(instructions(FIXED), show_alert=True)
        return await send_panel(forum.bot, instructions(FIXED), chat_id=topic.chat, message_thread_id=topic.destination,
                                protect_content=forum.protect(owner))
    if forum.desktop.exclusive(owner, topic.tid):
        return await forum.bot.send_message(chat_id=topic.chat, message_thread_id=topic.destination,
                                            protect_content=forum.protect(owner),
                                            text="🔒 Conversa exclusiva\nEsta conta é fixa, mesmo sem saldo.")
    args = ()
    if query:
        entry = getattr(topic, "account_menu", None)
        if (not entry or entry[0] != query.message.message_id or entry[1] < time.monotonic()
                or query.data not in entry[2]):
            return await query.answer(f"Use {command_ref('account')} novamente.")
        args = entry[2][query.data]
        topic.account_menu = None
        await query.answer()
        if args is None:
            return
    topic.account_menu = None
    topic.clear()

    async def render(_, __, text, buttons):
        await forum.check(owner, topic.key)
        actions, rows = {}, []
        for label, action in buttons:
            if action[0] != "group_account" and label != "Cancelar":
                continue
            forum.binding(owner, topic.key, topic.topic, topic.version)
            code = "topic:acct:" + secrets.token_hex(12)
            actions[code] = action[4:] if label != "Cancelar" else None
            rows.append([InlineKeyboardButton(label, callback_data=code)])
        message = await send_panel(forum.bot, text, chat_id=topic.chat, message_thread_id=topic.destination,
                                   protect_content=forum.protect(owner),
                                   reply_markup=InlineKeyboardMarkup(rows) if rows else None)
        if rows and message.chat_id == topic.chat and message.message_thread_id == topic.destination:
            topic.account_menu = message.message_id, time.monotonic() + 600, actions

    update = SimpleNamespace(effective_user=SimpleNamespace(id=owner))
    try:
        await choose(update, context, topic.chat, topic.topic, topic.version, *args, render=render)
    except (DesktopError, TimeoutError, OSError):
        await forum.check(owner, topic.key)
        forum.binding(owner, topic.key, topic.topic, topic.version)
        await render(None, None, f"🔒 Troca não confirmada\n\nConfira /status e abra {command_ref('account')} novamente.", [])


async def choose(update, context, chat, topic, version, page=0, route=None, confirmed=None, *, render=panel):
    from bot.forum import title_forum
    owner = update.effective_user.id
    if render is panel:
        context.user_data.pop("target", None)
    forum = context.bot_data["forum"].target(owner, chat)
    group = forum.load(owner)
    if not group or group["chat"] != chat:
        raise DesktopError(instructions(STALE))
    key = group["key"]
    await forum.check(owner, key)
    row = forum.binding(owner, key, topic, version)
    if row.get("desktop_mode"):
        from bot.topic_mode import FIXED
        raise DesktopError(instructions(FIXED))
    if row.get("recovery"):
        raise DesktopError("Recupere o histórico antes de trocar a conta.")
    old = row["saved"]
    if forum.desktop.exclusive(owner, old["thread_id"]):
        raise DesktopError("🔒 Conversa exclusiva. A conta não pode ser alterada.")
    routes = labels(forum, owner)
    current = routes.get(old["account"])
    available = [r for r in routes.values() if r != current]
    heading = (f"📁 {forum.desktop.project.name} · 🗂 {forum.group_name}" +
               ("" if group.get("plain") else f"\n💬 {forum.topic_name(topic) or 'Tópico vinculado'}") +
               "\n👤 Atual · " + (current.title if current else "Indisponível"))

    def action(*args):
        return ("group_account", chat, topic, version, *args)

    mode = ("exhausted" if row.get("exhausted") else "priority") if row.get("priority") else "fixed"
    if row.get("follow_global"):
        mode = "global"
    modes = {
        "fixed": (PRIORITY_OFF, "Usa esta conta até você trocar manualmente."),
        "priority": (PRIORITY_ON, "A cada pedido, escolhe a conta mais prioritária com saldo."),
        "exhausted": ("🔄 Trocar ao esgotar", "Só troca se o saldo de 5h ou semanal zerar."),
    }
    from core.conversation_routes import global_route
    from core.telegram_settings import global_account
    configured = global_account(forum.gate, owner, forum.scope)
    if mode == "global" or configured:
        try:
            target = global_route(forum.desktop, owner).title
        except DesktopError:
            target = "indisponível neste projeto"
        modes["global"] = ("🌐 Seguir global", f"Usa a conta definida no privado · {target}.")
    active = "📌 Conta fixa" if mode == "fixed" else modes[mode][0]
    heading += f"\n\n✅ Modo atual\n{active}\n{modes[mode][1]}"
    if route is None:
        ordered = await ranked_granted(context, forum, owner)
        forum.binding(owner, key, topic, version)
        available = [r for r in ordered if r != current]
        buttons = [(r.title, action(page, r)) for r in available[page*6:page*6+6]]
        if current and (not row.get("native_topic") or forum.desktop.isolated_topics):
            alternatives = []
            for value, (label, explanation) in modes.items():
                if value != mode:
                    heading += f"\n\n{label}\n{explanation}"
                    alternatives.append((label, action(page, value)))
            if not configured:
                heading += "\n\n🌐 Para seguir uma conta global, defina-a no privado em " + command_ref("accounts") + " → Opções de contas."
            buttons = alternatives + buttons
        if page:
            buttons.append(("Anteriores", action(page-1)))
        if (page+1)*6 < len(available):
            buttons.append(("Próximas", action(page+1)))
        hint = "👤 Contas por prioridade de uso" if available else "Nenhuma outra conta autorizada neste projeto."
        if available and row.get("priority"):
            hint += "\nEscolher uma conta ativa o modo fixo."
        if row.get("native_topic") and not forum.desktop.isolated_topics:
            hint += "\n🔒 A recuperação exige a sessão original. Prioridade automática indisponível."
        return await render(update, context, heading + "\n\n" + hint, buttons + [HOME])
    if route in ("priority", "fixed", "exhausted", "global"):
        if not current or mode == route:
            raise DesktopError(instructions(STALE))
        enabled = route != "fixed"
        if route == "global":
            target = global_route(forum.desktop, owner)
            if confirmed is None:
                return await render(update, context, heading + f"\n\n🌐 Seguir global · {target.title}\n"
                                    "Mudanças no privado valerão no próximo pedido. O contexto original poderá "
                                    "ser enviado à conta global autorizada neste projeto.",
                                    [("✅ Seguir global", action(page, route, (target, target.title))), ("Cancelar", ("home",))])
            if confirmed != (target, target.title):
                raise DesktopError(instructions(STALE))
            forum.set_priority(owner, key, topic, version, True, follow=True)
            return await render(update, context, f"🌐 Seguindo a conta global no próximo pedido · {target.title}", [HOME])
        if enabled and confirmed is None:
            info = (PRIORITY_INFO if route == "priority" else
                    "🔄 Ao esgotar o limite de 5h ou semanal, usar a conta autorizada mais prioritária com saldo.")
            return await render(update, context, heading + "\n\n" + info +
                                "\n\nO contexto original poderá ser enviado a outras contas autorizadas do projeto.",
                                [("✅ Ativar nesta conversa", action(page, route, True)), ("Cancelar", ("home",))])
        if enabled and confirmed is not True:
            raise DesktopError(instructions(STALE))
        forum.set_priority(owner, key, topic, version, enabled, exhausted=route == "exhausted")
        text = {"priority":"⚡ Prioridade automática ativa.", "exhausted":"🔄 Troca ao esgotar ativa.",
                "fixed":"📌 Esta conversa usará a conta atual."}[route]
        return await render(update, context, text + "\n👤 " + current.title, [HOME])
    if route not in available or available[available.index(route)].title != route.title:
        raise DesktopError(instructions(STALE))
    service = forum.desktop.topic_session(None)
    service.native_topic = row.get("native_topic")
    service.topic_origin = group["topics"][str(topic)].get("origin")
    await service.choose(owner, route, thread_id=old["thread_id"])
    view, title, _, _ = await service.history(owner, old["thread_id"], structured=True)
    saved = snapshot(service, owner, forum.scope, view)
    if any(saved[k] != old[k] for k in ("tree", "thread_id")):
        raise DesktopError("Não foi possível confirmar o histórico original. Conta mantida.")
    title = title_forum(title)
    if confirmed is None:
        return await render(update, context, heading + f"\n💬 {title}\n\nTrocar para {route.title}?\n"
                           "O próximo envio confirmado poderá compartilhar o histórico original com essa conta. "
                           "O privado e as outras conversas ficam como estão.",
                           [("✅ Confirmar troca", action(page, route, (saved, title))), ("Cancelar", ("home",))])
    if confirmed != (saved, title):
        raise DesktopError(instructions(STALE))
    selection = SimpleNamespace(user_data=dict(link=view, selected=view.thread_id))
    result = await forum.link(owner, selection, key, topic, saved, title, version, service=service)
    return await render(update, context, f"👤 {route.title}\n{result}", [HOME])
