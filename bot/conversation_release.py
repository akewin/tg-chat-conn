"""Liberação acompanhada no painel privado do último turno."""

import asyncio
import time

from core.command_names import command_ref, instructions
from bot.conversation_accounts import track
from core.account_desktop import AccountDesktop
from core.conversation_release import (
    CHANGED, UNKNOWN, check_release, prepare_restore, restore_confirmed, still_locked,
)
from core.desktop_profiles import workspace_label
from core.desktop_rpc import DesktopError
from core.telegram_settings import names
from core.usage_profiles import scope_for

CONFIRM_SECONDS = 60
WATCH_SECONDS = 120
POLL_SECONDS = 3


def _back(view):
    return "read", view.thread_id, None, 0, view


def _label(service, check, owner):
    view = check.view
    name = " ".join(check.name.split())[:70]
    label = names(service.gate, owner).get(view.stamp[0], f"Conta {view.number}")
    return (f"\n💬 {name}\n📁 {service.project.name[:60]}\n"
            f"👤 {label} · {workspace_label(view.workspace_type)}")


def _assist_button(service, check):
    if not service.route:
        return "Escolher conta de envio", ("accounts",)
    return "Trava persistente · liberar no PC", ("assist_pc", check)


async def _result(update, context, panel, check, notice=""):
    service = context.bot_data["desktop"]
    owner = update.effective_user.id
    back = _back(check.view)
    if not check.locked:
        from bot.private_menu import pin_target
        target = pin_target(context, owner)
        if target and context.user_data.get("link") is check.view:
            # Revalide o último turno sem habilitar o envio ou substituir um rascunho.
            started = time.monotonic()
            try:
                current, name, _, _ = await service.history(owner, check.view.thread_id, previous=check.view)
            except DesktopError:
                return await panel(update, context, instructions(CHANGED), [("Atualizar conversa", back)])
            if context.user_data.get("link") is not check.view or pin_target(context, owner) != target:
                return
            context.user_data.update(link=current, active_name=name)
            await context.bot_data["active_pin"].update(owner, current, name, target=target, started=started)
            if context.user_data.get("link") is not current:
                return
            if current.availability != "available" or current.turn_id != check.view.turn_id:
                return await panel(update, context, instructions(CHANGED), [("Atualizar conversa", back)])
        return await panel(update, context,
                           f"🟢 Disponível\n{_label(service, check, owner)}\n\n"
                           "O ID, o último turno e o arquivo da conversa continuam iguais. "
                           "Abra a conversa para conferir a conta antes de digitar.",
                           [("Continuar conversa original", back), ("Conversas", ("list", None))])
    tip = ("Se a trava persistir, use a opção abaixo." if service.route
           else "Para a liberação assistida, escolha uma conta de envio.")
    await panel(update, context,
                f"🔒 Em uso no PC\n{_label(service, check, owner)}\n\n"
                "O Codex ainda mantém a conversa carregada. Confira no PC se há tarefas ou terminais "
                "em execução. Feche apenas a aba dessa conversa, se houver. "
                f"Trocar de conversa pode manter a trava. {tip}{notice}",
                [("Verificar novamente", ("check_pc", check)), _assist_button(service, check),
                 ("Voltar à conversa", back)])


async def _watch(update, context, check, panel, waiting):
    service = context.bot_data["desktop"]
    owner = update.effective_user.id

    def current():
        return (context.user_data.get("panel") is waiting
                and context.user_data.get("link") is check.view
                and service.gate.paired_user_id() == owner and scope_for(service.gate, owner) == check.scope)

    deadline = time.monotonic() + WATCH_SECONDS
    try:
        while current():
            remaining = deadline - time.monotonic()
            if remaining <= 0 or not await asyncio.to_thread(still_locked, check):
                break
            await asyncio.sleep(min(POLL_SECONDS, remaining))
        if not current():
            return
        result = await check_release(service, owner, check.view, check)
        notice = ""
        if result.locked and service.route and current():
            from bot.release_watch import automatic
            from bot.selection import snapshot
            from core.lock_diagnostics import diagnosis
            detail = await diagnosis(check.view.thread_id, check.view.status)
            if not current() or not service.route or check.view.stamp != (service.route.tag, service.session):
                return
            saved = snapshot(service, owner, check.scope, check.view)
            notice = "\n\n" + detail + "\n" + automatic(service, owner, saved)
    except Exception as exc:
        if current():
            reason = str(exc) if isinstance(exc, DesktopError) else UNKNOWN
            await panel(update, context, "Acompanhamento encerrado.\n" + reason,
                        [("Atualizar conversa", _back(check.view)), ("Conversas", ("list", None))])
        return
    if current():
        await _result(update, context, panel, result, notice)


