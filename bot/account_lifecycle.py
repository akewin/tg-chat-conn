"""Ciclo de vida das sessões isoladas. Nunca altera o login do Desktop."""
from core.command_names import command_ref
from bot.desktop_ui import ACCOUNTS
from bot.selection import project_account_proof
from core.conversation_routes import choices
from core.desktop_rpc import DesktopError
from core.telegram_settings import forums, preferences, save_selection
from core.usage_profiles import read_catalog, registration_lock, verify_scope, write_catalog
from core.usage_rpc import retire_profile

PROMPTS = {
    "archive": ("📦 Arquivar", "Mantém o login isolado e o apelido. Suspende consultas e revoga o envio "
                "em todos os projetos. Ao restaurar, autorize os envios novamente no PC."),
    "restore": ("↩️ Restaurar", "Reativa as consultas de limites. O envio continua desautorizado."),
    "remove": ("🗑 Remover", "Remove o cadastro e tenta encerrar a sessão isolada. Para voltar, faça novo login. "
               "As conversas e a conta do Desktop permanecem intactas."),
}
STALE = "Cadastro alterado. Atualize a lista de contas."


def archived_routes(service, owner):
    return choices(service.gate, owner, service.project, archived=True)


def check_links(service, owner, route, groups):
    for group in groups:
        proof = project_account_proof(service, owner, route.scope, route, group["project"], enabled=True)
        if any(row["saved"]["account"] == proof for row in group["topics"].values()):
            raise DesktopError("Troque a conta dos tópicos vinculados ou desvincule-os primeiro.")
        if (group.get("sync_account") or {}).get("account") == proof:
            raise DesktopError(f"Troque ou remova a conta padrão de sincronização em {command_ref('topics')}.")


async def change(service, owner, route, archived, op, *, retire=retire_profile, forum=None):
    gate, scope = service.gate, route.scope
    if op not in PROMPTS or (op != "remove" and archived != (op == "restore")):
        raise DesktopError(STALE)
    if service._lock.locked():
        raise DesktopError("Aguarde a operação atual.")
    async with service._lock:
        with registration_lock():
            verify_scope(gate, owner, scope)
            if service.running or service.outbox.busy():
                raise DesktopError("Conclua o envio pendente em /status.")
            current = choices(gate, owner, service.project, archived=archived)
            if route not in current or current[current.index(route)].title != route.title:
                raise DesktopError(STALE)
            records = read_catalog(gate, owner, scope)
            item = records[route.tag]
            if any(k != route.tag and v["profile"] == route.profile_id for k, v in records.items()):
                raise DesktopError("Perfil compartilhado. Confira o cadastro no PC.")
            prefs = preferences(gate, owner, scope)
            if op != "restore":
                check_links(service, owner, route, forums(prefs).values())
                if forum and forum.scope == scope:
                    # Com retomada desativada, alguns vínculos existem só em memória.
                    check_links(service, owner, route, (f.group for f in (forum, *forum.children.values())
                                                        if f.scope == scope and f.group))
            projects = set(item.get("projects", []))
            if op == "remove" and projects:
                raise DesktopError("Revogue o envio em cada projeto ou arquive a conta antes de remover.")
            selected = (prefs.get("selection") or {}).get("account")
            if selected and any(project_account_proof(service, owner, scope, route, key, enabled=True) == selected
                                for key in projects | {route.project_key}):
                save_selection(gate, owner, scope, None)
            if op == "remove":
                del records[route.tag]
            else:
                item.pop("cycle_project", None)
                item["projects"] = []
                item["archived"] = op == "archive"
            write_catalog(gate, owner, scope, records)
            if service.route and service.route.tag == route.tag:
                service.route = service.session = None
            if op == "remove" and not await retire(route.profile_id):
                return "⚠️ Cadastro removido. O encerramento da sessão isolada não foi confirmado."
            return {"archive": "📦 Conta arquivada. Envios revogados em todos os projetos.",
                    "restore": "✅ Conta restaurada para limites. Autorize o envio no PC se desejar.",
                    "remove": "✅ Cadastro removido e sessão isolada encerrada."}[op]


async def manage_accounts(update, context, panel, step="list", archived=False, page=0, route=None, op=None):
    service = context.bot_data["desktop"]
    owner = update.effective_user.id
    rows = archived_routes(service, owner) if archived else service.routes(owner)
    back = ("⬅️ Voltar", ("lifecycle", "list", archived, page))
    if step == "list":
        buttons = []
        page = min(page, max(0, (len(rows)-1)//6))
        for row in rows[page*6:page*6+6]:
            buttons.append((row.title, ("lifecycle", "item", archived, page, row)))
        if page:
            buttons.append(("Anteriores", ("lifecycle", "list", archived, page-1)))
        if (page+1)*6 < len(rows):
            buttons.append(("Próximas", ("lifecycle", "list", archived, page+1)))
        buttons.append(("👤 Ativas" if archived else "📦 Arquivadas", ("lifecycle", "list", not archived)))
        title = "📦 Arquivadas" if archived else "👤 Contas ativas"
        return await panel(update, context, f"{title} · {len(rows)}\n\nEscolha uma conta para gerenciar.",
                           buttons + [ACCOUNTS])
    if route not in rows:
        raise DesktopError(STALE)
    title = f"👤 {route.title}\n{route.label}"
    if step == "item":
        buttons = [(PROMPTS[k][0], ("lifecycle", "preview", archived, page, route, k))
                   for k in ("restore" if archived else "archive", "remove")]
        return await panel(update, context, title, buttons + [back])
    if step == "preview":
        label, notice = PROMPTS[op]
        return await panel(update, context, f"{label}?\n\n{title}\n\n{notice}",
                           [("Confirmar", ("lifecycle", "apply", archived, page, route, op)), back])
    if step != "apply":
        raise DesktopError(STALE)
    active = service.route and service.route.tag == route.tag
    result = await change(service, owner, route, archived, op, forum=context.bot_data.get("forum"))
    if active:
        context.user_data.clear()
        pin = context.bot_data.get("active_pin")
        if pin:
            await pin.update(owner)
    context.bot_data.pop("read_panels", None)
    return await panel(update, context, title + "\n\n" + result, [back, ACCOUNTS])
