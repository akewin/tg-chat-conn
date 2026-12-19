"""Seletor vinculado à conversa verificada e acompanhamento sem novo pedido ao modelo."""
import secrets
import time

from core.command_names import command_ref
from bot.desktop_ui import HOME, quick_keys
from core.desktop_rpc import DesktopError
from core.prompt_usage import choice, configure, options, pin_detail, title


async def selector(context, owner, topic=None, action=(), update=None):
    from bot.desktop_panels import panel
    from bot.private_menu import refresh_pin
    service = topic.service if topic else context.bot_data["desktop"]
    view = topic.view if topic else context.user_data.get("link")
    route = getattr(service, "route", None)
    if not view or not route:
        raise DesktopError(f"Escolha uma conta e abra a conversa antes de usar {command_ref('model')}.")
    if not topic:
        context.user_data.pop("target", None)
    if action:
        expected, page, pair, mode = action
        if expected != view or expected.preference != view.preference:
            raise DesktopError(f"Conversa alterada. Use {command_ref('model')}.")
    else:
        page, pair, mode = 0, None, None
    pairs = await options(service, owner, view)
    if topic:
        await topic.guard()
    elif context.user_data.get("link") != view:
        raise DesktopError("Conversa alterada.")
    before = choice(service, owner, view, route.scope)
    if action and before != expected.preference:
        raise DesktopError(f"Seleção alterada. Use {command_ref('model')} novamente.")
    if pair and pair not in pairs:
        raise DesktopError(f"Opção indisponível. Consulte {command_ref('model')}.")
    if mode:
        configure(service, owner, view, route.scope, pair, mode, before)
        if topic:
            await topic.read()
            await topic.pin()
            return await topic.post("✅ Modelo atualizado · " + title(topic.view.preference or topic.view.model_pair))
        current, name, _, _ = await service.history(owner, view.thread_id, previous=view, structured=True)
        context.user_data.update(link=current, active_name=name)
        if current.method == "turn/start" and not service.outbox.pending(current.thread_id):
            context.user_data["target"] = (current, name, time.monotonic())
        await refresh_pin(context, owner)
        return await panel(update, context, "✅ Modelo atualizado\n\n" +
                           pin_detail(service, owner, route.scope, current, route.tag), [HOME])
    from dataclasses import replace
    view = replace(view, preference=before)
    if topic:
        topic.view = view
    else:
        context.user_data["link"] = view
    text = "🧠 Modelo e esforço\n\n" + pin_detail(service, owner, route.scope, view, route.tag)
    if pair:
        text += "\n\nAplicar " + title(pair) + " aos envios pelo Telecode AI?"
        buttons = [("📌 Fixar na conversa", (view, page, pair, "fixed")),
                   ("1️⃣ Apenas próximo envio", (view, page, pair, "once")),
                   ("Voltar", (view, page, None, None))]
    else:
        text += "\n\nEscolha uma combinação disponível na conta. O padrão usa a retomada do Codex."
        buttons = [(title(p), (view, page, p, None)) for p in pairs[page:page+7]]
        for label, step in (("⬅️ Anteriores", -7), ("Mais opções ➡️", 7)):
            if 0 <= page+step < len(pairs):
                buttons.append((label, (view, page+step, None, None)))
        buttons.append(("🔄 Padrão do Codex", (view, page, None, "auto")))
    if topic:
        nonce = secrets.token_hex(8)
        mid = await topic.post(text, keyboard=quick_keys(
            [[(label, f"{nonce}:{i}")] for i, (label, _) in enumerate(buttons)], "topic"))
        topic.model_menu = (mid, nonce, time.monotonic(), buttons)
        return
    await panel(update, context, text, [(label, ("model", *args)) for label, args in buttons] + [HOME])


def meter_for(service, client):
    meter = getattr(getattr(service, "_executor", None), "meter", None)
    return meter if meter and meter.client == client else None
