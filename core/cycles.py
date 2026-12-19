"""Ciclos locais. A autorização é do projeto, a janela e a reserva são da conta."""
import asyncio
import re
import tempfile
import time
from datetime import datetime, timedelta
from pathlib import Path

from core import security
from core.consumption import record
from core.conversation_routes import project_key, verify_identity
from core.cycle_rpc import CycleRPC
from core.desktop_rpc import DesktopError
from core.limit_display import availability, codex_bucket
from core.telegram_settings import _save, preferences
from core.usage_profiles import checked_limits, read_catalog, registration_lock, scope_for
from core.usage_rpc import profile_path, run_profile

WINDOW = 18000
DEFAULT = "07:00 03:00 1234567"
DAYS = ("dom", "seg", "ter", "qua", "qui", "sex", "sáb")
LABEL = {
    "reserve": "❄️ Reserva semanal protegida",
    "active": "🟢 Ciclo em andamento", "short": "🟠 5h esgotadas", "week": "🔴 Semanal esgotado",
    "unknown": "⚪ Janela sem confirmação", "blocked": "🛡 Uso ou cobrança não confirmados",
    "unavailable": "⚪ Perfil, modelo ou conexão indisponível",
    "pending": "⚠️ Tentativa sem confirmação", "done": "✅ Iniciado automaticamente",
}
CONSENT = ("O bot poderá enviar OK automaticamente com GPT-6 Luna em esforço baixo, mesmo com o Windows "
           "bloqueado. Consome cota de 5h e semanal. Usa uma sessão temporária sem histórico do projeto.")


def parse(text):
    match = re.fullmatch(r"([01]\d|2[0-3]):([0-5]\d) ([01]\d|2[0-3]):([0-5]\d)(?: ([1-7]{1,7}))?",
                         text.strip(), re.ASCII)
    if not match or (match[1], match[2]) == (match[3], match[4]):
        raise DesktopError("Use horários diferentes no formato 07:00 03:00 1234567. Domingo é 1 e sábado é 7.")
    return text.strip()[:11] + " " + "".join(sorted(set(match[5] or "1234567")))


def describe(hours):
    start, end, days = parse(hours).split()
    labels = " · ".join(DAYS[int(d) - 1] for d in days)
    return f"🕖 {start} às {end} · horário do PC\n{labels}"


def period(hours, now):
    start, end, days = parse(hours).split()
    local = datetime.fromtimestamp(now)
    clock = local.strftime("%H:%M")
    # A madrugada de uma faixa noturna pertence ao dia em que começou.
    day = local.date() - timedelta(days=int(clock < start))
    # O calendário da agenda vai de domingo (1) a sábado (7).
    if str(day.isoweekday() % 7 + 1) not in days:
        return None
    if (start <= clock < end if start < end else clock >= start or clock < end):
        return day.isoformat()


def settings(service, owner):
    gate = service.gate
    scope = scope_for(gate, owner)
    key = project_key(service.project)
    prefs = preferences(gate, owner, scope)
    plan = prefs.get("cycles", {}).get(key, {})
    catalog = read_catalog(gate, owner, scope)
    rows = [r for r in service.routes(owner) if r.granted]
    # A versão 1.25.0 gravava a escolha por projeto no catálogo de contas.
    legacy = {tag for tag, item in catalog.items() if item.get("cycle_project") == key}
    manual = plan.get("mode") == "manual" or ("mode" not in plan and "excluded" not in plan
                                             and (bool(plan) or bool(legacy)))
    excluded = plan.get("excluded", [])
    included = plan.get("included", sorted(legacy))
    if (plan.get("mode", "auto") not in ("auto", "manual")
            or any(not isinstance(items, list) or any(not isinstance(tag, str) for tag in items)
                   for items in (included, excluded))):
        raise DesktopError("Preferências de inclusão inválidas.")
    selected = [r for r in rows if (r.tag in included if manual else r.tag not in excluded)]
    enabled = plan.get("enabled") is True and ("mode" in plan or plan.get("automatic") is True or
              ("mode" not in plan and manual and bool(legacy)))
    rev = gate.usage_catalog_proof(owner, "cycles:" + scope, [key, plan, catalog, prefs["names"]])
    return enabled, parse(plan.get("hours", DEFAULT)), rows, selected, manual, rev


