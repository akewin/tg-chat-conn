"""Protocolo local entre a bandeja do Windows e o modo Desktop."""

import asyncio
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import secrets
import sys
import threading
import time

from telegram import Bot
from telegram.ext import ApplicationHandlerStop, TypeHandler

from config import Config
from core.access_key import AccessGate
from core.alert_signals import initialize, signal_path
from core.conversation_routes import project_key
from core.desktop_profiles import login, workspace_label
from core.desktop_rpc import connect
from core.usage_profiles import registration_lock
from run import acquire_single_instance, release_single_instance, run_desktop


def emit(message):
    print("TC|" + message, flush=True)


def read_request():
    return json.loads(sys.stdin.buffer.readline(65536).decode("utf-8-sig"))


class Stop:
    def __init__(self, orphan=False):
        self.orphan = orphan
        self.requested = time.monotonic()


def busy(data):
    desktop = data["desktop"]
    return bool(getattr(desktop, "running", None) or desktop.outbox.busy()
                or desktop._lock.locked() or any(not task.done() for task in data.get("reply_tasks", ())))


def supervise(app):
    app.bot_data["capacity_notice"] = emit
    service = app.bot_data["desktop"]
    if hasattr(service, "_executor"):
        service._executor.emit = lambda text: emit("PROMPT|" + json.dumps(text, ensure_ascii=True))
    # A parada também passa pela fila serial. Nunca cortar uma confirmação em andamento.
    loop = asyncio.get_running_loop()

    async def control(item, context):
        if app.bot_data.get("closing"):
            raise ApplicationHandlerStop
        if not isinstance(item, Stop):
            return
        try:
            with registration_lock():
                blocked = busy(app.bot_data) or time.monotonic() - item.requested > 12
        except Exception:
            blocked = True
        if blocked and not (item.orphan and not getattr(app.bot_data["desktop"], "running", None)
                            and not app.bot_data.get("reply_tasks")):
            if item.orphan:
                loop.call_later(5, app.update_queue.put_nowait, item)
            else:
                emit("BUSY")
        else:
            app.bot_data["closing"] = True
            app.stop_running()
        raise ApplicationHandlerStop

    def listen():
        # Não segurar o lock de BufferedReader durante a finalização do Python.
        pending = b""
        while chunk := os.read(sys.stdin.fileno(), 256):
            pending += chunk
            while b"\n" in pending:
                raw, pending = pending.split(b"\n", 1)
                if raw.strip() == b"STOP":
                    loop.call_soon_threadsafe(app.update_queue.put_nowait, Stop())
        if not loop.is_closed():
            loop.call_soon_threadsafe(app.update_queue.put_nowait, Stop(orphan=True))

    async def ready():
        while not app.running or not app.updater.running:
            await asyncio.sleep(.2)
        emit("READY")
        threading.Thread(target=listen, daemon=True).start()

    app.add_handler(TypeHandler(object, control), group=-4)
    app.bot_data["tray"] = asyncio.create_task(ready())


async def claimant(bot, challenge, deadline):
    """O link é de uso local e só identifica o candidato. A autorização ocorre no PC."""
    offset = None
    while time.monotonic() < deadline:
        updates = await bot.get_updates(offset=offset, timeout=4, allowed_updates=["message"])
        for update in updates:
            offset = update.update_id + 1
            msg, user, chat = update.message, update.effective_user, update.effective_chat
            if (user and chat and msg and not user.is_bot and chat.type == "private" and chat.id == user.id
                    and not msg.forward_origin and not msg.via_bot and not msg.sender_chat
                    and msg.text == "/start " + challenge):
                return user.id
    return None


