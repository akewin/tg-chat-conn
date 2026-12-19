"""Busca privada de vínculos. A autorização continua vinculada aos IDs originais."""
import asyncio
import base64
import logging
import os
import time
import unicodedata
from dataclasses import dataclass, replace

from core.command_names import command_ref, instructions
from bot.desktop_panels import PAGE_TTL, panel
from bot.forum import STALE, TOPICS, title_forum
from bot.topic_sync import isolated
from bot.selection import account_proof
from core.account_manager import _protect
from core.conversation_lock import writer_in_use
from core.desktop_rpc import DesktopError

logger = logging.getLogger(__name__)
PAGE = 8
STATES = {"free": "🟢 Sem trava no PC", "busy": "🔒 Em uso", "unknown": "⚪ Não confirmado",
          "pending": "📚 Histórico pendente", "verified": "📖 Aguardando liberação",
          "revoked": "🚫 Conta revogada", "archived": "📦 Arquivada", "missing": "⚠️ Sessão não localizada"}


def original_name(name):
    # Nunca reenviar textos com controles ou sequências que exigiriam saneamento.
    try:
        if " ".join(name.split()) != title_forum(name) or any(
                unicodedata.category(c) in ("Cc", "Cf") and c != "\u200d" for c in name):
            return None
    except DesktopError:
        return None
    return name


def seal(name, *, exact=False):
    if os.name == "nt":
        try:
            return base64.b64encode(_protect((name if exact else title_forum(name)).encode())).decode("ascii")
        except Exception:
            logger.warning("Nome de tópico mantido apenas em memória.")
    return None


def restore_names(forum, group):
    for number, row in (group or {}).get("topics", {}).items():
        if row.get("name_box"):
            try:
                value = _protect(base64.b64decode(row["name_box"], validate=True), decrypt=True)
                target = forum.linked_titles if row.get("from_codex") else forum.topic_names
                name = value.decode()
                name = original_name(name) if row.get("custom_name") else title_forum(name)
                if name:
                    target[int(number)] = name
            except Exception:
                logger.warning("Nome local indisponível.")


async def recover_names(forum, owner, key):
    group = await forum.check(owner, key)
    batches = {}
    for num, row in group["topics"].items():
        if int(num) in forum.topic_names or int(num) in forum.linked_titles:
            continue
        saved = row["saved"]
        batches.setdefault((saved["account"], saved["session"]), {})[saved["thread_id"]] = (num, row)
    found = {}
    for entries in batches.values():
        first = next(iter(entries.values()))[1]
        proof = dict(first["saved"], thread_id=None, tree=None)
        pending = {}
        try:
            async with asyncio.timeout(15):
                service = await isolated(forum, owner, proof)
                cursor, seen = None, set()
                while True:
                    items, cursor = await service.topic_candidates(owner, cursor=cursor)
                    for tid, name, _ in items:
                        if tid in entries and name != tid[:8]:
                            num, row = entries[tid]
                            pending[num] = row["version"], title_forum(name)
                    if not cursor or len(pending) == len(entries):
                        break
                    if cursor in seen:
                        raise DesktopError(instructions(STALE))
                    seen.add(cursor)
            found.update(pending)
        except (DesktopError, TimeoutError, OSError):
            continue
    group = await forum.check(owner, key)
    allowed = {account_proof(forum.desktop, owner, forum.scope, route)
               for route in forum.desktop.routes(owner) if route.granted}
    topics = group["topics"].copy()
    recovered = {}
    for num, (version, name) in found.items():
        row = topics.get(num)
        if (row and row["version"] == version and int(num) not in forum.topic_names
                and row["saved"]["account"] in allowed):
            topics[num] = dict(row, name_box=seal(name), from_codex=True)
            recovered[int(num)] = name
    if recovered:
        forum.save(owner, dict(group, topics=topics))
        forum.linked_titles.update(recovered)
    return f"📚 Títulos encontrados no Codex · {len(recovered)}"


def fold(value):
    return "".join(c for c in unicodedata.normalize("NFD", value.casefold()) if not unicodedata.combining(c))


@dataclass(frozen=True)
class Browse:
    query: str = ""
    account: str = ""
    state: str = ""
    page: int = 0


def state_of(forum, number, row, labels, check_pending):
    if row["saved"]["account"] not in labels:
        return "revoked"
    if row.get("missing_notice"):
        return "missing"
    if row.get("synced_closed"):
        return "archived"
    if row.get("recovery"):
        return "verified" if row.get("audit", {}).get("done") else "pending"
    session = forum.sessions.get(int(number))
    tid = row["saved"]["thread_id"]
    if (session and (session.pending or session.service.running)) or (check_pending and forum.desktop.outbox.pending(tid)):
        return "busy"
    try:
        return "busy" if writer_in_use(tid) else "free"
    except DesktopError:
        return "unknown"


