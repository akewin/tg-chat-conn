"""Meta compartilhada e temporária. Nenhuma URL ou mensagem é armazenada."""
from datetime import datetime, timezone
import re
import secrets
import time

from core.desktop_rpc import DesktopError

KEY = "@reset-forecast"
FORMAT = "%d/%m/%Y %H:%M"
INVALID = "Informe uma data futura em DD/MM/AAAA HH:MM no horário do PC ou acrescente UTC."
STALE = "A previsão mudou ou venceu. Abra os prazos novamente."
MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()
SIGNAL = re.compile(r"\bCodex reset by ([a-z]{3}) (\d{1,2}), (\d{2}):(\d{2}) UTC\b", re.I | re.ASCII)


def parse_time(text, now):
    text = text.strip()
    try:
        if len(text) > 4096:
            raise ValueError
        matches = SIGNAL.findall(text)
        if matches:
            if len(matches) != 1 or len(re.findall(r"\bUTC\b", text, re.I)) != 1:
                raise ValueError
            month, day, hour, minute = matches[0]
            today = datetime.fromtimestamp(now, timezone.utc)
            m = MONTHS.index(month.lower()) + 1
            year = today.year + int(today.month == 12 and m == 1)
            start = datetime(year, m, int(day), int(hour), int(minute), tzinfo=timezone.utc)
            if start.timestamp() > now + 7 * 86400:
                raise ValueError
        else:
            utc = text.upper().endswith(" UTC")
            start = datetime.strptime(text[:-4] if utc else text, FORMAT)
            if utc:
                start = start.replace(tzinfo=timezone.utc)
            elif (datetime.fromtimestamp(start.timestamp()) != start or
                  start.replace(fold=1).timestamp() != start.timestamp()):
                raise ValueError
        if start.timestamp() > now:
            return int(start.timestamp())
    except (ValueError, OverflowError, OSError):
        pass
    raise DesktopError(INVALID)


def label(stamp):
    return datetime.fromtimestamp(stamp).astimezone().strftime(FORMAT + " (%z)")


def summary(event):
    if not event:
        return "Sem previsão ativa"
    return (f"Reset previsto · {label(event['until'])}\n"
            f"Meta geral · {label(event['target'])}")


def read(gate, owner, scope):
    from core.consumption import record
    now = time.time()
    with record(gate, owner, scope, KEY, now) as state:
        return dict(state) if state.get("until", 0) > now else None


def save(gate, owner, scope, expected, until, minutes=0):
    from core.consumption import record
    now = time.time()
    with record(gate, owner, scope, KEY, now) as state:
        current = state if state.get("until", 0) > now else None
        if current != expected:
            raise DesktopError(STALE)
        if until is None:
            state.clear()
            return None
        if (type(until) is not int or type(minutes) is not int or minutes not in (0, 30, 60, 120)
                or until - minutes * 60 <= now):
            raise DesktopError("A margem deixa a meta no passado. Escolha um prazo futuro.")
        token = current["id"] if current and current["until"] == until else secrets.token_hex(12)
        state.update(id=token, until=until, target=until-minutes*60,
                     since=current["since"] if current and token == current["id"] else now)
        return dict(state)


def target(state, event, individual, now):
    if (not event or now >= event["until"] or event["target"] >= individual
            or state.get("reset_done") == event["id"]):
        return individual
    return event["target"]


def settle(state, event, transition, previous, now):
    # Só a recarga semanal antecipada observada após a programação encerra a meta.
    # Renovação de 5h, crédito bancado e mudança de calendário não são prova.
    if (event and event["since"] <= now < event["until"] and transition and previous
            and previous[0] >= event["since"] and previous[4] > now + 60
            and "early" in transition["kinds"] and transition["after"][1] > transition["before"][1]
            and transition["before"][2] == transition["after"][2]):
        state["reset_done"] = event["id"]
