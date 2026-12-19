"""Importação confirmada. Uma criação por vez na fila serial do bot."""
import asyncio
import logging
import secrets

from telegram.ext import ApplicationHandlerStop, TypeHandler

from bot.i18n import background_language
from core.command_names import command_ref, instructions
from bot.desktop_ui import send_panel, styled
from bot.telegram_rich import content, edit_rich_at
from bot.forum import STALE, MissingPermissions, title_hash
from telegram.error import BadRequest, NetworkError, RetryAfter
from core.usage_rpc import LoginRequired
from bot.selection import snapshot
from bot.topic_sync import isolated, preview
from core.desktop_rpc import DesktopError
from core.conversation_rpc import MissingHistory
from core.telegram_settings import forums, preferences, copy_allowed

logger = logging.getLogger(__name__)


def excluded(group):
    return (set(group.get("uncertain", []))
            | {r.get("tid") for r in group.get("origins", {}).values() if r.get("tid")})


def linked(group):
    return {r["saved"]["thread_id"] for r in group["topics"].values()}


def conflict(group, digest):
    return any(r.get("digest") == digest for r in group.get("origins", {}).values())


async def plan(forum, owner, service, key):
    group = await forum.check(owner, key)
    if group.get("job") or group.get("plain") or not group.get("sync_account"):
        raise DesktopError(f"Confira a conta padrão e a importação em {command_ref('topics')}.")
    if snapshot(service, owner, forum.scope, None) != group["sync_account"]:
        raise DesktopError(instructions(STALE))
    rows, cursors, cursor = {}, set(), None
    while True:
        page, cursor = await service.topic_candidates(owner, cursor=cursor)
        for tid, title, _ in page:
            rows[tid] = title
        if not cursor:
            break
        if cursor in cursors:
            raise DesktopError("Paginação inválida. Nenhum tópico criado.")
        cursors.add(cursor)
    bound, pending = linked(group), excluded(group)
    missing = [(tid, title) for tid, title in rows.items() if tid not in bound and tid not in pending
               and not conflict(group, title_hash(title))]
    count = len(rows.keys() & bound)
    summary = (f"💬 Encontradas · {len(rows)}\n🔗 Já vinculadas · {count}\n"
               f"📥 Para importar · {len(missing)}\n⚠️ Para conferir · {len(rows) - count - len(missing)}")
    return missing, summary


def enqueue(forum, owner, key, proof, rows):
    current = forum.binding(owner, key)
    if (current.get("sync_account") != proof or not proof or current.get("job") or not rows
            or current.get("plain") or current.get("migration")
            or not preferences(forum.gate, owner, forum.scope).get("auto_restore", True)):
        raise DesktopError(instructions(STALE))
    queue = {tid: title_hash(name) for tid, name in rows}
    job = dict(token=secrets.token_hex(12), account=proof, queue=queue, total=len(queue),
               done=0, skipped=0, paused=False, mid=None)
    forum.save(owner, dict(current, job=job))
    return job


