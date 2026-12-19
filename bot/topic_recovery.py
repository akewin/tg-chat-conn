"""Tópicos sem acesso ao executor até o conector confirmar a cadeia original."""
import asyncio
import hashlib
import secrets
import time
from dataclasses import replace
from types import SimpleNamespace

from telegram.error import BadRequest

from core.command_names import command_ref, instructions
from bot.desktop_ui import quick_keys, styled
from bot.telegram_rich import content, send_rich
from bot.forum import STALE, title_forum
from bot.selection import snapshot
from bot.topic_sync import isolated
from core.conversation_rpc import history_stamp, MissingHistory
from core.history_sources import SourceError, SourceBusy
from core.conversation_lock import writer_in_use
from core.desktop import revision
from core.desktop_rpc import DesktopError
from core.telegram_settings import preferences, forums

LOCKED = "🔒 Histórico pendente · envio bloqueado"
FAILED = "O Codex ainda não confirmou o histórico original. O envio continua bloqueado."
NOTICE = LOCKED + "\n\nToque em 🔄 Recuperar quando a conversa original estiver acessível no Codex."


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


async def head(service, rpc, account, tid):
    await service._visible(rpc, tid)
    thread, turn, _ = await service._read(rpc, tid, full=False)
    if (thread.get("archived") or thread.get("attachedToThreadId") or not thread.get("name")
            or not thread.get("sessionId") or not thread.get("modelProvider")
            or not turn.get("id") or turn.get("itemsView") != "notLoaded"):
        raise DesktopError(FAILED)
    view = replace(revision(thread, turn, account), method=None, availability="unknown")
    return thread, view, dict(turn=digest(turn["id"]), fork=digest(thread.get("forkedFromId") or ""))


async def metadata(forum, owner, service, tid):
    async with service._connection(owner) as (rpc, account):
        thread, view, marker = await head(service, rpc, account, tid)
    context = SimpleNamespace(user_data=dict(link=view, selected=tid))
    return forum.selection(owner, context, service), title_forum(thread["name"]), context, marker


def binding(forum, owner, key, topic, version):
    row = forum.binding(owner, key, topic, version)
    current = forums(preferences(forum.gate, owner, forum.scope)).get(forum.chat)
    if (not current or current["key"] != key or current.get("migration") or current.get("plain")
            or current["topics"].get(str(topic)) != row or not row.get("recovery")):
        raise DesktopError(instructions(STALE))
    return row


