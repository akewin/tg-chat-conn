"""Uma conversa original por conta e projeto. O apelido é apenas o título inicial."""
import asyncio
import logging
from types import SimpleNamespace

from core.command_names import command_ref
from bot.desktop_panels import panel
from bot.desktop_ui import ACCOUNTS, CHATS, HOME
from bot.selection import snapshot
from core.conversation_routes import verify_route
from core.desktop_rpc import DesktopError
from core.telegram_settings import exclusive_chats, exclusive_key, preferences, reserve_exclusive

logger = logging.getLogger(__name__)
PRIVATE = ("🔒 Conversas exclusivas", ("exclusive", None))
STALE = "A conta ou o projeto mudou. Abra Conversas exclusivas novamente."
PENDING = "Criação anterior sem ID confirmado. Confira o Codex no PC. Não vou criar outra conversa."


def verify_choice(service, owner, route, title):
    verify_route(service.gate, owner, service.project, route)
    rows = service.routes(owner)
    if rows[rows.index(route)].title != title:
        raise DesktopError(STALE)
    if not preferences(service.gate, owner, route.scope).get("auto_restore", True):
        raise DesktopError("Ative a retomada automática em Permissões para usar conversas exclusivas.")
    if service.running or service.outbox.busy():
        raise DesktopError("Conclua o envio pendente em /status.")


async def prepare(desktop, owner, route, title, forum=None, key=None):
    """Somente selecionar uma sessão autorizada e criar ou ler a conversa, sem iniciar turno."""
    service = desktop.topic_session(None)

    async def guard():
        if forum:
            group = await forum.check(owner, key)
            if group.get("plain"):
                raise DesktopError("Use um grupo com tópicos para criar os vínculos exclusivos.")
        verify_choice(service, owner, route, title)

    await guard()
    await service.choose(owner, route)
    bindings = exclusive_chats(service.gate, owner, route.scope)
    ref = exclusive_key(route)
    if ref in bindings:
        tid = bindings[ref]
        if tid is None:
            raise DesktopError(PENDING)
    else:
        def remember_id(tid):
            reserve_exclusive(service.gate, owner, route, tid)

        tid = await service.create_topic(owner, route.name, remember_id, guard, exclusive=True)
    if exclusive_chats(service.gate, owner, route.scope).get(ref) != tid or not tid:
        raise DesktopError(STALE)
    view, name, _, _ = await service.history(owner, tid, structured=True)
    if view.thread_id != tid or view.session != tid or not view.provider:
        raise DesktopError(STALE)
    verify_choice(service, owner, route, title)
    return service, view, name


async def bind(forum, owner, key, route, title):
    from bot.forum import title_forum
    group = await forum.check(owner, key)
    verify_choice(forum.desktop, owner, route, title)
    tid = exclusive_chats(forum.gate, owner, route.scope).get(exclusive_key(route))
    if tid and any(row["saved"]["thread_id"] == tid for row in group["topics"].values()):
        return False
    service, view, name = await prepare(forum.desktop, owner, route, title, forum, key)
    selection = SimpleNamespace(user_data=dict(link=view, selected=view.thread_id))
    saved = snapshot(service, owner, forum.scope, view)
    return await forum.link(owner, selection, key, None, saved, title_forum(name), None, service=service)


async def sync_names(root, owner, *, tag=None, state=None, pin=None):
    """Sincronizar cada destino pelo ID assinado. Repetir somente operações idempotentes."""
    from bot.forum import title_hash
    from core.conversation_routes import project_key
    from core.telegram_settings import finish_exclusive_rename, forums
    from core.security import policy

    root.load(owner)
    prefs = preferences(root.gate, owner, root.scope)
    pending = [ref for ref in prefs.get("exclusive_renames", []) if tag is None or ref[64:] == tag]
    for ref in pending:
        try:
            policy.require()
            groups = [g for g in forums(prefs).values() if g["project"] == ref[:64]]
            desktop = root.desktop
            if project_key(desktop.project) != ref[:64]:
                if not groups:
                    continue
                desktop = root.target(owner, groups[0]["chat"]).desktop
            if not desktop.allow_input or desktop.running or desktop.outbox.busy():
                continue
            route = next((r for r in desktop.routes(owner) if r.granted and exclusive_key(r) == ref), None)
            if not route:
                continue
            tid = prefs["exclusive_chats"][ref]
            service = desktop.topic_session(None)
            async with asyncio.timeout(50):
                await service.choose(owner, route)
                view = await service.rename_exclusive(owner, tid)
            if (state and state.get("selected") == tid and state.get("link")
                    and state["link"].stamp == view.stamp and root.desktop.route == route):
                state.update(link=view, active_name=route.name)
                state.pop("target", None)
                if pin:
                    await pin.update(owner, view, route.name)
            complete = True
            for group in groups:
                for number, row in group["topics"].items():
                    if row["saved"]["thread_id"] != tid:
                        continue
                    try:
                        policy.require()
                        forum = root.target(owner, group["chat"])
                        current = await forum.check(owner, group["key"])
                        forum.binding(owner, group["key"], int(number), row["version"])
                        topic = forum.session(owner, current, int(number))
                        if snapshot(service, owner, route.scope, view) != topic.saved:
                            raise DesktopError(STALE)
                        topic.clear()
                        topic.use(route, service.session, view, route.name)
                        await topic.pin()
                        linked = topic.validate()
                        if topic.follows_title(linked) and linked.get("title_hash") != title_hash(route.name):
                            complete = False
                    except Exception as exc:
                        logger.warning("Título de tópico pendente (%s)", type(exc).__name__)
                        complete = False
            if complete:
                finish_exclusive_rename(root.gate, owner, route, tid)
        except Exception as exc:
            logger.warning("Apelido da conversa pendente (%s)", type(exc).__name__)
    return any(ref in pending for ref in preferences(root.gate, owner, root.scope).get("exclusive_renames", []))