async def setup(request):
    gate = AccessGate()
    async with Bot(Config.TELEGRAM_BOT_TOKEN) as bot:
        if (await bot.get_webhook_info()).url:
            return emit("WEBHOOK")
        if not re.fullmatch(r"[A-Za-z0-9_]+", bot.username):
            return emit("INVALID")
        emit("BOT|" + bot.username)
        if request["action"] == "verify":
            return
        if gate.paired_user_id():
            return emit("PAIRED")
        if gate.path.exists() and (gate._read() or {}).get("paired_user_id"):
            return emit("OTHER")
        challenge = secrets.token_urlsafe(24)
        emit("LINK|" + challenge)
        owner = await claimant(bot, challenge, time.monotonic() + 120)
        if not owner:
            return emit("EXPIRED")
    try:
        async with connect() as rpc:
            account = await login(rpc)
        emit(f"CONFIRM|{owner}|{account.label or 'Conta local'}|{workspace_label(account.workspace_type)}")
        if sys.stdin.buffer.readline(16).strip() != b"YES":
            return emit("CANCEL")
        async with connect() as rpc:
            if await login(rpc) != account:
                return emit("CODEX")
            with registration_lock():
                if gate.paired_user_id():
                    return emit("OTHER")
                gate.pair(owner, desktop_identity=account.legacy)
                gate.register_account(owner, account.fingerprint, account.legacy,
                                      original_only=True, label=account.label, workspace_type=account.workspace_type)
        emit("PAIRED")
    except Exception:
        emit("CODEX")


def hook_document(exe, script, key):
    if any(re.search(r'[%!&|<>\x00-\x1f"$\x60^]', str(p)) for p in (exe, script)):
        raise ValueError("Caminho inválido")
    command = f'"{exe}" -I -S -B "{script}" {key}'
    handler = {"type": "command", "command": command, "timeout": 3}
    return {"hooks": {
        "PermissionRequest": [{"hooks": [handler]}],
        "PreToolUse": [{"matcher": "^(request_user_input|request_user_input_async|ask_user_question|AskUserQuestion)$",
                        "hooks": [handler]}]}}


def hooks(project, remove=False):
    key = project_key(project)
    db = signal_path(project)
    config = Path.home() / ".codex" / "hooks.json"
    source = Path(__file__).with_name("desktop_alert_hook.py").read_bytes()
    target = db.parent / ("telecode_ai_" + hashlib.sha256(source).hexdigest()[:16] + ".py")
    if any(p.resolve() != p or (p.exists() and p.stat().st_nlink != 1) for p in (config, db, target)):
        raise ValueError("Caminho redirecionado")
    document = hook_document(Path(sys.executable).resolve(), target, key)
    if config.exists():
        if json.loads(config.read_text(encoding="utf-8")) != document:
            return "EXISTING"
        if remove:
            config.unlink()
            return "REMOVED"
    elif remove:
        return "REMOVED"
    db.parent.mkdir(parents=True, exist_ok=True)
    if not target.exists():
        with target.open("xb") as file:
            file.write(source)
    if target.read_bytes() != source:
        raise ValueError("Script divergente")
    initialize(db)
    if not config.exists():
        with config.open("x", encoding="utf-8") as file:
            json.dump(document, file, indent=2)
    return "HOOKS"


