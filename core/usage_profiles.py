"""Cadastro local para /usage. Um vínculo de limites nunca concede acesso a conversas."""

import asyncio
import ctypes
import hmac
import json
import os
import re
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from uuid import uuid4

from core.command_names import command_ref
from core.access_key import WORKSPACE_TYPES, _valid_label
from core.desktop_profiles import login, workspace_label, workspace_type
from core.desktop_rpc import DesktopError
from core.login_clipboard import COPY_SECONDS
from core.consumption import observed
from core.limit_display import codex_bucket
from core.usage_rpc import CommunicationError, EventError, IdentityError, LoginRequired
from core.usage_rpc import login_destinations, profile_connection, retire_profile, usage_root


@dataclass(frozen=True)
class UsageAccount:
    tag: str = field(repr=False)
    label: str | None
    kind: str | None
    number: int | None = None
    profile_id: str | None = field(default=None, repr=False)
    projects: tuple[str, ...] = field(default=(), repr=False)


def scope_for(gate, owner):
    try:
        if owner and gate.paired_user_id() == owner:
            return gate.usage_scope(owner)
    except ValueError:
        pass
    raise DesktopError("Consulta bloqueada. Confira o pareamento no PC.")


def verify_scope(gate, owner, scope):
    if scope_for(gate, owner) != scope:
        raise DesktopError(f"O pareamento mudou. Abra {command_ref('usage')} novamente.")


def catalog_path(scope, root=None):
    if not re.fullmatch("[0-9a-f]{64}", scope):
        raise DesktopError("Pareamento inválido.")
    return (root or usage_root()) / (scope + ".json")


def read_catalog(gate, owner, scope, root=None):
    path = catalog_path(scope, root)
    if not path.exists():
        return {}
    if path.resolve() != path:
        raise DesktopError("O cadastro de limites foi redirecionado.")
    catalog = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(catalog, dict):
        raise DesktopError("Cadastro de limites inválido.")
    proof, result = catalog.get("proof"), catalog.get("entries")
    if (not isinstance(proof, str) or not proof.isascii() or not isinstance(result, dict)
            or not hmac.compare_digest(proof, gate.usage_catalog_proof(owner, scope, result))):
        raise DesktopError("Cadastro de limites inválido.")
    for tag, record in result.items():
        if (not re.fullmatch("[0-9a-f]{64}", tag) or not isinstance(record, dict)
                or type(record.get("archived", False)) is not bool
                or not re.fullmatch("[0-9a-f]{32}", record.get("profile", ""))):
            raise DesktopError("Cadastro de limites inválido.")
    return result


def write_catalog(gate, owner, scope, records, root=None):
    verify_scope(gate, owner, scope)
    proof = gate.usage_catalog_proof(owner, scope, records)
    path = catalog_path(scope, root)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix("." + uuid4().hex + ".tmp")
    try:
        with temp.open("x", encoding="utf-8") as f:
            json.dump({"entries": records, "proof": proof}, f)
            f.flush()
            os.fsync(f.fileno())
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def list_accounts(gate, owner, scope, root=None, *, archived=False):
    verify_scope(gate, owner, scope)
    tags = gate.desktop_tags(owner)
    labels = gate.desktop_labels(owner)
    kinds = gate.desktop_workspace_types(owner)
    saved = read_catalog(gate, owner, scope, root)
    entries = []
    for tag in dict.fromkeys((*tags, *saved)):
        record = saved.get(tag, {})
        if record.get("archived", False) != archived:
            continue
        label = record.get("label")
        kind = record.get("kind")
        entries.append(UsageAccount(
            tag, label if _valid_label(label) else labels.get(tag),
            kind if isinstance(kind, str) and kind in WORKSPACE_TYPES else kinds.get(tag),
            tags.index(tag) + 1 if tag in tags else None, record.get("profile"),
            tuple(record.get("projects", []))))
    verify_scope(gate, owner, scope)
    return tuple(entries)


