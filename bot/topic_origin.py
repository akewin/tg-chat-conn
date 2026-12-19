"""Do Telegram ao Codex. O título nunca é enviado como instrução."""
import secrets
import time
from types import SimpleNamespace

from telegram import InlineKeyboardButton, InlineKeyboardMarkup

from core.command_names import command_ref, instructions
from bot.desktop_ui import send_panel
from bot.forum import STALE, title_forum, title_hash
from bot.selection import snapshot
from bot.topic_sync import isolated
from core.desktop_rpc import DesktopError
from core.telegram_settings import preferences, copy_allowed


async def incoming(forum, owner, topic, raw_name):
    group = forum.load(owner)
    number = str(topic)
    if (not group or group.get("plain") or group.get("migration") or type(topic) is not int
            or topic <= 1 or number in group["topics"] or number in group.get("origins", {})
            or not preferences(forum.gate, owner, forum.scope).get("auto_restore", True)):
        return
    title = title_forum(raw_name)
    key = group["key"]
    group = await forum.check(owner, key)
    mode = group.get("reverse", "assist")
    # Guardar apenas o verificador. Bloqueia reentrega mesmo após reiniciar.
    record = dict(digest=title_hash(title))
    forum.save(owner, dict(group, origins={**group.get("origins", {}), number: record}))
    if mode == "manual":
        return
    default = group.get("sync_account")
    if mode == "auto" and not default:
        raise DesktopError(f"Escolha a conta padrão do grupo em {command_ref('topics')}.")
    service = await isolated(forum, owner, default)
    proof = snapshot(service, owner, forum.scope, None)
    header = f"🗂 {forum.group_name}\n📁 {service.project.name}\n💬 {title}\n👤 {service.route.title}"
    # O mesmo nome nunca identifica uma conversa. Oferecer /vincular em caso de dúvida.
    rows, _ = await service.topic_candidates(owner, title[:120])
    conflict = (bool(rows) or any(row.get("title_hash") == record["digest"] for row in group["topics"].values())
                or any(row.get("digest") == record["digest"] for row in group.get("origins", {}).values()))
    if mode == "auto" and not conflict:
        result = await create(forum, owner, key, topic, title, proof, mode)
        return await forum.private(owner, header + "\n\n" + result)
    token = secrets.token_hex(12)
    forum.offers = {n: o for n, o in forum.offers.items() if o[1] > time.monotonic()}
    forum.offers[topic] = (token, time.monotonic() + 600, key, title, proof, mode)
    keyboard = [[InlineKeyboardButton(label, callback_data=f"origin:{op}:{token}")
                 for op, label in (("yes", "➕ Criar conversa"), ("no", "Ignorar"))]]
    warning = "⚠️ Há conversas com título semelhante.\n\n" if conflict else ""
    text = (f"📲 Novo tópico\n\n{header}\n\n{warning}Criar uma conversa vazia no Codex?\n\n"
            f"Para usar uma existente, envie {command_ref('link')} no tópico. Nenhuma mensagem será enviada ao modelo.")
    await send_panel(forum.bot, text, chat_id=owner, reply_markup=InlineKeyboardMarkup(keyboard),
                     protect_content=not copy_allowed(forum.gate, owner))


async def respond(root, owner, data):
    _, op, token = data.split(":")
    root.load(owner)
    for forum in (root, *root.children.values()):
        for topic, offer in list(forum.offers.items()):
            if offer[0] != token:
                continue
            _, until, key, title, proof, mode = forum.offers.pop(topic)
            if until <= time.monotonic() or op not in ("yes", "no"):
                raise DesktopError(instructions(STALE))
            if op == "no":
                return f"Criação cancelada. Você pode usar {command_ref('link')} neste tópico."
            return await create(forum, owner, key, topic, title, proof, mode)
    raise DesktopError(f"Pedido encerrado. Use {command_ref('link')} para associar uma conversa existente.")


async def create(forum, owner, key, topic, title, proof, mode):
    number = str(topic)
    service = await isolated(forum, owner, proof)
    digest = title_hash(title)

    async def guard():
        current = await forum.check(owner, key)
        if (current.get("plain") or current.get("reverse", "assist") != mode
                or current.get("sync_account") not in (proof, None)
                or (mode == "auto" and not current.get("sync_account"))
                or current.get("origins", {}).get(number) != dict(digest=digest)
                or number in current["topics"] or service.outbox.busy() or service.running
                or not preferences(forum.gate, owner, forum.scope).get("auto_restore", True)):
            raise DesktopError(instructions(STALE))
        reserve(None)

    def reserve(tid):
        current = forum.binding(owner, key)
        records = dict(current["origins"])
        if tid and (records[number] != dict(digest=digest, attempt=True, tid=None)
                    or any(row["saved"]["thread_id"] == tid for row in current["topics"].values())):
            raise DesktopError(instructions(STALE))
        records[number] = dict(digest=digest, attempt=True, tid=tid)
        forum.save(owner, dict(current, origins=records))

    try:
        tid = await service.create_topic(owner, title, reserve, guard)
        view, name, _, _ = await service.history(owner, tid, structured=True)
        if (name != title or view.thread_id != tid or view.session != tid or view.turn_id
                or snapshot(service, owner, forum.scope, None) != proof):
            raise DesktopError(instructions(STALE))
        context = SimpleNamespace(user_data=dict(link=view, selected=tid))
        saved = forum.selection(owner, context, service)
        return await forum.link(owner, context, key, topic, saved, title, None, service=service)
    except Exception:
        raise DesktopError(f"Criação não confirmada. Confira o Codex antes de usar {command_ref('link')}. "
                           "O bot não repetirá a criação automaticamente.") from None