def progress(job, *, cancelled=False):
    pending = len(job.get("pending", {}))
    total, left = job["total"], len(job["queue"])
    checked = total - left
    state = ("⏹ Encerrada" if cancelled else "📋 Concluída com pendências" if pending and not left else
             "✅ Concluída" if not left else "⏸ Pausada" if job["paused"] else "🔵 Em andamento")
    percent = min(99, (checked * 100 + total // 2) // total) if left else 100
    filled = min(9, (percent + 5) // 10) if left else 10
    lines = [f"{state} · {percent}%", "▰" * filled + "▱" * (10 - filled) + f"  {checked} de {total}",
             "", f"✅ Tópicos criados · {job['done']}", f"⏭ Ignorados · {job['skipped']}",
             f"🕓 Pendências · {pending}"]
    if job.get("reserve"):
        lines.append("🔒 Recuperação necessária em cada tópico criado.")
    if left:
        lines.append(("📦 Não processados" if cancelled else "📥 Na fila") + f" · {left}")
    if pending:
        lines.extend(["", "O Codex não encontrou o arquivo de origem das conversas pendentes."])
        if not cancelled and not job["paused"] and left:
            lines.append("A importação continua com as demais.")
    if not cancelled and job.get("reason"):
        lines.extend(["", job["reason"]])
    return "\n".join(lines)


def notice(forum, job, detail="", *, cancelled=False):
    name = forum.group_name or "Importação de tópicos"
    header = f"🗂 {name}\n📁 {forum.desktop.project.name}"
    if cancelled:
        hint = "Os tópicos criados foram mantidos."
    elif not job["queue"]:
        hint = (f"Em {command_ref('topics')} → Administrar grupo, abra Gerenciar importação para revisar e tentar as pendentes."
                if job.get("pending") else f"Confira os vínculos em {command_ref('topics')}.")
    elif job["paused"]:
        hint = f"Para retomar, abra {command_ref('topics')} → Administrar grupo → Gerenciar importação."
    else:
        hint = f"🔄 Atualização automática a cada item.\nGerencie o lote em {command_ref('topics')}."
    return "\n\n".join(filter(None, (header, progress(job, cancelled=cancelled), detail, hint)))


def track(forum, owner, key, job, mid, protect):
    group = forum.binding(owner, key)
    if group.get("job") == job:
        forum.save(owner, dict(group, job=dict(job, mid=mid, protected=protect)))


def control(forum, owner, key, token, op):
    group = forum.binding(owner, key)
    job = group.get("job")
    if not job or job["token"] != token or group.get("migration") or op not in ("pause", "resume", "cancel", "skip", "retry", "reserve"):
        raise DesktopError(instructions(STALE))
    if op == "cancel":
        forum.save(owner, dict(group, job=None))
        return "Lote encerrado. Os tópicos criados foram mantidos."
    if op in ("retry", "reserve"):
        if job["queue"] or not job.get("pending") or job["account"] != group.get("sync_account"):
            raise DesktopError(instructions(STALE))
        queue = {tid: item[0] for tid, item in job["pending"].items()}
        job = dict(job, queue=queue, pending={}, reserve=op == "reserve", done=0, skipped=0, total=len(queue))
    if not job["queue"]:
        raise DesktopError(instructions(STALE))
    if op == "skip":
        if not job["paused"] or not job["queue"]:
            raise DesktopError(instructions(STALE))
        queue = dict(job["queue"])
        del queue[next(iter(queue))]
        job = dict(job, queue=queue, skipped=job["skipped"] + 1)
        if not queue and not job.get("pending"):
            forum.save(owner, dict(group, job=None))
            return progress(dict(job, paused=False, reason=""))
    current = dict(job, reason="", paused=op == "pause" or not job["queue"], token=secrets.token_hex(12))
    forum.save(owner, dict(group, job=current))
    return progress(current)


async def report(forum, owner, job, detail="", *, cancelled=False):
    text = notice(forum, job, detail, cancelled=cancelled)
    try:
        protect = not copy_allowed(forum.gate, owner)
        if job["mid"] and job.get("protected") == protect:
            try:
                if not await edit_rich_at(forum.bot, owner, job["mid"], content(text)):
                    await forum.bot.edit_message_text(chat_id=owner, message_id=job["mid"], text=text, **styled(text))
                return job
            except BadRequest as exc:
                error = str(exc).lower()
                if "message is not modified" in error:
                    return job
                if "message to edit not found" not in error and "message can't be edited" not in error:
                    raise
        msg = await send_panel(forum.bot, text, chat_id=owner, protect_content=protect, disable_notification=True)
        return dict(job, mid=msg.message_id, protected=protect)
    except Exception:
        logger.warning("Não foi possível atualizar o aviso de importação.")
        return job


async def step(forum, owner):
    group = forum.load(owner)
    job = group.get("job")
    if not job or not job["queue"] or job["paused"] or group.get("migration") or group.get("plain"):
        return
    key = group["key"]
    tid, digest = next(iter(job["queue"].items()))
    detail = ""
    stage = "grupo e permissões do Telegram"
    try:
        group = await forum.check(owner, key)
        stage = "conta padrão e autenticação"
        if job["account"] != group.get("sync_account"):
            raise DesktopError(instructions(STALE))
        if tid in linked(group) or tid in excluded(group) or conflict(group, digest):
            job = dict(job, skipped=job["skipped"] + 1)
            detail = "Vínculo existente, criação não confirmada ou título em conflito."
        else:
            service = await isolated(forum, owner, job["account"])
            stage = "verificação da conversa e do projeto"
            try:
                marker = None
                if job.get("reserve"):
                    from bot.topic_recovery import metadata
                    saved, title, context, marker = await metadata(forum, owner, service, tid)
                else:
                    saved, title, context = (await preview(forum, owner, service, [tid]))[0]
            except MissingHistory:
                pending = dict(job.get("pending", {}))
                pending[tid] = [digest, job["total"] - len(job["queue"]) + 1]
                job = dict(job, pending=pending)
            else:
                if title_hash(title) != digest:
                    job = dict(job, skipped=job["skipped"] + 1)
                    detail = f"Título alterado. Revise a conversa em {command_ref('topics')}."
                else:
                    stage = "criação e vínculo do tópico"
                    result = await forum.link(owner, context, key, None, saved, title, None, service=service, recovery=marker)
                    job = dict(job, done=job["done"] + 1)
                    if "⚠" in result:
                        detail = f"Confira o fixado com {command_ref('refresh')} no tópico."
        queue = dict(job["queue"])
        del queue[tid]
        job = dict(job, queue=queue, paused=not queue and bool(job.get("pending")))
    except Exception as exc:
        logger.warning("Importação pausada (%s)", type(exc).__name__)
        if not forum.group or forum.group.get("migration"):
            return
        # Sem repetição cega após erro. Se houve tentativa de criação, a reserva
        # assinada em Forum.link também bloqueia a repetição em um novo lote.
        detail = (f"Confira o grupo antes de retomar. Se o tópico existir, use {command_ref('link')} nele."
                  if tid in excluded(forum.group) else "Confira a conta e a conversa antes de continuar.")
        reason = f"Falha na etapa de {stage}."
        if isinstance(exc, MissingPermissions):
            reason = "Faltam permissões · " + ", ".join(exc.missing)
        elif isinstance(exc, LoginRequired):
            reason = "Sessão expirada. Reconecte a conta padrão no PC."
        elif isinstance(exc, RetryAfter):
            reason = "O Telegram pediu uma pausa. Aguarde antes de retomar."
        elif isinstance(exc, (NetworkError, TimeoutError)):
            reason = f"Sem confirmação durante a etapa de {stage}."
        elif isinstance(exc, MissingHistory):
            reason = "Arquivo de origem indisponível ao confirmar o vínculo."
        job = dict(job, paused=True, reason=f"⚠️ Item {job['total'] - len(job['queue']) + 1} · {reason}")
    current = forum.binding(owner, key)
    if (current.get("job") or {}).get("token") != job["token"]:
        return
    forum.save(owner, dict(current, job=job if job["queue"] or job.get("pending") else None))
    updated = await report(forum, owner, job, detail)
    if updated != job and (job["queue"] or job.get("pending")):
        track(forum, owner, key, job, updated["mid"], updated["protected"])


class ImportTick:
    pass


def schedule_import(app, root):
    index = 0

    async def handle(item, context):
        nonlocal index
        try:
            owner = root.gate.paired_user_id()
            if owner and not root.desktop.running and not root.desktop.outbox.busy():
                root.load(owner)
                prefs = preferences(root.gate, owner, root.scope)
                background_language(root.gate, root.scope, prefs)
                active = [g for g in forums(prefs).values() if g.get("job") and not g["job"]["paused"]
                          and not g.get("migration")]
                if active and prefs.get("auto_restore", True):
                    group = active[index % len(active)]
                    index += 1
                    await step(root.target(owner, group["chat"]), owner)
        except Exception as exc:
            logger.warning("Ciclo de importação interrompido (%s)", type(exc).__name__)
        finally:
            if app.running:
                asyncio.get_running_loop().call_later(12, app.update_queue.put_nowait, ImportTick())
        raise ApplicationHandlerStop

    app.add_handler(TypeHandler(ImportTick, handle), group=-3)
    app.update_queue.put_nowait(ImportTick())
