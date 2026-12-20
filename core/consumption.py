"""Prazos locais e amostras semanais autenticadas. Sem conteúdo, login ou e-mail."""
from contextlib import closing, contextmanager
from datetime import datetime
import hmac
import json
import logging
import re
import sqlite3
import time

from core import reset_plan
from core.desktop_rpc import DesktopError
from core.limit_display import WEEKLY_USE_HOURS, availability, codex_bucket, _window

FORMAT = "%d/%m/%Y %H:%M"
INVALID = "Prazo inválido. Use DD/MM/AAAA HH:MM no horário do PC ou de 1 a 167 horas de antecipação."


def parse(mode, value, now):
    value = value.strip()
    if mode == "off":
        return None
    if mode == "lead" and re.fullmatch(r"[0-9]{1,3}", value) and 0 < int(value) < 168:
        return [mode, int(value)]
    if mode == "fixed":
        try:
            moment = datetime.strptime(value, FORMAT)
            stamp = int(moment.timestamp())
            if stamp > now and datetime.fromtimestamp(stamp) == moment:
                return [mode, stamp]
        except (ValueError, OSError, OverflowError):
            pass
    raise DesktopError(INVALID)


def describe(plan):
    if not plan:
        return "Renovação semanal"
    if plan[0] == "lead":
        return f"{plan[1]}h antes de cada renovação"
    return datetime.fromtimestamp(plan[1]).strftime(FORMAT)


@contextmanager
def record(gate, owner, scope, tag, now, root=None, *, with_reset=False, reserve=False):
    from core.usage_profiles import catalog_path, verify_scope
    verify_scope(gate, owner, scope)
    path = catalog_path(scope, root).with_suffix(".pace.sqlite")
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.resolve() != path or (path.exists() and path.stat().st_nlink != 1):
        raise DesktopError("Pasta de previsões indisponível.")

    def proof(payload, key=tag):
        return gate.usage_catalog_proof(owner, "pace:v1:" + scope, [key, payload])

    with closing(sqlite3.connect(path, timeout=1)) as db, db:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("BEGIN IMMEDIATE")
        db.execute("CREATE TABLE IF NOT EXISTS pace(tag TEXT PRIMARY KEY, payload TEXT, mac TEXT)")
        row = db.execute("SELECT payload, mac FROM pace WHERE tag=?", (tag,)).fetchone()
        if row and not hmac.compare_digest(row[1], proof(row[0])):
            raise DesktopError("A assinatura da previsão não confere.")
        state = json.loads(row[0]) if row else {}
        if state.get("end") and state["end"] <= now:
            _finish_cycle(state, now)
            for key in ("end", "points"):
                state.pop(key, None)
        cutoff = now - 14 * 86400
        if "history" in state:
            state["history"] = [p for p in state["history"] if p[0] >= cutoff]
        if "short_resets" in state:
            state["short_resets"] = {k: v for k, v in state["short_resets"].items() if int(k) >= cutoff}
        if "goals" in state:
            state["goals"] = [p for p in state["goals"] if p[0] >= cutoff]
        if "turns" in state:
            state["turns"] = {k: v for k, v in state["turns"].items() if v >= cutoff}
        from core.reset_history import prune
        prune(state, now)
        if "cycle_log" in state:
            state["cycle_log"] = [e for e in state["cycle_log"] if e["at"] >= now - 90 * 86400]
        if with_reset:
            shared = db.execute("SELECT payload, mac FROM pace WHERE tag=?", (reset_plan.KEY,)).fetchone()
            if shared and not hmac.compare_digest(shared[1], proof(shared[0], reset_plan.KEY)):
                raise DesktopError("A assinatura da previsão geral não confere.")
            event = json.loads(shared[0]) if shared else None
            if reserve:
                from core.weekly_reserve import KEY
                def signed(key, value, mac):
                    if not hmac.compare_digest(mac, proof(value, key)):
                        raise DesktopError("Assinatura da reserva inválida.")
                    return json.loads(value)

                def peers():
                    for row in db.execute("SELECT tag,payload,mac FROM pace WHERE tag<>? AND length(tag)=64 AND tag NOT GLOB '*[^0-9a-f]*'", (tag,)):
                        yield row[0], signed(*row)

                config = db.execute("SELECT tag,payload,mac FROM pace WHERE tag=?", (KEY,)).fetchone()
                yield state, event, signed(*config) if config else {}, peers
            else:
                yield state, event
        else:
            yield state
        verify_scope(gate, owner, scope)
        payload = json.dumps(state, separators=(",", ":"), allow_nan=False)
        if not state:
            if row:
                db.execute("DELETE FROM pace WHERE tag=?", (tag,))
        elif not row or payload != row[0]:
            db.execute("INSERT OR REPLACE INTO pace VALUES (?,?,?)", (tag, payload, proof(payload)))