def identify(gate, owner, identity):
    return gate.desktop_accounts(owner, identity.fingerprint)[1]


async def account_emails(gate, owner, scope, accounts, visible, *, limits=None, active=None, desktop=None, display_cache=None, failures=None):
    """Consultar uma vez por sessão. Nunca persistir endereços ou retornos brutos."""
    now = time.time()
    slots = asyncio.Semaphore(4)
    emails = {}

    async def read(row):
        try:
            async with slots, asyncio.timeout(10):
                verify_scope(gate, owner, scope)
                channel = profile_connection(row.profile_id) if row.profile_id else desktop(allow_input=False)
                async with channel as rpc:
                    identity = await login(rpc)
                    if (identify(gate, owner, identity) != row.tag
                            or (row.kind and identity.workspace_type != row.kind)
                            or (row.label and identity.label != row.label)):
                        raise IdentityError("Perfil não confirmado.")
                    if email := identity.display_email:
                        emails[row.tag] = email
                    if limits is not None:
                        cached = display_cache.get(row.tag) if display_cache is not None else None
                        if (cached and time.monotonic() < cached[0]
                                and all(not t or t > time.time() for t in (*cached[1].resets, cached[1].expiry,
                                                                        getattr(cached[1], "forecast_until", None)))
                                and (cached[1].overdue or not cached[1].target or cached[1].target > time.time())):
                            verify_scope(gate, owner, scope)
                            limits[row.tag] = cached[1]
                            return
                        data = await checked_limits(rpc, gate, owner, scope, row.tag, identity, details=True)
                        limits[row.tag] = observed(gate, owner, scope, row.tag, data, now)
                        if display_cache is not None and None not in limits[row.tag].remaining[:2]:
                            display_cache[row.tag] = (time.monotonic() + 5, limits[row.tag])
        except (DesktopError, TimeoutError, OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            if failures is not None:
                if isinstance(exc, LoginRequired):
                    failures[row.tag] = "expired"
                elif isinstance(exc, IdentityError):
                    failures[row.tag] = "identity"
                elif (isinstance(exc, (TimeoutError, ConnectionError, CommunicationError))
                      or isinstance(exc, EventError) and exc.stage == "rpc_closed"):
                    failures[row.tag] = "communication"
            # Uma sessão expirada não impede a seleção das outras.
            return

    await asyncio.gather(*(read(row) for row in accounts if row.tag in visible and (row.profile_id or (desktop and row.tag == active))))
    if accounts != list_accounts(gate, owner, scope):
        raise DesktopError(f"A lista de contas mudou. Abra {command_ref('accounts')} novamente.")
    return emails


async def checked_limits(rpc, gate, owner, scope, tag, identity, *, details=False):
    """Vincular a cota à identidade antes e depois da consulta, inclusive em troca de sessão."""
    verify_scope(gate, owner, scope)
    if identify(gate, owner, identity) != tag:
        raise IdentityError("O perfil conectado pertence a outro espaço.")
    data = await rpc.call("account/rateLimits/read", {"excludeResetCreditDetails": not details})
    after = await login(rpc)
    verify_scope(gate, owner, scope)
    expected = json.loads(identity.fingerprint)[1]
    if identity != after or data.get("accountId") != expected:
        raise IdentityError("O Codex não confirmou o espaço dos limites.")
    snapshot = codex_bucket(data)
    kind = workspace_type(snapshot.get("planType"))
    if kind and identity.workspace_type and kind != identity.workspace_type:
        raise IdentityError("O plano retornado pertence a outro tipo de espaço.")
    return data


@contextmanager
def registration_lock():
    import msvcrt
    root = usage_root()
    root.mkdir(parents=True, exist_ok=True)
    with (root / "register.lock").open("a+b") as handle:
        handle.seek(0)
        try:
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            raise DesktopError("Já existe um cadastro em andamento no PC.") from None
        try:
            yield
        finally:
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)


