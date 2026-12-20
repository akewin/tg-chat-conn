"""Estatística local do projeto. Não persistir títulos, caminhos ou textos das sessões."""
from collections import defaultdict
from contextlib import closing
from datetime import datetime
import asyncio
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import sqlite3
import time

from core.consumption import record
from core.conversation_release import _file_id
from core.conversation_routes import project_key
from core.desktop import check_visible
from core.desktop_alerts import _uri
from core.desktop_events import MAX_LINE
from core.desktop_rpc import DesktopError, canonical_id
from core.telegram_settings import names
from core.usage_profiles import list_accounts, verify_scope

DAYS = 14
WINDOW = DAYS * 86400
UNKNOWN = "Sem atribuição"
FIELDS = ("total_tokens", "input_tokens", "cached_input_tokens", "output_tokens", "reasoning_output_tokens")


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def note_turn(gate, owner, route, tid, turn):
    # A rota foi autenticada antes e depois do turno. Nunca deduzir pelo criador do chat.
    try:
        now = int(time.time())
        with record(gate, owner, route.scope, route.tag, now) as state:
            state.setdefault("turns", {})[digest(tid + "/" + turn)] = now
    except Exception as exc:
        logging.getLogger(__name__).warning("Turno sem atribuição local (%s)", type(exc).__name__)


