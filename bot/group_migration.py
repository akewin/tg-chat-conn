"""Migração consentida. O registro antigo fica bloqueado até a troca atômica."""
import asyncio
import secrets
import time

from telegram import InlineKeyboardButton, InlineKeyboardMarkup
from core.command_names import command_ref, instructions
from bot.desktop_panels import panel
from bot.desktop_ui import HOME, send_panel
from bot.forum import TOPICS, STALE, MissingPermissions, inspect_group, title_forum, title_hash
from bot.selection import account_proof, restore_snapshot, snapshot
from core.conversation_routes import project_key
from core.desktop_rpc import DesktopError
from core.telegram_settings import copy_allowed, forums, preferences, save_forum
from core.usage_profiles import confirm_at_pc, verify_scope

PAUSED = "Grupo em migração. Abra /topicos no privado para revisar o novo formato."


def reserve(forum, owner, dest):
    group = forum.load(owner)
    if not group or type(dest) is not int or not -(2**52) < dest < 0:
        raise DesktopError(instructions(STALE))
    old = group.get("migration")
    if old and old["chat"] == dest:
        return False
    if old and old["chat"] != group["chat"]:
        raise DesktopError(instructions(STALE))
    records = forums(preferences(forum.gate, owner, forum.scope))
    if any(g["key"] != group["key"] and dest in (g["chat"], g.get("migration", {}).get("chat"))
           for g in records.values()):
        raise DesktopError(instructions(STALE))
    for session in forum.sessions.values():
        session.clear()
    forum.request = None
    forum.save(owner, dict(group, migration=dict(chat=dest, token=secrets.token_hex(12)), suggestions={}))
    return True


async def notify(forum, owner):
    group = forum.load(owner)
    move = group["migration"]
    from bot.forum import group_names
    target = (await group_names(forum.bot, [group]))[group["chat"]]
    if move["chat"] != group["chat"]:
        target += f" · {group['chat']} → {move['chat']}"
    text = (f"🔄 Alteração de grupo detectada\n📁 {forum.desktop.project.name}\nGrupo · {target}\n\n"
            f"Vínculos suspensos. Revise a migração no privado ou abra {command_ref('topics')} no projeto de origem.")
    label = "🗂 Revisar migração"
    state = "ready"
    try:
        await destination(forum, owner, move["token"])
    except MissingPermissions as exc:
        text = f"⏸ Migração pausada\n📁 {forum.desktop.project.name}\nGrupo · {target}\n\n{exc}"
        state = exc.missing
        label = "🔄 Verificar permissões"
    except Exception:
        text = (f"⏸ Migração pausada\n📁 {forum.desktop.project.name}\nGrupo · {target}\n\n"
                "Não foi possível validar o grupo. Confira se ele é privado e contém apenas você e o bot. "
                f"Revise as permissões em Administradores e abra {command_ref('topics')}.")
        state = "unknown"
    verify_scope(forum.gate, owner, forum.scope)
    if (forum.load(owner) or {}).get("migration") != move:
        return
    if state == "ready" and forum.migration_notice and forum.migration_notice[0] == move["token"]:
        text = (f"✅ Grupo verificado\n📁 {forum.desktop.project.name}\nGrupo · {target}\n\n"
                "Revise a conversa e confirme a migração.")
    stamp = (move["token"], state)
    if forum.migration_notice == stamp:
        return
    button = InlineKeyboardButton(label, callback_data="migrate:" + move["token"])
    await send_panel(forum.bot, text, chat_id=owner, reply_markup=InlineKeyboardMarkup([[button]]),
                     protect_content=not copy_allowed(forum.gate, owner))
    forum.migration_notice = stamp


async def open_notice(update, context, data):
    owner = update.effective_user.id
    root = context.bot_data["forum"]
    root.load(owner)
    groups = forums(preferences(root.gate, owner, root.scope))
    for group in groups.values():
        move = group.get("migration")
        if move and data == "migrate:" + move["token"]:
            if group["project"] != project_key(root.desktop.project):
                raise DesktopError(f"Selecione o projeto de origem no Windows e abra {command_ref('topics')}.")
            return await root.menu(update, context, "topics_open", group["chat"], group["key"])
    raise DesktopError(instructions(STALE))


async def discover(forum, owner):
    group = forum.load(owner)
    if not group or group.get("migration"):
        return
    try:
        current = await forum.check(owner, group["key"])
        from bot.group_commands import register
        await register(forum, owner, current)
    except DesktopError:
        if not (forum.group or {}).get("migration"):
            raise


