"""Disponibilidade, renovação e prioridade sem dados de identificação da conta."""

import math
import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime

from core.usage_goals import Goal, fmt


def codex_bucket(data):
    buckets = data.get("rateLimitsByLimitId")
    snapshot = buckets.get("codex") if isinstance(buckets, dict) else None
    if snapshot is None and not buckets:
        snapshot = data.get("rateLimits")
    if not isinstance(snapshot, dict) or snapshot.get("limitId") not in (None, "codex"):
        return {}
    return snapshot


MISSING = "indisponível"


def renewal(timestamp, now):
    if type(timestamp) is not int or not 0 < timestamp < 253402300800:
        return MISSING
    if timestamp <= now:
        return "aguardando atualização"
    minutes = math.ceil((timestamp - now) / 60)
    days, remaining = divmod(minutes, 1440)
    hours, minutes = divmod(remaining, 60)
    parts = [f"{amount}{unit}" for amount, unit in ((days, "d"), (hours, "h"), (minutes, "min")) if amount]
    try:
        local = datetime.fromtimestamp(timestamp).strftime("%d/%m %H:%M")
    except (OSError, OverflowError, ValueError):
        return MISSING
    return f"em {' '.join(parts)} ({local})"


WEEKLY_USE_HOURS = 48


def _countdown(reset, now):
    if not reset or reset <= now:
        return "—"
    minutes = math.ceil((reset - now) / 60)
    days, rest = divmod(minutes, 1440)
    hours, minutes = divmod(rest, 60)
    if days:
        return f"{days}d{hours}h" if hours else f"{days}d"
    if hours:
        return f"{hours}h{minutes:02}" if minutes else f"{hours}h"
    return f"{minutes}min"


def _window(item, now):
    used = item.get("usedPercent")
    reset = item.get("resetsAt")
    if type(reset) is not int or not 0 < reset < 253402300800:
        reset = None
    if (type(used) not in (int, float) or not 0 <= used < math.inf
            or (reset is not None and reset <= now)):
        return None, reset
    return max(0, 100 - used), reset


def _bar(value):
    filled = 0 if value == 0 else 10 if value == 100 else min(9, max(1, round(value / 10)))
    return "▰" * filled + "▱" * (10 - filled)


def global_countdown(status, now, *, dates=False):
    predicted = getattr(status, "forecast_until", None)
    end = status.resets[1]
    if not predicted or not end or not now < predicted < end:
        return ""
    when = renewal(predicted, now)
    if not dates:
        when = when.split(" (")[0]
    return f"🌐 Possível reset global {when} · sem confirmação"


def exhausted_countdown(status, now):
    five, week = status.remaining[:2]
    if week == 0:
        label, stamp = "📆 Semanal", status.resets[1]
    elif five == 0 and week is not None and week > 0:
        label, stamp = "⏳ 5h", status.resets[0]
    else:
        return ""
    text = label + " · " + _when(stamp, now).split(" (")[0]
    if week == 0 and (forecast := global_countdown(status, now)):
        text += "\n" + forecast
    return text


def _when(reset, now):
    value = renewal(reset, now)
    return "renova " + value if value.startswith("em ") else "renovação " + value


@dataclass(frozen=True)
class Availability:
    text: str
    priority: tuple
    compact: str
    remaining: tuple
    relative: str
    eligible: bool
    retry_at: int | None = None
    target: int | None = None
    risk: str = ""
    resets: tuple = (None, None)
    credits: int | None = None
    expiry: int | None = None
    hours_full: float = WEEKLY_USE_HOURS
    measured: bool = False
    goal: Goal | None = None
    overdue: bool = False
    window_lines: int = 0
    forecast_until: int | None = None
    reserved: float = 0
    frozen: bool = False
    reserve_note: str = ""


@dataclass(frozen=True)
class PaceIndicator:
    position: int | None  # 0 a 8, com a meta na posição 4.
    color: str
    label: str


def pace_indicator(status: Availability) -> PaceIndicator | None:
    goal = status.goal
    if not goal or status.overdue:
        return None
    if not goal.rate:
        return PaceIndicator(None, "red", "Sem janela até o prazo")
    if not goal.actual and not status.measured:
        return PaceIndicator(None, "gray", "Aguardando histórico")
    speed = goal.actual[0] if goal.actual else goal.forecast
    if speed == 0:
        return PaceIndicator(0, "red", "0× · parado")
    ratio = speed / goal.rate
    delta = goal.duration(speed) - (goal.target - goal.start) / 3600
    center = .9 <= ratio <= 1.1
    steps = 0 if center else min(4, max(1, round(abs(ratio - 1) * 4)))
    pos = 4 + (steps if ratio > 1 else -steps)
    color = "green" if center else "yellow" if ratio < 1 else "orange"
    if center and delta > 0 and speed * (goal.target - goal.start) / 3600 >= goal.balance:
        color = "yellow"
    if ratio <= .5 or ratio >= 2 or goal.minimum_left >= .005:
        color = "red"
    minutes = round(abs(delta) * 60)
    span = f"{minutes}min" if minutes < 60 else f"{round(minutes/60)}h"
    offset = ("+" if delta > 0 else "−") + span if minutes else "ideal"
    return PaceIndicator(pos, color, f"{fmt(ratio)}× · {offset}")


