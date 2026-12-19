"""Descoberta somente de sessões novas e vinculação pelo fluxo normal do fórum."""
import asyncio
import logging
import secrets
import time
from types import SimpleNamespace

from telegram import InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ApplicationHandlerStop, TypeHandler

from bot.i18n import background_language
from core.command_names import command_ref, instructions
from bot.desktop_ui import send_panel
from bot.forum import title_forum, title_hash, STALE
from bot.selection import account_proof, snapshot
from core.desktop_rpc import DesktopError
from core.telegram_settings import preferences, forums, copy_allowed

MODES = {"manual": "Manual", "assist": "Assistida", "auto": "Automática"}
BATCH = 5
logger = logging.getLogger(__name__)


def detached(group, number):
    topics = dict(group["topics"])
    row = topics.pop(number)
    tid = row["saved"]["thread_id"]
    origins = dict(group.get("origins", {}))
    if not group.get("plain"):
        origins[number] = dict(tid=tid, digest=row.get("title_hash"))
    return dict(group, topics=topics, origins=origins, seen=sorted(set(group.get("seen", [])) | {tid}))


def configure(forum, owner, key, mode, service, *, reverse=None):
    group = forum.binding(owner, key)
    if group.get("migration") or group.get("plain") or mode not in MODES:
        raise DesktopError(instructions(STALE))
    if reverse is not None:
        if reverse not in MODES or not service:
            raise DesktopError(instructions(STALE))
        group = dict(group, reverse=reverse)
    proof = group.get("sync_account")
    if mode != "manual" or service is not None:
        if not preferences(forum.gate, owner, forum.scope).get("auto_restore", True):
            raise DesktopError("Ative a retomada em Permissões.")
        proof = snapshot(service, owner, forum.scope, None)
        if not service.route or not proof:
            raise DesktopError(f"Escolha uma conta autorizada em {command_ref('accounts')}.")
    if group.get("job") and proof != group.get("sync_account"):
        raise DesktopError("Conclua ou cancele a importação antes de trocar a conta padrão.")
    forum.offers.clear()
    forum.save(owner, dict(group, sync=mode, sync_account=proof, since=int(time.time()),
                           seen=[], suggestions={}))


def occupied(tid):
    from core.conversation_lock import writer_in_use
    try:
        return writer_in_use(tid)
    except DesktopError:
        return None


async def preview(forum, owner, service, tids):
    if not 1 <= len(tids) <= BATCH or len(set(tids)) != len(tids):
        raise DesktopError("Selecione de uma a cinco conversas distintas.")
    group = forum.load(owner)
    linked = {r["saved"]["thread_id"] for r in group["topics"].values()}
    if linked.intersection(tids) or (group.get("plain") and (linked or len(tids) != 1)):
        raise DesktopError(f"Confira os vínculos existentes em {command_ref('topics')}.")
    result = []
    for tid in tids:
        if not group.get("plain") and await asyncio.to_thread(occupied, tid):
            from bot.topic_recovery import metadata
            saved, name, context, marker = await metadata(forum, owner, service, tid)
            context.reservation = marker
            result.append((saved, name, context))
            continue
        view, name, _, _ = await service.history(owner, tid, structured=True)
        context = SimpleNamespace(user_data=dict(link=view, selected=tid))
        result.append((forum.selection(owner, context, service), title_forum(name), context))
    return result


async def apply_batch(forum, owner, service, key, rows):
    results = []
    for saved, title, context in rows:
        try:
            result = await forum.link(owner, context, key, None, saved, title, None, service=service)
        except Exception as exc:
            logger.warning("Vínculo interrompido (%s)", type(exc).__name__)
            results.append(f"⚠️ {title} · vínculo não confirmado. Confira o grupo antes de repetir. "
                           f"Se o tópico já existir, use {command_ref('link')} nele. Lote interrompido.")
            break
        results.append(result.splitlines()[0])
    return "\n".join(results)


async def isolated(forum, owner, proof):
    service = forum.desktop.topic_session(None)
    routes = [r for r in service.routes(owner) if r.granted]
    if proof:
        routes = [r for r in routes if account_proof(service, owner, forum.scope, r) == proof["account"]]
    if not routes:
        raise DesktopError(f"Confira a conta de sincronização em {command_ref('topics')}.")
    await service.choose(owner, routes[0])
    if proof and snapshot(service, owner, forum.scope, None) != proof:
        raise DesktopError("Sessão alterada. Configure a sincronização novamente.")
    return service