def browse(forum, items, labels, selection, active, active_name):
    words = fold(selection.query).split()
    check_pending = selection.state in ("free", "busy", "unknown") and forum.desktop.outbox.busy()
    for num, row in items:
        saved = row["saved"]
        if selection.account and selection.account != saved["account"]:
            continue
        topic = int(num)
        session = forum.sessions.get(topic)
        name = (session and session.name) or forum.linked_titles.get(topic)
        if active == saved["thread_id"]:
            name = active_name or name
        label = forum.topic_name(topic, name)
        if words:
            text = fold(label + " " + (name or ""))
            if not all(word in text for word in words):
                continue
        if selection.state and state_of(forum, num, row, labels, check_pending) != selection.state:
            continue
        yield topic, row, label, name


async def manage_link(forum, update, context, key, selection, topic, version, labels, heading):
    owner = update.effective_user.id
    row = forum.binding(owner, key, topic, version)
    saved = row["saved"]
    tid = saved["thread_id"]
    current = context.user_data.get("selected") == tid
    title = forum.topic_name(topic, context.user_data.get("active_name") if current else None)
    account = labels.get(saved["account"], "Revogada")
    lines = [heading, "", "💬 " + title, "👤 " + account, ""]
    buttons = []
    if row.get("synced_closed"):
        lines.append("📦 Arquivada no Codex · tópico fechado pelo bot")
    if row.get("missing_notice"):
        lines.append("⚠️ Sessão não localizada · exclusão não confirmada")
        buttons.append(("🔎 Revisar ausência", ("topics_life_review", key, topic, version, row["missing_notice"])))
    if row.get("recovery"):
        lines.append("🔒 Envio bloqueado até a liberação do histórico.")
    elif forum.desktop.exclusive(owner, tid):
        lines.append("🔒 Conversa exclusiva desta conta.")
    elif current:
        lines.append("Para mudar a conta, confira o destino na próxima tela.")
        buttons.append(("👤 Atualizar conta", ("topics_preview", key, topic, version)))
    else:
        lines.append(f"Para atualizar a conta, escolha o perfil em {command_ref('accounts')} e abra esta conversa em {command_ref('chats')}.")
    from bot.topic_icons import mode
    if topic > 1 and "original_icon" not in row and mode(forum.group) == "icon":
        lines += ["", "🛡 Ícone original desconhecido. A edição automática está pausada neste tópico."]
        buttons.append(("🎨 Registrar balão padrão", ("topics_balloon", key, topic, version,
                                                       forum.group.get("indicator_revision"))))
    buttons += [("🔓 Desvincular tópico", ("topics_remove", key, topic, version)),
                ("↩️ Voltar aos vínculos", ("topics_dir_manage", key, selection)),
                ("↩️ Voltar à lista", ("topics_dir_list", key, selection))]
    return await panel(update, context, "\n".join(lines), buttons)


async def controls(update, context, key, action, args, labels, items, heading):
    selection = args[1] if action.startswith("topics_dir_") else Browse()
    if action == "topics_dir_query":
        if len(args[2]) > 120:
            raise DesktopError("Pesquise com até 120 caracteres. Nada enviado ao Codex.")
        selection = replace(selection, query=title_forum(args[2]) if args[2] else "", page=0)
    if action == "topics_dir_find":
        context.user_data["topic_search"] = key, selection, time.monotonic() + PAGE_TTL
        await panel(update, context, heading + "\n\n🔎 Pesquisar tópicos vinculados\n"
                    "Digite parte do nome do tópico ou da conversa. A busca ignora acentos e maiúsculas.",
                    [("Cancelar", ("topics_dir_list", key, selection))])
        return
    if action == "topics_dir_filters":
        buttons = [(label, ("topics_dir_list", key, replace(selection, state=s, page=0)))
                   for s, label in STATES.items()]
        await panel(update, context, heading + "\n\n🎛 Filtrar tópicos\n"
                    "A trava indica ocupação no PC. A conta e o envio são revalidados no tópico.",
                    [("👤 Por conta", ("topics_dir_accounts", key, selection, 0)), *buttons,
                     ("Todas as situações", ("topics_dir_list", key, replace(selection, state="", page=0))), TOPICS])
        return
    if action == "topics_dir_accounts":
        offset = args[2]
        accounts = {row["saved"]["account"] for _, row in items}
        rows = sorted((label, proof) for proof, label in labels.items() if proof in accounts)
        buttons = [(name, ("topics_dir_list", key, replace(selection, account=proof, page=0)))
                   for name, proof in rows[offset:offset+PAGE]]
        for step, name in ((-PAGE, "⬅️ Anteriores"), (PAGE, "➡️ Próximos")):
            if 0 <= offset+step < len(rows):
                buttons.append((name, (action, key, selection, offset+step)))
        await panel(update, context, heading + "\n\n👤 Filtrar por conta", buttons + [
                    ("Todas as contas", ("topics_dir_list", key, replace(selection, account="", page=0))), TOPICS])
        return
    return selection