def availability(data, now, *, target=None, hours_full=WEEKLY_USE_HOURS, measured=False, actual=None, share=15):
    bucket = codex_bucket(data)
    windows = {}
    for key in ("primary", "secondary"):
        item = bucket.get(key)
        if isinstance(item, dict) and type(item.get("windowDurationMins")) is int:
            windows[item["windowDurationMins"]] = _window(item, now)
    short, soon = windows.get(300, (None, None))
    week, end = windows.get(10080, (None, None))
    credits = data.get("rateLimitResetCredits")
    count = credits.get("availableCount") if isinstance(credits, dict) else None
    if type(count) is not int or count < 0:
        count = None
    items = credits.get("credits") if count else None
    expiries = sorted(x["expiresAt"] for x in items if isinstance(x, dict)
                      and x.get("status") == "available" and type(x.get("expiresAt")) is int
                      and now < x["expiresAt"] < 253402300800) if isinstance(items, list) else []
    credit = f"Resets bancados · {count if count is not None else MISSING}"
    if count and expiries:
        credit += " · " + ("primeiro " if count > 1 else "") + "expira " + renewal(expiries[0], now)
    elif count:
        credit += " · validade indisponível"

    eligible = data.get("ordinaryUsageAllowed") is True and all(v is not None and v > 0 for v in (short, week))
    overdue = bool(target and end and target <= now < end and week is not None and week > 0)
    goal = None
    if target and end and week and short is not None and (short > 0 or soon):
        goal = Goal(week, soon if short == 0 else now, target, 100 / hours_full, actual, share, short, soon)
    exhausted = week == 0 or (short == 0 and week is not None)
    if week == 0:
        lines = ["🔴 Limite semanal esgotado · " + _when(end, now)]
        key = (1, end or math.inf)
    elif short == 0 and week is not None:
        lines = ["🟠 Limite 5h esgotado · " + _when(soon, now), "Semanal · " + _when(end, now)]
        key = (1, soon or math.inf)
    else:
        if short is None or week is None:
            lines = ["⚪ Disponibilidade não confirmada"]
            key = (2,)
        else:
            lines = ["🟢 Disponível"]
            # Antecipar saldos em risco de vencer. Um reset próximo conta
            # como até uma janela extra, com peso decrescente até 48 horas.
            hours = ((target or end) - now) / 3600 if end else math.inf
            bonus = max(0, WEEKLY_USE_HOURS - (expiries[0] - now) / 3600) if expiries else 0
            duration = goal.duration(goal.forecast) if goal else hours_full * week / 100
            margin = hours - duration - bonus
            key = (-1 if overdue and eligible else 0, margin, -short, -week)
    summary = [lines[0].split(" (")[0]]
    if exhausted and week != 0:
        summary.append(lines[1].split(" (")[0])
    for name, value, reset in (("5h", short, soon), ("Semanal", week, end)):
        if exhausted:
            break
        if value is None:
            label = "aguardando atualização" if reset and reset <= now else MISSING
        else:
            label = f"{value:g}% disponível".replace(".", ",")
        line = f"{name} · {label}"
        countdown = _when(reset, now) if reset and reset > now else None
        if countdown:
            summary.append(line + " · " + countdown.split(" (")[0])
        else:
            summary.append(line + " · renovação indisponível" if name == "Semanal" and not reset else line)
        lines.append(line + " · " + countdown if countdown else line)
        if value is not None:
            lines.append(_bar(value))
    if count:
        summary.append("🎟️ " + credit.split(" (")[0])
    window_lines = len(lines)
    lines.append(credit)
    risk = ""
    if target and end and week is not None:
        custom = target < end
        if custom and week > 0:
            due = (f"vencido em {datetime.fromtimestamp(target):%d/%m %H:%M}" if overdue
                   else renewal(target, now))
            lines.append("🎯 Prazo de consumo " + due)
            if not overdue:
                summary.append("🎯 Prazo " + due.split(" (")[0])
        if week > 0:
            wait_hours = max(0, (soon - now) / 3600) if short == 0 and soon else 0
            required = (goal.duration(goal.forecast) if goal else hours_full * week / 100) + wait_hours
            delta = required - (target - now) / 3600
            source = "observado" if measured else "inicial"
            lines.append(f"📈 Ritmo {source} · {hours_full:.1f}h para 100%".replace(".", ","))
            if goal and not overdue:
                lines.extend(goal.lines(now))
            if overdue:
                risk = f"⚠️ Prazo vencido · restam {week:g}% da cota semanal".replace(".", ",")
                summary.append(risk)
                lines.append(risk)
            elif delta > 0:
                delay = _countdown(now + delta * 3600, now)
                risk = f"⚠️ Atraso estimado de {delay} · ritmo {source}"
                lines.append(risk)
                summary.append("⚠️ Risco de sobrar saldo")
    relative = "\n".join(line.split(" (")[0] for line in lines)
    wait = _countdown(end if week == 0 else soon, now) if week == 0 or short == 0 else None
    retry = max((stamp for balance, stamp in ((short, soon), (week, end)) if balance == 0 and stamp), default=None)
    return Availability("\n".join(lines), key, "\n".join(summary), (short, week, wait), relative, eligible, retry, target, risk,
                        (soon, end), count, min(expiries, default=None), hours_full, measured, goal, overdue, window_lines)


def format_limits(data, now):
    return availability(data, now).text


def order_key(name, status, priority):
    label = "".join(c for c in unicodedata.normalize("NFD", name.casefold()) if not unicodedata.combining(c))
    label = re.sub(r"\d+", lambda m: m[0].zfill(20), label)
    return ((status.priority if status else (2,)) if priority else (), label)