async def destination(forum, owner, token):
    group = forum.load(owner)
    move = (group or {}).get("migration")
    if not move or move["token"] != token:
        raise DesktopError(instructions(STALE))
    chat = move["chat"]
    name, plain = await inspect_group(forum.bot, owner, chat, plain=None)
    if forum.load(owner) != group:
        raise DesktopError(instructions(STALE))
    return group, chat, name, plain


async def menu(forum, update, context, links, action, *args):
    owner = update.effective_user.id
    move = forum.group["migration"]
    token = move["token"]
    if action != "topics" and (not args or args[0] != token):
        raise DesktopError(instructions(STALE))
    try:
        group, chat, name, plain = await destination(forum, owner, token)
    except MissingPermissions as exc:
        return await panel(update, context, f"⏸ Migração pausada\n📁 {forum.desktop.project.name}\n\n{exc}",
                           [("🔄 Verificar permissões", ("topics_open", forum.chat, forum.group["key"])),
                            ("🔓 Desvincular grupo", ("topics_remove", forum.group["key"])), *links, HOME])
    rows = group["topics"]
    same = plain == group.get("plain", False)
    header = (f"🔄 Migrar grupo · {name}\n📁 {forum.desktop.project.name}\n"
              f"ID · {group['chat']}" + (f" → {chat}" if group["chat"] != chat else "") +
              ("\nDestino · grupo sem tópicos" if plain else "\nDestino · grupo com tópicos"))
    if action == "topics_m_apply":
        _, number, expected, saved, title = args
        if expected != (group, name, plain):
            raise DesktopError(instructions(STALE))
        result = await apply(forum, owner, context, number, expected, saved, title)
        return await panel(update, context, result, [TOPICS, HOME])
    if action == "topics_m_review":
        number = args[1]
        saved, title = None, ""
        if number is not None:
            if rows[number].get("recovery"):
                raise DesktopError("Recupere o histórico antes de migrar esta conversa.")
            saved = rows[number]["saved"]
            service = forum.desktop.topic_session(None)
            service.topic_origin = rows[number].get("origin")
            view, title = await restore_snapshot(service, owner, forum.scope, saved, private=False)
            title = title_forum(title)
            header += f"\n\n💬 {title} · {view.thread_id[-8:]}\n👤 {service.route.title}"
            if not plain and not same:
                header += "\nSerá criado um tópico com o título da conversa."
            header += "\nO novo fixado mostrará o título e os limites."
        else:
            header += "\n\nConfigurar manualmente deixa o grupo sem conversa ativa."
        header += ("\n\nSomente a seleção confirmada ficará vinculada. Os históricos originais ficam no Codex."
                   "\nMensagens e fixados antigos permanecem no Telegram.")
        if not plain:
            header += "\nA sincronização começará no modo assistido se a retomada estiver ativa."
        if group["chat"] != chat:
            header += "\nConfirme também no PC."
        return await panel(update, context, header,
                           [("✅ Confirmar migração", ("topics_m_apply", token, number,
                                                      (group, name, plain), saved, title)), TOPICS])
    buttons = []
    if rows and (plain or (not same and not move.get("attempt"))):
        page = args[1] if action == "topics_m_page" else 0
        labels = {account_proof(forum.desktop, owner, forum.scope, r): r.title
                  for r in forum.desktop.routes(owner) if r.granted}
        header += "\n\nEscolha a conversa que continuará ativa. Confira o título antes de confirmar."
        for num, row in list(rows.items())[page*8:page*8+8]:
            saved = row["saved"]
            label = labels.get(saved["account"], "Verificar conta")
            text = forum.topic_name(int(num)) or "Conversa · " + saved["thread_id"][-8:]
            buttons.append((f"💬 {text[:25]} · {label}", ("topics_m_review", token, num)))
        if page:
            buttons.append(("Anteriores", ("topics_m_page", token, page-1)))
        if len(rows) > (page+1)*8:
            buttons.append(("Próximas", ("topics_m_page", token, page+1)))
    elif move.get("attempt"):
        header += f"\n\n⚠️ Criação incerta. Confira o grupo. Configure manualmente e use {command_ref('link')} no tópico existente."
    buttons.extend([("⚙️ Configurar manualmente", ("topics_m_review", token, None)),
                    ("🔓 Desvincular grupo", ("topics_remove", group["key"]))])
    return await panel(update, context, header, buttons + links + [HOME])


