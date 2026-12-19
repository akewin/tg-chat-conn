"""Verificação da passagem de uma única conversa do PC para o Telegram."""

import asyncio
import hashlib
import os
import sqlite3
import stat
import time
from contextlib import closing
from dataclasses import dataclass, replace
from pathlib import Path

from core.command_names import command_ref, instructions
from core.conversation_lock import writer_in_use
from core.conversation_rpc import original_file
from core.desktop import Revision, check_visible, revision
from core.desktop_profiles import profile
from core.desktop_rpc import DesktopError, canonical_id
from core.usage_profiles import registration_lock, scope_for

CHANGED = "A conversa, o histórico ou a conta mudou. Confira o último turno com /atualizar."
LINKED = "Há um vínculo com outra conversa ou um anexo. Confira os vínculos no PC."
ACTIVE = "Há atividade, uma fila ou um objetivo pendente. Conclua o trabalho no PC e use /atualizar."
UNKNOWN = "Não foi possível confirmar o histórico e os vínculos. Confira a conversa no PC."


@dataclass(frozen=True, repr=False)
class ReleaseCheck:
    view: Revision
    name: str
    path: Path
    file_id: tuple
    modified: int
    digest: bytes
    locked: bool
    scope: str


def _file_id(info):
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or not info.st_size or not info.st_ino
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise DesktopError(UNKNOWN)
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def _query(home, filename, sql, tid):
    index = home / filename
    if index.resolve(strict=True) != index:
        raise DesktopError(UNKNOWN)
    _file_id(index.lstat())
    with closing(sqlite3.connect(index.as_uri() + "?mode=ro", uri=True, timeout=2)) as db:
        db.execute("PRAGMA query_only=ON")
        return db.execute(sql, {"tid": tid}).fetchone()


def _check_links(home, tid, path, archived):
    # A leitura de uma conversa não enumera filhos. A consulta ao índice
    # nativo verifica as duas direções, inclusive conversas arquivadas.
    row = _query(home, "state_5.sqlite", """
            SELECT rollout_path, archived, daybreak_enabled, attached_thread_parent_id,
                   EXISTS(SELECT 1 FROM thread_spawn_edges
                          WHERE parent_thread_id=:tid OR child_thread_id=:tid),
                   EXISTS(SELECT 1 FROM threads WHERE attached_thread_parent_id=:tid),
                   EXISTS(SELECT 1 FROM thread_attachments
                          WHERE thread_id=:tid OR instr(identity_key,:tid)>0 OR instr(payload,:tid)>0)
            FROM threads WHERE id=:tid
        """, tid)
    if not row or row[1] != int(archived) or not Path(row[0]).samefile(path):
        raise DesktopError(instructions(CHANGED))
    if row[2]:
        raise DesktopError(instructions(ACTIVE))
    if any(row[3:]):
        raise DesktopError(LINKED)


def _check_pending(tid):
    # Os RPCs de fila e objetivo recusam conversas arquivadas. Conferir o
    # esquema e os registros antes de orientar o usuário e antes de restaurar.
    home = Path.home() / ".codex"
    if (_query(home, "queue_1.sqlite", "SELECT 1 FROM queued_items WHERE thread_id=:tid LIMIT 1", tid)
            or _query(home, "goals_1.sqlite", """
                SELECT 1 FROM thread_goals WHERE thread_id=:tid
                UNION ALL SELECT 1 FROM thread_goal_continuation_deferrals WHERE thread_id=:tid LIMIT 1
            """, tid)):
        raise DesktopError(instructions(ACTIVE))


def check_idle_receipt(tid, path, *, locked=True):
    """Só para baixa local de interrupção. Não concede escrita nem altera vínculos."""
    from core.lock_diagnostics import holder
    home = Path.home() / ".codex"
    try:
        row = _query(home, "state_5.sqlite", """
            SELECT rollout_path FROM threads WHERE id=:tid AND archived=0 AND (daybreak_enabled=0 OR daybreak_enabled IS NULL)
        """, tid)
        if not row or not Path(row[0]).samefile(path) or (locked and holder(home, tid) != "Codex Desktop"):
            raise DesktopError("Não foi possível confirmar a sessão ociosa no Desktop. Confira /status.")
        _check_pending(tid)
    except (OSError, sqlite3.Error, TypeError, ValueError, AttributeError) as exc:
        raise DesktopError("Não foi possível verificar a atividade local. Confira /status.") from exc


