"""Login pelo navegador e troca verificada de contas ChatGPT."""

import asyncio
import logging
import math

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ContextTypes

from core.command_names import command_ref
from config import Config
from core.account_manager import AccountManager
from core.login_session import extract_oauth_callback
from bot.keyboards import accounts_keyboard, main_menu_keyboard, path_hash

logger = logging.getLogger(__name__)
account_manager = AccountManager()
account_hash_map = {}
_auth_lock = asyncio.Lock()
account_change_in_progress = False


def get_email_by_hash(value):
    for account in account_manager.list_accounts():
        email = account.get("email", "")
        if path_hash(email) == value:
            return email
    return account_hash_map.get(value, "")


def _login_keyboard(info):
    login_id = info["login_id"]
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🌐 Entrar com ChatGPT", url=info["auth_url"])],
        [InlineKeyboardButton("✖ Cancelar login", callback_data=f"acc:cancel:{login_id}")],
        [InlineKeyboardButton("👥 Contas salvas", callback_data="acc:list")],
    ])


def _auth_error(error):
    suffix = "\nAs credenciais anteriores foram restauradas." if getattr(error, "previous_restored", False) else ""
    if "workspace routing discovery unauthorized (401)" in str(error).lower():
        return ("O Codex rejeitou a autenticação dessa conta (401). "
                f"Use {command_ref('login')} e autorize novamente a conta desejada. "
                "Se persistir após um login novo, verifique o acesso dessa conta no Codex/ChatGPT.") + suffix
    return str(error) + suffix


async def login_command(update: Update, context: ContextTypes.DEFAULT_TYPE, *, reuse_pending=False) -> None:
    user = update.effective_user
    if not Config.is_user_allowed(user.id, username=user.username):
        return
    async with _auth_lock:
        message = await update.effective_message.reply_text("⏳ Gerando seu link de login…", parse_mode=None)
        try:
            info = account_manager.get_pending_login_info() if reuse_pending else None
            if not info:
                info = await asyncio.to_thread(account_manager.start_login_flow)
            remaining_minutes = max(1, math.ceil(info.get("expires_in", 600) / 60))
            text = (
                "🔐 Entrar com ChatGPT\n\n"
                + info["auth_url"] + "\n\n"
                "1. Abra esse link e entre na conta ChatGPT desejada.\n"
                "2. Autorize o acesso.\n"
                "3. Responda aqui com a URL completa de retorno da autorização, com code= e state=.\n\n"
                "A página localhost/127.0.0.1 pode não abrir no celular. Copie mesmo assim a URL da barra de endereço.\n\n"
                "⏳ Aguardando sua URL de autorização para concluir o login.\n\n"
                "Para escolher outra conta se o navegador entrar automaticamente, abra o link em uma janela anônima.\n\n"
                f"Este link expira em cerca de {remaining_minutes} min. {command_ref('login')} gera outro; {command_ref('cancel_login')} cancela."
            )
            await message.edit_text(text, reply_markup=_login_keyboard(info), parse_mode=None,
                                    disable_web_page_preview=True)
        except Exception as error:
            # Um link não entregue não pode deixar um login ativo oculto.
            await asyncio.to_thread(account_manager.cancel_pending_login)
            logger.warning("Não foi possível entregar o link de login (%s)", type(error).__name__)
            await message.edit_text("❌ Não foi possível abrir o login. " + _auth_error(error)
                                    + f"\nTente {command_ref('login')} novamente.", parse_mode=None)


async def cancel_login_command(update, context):
    if not Config.is_user_allowed(update.effective_user.id, username=update.effective_user.username):
        return
    async with _auth_lock:
        cancelled = await asyncio.to_thread(account_manager.cancel_pending_login)
    await update.effective_message.reply_text(
        f"Login cancelado. Use {command_ref('login')} para gerar outro link." if cancelled else f"Não há login em andamento. Use {command_ref('login')} para entrar.",
        parse_mode=None)


async def accounts_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """A entrada Contas inicia o login por link e retorno de autorização."""
    await login_command(update, context, reuse_pending=True)


async def saved_accounts_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not Config.is_user_allowed(update.effective_user.id, username=update.effective_user.username):
        return
    accounts = account_manager.list_accounts()
    active = account_manager.get_active_account()
    active_email = active.get("email") if active else None
    for account in accounts:
        email = account.get("email", "")
        account_hash_map[path_hash(email)] = email
    text = ("👤 Contas ChatGPT\n\n"
            f"Conta ativa: {active_email or 'Nenhuma'}\n\n"
            "Adicione qualquer conta pelo botão Entrar com ChatGPT. "
            "Selecione uma conta salva para ativá-la quando as tarefas terminarem. "
            "As contas e conversas pertencem ao ambiente separado do bot.")
    if account_manager.has_pending_login:
        text += f"\n\nHá um link de login aberto. Cole a URL de retorno ou use {command_ref('cancel_login')}."
    keyboard = accounts_keyboard(accounts, active_email)
    if update.callback_query:
        await update.callback_query.edit_message_text(text, reply_markup=keyboard, parse_mode=None)
    else:
        await update.effective_message.reply_text(text, reply_markup=keyboard, parse_mode=None)


