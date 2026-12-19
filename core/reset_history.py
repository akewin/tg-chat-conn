"""Transições de saldo observado. Nunca resgata créditos ou grava credenciais."""
from datetime import datetime

LABELS = {
    "bank": "Reset bancado provável", "early": "Recarga antecipada",
    "weekly": "Renovação semanal prevista", "short": "Renovação de 5h prevista",
    "added": "Créditos recebidos", "expired": "Expiração provável",
    "unknown": "Origem indeterminada",
}
DEFAULT = ("bank", "early", "weekly", "short", "added", "expired", "unknown")


def prune(state, now):
    cutoff = now - 90 * 86400
    if "resets" in state:
        state["resets"] = [e for e in state["resets"] if e["at"] >= cutoff]
    if state.get("sample", [now])[0] < cutoff:
        state.pop("sample")


def observe(state, status, now):
    # Preservar a ordem das consultas de prioridade no mesmo segundo.
    # Arredondar a amostra faria o monitor anunciar a mesma renovação de novo.
    five, week = status.remaining[:2]
    soon, end = status.resets
    count = status.credits
    if None in (five, week, soon, end) or min(soon, end) <= now:
        return
    old = state.get("sample")
    if old and now <= old[0]:
        return
    state["sample"] = [now, five, week, soon, end, count, status.expiry]
    if not old:
        return
    stamp, f, w, s, e, c, expiry = old
    delta = count - c if None not in (count, c) else 0
    up = [deadline for deadline, before, after in ((s, f, five), (e, w, week)) if after > before]
    if not up and not delta:
        return
    kinds = []
    close = now - stamp <= 1800
    def due(t):
        return t <= now + 60

    early = any(not due(t) for t in up)
    if close and week > w and due(e):
        kinds.append("weekly")
    if close and five > f and due(s):
        kinds.append("short")
    if delta > 0:
        kinds.append("added")
    if not close and (up or delta < 0):
        kinds.append("unknown")
    elif early and delta == -1 and expiry and expiry > now + 60:
        kinds.append("bank")
    else:
        if early:
            kinds.append("early")
        if delta < 0:
            kinds.append("expired" if not up and expiry and stamp < expiry <= now and delta == -1 else "unknown")
    event = dict(at=int(now), since=int(stamp), kinds=kinds, before=[f, w, c], after=[five, week, count])
    state.setdefault("resets", []).append(event)
    if week > w:
        state.pop("notified", None)
        state.pop("points", None)
    return event


def gain(event):
    return max(0, event["after"][1] - event["before"][1])


def probable_weekly_reset(event):
    """Não atribuir ao dia da consulta mudanças ocorridas durante uma pausa."""
    kinds = set(event["kinds"])
    return (0 <= event["at"] - event.get("since", event["at"]) <= 1800
            and gain(event) > 0 and bool(kinds & {"early", "bank"})
            and not kinds.intersection({"weekly", "unknown"}))


def describe(event):
    labels = " · ".join(LABELS[k] for k in event["kinds"])
    stamp = datetime.fromtimestamp(event["at"])
    lines = [f"🔄 {labels}", f"Detectado em {stamp:%d/%m %H:%M}"]
    if "unknown" in event["kinds"] and event["at"] - event.get("since", event["at"]) > 1800:
        lines.append("Houve uma pausa nas leituras. Não é possível confirmar um reset.")
    for label, before, after in zip(("⏳ 5h", "📆 Semanal", "🎟 Créditos"), event["before"], event["after"]):
        if None not in (before, after) and before != after:
            unit = "" if label.startswith("🎟") else "%"
            lines.append(f"{label} · {before:g}{unit} → {after:g}{unit}")
    return "\n".join(lines)


def claim(state, now, enabled):
    """Reserva antes da entrega para evitar repetição após reinício ou resposta perdida."""
    found = []
    for event in state.get("resets", []):
        if not event.get("seen") and event["at"] <= now:
            event["seen"] = True
            if now - event["at"] <= 900 and set(enabled).intersection(event["kinds"]):
                found.append(event)
    return found