def _fingerprint(thread, archived_from=None, *, native=False):
    home = Path.home() / ".codex"
    if archived_from is None:
        path = original_file(thread, home, reading=native)
    else:
        path = home / "archived_sessions" / archived_from.name
        if (path.resolve(strict=True) != path or not path.samefile(thread["path"])
                or archived_from.resolve() != archived_from
                or archived_from.exists() or archived_from.is_symlink()):
            raise DesktopError(instructions(CHANGED))
    before = _file_id(path.lstat())
    with path.open("rb") as handle:
        if _file_id(os.fstat(handle.fileno())) != before:
            raise DesktopError(instructions(CHANGED))
        digest = hashlib.file_digest(handle, "sha256").digest()
    _check_links(home, thread["id"], path, archived_from is not None)
    if _file_id(path.lstat()) != before:
        raise DesktopError(instructions(CHANGED))
    return path, before[:3], before[3], digest


def _check_access(service, owner, view):
    if (not service.allow_input or not service.project or not owner or service.gate.paired_user_id() != owner
            or not canonical_id(view.thread_id) or view.availability != "busy" or not view.writer_locked
            or view.method or view.status not in (("notLoaded", "completed"), ("idle", "completed"))):
        raise DesktopError(f"Abra o turno concluído mais recente com {command_ref('refresh')}.")
    if service.running or service.outbox.pending(view.thread_id):
        raise DesktopError("Há um envio em acompanhamento. Confira /status.")
    if service.route:
        service._check(owner, service.route)
        service.exclusive(owner, view.thread_id, enforce=True)
        stamp = (service.route.tag, service.session)
    else:
        stamp = service.selected
    if stamp != view.stamp:
        raise DesktopError(instructions(CHANGED))


def _check_head(thread, turn, account, view, *, restored=False):
    if any(thread.get(k) for k in ("forkedFromId", "parentThreadId", "attachedToThreadId")):
        raise DesktopError(LINKED)
    current = revision(thread, turn, account)
    if (current.status not in (("notLoaded", "completed"), ("idle", "completed"))
            or not current.method or thread.get("daybreakEnabled") or thread.get("daybreakProgramPropagationEnrolled")):
        raise DesktopError(instructions(ACTIVE))
    if restored:
        # Levar em conta a mudança de updatedAt causada por thread/unarchive.
        # O arquivo, seu conteúdo e o último turno ainda devem coincidir.
        current = replace(current, updated=view.updated)
    if replace(current, method=None, status=view.status) != view:
        raise DesktopError(instructions(CHANGED))
    return current


async def _snapshot(service, rpc, account, view, scope, *, restored=False):
    tid = view.thread_id
    await service._visible(rpc, tid)
    thread, turn, _ = await service._read(rpc, tid, full=False)
    current = _check_head(thread, turn, account, view, restored=restored)
    data = await rpc.call("thread/queue/list", {"threadId": tid, "limit": 1})
    goal = await rpc.call("thread/goal/get", {"threadId": tid})
    if data.get("data") != [] or data.get("nextCursor") is not None or goal.get("goal", False) is not None:
        raise DesktopError(instructions(ACTIVE))
    name = check_visible(thread.get("name") or tid[:8])
    native = bool(service.native_topic)
    if native:
        service._native_stamp(thread, rpc)
    path, file_id, modified, digest = await asyncio.to_thread(_fingerprint, thread, native=native)
    locked = await asyncio.to_thread(writer_in_use, tid)
    return ReleaseCheck(view, name, path, file_id, modified, digest, locked or current.status[0] == "idle", scope)


async def check_release(service, owner, view, previous=None):
    """Soltar a conexão e a exclusão do bot entre consultas."""
    if service._lock.locked():
        raise DesktopError(f"Aguarde a operação atual e use {command_ref('refresh')}.")
    try:
        async with service._lock:
            _check_access(service, owner, view)
            scope = scope_for(service.gate, owner)
            async with service._connection(owner) as (rpc, account):
                result = await _snapshot(service, rpc, account, view, scope)
            _check_access(service, owner, view)
            if (scope != scope_for(service.gate, owner)
                    or (previous and replace(result, locked=previous.locked) != previous)):
                raise DesktopError(instructions(CHANGED))
            return result
    except (OSError, sqlite3.Error, TypeError, AttributeError, KeyError, ValueError, RuntimeError):
        raise DesktopError(UNKNOWN) from None


def still_locked(check):
    """Sondagem barata. Toda mudança passa pela verificação completa."""
    try:
        return (_file_id(check.path.lstat()) == (*check.file_id, check.modified)
                and writer_in_use(check.view.thread_id))
    except (OSError, DesktopError):
        return False


@dataclass(frozen=True, repr=False)
class RestoreRequest:
    check: ReleaseCheck
    local_stamp: tuple
    expires: float