def _finish_cycle(state, now):
    # A data pertence à conta e pode ultrapassar a janela observada.
    plan = state.get("plan")
    if plan and plan[0] == "fixed" and plan[1] <= now:
        state.pop("plan")
    state.pop("notified", None)
    state.pop("notified_overdue", None)


def _recoverable_target(state, now):
    """Versões antigas apagavam a meta ao vencer. Só recuperar por escolha explícita."""
    end = state.get("end")
    sample = state.get("sample")
    if not end or state.get("plan") or (sample and sample[2] == 0):
        return None
    samples = {t: target for t, _, target in state.get("goals", [])}
    for stamp, balance, reset, *_ in reversed(state.get("history", [])):
        if abs(reset - end) > 300 or not balance:
            break
        target = samples.get(stamp)
        if stamp == state.get("forecast_sample"):
            return None
        if target and target < reset:
            return target if stamp < target <= now and target % 60 == 0 else None
    return None


def current(gate, owner, scope, tag):
    with record(gate, owner, scope, tag, time.time()) as state:
        return state.get("plan")


def configure(gate, owner, scope, row, expected, mode, value):
    from core.usage_profiles import list_accounts
    now = time.time()
    if row not in list_accounts(gate, owner, scope):
        raise DesktopError("A conta mudou. Abra o painel novamente.")
    with record(gate, owner, scope, row.tag, now) as state:
        if state.get("plan") != expected:
            raise DesktopError("O prazo mudou. Atualize o painel.")
        recover = _recoverable_target(state, now) if mode == "fixed" else None
        if recover and value.strip() == describe(["fixed", recover]):
            plan = ["fixed", recover]
        else:
            plan = parse(mode, value, now)
        if plan != expected:
            state.pop("notified", None)
            state.pop("notified_overdue", None)
        if plan:
            state["plan"] = plan
        else:
            state.pop("plan", None)
    return plan


def measured_rate(history, now):
    """Ponderar taxas por faixa de idade. Não cruzar recargas nem lacunas longas."""
    bands = ((24, .50), (72, .25), (168, .15), (336, .10))
    totals = [[0., 0., 0] for _ in bands]
    for (a, start, end, *_), (b, stop, reset, *_) in zip(history, history[1:]):
        if not 0 < b - a <= 6 * 3600 or abs(end - reset) > 300 or stop > start or start <= 0:
            continue
        for i, (age, _) in enumerate(bands):
            if now - (a + b) / 2 <= age * 3600:
                totals[i][0] += (b - a) / 3600
                totals[i][1] += start - stop
                totals[i][2] += start > stop
                break
    if sum(t[0] for t in totals) < 24:
        return None
    weighted = weights = 0
    for (_, weight), (hours, spent, drops) in zip(bands, totals):
        if hours < 2:
            continue
        if drops < 3 or spent < 5:
            hours += 6
            spent += 600 / WEEKLY_USE_HOURS
        weighted += weight * spent / hours
        weights += weight
    return min(168, max(5, 100 * weights / weighted)) if weighted else None


def estimate(state, week, end, now, short=None):
    """Uma leitura por intervalo de 15 minutos. Ignorar aumentos e fronteiras de ciclo."""
    now = int(now)
    points = state.get("points", [])
    if points and now < points[-1][0]:
        return WEEKLY_USE_HOURS, False
    if "history" not in state:
        state["history"] = [[t, value, state["end"], None] for t, value in points]
    history = state["history"]
    history = [p for p in history if now - p[0] <= 14 * 86400]
    if not history or now - history[-1][0] >= 900 or abs(history[-1][2] - end) > 300:
        history.append([now, week, end, short])
    state["history"] = history
    if state.get("end") and abs(end - state["end"]) > 300:
        points = []
        _finish_cycle(state, now)
    plan = state.get("plan")
    if plan and plan[0] == "fixed":
        # Sem leitura na configuração, a primeira janela pode já pertencer a outra semana.
        prior_cycle = not state.get("end") and plan[1] <= end - 7 * 86400
        if plan[1] <= now and (week == 0 or prior_cycle):
            state.pop("plan")
            state.pop("notified_overdue", None)
    if points and week > points[-1][1]:
        points = []
    points = [p for p in points if now - p[0] <= 48 * 3600]
    if not points or now - points[-1][0] >= 900:
        points.append([now, week])
    state.update(points=points, end=end)
    rate = measured_rate(history, now)
    if rate is not None:
        return rate, True
    hours = (now - points[0][0]) / 3600
    spent = points[0][1] - week
    drops = sum(a[1] > b[1] for a, b in zip(points, points[1:]))
    if hours >= 12 and len(points) >= 2 * hours and (spent < 5 or drops < 3):
        # Com pouco movimento, misturar seis horas no ritmo inicial para suavizar a previsão.
        return min(168, max(5, (hours + 6) * 100 / (spent + 600 / WEEKLY_USE_HOURS))), True
    if hours < 6 or drops < 3 or spent < 5:
        return WEEKLY_USE_HOURS, False
    return min(168, max(5, hours * 100 / spent)), True


