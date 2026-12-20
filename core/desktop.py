"""Acesso às conversas originais por ID, sem abrir um segundo executor."""

import asyncio
import re
from contextlib import asynccontextmanager
from dataclasses import dataclass, field, replace
from pathlib import Path

from core.command_names import command_ref
from config import Config
from core.access_key import AccessGate
from core.desktop_outbox import Outbox
from core.desktop_profiles import legacy_identity, profile
from core.desktop_rpc import DesktopError, connect


async def identity(rpc):
    result = await rpc.call("account/read", {"refreshToken": False})
    return legacy_identity(result.get("account") or {})


@dataclass(frozen=True)
class Revision:
    thread_id: str
    turn_id: str
    updated: int
    method: str | None
    session: str
    provider: str
    stamp: tuple
    status: tuple
    number: int
    workspace_type: str | None
    # Uma indicação de tela não é a autorização de envio nem parte da revisão.
    availability: str | None = field(default=None, compare=False)
    writer_locked: bool = field(default=False, compare=False)
    model_pair: tuple = field(default=("", ""), compare=False)
    preference: tuple = field(default=(), compare=False)
    abort_stamp: tuple = field(default=(), repr=False)
    native_revision: tuple = field(default=(), repr=False)
    desktop_access: int | None = field(default=None, compare=False, repr=False)


class EmptyTopic(dict):
    """Marcador interno exclusivo para a primeira mensagem de um tópico verificado."""


def revision(thread, turn, account, *, resumed_interruption=False):
    state = thread.get("status") or {}
    kind = state.get("type")
    direct = thread.get("canAcceptDirectInput")
    # notLoaded descreve apenas o proxy. A fila persistente é consumida pelo dono da conversa.
    queue = ((kind == "notLoaded" and direct is None) or
             (kind in ("idle", "active") and direct is True
              and turn.get("status") == ("inProgress" if kind == "active" else "completed")))
    if resumed_interruption and kind == "idle" and direct is True and turn.get("status") == "interrupted":
        queue = True  # Só na revalidação sob a trava do executor, nunca na fila do Desktop.
    ready = (queue and not state.get("activeFlags") and thread.get("updatedAt") and (turn.get("id") or isinstance(turn, EmptyTopic))
             and not thread.get("ephemeral") and not thread.get("parentThreadId")
             and turn.get("status") in ("completed", "inProgress", "interrupted"))
    return Revision(thread["id"], turn.get("id", ""), thread.get("updatedAt", 0),
                    "thread/queue/add" if ready else None, thread.get("sessionId", ""),
                    thread.get("modelProvider", ""), account.stamp, (kind, turn.get("status")),
                    account.number, account.workspace_type,
                    model_pair=(thread.get("model"), thread.get("reasoningEffort")))


def check_visible(text):
    # Se aparecer uma credencial reconhecível, recusar o trecho, sem alterar o original no PC.
    if ((Config.TELEGRAM_BOT_TOKEN and Config.TELEGRAM_BOT_TOKEN in text)
            or re.search(r"(?i)(?:\b\d{6,}:[\w-]{30,}|/auth/callback\?\S+|"
                         r"https://(?:auth\.openai\.com|(?:www\.)?chatgpt\.com)/\S*authorize\?\S+|"
                         r"-----BEGIN (?:\w+ )?PRIVATE KEY-----|\bBearer\s+\S{16,}|"
                         r"\b(?:TELEGRAM_BOT_TOKEN|OPENAI_API_KEY|refresh_token|access_token)\s*[:=]\s*\S{8,})", text)):
        raise DesktopError("Possível credencial no texto. Abra este conteúdo somente no PC.")
    return text


def conversation_text(turn, *, structured=False):
    """Texto das mensagens, sem saída de ferramentas, raciocínio ou anexos."""
    if turn.get("itemsView") != "full":
        raise DesktopError("O Codex não devolveu os itens completos. Consulte a conversa no PC.")
    messages = []
    for item in turn.get("items", []):
        if item.get("type") == "userMessage":
            for part in item.get("content", []):
                if part.get("type") == "text" and part.get("text"):
                    messages.append(("Você", part["text"]))
                elif part.get("type") != "text":
                    messages.append(("", "[Anexo ou referência disponível no PC]"))
        elif item.get("type") == "agentMessage" and item.get("text"):
            messages.append(("Codex", item["text"]))
    if not messages:
        messages.append(("", "Conversa nova. Envie a primeira mensagem neste tópico." if isinstance(turn, EmptyTopic)
                         else "Sem mensagens de texto visíveis neste turno."))
    text = check_visible("\n\n".join(f"{role}\n{body}" if role else body for role, body in messages))
    # Preservar a procedência de cada fala. Nunca inferir o autor de uma
    # linha que alguém escreveu no corpo da conversa.
    return tuple(messages) if structured else text


