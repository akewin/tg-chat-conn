"""Telecode AI. Pareamento local e modos Desktop e isolado."""

import argparse
import sys
import os
import hashlib
import ctypes

# Usa UTF-8 no console do Windows
if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
import asyncio
import logging
from pathlib import Path
from config import Config
from core.access_key import AccessGate

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO
)
logging.getLogger("httpx").setLevel(logging.WARNING)
logger = logging.getLogger("tg_codex_bridge")
_instance_handles = []


def acquire_single_instance(legacy=None) -> bool:
    """Protege a pasta local e impede dois consumidores do mesmo bot na sessão do Windows."""
    if os.name != "nt":
        return True

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.argtypes = (ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p)
    kernel32.CreateMutexW.restype = ctypes.c_void_p
    kernel32.CloseHandle.argtypes = (ctypes.c_void_p,)
    kernel32.CloseHandle.restype = ctypes.c_int

    if _instance_handles:
        return False
    identities = [str(Path(__file__).resolve()).casefold()]
    if legacy is not None:
        identities.append(str(legacy.resolve()).casefold())
    if Config.TELEGRAM_BOT_TOKEN:
        identities.append("bot:" + Config.TELEGRAM_BOT_TOKEN)
    for identity in identities:
        tag = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:24]
        ctypes.set_last_error(0)
        handle = kernel32.CreateMutexW(None, False, f"Local\\TelegramCodexBridge-{tag}")
        error = ctypes.get_last_error()
        if not handle:
            release_single_instance()
            raise ctypes.WinError(error)
        _instance_handles.append(handle)
        if error == 183:  # ERROR_ALREADY_EXISTS
            release_single_instance()
            return False
    return True


def release_single_instance() -> None:
    if _instance_handles:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CloseHandle.argtypes = (ctypes.c_void_p,)
        kernel32.CloseHandle.restype = ctypes.c_int
        while _instance_handles:
            kernel32.CloseHandle(_instance_handles.pop())


def run_isolated(token):
    from core.codex_app_server import CodexAppServerClient
    from bot.tg_bot import build_application, set_bot_commands

    logger.info("Iniciando o servidor do Codex...")
    logger.info("Ambiente Codex do bot: %s", Config.CODEX_HOME)
    logger.info("Política do bot: sandbox=%s aprovações=%s", Config.DEFAULT_SANDBOX, Config.DEFAULT_APPROVAL_POLICY)
    app_server = CodexAppServerClient(codex_home=Config.CODEX_HOME)
    try:
        app_server.start()
        logger.info("Servidor do Codex iniciado.")
    except Exception as e:
        logger.warning(f"Servidor do Codex indisponível: {e}")
        logger.info("A conexão será refeita ao iniciar uma conversa.")

    logger.info("Preparando o bot do Telegram...")
    app = build_application(token, app_server)

    async def post_init(application):
        await set_bot_commands(application)
        bot_info = await application.bot.get_me()
        print("\n" + "=" * 60)
        print(f"🚀 Telegram Codex Bridge em execução!")
        print(f"Usuário: @{bot_info.username}")
        print(f"Nome: {bot_info.first_name}")
        print("Envie /iniciar ao bot no Telegram.")
        print("Pressione Ctrl+C para encerrar.")
        print("=" * 60 + "\n")

    app.post_init = post_init

    async def post_shutdown(application):
        from bot.handlers.auth_handlers import account_manager
        await asyncio.to_thread(account_manager.cancel_pending_login)

    app.post_shutdown = post_shutdown

    try:
        app.run_polling(drop_pending_updates=True)
    except (KeyboardInterrupt, SystemExit):
        logger.info("Encerrando...")
    finally:
        app_server.stop()
        logger.info("Servidor do Codex encerrado.")


def run_desktop(token, project, allow_input, *, supervise=None, discard_pending=False):
    from bot.desktop import build_desktop_application
    from bot.private_menu import register_private
    from core.account_desktop import AccountDesktop
    from core.desktop import Desktop
    service = AccountDesktop(project, True) if allow_input else Desktop(project)
    app = build_desktop_application(token, service)

    async def ready(application):
        if (await application.bot.get_webhook_info()).url:
            raise RuntimeError("Bot com webhook ativo. Não foi alterado.")
        owner = await register_private(application.bot, service.gate, application.bot_data["private_commands"])
        application.bot_data["commands_owner"] = owner
        paired = service.gate.paired_user_id()
        if paired:
            from bot.selection import restore_selection
            await restore_selection(application, paired)
        from bot.desktop_alerts import start_alerts
        start_alerts(application)
        if allow_input and project:
            from bot.reliable_delivery import monitor
            application.bot_data["delivery_task"] = asyncio.create_task(monitor(application))
        if project:
            from core.token_history import maintain
            application.bot_data["stats_task"] = asyncio.create_task(maintain(service))
        if not supervise and os.name == "nt" and project and paired:
            try:
                from core.windows_import import remember
                remember(project, allow_input)
            except Exception:
                logger.warning("Não foi possível preparar o atalho de migração.")
        if supervise:
            supervise(application)
        logger.info("Desktop pronto. Execução por conta %s.", "habilitada" if allow_input else "desabilitada")
        print("Telecode AI no modo Desktop. Envie /id ao seu bot em conversa privada.", flush=True)

    async def on_error(update, context):
        logger.warning("Erro no bot (%s)", type(context.error).__name__)

    app.post_init = ready
    app.add_error_handler(on_error)
    app.run_polling(drop_pending_updates=discard_pending, allowed_updates=["message", "callback_query", "chat_member", "my_chat_member"])


