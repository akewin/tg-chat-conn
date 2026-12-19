"""Revisão privada descartável. A continuidade nunca concede permissão para enviar."""
from dataclasses import dataclass, field
import time

from core.command_names import command_ref
from bot.desktop_panels import PAGE_TTL, _binding, panel
from bot.turn_report import Delivery
from core.desktop_rpc import DesktopError


@dataclass(frozen=True)
class Draft:
    text: str = field(repr=False)
    delivery: Delivery
    destination: tuple = field(repr=False)
    abort_stamp: tuple = field(default=(), repr=False)


def destination(service, owner, view):
    scope = _binding(service, owner)
    if not scope or not view or not service.route or view.stamp != (service.route.tag, service.session):
        raise DesktopError(f"Seleção alterada. Confira {command_ref('accounts')}.")
    return scope, view.thread_id, view.session, view.provider


def validate(context, owner, view, draft):
    service = context.bot_data["desktop"]
    state = context.user_data
    active = state.get("link")
    if (not active or not view or state.get("selected") != view.thread_id
            or destination(service, owner, active) != draft.destination
            or destination(service, owner, view) != draft.destination):
        raise DesktopError("Destino alterado. Nada enviado. Abra a conversa novamente.")
    if draft.abort_stamp and (view.abort_stamp != draft.abort_stamp or active.abort_stamp != draft.abort_stamp):
        raise DesktopError("A conversa mudou. Confira o último turno antes de continuar.")
    if time.monotonic() - draft.delivery.started >= PAGE_TTL:
        raise DesktopError("Rascunho expirado. Nada enviado.")


async def hold(update, context, view, draft, reason, *, status=None, preparing=False):
    validate(context, update.effective_user.id, view, draft)
    service = context.bot_data["desktop"]
    if not preparing and not service.running and not service.outbox.pending(view.thread_id):
        from bot.release_watch import automatic
        from bot.selection import snapshot
        from core.lock_diagnostics import diagnosis
        owner = update.effective_user.id
        previous = context.user_data.get("panel")
        detail = await diagnosis(view.thread_id, status or view.status)
        if context.user_data.get("panel") is not previous:
            return
        validate(context, owner, view, draft)
        saved = snapshot(service, owner, service.route.scope, view)
        reason += "\n\n" + detail + "\n\n" + automatic(service, owner, saved)
    return await panel(update, context, reason + "\n\n📝 Rascunho mantido por até 10 min desde a mensagem original.",
                       [("📝 Revisar rascunho", ("review_draft", view, draft)),
                        ("Atualizar conversa", ("read", view.thread_id, None, 0, view)),
                        ("Escolher outra conversa", ("list", None))])


async def latest(update, context, view, draft):
    owner = update.effective_user.id
    service = context.bot_data["desktop"]
    validate(context, owner, view, draft)
    if service.running or service.outbox.pending(view.thread_id):
        await hold(update, context, view, draft, "⏳ Há um envio pendente. Nada enviado. Aguarde a conclusão.")
        return
    current, name, content, _ = await service.history(owner, view.thread_id, previous=view, structured=True)
    validate(context, owner, view, draft)
    if draft.abort_stamp and current.abort_stamp != draft.abort_stamp:
        raise DesktopError("Interrupção não confirmada. Nada enviado. Confira /status.")
    if destination(service, owner, current) != draft.destination:
        raise DesktopError("A sessão mudou. Nada enviado.")
    if (current.method != "turn/start" or current.availability != "available"
            or service.running or service.outbox.pending(view.thread_id)):
        await hold(update, context, view, draft, "🔒 Conversa indisponível. Nada enviado. Aguarde a liberação.",
                   status=current.status)
        return
    name = " ".join(name.split())
    context.user_data.update(link=current, active_name=name)
    changed = (current != view or current.preference != view.preference
               or current.model_pair != view.model_pair or current.desktop_access != view.desktop_access)
    if changed:
        from bot.desktop_ui import body_pages
        pages = list(body_pages(content, 3000))
        last = pages[-1]
        note = "🔄 A conversa mudou. Nada enviado.\n📝 Confira o último turno e revise o rascunho."
        if len(pages) > 1:
            note += f"\n📖 Parte {len(pages)}/{len(pages)}"
        await panel(update, context, note + "\n\n" + last.text, [
            ("📝 Revisar rascunho", ("review_draft", current, draft)),
            ("Cancelar", ("read", current.thread_id, None, 0))], body=last)
        return
    return current
