"""Seleção de tópicos no privado. Toda confirmação é descartável."""
import asyncio
import time

from core.command_names import command_ref, instructions
from bot.desktop_panels import panel, PAGE_TTL
from bot.forum import TOPICS, STALE, title_forum
from bot.selection import snapshot
from bot.topic_sync import MODES, BATCH, configure, preview, apply_batch
from core.desktop_rpc import DesktopError


async def unlinked(service, owner, group):
    from bot.topic_import import linked
    bound = linked(group)
    rows, cursors, cursor = {}, set(), None
    while True:
        page, cursor = await service.topic_candidates(owner, cursor=cursor)
        for tid, title, created in page:
            if tid not in bound:
                rows[tid] = (tid, title, created)
        if not cursor:
            return list(rows.values())
        if cursor in cursors:
            raise DesktopError("Paginação inválida. Atualize a lista.")
        cursors.add(cursor)


def reason(group, service, tid, title, created):
    from bot.topic_import import conflict, excluded
    from bot.forum import title_hash
    from bot.topic_sync import occupied
    job = group.get("job") or {}
    if tid in group.get("uncertain", []):
        return "⚠️ Criação incerta · confira o grupo antes de repetir"
    if tid in excluded(group) or conflict(group, title_hash(title)):
        return "🔗 Tópico existente · confira o vínculo no grupo"
    if tid in job.get("queue", {}):
        return "📥 Importação pausada" if job.get("paused") else "📥 Na fila de importação"
    if tid in job.get("pending", {}):
        return "📚 Histórico pendente · gerencie a importação"
    if service.outbox.pending(tid):
        return "🧾 Envio pendente · confira /status"
    busy = occupied(tid)
    if busy:
        return "🔒 Em uso no PC · criação com envio bloqueado"
    if busy is None:
        return "⚪ Trava não confirmada · revisar seleção"
    if any(p["saved"]["thread_id"] == tid and p["until"] > time.time()
           for p in group.get("suggestions", {}).values()):
        return "💬 Sugestão aguardando confirmação"
    if tid in group.get("seen", []):
        return "👁 Já analisada · sem vínculo atual"
    if group.get("sync") == "manual":
        return "✋ Sincronização manual"
    if created and created <= group.get("since", 0):
        return "🕓 Anterior à sincronização"
    return "🔎 Sem vínculo · histórico será conferido na revisão"


