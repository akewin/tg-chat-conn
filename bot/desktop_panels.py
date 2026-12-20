"""Navegação reutilizável e confirmações descartáveis do Desktop."""

import secrets
import time
from collections import OrderedDict

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Message
from telegram.error import BadRequest, TelegramError

from bot.desktop_ui import ACCOUNTS, CHATS, HELP, HOME, NAV, USAGE, quick_keys, styled
from bot.telegram_rich import content, edit_rich, reply_rich
from core.desktop_rpc import DesktopError
from core.telegram_settings import copy_allowed
from core.usage_profiles import scope_for

PAGE_TTL = 600
READ_TTL = 24 * 60 * 60
MAX_READ_PANELS = 32
_STATIC = {v: "nav:" + k for k, v in NAV.items()}
_PAIRS = {("🤖 Modelo", "⚡ Esforço"), (CHATS[0], ACCOUNTS[0]), (USAGE[0], HELP[0]), (CHATS[0], HOME[0]),
          (ACCOUNTS[0], HOME[0]), ("➕ Adicionar conta", "✏️ Apelidos"),
          ("➕ Adicionar conta", "⚙️ Opções de contas"), ("✏️ Apelidos", "🎯 Prazos de consumo"),
          ("🔄 Atualizar contas", USAGE[0]), ("🔔 Alertas do Desktop", "🧠 Acompanhamento"),
          ("➕ Novo tópico", "⚙️ Administrar grupo"), ("🔎 Pesquisar", "🎛 Filtros"), ("↗️ Abrir tópico", "🛠 Gerenciar vínculos"), ("⬅️ Anteriores", "➡️ Próximos"),
          ("Parte anterior", "Próxima parte"), ("Anteriores", "Próximas")}


def _binding(service, owner):
    try:
        route = getattr(service, "route", None)
        account = (route.tag, service.session) if route else service.selected
        return owner, scope_for(service.gate, owner), service.project, account
    except (AttributeError, DesktopError, ValueError, OSError):
        return None


def _remember(update, context, nonce, now, actions):
    # Não guardar rascunhos, confirmações, operações de conta ou permissões.
    safe = {i: action for i, action in enumerate(actions) if action[0] in ("list", "read")
            and action != ("list", None)}
    if not safe or any(a[0] in ("send", "send_reply", "review_draft", "release", "confirm_pc", "restore_pc") for a in actions):
        return
    bound = _binding(context.bot_data["desktop"], update.effective_user.id)
    if not bound:
        return
    cache = context.bot_data.setdefault("read_panels", OrderedDict())
    while cache and (len(cache) >= MAX_READ_PANELS or now - next(iter(cache.values()))[0] > READ_TTL):
        cache.popitem(last=False)
    cache[nonce] = now, bound, safe


def expire_panel(state, nonce):
    if state.get("panel", (None,))[0] == nonce:
        state.pop("panel", None)


def _keyboard(buttons, nonce):
    rows, previous = [], None
    for i, (label, action) in enumerate(buttons):
        callback = _STATIC.get(action) if len(action) == 1 or action == ("list", None) or action[0] == "order" else None
        if action[0] == "topic_url":
            _, chat, topic = action
            if type(chat) is not int or chat >= -10**12 or type(topic) is not int or topic <= 1:
                raise DesktopError("Destino de tópico inválido.")
            button = InlineKeyboardButton(label, url=f"https://t.me/c/{-chat - 10**12}/{topic}")
        else:
            button = InlineKeyboardButton(label, callback_data=callback or f"pc:{nonce}:{i}")
        pair = action[0] == "chart" and action[1] == "open" and i % 2 == 1 and previous
        if action[0] == "model" and action[-1] in ("quick-fixed", "quick-once"):
            pair = i % 2 == 1
        if pair or (previous, label) in _PAIRS:
            rows[-1].append(button)
            previous = None
        else:
            rows.append([button])
            previous = label
    return InlineKeyboardMarkup(rows) if rows else None