def indexed(home, project, since):
    with closing(sqlite3.connect(_uri(home, "state_5.sqlite"), uri=True, timeout=1)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        return db.execute("""
            SELECT id, name, creator_user_id, creator_account_id, rollout_path, created_at
            FROM threads t WHERE cwd COLLATE NOCASE IN (?, ?) AND updated_at >= ?
            AND source IN ('cli','vscode') AND model_provider='openai'
            AND archived=0 AND attached_thread_parent_id IS NULL AND agent_role IS NULL
            AND NOT EXISTS (SELECT 1 FROM thread_spawn_edges WHERE child_thread_id=t.id)
            ORDER BY updated_at DESC
        """, (str(project), "\\\\?\\" + str(project), since)).fetchall()


def label(value):
    return value if isinstance(value, str) and re.fullmatch(r"[a-zA-Z0-9._-]{1,48}", value) else "N/D"


def counts(obj):
    if not isinstance(obj, dict):
        return None
    values = [obj.get(k, 0) for k in FIELDS]
    if all(type(n) is int and 0 <= n < 10**15 for n in values) and values[0]:
        return values


def signal(limits, at):
    """Sinal de cota do próprio evento. Só usar a janela principal do Codex."""
    if not isinstance(limits, dict) or limits.get("limit_id") != "codex":
        return None
    def window(key, minutes):
        item = limits.get(key)
        if not isinstance(item, dict) or item.get("window_minutes") != minutes:
            return None
        reset, used = item.get("resets_at"), item.get("used_percent")
        if (type(reset) is int and at < reset <= at + minutes * 60 + 120
                and type(used) in (int, float) and 0 <= used <= 100):
            return reset, 100 - used
    week = window("secondary", 10080)
    short = window("primary", 300)
    if week:
        return [at, *week, *(short or (None, None))]


def compatible(seconds, observed, local):
    if abs(seconds) <= 60:
        return abs(observed - local) <= 3
    return observed <= local + 1 if seconds > 0 else local <= observed + 1


def attribution(turn, receipts, history, evidence, allowed):
    """Um único resultado por turno. A cota nunca é prova de identidade."""
    unknown = None, "unknown"
    if not turn:
        return unknown
    if turn in receipts:
        tag = receipts[turn]
        return (tag, "confirmed") if tag in allowed else unknown
    if not evidence:
        return unknown
    candidates = set()
    for at, end, week, reset, five in evidence:
        matches = set()
        for tag, readings in history.items():
            # Não atravessar ciclos nem desempatar excluindo contas fora da autorização.
            same = [r for r in readings if r[2] and abs(r[2] - end) <= 60 and r[0] < r[2]]
            if not same:
                continue
            stamp, balance, _, short = min(same, key=lambda r: abs(r[0] - at))
            # Uma leitura posterior não deve ter mais saldo dentro do mesmo ciclo.
            if not compatible(stamp - at, balance, week):
                continue
            if (reset and reset - 18000 <= stamp < reset and short is not None
                    and not compatible(stamp - at, short, five)):
                continue
            matches.add(tag)
        if len(matches) != 1:
            return unknown
        candidates.update(matches)
    if len(candidates) == 1 and candidates.issubset(allowed):
        return next(iter(candidates)), "estimated"
    return unknown


def consume(state, row, tid, floor, now, buckets, anonymous=False):
    body = row.get("payload")
    if not isinstance(body, dict):
        return
    kind = body.get("type") if row.get("type") == "event_msg" else row.get("type")
    if kind in ("task_started", "turn_started", "turn_context"):
        turn = body.get("turn_id")
        key = digest(tid + "/" + turn) if not anonymous and isinstance(turn, str) and turn else ""
        if key != state.get("turn") or (anonymous and kind != "turn_context"):
            state.update(turn=key, model="N/D", effort="N/D")
        if kind == "turn_context":
            state.update(model=label(body.get("model")), effort=label(body.get("effort")))
        return
    if kind != "token_count" or not isinstance(body.get("info"), dict):
        return
    info = body["info"]
    total = counts(info.get("total_token_usage"))
    if not total:
        return
    previous = state.get("total")
    if previous == total:
        return
    state["total"] = total
    # Contadores cumulativos podem ser repetidos ou reiniciados na compactação.
    if previous and total[0] > previous[0]:
        delta = [max(0, x-y) for x, y in zip(total, previous)]
    else:
        delta = counts(info.get("last_token_usage"))
        if not delta or delta[0] > total[0]:
            state["gap"] = True
            return
    stamp = int(datetime.fromisoformat(row["timestamp"]).timestamp())
    if floor <= stamp <= now and stamp // 3600 * 3600 >= now - WINDOW:
        turn = state.get("turn")
        sample = signal(body.get("rate_limits"), stamp) if turn else None
        if sample:
            signals = state.setdefault("signals", {})
            previous = signals.get(turn, [])
            # Primeiro e último ponto de cada turno. Bloquear mudanças de ciclo no mesmo turno.
            if previous is not None:
                if previous and abs(previous[0][1] - sample[1]) > 60:
                    signals[turn] = None
                else:
                    signals[turn] = previous[:1] + [sample]
        key = (stamp // 3600 * 3600, state.get("turn", ""), state.get("model", "N/D"), state.get("effort", "N/D"))
        for i, value in enumerate(delta):
            buckets[key][i] += value


def scan(home, tid, path, saved, floor, now, budget, anonymous_project=None, *, match=False):
    root = home / "sessions"
    p = Path(path)
    # Alguns rollouts do índice têm um segundo UUID após o ID da conversa.
    suffix = p.stem.rpartition("-" + str(tid))
    if (not canonical_id(tid) or not p.is_absolute() or not p.name.startswith("rollout-")
            or p.suffix != ".jsonl" or not suffix[1]
            or (suffix[2] and not (suffix[2].startswith("_") and canonical_id(suffix[2][1:])))
            or not re.fullmatch(r"\d{4}/\d{2}/\d{2}", "/".join(p.parts[-4:-1]))):
        raise ValueError()
    target = root.joinpath(*p.parts[-4:])
    if target.resolve(strict=True) != target or not target.samefile(p):
        raise ValueError()
    ident = _file_id(target.lstat())
    identity = list(ident[:2])
    with target.open("rb", buffering=(16 if saved else 512) * 1024) as stream:
        if list(_file_id(os.fstat(stream.fileno()))[:2]) != identity:
            raise ValueError()
        first = stream.readline(MAX_LINE + 1)
        if not first.endswith(b"\n"):
            raise ValueError()
        meta = json.loads(first)
        details = meta.get("payload", {})
        if (meta.get("type") != "session_meta" or details.get("id") != tid or details.get("agent_role")
                or details.get("thread_source") not in (None, "user")):
            raise ValueError()
        if anonymous_project is not None:
            cwd = Path(str(details.get("cwd", "")).removeprefix("\\\\?\\"))
            if (not cwd.is_absolute() or cwd.drive.casefold() != anonymous_project.drive.casefold()
                    or (cwd != anonymous_project and cwd.resolve(strict=True) != anonymous_project)):
                raise ValueError()
        version = 2 if anonymous_project is None or match else 1
        state = dict(saved) if saved.get("schema", 1) == version else {}
        offset = state.get("offset", 0)
        stream.seek(max(0, offset - 256))
        if (identity != state.get("id") or not len(first) <= offset <= ident[2]
                or hashlib.sha256(stream.read(min(offset, 256))).hexdigest() != state.get("tail")):
            state = {"id": identity}
            offset = len(first)
        state["signals"] = dict(state.get("signals", {}))
        buckets = defaultdict(lambda: [0] * len(FIELDS))
        for hour, turn, model, effort, values in state.get("rows", []):
            if hour >= now - WINDOW:
                buckets[hour, turn, model, effort] = values[:]
        stream.seek(offset)
        stop = min(ident[2], offset + budget)
        while stream.tell() < stop:
            line = stream.readline(MAX_LINE + 1)
            if not line.endswith(b"\n"):
                if len(line) > MAX_LINE:
                    state["discard"] = True
                    offset = stream.tell()
                    continue
                break
            offset = stream.tell()
            if state.pop("discard", False):
                continue
            if not any(k in line[:180] for k in (b'"turn_context"', b'"task_started"', b'"turn_started"', b'"token_count"')):
                continue
            try:
                consume(state, json.loads(line), tid, floor, now, buckets, version == 1)
            except (KeyError, ValueError, TypeError, OverflowError, OSError, AttributeError):
                state["gap"] = True
        used = offset - state.get("offset", len(first))
        stream.seek(max(0, offset - 256))
        keys = {key[1] for key in buckets}
        state["signals"] = {k: v for k, v in state["signals"].items() if k in keys}
        state.update(schema=version, offset=offset, tail=hashlib.sha256(stream.read(min(offset, 256))).hexdigest(),
                     rows=[[*key, values] for key, values in buckets.items()])
        return state, used, offset < ident[2]


def accounts(gate, owner, scope):
    aliases = names(gate, owner)
    labels = {}
    for i, account in enumerate(list_accounts(gate, owner, scope), 1):
        name = aliases.get(account.tag, f"Conta {i}")
        while name in labels.values() or name in ("Todas as contas", UNKNOWN):
            name += f" · {i}"
        labels[account.tag] = name
    return labels


def anonymous_stats(gate, owner, scope, project, enabled=None):
    """Consentimento por projeto vinculado ao pareamento local."""
    with record(gate, owner, scope, "anonymous:" + project, time.time()) as state:
        if enabled is not None:
            state["enabled"] = enabled is True
            state.pop("match", None)
        active = state.get("enabled") is True
    if enabled is False:
        with record(gate, owner, scope, "stats-full:" + project, time.time()) as cache:
            cache.pop("files", None)
            cache["revision"] = cache.get("revision", 0) + 1
    return active


def match_stats(gate, owner, scope, project, enabled=None):
    """Consentimento separado para cruzar cotas sem expor títulos de sessões anônimas."""
    with record(gate, owner, scope, "anonymous:" + project, time.time()) as state:
        if state.get("enabled") is not True:
            if enabled is not None:
                raise DesktopError("Ative a cobertura de sessões sem título primeiro.")
            return False
        if enabled is not None:
            if type(enabled) is not bool or enabled == state.get("match", False):
                raise DesktopError("Cobertura alterada. Atualize o painel.")
            state["match"] = enabled
        active = state.get("match") is True
    if enabled is False:
        with record(gate, owner, scope, "stats-full:" + project, time.time()) as cache:
            cache.pop("files", None)
            cache["revision"] = cache.get("revision", 0) + 1
    return active


def collect(service, owner, scope, home=None, now=None, budget=256 * 1024**2):
    now = int(now or time.time())
    floor = now - WINDOW
    home = home or Path.home() / ".codex"
    gate = service.gate
    project = project_key(service.project)
    include = anonymous_stats(gate, owner, scope, project)
    match = include and match_stats(gate, owner, scope, project)
    key = ("stats-full:" if include else "stats:") + project
    roster = list_accounts(gate, owner, scope)
    allowed = {a.tag for a in roster if a.number or project in a.projects}
    labels = accounts(gate, owner, scope)
    turns, history, goals, resets, held = {}, {}, {}, {}, {}
    cycles = {}
    for tag in labels:
        with record(gate, owner, scope, tag, now) as state:
            cycles[tag] = state.get("cycle_log", [])
            resets[tag] = state.get("resets", [])
            history[tag] = state.get("history", [])
            goals[tag] = state.get("goals", [])
            held[tag] = state.get("held_history", {})
            for turn in state.get("turns", {}):
                turns[turn] = tag if turn not in turns else None
    with record(gate, owner, scope, key, now) as state:
        old = state.get("files", {})
        rev = state.get("revision", 0)
    if include and not old:
        with record(gate, owner, scope, "stats:" + project, now) as base:
            old = base.get("files", {})
    partial = False
    files, rows, prompts = {}, [], {}
    try:
        threads = indexed(home, service.project, floor)
    except (sqlite3.Error, OSError, DesktopError):
        threads = []
        partial = True
    creators = {}
    hidden = anonymous_count = 0
    for tid, name, user, account, path, created in threads:
        if user and account and (user, account) not in creators:
            creators[user, account] = gate.desktop_accounts(owner, json.dumps([user, account]))[1]
        anonymous = creators.get((user, account)) not in allowed
        if anonymous and not include:
            hidden += 1
            continue
        token = digest(("anonymous/" if anonymous else "") + tid)
        try:
            data, used, more = scan(home, tid, path, old.get(token, {}), max(created, floor), now, max(0, budget),
                                    service.project if anonymous else None, match=match)
            budget -= used
            files[token] = data
            partial |= more or bool(data.get("gap"))
        except (ValueError, TypeError, AttributeError, OSError, DesktopError, RuntimeError):
            partial = True
            continue
        if anonymous:
            anonymous_count += 1
            title = None
        else:
            try:
                title = " ".join(check_visible(name or "").split())
            except DesktopError:
                title = ""
            if not title or "@" in title or "://" in title or re.search(r"\S{32,}", title):
                title = "Chat"
            title = "".join(c for c in title if c.isprintable())[:40] + " · " + token[:5]
        resolved = {}
        for hour, turn, model, effort, values in data["rows"]:
            if turn not in resolved:
                resolved[turn] = attribution(turn, turns, history, data["signals"].get(turn), allowed)
            tag, confidence = resolved[turn]
            rows.append((datetime.fromtimestamp(hour), tag, title, model, effort, *values, confidence))
            if turn:
                item = prompts.setdefault(turn, [datetime.fromtimestamp(hour), tag, title, model, effort, 0, confidence])
                item[0] = max(item[0], datetime.fromtimestamp(hour))
                item[5] += values[0]
                if item[3:5] != [model, effort]:
                    item[3:5] = ["Misto", "—"]
    if include != anonymous_stats(gate, owner, scope, project) or match != match_stats(gate, owner, scope, project):
        raise DesktopError("A cobertura mudou. Atualize o gráfico.")
    if threads or not partial:
        with record(gate, owner, scope, key, now) as state:
            if rev == state.get("revision", 0) and files != old:
                state.update(files=files, revision=rev + 1)
    if (roster != list_accounts(gate, owner, scope) or project_key(service.project) != project
            or include != anonymous_stats(gate, owner, scope, project)
            or match != match_stats(gate, owner, scope, project)):
        raise DesktopError("As permissões mudaram. Atualize o gráfico.")
    verify_scope(gate, owner, scope)
    return dict(now=datetime.fromtimestamp(now), rows=rows, cycles=cycles, history=history, goals=goals, resets=resets, held=held, labels=labels,
                partial=partial, hidden=hidden, anonymous=anonymous_count, prompts=list(prompts.values()))


async def maintain(service):
    """Indexar aos poucos enquanto o bot está livre. Não iniciar consultas nem turnos."""
    from core.usage_profiles import scope_for
    await asyncio.sleep(60)
    while True:
        try:
            owner = service.gate.paired_user_id()
            if owner and service.project and not getattr(service, "running", None):
                scope = scope_for(service.gate, owner)
                await asyncio.to_thread(collect, service, owner, scope, budget=64 * 1024**2)
        except Exception as exc:
            logging.getLogger(__name__).warning("Histórico parcial (%s)", type(exc).__name__)
        await asyncio.sleep(900)