def main():
    logging.disable(logging.CRITICAL)
    if os.environ.get("TELECODEAI_INSTALLED") != "1":
        raise RuntimeError("Ambiente incorreto")
    req = read_request()
    action = req["action"]
    if action == "import":
        from core.windows_import import migrate
        if not req.get("source") or not req.get("project"):
            return emit("PROJECT")

        def confirm(message):
            emit(message)
            return sys.stdin.buffer.readline(16).strip() == b"YES"

        return emit(asyncio.run(migrate(req, Bot, confirm, acquire_single_instance, release_single_instance)))
    if action == "smoke":
        from bot.desktop import build_desktop_application
        from bot.topic_lifecycle import step as sync_topic_state
        assert callable(sync_topic_state)
        from zoneinfo import ZoneInfo
        assert ZoneInfo("America/Los_Angeles")
        from core.account_desktop import AccountDesktop
        from core.desktop_outbox import Outbox
        from config import DATA_DIR
        assert not Config.TELEGRAM_BOT_TOKEN and DATA_DIR.parent.name == "Windows"
        service = AccountDesktop(Path.cwd(), True, outbox=Outbox(DATA_DIR / "probe.db"))
        app = build_desktop_application("123456:TEST", service)
        assert "forum" in app.bot_data
        return emit("SMOKE")
    token = req["token"].strip()
    if not re.fullmatch(r"\d{5,18}:[a-zA-Z0-9_-]{25,128}", token):
        return emit("INVALID")
    Config.TELEGRAM_BOT_TOKEN = token
    if action == "security":
        from core.security import Audit, LOCAL_EVENTS
        from core.windows_import import clean_legacy
        options = req["options"]
        op = options["op"]
        audit = Audit()
        if op in ("project_mode", "set_mode"):
            from core.project_access import configure, postgres_enabled
            root = Path(req["project"])
            if op == "project_mode":
                gate = AccessGate()
                return emit("MODE|" + str(configure(gate, root)) + ("|PG" if postgres_enabled(gate, root) else ""))
            level = options["level"]
            if level and req["input"] is not True:
                return emit("INVALID")
            if not acquire_single_instance():
                return emit("DUPLICATE")
            try:
                with registration_lock():
                    from core.desktop_outbox import Outbox
                    if Outbox().busy():
                        return emit("BUSY")
                    gate = AccessGate()
                    if level:
                        audit.history("mode" + str(level))
                    saved = configure(gate, root, level, postgres=options.get("postgres") is True)
                    if not level:
                        audit.history("mode0")
                    return emit("MODE|" + str(saved))
            finally:
                release_single_instance()
        if op == "history":
            return emit("AUDIT|" + json.dumps(audit.summary(), ensure_ascii=True))
        if op in ("check", "clean"):
            try:
                result = clean_legacy(Path(options["root"]), apply=op == "clean")
            except Exception:
                return emit("REFUSED")
            if result == "CLEANED":
                audit.history("cleanup")
            return emit(result)
        if op in LOCAL_EVENTS - {"cleanup"}:
            audit.history(op)
            return emit("RECORDED")
        return emit("INVALID")
    if action == "admin":
        from bot.windows_admin import manage, PanelError
        from core.desktop_rpc import DesktopError
        write = req["options"]["op"] not in ("panel", "limits", "chats", "charts", "models", "performance", "forecast_preview")
        if write and not acquire_single_instance():
            return emit("DUPLICATE")
        try:
            result = asyncio.run(manage(req))
            return emit("DATA|" + json.dumps(result, ensure_ascii=True))
        except PanelError as exc:
            return emit("NOTICE|" + str(exc))
        except DesktopError:
            return emit("NOTICE|Operação recusada. Confira a sessão, o apelido, o projeto e as permissões do grupo.")
        finally:
            if write:
                release_single_instance()
    if action in ("hooks", "remove"):
        if action == "hooks" and not AccessGate().paired_user_id():
            return emit("UNPAIRED")
        return emit(hooks(Path(req["project"]).resolve(strict=True), action == "remove"))
    if not acquire_single_instance():
        return emit("DUPLICATE")
    try:
        if action in ("verify", "pair"):
            asyncio.run(setup(req))
        elif action == "run":
            if not AccessGate().paired_user_id():
                return emit("UNPAIRED")
            project = Path(req["project"])
            if not project.is_absolute() or project.resolve(strict=True) != project or not project.is_dir():
                return emit("PROJECT")
            from core import security
            options = req["options"]
            if options["pause"] or type(options["discard"]) is not bool:
                return emit("BLOCKED")
            security.policy = security.Policy(options["level"], options["until"], security.Audit())
            run_desktop(token, project, req.get("input") is True, supervise=supervise,
                        discard_pending=options["discard"] or security.policy.level == 2)
        elif action == "unpair":
            from core.desktop_outbox import Outbox
            if not AccessGate().paired_user_id():
                return emit("UNPAIRED")
            if Outbox().busy():
                return emit("BUSY")
            from run import unpair_local
            asyncio.run(unpair_local())
            emit("REMOVED")
    finally:
        release_single_instance()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        emit("FAILED")
        sys.exit(1)