async def panel(update, context, text, buttons=(), *, body=None, limits=False):
    nonce, now = secrets.token_urlsafe(9), time.monotonic()
    actions = [value for _, value in buttons]
    context.user_data["panel"] = nonce, now, actions
    if actions and actions[0][0] in ("send", "send_reply", "review_draft"):
        from bot.private_draft import Draft
        draft = actions[0][-1]
        if isinstance(draft, Draft):
            import asyncio
            # O temporizador não captura nem o texto nem as ações de outro painel.
            asyncio.get_running_loop().call_later(
                max(0, PAGE_TTL - (now - draft.delivery.started)), expire_panel, context.user_data, nonce)
    _remember(update, context, nonce, now, actions)
    options = dict(reply_markup=_keyboard(buttons, nonce), **styled(text, body=body))
    html = content(text, body, limits=limits)
    query = update.callback_query
    protect = not copy_allowed(context.bot_data["desktop"].gate, update.effective_user.id)
    # Um toque no fixado abre um painel separado. Não converter o fixado
    # em histórico, pedido de autorização ou confirmação de um rascunho.
    # A edição mantém a proteção de origem. Uma mudança exige mensagem nova.
    if (query and not (isinstance(query.data, str) and query.data.startswith(("pin:", "alert:")))
            and getattr(query, "message", None) is not None
            and bool(getattr(query.message, "has_protected_content", None)) == protect):
        try:
            if not await edit_rich(query.message, html, options["reply_markup"]):
                await query.edit_message_text(text, **options)
            return query.message
        except BadRequest as exc:
            reason = str(exc).lower()
            if "message is not modified" in reason:
                return query.message
            if "message to edit not found" not in reason and "message can't be edited" not in reason:
                raise
    if sent := await reply_rich(update.effective_message, html, protect, options["reply_markup"]):
        return sent
    return await update.effective_message.reply_text(text, protect_content=protect, **options)


def _lookup(query, context, owner):
    if not isinstance(query.data, str):
        return
    parts = query.data.split(":")
    if len(parts) == 2 and parts[0] == "nav":
        return NAV.get(parts[1])
    if len(parts) == 2 and parts[0] == "pin":
        active = context.bot_data.get("active_pin")
        if active and active.accepts(owner, getattr(query, "message", None)):
            if parts[1] == "release":
                view = context.user_data.get("link")
                if view and view is active.release_view and context.user_data.get("selected") == view.thread_id:
                    return "free_pc", view
                return
            return NAV.get(parts[1])
        return
    if (len(parts) != 3 or parts[0] != "pc" or len(parts[2]) > 3
            or not parts[2].isascii() or not parts[2].isdigit()):
        return
    nonce, index, now = parts[1], int(parts[2]), time.monotonic()
    state = context.user_data.get("panel")
    if state and nonce == state[0] and now - state[1] <= PAGE_TTL and index < len(state[2]):
        return state[2][index]
    entry = context.bot_data.get("read_panels", {}).get(nonce)
    if entry and now - entry[0] <= READ_TTL and entry[1] == _binding(context.bot_data["desktop"], owner):
        return entry[2].get(index)


async def take_action(update, context):
    query = update.callback_query
    action = _lookup(query, context, update.effective_user.id)
    if not action:
        await query.answer("Este botão expirou. Abra o menu para continuar com dados atuais.", show_alert=True)
        if isinstance(getattr(query, "message", None), Message) and str(query.data).startswith("pc:"):
            try:
                await query.edit_message_reply_markup(reply_markup=quick_keys([
                    [("🏠 Menu principal", "home"), ("💬 Conversas", "chats")]]))
            except TelegramError:
                pass
        return
    if action != ("usage",):
        context.user_data.pop("panel", None)
        context.user_data.pop("target", None)
    context.user_data.pop("editing_deadline", None)
    context.user_data.pop("editing_alias", None)
    await query.answer()
    return action
