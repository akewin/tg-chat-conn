"""Inicialização do bot e registro dos handlers."""

import asyncio
import logging
from telegram import Update
from bot.i18n import ISOLATED_COMMANDS, aliases, help_text, select_isolated_language
from bot.language import isolated_language
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    CallbackQueryHandler,
    filters,
    ContextTypes,
    TypeHandler
)
from bot.access import authorize
from core.codex_app_server import CodexAppServerClient
from bot.handlers.auth_handlers import login_command, cancel_login_command, accounts_command, account_callback_query
from bot.handlers.project_handlers import projects_command, cd_command, project_callback_query
from bot.handlers.usage_handlers import usage_command, banked_reset_command, banked_reset_callback
from bot.handlers.approval_handlers import ApprovalManager, approval_callback_query, user_input_callback_query
from bot.handlers.chat_handlers import (
    start_command,
    new_chat_command,
    resume_chat_command,
    stop_task_command,
    list_active_chats_command,
    model_command,
    handle_text_message,
    handle_photo_message,
    handle_audio_message,
    handle_document_message,
    queue_command,
    steer_command,
    chat_callback_query,
    register_stream_callbacks
)

logger = logging.getLogger(__name__)

async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Exibe a ajuda."""
    from core.access_key import AccessGate
    from core.telegram_settings import copy_allowed
    owner = update.effective_user.id
    gate = AccessGate()
    lang = select_isolated_language(gate, owner, update.effective_user)
    from bot.desktop_ui import styled
    text = help_text(ISOLATED_COMMANDS, lang)
    await update.message.reply_text(text, protect_content=not copy_allowed(gate, owner), **styled(text))


def build_application(token: str, app_server_client: CodexAppServerClient) -> Application:
    """Monta e configura o bot do Telegram."""
    app = Application.builder().token(token).build()
    app.bot_data["app_server_client"] = app_server_client

    app.add_handler(TypeHandler(Update, authorize), group=-1)

    # Registra callbacks de transmissão
    register_stream_callbacks(app_server_client)

    # Registra o gerenciador de aprovações do servidor
    approval_manager = ApprovalManager(app.bot, app_server_client)

    def on_srv_req(req_id: str, method: str, params: dict):
        loop = app.bot_data.get("event_loop")
        if loop and loop.is_running():
            asyncio.run_coroutine_threadsafe(
                approval_manager.handle_server_request(req_id, method, params), loop)
        else:
            logger.error("Não foi possível entregar a solicitação: loop do Telegram indisponível")

    app_server_client.on_server_request = on_srv_req

    from bot.handlers.composer import composer_callback, send_command

    # --- Registra comandos ---
    app.add_handler(CommandHandler(aliases("start", "menu"), start_command))
    app.add_handler(CommandHandler(aliases("language"), isolated_language))
    app.add_handler(CommandHandler(aliases("help"), help_command))
    app.add_handler(CommandHandler(aliases("login"), login_command))
    app.add_handler(CommandHandler(aliases("cancel_login"), cancel_login_command))
    app.add_handler(CommandHandler(aliases("accounts"), accounts_command))
    app.add_handler(CommandHandler(aliases("projects"), projects_command))
    app.add_handler(CommandHandler(aliases("cd"), cd_command))
    app.add_handler(CommandHandler(aliases("new"), lambda u, c: new_chat_command(u, c, app_server_client), block=False))
    app.add_handler(CommandHandler(aliases("resume"), lambda u, c: resume_chat_command(u, c, app_server_client)))
    app.add_handler(CommandHandler(aliases("chats"), lambda u, c: resume_chat_command(u, c, app_server_client)))
    app.add_handler(CommandHandler(aliases("sessions"), lambda u, c: resume_chat_command(u, c, app_server_client)))
    app.add_handler(CommandHandler(aliases("model"), lambda u, c: model_command(u, c, app_server_client), block=False))
    app.add_handler(CommandHandler(aliases("queue"), queue_command))
    app.add_handler(CommandHandler(aliases("send"), lambda u, c: send_command(u, c, app_server_client)))
    app.add_handler(CommandHandler(aliases("draft"), lambda u, c: send_command(u, c, app_server_client)))
    app.add_handler(CommandHandler(aliases("voice"), lambda u, c: send_command(u, c, app_server_client)))
    app.add_handler(CommandHandler(aliases("steer"), lambda u, c: steer_command(u, c, app_server_client)))
    app.add_handler(CommandHandler(aliases("active"), lambda u, c: list_active_chats_command(u, c, app_server_client), block=False))
    app.add_handler(CommandHandler(aliases("stop"), lambda u, c: stop_task_command(u, c, app_server_client)))
    app.add_handler(CommandHandler(aliases("cancel"), lambda u, c: stop_task_command(u, c, app_server_client)))
    app.add_handler(CommandHandler(aliases("usage"), lambda u, c: usage_command(u, c, app_server_client), block=False))
    app.add_handler(CommandHandler(aliases("bankedreset"), lambda u, c: banked_reset_command(u, c, app_server_client), block=False))

    # --- Registra callbacks ---
    app.add_handler(CallbackQueryHandler(lambda u, c: banked_reset_callback(u, c, app_server_client), pattern=r"^banked:", block=False))
    app.add_handler(CallbackQueryHandler(lambda u, c: composer_callback(u, c, app_server_client), pattern=r"^draft:", block=False))
    app.add_handler(CallbackQueryHandler(account_callback_query, pattern=r"^acc:"))
    app.add_handler(CallbackQueryHandler(project_callback_query, pattern=r"^proj:"))
    app.add_handler(CallbackQueryHandler(lambda u, c: approval_callback_query(u, c, app_server_client), pattern=r"^appr:"))
    app.add_handler(CallbackQueryHandler(lambda u, c: user_input_callback_query(u, c, app_server_client), pattern=r"^uinput:"))
    app.add_handler(CallbackQueryHandler(
        lambda u, c: chat_callback_query(u, c, app_server_client),
        pattern=r"^(menu:|task:|thread:|threads:|set:|mset:|mchat:|qact:|history:|agents:|agentmode:|compose:)", block=False
    ))

    # --- Registra handlers de mensagens ---
    app.add_handler(MessageHandler(
        filters.TEXT & ~filters.COMMAND,
        lambda u, c: handle_text_message(u, c, app_server_client), block=False
    ))
    app.add_handler(MessageHandler(
        filters.PHOTO,
        lambda u, c: handle_photo_message(u, c, app_server_client), block=False
    ))

    app.add_handler(MessageHandler(filters.VOICE | filters.AUDIO, lambda u, c: handle_audio_message(u, c, app_server_client), block=False))

    app.add_handler(MessageHandler(
        filters.Document.ALL,
        lambda u, c: handle_document_message(u, c, app_server_client), block=False
    ))

    return app

async def set_bot_commands(application) -> None:
    """Registra as descrições dos comandos no Telegram."""
    commands = ISOLATED_COMMANDS
    from bot.private_menu import register_private
    from core.access_key import AccessGate
    application.bot_data["private_commands"] = commands
    application.bot_data["commands_owner"] = await register_private(application.bot, AccessGate(), commands)