async def unpair_local():
    from telegram import Bot
    from bot.private_menu import remove_private, saved_pin

    gate = AccessGate()
    owner = gate.paired_user_id()
    from bot.group_commands import registered_chats, unregister
    chats = registered_chats(gate, owner) if owner else ()
    pin = saved_pin(gate, owner) if owner else None
    gate.unpair()
    if owner:
        try:
            async with Bot(Config.TELEGRAM_BOT_TOKEN) as bot:
                for chat_id in chats:
                    await unregister(bot, owner, chat_id)
                await remove_private(bot, owner, pin)
        except Exception as exc:
            logger.warning("Revogação local concluída. Confira os atalhos no Telegram (%s)", type(exc).__name__)


def main():
    parser = argparse.ArgumentParser(description="Telecode AI · histórico do PC ou perfil isolado")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--desktop", action="store_true", help="consultar o Codex deste PC (padrão)")
    mode.add_argument("--isolated", action="store_true", help="perfil próprio do bot e troca de contas")
    local = parser.add_mutually_exclusive_group()
    local.add_argument("--pair", nargs="?", const="", metavar="ID", help="parear no computador e sair")
    local.add_argument("--register-account", action="store_true", help="autorizar o login atual no PC")
    local.add_argument("--usage-login", action="store_true", help="conectar um espaço para consultar limites")
    local.add_argument("--usage-check", action="store_true", help="ver limites no PC sem enviar ao Telegram")
    local.add_argument("--unpair", action="store_true", help="revogar o pareamento local e sair")
    parser.add_argument("--project", type=Path, help="restringir o Desktop a uma pasta de projeto")
    parser.add_argument("--allow-input", action="store_true", help="permitir texto confirmado na conta escolhida para o projeto")
    args = parser.parse_args()
    if AccessGate().path.with_suffix(".json.migrating").exists():
        parser.error("Migração iniciada. Use o aplicativo Windows.")
    if args.unpair:
        asyncio.run(unpair_local())
        print("Pareamento revogado.")
        return
    token = Config.TELEGRAM_BOT_TOKEN
    if not token:
        parser.error("Configure TELEGRAM_BOT_TOKEN no .env antes de iniciar.")
    if args.usage_login or args.usage_check:
        if args.isolated:
            parser.error("As consultas locais de limites usam o pareamento Desktop.")
        from core.desktop_usage import local_usage
        asyncio.run(local_usage(add=args.usage_login))
        return
    if args.register_account:
        from core.desktop_profiles import register_local
        number = asyncio.run(register_local())
        print(f"Conta {number} autorizada. Confirme a seleção com /contas no Telegram.")
        return
    if args.pair is not None:
        value = args.pair or input("Digite o número que o bot mostrou com /id no seu chat privado: ").strip()
        if not value.isascii() or not value.isdigit() or len(value) > 16 or not 0 < int(value) < 2**52:
            parser.error("ID inválido. Use o número exibido por /id.")
        if args.isolated:
            AccessGate().pair(int(value))
        else:
            from core.desktop_profiles import pair_desktop
            asyncio.run(pair_desktop(int(value)))
        print("Pareamento confirmado localmente. Envie /iniciar no chat privado.")
        return
    if args.isolated and (args.allow_input or args.project):
        parser.error("O filtro de projeto e a entrada confirmada são exclusivos do modo Desktop.")
    if args.project and not args.project.is_dir():
        parser.error("Pasta de projeto indisponível.")
    if args.allow_input and (not args.project or not AccessGate().paired_user_id()):
        parser.error("Para habilitar entrada, pareie no PC e delimite o projeto com --project.")
    if not acquire_single_instance():
        print("Telegram Codex Bridge já está em execução. Nenhuma nova instância foi iniciada.")
        return
    try:
        if args.isolated:
            run_isolated(token)
        else:
            run_desktop(token, args.project, args.allow_input)
    finally:
        release_single_instance()

if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        # Exceções de transporte podem incluir URLs com credenciais.
        from core.desktop_rpc import DesktopError
        detail = str(error) if isinstance(error, DesktopError) else type(error).__name__
        sys.exit(f"Operação não concluída ({detail}). Confira conexão, pareamento e configuração.")
