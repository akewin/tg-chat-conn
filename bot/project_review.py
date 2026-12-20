"""Revisão de uso único, vinculada ao turno e ao destino de origem."""
import asyncio
from contextlib import suppress
import secrets
import time
from html import escape

from telegram import InlineKeyboardButton, InlineKeyboardMarkup

from core import security
from core.desktop import check_visible
from core.project_access import EditError, review_pages
from core.telegram_settings import preferences


def destination(run, topic):
    if topic and topic.destination and not security.policy.level:
        settings = preferences(run.service.gate, run.owner, run.route.scope)
        if not settings.get("private_reviews", False):
            return topic.chat, topic.destination
    return run.owner, None


def reviewer(context, title, topic=None):
    async def ask(run, preview):
        for attempt in range(2):
            try:
                return await show(run, preview)
            except EditError as exc:
                if (exc.code != "review_expired" or attempt or not getattr(run, "command_review", False)
                        or not run.review_message or run.deadline - time.monotonic() < 75
                        or run.review_address != destination(run, topic)):
                    raise
                await run.guard()
                run.watch.verify()
                nonce = secrets.token_hex(16)
                msg = run.review_message
                future = asyncio.get_running_loop().create_future()
                run.review_action = "renew"
                await msg.edit_text("⌛ Prazo encerrado · nada executado.\n\n"
                                    "Você tem 1 minuto para pedir outra revisão. Será preciso aprovar de novo.",
                                    reply_markup=InlineKeyboardMarkup([[
                                        InlineKeyboardButton("🔄 Revisar novamente", callback_data=f"review:{nonce}:renew")]]))
                pending = context.bot_data["project_reviews"]
                pending[nonce] = run, msg.message_id, time.monotonic() + 60, future
                try:
                    if not await asyncio.wait_for(future, 60):
                        return False
                except TimeoutError:
                    raise exc from None
                finally:
                    pending.pop(nonce, None)
                await run.guard()
                run.watch.verify()
                if run.review_address != destination(run, topic):
                    raise EditError("review_invalid")
                await msg.edit_text("🔄 Nova revisão solicitada. Nada executado.", reply_markup=None)

    async def show(run, preview):
        command = getattr(run, "command_review", False)
        pages = review_pages(preview)
        title_text = "Autorizar comando" if command else "Revisar edição"
        effect = "Executa uma vez com seus direitos no Windows. " if command else "A aprovação final grava todas as partes juntas. "
        run.review_address = destination(run, topic)
        chat, thread = run.review_address
        names = [run.root.name, run.route.title, title or run.view.thread_id[:8]]
        header = "\n".join(escape(check_visible(" ".join(name.split()))[:85]) for name in names)
        pending = context.bot_data.setdefault("project_reviews", {})
        expires = min(run.deadline, time.monotonic() + 300)
        run.review_message = None
        protection = security.policy.level
        run.progress_valid = lambda: security.policy.level == protection and run.review_address == destination(run, topic)
        run.review_valid = lambda: run.review_address == destination(run, topic) and time.monotonic() < expires
        for index, page in enumerate(pages, 1):
            await run.guard()
            if not run.review_valid():
                raise EditError("review_expired")
            nonce = secrets.token_hex(16)
            last = index == len(pages)
            action = "yes" if last else "next"
            label = "✅ Aprovar uma vez" if last else "➡️ Revisar próxima parte"
            prompt = (f"🛠 <b>{title_text} · {index}/{len(pages)}</b>\n\n{header}\n\n"
                      f"<pre>{escape(page)}</pre>\n\n"
                      f"{effect}"
                      f"Restam {max(0, int(expires-time.monotonic()))} s.")
            keyboard = InlineKeyboardMarkup([[
                InlineKeyboardButton(label, callback_data=f"review:{nonce}:{action}"),
                InlineKeyboardButton("❌ Recusar", callback_data=f"review:{nonce}:no")]])
            options = dict(text=prompt, parse_mode="HTML", reply_markup=keyboard)
            if not run.review_message:
                if thread:
                    options["message_thread_id"] = thread
                msg = await context.bot.send_message(chat_id=chat, protect_content=True, **options)
                if thread and (msg.chat_id != chat or msg.message_thread_id != thread):
                    raise EditError("review_invalid")
                run.review_message = msg
            else:
                msg = run.review_message
                await msg.edit_text(**options)
            future = asyncio.get_running_loop().create_future()
            run.review_action = action
            pending[nonce] = run, msg.message_id, expires, future
            try:
                while not future.done():
                    left = expires - time.monotonic()
                    if left <= 0:
                        raise TimeoutError
                    if (await asyncio.wait([future], timeout=min(30, left)))[0]:
                        break
                    if time.monotonic() < expires:
                        await run.guard()
                        if run.review_address != destination(run, topic):
                            raise EditError("review_invalid")
                        if command:
                            run.watch.verify()
                        options["text"] = prompt.rsplit("Restam ", 1)[0] + f"Restam {max(0,int(expires-time.monotonic()))} s."
                        with suppress(Exception):
                            await asyncio.wait_for(msg.edit_text(**options), 4)
                if not future.result():
                    return False
            except TimeoutError:
                raise EditError("review_expired") from None
            finally:
                pending.pop(nonce, None)
        return True

    def location(run):
        return "no tópico" if destination(run, topic)[1] else "no privado"

    ask.location = location

    async def local(run, op):
        await run.guard()
        action = "um commit" if op == "commit" else "uma verificação"
        await context.bot.send_message(chat_id=run.owner, protect_content=True,
            text=f"🖥 Aprovação no PC\n\nO Codex solicitou {action} em {check_visible(run.root.name)}. "
                 "Confira o comando na janela do Windows. Expira em 90 segundos.")

    ask.local = local
    return ask


async def decide(update, context):
    query = update.callback_query
    parts = query.data.split(":")
    pending = context.bot_data.get("project_reviews", {})
    entry = pending.get(parts[1]) if len(parts) == 3 else None
    if entry:
        run, mid, expires, future = entry
        chat, thread = run.review_address
        message, user = query.message, update.effective_user
        valid_chat = (update.effective_chat.type == "supergroup" and
                      getattr(message, "message_thread_id", None) == thread and
                      getattr(message, "is_topic_message", False)) if thread else update.effective_chat.type == "private"
        if (valid_chat and update.effective_chat.id == chat and message and message.message_id == mid
                and user and user.id == run.owner and not getattr(user, "is_bot", False)
                and message.from_user and message.from_user.id == context.bot.id
                and parts[2] in (run.review_action, "no") and not future.done()
                and time.monotonic() < expires and not security.policy.expired()):
            # A próxima página e a gravação revalidam o grupo, arquivo e turno no executor.
            pending.pop(parts[1])
            future.set_result(parts[2] != "no")
            await query.answer({"yes": "Autorização recebida. Conferindo projeto…",
                                "renew": "Preparando nova revisão…",
                                "next": "Abrindo próxima parte…", "no": "Recusado."}[parts[2]])
            return
    await query.answer("Pedido expirado ou inválido.")
