"""Pareamento feito no PC. Nenhuma mensagem recebida habilita uma conta."""

import asyncio

from telegram import CopyTextButton, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ApplicationHandlerStop

from core.access_key import AccessGate
from core.telegram_settings import copy_allowed
from bot.i18n import canonical, select_isolated_language
from bot.private_menu import register_private, remove_private, saved_pin


async def authorize(update, context):
    user, chat = update.effective_user, update.effective_chat
    if (not user or user.is_bot or not chat or chat.type != "private" or chat.id != user.id
            or not (update.message or update.callback_query)):
        raise ApplicationHandlerStop

    gate = AccessGate()
    owner = gate.paired_user_id()
    command = ""
    if update.message and update.message.text:
        parts = update.message.text.split(maxsplit=1)
        if parts and parts[0].startswith("/"):
            username = getattr(context.bot, "username", None) if "@" in parts[0] else None
            command = canonical(parts[0], username)
            if command == "/":
                raise ApplicationHandlerStop
    if owner is not None and user.id != owner:
        raise ApplicationHandlerStop
    if command == "/id" or (owner is None and command == "/start"):
        await update.message.reply_text(
            f"🪪 <b>Seu ID do Telegram</b>\n\n<code>{user.id}</code>\n\n"
            + ("Esta conta já está pareada." if owner else "Copie o número e confirme no PC para liberar o acesso."),
            parse_mode="HTML", protect_content=False,
            reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton("Copiar ID", copy_text=CopyTextButton(text=str(user.id)))
            ]]))
        raise ApplicationHandlerStop
    if owner != user.id:
        raise ApplicationHandlerStop
    data = context.application.bot_data
    service = data.get("desktop")
    if command == "/lock":
        protect = not copy_allowed(gate, owner)
        pin = saved_pin(gate, owner)
        from bot.group_commands import registered_chats, unregister
        chats = registered_chats(gate, owner)
        gate.unpair()
        if "forum" in data:
            data["forum"].reset()
        for task in list(data.get("reply_tasks", ())):
            task.cancel()
        if service is not None and hasattr(type(service), "stop_worker"):
            await service.stop_worker()
        context.user_data.clear()
        data.pop("read_panels", None)
        data.pop("menu_scope", None)
        data.pop("commands_owner", None)
        for chat_id in chats:
            await unregister(context.bot, owner, chat_id)
        if "private_commands" in data:
            await remove_private(context.bot, owner, pin)
        await update.message.reply_text("🔐 <b>Acesso revogado</b>\n\nPara voltar, pareie novamente no PC.",
                                        parse_mode="HTML", protect_content=protect)
        raise ApplicationHandlerStop
    if command == "/unlock":
        try:
            await update.message.delete()
        except Exception:
            pass
        await context.bot.send_message(chat_id=user.id, text="🔐 O pareamento é feito no PC.\nNão envie chaves aqui.",
                                       protect_content=not copy_allowed(gate, owner))
        raise ApplicationHandlerStop
    if service is not None and "active_pin" in data:
        try:
            epoch = gate.usage_scope(owner)
        except ValueError:
            raise ApplicationHandlerStop from None
        if data.get("menu_scope", epoch) != epoch:
            # Pareamento refeito pelo PC enquanto o bot continuava aberto.
            context.user_data.clear()
            data.pop("read_panels", None)
            data.pop("commands_owner", None)
            for task in list(data.get("reply_tasks", ())):
                task.cancel()
            if hasattr(type(service), "stop_worker"):
                await service.stop_worker()
            service.selected = None
        data["menu_scope"] = epoch
    if command in ("/start", "/menu") and "private_commands" in data and data.get("commands_owner") != owner:
        data["commands_owner"] = await register_private(context.bot, gate, data["private_commands"])
    if service is None:
        select_isolated_language(gate, owner, user)
    context.application.bot_data["event_loop"] = asyncio.get_running_loop()
