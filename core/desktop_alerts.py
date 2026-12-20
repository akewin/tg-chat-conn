"""Sinais locais de leitura. Índices de conversas e objetivos em modo somente leitura."""

import asyncio
import json
import re
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

from core.conversation_release import _file_id
from core.conversation_routes import project_key
from core.desktop import check_visible
from core.desktop_profiles import profile
from core.desktop_rpc import DesktopError, canonical_id


@dataclass(frozen=True, repr=False)
class Activity:
    tid: str
    turn: str
    status: str
    name: str
    tag: str | None
    completed: int | None = None
    path: str | None = None
    goal: tuple | None = None


def _uri(home, filename):
    index = home / filename
    if index.resolve(strict=True) != index:
        raise DesktopError("Índice redirecionado.")
    _file_id(index.lstat())
    return index.as_uri() + "?mode=ro"


def activity(service, owner, home=None):
    """Apenas metadados do último turno por conversa raiz no projeto selecionado."""
    project_key(service.project)
    home = home or Path.home() / ".codex"
    folder = str(service.project)
    tags = {}
    result = {}
    with closing(sqlite3.connect(_uri(home, "state_5.sqlite"), uri=True, timeout=1)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("ATTACH DATABASE ? AS history", (_uri(home, "thread_history_1.sqlite"),))
        goals = {}
        if (home / "goals_1.sqlite").is_file():
            db.execute("ATTACH DATABASE ? AS goals", (_uri(home, "goals_1.sqlite"),))
            goals = {tid: (gid, state, stamp) for tid, gid, state, stamp in db.execute("""
                SELECT g.thread_id, g.goal_id, g.status, g.updated_at_ms FROM goals.thread_goals g
                JOIN main.threads t ON t.id = g.thread_id WHERE t.cwd COLLATE NOCASE IN (?, ?) AND NOT t.archived
                """, (folder, "\\\\?\\" + folder))}
        for tid, name, user, account, turn, status, completed, path in db.execute("""
            SELECT t.id, t.name, t.creator_user_id, t.creator_account_id, h.turn_id, h.status, h.completed_at, t.rollout_path
            FROM main.threads t
            JOIN history.thread_turns h ON h.thread_id=t.id AND h.rollout_ordinal=(
                SELECT max(x.rollout_ordinal) FROM history.thread_turns x WHERE x.thread_id=t.id)
            WHERE t.cwd COLLATE NOCASE IN (?, ?) AND t.archived=0
              AND t.source IN ('vscode','cli') AND t.model_provider='openai'
              AND t.attached_thread_parent_id IS NULL AND t.history_mode='paginated'
              AND NOT EXISTS(SELECT 1 FROM main.thread_spawn_edges e WHERE e.child_thread_id=t.id)
        """, (folder, "\\\\?\\" + folder)):
            if not canonical_id(tid) or not turn or bool(user) != bool(account):
                continue
            tag = None
            if user:
                if (user, account) not in tags:
                    tags[user, account] = service.gate.desktop_accounts(owner, json.dumps([user, account]))[1]
                tag = tags[user, account]
            try:
                name = " ".join(check_visible(name or "").split())[:72]
            except DesktopError:
                name = ""
            if "@" in name or not name:
                name = "Conversa " + tid[-8:]
            result[tid] = Activity(tid, turn, status, name, tag, completed, path, goals.get(tid))
    return result


PREVIEW_LENGTH = 180


def _excerpt(value):
    """Filtrar antes de cortar. O texto é transitório e nunca vai para o índice."""
    if not isinstance(value, str) or not value.strip():
        return ""
    check_visible(value)
    if re.search(r"(?i)@|://|\b(?:sk-|ghp_|github_pat_|AKIA)[\w-]{8,}|"
                 r"\b(?:senha|password|token|secret|chave|api[_ -]?key)\s*[:=]|"
                 r"[\u202a-\u202e\u2066-\u2069]", value):
        return ""
    line = " ".join(value.split())
    line = re.sub(r"^#{1,6} +", "", line)
    line = re.sub(r"\*\*([^*]+)\*\*", r"\1", line)
    if len(line) <= PREVIEW_LENGTH:
        return line
    cut = line[:PREVIEW_LENGTH-1]
    if not line[len(cut)].isspace():
        cut = cut.rpartition(" ")[0] or cut
    return cut.rstrip() + "…"


async def final_preview(probe, owner, item):
    """Conferir no conector a resposta final do turno exato, sem retomar a conversa."""
    if not item.tag or item.status != "completed":
        return ""
    async with probe._connection(owner) as (rpc, account):
        if account.active != item.tag:
            return ""
        await probe._visible(rpc, item.tid)
        thread, turn, _ = await probe._read(rpc, item.tid)
        if (thread.get("archived") or thread.get("attachedToThreadId") or thread.get("forkedFromId")
                or thread.get("modelProvider") != "openai" or turn.get("id") != item.turn
                or turn.get("status") != "completed" or turn.get("itemsView") != "full"):
            return ""
        for part in reversed(turn.get("items", [])):
            if part.get("type") == "agentMessage" and part.get("phase") == "final_answer":
                return _excerpt(part.get("text"))
    return ""


async def live_status(service, owner, visible, legacy=()):
    """Somente a sessão vinculada do proxy pode fornecer os indicadores em memória."""
    result = {}
    async with asyncio.timeout(12), service.connector(allow_input=False) as rpc:
        account = await profile(service.gate, owner, rpc)
        if not account.number:
            return {}
        for tid in legacy:
            try:
                await service._visible(rpc, tid)
            except DesktopError:
                continue
            result[tid] = (account.active, "visible")
        cursor, seen = None, set()
        while True:
            page = await rpc.call("thread/loaded/list", {"cursor": cursor, "limit": 100})
            for tid in page["data"]:
                if tid not in visible or not canonical_id(tid):
                    continue
                thread = (await rpc.call("thread/read", {"threadId": tid, "includeTurns": False}))["thread"]
                if thread.get("id") != tid or not service._in_scope(thread) or thread.get("attachedToThreadId"):
                    continue
                state = thread.get("status") or {}
                flags = state.get("activeFlags")
                if not isinstance(flags, list):
                    continue
                if state.get("type") == "active":
                    result[tid] = (account.active, "approval" if "waitingOnApproval" in flags else
                                   "question" if "waitingOnUserInput" in flags else "active")
            cursor = page.get("nextCursor")
            if not cursor or cursor in seen:
                break
            seen.add(cursor)
        if (await profile(service.gate, owner, rpc)).stamp != account.stamp:
            return {}
    return result
