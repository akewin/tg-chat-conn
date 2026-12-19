"""Retomada privada. A preferência identifica a seleção, nunca autoriza um envio."""

import asyncio
import logging
import time

from core.account_desktop import AccountDesktop
from core.conversation_routes import project_key, verify_route
from core.desktop_rpc import DesktopError
from core.telegram_settings import preferences, save_selection
from core.usage_profiles import scope_for, verify_scope

logger = logging.getLogger(__name__)


def _proof(service, owner, scope, kind, *parts):
    return service.gate.usage_catalog_proof(owner, f"selection:v1:{kind}:{scope}", parts)


def account_proof(service, owner, scope, route):
    key = project_key(service.project) if service.project else None
    return project_account_proof(service, owner, scope, route, key)


def project_account_proof(service, owner, scope, route, key, *, enabled=None):
    return _proof(service, owner, scope, "account", key, service.allow_input if enabled is None else enabled,
                  isinstance(service, AccountDesktop),
                  (route.tag, route.profile_id, route.kind) if route else None)


def snapshot(service, owner, scope, view):
    route = getattr(service, "route", None)
    if route:
        verify_route(service.gate, owner, service.project, route)
        stamp = (route.tag, service.session)
    else:
        stamp = service.selected
    if not stamp or not all(stamp):
        return None
    return {
        "account": account_proof(service, owner, scope, route),
        "session": _proof(service, owner, scope, "session", stamp),
        "thread_id": view.thread_id if view else None,
        "tree": _proof(service, owner, scope, "tree", view.session, view.provider) if view else None,
    }


def remember(context, owner, *, scope=None, enabled=None):
    data = context.bot_data
    if "active_pin" not in data and enabled is None:
        return  # Sem o menu privado, não persistir a navegação.
    service = data["desktop"]
    scope = scope or scope_for(service.gate, owner)
    if data.get("menu_scope", scope) != scope:
        raise DesktopError("Pareamento alterado. Abra /menu.")
    view = context.user_data.get("link")
    saved = None if enabled is False else snapshot(service, owner, scope, view)
    save_selection(service.gate, owner, scope, saved, enabled=enabled)
    if enabled is False and "forum" in data:
        data["forum"].pause_sync()
    if enabled and "forum" in data:
        forum = data["forum"]
        forum.persist(owner, scope)


def forget_route(service, owner, route):
    saved = preferences(service.gate, owner, route.scope).get("selection")
    if saved and saved["account"] == account_proof(service, owner, route.scope, route):
        save_selection(service.gate, owner, route.scope, None)


async def restore_snapshot(service, owner, scope, saved, *, private=True):
    if account_proof(service, owner, scope, None) == saved["account"]:
        current = await service.accounts(owner)
        if _proof(service, owner, scope, "session", current.stamp) != saved["session"]:
            raise DesktopError("Sessão local alterada.")
        await service.select(owner, current)
    elif isinstance(service, AccountDesktop):
        matches = [r for r in service.routes(owner) if r.granted
                   and account_proof(service, owner, scope, r) == saved["account"]]
        if len(matches) != 1:
            raise DesktopError("Seleção indisponível.")
        await service.choose(owner, matches[0], thread_id=saved["thread_id"])
    else:
        raise DesktopError("Modo ou projeto alterado.")
    verify_scope(service.gate, owner, scope)
    account = snapshot(service, owner, scope, None)
    if not account or account["session"] != saved["session"]:
        raise DesktopError("Sessão alterada.")
    tid = saved["thread_id"]
    view = name = None
    if tid:
        view, title, _, _ = await service.history(owner, tid, structured=True)
        if _proof(service, owner, scope, "session", view.stamp) != saved["session"]:
            raise DesktopError("Conta alterada.")
        name = " ".join(title.split())
    if (snapshot(service, owner, scope, view) != saved
            or (private and preferences(service.gate, owner, scope).get("selection") != saved)):
        raise DesktopError("Seleção alterada.")
    return view, name


async def restore_selection(application, owner):
    data = application.bot_data
    service = data["desktop"]
    state = application.user_data[owner]
    state.clear()
    view = name = None
    try:
        scope = scope_for(service.gate, owner)
        data["menu_scope"] = scope
        saved = preferences(service.gate, owner, scope).get("selection")
        if saved:
            async with asyncio.timeout(75):
                view, name = await restore_snapshot(service, owner, scope, saved)
            if view:
                state.update(link=view, selected=view.thread_id, active_name=name)
    except Exception as exc:
        service.selected = None
        if isinstance(service, AccountDesktop):
            service.route = service.session = None
        logger.warning("Seleção não restaurada (%s).", type(exc).__name__)
    await data["active_pin"].update(owner, view, name)
    data["ready_at"] = int(time.time())
    if view:
        state["restored_at"] = data["ready_at"]


async def fresh_target(update, context, owner):
    state = context.user_data
    since = state.get("restored_at")
    date = getattr(update.message, "date", None)
    if since is None or not date or date.timestamp() <= since:
        return None
    state.pop("restored_at")
    service = context.bot_data["desktop"]
    previous = state["link"]
    if not previous.method or service.outbox.pending(previous.thread_id):
        return None
    view, title, _, _ = await service.history(owner, previous.thread_id, previous=previous, structured=True)
    if view != previous or not view.method or service.outbox.pending(previous.thread_id):
        return None
    verify_scope(service.gate, owner, context.bot_data["menu_scope"])
    return view, " ".join(title.split()), time.monotonic()
