"""Escolha local de execução por pareamento, projeto, usuário e espaço."""

import asyncio
import hashlib
import os
from dataclasses import dataclass, field

from core.command_names import command_ref
from core.desktop_profiles import login, workspace_label
from core.desktop_rpc import DesktopError
from core.telegram_settings import names
from core.usage_profiles import (
    checked_limits, confirm_at_pc, identify, list_accounts, read_catalog,
    registration_lock, scope_for, verify_scope, write_catalog,
)
from core.usage_rpc import profile_connection


@dataclass(frozen=True)
class Route:
    number: int
    label: str
    kind: str | None
    granted: bool
    tag: str = field(repr=False)
    profile_id: str = field(repr=False)
    project_key: str = field(repr=False)
    scope: str = field(repr=False)
    nickname: str | None = field(default=None, repr=False, compare=False)

    @property
    def name(self):
        return self.nickname or f"Conta {self.number}"

    @property
    def title(self):
        return f"{self.name} · {workspace_label(self.kind)}"


def project_key(project):
    if not project or not project.is_dir() or project.resolve() != project:
        raise DesktopError("A pasta autorizada não está disponível.")
    return hashlib.sha256(os.path.normcase(str(project)).encode()).hexdigest()


def choices(gate, owner, project, *, archived=False):
    scope = scope_for(gate, owner)
    key = project_key(project)
    accounts = list_accounts(gate, owner, scope, archived=archived)
    labels = names(gate, owner)
    rows = []
    for number, item in enumerate(accounts, 1):
        if not item.profile_id:
            continue
        rows.append(Route(number, item.label or "E-mail indisponível", item.kind,
                          not archived and key in item.projects, item.tag, item.profile_id, key, scope, labels.get(item.tag)))
    verify_scope(gate, owner, scope)
    return tuple(rows)


def global_route(service, owner):
    from core.telegram_settings import global_account, global_ref
    ref = global_account(service.gate, owner, scope_for(service.gate, owner))
    row = next((r for r in service.routes(owner) if global_ref(service.gate, owner, r) == ref), None)
    if not row or not row.granted:
        raise DesktopError(f"Conta global ausente ou sem autorização neste projeto. Confira {command_ref('accounts')} no privado.")
    return row


def verify_route(gate, owner, project, route, *, require_grant=True):
    if not route or route not in choices(gate, owner, project):
        raise DesktopError(f"Cadastro ou pareamento alterado. Selecione uma conta em {command_ref('accounts')}.")
    if require_grant and not route.granted:
        raise DesktopError("Autorize as conversas deste projeto no PC.")


async def verify_identity(rpc, gate, owner, route, *, quota=False):
    verify_scope(gate, owner, route.scope)
    identity = await login(rpc)
    if (identify(gate, owner, identity) != route.tag or identity.workspace_type != route.kind
            or identity.label != route.label):
        raise DesktopError(f"A sessão não corresponde à conta escolhida. Confira {command_ref('accounts')}.")
    if quota:
        data = await checked_limits(rpc, gate, owner, route.scope, route.tag, identity)
        from core.weekly_reserve import guard
        guard(gate, owner, route.scope, route.tag, data)
        if hasattr(rpc, "models"):
            from core.prompt_usage import week
            rpc.week_before = week(data)
        if data.get("ordinaryUsageAllowed") is not True:
            raise DesktopError(f"Uso indisponível nessa conta. Confira {command_ref('usage')} ou escolha outra em {command_ref('accounts')}.")
    return identity


async def authorize_project(gate, owner, project, route, *, grant):
    """O botão é um pedido. A concessão ou remoção precisa de aprovação local."""
    with registration_lock():
        verify_route(gate, owner, project, route, require_grant=False)
        if route.granted == grant:
            raise DesktopError(f"A autorização mudou. Abra {command_ref('accounts')} novamente.")
        if grant:
            if not route.kind or "***" not in route.label:
                raise DesktopError(f"Não foi possível distinguir esta conta. Reconecte pelo {command_ref('usage')}.")
            async with asyncio.timeout(25), profile_connection(route.profile_id) as rpc:
                before = await verify_identity(rpc, gate, owner, route)
            notice = (
                "Autorizar esta conta para continuar as conversas originais do projeto pelo Telegram?\n\n"
                "Ao confirmar cada envio, o contexto da conversa poderá ser enviado a esta conta "
                "e ao espaço escolhido, inclusive conteúdo anterior de outro espaço. "
                "Apenas autorize se puder compartilhar esses dados.\n\n"
                "O perfil usará as travas de conversa do Codex neste PC. "
                "Durante o envio, use os outros clientes apenas em outras conversas."
            )
        else:
            notice = "Retirar a autorização de conversas deste projeto? O acesso aos limites será mantido."
        if not await asyncio.to_thread(confirm_at_pc, f"{route.title} · {route.label}\n{project}\n\n{notice}",
                                       "Telecode AI · Conversas do projeto"):
            raise DesktopError("Pedido recusado ou expirado no PC.")
        verify_route(gate, owner, project, route, require_grant=False)
        if grant:
            async with asyncio.timeout(25), profile_connection(route.profile_id) as rpc:
                if before != await verify_identity(rpc, gate, owner, route):
                    raise DesktopError("A sessão mudou durante a autorização.")
        records = read_catalog(gate, owner, route.scope)
        record = records[route.tag]
        projects = set(record.get("projects", []))
        if grant:
            projects.add(route.project_key)
        else:
            projects.discard(route.project_key)
            if record.get("cycle_project") == route.project_key:
                record.pop("cycle_project")
        record["projects"] = sorted(projects)
        write_catalog(gate, owner, route.scope, records)
        verify_scope(gate, owner, route.scope)
