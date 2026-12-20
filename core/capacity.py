"""Capacidade relativa das contas. Nenhuma consulta adicional ao Codex."""
import time

from core.usage_goals import goal_summary
from core.limit_display import Availability, renewal


def pct(value):
    return f"{value:.1f}".rstrip("0").rstrip(".").replace(".", ",") + "%"


def bar(total, usable):
    full = round(total / 10)
    live = min(full, round(usable / 10))
    return "🟩" * live + "🟨" * (full - live) + "⬜" * (10 - full)


def compact(tags, limits):
    values = [limits[t].remaining[:2] for t in tags if isinstance(limits.get(t), Availability)
              and None not in limits[t].remaining[:2]]
    if not values:
        return "📊 Saldo geral indisponível"
    five, week = (pct(sum(v[i] for v in values) / len(values)) for i in (0, 1))
    return f"📊 Saldo médio · 5h {five} · semanal {week} ({len(values)}/{len(tags)})"


def overview(accounts, limits, project, labels, now=None):
    now = time.time() if now is None else now
    entries = [(a, limits.get(a.tag)) for a in accounts]
    valid = [(a, s) for a, s in entries if isinstance(s, Availability)
             and None not in s.remaining[:2]
             and all(t is None or t > now for t in s.resets)]
    n = len(valid)
    if not n:
        return {"text": f"📊 Capacidade geral · 0/{len(accounts)} leituras completas", "bars": [], "low": None}
    authorized = [(a, s) for a, s in valid if project and a.profile_id and project in a.projects]
    live = [s for _, s in authorized if s.eligible]
    weekly_empty = sum(s.remaining[1] == 0 for _, s in valid)
    short_empty = sum(s.remaining[0] == 0 and s.remaining[1] > 0 for _, s in valid)
    lines = ["📊 Capacidade geral", f"Leituras · {n}/{len(accounts)}  ·  Usáveis no projeto · {len(live)}",
             f"Esgotadas · 5h {short_empty} · semanal {weekly_empty}",
             "🟩 Usável agora  🟨 Bloqueado  ⬜ Consumido"]
    reserved = sum(s.reserved for _, s in valid)
    if reserved:
        lines.append(f"❄️ Reserva semanal · {reserved:g} pp no total")
    bars = []
    for i, label in enumerate(("⏳ 5h", "📆 Semanal")):
        total = sum(s.remaining[i] for _, s in valid) / n
        usable = sum(s.remaining[i] - (s.reserved if i else 0) for s in live) / n
        bars.append([usable, max(0, total-usable), 100-total])
        equivalent = f"{total*n/100:.2f}".replace(".", ",")
        lines.extend(["", f"{label} · {pct(total)} livre · {pct(100-total)} consumido",
                      bar(total, usable), f"{pct(usable)} usável · {pct(total-usable)} bloqueado",
                      f"Saldo equivalente a {equivalent} conta(s)"])
        upcoming = [(s.resets[i], labels.get(a.tag) or f"Conta {j}") for j, (a, s) in enumerate(entries, 1)
                    if (a, s) in valid and s.resets[i] and s.resets[i] > now]
        if upcoming:
            stamp, alias = min(upcoming)
            lines.append(f"Próxima renovação · {alias} {renewal(stamp, now)}")
    groups = [("Todas", valid)]
    if len(authorized) != len(valid) and authorized:
        groups.append(("Autorizadas no projeto", authorized))
    lines.extend(goal_summary(groups, now))
    credits = [s.credits for _, s in valid if s.credits is not None]
    expires = [s.expiry for _, s in valid if s.expiry and s.expiry > now]
    count = str(sum(credits)) if credits else "indisponível"
    if credits and len(credits) < len(accounts):
        count += " (parcial)"
    lines.extend(["", "🎟 Resets bancados · " + count + (f" · {sum(c > 0 for c in credits)} conta(s)" if sum(credits) else "")])
    if expires:
        lines.append("Primeiro expira " + renewal(min(expires), now))
    hours = sum(s.hours_full * (s.remaining[1] - s.reserved)/100 for s in live)
    minutes = round(hours * 60)
    days, rest = divmod(minutes, 1440)
    source = "observado" if live and all(s.measured for s in live) else "inclui estimativa inicial de 48h"
    if not live:
        lines.append("Sem capacidade de envio confirmada neste projeto.")
    if live:
        lines += ["", f"📈 Autonomia semanal · {days}d {rest//60}h {rest%60}min",
                  f"Uso sequencial sem recargas · {source}"]
    lines += ["", "🔄 Saldo após renovações previstas", "Sem novo consumo · 5h / semanal"]
    for horizon in (5, 24, 48):
        vals = [sum(100 if s.resets[i] and s.resets[i] <= now+horizon*3600 else s.remaining[i]
                    for _, s in valid)/n for i in (0, 1)]
        lines.append(f"+{horizon}h · {pct(vals[0])} / {pct(vals[1])}")
    risks = [s for _, s in authorized if s.risk]
    if risks:
        count = len(risks)
        lines.append(f"⚠️ Pode sobrar saldo semanal em {count} " + ("conta." if count == 1 else "contas."))
    lines += ["", "Médias por conta · pesos iguais. Bloqueado inclui perfis sem autorização."]
    low = min(b[0] for b in bars) if authorized and n == len(accounts) else None
    return dict(text="\n".join(lines), bars=bars, low=low, readings=(n, len(accounts)))