async def menu(update, context, target, page=0, choices=None, confirmed=False):
    from bot.conversation_accounts import ranked_routes
    from core.limit_display import order_key
    from core.usage_profiles import scope_for
    owner = update.effective_user.id
    state = context.user_data
    state.pop("target", None)
    service = context.bot_data["desktop"]
    scope = scope_for(service.gate, owner)
    forum = key = None
    heading = f"🔒 Conversas exclusivas\n📁 {service.project.name[:60]}"
    back = CHATS
    linked = set()
    if target:
        chat, key = target
        forum = context.bot_data["forum"].target(owner, chat)
        group = await forum.check(owner, key)
        if group.get("plain") or forum.desktop.project != service.project:
            raise DesktopError("Use um grupo com tópicos para criar os vínculos exclusivos.")
        heading += "\n🗂 " + forum.group_name[:70]
        linked = {t["saved"]["thread_id"] for t in group["topics"].values()}
        back = ("🗂 Tópicos", ("topics_open", chat, key))
    if not preferences(service.gate, owner, scope).get("auto_restore", True):
        raise DesktopError("Ative a retomada automática em Permissões para usar conversas exclusivas.")
    if choices is None:
        rows = service.routes(owner)
        _, limits = await ranked_routes(context, service, owner, scope, rows)
        bindings = exclusive_chats(service.gate, owner, scope)
        options = [(r, r.title) for r in sorted(rows, key=lambda r: (order_key(r.name, limits.get(r.tag), True), r.number))
                   if r.granted and bindings.get(exclusive_key(r)) not in linked]
        buttons = []
        for route, title in options[page*6:page*6+6]:
            exists = exclusive_key(route) in bindings
            verb = ("Vincular" if forum else "Abrir") if exists else "Criar"
            buttons.append((f"{verb} · {title}", ("exclusive", target, page, ((route, title),))))
        if forum and len(options) > 1:
            buttons.append((f"➕ Todas as contas restantes · {len(options)}", ("exclusive", target, page, tuple(options))))
        if page:
            buttons.append(("Anteriores", ("exclusive", target, page-1)))
        if (page+1)*6 < len(options):
            buttons.append(("Próximas", ("exclusive", target, page+1)))
        info = ("Uma conversa por conta neste projeto. O título inicial é o apelido. "
                "A conta é fixa, mesmo quando o saldo acaba.")
        if not options:
            info += f"\n\nNenhuma conta autorizada pendente. Confira {command_ref('accounts')}."
        return await panel(update, context, heading + "\n\n" + info, buttons + [back, ACCOUNTS, HOME])
    if not choices or (not forum and len(choices) != 1):
        raise DesktopError(STALE)
    for route, title in choices:
        verify_choice(service, owner, route, title)
    if not confirmed:
        action = "Criar ou vincular tópicos" if forum else "Criar ou abrir no privado"
        info = ("O grupo verá os títulos e limites. Cada conta terá seu próprio tópico." if forum else
                "Esta será a conversa ativa no privado.")
        names = "\n".join("👤 " + title for _, title in choices[:50])
        if len(choices) > 50:
            names += f"\nE mais {len(choices)-50} contas autorizadas deste projeto."
        return await panel(update, context, heading + "\n\n" + names + "\n\n" + info +
                           "\n\nConversas exclusivas existentes serão reutilizadas. A conta não poderá ser trocada. "
                           "Nenhum prompt será enviado.",
                           [("✅ " + action, ("exclusive", target, page, choices, True)), ("Cancelar", ("exclusive", target, page))])
    if not forum:
        from bot.desktop import show_history
        route, title = choices[0]
        selected, view, _ = await prepare(service, owner, route, title)
        service.route, service.session = selected.route, selected.session
        state.clear()
        return await show_history(update, context, view.thread_id, previous=view)
    done = skipped = 0
    for index, (route, title) in enumerate(choices):
        if index and index % 5 == 0:
            await panel(update, context, heading + f"\n\n⏳ {index} de {len(choices)} · {done} vinculados")
        try:
            result = await bind(forum, owner, key, route, title)
        except Exception as exc:
            detail = str(exc) if isinstance(exc, DesktopError) else "Confira o grupo antes de tentar novamente."
            return await panel(update, context, heading + f"\n\n⚠️ Pausado · {title}\n{detail}\n\nVinculados · {done}",
                               [back, HOME])
        if not result:
            skipped += 1
        else:
            done += 1
            if result.startswith("⚠️"):
                return await panel(update, context, heading + f"\n\nVinculados · {done}\n{result}", [back, HOME])
    await panel(update, context, heading + f"\n\n✅ Vinculados · {done}\nJá existentes · {skipped}\n\n"
                "Abra o tópico no grupo e confira o fixado.", [back, HOME])