def change(service, owner, rev, op, value=None):
    security.policy.require()
    with registration_lock():
        enabled, hours, rows, selected, manual, version = settings(service, owner)
        if not service.allow_input or rev != version:
            raise DesktopError("Cadastro ou agenda alterada. Atualize os ciclos.")
        gate = service.gate
        scope = scope_for(gate, owner)
        key = project_key(service.project)
        prefs = preferences(gate, owner, scope)
        plan = prefs.setdefault("cycles", {}).setdefault(key, {})
        excluded = set(plan.get("excluded", []))
        included = set(plan.get("included", [r.tag for r in selected]))
        if op == "manual" and not manual:
            included = {r.tag for r in selected}
            manual = True
        elif op == "auto" and manual:
            # As contas já ausentes continuam fora. Só novas autorizações entram sozinhas.
            excluded.update(r.tag for r in rows if r not in selected)
            excluded.difference_update(included)
            manual = False
        elif op in ("add", "remove"):
            if value not in rows or (value in selected) != (op == "remove"):
                raise DesktopError("Conta alterada. Atualize os ciclos.")
            if op == "remove":
                included.discard(value.tag)
                excluded.add(value.tag)
            else:
                included.add(value.tag)
                excluded.discard(value.tag)
        elif op == "hours":
            hours = parse(value)
        elif op == "start" and selected and not enabled:
            enabled = True
        elif op == "pause" and enabled:
            enabled = False
        else:
            raise DesktopError("Confira as contas e a agenda antes de ativar os ciclos.")
        plan.pop("automatic", None)
        plan.update(enabled=enabled, hours=hours, mode="manual" if manual else "auto",
                    included=sorted(included) if manual else [], excluded=sorted(excluded))
        _save(gate, owner, scope, prefs)
        security.policy.record("cycles")


def classify(data, now):
    bucket = codex_bucket(data)
    status = availability(data, now)
    short, week = status.remaining[:2]
    soon, end = status.resets
    if None in (short, week, soon, end) or not 0 < soon - now <= WINDOW + 3:
        return "unknown", now + 1800
    if week == 0:
        return "week", end + 3
    if short == 0:
        return "short", soon + 3
    if short < 100 or soon < now + WINDOW - 3:
        return "active", soon
    credits = bucket.get("credits") or {}
    if (bucket.get("planType") not in ("team", "business", "plus") or week <= 1 or end < now + 90
            or data.get("ordinaryUsageAllowed") is not True or bucket.get("rateLimitReachedType") is not None
            or bucket.get("spendControlReached") is not False or credits.get("hasCredits") is not False
            or credits.get("unlimited") is not False or credits.get("balance") not in (None, "0", "0.00", 0)):
        return "blocked", now + 1800
    return "candidate", soon


def state_for(service, owner, row, now):
    return record(service.gate, owner, row.scope, row.tag, now, None)


def reset_since(state, stamp, now):
    """A previsão isolada nunca autoriza uma nova tentativa."""
    for event in reversed(state.get("resets", [])):
        if event["at"] <= stamp or now - event["at"] > WINDOW:
            break
        if not stamp < event["since"] <= event["at"] <= now:
            continue
        before, after = event["before"], event["after"]
        if ("early" in event["kinds"] and after[1] > before[1] and before[2] == after[2]
                and event["at"] - event["since"] <= 1800):
            # Distinguir uma recarga semanal de uma renovação normal
            # simultânea a uma subida antecipada apenas nas 5h.
            for t, _, end, *_ in reversed(state.get("history", [])):
                if t == event["since"] and end > event["at"] + 60:
                    return event
                if t < event["since"]:
                    break
    return None


def recheck(state, now):
    last = state.get("cycle_check")
    if not last or last[1] <= now:
        return True
    kind = last[0]
    if kind == "pending":
        return False
    sample = state.get("sample")
    if (kind == "week" and sample and sample[2] > 0 and sample[0] <= now < sample[4]
            and sample[0] > state.get("cycle_checked_at", 0)):
        return True
    if kind not in ("done", "active", "short", "reserve"):
        return False
    return bool(reset_since(state, state.get("cycle_checked_at", 0), now))


def reserve(state, now):
    log = state.setdefault("cycle_log", [])
    if log and now < log[-1]["at"] + WINDOW + 10:
        # Somente uma recarga das duas janelas posterior a um envio
        # confirmado pode iniciar outro ciclo antes das 5h.
        previous = log[-1]
        event = reset_since(state, previous["at"], now)
        if (previous["result"] != "done" or not event or event["after"][0] != 100
                or event["before"][0] >= 100):
            return False
    log.append(dict(at=now, result="pending"))
    state["cycle_check"] = ["pending", now + WINDOW + 10]
    return True


def overview(service, owner, rows, selected):
    now = time.time()
    events, lines = [], []
    for row in rows:
        with state_for(service, owner, row, now) as state:
            events.extend(dict(e, name=row.title) for e in state.get("cycle_log", []))
            if row in selected:
                last = state.get("cycle_check")
                detail = "Aguardando consulta"
                if last:
                    detail = LABEL[last[0]]
                    if last[1] > now:
                        detail += datetime.fromtimestamp(last[1]).strftime("\nPróxima verificação a partir de %d/%m %H:%M")
                if service.outbox.busy_for(row.tag):
                    detail = "⏳ Recibo pendente nesta conta · consulte /status na conversa."
                lines.append(f"👤 {row.title}\n{detail}")
    return lines, sorted(events, key=lambda e: e["at"], reverse=True)