async def prepare_restore(service, owner, check):
    """Vincular o pedido à conta nativa enquanto a conversa ainda está ativa no índice."""
    if not service.route:
        raise DesktopError(f"Escolha uma conta autorizada para o projeto em {command_ref('accounts')} antes de continuar.")
    _check_access(service, owner, check.view)
    tid = check.view.thread_id
    async with service.connector(allow_input=False) as local:
        account = await profile(service.gate, owner, local)
        if not account.number or (service.native_topic and account.active != service.route.tag):
            raise DesktopError("Conta local sem autorização. Conclua a liberação no PC.")
        await service._visible(local, tid)
        # O perfil de envio pode ver notLoaded enquanto o servidor nativo executa uma tarefa.
        thread, turn, _ = await service._read(local, tid, full=False)
        state = thread.get("status") or {}
        if (state.get("type") not in ("idle", "notLoaded") or state.get("activeFlags")
                or turn.get("status") != "completed"):
            raise DesktopError(instructions(ACTIVE))
        if (turn.get("id") != check.view.turn_id or thread.get("sessionId") != check.view.session
                or thread.get("modelProvider") != check.view.provider or thread.get("archived")):
            raise DesktopError(instructions(CHANGED))
        if account != await profile(service.gate, owner, local):
            raise DesktopError(instructions(CHANGED))
    updated = await check_release(service, owner, check.view, check)
    if not updated.locked:
        raise DesktopError(f"A trava já foi liberada. Use {command_ref('refresh')}.")
    try:
        await asyncio.to_thread(_check_pending, tid)
    except (OSError, sqlite3.Error):
        raise DesktopError(UNKNOWN) from None
    return RestoreRequest(updated, account.stamp, time.monotonic() + 180)


async def _archived_file(service, rpc, account, check):
    tid = check.view.thread_id
    await service._visible(rpc, tid, archived=True)
    thread, turn, _ = await service._read(rpc, tid, full=False)
    _check_head(thread, turn, account, check.view)
    if (thread["status"]["type"] != "notLoaded" or thread.get("historyMode") != "paginated"
            or (thread.get("name") or tid[:8]) != check.name or await asyncio.to_thread(writer_in_use, tid)):
        raise DesktopError(instructions(CHANGED))
    _, file_id, modified, digest = await asyncio.to_thread(_fingerprint, thread, check.path)
    if (file_id, modified, digest) != (check.file_id, check.modified, check.digest):
        raise DesktopError(instructions(CHANGED))


async def restore_confirmed(service, owner, request, *, guard=None):
    """Só restaurar após o usuário confirmar o arquivamento manual dessa mesma conversa."""
    check = request.check
    tid = check.view.thread_id

    def validate():
        _check_access(service, owner, check.view)
        if (not service.route or not check.locked or time.monotonic() > request.expires
                or scope_for(service.gate, owner) != check.scope):
            raise DesktopError("Pedido inválido ou expirado. Confira as conversas arquivadas no PC.")

    attempted = False
    try:
        if service._lock.locked():
            raise DesktopError("Há outra operação em andamento. Confira as conversas arquivadas no PC.")
        async with service._lock:
            validate()
            with registration_lock():
                async with service._connection(owner) as (rpc, account):
                    # Usar apenas o servidor original. O executor de envio tem outro CODEX_HOME.
                    async with service.connector(allow_input=True) as local:
                        native = await profile(service.gate, owner, local)
                        if not native.number or native.stamp != request.local_stamp:
                            raise DesktopError(instructions(CHANGED))
                        await service._visible(local, tid, archived=True)
                        await _archived_file(service, rpc, account, check)
                        if guard:
                            await guard()
                        await service._bound(rpc, owner, service.route)
                        if native != await profile(service.gate, owner, local):
                            raise DesktopError(instructions(CHANGED))
                        await asyncio.to_thread(_check_pending, tid)
                        if await asyncio.to_thread(writer_in_use, tid):
                            raise DesktopError(instructions(ACTIVE))
                        validate()
                        attempted = True
                        await local.restore_archived(tid)
                        if native != await profile(service.gate, owner, local):
                            raise DesktopError(instructions(CHANGED))
                    result = await _snapshot(service, rpc, account, check.view, check.scope, restored=True)
                _check_access(service, owner, check.view)
                # O Codex atualiza também o mtime ao restaurar. Continuam obrigatórios
                # dispositivo, ID do arquivo, tamanho, SHA-256, caminho e revisão do turno.
                if (replace(result, locked=True, modified=check.modified) != check
                        or scope_for(service.gate, owner) != check.scope):
                    raise DesktopError(instructions(CHANGED))
                return result
    except Exception as exc:
        if attempted:
            raise DesktopError("Restauração sem confirmação de integridade. Confira no PC a conversa "
                               "original e as arquivadas antes de continuar. O bot não repetirá o pedido.") from None
        if isinstance(exc, DesktopError):
            raise
        raise DesktopError(UNKNOWN) from None