def confirm_at_pc(text, title="Telecode AI · Limites do Codex"):
    """Somente na sessão interativa do Windows. Não prosseguir em caso de timeout."""
    if os.name != "nt":
        return False
    prompt = ctypes.WinDLL("user32").MessageBoxTimeoutW
    prompt.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint,
                       ctypes.c_ushort, ctypes.c_uint]
    prompt.restype = ctypes.c_int
    # Sim/Não, Não por padrão, primeiro plano e prazo de 90 segundos.
    return prompt(None, text, title, 0x10000 | 0x100 | 0x24, 0, 90000) == 6


async def enroll(gate, owner, scope, *, from_telegram=False, confirm_local=False, destination="edge", on_copied=None):
    """Abrir o fluxo nativo no PC. A página de retorno pertence ao Codex local."""
    verify_scope(gate, owner, scope)
    browser = login_destinations().get(destination)
    if not browser:
        raise DesktopError(f"Destino indisponível. Escolha novamente em {command_ref('accounts')}.")
    request = (f"Abrir {browser} neste PC?"
               if destination != "copy" else
               "Substituir a área de transferência deste PC pelo link privado de login?\n\n"
               f"Aguarde o aviso de cópia. Cole em uma janela neste computador em até {COPY_SECONDS} segundos. "
               "Outros aplicativos podem ler a área de transferência. Não compartilhe o link.")
    with registration_lock():
        if from_telegram and not await asyncio.to_thread(
                confirm_at_pc, "Você pediu para adicionar uma conta pelo Telegram?\n\n" + request +
                "\n\nA sessão será usada para limites. Nenhuma conversa será liberada."):
            raise DesktopError("O cadastro não foi autorizado no PC.")
        verify_scope(gate, owner, scope)
        records = read_catalog(gate, owner, scope)
        profile_id = uuid4().hex
        created = committed = False
        try:
            async with profile_connection(profile_id, enroll=True) as rpc:
                async with asyncio.timeout(580):
                    created = True
                    verify_scope(gate, owner, scope)
                    await rpc.sign_in(destination, on_copied=on_copied)
                    identity = await login(rpc)
            # Reabrir o mesmo perfil antes de publicar o vínculo. Isso também testa o cofre.
            verify_scope(gate, owner, scope)
            tag = identify(gate, owner, identity)
            async with asyncio.timeout(35):
                async with profile_connection(profile_id) as rpc:
                    saved = await login(rpc)
                    if identity.fingerprint != saved.fingerprint or identity.workspace_type != saved.workspace_type:
                        raise DesktopError("O espaço mudou durante o cadastro.")
                    await checked_limits(rpc, gate, owner, scope, tag, saved)
            label = identity.label or "E-mail indisponível"
            if (from_telegram or confirm_local) and not await asyncio.to_thread(
                    confirm_at_pc, f"Permitir consultas de limites para {label} · "
                    f"{workspace_label(identity.workspace_type)} no Telegram pareado?\n\n"
                    "O bot não poderá abrir conversas ou usar resets por este vínculo. "
                    "Se já houver uma sessão de limites para este usuário e espaço, ela será substituída."):
                raise DesktopError("Cadastro cancelado no PC.")
            verify_scope(gate, owner, scope)
            if records.get(tag, {}).get("archived"):
                raise DesktopError(f"Conta arquivada. Restaure em {command_ref('accounts')} antes de reconectar.")
            previous = records.get(tag, {}).get("profile")
            records[tag] = {"profile": profile_id, "label": identity.label, "kind": identity.workspace_type}
            write_catalog(gate, owner, scope, records)
            committed = True
        finally:
            if created and not committed:
                await retire_profile(profile_id)
        if previous and previous != profile_id:
            await retire_profile(previous)
        verify_scope(gate, owner, scope)
        return tag, identity.workspace_type