async def picker(forum, update, context, action, key, *args):
    owner = update.effective_user.id
    group = forum.binding(owner, key)
    service = forum.desktop
    plain = group.get("plain")
    target = f"📁 {service.project.name}\n🗂 {forum.group_name}"
    if action == "topics_pick_mode":
        return await panel(update, context, f"⚙️ Sincronização\n{target}\n\n"
                           "Codex → Telegram · escolha um modo abaixo.\n"
                           "Telegram → Codex · use o botão de novos tópicos.\n\n"
                           "Assistida · pergunta no privado.\nAutomática · cria sem perguntar.\nManual · só a pedido.",
                           [(v, ("topics_pick_config", key, k)) for k, v in MODES.items()] +
                           [("📲 Novos tópicos → Codex", ("topics_setup_reverse", key)), TOPICS])
    if action == "topics_pick_config" and args[0] == "manual":
        configure(forum, owner, key, "manual", None)
        return await panel(update, context, "✅ Sincronização manual\n" + target, [TOPICS])
    if group.get("sync_account"):
        from bot.topic_sync import isolated
        service = await isolated(forum, owner, group["sync_account"])
    if not service.route:
        raise DesktopError(f"Escolha uma conta autorizada em {command_ref('accounts')}.")
    proof = snapshot(service, owner, forum.scope, None)
    target += "\n👤 " + service.route.title
    if action == "topics_pick_config":
        mode, = args
        return await panel(update, context, f"⚙️ {MODES[mode]}\n{target}\n\n"
                           "Vale para novas conversas a partir de agora. Sugestões anteriores serão encerradas."
                           + ("\nO bot publicará títulos e limites sem perguntar." if mode == "auto" else ""),
                           [("Confirmar", ("topics_pick_set", key, proof, mode)), TOPICS])
    if action == "topics_pick_search":
        context.user_data["topic_search"] = key, proof, time.monotonic() + PAGE_TTL
        heading = "🔎 Buscar conversa" if plain else "➕ Criar tópicos"
        hint = "Escolha uma conversa." if plain else "Marque até cinco conversas. Cada uma terá seu próprio tópico."
        return await panel(update, context, f"{heading}\n\n{target}\n\nDigite parte do título ou toque em Listar recentes.\n\n{hint}",
                           [("🕓 Listar recentes", ("topics_pick_query", key, proof, "")), TOPICS])
    if action == "topics_pick_missing" and not plain:
        await forum.check(owner, key)
        args = (proof, None, await unlinked(service, owner, group), None, (), 0)
    if args[0] != proof:
        raise DesktopError(instructions(STALE))
    if action == "topics_pick_set":
        configure(forum, owner, key, args[1], service)
        return await panel(update, context, "✅ " + MODES[args[1]] + "\n" + target, [TOPICS])
    if action == "topics_pick_apply":
        result = await apply_batch(forum, owner, service, key, args[1])
        return await panel(update, context, target + "\n\n" + result, [TOPICS])
    if action == "topics_pick_query":
        query, = args[1:]
        if len(query) > 120:
            raise DesktopError("Pesquise com até 120 caracteres.")
        rows, cursor = await service.topic_candidates(owner, query)
        chosen, offset = (), 0
    else:
        query, rows, cursor, chosen, offset = args[1:6]
        if action == "topics_pick_review":
            batch = await preview(forum, owner, service, chosen)
            titles = "\n".join(f"• {name} · {saved['thread_id'][-8:]}" for saved, name, _ in batch)
            if any(getattr(ctx, "reservation", None) for _, _, ctx in batch):
                titles += "\n\n🔒 Conversas ocupadas terão o envio bloqueado até validar o histórico original."
            verb = "Confirmar vínculo" if plain else "Criar tópico" if len(batch) == 1 else f"Criar {len(batch)} tópicos"
            return await panel(update, context, f"🔗 {verb}?\n\n{target}\n\n{titles}\n\n"
                               "O título e os limites ficarão visíveis no grupo. Cada envio confirmado "
                               "poderá compartilhar o histórico original com esta conta.",
                               [(verb, ("topics_pick_apply", key, proof, batch)), TOPICS])
        if action == "topics_pick_toggle":
            tid = args[6]
            chosen = tuple(i for i in chosen if i != tid) if tid in chosen else (*chosen, tid)
        if offset + 8 > len(rows) and cursor:
            extra, cursor = await service.topic_candidates(owner, query, cursor)
            known = {tid for tid, _, _ in rows}
            rows = rows + [row for row in extra if row[0] not in known]
            if offset >= len(rows):
                offset = max(0, offset-8)
    linked = {r["saved"]["thread_id"] for r in group["topics"].values()}
    limit = 1 if group.get("plain") else BATCH
    def button(op, pos, *extra):
        return ("topics_pick_" + op, key, proof, query, rows, cursor, chosen, pos, *extra)
    buttons = []
    details = []
    for tid, title, created in rows[offset:offset+8]:
        if query is None and tid not in linked:
            status = await asyncio.to_thread(reason, group, service, tid, title, created)
            details.append(f"💬 {title_forum(title)[:54]} · {tid[-8:]}\n{status}")
            if status.startswith(("⚠️", "🔗", "📥", "📚", "🧾")):
                continue
        if tid in linked:
            mark, cmd = "🔗", button("page", offset)
        elif len(chosen) >= limit and tid not in chosen:
            continue
        else:
            mark, cmd = ("✅" if tid in chosen else "▫️"), button("toggle", offset, tid)
        buttons.append((f"{mark} {title_forum(title)[:42]} · {tid[-8:]}", cmd))
    if offset:
        buttons.append(("⬅️ Anteriores", button("page", offset-8)))
    if offset+8 < len(rows) or cursor:
        buttons.append(("➡️ Próximas", button("page", offset+8)))
    if chosen:
        buttons.insert(0, (f"Revisar seleção ({len(chosen)})", button("review", offset)))
    buttons += [("🔎 Nova pesquisa", ("topics_pick_search", key)), TOPICS]
    if query is None:
        buttons += [("🔄 Atualizar lista", ("topics_pick_missing", key))]
        body = "\n\n".join(details) or "Nenhuma conversa sem vínculo nesta página."
        return await panel(update, context, f"🔍 Conversas não vinculadas · {len(rows)}\n\n{target}\n\n{body}", buttons)
    await panel(update, context, f"🔎 Escolha as conversas\n\n{target}\n\n" + (
        f"Selecionadas · {len(chosen)}/{limit}\n\n▫️ Toque para marcar\n🔗 Já vinculada" if rows else "Nenhuma conversa encontrada."), buttons)