def history(events, offset=0, limit=6):
    total = sum(e.get("tokens") or 0 for e in events)
    lines = [f"📊 Ciclos · 90 dias\n{len(events)} tentativas · {total:,} tokens medidos".replace(",", ".")]
    for e in events[offset:][:limit]:
        stamp = datetime.fromtimestamp(e["at"]).strftime("%d/%m %H:%M")
        count = f'{e["tokens"]} tokens' if e.get("tokens") is not None else "medição indisponível"
        lines.append(f'{stamp} · {e["name"]}\n{LABEL[e["result"]]} · {count}')
    return "\n\n".join(lines)


class Deferred(DesktopError):
    """Uma ação manual tem precedência sobre a verificação em segundo plano."""


async def probe(service, owner, row, rpc, cwd, guard):
    gate = service.gate
    identity = await verify_identity(rpc, gate, owner, row)

    async def sample():
        data = await checked_limits(rpc, gate, owner, row.scope, row.tag, identity)
        result = classify(data, time.time())
        if result[0] == "candidate":
            from core.weekly_reserve import guard as check_reserve
            try:
                check_reserve(gate, owner, row.scope, row.tag, data)
            except DesktopError:
                return "reserve", time.time() + 300
        return result

    first, reset = await sample()
    if first != "candidate":
        return first, reset + 3 if first == "active" else reset
    await rpc.prepare(cwd)
    await asyncio.sleep(9)
    second, later = await sample()
    if second != "candidate":
        return second, later + 3 if second == "active" else later
    if later - reset < 6:
        return "unknown", time.time() + 300
    # Commit antes do primeiro byte do turno. Falha, queda ou timeout não permitem repetição.
    if service._lock.locked():
        raise Deferred()
    async with service._lock:
        with registration_lock():
            guard()
            now = time.time()
            if abs(later - now - WINDOW) > 3 or any(cwd.iterdir()):
                return "unknown", now + 300
            with state_for(service, owner, row, now) as state:
                if not reserve(state, now):
                    return tuple(state["cycle_check"])
            security.policy.record("cycle_attempt")
            success = await rpc.once()
    result, due = "pending", now + WINDOW + 10
    if rpc.tokens is not None:
        with state_for(service, owner, row, time.time()) as state:
            if state["cycle_log"][-1]["at"] == now:
                state["cycle_log"][-1]["tokens"] = rpc.tokens
    if success:
        await asyncio.sleep(4)
        initial, after = await sample()
        await asyncio.sleep(10)
        kind, final = await sample()
        if (initial in ("active", "candidate") and kind == "active" and abs(after - final) <= 1
                and now + WINDOW - 2 <= final <= now + WINDOW + 60):
            result, due = "done", max(due, final + 3)
    with state_for(service, owner, row, time.time()) as state:
        if state["cycle_log"][-1]["at"] == now:
            state["cycle_log"][-1].update(result=result, tokens=rpc.tokens)
            state["cycle_check"] = [result, due]
    return result, due


async def execute(service, owner, row, rev, closing):
    def guard():
        security.policy.require()
        enabled, hours, _, selected, _, version = settings(service, owner)
        if (closing() or not service.allow_input or not enabled or version != rev or row not in selected
                or not period(hours, time.time()) or service.running or service.outbox.busy_for(row.tag)):
            raise Deferred("Ciclo adiado.")

    if service._lock.locked() or service.running or service.outbox.busy_for(row.tag):
        return
    guard()
    now = time.time()
    with state_for(service, owner, row, now) as state:
        if not recheck(state, now):
            return
    try:
        with tempfile.TemporaryDirectory() as folder:
            async with asyncio.timeout(80), run_profile(profile_path(row.profile_id), CycleRPC, cycle=True) as rpc:
                status, due = await probe(service, owner, row, rpc, Path(folder), guard)
    except Deferred:
        return
    except Exception:
        status, due = "unavailable", time.time() + 900
    with state_for(service, owner, row, time.time()) as state:
        # Conservar a reserva mesmo se o processo falhar após o envio.
        current = state.get("cycle_check")
        if status == "unavailable" and current and current[0] == "pending" and current[1] > now:
            status, due = current
        state["cycle_check"] = [status, due]
        state["cycle_checked_at"] = now
        if status in ("pending", "unavailable", "blocked", "unknown"):
            notice = state.get("cycle_notice")
            if not notice or notice[0] != status or now - notice[1] >= 86400:
                state["cycle_notice"] = [status, now]
                return f"⚠️ Ciclos de 5h · {row.title}\n\n{LABEL[status]}\nConfira a conta e os limites."
        else:
            state.pop("cycle_notice", None)
