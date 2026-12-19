"""Reserva semanal local. Não altera a cota do provedor."""
from dataclasses import replace
from datetime import datetime
import time

from core.desktop_rpc import DesktopError
from core.usage_goals import fmt, recent

KEY = "@weekly-reserve"
BLOCK = "❄️ Saldo semanal reservado. Libere em /contas → Opções de contas → Reserva semanal ou escolha outra conta."
WINDOW = 18000


def settings(gate, owner, scope):
    from core.consumption import record
    with record(gate, owner, scope, KEY, time.time()) as state:
        return dict(state)


def percent(cfg, tag):
    return cfg.get("accounts", {}).get(tag, cfg.get("percent", 3)) if cfg.get("enabled") else 0


def summary(cfg, tag=None, end=None):
    if tag is None:
        return ("Ativa" if cfg.get("enabled") else "Desativada") + f" · padrão {cfg.get('percent', 3)}%"
    custom = cfg.get("accounts", {}).get(tag)
    text = "Usa padrão" if custom is None else f"Individual · {custom}%"
    until = cfg.get("released", {}).get(tag, 0)
    if until == end and until > time.time():
        text += datetime.fromtimestamp(until).strftime(" · liberada até %d/%m %H:%M")
    return text


def change(gate, owner, scope, expected, op, tag=None, value=None):
    from core.consumption import record
    from core.usage_profiles import list_accounts
    now = time.time()
    if tag is not None and tag not in {a.tag for a in list_accounts(gate, owner, scope)}:
        raise DesktopError("Conta indisponível.")
    if op == "release":
        with record(gate, owner, scope, tag, now) as account:
            if not percent(expected, tag) or not value or account.get("end") != value or value <= now:
                raise DesktopError("Atualize os limites antes de liberar a reserva.")
    with record(gate, owner, scope, KEY, now) as cfg:
        if cfg != expected:
            raise DesktopError("A reserva mudou. Abra o painel novamente.")
        if op == "toggle" and tag is None:
            cfg["enabled"] = not cfg.get("enabled")
        elif op == "set" and type(value) is int and 0 <= value <= 15:
            if tag is None:
                if not value:
                    raise DesktopError("Escolha de 1 a 15%.")
                cfg["percent"] = value
            else:
                cfg.setdefault("accounts", {})[tag] = value
                cfg.get("released", {}).pop(tag, None)
        elif op == "inherit" and tag:
            cfg.get("accounts", {}).pop(tag, None)
            cfg.get("released", {}).pop(tag, None)
        elif op == "release" and tag:
            cfg.setdefault("released", {})[tag] = value
        else:
            raise DesktopError("Opção de reserva inválida.")


def cycle_end(gate, owner, scope, tag):
    from core.consumption import record
    with record(gate, owner, scope, tag, time.time()) as account:
        return account.get("end")


def last_window(soon, target):
    # Se o prazo coincidir com uma renovação, a janela que termina ali é a última.
    return soon + ((target - soon - 1) // WINDOW) * WINDOW if soon < target else None


def apply(status, cfg, tag, now, peers, state):
    amount = percent(cfg, tag)
    week = status.remaining[1]
    soon, end = status.resets
    goal = status.goal
    if not amount or not week or not goal or not soon or not end or soon <= now:
        state.pop("reserve_window", None)
        return status
    manual = cfg.get("released", {}).get(tag) == end
    start = last_window(soon, status.target)
    held = 0
    if not manual and start:
        hours = (status.target - start) / 3600
        speed = min(goal.share / 5, goal.forecast) if status.measured else goal.share / 5
        if goal.actual:
            speed = min(speed, goal.actual[0])
        capacity = speed * hours
        # Repartir o ritmo conjunto durante janelas finais sobrepostas.
        rates = [goal.actual[0]] if goal.actual else []
        competing = 0
        for other, data in peers():
            meta = data.get("reserve_window")
            if not meta or not percent(cfg, other):
                continue
            stamp, begin, finish, renewal, balance = meta
            if not 0 <= now - stamp <= 1800 or finish <= start or begin >= status.target or not balance:
                continue
            if cfg.get("released", {}).get(other) == renewal:
                continue
            competing += 1
            rate = recent(data.get("history", []), now)
            if rate:
                rates.append(rate[0])
        if competing:
            total = sum(rates) if len(rates) == competing + 1 else goal.share / 5
            capacity = min(capacity, total * hours / (competing + 1))
        held = min(amount, week, int(capacity * 100) / 100)
    state["reserve_window"] = [int(now), start or int(now), status.target, end, week]
    frozen = held > 0 and week <= held
    if held:
        note = f"❄️ Reserva · {fmt(held)}% · livre {fmt(week-held)}%" + datetime.fromtimestamp(start).strftime("\n🔓 Liberação prevista · %d/%m %H:%M")
    else:
        note = "🔓 Reserva liberada · " + ("manual" if manual else "última janela" if not start else "risco de sobra")

    def decorate(text):
        if frozen:
            text = text.replace("🟢 Disponível", "❄️ Saldo reservado")
        return text + "\n" + note

    key = status.priority
    if frozen:
        key = (1, start)
    elif not start and status.eligible and not manual and key[0] == 0:
        key = (-0.5, *key[1:])
    return replace(status, reserved=held, frozen=frozen, reserve_note=note,
                   eligible=status.eligible and not frozen, priority=key,
                   window_lines=status.window_lines + len(note.splitlines()),
                   compact=decorate(status.compact), text=decorate(status.text), relative=decorate(status.relative))


def may_hold(service, owner, route, balances):
    if balances[1] is None or balances[1] > 15:
        return False
    try:
        return balances[1] <= percent(settings(service.gate, owner, route.scope), route.tag)
    except (DesktopError, OSError):
        return False


def guard(gate, owner, scope, tag, data):
    from core.consumption import observed
    if percent(settings(gate, owner, scope), tag):
        status = observed(gate, owner, scope, tag, data, time.time(), strict=True)
        if status.frozen:
            raise DesktopError(BLOCK)
        if not status.eligible or not status.reserve_note:
            raise DesktopError("Não foi possível validar a reserva semanal. Confira /limites.")