async def handle_release(update, context, action, args, panel):
    service = context.bot_data["desktop"]
    owner = update.effective_user.id
    context.user_data.pop("target", None)
    previous = None if action == "free_pc" else args[0]
    if action == "restore_pc":
        previous = args[0].check
    view = previous.view if previous else args[0]
    if (not isinstance(service, AccountDesktop) or context.user_data.get("link") is not view
            or context.user_data.get("selected") != view.thread_id):
        raise DesktopError(instructions(CHANGED))

    def validate_timeout():
        if action == "confirm_pc" and time.monotonic() > args[1]:
            raise DesktopError("Confirmação expirada. Atualize a conversa para tentar de novo.")

    try:
        if action == "restore_pc":
            check = await restore_confirmed(service, owner, args[0])
            return await _result(update, context, panel, check)
        if action == "assist_pc":
            request = await prepare_restore(service, owner, previous)
            return await panel(update, context,
                               f"🔓 Liberação assistida\n{_label(service, previous, owner)}\n\n"
                               "1. No Desktop, confira o título e o projeto. Se houver outra conversa "
                               "com o mesmo nome, tarefa, terminal, fila ou vínculo, cancele.\n"
                               "2. Se estiver ociosa, use o menu ⋯ dessa conversa no Desktop e selecione Arquivar. "
                               "O Codex pode arquivar conversas filhas junto.\n"
                               "3. Em até 3 minutos, confirme abaixo para restaurar o mesmo ID e conferir o histórico. "
                               "A posição na barra lateral pode mudar.\n\n"
                               "Se sair deste painel, restaure pelo PC em Conversas arquivadas.",
                               [("Já arquivei · confirmar restauração", ("restore_pc", request)),
                                ("Cancelar", ("list", None))])
        validate_timeout()
        check = await check_release(service, owner, view, previous)
        validate_timeout()
    except DesktopError as exc:
        if action == "restore_pc":
            return await panel(update, context, str(exc) + f"\nSe continuar arquivada, restaure pelo PC antes de usar {command_ref('chats')}.",
                               [("Conversas", ("list", None))])
        from core.conversation_release import ACTIVE, LINKED
        if service.route and str(exc) in (instructions(ACTIVE), LINKED):
            from bot.release_watch import automatic
            from bot.selection import snapshot
            from core.lock_diagnostics import diagnosis
            detail = str(exc) + "\n\n" + await diagnosis(view.thread_id, view.status)
            saved = snapshot(service, owner, scope_for(service.gate, owner), view)
            return await panel(update, context, detail + "\n\nNão arquive a conversa.\n" +
                               automatic(service, owner, saved), [("Atualizar conversa", _back(view))])
        return await panel(update, context, "Verificação interrompida.\n" + str(exc),
                           [("Atualizar conversa", _back(view)), ("Conversas", ("list", None))])
    if not check.locked or action == "check_pc":
        return await _result(update, context, panel, check)
    if action == "free_pc":
        return await panel(update, context,
                           f"🔓 Liberar conversa do PC?\n{_label(service, check, owner)}\n\n"
                           "Vou acompanhar a trava por até 2 minutos e conferir o histórico original. "
                           "Se continuar ocupada, tentarei manter o aviso com a retomada automática habilitada. "
                           "Nenhuma tarefa será interrompida ou mensagem enviada à conversa.\n\n"
                           "Confirme em até 60 segundos.",
                           [("Confirmar e acompanhar", ("confirm_pc", check, time.monotonic() + CONFIRM_SECONDS)),
                            *([("🔔 Avisar quando livre", ("notify_pc", view)),
                               _assist_button(service, check)] if service.route else []),
                            ("Cancelar", _back(view))])
    await panel(update, context,
                f"🔒 Aguardando liberação pelo PC\n{_label(service, check, owner)}\n\n"
                "Vou verificar a trava por até 2 minutos. Mantenha a conversa ociosa. "
                "Abrir outro painel encerra o acompanhamento.",
                [("Verificar agora", ("check_pc", check)), _assist_button(service, check),
                 ("Cancelar", _back(view))])
    track(context, _watch(update, context, check, panel, context.user_data["panel"]))