class Desktop:
    def __init__(self, project=None, allow_input=False, *, gate=None, connector=connect, outbox=None):
        self.project = Path(project).resolve() if project else None
        self.allow_input = allow_input and self.project is not None
        self.gate = gate or AccessGate()
        self.connector = connector
        self.outbox = outbox or Outbox()
        self.selected = None
        self._lock = asyncio.Lock()

    async def accounts(self, user_id):
        if not user_id or self.gate.paired_user_id() != user_id:
            raise DesktopError("Acesso revogado.")
        async with self.connector(allow_input=False) as rpc:
            return await profile(self.gate, user_id, rpc, include_labels=True)

    async def select(self, user_id, expected):
        """Confirmar o login já selecionado pelo proprietário no PC. Não regravar a autenticação global."""
        async with self._lock:
            current = await self.accounts(user_id)
            if current != expected or not current.number:
                raise DesktopError(f"Login ou workspace alterado. Verifique {command_ref('accounts')} novamente.")
            if self.outbox.busy() and not self.outbox.owned_by(current.active):
                raise DesktopError("Há um envio pendente. Volte à conta anterior e consulte /status primeiro.")
            self.selected = current.stamp
            return current.number

    async def _authorize(self, rpc, user_id):
        current = await profile(self.gate, user_id, rpc)
        if self.outbox.busy() and not self.outbox.owned_by(current.active):
            raise DesktopError("Volte à conta do envio pendente antes de mudar a seleção.")
        if self.selected is None and current.number == 1:
            self.selected = current.stamp
        if not current.number or current.stamp != self.selected:
            raise DesktopError(f"Conta diferente. Confirme a seleção em {command_ref('accounts')} antes de abrir a conversa.")
        return current

    @asynccontextmanager
    async def _connection(self, user_id, writing=False):
        if not user_id or self.gate.paired_user_id() != user_id:
            raise DesktopError("Acesso revogado.")
        async with self.connector(allow_input=writing and self.allow_input) as rpc:
            account = await self._authorize(rpc, user_id)
            yield rpc, account
            if not writing and (await self._authorize(rpc, user_id)).stamp != account.stamp:
                raise DesktopError("O login mudou durante a consulta.")

    def _in_scope(self, thread):
        return (thread.get("source") in ("vscode", "cli") and not thread.get("ephemeral")
                and not thread.get("parentThreadId")
                and (not self.project or (thread.get("cwd") and Path(thread["cwd"]).resolve() == self.project)))

    async def _list(self, rpc, cursor=None, limit=8, *, archived=False):
        params = {"limit": limit, "sortKey": "updated_at", "sortDirection": "desc",
                  "useStateDbOnly": True, "sourceKinds": ["vscode", "cli"]}
        if self.project:
            params["cwd"] = str(self.project)
        if archived:
            params["archived"] = True
        if cursor:
            params["cursor"] = cursor
        return await rpc.call("thread/list", params)

    async def chats(self, user_id, cursor=None):
        async with self._connection(user_id) as (rpc, _):
            page = await self._list(rpc, cursor)
            names = [(t["id"], check_visible(t.get("name") or "Conversa " + t["id"][:8]))
                     for t in page["data"] if self._in_scope(t)]
            return names, page.get("nextCursor")

    async def topic_candidates(self, owner, query="", cursor=None, *, since=None):
        """Pesquisa paginada dentro da conexão verificada, sem ler mensagens."""
        import unicodedata
        def fold(text):
            return "".join(c for c in unicodedata.normalize("NFD", text.casefold())
                           if not unicodedata.combining(c))
        terms = fold(query).split()
        rows, visited = [], set()
        async with self._connection(owner) as (rpc, _):
            while True:
                page = await self._list(rpc, cursor, limit=50)
                for item in page["data"]:
                    if (not self._in_scope(item) or item.get("archived") or item.get("attachedToThreadId")
                            or item.get("forkedFromId")):
                        continue
                    created = item.get("createdAt")
                    if since is not None and (type(created) is not int or created <= since
                                              or not item.get("name")):
                        continue
                    title = check_visible(item.get("name") or item["id"][:8])
                    if all(term in fold(title) for term in terms):
                        rows.append((item["id"], title, created))
                cursor = page.get("nextCursor")
                if not cursor or (since is None and len(rows) >= 8):
                    return rows, cursor
                if cursor in visited:
                    raise DesktopError("Paginação de conversas inválida.")
                visited.add(cursor)
                if since is not None and all(type(t.get("updatedAt")) is int and t["updatedAt"] <= since
                                             for t in page["data"]):
                    return rows, None

    async def _visible(self, rpc, tid, *, archived=False):
        # A descoberta do Codex respeita o escopo da conta. Um ID guardado não concede acesso.
        cursor, seen = None, set()
        while True:
            page = await self._list(rpc, cursor, limit=100, archived=archived)
            if any(t.get("id") == tid and self._in_scope(t) for t in page["data"]):
                return
            cursor = page.get("nextCursor")
            if not cursor or cursor in seen:
                raise DesktopError("Essa conversa não aparece na conta e no projeto atuais. Volte à conta original.")
            seen.add(cursor)

    def _empty_topic(self, thread):
        return False

    async def _read(self, rpc, thread_id, cursor=None, *, full=True):
        thread = (await rpc.call("thread/read", {"threadId": thread_id, "includeTurns": False}))["thread"]
        if thread.get("id") != thread_id or not self._in_scope(thread):
            raise DesktopError("Conversa fora do projeto autorizado.")
        params = {"threadId": thread_id, "sortDirection": "desc", "limit": 1,
                  "itemsView": "full" if full else "notLoaded"}
        if cursor:
            params["cursor"] = cursor
        page = await rpc.call("thread/turns/list", params)
        if not page["data"]:
            if (page["data"] == [] and not cursor and not page.get("nextCursor")
                    and self._empty_topic(thread)):
                return thread, EmptyTopic(status="completed", itemsView="full", items=[]), None
            raise DesktopError("Não há turnos disponíveis nesta página.")
        if getattr(rpc, "empty_origin", None) == thread_id:
            raise DesktopError(f"A conversa recebeu uma mensagem. Use {command_ref('refresh')}.")
        return thread, page["data"][0], page.get("nextCursor")

    async def _latest_view(self, rpc, thread, view):
        return view

    async def history(self, user_id, thread_id, cursor=None, *, previous=None, structured=False):
        async with self._connection(user_id) as (rpc, account):
            await self._visible(rpc, thread_id)
            thread, turn, older = await self._read(rpc, thread_id, cursor)
            view = revision(thread, turn, account)
            if previous and (previous.thread_id, previous.session, previous.provider) != (
                    view.thread_id, view.session, view.provider):
                raise DesktopError("O ID, a árvore da conversa ou o provedor não coincidem.")
            receipt = self.outbox.pending(thread_id)
            if receipt and receipt.owner != account.active:
                raise DesktopError("Há um envio vinculado à outra conta. Volte a ela e use /status.")
            if cursor or receipt or not self.allow_input:
                view = replace(view, method=None)
            else:
                view = await self._latest_view(rpc, thread, view)
            return (view, check_visible(thread.get("name") or thread_id[:8]),
                    conversation_text(turn, structured=structured), older)

    async def send(self, user_id, expected, text):
        if not self.allow_input or expected.method != "thread/queue/add" or not text.strip():
            raise DesktopError("Somente leitura. Atualize a conversa antes de enviar.")
        check_visible(text)
        async with self._lock, self._connection(user_id, writing=True) as (rpc, account):
            if account.stamp != expected.stamp:
                raise DesktopError("O rascunho pertence a outra sessão. Atualize a conversa.")
            tid = expected.thread_id
            await self._visible(rpc, tid)
            if (await rpc.call("thread/queue/list", {"threadId": tid, "limit": 1}))["data"]:
                raise DesktopError("O Codex já tem uma mensagem na fila. Aguarde antes de enviar.")
            thread, turn, _ = await self._read(rpc, tid, full=False)
            if revision(thread, turn, account) != expected:
                raise DesktopError("A conversa mudou. Atualize antes de confirmar.")
            if (await self._authorize(rpc, user_id)).stamp != account.stamp:
                raise DesktopError("A conta mudou durante a confirmação.")
            receipt = self.outbox.reserve(tid, account.active)
            # Reservar antes da escrita. Uma resposta perdida não autoriza repetir o pedido.
            result = await rpc.call("thread/queue/add", {
                "threadId": tid, "clientUserMessageId": receipt.client_id,
                "input": [{"type": "text", "text": text}]})
            accepted = result.get("queuedSubmission") or {}
            if not accepted.get("id") or accepted.get("clientUserMessageId") != receipt.client_id:
                raise DesktopError("Sem confirmação da fila. Use /status antes de repetir.")
            self.outbox.mark(receipt, "queued")
            return receipt.client_id

    async def acknowledge(self, user_id, tid, client_id):
        """Liberar somente o recibo local após verificação explícita de resultado incerto no PC."""
        state, _ = await self.status(user_id, tid, client_id)
        if state not in ("uncertain", "unknown"):
            raise DesktopError("O estado do envio mudou. Consulte /status.")
        async with self._lock:
            receipt = self.outbox.pending(tid)
            if not receipt or receipt.client_id != client_id:
                raise DesktopError("Este recibo não está mais pendente.")
            async with self._connection(user_id) as (rpc, account):
                if receipt.owner != account.active:
                    raise DesktopError("Selecione a conta do envio.")
                await self._visible(rpc, tid)
                thread, turn, _ = await self._read(rpc, tid, full=False)
                queue = await rpc.call("thread/queue/list", {"threadId": tid, "limit": 1})
                if (queue["data"] or thread.get("status", {}).get("type") not in ("notLoaded", "idle")
                        or turn.get("status") == "inProgress"):
                    raise DesktopError("Há atividade no Codex. Aguarde e consulte /status.")
            self.outbox.finish(receipt)

    async def status(self, user_id, tid, client_id=None, *, expected=None):
        """Correlacionar pelo identificador do envio, nunca pela posição da última resposta."""
        async with self._lock:
            receipt = self.outbox.for_status(tid, client_id)
            if receipt and not client_id and receipt.client_id in self.outbox.live:
                return "delivering", ""
            if not receipt or (client_id and receipt.client_id != client_id):
                return "none", ""
            async with self._connection(user_id) as (rpc, account):
                if receipt.owner != account.active:
                    raise DesktopError("Volte à conta que confirmou o envio.")
                await self._visible(rpc, tid)
                queue = await rpc.call("thread/queue/list", {"threadId": tid, "limit": 100})
                if any(item.get("clientUserMessageId") == receipt.client_id for item in queue["data"]):
                    return "queued", ""
                cursor = None
                for _ in range(8):
                    thread, turn, cursor = await self._read(rpc, tid, cursor)
                    if expected and (expected.thread_id, expected.session, expected.provider, expected.stamp) != (
                            thread["id"], thread.get("sessionId", ""), thread.get("modelProvider", ""), account.stamp):
                        raise DesktopError("Conta, árvore ou provedor da resposta mudou. Confira /status.")
                    if turn.get("itemsView") != "full":
                        raise DesktopError("Itens completos indisponíveis.")
                    users = [item for item in turn["items"] if item.get("type") == "userMessage"]
                    if any(item.get("clientId") == receipt.client_id for item in users):
                        if len(users) != 1 and self.outbox.delivery(receipt.client_id):
                            raise DesktopError("O turno contém mais de um pedido. Confira o histórico no PC.")
                        break
                    if not cursor:
                        return "unknown", ""
                else:
                    return "unknown", ""
            state = turn.get("status")
            if state not in {"completed", "failed", "interrupted"}:
                return "running", ""
            # Outro processo pode mostrar 'interrupted' antes do fim real da execução.
            finals = [i["text"] for i in turn["items"] if i.get("type") == "agentMessage"
                      and i.get("phase") in (None, "final_answer") and i.get("text")]
            if state == "interrupted" and not finals:
                return "uncertain", ""
            answer = check_visible("\n\n".join(finals)) if state == "completed" else ""
            self.outbox.finish(receipt, answer=bool(answer))
            # /status não pode publicar uma segunda cópia nem mudar o destino da entrega.
            if answer and not client_id and self.outbox.delivery(receipt.client_id):
                return "delivering", ""
            return state, answer
