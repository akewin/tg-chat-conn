"""Seletor vinculado à conversa verificada e acompanhamento sem novo pedido ao modelo."""
import secrets
import time
import unicodedata

from core.command_names import command_ref
from bot.desktop_ui import HOME, quick_keys
from core.desktop_rpc import DesktopError
from core.prompt_usage import choice, configure, options, pin_detail, title, EFFORT, level_label


def normalize(text):
    return "".join(c for c in unicodedata.normalize("NFD", text.casefold())
                   if not unicodedata.combining(c) and not c.isspace())


def levels(pairs, model):
    order = list(EFFORT)
    return sorted((e for m, e in pairs if m == model),
                  key=lambda e: order.index(e) if e in order else len(order))


def shortcut(text, available, default):
    words = text.split()
    once = normalize(words[-1]) in ("1x", "once")
    key = normalize(" ".join(words[:-1] if once else words))
    aliases = {"nenhum": "none", "auto": default, "padrao": default}
    aliases.update({normalize(level_label(e)): e for e in available})
    value = aliases.get(key, key)
    if value not in available:
        raise DesktopError(f"Esforço indisponível. Veja as opções em {command_ref('effort')}.")
    return value, "once" if once else "fixed"


async def topic_menu(topic, text, buttons, *, limits=False):
    nonce = secrets.token_hex(8)
    rows = []
    for i, (label, args) in enumerate(buttons):
        if not (args[-1] in ("quick-fixed", "quick-once") and i % 2):
            rows.append([])
        rows[-1].append((label, f"{nonce}:{i}"))
    mid = await topic.post(text, keyboard=quick_keys(rows, "topic"), limits=limits)
    topic.model_menu = (mid, nonce, time.monotonic(), buttons)


async def selector(context, owner, topic=None, action=(), update=None, effort=None):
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
    pairs, defaults, observed = await options(service, owner, view, details=True)
    if topic:
        await topic.guard()
    elif context.user_data.get("link") != view:
        raise DesktopError("Conversa alterada.")
    before = choice(service, owner, view, route.scope)
    if action and before != expected.preference:
        raise DesktopError(f"Seleção alterada. Use {command_ref('model')} novamente.")
    current = before or observed
    model = current[0]
    available = levels(pairs, model)
    quick = mode in ("quick-fixed", "quick-once")
    if (effort is not None or quick or mode in ("levels", "temporary")) and not available:
        raise DesktopError(f"Modelo atual não confirmado nesta conta. Escolha em {command_ref('model')}.")
    if (quick or mode in ("levels", "temporary")) and not before and expected.model_pair[0] != model:
        raise DesktopError(f"Modelo alterado. Consulte {command_ref('effort')}.")
    if quick:
        if pair[0] != model:
            raise DesktopError("Modelo alterado. Consulte novamente.")
        mode = mode.removeprefix("quick-")
    if effort is not None:
        if effort.strip():
            level, mode = shortcut(effort, available, defaults.get(model))
            pair = (model, level)
        else:
            mode = "levels"
    if mode == "pick":
        if pair[0] not in defaults:
            raise DesktopError("Modelo indisponível.")
    elif pair and pair not in pairs:
        raise DesktopError(f"Opção indisponível. Consulte {command_ref('model')}.")
    if mode in ("fixed", "once", "auto"):
        note = "✅ " + {"once": "Somente próximo envio", "fixed": "Fixado na conversa",
                        "auto": "Padrão do Codex"}[mode]
        configure(service, owner, view, route.scope, pair, mode, before)
        if topic:
            await topic.read()
            await topic.pin()
            return await topic.post(note + "\n\n" + title(topic.view.preference or topic.view.model_pair))
        current, name, _, _ = await service.history(owner, view.thread_id, previous=view, structured=True)
        context.user_data.update(link=current, active_name=name)
        if current.method == "turn/start" and not service.outbox.pending(current.thread_id):
            context.user_data["target"] = (current, name, time.monotonic())
        await refresh_pin(context, owner)
        return await panel(update, context, note + "\n\n" +
                           pin_detail(service, owner, route.scope, current, route.tag), [HOME])
    from dataclasses import replace
    view = replace(view, preference=before, model_pair=observed)
    if topic:
        topic.view = view
    else:
        context.user_data["link"] = view
    text = "🧠 Modelo e esforço\n\n" + pin_detail(service, owner, route.scope, view, route.tag)
    if mode in ("levels", "temporary"):
        once = mode == "temporary"
        name = topic.name if topic else context.user_data.get("active_name")
        text = "⚡ Esforço de raciocínio"
        if name:
            text += f"\n\n💬 {name[:70]}"
        text += f"\n👤 {route.title}\n🤖 {title(current)}"
        if before and before[2] == "once":
            text += " · próximo envio"
        text += "\n\nToque para aplicar " + ("ao próximo envio." if once else "nesta conversa.")
        buttons = [(("✅ " if current[1] == e else "") + level_label(e),
                    (view, 0, (model, e), "quick-once" if once else "quick-fixed")) for e in available]
        default = defaults.get(model)
        if default in available:
            buttons.append(("🔄 Padrão · " + level_label(default),
                            (view, 0, (model, default), "once" if once else "fixed")))
        buttons += [("1️⃣ Só o próximo envio" if once else "📌 Nesta conversa",
                     (view, 0, None, "levels" if once else "temporary")),
                    ("🤖 Alterar modelo", (view, 0, None, None))]
    elif mode == "pick":
        text += f"\n\nEscolha o esforço para {pair[0]}."
        buttons = [(level_label(e), (view, page, (pair[0], e), None)) for e in levels(pairs, pair[0])]
        buttons.append(("⬅️ Voltar", (view, page, None, None)))
    elif pair:
        text += "\n\nAplicar " + title(pair) + " aos envios pelo Telecode AI?"
        buttons = [("📌 Fixar na conversa", (view, page, pair, "fixed")),
                   ("1️⃣ Apenas próximo envio", (view, page, pair, "once")),
                   ("Voltar", (view, page, None, None))]
    else:
        models = list(dict.fromkeys(m for m, _ in pairs))
        buttons = []
        if available:
            buttons.append(("⚡ Alterar esforço", (view, 0, None, "levels")))
        for m in models[page:page+7]:
            values = levels(pairs, m)
            level = current[1] if current[1] in values else values[0] if len(values) == 1 else None
            label = title((m, level)) if level else m
            buttons.append((label, (view, page, (m, level), None if level else "pick")))
        for label, step in (("⬅️ Anteriores", -7), ("Mais opções ➡️", 7)):
            if 0 <= page+step < len(models):
                buttons.append((label, (view, page+step, None, None)))
        buttons.append(("🔄 Padrão do Codex", (view, page, None, "auto")))
    if topic:
        return await topic_menu(topic, text, buttons)
    await panel(update, context, text, [(label, ("model", *args)) for label, args in buttons] + [HOME])


def meter_for(service, client):
    meter = getattr(getattr(service, "_executor", None), "meter", None)
    return meter if meter and meter.client == client else None
