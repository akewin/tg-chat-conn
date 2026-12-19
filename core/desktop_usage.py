"""Consulta paralela das cotas do Codex sem mudar o login do Desktop."""

import asyncio
import logging
import time

from core.command_names import command_ref
from core.consumption import observed
from core.limit_display import Availability, availability, format_limits, order_key
from core.desktop_profiles import login, workspace_label
from core.desktop_rpc import DesktopError, connect
from core.login_clipboard import COPY_SECONDS
from core.usage_profiles import checked_limits, identify, list_accounts, scope_for, verify_scope
from core.usage_rpc import LoginRequired, login_destinations, profile_connection

logger = logging.getLogger(__name__)


async def collect_usage(gate, owner, scope, *, desktop=connect, isolated=profile_connection,
                        root=None, timeout=25, project_ref=None, nicknames=None, priority=None, balances=None, ranking=None,
                        overview_data=None, render_limits=None, report_rows=None):
    accounts = list_accounts(gate, owner, scope, root)
    results = {}
    now = time.time()
    slots = asyncio.Semaphore(4)
    missing = {account.tag for account in accounts if not account.profile_id}

    async def read(account=None):
        tag = account.tag if account else None
        try:
            async with slots, asyncio.timeout(timeout):
                verify_scope(gate, owner, scope)
                channel = isolated(account.profile_id) if account else desktop(allow_input=False)
                async with channel as rpc:
                    identity = await login(rpc)
                    if not account:
                        tag = identify(gate, owner, identity)
                        if tag not in missing:
                            return
                    data = await checked_limits(rpc, gate, owner, scope, tag, identity, details=True)
                    results[tag] = (identity.workspace_type, observed(gate, owner, scope, tag, data, now, root=root))
        except LoginRequired:
            results[tag] = (None, "Sessão expirada. Reconecte este espaço no PC.")
        except TimeoutError:
            results[tag] = (None, "A consulta demorou demais. Tente atualizar.")
        except Exception as exc:
            logger.warning("Leitura de limites indisponível (%s)", type(exc).__name__)
            results[tag] = (None, "Limites indisponíveis. Confira a sessão no PC.")

    tasks = [read(account) for account in accounts if account.profile_id]
    if missing:
        tasks.append(read())  # O proxy pode atender no máximo um espaço autorizado.
    await asyncio.gather(*tasks)
    if accounts != list_accounts(gate, owner, scope, root):
        raise DesktopError(f"A lista de contas mudou. Consulte {command_ref('usage')} novamente.")
    blocks = []
    for index, account in enumerate(accounts, 1):
        kind, details = results.get(account.tag, (None, "Conecte este espaço no PC para consultar."))
        alias = (nicknames or {}).get(account.tag)
        name = alias or f"Conta {index}"
        origin = "Sessão de limites" if account.profile_id else "Servidor de conversas"
        if account.profile_id and (project_ref not in account.projects if project_ref else not account.number):
            origin += " · Só limites"
        status = details if isinstance(details, Availability) else None
        if balances is not None:
            balances[account.tag] = status.remaining if status else (None, None)
        if status:
            body = render_limits(status, now) if render_limits else status.text
        else:
            body = "⚪ " + details
        block = f"{name} · {workspace_label(kind or account.kind)}\n{origin}\n{body}"
        blocks.append((order_key(name, status, True if ranking is not None else priority), block, account.tag, status))
    if overview_data is not None and accounts:
        from core.capacity import overview, compact
        statuses = {tag: status for tag, (_, status) in results.items()}
        overview_data.update(overview(accounts, statuses, project_ref, nicknames or {}, now))
        overview_data["compact"] = compact([a.tag for a in accounts], statuses)
    if ranking is not None:
        ranking.extend(sorted(range(len(blocks)), key=lambda i: blocks[i][0]))
    if priority is not None:
        blocks.sort(key=lambda x: x[0])
    if report_rows is not None:
        # Alinhar a apresentação aos IDs, inclusive com apelidos e tipos iguais.
        report_rows.extend((tag, status, now) for _, _, tag, status in blocks)
    blocks = [text for _, text, _, _ in blocks]
    return blocks or ["Nenhum espaço conectado. Adicione uma conta no PC."]


async def local_usage(*, add=False):
    from core.access_key import AccessGate
    from core.telegram_settings import names, registered_name
    from core.usage_profiles import enroll

    gate = AccessGate()
    owner = gate.paired_user_id()
    scope = scope_for(gate, owner)
    if add:
        options = list(login_destinations().items())
        for number, (_, title) in enumerate(options, 1):
            print(f"{number} · {title}")
        choice = input("Escolha o destino do login (Enter para o primeiro, C para cancelar) ").strip() or "1"
        if choice not in {str(i) for i in range(1, len(options) + 1)}:
            raise DesktopError("Cadastro cancelado.")
        destination = options[int(choice) - 1][0]
        if destination == "copy":
            print("Outros aplicativos podem ler a área de transferência. Não compartilhe o link.")
            if input("Substituir a cópia atual pelo link privado? [s/N] ").strip().casefold() != "s":
                raise DesktopError("Cadastro cancelado.")

        async def copied():
            print(f"Link copiado. Cole em uma janela deste PC em até {COPY_SECONDS} segundos.")

        print("Conclua o login no navegador e escolha o espaço desejado.")
        tag, kind = await enroll(gate, owner, scope, destination=destination, on_copied=copied)
        print(f"Conta conectada para consultas · {registered_name(gate, owner, scope, tag)} · {workspace_label(kind)}")
    else:
        print("\n\n".join(await collect_usage(gate, owner, scope, nicknames=names(gate, owner))))