def progress_text(forum, owner, group, row):
    state = row.get("audit", {})
    total = state.get("total")
    count = state.get("count", 0)
    lines = ["📚 Verificação do histórico"]
    if total:
        filled = min(10, 10 * count // total)
        numbers = f"{count:,} de {total:,} turnos".replace(",", ".")
        lines += ["", numbers, "▰" * filled + "▱" * (10 - filled)]
    retry = max(0, state.get("retry", 0) - time.time())
    if group.get("audit_pause"):
        detail = f"⏸ Leitura pausada. No privado do bot, abra {command_ref('topics')} → Administrar grupo → Históricos e nomes → Retomar leitura."
    elif not preferences(forum.gate, owner, forum.scope).get("auto_restore", True):
        detail = "⏸ Ative a retomada automática em Permissões no privado do bot."
    elif (group.get("job") or {}).get("queue"):
        detail = "⏳ A leitura aguarda a conclusão da importação do grupo."
    elif state.get("waiting"):
        from bot.selection import account_proof
        route = next((r for r in forum.desktop.routes(owner) if r.granted
                      and account_proof(forum.desktop, owner, forum.scope, r) == row["saved"]["account"]), None)
        detail = (f"👤 Selecione {route.title} no Codex Desktop." if route else
                  f"🔒 Confira a autorização da conta no privado do bot em {command_ref('accounts')}.")
    elif retry:
        detail = "🕓 O Codex não confirmou a última página. A leitura será repetida."
    elif forum.desktop.running or forum.desktop.outbox.pending(row["saved"]["thread_id"]):
        detail = "⏳ A leitura aguarda o envio atual do bot."
    else:
        detail = "🔄 Verificação em segundo plano." if count else "🕓 Na fila para verificação pelo Desktop."
    if retry and not detail.startswith(("⏸", "⏳")):
        detail += f"\nNova tentativa em cerca de {int(retry // 60) + 1} min ou mais, conforme a fila."
    lines += ["", detail, "", "🔒 Envio bloqueado. Quando a leitura terminar, toque em 🔓 Liberar no fixado."]
    return "\n".join(lines)


async def refresh_notice(forum, owner, key, topic, version):
    await forum.check(owner, key)
    row = binding(forum, owner, key, topic, version)
    if row.get("audit", {}).get("done"):
        text = f"📖 Histórico verificado · {command_ref('history')}\n🔒 Toque em 🔓 Liberar ou use {command_ref('watch')}."
        label, action = "🔓 Liberar", "recover:"
    elif "audit" in row:
        audit = row["audit"]
        count, total = audit.get("count", 0), audit.get("total")
        progress = f" · {count}/{total}" if total else ""
        text = f"📚 Verificação pendente{progress}\n🔒 Envio bloqueado · consulte /status"
        label, action = "🔄 Progresso", "progress:"
    else:
        text, label, action = NOTICE, "🔄 Recuperar", "recover:"
    markup = quick_keys([[(label, action + version)]], "topic")
    try:
        await forum.bot.edit_message_text(chat_id=forum.chat, message_id=row["pin"],
                                          text=text, reply_markup=markup, **styled(text))
    except BadRequest as exc:
        if "not modified" not in str(exc).lower():
            raise


async def pin(forum, owner, key, topic, version):
    await forum.check(owner, key)
    row = binding(forum, owner, key, topic, version)
    mid = row["pin"]
    if not mid:
        markup = quick_keys([[("🔄 Recuperar", "recover:" + version)]], "topic")
        msg = await forum.bot.send_message(chat_id=forum.chat, message_thread_id=topic, text=NOTICE,
                    protect_content=forum.protect(owner), disable_notification=True, reply_markup=markup, **styled(NOTICE))
        if msg.chat_id != forum.chat or msg.message_thread_id != topic:
            raise DesktopError(instructions(STALE))
        mid = msg.message_id
        row = binding(forum, owner, key, topic, version)
        group = forum.group
        forum.save(owner, dict(group, topics={**group["topics"], str(topic):dict(row, pin=mid)}))
    await forum.check(owner, key)
    binding(forum, owner, key, topic, version)
    try:
        await forum.bot.pin_chat_message(chat_id=forum.chat, message_id=mid, disable_notification=True)
    except BadRequest as exc:
        if "message to pin not found" not in str(exc).lower():
            raise
        row = binding(forum, owner, key, topic, version)
        group = forum.group
        forum.save(owner, dict(group, topics={**group["topics"], str(topic):dict(row, pin=None)}))
        raise DesktopError(f"Use {command_ref('refresh')} no tópico para recriar o fixado.") from None


async def chain(rpc, tid, mode):
    # Comparar a sequência inteira, sem reter textos ou confiar só no turno mais novo.
    cursor, seen, turns = None, set(), {}
    while True:
        params = dict(threadId=tid, sortDirection="desc", limit=4 if mode == "full" else 50, itemsView=mode)
        if cursor:
            params["cursor"] = cursor
        page = await rpc.call("thread/turns/list", params)
        if not page.get("data") or "nextCursor" not in page:
            raise DesktopError(FAILED)
        for item in page["data"]:
            uid = item.get("id")
            if (not uid or uid in turns or item.get("itemsView") != mode
                    or mode == "full" and not isinstance(item.get("items"), list)):
                raise DesktopError(FAILED)
            turns[uid] = item.get("status")
        cursor = page["nextCursor"]
        if cursor is None:
            return list(turns.items())
        if not cursor or cursor in seen:
            raise DesktopError(FAILED)
        seen.add(cursor)


async def verify(service, owner, scope, saved, marker):
    tid = saved["thread_id"]
    async with service._connection(owner) as (rpc, account):
        thread, first, anchor = await head(service, rpc, account, tid)
        if snapshot(service, owner, scope, first) != saved or marker["fork"] != anchor["fork"]:
            raise DesktopError(instructions(STALE))
        stamp = history_stamp(thread)
        ids = await chain(rpc, tid, "notLoaded")
        if (ids[0][0] != first.turn_id or not any(digest(uid) == marker["turn"] for uid, _ in ids)
                or ids != await chain(rpc, tid, "full")):
            raise DesktopError(FAILED)
        end, last, _ = await head(service, rpc, account, tid)
        if last != first or history_stamp(end) != stamp:
            raise DesktopError(instructions(STALE))
    view, name, _, _ = await service.history(owner, tid, structured=True, previous=first)
    if (snapshot(service, owner, scope, view) != saved or replace(view, method=None) != first
            or view.availability != "available" or view.method != "turn/start"):
        raise DesktopError("Confira a disponibilidade da conversa no PC.")
    return view, name


def indexed_name(tid, expected):
    import json
    from pathlib import Path
    from bot.forum import title_hash
    index = Path.home() / ".codex" / "session_index.jsonl"
    try:
        if not expected or index.resolve(strict=True) != index or index.stat().st_nlink != 1:
            return None
        with index.open("rb") as stream:
            stream.seek(max(0, index.stat().st_size - 4 * 1024 * 1024))
            for line in reversed(stream.read(4 * 1024 * 1024).splitlines()):
                if tid.encode() not in line:
                    continue
                item = json.loads(line)
                if item["id"] == tid:
                    name = title_forum(item["thread_name"])
                    return name if title_hash(name) == expected else None
    except (DesktopError, OSError, ValueError, KeyError, TypeError, AttributeError):
        pass
    return None


def source_notice(forum, error):
    # Exibir somente nomes já vinculados neste grupo.
    for number, item in forum.group["topics"].items():
        if item["saved"]["thread_id"] == error.tid:
            name = forum.topic_name(int(number))
            if not name or name.startswith("Conversa · "):
                name = indexed_name(error.tid, item.get("title_hash"))
            if name:
                return f"🔒 Histórico vinculado ocupado\n🔗 {name}\n\nAguarde a liberação da origem no PC."
    return "🔒 Histórico vinculado ocupado\n\nO PC mantém a origem aberta. Aguarde a liberação."


def check_sources(thread, tid, project):
    from pathlib import Path
    from contextlib import ExitStack
    from core.history_sources import expose
    from core.conversation_rpc import original_file
    root = Path.home() / ".codex"
    if thread.get("id") != tid or not project.samefile(thread["cwd"]):
        raise DesktopError(FAILED)
    with ExitStack() as stack:
        expose(stack, None, root, original_file(thread, root, reading=True), tid, project)


async def recover(forum, owner, key, topic, version, *, restoration=None, watch=None):
    await forum.check(owner, key)
    row = binding(forum, owner, key, topic, version)
    saved = row["saved"]
    if forum.desktop.running or forum.desktop.outbox.pending(row["saved"]["thread_id"]):
        raise DesktopError("Aguarde o envio atual.")
    try:
        async with asyncio.timeout(90):
            service = await isolated(forum, owner, dict(saved, thread_id=None, tree=None))
            if row.get("audit", {}).get("done"):
                from bot.history_audit import inspect_page, Changed, WaitingAccount
                try:
                    latest, revision_seen = await inspect_page(
                        forum, owner, row, display=True, activation=True, restoration=restoration)
                except WaitingAccount:
                    return f"👤 Selecione {service.route.title} no Codex Desktop e tente novamente. Nada enviado."
                except Changed:
                    if watch:
                        from bot.release_watch import require_current
                        require_current(forum, owner, watch)
                    from bot.history_audit import restart
                    detail = await restart(forum, owner, key, topic, row)
                    if watch or restoration:
                        return detail
                    latest_row = binding(forum, owner, key, topic, version)
                    if latest_row != dict(row, audit={}):
                        raise DesktopError(instructions(STALE))
                    return await follow(forum, owner, key, topic, latest_row, detail)
                service.native_topic = dict(tid=saved["thread_id"], fork=row["recovery"]["fork"])
                if row.get("desktop_mode"):
                    service.configure_topic(dict(row, native_topic=service.native_topic))
                    # A auditoria isolada confirma os arquivos. O executor local
                    # precisa confirmar a mesma revisão com seu login próprio.
                    revision_seen = (service.desktop_mode["session"], revision_seen[1])
                view, name, _, _ = await service.history(owner, saved["thread_id"], structured=True)
                if view.availability == "busy":
                    return ("🔒 Em uso no PC. Aguarde o fim da tarefa e libere esta conversa no PC. "
                            f"Depois toque em Liberar envio. O histórico está em {command_ref('history')}.")
                if (view.turn_id != latest or view.native_revision != revision_seen
                        or view.availability != "available" or view.method != "turn/start"):
                    return f"🔒 A origem ou a disponibilidade mudou. Confira {command_ref('history')} e tente novamente."
            else:
                if row.get("desktop_mode"):
                    return "🔒 Aguarde a verificação completa do histórico em /status."
                view, name = await verify(service, owner, forum.scope, saved, row["recovery"])
    except SourceBusy as exc:
        detail = source_notice(forum, exc)
        if watch or restoration or not row.get("audit", {}).get("done"):
            return detail
        return await follow(forum, owner, key, topic, row, detail)
    except SourceError as exc:
        return "🔒 " + str(exc)
    except MissingHistory:
        return f"🔒 O Codex não encontrou uma origem do histórico. O envio continua bloqueado.\n\nAguarde a sincronização e use {command_ref('refresh')}."
    except TimeoutError:
        return f"⏳ A verificação demorou demais. Use {command_ref('watch')} para tentar em segundo plano."
    except (DesktopError, OSError, ValueError, KeyError, TypeError):
        return FAILED
    group = await forum.check(owner, key)
    if (binding(forum, owner, key, topic, version) != row or service.running or service.outbox.pending(saved["thread_id"])
            or snapshot(service, owner, forum.scope, view) != saved):
        raise DesktopError(instructions(STALE))
    if watch:
        # O pedido pode ter sido cancelado enquanto o Codex conferia o histórico.
        from bot.release_watch import require_current
        require_current(forum, owner, watch)
        if await asyncio.to_thread(writer_in_use, saved["thread_id"]):
            return FAILED
        group = await forum.check(owner, key)
        require_current(forum, owner, watch)
        if (binding(forum, owner, key, topic, version) != row or service.running or service.outbox.pending(saved["thread_id"])
                or snapshot(service, owner, forum.scope, view) != saved or group.get("audit_pause")):
            raise DesktopError(instructions(STALE))
    current = dict(row, version=watch["nonce"] if watch else secrets.token_hex(12))
    if row.get("audit", {}).get("done"):
        current["native_topic"] = service.native_topic
    del current["recovery"]
    current.pop("audit", None)
    forum.save(owner, dict(group, topics={**group["topics"], str(topic):current}))
    session = forum.session(owner, forum.group, topic)
    session.use(service.route, service.session, view, name)
    try:
        await session.pin(force=True)
    except Exception:
        return f"Histórico confirmado. Use {command_ref('refresh')} para atualizar o fixado."
    return "✅ Histórico original confirmado. Confira o fixado antes de enviar."


async def follow(forum, owner, key, topic, row, detail):
    from bot.release_watch import automatic
    group = await forum.check(owner, key)
    if binding(forum, owner, key, topic, row["version"]) != row:
        raise DesktopError(instructions(STALE))
    notice = automatic(forum.desktop, owner, row["saved"], group=group, topic=topic)
    return detail if notice.startswith("🔔") else detail + "\n\n" + notice


async def diagnosis(forum, owner, row):
    return (await probe(forum, owner, row))[0]


async def probe(forum, owner, row):
    from bot.selection import account_proof
    from core.conversation_routes import verify_identity
    from core.desktop_rpc import connect

    saved = row["saved"]
    routes = [r for r in forum.desktop.routes(owner) if r.granted
              and account_proof(forum.desktop, owner, forum.scope, r) == saved["account"]]
    if len(routes) != 1:
        return f"🔒 Confira a autorização da conta no privado em {command_ref('accounts')}.", "blocked"
    route = routes[0]
    count = f"{row['audit']['count']:,}".replace(",", ".")
    header = f"📖 {count} turnos na última verificação · somente leitura\n👤 {route.title}\n\n"
    try:
        local = forum.desktop.isolated_topics
        if local:
            service = await isolated(forum, owner, dict(saved, thread_id=None, tree=None))
            service.native_topic = dict(tid=saved["thread_id"], fork=row["recovery"]["fork"])
            connection = service._channel(route)
        else:
            connection = connect()
        async with connection as proxy:
            await verify_identity(proxy, forum.gate, owner, route)
            state = None
            thread = {}
            try:
                tid = saved["thread_id"]
                thread = (await proxy.call("thread/read", {"threadId": tid, "includeTurns": False}))["thread"]
                if thread.get("id") == tid:
                    state = thread.get("status", {}).get("type")
            except (DesktopError, KeyError, AttributeError, TypeError):
                pass
            await verify_identity(proxy, forum.gate, owner, route)
    except (DesktopError, OSError, TimeoutError):
        if local:
            return header + "🔒 Não foi possível confirmar o perfil vinculado ao tópico.", "blocked"
        return header + "🔒 O servidor local não confirmou essa conta. Confira o espaço ativo no Desktop.", "blocked"
    if forum.desktop.running or forum.desktop.outbox.pending(row["saved"]["thread_id"]):
        return header + "⏳ Aguarde o envio atual do bot.", "blocked"
    try:
        locked = await asyncio.to_thread(writer_in_use, saved["thread_id"])
    except DesktopError:
        return header + "🔒 Não foi possível verificar a trava do Windows. Tente /status novamente.", "blocked"
    if state == "active":
        return header + "⏳ Tarefa ativa no servidor local. Aguarde o término e use /status.", "active"
    if locked:
        activity = ("Servidor local ocioso." if state == "idle" else
                    "O servidor local não confirmou a atividade da janela do PC.")
        if local:
            activity = "O perfil isolado não consegue confirmar se a tarefa do PC terminou."
        from core.lock_diagnostics import diagnosis
        return header + activity + "\n\n" + await diagnosis(saved["thread_id"]) + "\n\n" + instructions(LOCKED_PC), "locked"
    if local:
        try:
            await asyncio.to_thread(check_sources, thread, tid, forum.desktop.project)
        except SourceBusy as exc:
            return header + source_notice(forum, exc), "source"
        except (DesktopError, OSError, ValueError, TypeError, KeyError, AttributeError):
            return header + "🔒 Não foi possível verificar as origens. Consulte /status novamente.", "blocked"
    return header + "🔎 Sem trava detectada. Toque em Liberar envio para validar a retomada.", "free"


LOCKED_PC = ("🔒 O PC mantém a trava de escrita. Isso pode acontecer mesmo com a conversa ociosa.\n\n"
             "Aguarde o término da tarefa. Use /acompanhar para receber um aviso sem repetir o pedido.")


async def attempt(forum, owner, key, topic, version, row):
    args = forum, owner, key, topic, version
    if forum.desktop.running or forum.desktop.outbox.pending(row["saved"]["thread_id"]):
        return "⏳ Aguarde o envio atual do bot.", False
    try:
        if await asyncio.to_thread(writer_in_use, row["saved"]["thread_id"]):
            detail, state = await probe(forum, owner, row)
            if state == "active":
                return await follow(forum, owner, key, topic, row, detail), False
            if state != "free":
                return detail, state == "locked"
        if binding(*args) != row:
            raise DesktopError(instructions(STALE))
        result = await recover(*args)
    except DesktopError:
        return "🔒 Não foi possível validar a trava ou o vínculo. Confira /status.", False
    if result == FAILED:
        detail, state = await probe(forum, owner, row)
        if state in ("source", "active"):
            return await follow(forum, owner, key, topic, row, detail), False
        if state == "free":
            return ("🔒 A conta foi confirmada, mas a retomada do histórico falhou. "
                    f"Use {command_ref('watch')} para repetir a verificação em segundo plano."), False
        return detail, state == "locked"
    return result, False


async def watch(forum, owner, key, topic, version, row, token):
    from bot.conversation_release import POLL_SECONDS, WATCH_SECONDS
    args = forum, owner, key, topic, version
    try:
        for _ in range(int(WATCH_SECONDS // POLL_SECONDS)):
            await asyncio.sleep(POLL_SECONDS)
            if forum.release_watches.get(topic) is not token or binding(*args) != row:
                return
            try:
                locked = await asyncio.to_thread(writer_in_use, row["saved"]["thread_id"])
            except DesktopError:
                text = "🔒 O Windows não confirmou a trava. Acompanhamento encerrado. Confira /status."
                break
            if not locked:
                await forum.check(owner, key)
                if forum.release_watches.get(topic) is not token or binding(*args) != row:
                    return
                text, _ = await attempt(*args, row)
                break
        else:
            if forum.release_watches.get(topic) is not token or binding(*args) != row:
                return
            from bot.release_watch import blocked
            text = await blocked(forum, owner, forum.group, topic, row,
                                 cancelled=lambda: forum.release_watches.get(topic) is not token)
        if forum.release_watches.get(topic) is token:
            await report(forum, owner, key, topic, row, text)
    finally:
        if forum.release_watches.get(topic) is token:
            forum.release_watches.pop(topic)
            forum.recovery_due.pop(topic, None)


async def handle(forum, owner, group, topic, query, message, command, context):
    started = time.monotonic()
    row = group["topics"][str(topic)]
    args = forum, owner, group["key"], topic, row["version"]
    verified = row.get("audit", {}).get("done")
    panel = forum.recovery_panels.get((topic, message.message_id))
    valid = bool(verified and query and panel == (group["key"], row["version"], row["audit"].get("stamp")))
    pinned = message.message_id == row["pin"]
    if query and (query.data or "").startswith(("topic:recover:", "topic:progress:", "topic:diagnose:", "topic:read:")):
        # Um botão de outro painel pode consultar o estado, nunca autorizar uma retomada.
        progress = query.data == "topic:progress:" + row["version"]
        stale = not (pinned or valid) or not query.data.endswith(":" + row["version"])
        if progress or stale or (not verified and "audit" in row):
            await query.answer("Atualizando a situação…" if progress or not stale else
                               "Esse painel mudou. Veja a situação atual no tópico.")
            if verified:
                count = f"{row['audit']['count']:,}".replace(",", ".")
                text = (f"📖 {count} turnos na última verificação · somente leitura\n\n"
                        "🔒 Confira o diagnóstico antes de liberar o envio.")
            else:
                text = progress_text(forum, owner, group, row)
            return await report(forum, owner, group["key"], topic, row, text)
    if not verified and not query and (command in ("/status", "/history", "/refresh") or "audit" in row):
        if command == "/refresh" or not row["pin"]:
            await pin(*args)
            await refresh_notice(*args)
        text = progress_text(forum, owner, group, row)
        if not command.startswith("/"):
            text += "\n\nNada foi enviado ao Codex. Reenvie a mensagem após a liberação."
        return await report(forum, owner, group["key"], topic, row, text)
    if valid and query.data == "topic:read:" + row["version"]:
        await query.answer("Conferindo o histórico…")
        from bot.history_audit import show
        return await show(forum, owner, group["key"], topic, row, None, message)
    if verified and ((not query and command == "/history") or
                     (query and (query.data or "").startswith("topic:archiveview:"))):
        from bot.history_audit import show
        return await show(forum, owner, group["key"], topic, row, query, message)
    if verified and not query and command == "/refresh":
        await pin(*args)
        await refresh_notice(*args)
        command = "/status"
    occupied = False
    if verified and not query and not command.startswith("/") and (message.text or "").strip():
        try:
            occupied = await asyncio.to_thread(writer_in_use, row["saved"]["thread_id"])
        except (DesktopError, OSError):
            return await report(forum, owner, group["key"], topic, row,
                                "📖 Histórico verificado · somente leitura\n\n"
                                "🔒 Trava não confirmada. Nada enviado. Consulte o diagnóstico antes de repetir.")
    if verified and ((not query and command == "/status") or
                     (valid and query.data == "topic:diagnose:" + row["version"])):
        if query:
            await query.answer("Verificando disponibilidade…")
        text = await diagnosis(forum, owner, row)
    elif query:
        if query.data != "topic:recover:" + row["version"] or (message.message_id != row["pin"] and not valid):
            return await query.answer(f"Botão expirado. Use {command_ref('refresh')}.")
        if topic in forum.release_watches:
            return await query.answer("Já estou acompanhando a liberação desta conversa.")
        now = time.monotonic()
        if now < forum.recovery_due.get(topic, 0):
            seconds = int(forum.recovery_due[topic] - now) + 1
            return await query.answer(f"Aguarde {seconds} s para tentar novamente. Consulte /status.")
        forum.recovery_due[topic] = now + 60
        await query.answer("Conferindo o histórico original…")
        if verified:
            text, locked = await attempt(*args, row)
            if locked:
                from bot.release_watch import matches
                item = preferences(forum.gate, owner, forum.scope).get("release_watches", {}).get(f"{forum.chat}:{topic}")
                if item and matches(group, item):
                    return await report(forum, owner, group["key"], topic, row, text)
                from bot.conversation_accounts import track
                token = forum.release_watches[topic] = object()
                track(context, watch(*args, row, token))
                text += "\n\n⏳ Vou acompanhar por 2 minutos e revalidar o histórico se a trava cair. Nada será enviado ao Codex."
        else:
            text = await recover(*args)
    elif occupied:
        from bot.release_watch import blocked, hold_for_recovery
        from core.desktop import check_visible
        check_visible(message.text)
        text = "📖 Histórico verificado · somente leitura\n\n" + await blocked(forum, owner, group, topic, row)
        if hold_for_recovery(forum, owner, topic, row, message, started):
            text += "\n\n📝 Rascunho em memória por até 10 min. Nada enviado."
        else:
            text += "\n\nNada enviado. Reenvie após a liberação."
    else:
        if not row["pin"]:
            await pin(*args)
            if verified:
                await refresh_notice(*args)
        text = ("📖 Histórico verificado · somente leitura\n\n🔒 Toque em Liberar envio abaixo ou no fixado."
                if verified else NOTICE) + "\n\nNada foi enviado ao Codex. Reenvie a mensagem após a liberação."
    await report(forum, owner, group["key"], topic, row, text)


async def report(forum, owner, key, topic, row, text):
    verified = row.get("audit", {}).get("done")
    current = await forum.check(owner, key)
    if current["topics"].get(str(topic), {}).get("saved") != row["saved"]:
        raise DesktopError(instructions(STALE))
    markup = None
    from bot.release_watch import matches
    item = preferences(forum.gate, owner, forum.scope).get("release_watches", {}).get(f"{forum.chat}:{topic}")
    watching = item and matches(current, item)
    if verified and current["topics"][str(topic)] == row:
        version = row["version"]
        rows = [[("📖 Abrir histórico", "read:" + version)],
                [("🔓 Liberar envio", "recover:" + version)],
                [("🔍 Ver diagnóstico", "diagnose:" + version)]]
        if watching:
            text += f"\n\n🔔 Acompanhamento ativo · {command_ref('unwatch')}"
            markup = quick_keys(rows, "topic")
        elif topic in forum.release_watches:
            from bot.topic_release import assist_keys
            markup = assist_keys(version, rows)
        else:
            markup = quick_keys(rows, "topic")
    live = current["topics"][str(topic)]
    if live.get("recovery") and not live.get("audit", {}).get("done"):
        if watching:
            text = text.replace("Quando a leitura terminar, toque em 🔓 Liberar no fixado.",
                                f"🔔 Acompanhamento ativo · {command_ref('unwatch')}")
        markup = quick_keys([[("🔄 Atualizar progresso", "progress:" + live["version"])]], "topic")
    options = dict(chat_id=forum.chat, message_thread_id=topic, reply_markup=markup)
    msg = await send_rich(forum.bot, content(text), protect_content=forum.protect(owner), **options)
    if msg is None:
        checked = await forum.check(owner, key)
        if checked["topics"].get(str(topic)) != current["topics"][str(topic)]:
            raise DesktopError(instructions(STALE))
        msg = await forum.bot.send_message(text=text, protect_content=forum.protect(owner), **options, **styled(text))
    if markup and live.get("audit", {}).get("done") and msg.chat_id == forum.chat and msg.message_thread_id == topic:
        forum.recovery_panels[topic, msg.message_id] = (key, live["version"], live["audit"].get("stamp"))
        while len(forum.recovery_panels) > 64:
            del forum.recovery_panels[next(iter(forum.recovery_panels))]
