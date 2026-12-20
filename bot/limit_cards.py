"""Detalhes de cota no Telegram. Só usa os dados da consulta já realizada."""
import time
from datetime import datetime

from core.limit_display import Availability, _countdown, global_countdown, pace_indicator, renewal
from core.usage_goals import fmt


def _time(stamp, now, dates):
    value = renewal(stamp, now)
    return value if dates else value.split(" (")[0]


def pace_line(status):
    pace = pace_indicator(status)
    if not pace:
        return ""
    colors = {"green": "🟢", "yellow": "🟡", "orange": "🟠", "red": "🔴", "gray": "⚪"}
    scale = ""
    if pace.position is not None:
        ticks = "────┼────"
        scale = ticks[:pace.position] + "●" + ticks[pace.position + 1:] + " "
    return f"🎯 {scale}{colors[pace.color]} {pace.label}"


def _pace(goal, now, dates):
    if goal.rate is None:
        return ["🎯 Sem tempo útil até o prazo", f"Sobra prevista · {fmt(goal.left)} pp"]
    lines = ["🎯 Meta de consumo semanal"]
    if goal.start > now:
        lines.append("A partir da renovação de 5h")
    lines.append(f"Meta · {fmt(goal.rate)} pp/h · {fmt(goal.rate*24)} pp/dia")
    lines.append("")
    if goal.actual:
        speed, hours = goal.actual
        gap = speed - goal.rate
        lines.append(f"Real · {fmt(speed)} pp/h · {fmt(speed*24)} pp/dia")
        lines.append("Ritmo dentro da meta" if abs(gap) < .005 else
                     f"{'↗' if gap > 0 else '↘'} {fmt(abs(gap))} pp/h {'acima' if gap > 0 else 'abaixo'} da meta")
        lines.append(f"Amostra · {fmt(hours)}h nas últimas 24h")
    else:
        lines.append("Real · aguardando 2h de leituras")
    lines += ["", "🗓 Metas acumuladas"]
    lines.append("Prazo · Meta · No ritmo atual")
    for h in (1, 5, 24, 48):
        until = min(now+h*3600, goal.target)
        projected = (fmt(goal.projected(until, goal.actual[0])) + " pp"
                     if goal.actual else "—")
        lines.append(f"{h}h · {fmt(goal.amount(until))} pp · {projected}")
    lines += ["", "📈 Previsão semanal", f"Sobra no prazo · {fmt(goal.left)} pp"]
    if not goal.left and goal.forecast > 0:
        end = goal.start + goal.duration(goal.forecast) * 3600
        lines.append(f"Saldo zera em ≈ {fmt((end-now)/3600)}h")
        if dates:
            lines.append(datetime.fromtimestamp(end).strftime("Estimativa · %d/%m às %H:%M"))
    return lines


def _meter(value, width):
    filled = 0 if value == 0 else width if value == 100 else min(width-1, max(1, round(value * width / 100)))
    return "█" * filled + "░" * (width-filled)


def status_metrics(service, owner, scope, view, tag):
    """Resumo do /status, separado do formato compacto do fixado."""
    from core.prompt_usage import pin_metrics
    model, count, percent = pin_metrics(service, owner, scope, view, tag)
    return (f"{model}\n\n📊 Consumo · últimas 24h\n"
            f"Tokens · {count}\nCota semanal usada · {percent}")


def limit_card(status, now=None, *, dates=True, compact=False, show_pace=True):
    if not isinstance(status, Availability):
        return status.text if dates else status.relative
    now = time.time() if now is None else now
    short, week = status.remaining[:2]
    state = ("🔴 Limite semanal esgotado" if week == 0 else
             "🟠 Limite 5h esgotado" if short == 0 else
             "⚪ Disponibilidade não confirmada" if None in (short, week) else "🟢 Disponível")
    lines = ["❄️ Saldo reservado" if status.frozen and short else state]
    if status.reserve_note:
        lines.append(status.reserve_note)
    windows = [("⏳ 5h", short, status.resets[0]), ("📆 Semanal", week, status.resets[1])]
    if week == 0:
        windows = windows[1:]
    for name, value, reset in windows:
        label = "indisponível" if value is None else f"{value:g}%".replace(".", ",")
        when = _time(reset, now, dates)
        if compact:
            countdown = _countdown(reset, now) if when.startswith("em ") else "renovação " + when
            bar = " · " + _meter(value, 10) if value is not None else ""
            lines.append(f"{name} · {label}{bar} · {countdown}")
        else:
            lines += ["", f"{name} · {label}" + (" disponível" if value is not None else "")]
            if value is not None:
                lines.append(_meter(value, 20))
            lines.append(("Renova " if when.startswith("em ") else "Renovação · ") + when)
    if week == 0 and (forecast := global_countdown(status, now, dates=dates)):
        lines.append(forecast)
    if show_pace and (line := pace_line(status)):
        if not compact:
            lines.append("")
        lines.append(line)
        if status.goal.minimum_left >= .005:
            lines.append(f"⚠️ Sobra mínima estimada · {fmt(status.goal.minimum_left)} pp")
    credits = status.credits
    if credits != 0:
        if not compact:
            lines.append("")
        lines.append(f"🎟 Resets bancados · {credits if credits is not None else 'indisponível'}")
    if credits:
        what = "Primeiro expira " if credits > 1 else "Expira "
        if status.expiry and 0 < status.expiry-now <= 48*3600:
            what = "⏰ " + what
        lines.append(what + _time(status.expiry, now, dates) if status.expiry and status.expiry > now else "Validade indisponível")
    if status.overdue and dates and not compact:
        lines += ["", f"🎯 Prazo de consumo · {datetime.fromtimestamp(status.target):%d/%m %H:%M}"]
    elif week and status.target and status.resets[1] and now < status.target < status.resets[1]:
        lines += ["", "🎯 Prazo de consumo", "Termina " + _time(status.target, now, dates)]
    if not compact and status.goal and not status.overdue:
        lines += ["", *_pace(status.goal, now, dates)]
    if getattr(status, "forecast_until", None) and week:
        lines.append(f"🌐 Reset previsto · {datetime.fromtimestamp(status.forecast_until):%d/%m %H:%M} · sem confirmação")
    if not compact and status.target and week:
        source = "observado" if status.measured else "inicial"
        lines.append("")
        lines.append(f"Ritmo {source} · {fmt(status.hours_full)}h para 100%")
    if status.risk:
        lines += ["", status.risk]
    return "\n".join(lines)
