"""Handlers de uso e limites."""

import logging
import asyncio
import uuid
import time
from telegram import Update
from telegram import InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ContextTypes
from core.command_names import command_ref
from config import Config
from core.usage_tracker import UsageTracker
from bot.keyboards import main_menu_keyboard

logger = logging.getLogger(__name__)
reset_in_progress = False


async def brief_usage(client):
    if client is None:
        return "⏱ 5h: indisponível"
    tracker = UsageTracker(app_server_client=client)
    try:
        return await asyncio.wait_for(asyncio.to_thread(tracker.format_brief_usage), timeout=5)
    except Exception:
        return "⏱ 5h: indisponível"


def _account_identity(client):
    account = client.read_account().get("account") or {}
    email = account.get("email")
    if not isinstance(email, str) or not email:
        raise ValueError(f"Não foi possível identificar a conta ChatGPT. Verifique {command_ref('accounts')}.")
    return email.casefold()


def _reset_keyboard(attempt_id=None):
    rows = []
    if attempt_id:
        rows.append([InlineKeyboardButton("🔄 Usar 1 renovação", callback_data=f"banked:use:{attempt_id}")])
    rows.append([InlineKeyboardButton("🔎 Atualizar saldo", callback_data="banked:show"),
                 InlineKeyboardButton("📊 Uso", callback_data="menu:usage")])
    return InlineKeyboardMarkup(rows)


async def _reply(update, text, markup=None):
    if update.callback_query:
        from bot.handlers.chat_handlers import safe_edit_text
        await safe_edit_text(update.callback_query, text, reply_markup=markup, parse_mode=None)
    else:
        await update.effective_message.reply_text(text, reply_markup=markup, parse_mode=None)


async def banked_reset_command(update, context, client):
    """Exibe renovações guardadas; apenas o botão de resgate consome uma."""
    if not Config.is_user_allowed(update.effective_user.id, update.effective_user.username):
        return
    try:
        identity = await asyncio.to_thread(_account_identity, client)
        data = await asyncio.to_thread(client.read_rate_limits)
        summary = data.get("rateLimitResetCredits") or {}
        count = summary.get("availableCount")
        text = f"🔄 Renovações guardadas\n👤 {identity}\n\nDisponíveis: {count if isinstance(count, int) else 'indisponível'}"
        attempt_id = None
        if isinstance(count, int) and count > 0:
            state = Config.load_state()
            attempts = state.setdefault("reset_attempts", {})
            # Reabrir após expirar o prazo reutiliza a chave original de resgate.
            attempt_id = next((key for key, value in attempts.items() if value["account"] == identity
                               and value["user_id"] == update.effective_user.id and not value.get("outcome")), None)
            if not attempt_id:
                attempt_id = str(uuid.uuid4())
                attempts[attempt_id] = {"account": identity, "user_id": update.effective_user.id}
                Config.save_state(state)
            text += "\n\nToque abaixo para consumir 1 renovação guardada e renovar as janelas elegíveis da conta."
            expiries = [row["expiresAt"] for row in summary.get("credits") or []
                        if row.get("status") == "available" and isinstance(row.get("expiresAt"), (int, float))]
            if expiries:
                hours = max(0, int((min(expiries) - time.time()) / 3600))
                text += f"\nPróximo vencimento informado: em {hours // 24}d {hours % 24}h."
        elif count == 0:
            text += "\nNenhuma renovação guardada disponível nesta conta."
        text += "\n\n" + UsageTracker.brief_usage(data)
        await _reply(update, text, _reset_keyboard(attempt_id))
    except Exception as exc:
        await _reply(update, f"Não foi possível consultar as renovações: {exc}", _reset_keyboard())


async def banked_reset_callback(update, context, client):
    global reset_in_progress
    query = update.callback_query
    await query.answer()
    if not Config.is_user_allowed(update.effective_user.id, update.effective_user.username):
        return
    if query.data == "banked:show":
        await banked_reset_command(update, context, client)
        return
    if reset_in_progress:
        await _reply(update, "⏳ Já há um resgate em andamento. Aguarde.")
        return
    attempt_id = query.data.removeprefix("banked:use:")
    state = Config.load_state()
    attempt = state.get("reset_attempts", {}).get(attempt_id)
    if not attempt or attempt["user_id"] != update.effective_user.id:
        await _reply(update, f"Abra {command_ref('bankedreset')} para consultar as renovações desta conta.", _reset_keyboard())
        return
    from bot.handlers.auth_handlers import account_change_in_progress
    if account_change_in_progress:
        await _reply(update, "Aguarde a ativação da conta antes de usar uma renovação.", _reset_keyboard())
        return
    reset_in_progress = True
    try:
        identity = await asyncio.to_thread(_account_identity, client)
        if identity != attempt["account"]:
            await _reply(update, f"A conta mudou. Abra {command_ref('bankedreset')} para usar uma renovação da conta atual.", _reset_keyboard())
            return
        outcome = attempt.get("outcome")
        if not outcome:
            result = await asyncio.to_thread(client.consume_reset_credit, attempt_id)
            outcome = result.get("outcome")
            if outcome not in ("reset", "alreadyRedeemed", "nothingToReset", "noCredit"):
                raise RuntimeError("Resposta desconhecida. Tente novamente com o mesmo botão.")
            state = Config.load_state()
            state["reset_attempts"][attempt_id]["outcome"] = outcome
            Config.save_state(state)
        messages = {"reset": "✅ Renovação aplicada.", "alreadyRedeemed": "✅ Esta renovação já foi aplicada.",
                    "nothingToReset": "Nenhuma janela elegível para renovar agora.", "noCredit": "Nenhuma renovação disponível."}
        # Consulta novamente o servidor sem presumir que o uso foi zerado.
        data = await asyncio.to_thread(client.read_rate_limits)
        summary = data.get("rateLimitResetCredits") or {}
        await _reply(update, messages[outcome] + f"\nRenovações disponíveis: {summary.get('availableCount', 'indisponível')}\n\n" + UsageTracker.brief_usage(data), _reset_keyboard())
    except Exception as exc:
        await _reply(update, f"Não foi possível concluir a consulta do resgate: {exc}\nTente novamente neste botão; a tentativa mantém a proteção contra consumo duplicado.", _reset_keyboard(attempt_id))
    finally:
        reset_in_progress = False

async def usage_command(update: Update, context: ContextTypes.DEFAULT_TYPE, app_server_client=None) -> None:
    """Exibe uso, limites e histórico de turnos."""
    user = update.effective_user
    if not Config.is_user_allowed(user.id, username=user.username):
        text = "⛔ Acesso negado. Este bot é privado."
        if update.callback_query:
            await update.callback_query.edit_message_text(text)
        else:
            await update.message.reply_text(text)
        return

    from bot.handlers.chat_handlers import account_manager
    tracker = UsageTracker(app_server_client=app_server_client, account_manager=account_manager)
    report = await asyncio.to_thread(tracker.format_usage_report)

    if update.callback_query:
        await update.callback_query.edit_message_text(
            report,
            reply_markup=main_menu_keyboard(),
            parse_mode=None
        )
    else:
        await update.message.reply_text(
            report,
            reply_markup=main_menu_keyboard(),
            parse_mode=None
        )