def _activation_blocked():
    from bot.handlers.chat_handlers import active_streams
    from bot.handlers.usage_handlers import reset_in_progress
    return bool(active_streams or reset_in_progress)


async def _activate(email, context, *, fresh_login=False):
    global account_change_in_progress
    if _activation_blocked():
        return False
    account_change_in_progress = True
    try:
        client = context.application.bot_data.get("app_server_client")
        await asyncio.to_thread(account_manager.activate_account, email, client, fresh_login=fresh_login)
        return True
    finally:
        account_change_in_progress = False


async def _finish_login(update, context, callback_text=None, login_id=None):
    async with _auth_lock:
        if login_id and login_id != account_manager.pending_login_id:
            await update.effective_message.reply_text(f"Este botão é de um login antigo ou expirado. Use {command_ref('login')}.", parse_mode=None)
            return
        message = await update.effective_message.reply_text("🔄 Confirmando a autorização…", parse_mode=None)
        try:
            result = await asyncio.to_thread(account_manager.process_callback, callback_text)
        except Exception as error:
            logger.warning("Não foi possível concluir o login (%s)", type(error).__name__)
            await message.edit_text("❌ " + _auth_error(error), parse_mode=None)
            return
        email = result["email"]
        try:
            activated = await _activate(email, context, fresh_login=True)
        except Exception as error:
            logger.warning("Não foi possível ativar a conta autorizada (%s)", type(error).__name__)
            await message.edit_text(
                f"A conta {email} foi salva, mas o Codex não confirmou a ativação.\n"
                + _auth_error(error) + f"\nVeja {command_ref('accounts')}.",
                reply_markup=main_menu_keyboard(), parse_mode=None)
            return
        text = (f"✅ Login concluído. Conta ativa: {email}\nUse {command_ref('accounts')} para entrar em outra conta ou abrir Contas salvas."
                if activated else f"✅ Conta {email} salva.\nAguarde as tarefas terminarem e ative-a em {command_ref('accounts')} → Contas salvas.")
        await message.edit_text(text, reply_markup=main_menu_keyboard(), parse_mode=None)


async def handle_oauth_callback_input(update: Update, context: ContextTypes.DEFAULT_TYPE, text: str) -> bool:
    callback = extract_oauth_callback(text)
    if not callback:
        return False
    if not Config.is_user_allowed(update.effective_user.id, username=update.effective_user.username):
        return True
    # O retorno contém uma credencial de uso único; nunca deve virar rascunho.
    try:
        await update.message.delete()
    except Exception:
        pass
    await _finish_login(update, context, callback)
    return True


async def account_callback_query(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    if not Config.is_user_allowed(update.effective_user.id, username=update.effective_user.username):
        return
    data = query.data
    if data == "acc:login":
        await login_command(update, context)
    elif data == "acc:list":
        await saved_accounts_command(update, context)
    elif data.startswith("acc:cancel:"):
        async with _auth_lock:
            cancelled = await asyncio.to_thread(account_manager.cancel_pending_login, data.removeprefix("acc:cancel:"))
        await query.edit_message_text(
            f"Login cancelado. Use {command_ref('login')} para gerar outro link." if cancelled else f"Este login já foi encerrado. Use {command_ref('login')}.",
            parse_mode=None)
    elif data.startswith("acc:complete:"):
        await _finish_login(update, context, login_id=data.removeprefix("acc:complete:"))
    elif data.startswith("acc:switch:"):
        async with _auth_lock:
            email = get_email_by_hash(data.removeprefix("acc:switch:"))
            if not email:
                await query.edit_message_text(f"Conta não encontrada. Abra {command_ref('accounts')}.", parse_mode=None)
                return
            try:
                activated = await _activate(email, context)
                text = (f"✅ Conta ativa confirmada pelo Codex: {email}"
                        if activated else "⏳ Aguarde as tarefas e resgates terminarem antes de trocar de conta.")
            except Exception as error:
                logger.warning("Não foi possível confirmar a troca de conta (%s)", type(error).__name__)
                text = "❌ " + _auth_error(error)
            await query.edit_message_text(text, reply_markup=main_menu_keyboard(), parse_mode=None)