def idle(service, context):
    if (service.running or service.outbox.busy() or service._lock.locked()
            or any(not t.done() for t in context.bot_data.get("reply_tasks", ()))):
        raise DesktopError("Aguarde a conclusão das operações e confira /status.")


async def apply(forum, owner, context, number, expected, saved, title):
    group, name, plain = expected
    move = group["migration"]
    dest = move["chat"]
    service = forum.desktop.topic_session(None)
    idle(service, context)
    if dest != group["chat"]:
        notice = (f"Confirmar novo ID do grupo {name}?\n{group['chat']} → {dest}\n"
                  f"Projeto · {service.project}\nConversa · {title or 'Configuração manual'}")
        if not await asyncio.to_thread(confirm_at_pc, notice, "Telecode AI · Migrar grupo"):
            raise DesktopError("Migração cancelada no PC.")
    if saved:
        if group["topics"][number].get("recovery"):
            raise DesktopError(instructions(STALE))
        service.topic_origin = group["topics"][number].get("origin")
        view, current = await restore_snapshot(service, owner, forum.scope, saved, private=False)
        if title_forum(current) != title or saved != group["topics"][number]["saved"]:
            raise DesktopError(instructions(STALE))
    if await destination(forum, owner, move["token"]) != (group, dest, name, plain):
        raise DesktopError(instructions(STALE))
    idle(service, context)
    if project_key(service.project) != group["project"]:
        raise DesktopError(instructions(STALE))
    topics = {}
    if saved:
        if snapshot(service, owner, forum.scope, view) != saved:
            raise DesktopError(instructions(STALE))
        row = dict(saved=saved, version=secrets.token_hex(12), pin=None)
        if service.topic_origin:
            row["origin"] = service.topic_origin
        num = 1
        if not plain:
            if move.get("attempt") or not group.get("plain"):
                raise DesktopError(instructions(STALE))
            group = dict(group, migration=dict(move, attempt=True, token=secrets.token_hex(12)))
            forum.save(owner, group)
            try:
                created = await forum.bot.create_forum_topic(chat_id=dest, name=title)
                num = created.message_thread_id
                if type(num) is not int or num <= 1:
                    raise DesktopError(instructions(STALE))
            except Exception:
                raise DesktopError(f"Criação incerta. Confira o grupo e abra {command_ref('topics')} antes de repetir.") from None
            from bot.topic_directory import seal
            from bot.topic_icons import original
            row.update(title_hash=title_hash(title), name_box=seal(title), original_icon=original(created))
            if await destination(forum, owner, group["migration"]["token"]) != (group, dest, name, plain):
                raise DesktopError(instructions(STALE))
            idle(service, context)
            if snapshot(service, owner, forum.scope, view) != saved:
                raise DesktopError(instructions(STALE))
        topics[str(num)] = row
    new = dict(chat=dest, project=group["project"], path=str(service.project), plain=plain,
               key=secrets.token_hex(12), topics=topics, since=int(time.time()), sync="assist")
    for field in ("indicators", "indicator_mode"):
        if field in group:
            new[field] = group[field]
    if not plain and saved:
        new["sync_account"] = dict(saved, thread_id=None, tree=None)
    if forum.load(owner) != group or project_key(service.project) != group["project"]:
        raise DesktopError(instructions(STALE))
    save_forum(forum.gate, owner, forum.scope, new, chat=dest, expected=group["key"], source=group["chat"])
    root = context.bot_data["forum"]
    if dest != forum.chat:
        root.children.pop(forum.chat, None)
        previous = root.children.pop(dest, None)
        if previous:
            previous.reset()
        if forum is not root:
            root.children[dest] = forum
    root.focus = dest
    forum.sessions.clear()
    forum.topic_names.clear()
    forum.topic_icons.clear()
    forum.indicators.clear()
    forum.linked_titles.clear()
    if not plain and saved:
        forum.topic_names[num] = title
    forum.group, forum.chat, forum.request = new, dest, None
    from bot.group_commands import register, unregister
    if dest != group["chat"]:
        await unregister(forum.bot, owner, group["chat"])
    await register(forum, owner, new)
    if saved:
        try:
            session = forum.session(owner, new, num)
            session.use(service.route, service.session, view, current)
            await session.pin(force=True)
        except Exception:
            return f"⚠️ Migração registrada. Confira {command_ref('topics')} e use {command_ref('refresh')} no destino para verificar o fixado."
    return "✅ Grupo migrado. " + ("Conversa preservada · " + title if saved else f"Escolha uma conversa em {command_ref('topics')}.")