async def scan(forum, owner):
    group = forum.load(owner)
    mode = group.get("sync", "assist")
    if group.get("migration") or group.get("plain") or mode not in ("assist", "auto"):
        return
    if (group.get("job") or {}).get("queue"):
        return
    if "since" not in group:
        forum.save(owner, dict(group, since=int(time.time())))
        return
    proof = group.get("sync_account")
    if not proof and mode == "auto":
        return
    if not proof:
        # Sugestão inicial usa a conta do primeiro tópico ou da seleção local.
        first = next(iter(group["topics"].values()), None)
        if first:
            proof = dict(first["saved"], thread_id=None, tree=None)
        elif forum.desktop.route:
            proof = snapshot(forum.desktop, owner, forum.scope, None)
    service = await isolated(forum, owner, proof)
    rows, _ = await service.topic_candidates(owner, since=group["since"])
    skip = set(group.get("seen", [])) | {r["saved"]["thread_id"] for r in group["topics"].values()}
    from bot.topic_import import excluded, conflict
    skip.update(excluded(group))
    skip.update((group.get("job") or {}).get("pending", {}))
    candidates = [(date, tid) for tid, _, date in rows if tid not in skip]
    if not candidates:
        return
    key = group["key"]
    await forum.check(owner, key)
    # Uma criação por ciclo. Uma sessão ainda sem turno não bloqueia as seguintes.
    ordered = sorted(candidates)
    start = getattr(forum, "scan_offset", 0) % len(ordered)
    for _, tid in (ordered[start:] + ordered[:start])[:5]:
        try:
            batch = await preview(forum, owner, service, [tid])
            break
        except DesktopError:
            continue
    else:
        forum.scan_offset = start + 5
        return
    forum.scan_offset = 0
    saved, title, _ = batch[0]
    group = forum.binding(owner, key)
    if conflict(group, title_hash(title)):
        forum.save(owner, dict(group, seen=[*group.get("seen", []), tid]))
        await forum.private(owner, f"🗂 {forum.group_name}\n💬 {title}\n\nJá existe um tópico livre com esse título. "
                            f"Confira o grupo e use {command_ref('link')} dentro dele.")
        return
    updated = dict(group, seen=[*group.get("seen", []), tid])
    info = f"{service.project.name} · 🗂 {forum.group_name}\n{title}\n👤 {service.route.title}"
    if getattr(batch[0][2], "reservation", None):
        info += "\n🔒 Em uso no PC · envio bloqueado até validar o histórico."
    if mode == "auto":
        # Marcar antes da chamada externa. Não repetir em caso de timeout após criação.
        forum.save(owner, updated)
        result = await apply_batch(forum, owner, service, key, batch)
        await forum.private(owner, f"⚙️ Sincronização automática\n{info}\n\n{result}")
        return
    token = secrets.token_hex(12)
    pending = {k: v for k, v in group.get("suggestions", {}).items() if v["until"] > time.time()}
    pending[token] = dict(saved=saved, title=title_hash(title), until=int(time.time()) + 7*86400)
    buttons = [[InlineKeyboardButton(label, callback_data=f"suggest:{op}:{token}")
                for op, label in (("yes", "➕ Criar tópico"), ("no", "Ignorar"))]]
    text = f"💬 Nova conversa\n\n{info}\n\nCriar tópico com título e limites?"
    await send_panel(forum.bot, text, chat_id=owner, reply_markup=InlineKeyboardMarkup(buttons),
                     protect_content=not copy_allowed(forum.gate, owner))
    forum.save(owner, dict(updated, suggestions=pending))


async def respond(root, owner, data):
    _, op, token = data.split(":")
    root.load(owner)
    for record in forums(preferences(root.gate, owner, root.scope)).values():
        if token not in record.get("suggestions", {}):
            continue
        forum = root.target(owner, record["chat"])
        group = forum.binding(owner, record["key"])
        pending = dict(group["suggestions"])
        proposal = pending.pop(token)
        forum.save(owner, dict(group, suggestions=pending))
        if op == "no":
            return "Sugestão ignorada. A conversa continua disponível para pesquisa."
        if op != "yes" or proposal["until"] < time.time() or group.get("sync", "assist") != "assist":
            break
        saved = proposal["saved"]
        service = await isolated(forum, owner, dict(saved, thread_id=None, tree=None))
        batch = await preview(forum, owner, service, [saved["thread_id"]])
        if batch[0][0] != saved or title_hash(batch[0][1]) != proposal["title"]:
            raise DesktopError(instructions(STALE))
        return await apply_batch(forum, owner, service, group["key"], batch)
    raise DesktopError(f"Sugestão encerrada. Pesquise a conversa em {command_ref('topics')}.")


class Tick:
    pass


def schedule(app, root):
    # A mesma fila serializa o Telegram, a criação e a parada pela bandeja.
    from bot.topic_import import schedule_import
    schedule_import(app, root)
    index = 0

    async def handle(item, context):
        nonlocal index
        try:
            owner = root.gate.paired_user_id()
            if not owner or root.desktop.running or root.desktop.outbox.busy():
                return
            root.load(owner)
            prefs = preferences(root.gate, owner, root.scope)
            background_language(root.gate, root.scope, prefs)
            if prefs.get("exclusive_renames"):
                from bot.exclusive import sync_names
                await sync_names(root, owner, state=app.user_data.get(owner), pin=app.bot_data.get("active_pin"))
                prefs = preferences(root.gate, owner, root.scope)
            groups = list(forums(prefs).values())
            if groups:
                group = groups[index % len(groups)]
                index += 1
                from bot.group_migration import discover
                target = root.target(owner, group["chat"])
                if group.get("migration"):
                    from bot.group_migration import notify
                    await notify(target, owner)
                else:
                    await discover(target, owner)
                    if prefs.get("auto_restore", True):
                        from bot.topic_lifecycle import step
                        try:
                            await step(target, owner)
                        except Exception as exc:
                            logger.warning("Estado dos tópicos adiado (%s)", type(exc).__name__)
                        await scan(target, owner)
        except Exception as exc:
            logger.warning("Sincronização de tópicos suspensa neste ciclo (%s)", type(exc).__name__)
        finally:
            if app.running:
                asyncio.get_running_loop().call_later(90, app.update_queue.put_nowait, Tick())
        raise ApplicationHandlerStop

    app.add_handler(TypeHandler(Tick, handle), group=-3)
    app.update_queue.put_nowait(Tick())
