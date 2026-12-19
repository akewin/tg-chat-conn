"""Relatórios no privado. A resposta é uma nova mensagem para preservar o histórico."""
import asyncio
from datetime import datetime

from core.command_names import command_ref
from bot.desktop_ui import HOME, PRIVACY
from core.conversation_routes import project_key
from core.desktop_rpc import DesktopError
from core.telegram_settings import copy_allowed
from core.token_history import accounts, anonymous_stats, match_stats
from core.usage_charts import MODES, report
from core.usage_profiles import list_accounts, scope_for, verify_scope


async def charts(update, context, panel, action="open", scope=None, mode=0, tag="all", days=14, page=0):
    service = context.bot_data["desktop"]
    gate = service.gate
    owner = update.effective_user.id
    if update.effective_chat.type != "private" or update.effective_chat.id != owner:
        return
    scope = scope or scope_for(gate, owner)
    verify_scope(gate, owner, scope)
    key = project_key(service.project)
    include = anonymous_stats(gate, owner, scope, key)
    match = match_stats(gate, owner, scope, key)
    if action in ("match", "confirm_match"):
        if not include or tag != key or mode != match:
            raise DesktopError(f"A cobertura mudou. Abra {command_ref('consumption')} novamente.")
        if action == "match":
            return await panel(update, context,
                "📊 Atribuição sem títulos · " + service.project.name +
                ("\n\nParar o cruzamento e descartar o índice ampliado?" if match else
                 "\n\nCruzar os últimos 14 dias e os próximos turnos sem criador autorizado com recibos, horários e cotas? "
                 "Os gráficos privados no Windows e Telegram poderão indicar a conta e os tokens por turno. "
                 "Os textos e títulos permanecem ocultos. Isso não autoriza conversas."),
                [("Desativar atribuição" if match else "Ativar atribuição",
                  ("chart", "confirm_match", scope, match, key)), ("Cancelar", ("charts",))])
        match_stats(gate, owner, scope, key, not match)
        return await panel(update, context, "Preferência salva. O índice será atualizado em etapas.",
                           [("📊 Gerar gráfico", ("charts",)), HOME])
    if action in ("coverage", "confirm_coverage"):
        if tag != key or mode != include:
            raise DesktopError(f"O projeto ou a cobertura mudou. Abra {command_ref('consumption')}.")
        if action == "coverage":
            return await panel(update, context,
                "📊 Cobertura do projeto · " + service.project.name +
                ("\n\nExcluir dos gráficos os totais anônimos e descartar o índice ampliado? " if include else
                 "\n\nIncluir totais locais de sessões sem criador autorizado nos gráficos privados do Windows e do Telegram? ") +
                ("A exclusão também desativa a atribuição sem títulos." if include else
                 "Apenas contagens por horário, modelo e esforço. Sem títulos, vínculo a contas ou permissão de conversa."),
                [("Excluir totais anônimos" if include else "Incluir totais anônimos",
                  ("chart", "confirm_coverage", scope, include, key)), ("Cancelar", ("charts",))])
        anonymous_stats(gate, owner, scope, key, not include)
        return await panel(update, context, "Cobertura atualizada. A indexação é gradual.",
                           [("📊 Gerar gráfico", ("charts",)), HOME])
    roster = list_accounts(gate, owner, scope)
    labels = {"all": "Todas as contas", **accounts(gate, owner, scope), "unknown": "Sem atribuição"}
    context.user_data.pop("target", None)
    if tag not in labels:
        raise DesktopError(f"Conta alterada. Abra {command_ref('consumption')}.")
    if action == "filter":
        items = list(labels.items())
        buttons = [(name, ("chart", "open", scope, mode, code, days))
                   for code, name in items[page:page+8]]
        for label, pos in (("Anteriores", page-8), ("Próximas", page+8)):
            if 0 <= pos < len(items):
                buttons.append((label, ("chart", "filter", scope, mode, tag, days, pos)))
        return await panel(update, context, "👤 Consumo por conta\n\nEscolha o filtro.", buttons + [HOME])
    if mode == 3:
        days = 14
    if (7 <= mode <= 10 or mode in (12, 13)) and tag == "unknown":
        return await panel(update, context, "Escolha uma conta cadastrada para ver os saldos.",
                           [("👤 Escolher conta", ("chart", "filter", scope, mode, tag, days)), HOME])
    stamp = datetime.now().strftime("%Y-%m-%d_%H-%M")
    export = action == "export"
    if export and not copy_allowed(gate, owner):
        return await panel(update, context, "🔐 Ative a cópia em Permissões para exportar o PNG.", [PRIVACY, HOME])
    image = await asyncio.to_thread(report, service, owner, scope, mode, tag, days)
    verify_scope(gate, owner, scope)
    if (gate.paired_user_id() != owner or project_key(service.project) != key
            or list_accounts(gate, owner, scope) != roster or include != anonymous_stats(gate, owner, scope, key)
            or match != match_stats(gate, owner, scope, key)):
        raise DesktopError(f"Permissões alteradas. Abra {command_ref('consumption')} novamente.")
    protect = not copy_allowed(gate, owner)
    period = "90 dias" if mode == 12 else "semana atual e anterior" if mode == 3 else f"{days} dias"
    caption = f"📊 {MODES[mode]} · {labels[tag]} · {period}\n#consumo"
    if export:
        if protect:
            raise DesktopError("A cópia está desativada.")
        await context.bot.send_document(chat_id=owner, document=image, filename=f"consumo-{stamp}.png", caption=caption)
    else:
        await context.bot.send_photo(chat_id=owner, photo=image, caption=caption, protect_content=protect)
    buttons = [(("✓ " if i == mode else "") + title, ("chart", "open", scope, i, tag, days))
               for i, title in enumerate(MODES)]
    buttons.append(("👤 " + labels[tag], ("chart", "filter", scope, mode, tag, days)))
    if mode not in (3, 12):
        other = 7 if days == 14 else 14
        buttons.append((f"Ver {other} dias", ("chart", "open", scope, mode, tag, other)))
    buttons.append(("Cobertura · " + ("Inclui anônimas" if include else "Só autorizadas"),
                    ("chart", "coverage", scope, include, key)))
    if include:
        buttons.append(("Atribuição sem títulos · " + ("Ativa" if match else "Desativada"),
                        ("chart", "match", scope, match, key)))
    buttons.append(("📥 Exportar PNG", ("chart", "export", scope, mode, tag, days)))
    hint = ("Ative a cópia em Permissões para exportar." if protect else
            "O PNG pode ser salvo ou encaminhado. O ranking inclui títulos de chats.")
    await panel(update, context, "📊 Consumo · " + MODES[mode] + "\n\nCada gráfico fica no privado. "
                "Busque #consumo para rever os anteriores.\n" + hint, buttons + [HOME])