def effective_target(plan, end):
    if not plan:
        return end
    return min(end, plan[1]) if plan[0] == "fixed" else end - plan[1] * 3600


def observed(gate, owner, scope, tag, data, now, *, root=None, strict=False):
    bucket = codex_bucket(data)
    for key in ("primary", "secondary"):
        item = bucket.get(key)
        if isinstance(item, dict) and type(item.get("windowDurationMins")) is int and item["windowDurationMins"] == 10080:
            week, end = _window(item, now)
            if week is not None and end and end > now:
                try:
                    with record(gate, owner, scope, tag, now, root, with_reset=True, reserve=True) as (state, shared, cfg, peers):
                        other = bucket.get("secondary" if key == "primary" else "primary")
                        short = (_window(other, now)[0] if isinstance(other, dict)
                                 and other.get("windowDurationMins") == 300 else None)
                        from core.reset_history import observe
                        previous = state.get("sample")
                        event = observe(state, availability(data, now), now)
                        reset_plan.settle(state, shared, event, previous, now)
                        if event:
                            # Guardar os dois lados mesmo dentro do intervalo de amostragem.
                            history = state.setdefault("history", [])
                            if event["since"] >= now - 14 * 86400 and (not history or history[-1][0] < event["since"]):
                                history.append([event["since"], event["before"][1], state.get("end", end),
                                                event["before"][0]])
                            if not history or history[-1][0] < int(now):
                                history.append([int(now), week, end, short])
                        hours, measured = estimate(state, week, end, now, short)
                        individual = effective_target(state.get("plan"), end)
                        target = reset_plan.target(state, shared, individual, now)
                        from core.usage_goals import recent, window_share
                        history = state["history"]
                        resets = state.setdefault("short_resets", {})
                        if short is not None and history and history[-1][0] == int(now):
                            resets[str(int(now))] = _window(other, now)[1]
                        status = availability(data, now, target=target, hours_full=hours, measured=measured,
                                              actual=recent(history, now), share=window_share(history, resets))
                        if (week == 0 and shared and now < shared["until"] < end
                                and state.get("reset_done") != shared["id"]):
                            from dataclasses import replace
                            from core.limit_display import global_countdown, _countdown
                            status = replace(status, forecast_until=shared["until"])
                            line = "\n" + global_countdown(status, now)
                            wait = f"{status.remaining[2]} · 🌐? {_countdown(shared['until'], now)}"
                            status = replace(status, remaining=(short, week, wait),
                                             compact=status.compact + line, relative=status.relative + line,
                                             text=status.text + "\n" + global_countdown(status, now, dates=True))
                        elif week and target != individual:
                            from dataclasses import replace
                            note = datetime.fromtimestamp(shared["until"]).strftime("%d/%m %H:%M")
                            status = replace(status, forecast_until=shared["until"],
                                             text=status.text + f"\n🌐 Reset previsto · {note} · sem confirmação")
                        if status.goal and history and history[-1][0] == int(now):
                            samples = state.setdefault("goals", [])
                            if not samples or samples[-1][0] != int(now):
                                samples.append([int(now), int(status.goal.start), target])
                                if target != individual:
                                    state["forecast_sample"] = int(now)
                        from core.weekly_reserve import apply
                        result = apply(status, cfg, tag, now, peers, state)
                        if result.reserved or state.get("held_history"):
                            samples = state.setdefault("held_history", {})
                            # Mesmos instantes da série diária, sem projetar reservas em lacunas.
                            if history and history[-1][0] == int(now) and history[-1][1] == week:
                                samples[str(int(now))] = result.reserved
                            state["held_history"] = {t: v for t, v in samples.items() if int(t) >= now - 14*86400}
                        return result
                except (sqlite3.Error, OSError, ValueError, TypeError, DesktopError):
                    from core.usage_profiles import verify_scope
                    verify_scope(gate, owner, scope)
                    if strict:
                        raise DesktopError("Não foi possível conferir a reserva semanal.") from None
                    logging.getLogger(__name__).warning("Previsão local indisponível. Usando renovação real.")
    return availability(data, now)


def risk_notice(gate, owner, scope, tag, status, *, sent=False):
    """Evita avisos repetidos, inclusive após reiniciar a bandeja."""
    now = time.time()
    if not status or not status.risk or not status.target:
        return False
    with record(gate, owner, scope, tag, now, with_reset=True) as (state, shared):
        end = state.get("end")
        if not end or end <= now:
            return False
        plan = state.get("plan")
        target = reset_plan.target(state, shared, effective_target(plan, end), now)
        marker = "notified_overdue" if status.overdue else "notified"
        if (target != status.target or status.overdue != (target <= now)
                or abs(state.get(marker, 0) - target) < 60):
            return False
        if sent:
            state[marker] = target
        return True
