"""Meta compartilhada e temporária. Nenhuma URL ou mensagem é armazenada."""
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
import re
import secrets
import time

from core.desktop_rpc import DesktopError

KEY = "@reset-forecast"
FORMAT = "%d/%m/%Y %H:%M"
INVALID = "Use DD/MM/AAAA HH:MM no horário do PC ou indique UTC, PST, PDT ou PT. Exemplo: amanhã às 16:00 PT."
STALE = "A previsão mudou ou venceu. Abra os prazos novamente."
MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()
SIGNAL = re.compile(
    r"(?<![\w/])(?:(?P<numeric>\d{1,2}/\d{1,2}/\d{4})|"
    r"(?P<relative>tomorrow|today|amanhã|amanha|hoje)|"
    r"(?P<month>jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|"
    r"aug(?:ust)?|sep(?:tember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\s+"
    r"(?P<day>\d{1,2})(?:,?\s+(?P<year>\d{4}))?)"
    r",?\s+(?:(?:at|by|até|às|as|até as|até às)\s+)?"
    r"(?P<hour>\d{1,2})(?::(?P<minute>\d{2})|h(?P<hminute>\d{2})?)?"
    r"\s*(?P<ampm>am|pm)?\s*(?P<zone>PST|PDT|PT|UTC)\b(?![+-]\d)", re.I)


def interpret(text, now):
    """Retorna o instante e uma descrição gerada, nunca o texto recebido."""
    text = text.strip()
    try:
        if len(text) > 4096:
            raise ValueError
        text = re.sub(r"https?://\S+", " ", text, flags=re.I).strip()
        matches = list(SIGNAL.finditer(text))
        if not matches:
            start = datetime.strptime(text, FORMAT)
            if (datetime.fromtimestamp(start.timestamp()) != start or
                    start.replace(fold=1).timestamp() != start.timestamp()):
                raise ValueError
            source = "Horário do PC"
        else:
            absolute = [m for m in matches if not m["relative"]]
            zones = re.findall(r"\b(?:UTC|PST|PDT|PT)\b", text, re.I)
            if len(zones) > len(matches) or len(absolute or matches) != 1:
                raise DesktopError("Há mais de um horário. Informe somente a data, a hora e o fuso desejados.")
            m = (absolute or matches)[0]
            zone = m["zone"].upper()
            if zone == "PT":
                tz = ZoneInfo("America/Los_Angeles")
            else:
                tz = timezone(timedelta(hours={"PST": -8, "PDT": -7, "UTC": 0}[zone]))
            today = datetime.fromtimestamp(now, tz).date()
            if m["numeric"]:
                day = datetime.strptime(m["numeric"], "%d/%m/%Y").date()
            elif m["relative"]:
                day = today + timedelta(days=int(m["relative"].lower() not in ("today", "hoje")))
            else:
                month = MONTHS.index(m["month"][:3].lower()) + 1
                year = int(m["year"] or today.year + int(today.month == 12 and month == 1))
                day = datetime(year, month, int(m["day"])).date()
            hour = int(m["hour"])
            if m["ampm"]:
                if not 1 <= hour <= 12:
                    raise ValueError
                hour = hour % 12 + (12 if m["ampm"].lower() == "pm" else 0)
            start = datetime(day.year, day.month, day.day, hour, int(m["minute"] or m["hminute"] or 0), tzinfo=tz)
            if start.utcoffset() != start.replace(fold=1).utcoffset():
                raise DesktopError("Hora inexistente ou ambígua em PT. Confira o anúncio e use PST, PDT ou UTC.")
            if m["month"] and not m["year"] and start.timestamp() > now + 7 * 86400:
                raise ValueError
            source = f"Origem · {start:{FORMAT}} {zone}"
            if zone == "PT":
                source += f" ({start.tzname()})"
            if m["relative"]:
                source += "\nData relativa ao dia atual nesse fuso. Confira a data da publicação."
            elif len(matches) > 1:
                source += "\nUsei a data explícita e ignorei a referência relativa."
        if start.timestamp() > now:
            return int(start.timestamp()), source
    except (ValueError, OverflowError, OSError, ZoneInfoNotFoundError):
        pass
    raise DesktopError(INVALID)


def parse_time(text, now):
    return interpret(text, now)[0]


def preview(stamp, minutes, source):
    if stamp - minutes*60 <= time.time():
        raise DesktopError("A margem deixa a meta no passado. Escolha um prazo futuro.")
    return (source + time.strftime("\nHorário UTC · %d/%m/%Y %H:%M", time.gmtime(stamp))
            + "\n\nHorário local do PC\n" + summary(dict(until=stamp, target=stamp-minutes*60)))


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
