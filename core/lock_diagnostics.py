"""Sinais locais informativos. Nenhum resultado concede permissão de escrita."""
import asyncio
import ctypes as c
from ctypes import wintypes as w
import json
import os
from pathlib import Path
import sqlite3
import stat

from core.conversation_lock import writer_in_use
from core.conversation_release import _query
from core.desktop_rpc import DesktopError, canonical_id


class Process(c.Structure):
    _fields_ = [("pid", w.DWORD), ("created", w.FILETIME)]


class App(c.Structure):
    _fields_ = [("proc", Process), ("name", w.WCHAR * 256), ("svc", w.WCHAR * 64),
                ("kind", w.DWORD), ("status", w.DWORD), ("session", w.DWORD), ("restartable", w.BOOL)]


def classify(path):
    path = path.lower().replace("/", "\\")
    if not path.endswith("\\codex.exe"):
        return None
    if "\\windowsapps\\openai.codex_" in path and "\\app\\resources\\" in path:
        return "Codex Desktop"
    if "\\extensions\\openai.chatgpt-" in path:
        return "Extensão do VS Code"
    if "\\app-server-daemon\\" in path:
        return "Servidor local do Codex"
    if "\\node_modules\\@openai\\codex" in path:
        return "Codex CLI"
    return "Processo do Codex"


def application(proc):
    kernel = c.WinDLL("kernel32")
    kernel.OpenProcess.restype = w.HANDLE
    handle = kernel.OpenProcess(0x1000, False, proc.pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return None
    handle = w.HANDLE(handle)
    try:
        created = w.FILETIME()
        if not kernel.GetProcessTimes(handle, c.byref(created), *[c.byref(w.FILETIME()) for _ in range(3)]):
            return None
        if bytes(created) != bytes(proc.created):
            return None
        buf = c.create_unicode_buffer(32768)
        if kernel.QueryFullProcessImageNameW(handle, 0, buf, c.byref(w.DWORD(len(buf)))):
            return classify(buf.value)
    finally:
        kernel.CloseHandle(handle)


def holder(home, tid):
    # Restart Manager só enumera processos com o arquivo aberto. Não solicita encerramento.
    rm = c.WinDLL("rstrtmgr")
    handle = w.DWORD()
    if rm.RmStartSession(c.byref(handle), 0, c.create_unicode_buffer(33)):
        return None
    try:
        paths = (w.LPCWSTR * 1)(str(home / "thread-writer-locks" / (tid + ".lock")))
        if rm.RmRegisterResources(handle, 1, paths, 0, None, 0, None):
            return None
        apps = (App * 32)()
        count = w.UINT(len(apps))
        if rm.RmGetList(handle, c.byref(w.UINT()), c.byref(count), apps, c.byref(w.DWORD())):
            return None
        if count.value == 1:
            return application(apps[0].proc)
    finally:
        rm.RmEndSession(handle)


def worktree(home, root):
    # Não seguir caminhos externos, pontos de junção ou caminhos de rede descritos no anexo.
    if not isinstance(root, str) or os.name != "nt":
        return "estado não confirmado"
    path = Path(root)
    base = home / "worktrees"
    if (path.parent.parent != base or any(part in (".", "..") or ":" in part
                                         or os.path.isreserved(part) or part.endswith((" ", ".")) for part in path.parts[-2:])):
        return "estado não confirmado"
    for folder in (home, base, path.parent, path, path / ".git"):
        try:
            info = folder.lstat()
        except FileNotFoundError:
            return "diretório ausente · possível vínculo antigo" if folder != path / ".git" else "sem metadados Git"
        if getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            return "estado não confirmado"
    return "diretório e metadados Git presentes"


def links(home, tid):
    row = _query(home, "state_5.sqlite", """
        SELECT EXISTS(SELECT 1 FROM thread_spawn_edges WHERE parent_thread_id=:tid OR child_thread_id=:tid)
            OR attached_thread_parent_id IS NOT NULL OR EXISTS(
                SELECT 1 FROM threads WHERE attached_thread_parent_id=:tid),
            (SELECT count(*) FROM thread_attachments WHERE thread_id=:tid OR
                instr(identity_key,:tid)>0 OR instr(payload,:tid)>0),
            daybreak_enabled FROM threads WHERE id=:tid
    """, tid)
    if not row:
        return ["Vínculos não confirmados"]
    result = []
    if row[0]:
        result.append("🔗 Conversas vinculadas")
    if row[2]:
        result.append("Automação ativa")
    if row[1]:
        result.append(f"📎 Anexos ou referências · {row[1]}")
        item = _query(home, "state_5.sqlite", """
            SELECT payload, (SELECT count(DISTINCT thread_id) FROM thread_attachments b
              WHERE b.attachment_type='worktree' AND b.identity_key=a.identity_key)
            FROM thread_attachments a WHERE thread_id=:tid AND attachment_type='worktree'
            ORDER BY created_at DESC LIMIT 1
        """, tid)
        if item:
            root = json.loads(item[0]).get("root")
            result.append("🌿 Worktree · " + worktree(home, root))
            if item[1] > 1:
                result.append(f"Vínculo compartilhado por {item[1]} conversas")
    return result


def inspect(tid, status):
    home = Path.home() / ".codex"
    lines = []
    if not canonical_id(tid):
        return "🔒 Diagnóstico local indisponível."
    errors = (DesktopError, OSError, sqlite3.Error, ValueError, TypeError, AttributeError)
    try:
        if writer_in_use(tid):
            name = holder(home, tid)
            if not writer_in_use(tid):
                lines.append("A trava mudou durante a consulta. Confira /status.")
            else:
                lines.append("🔒 Trava de escrita · " + (name or "aplicativo não identificado"))
        else:
            lines.append("Sem trava de escrita detectada nesta consulta.")
    except errors:
        lines.append("🔒 Responsável pela trava não confirmado")
    if status and (status[0] == "active" or (len(status) > 1 and status[1] == "inProgress")):
        lines.append("⏳ Tarefa em andamento")
    elif status == ("idle", "completed"):
        lines.append("Último turno concluído · servidor consultado ocioso")
    else:
        lines.append("Atividade atual do PC não confirmada")
    for label, filename, sql in (
        ("Fila do Codex", "queue_1.sqlite", "SELECT count(*) FROM queued_items WHERE thread_id=:tid"),
        ("Objetivo ou continuação pendente", "goals_1.sqlite", """
            SELECT EXISTS(SELECT 1 FROM thread_goals WHERE thread_id=:tid
            UNION ALL SELECT 1 FROM thread_goal_continuation_deferrals WHERE thread_id=:tid)""")):
        try:
            count = _query(home, filename, sql, tid)[0]
            if count:
                lines.append(f"⏳ {label} · {count}")
        except errors:
            lines.append(label + " · sem confirmação")
    try:
        lines.extend(links(home, tid))
    except errors:
        lines.append("Vínculos não confirmados")
    return "\n".join(lines)


async def diagnosis(tid, status=None):
    try:
        return await asyncio.wait_for(asyncio.to_thread(inspect, tid, status), 6)
    except Exception:
        return "🔒 Diagnóstico local indisponível."
