"""Retomada independente. Uma conta explicitamente escolhida e um executor a cada vez."""

import asyncio
from copy import copy
import logging
import time
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass, replace
from pathlib import Path

from core.command_names import command_ref
from core.conversation_routes import (
    authorize_project, choices, verify_identity, verify_route,
)
from core.conversation_lock import ClientCheckError, ConversationBusy, writer_in_use
from core.conversation_rpc import (
    check_handoff, conversation_connection, history_stamp, interrupted_stamp, native_connection, original_file,
)
from core.desktop import Desktop, check_visible, revision
from core.desktop_rpc import DesktopError
from core.consumption import observed
from core.limit_display import order_key
from core.usage_profiles import checked_limits, registration_lock, scope_for
from core.telegram_settings import EXCLUSIVE, exclusive_chats, exclusive_key, switch_enabled
from core.usage_rpc import EventError, profile_connection

logger = logging.getLogger(__name__)


@dataclass(frozen=True, repr=False)
class ExecutionIdentity:
    number: int
    active: str
    session: str
    workspace_type: str | None

    @property
    def stamp(self):
        return self.active, self.session


@dataclass
class _Executor:
    running: tuple | None = None
    phase: str = 'checking'
    meter: object = None
    emit: object = None


class PreparationError(DesktopError):
    """Falha comprovada antes da tentativa de turn/start."""


class AccountDesktop(Desktop):
    """Sem seleção, conserva a leitura local. Nenhum envio volta para a fila por engano."""

    def __init__(self, *args, worker=conversation_connection, handoff=check_handoff, **kwargs):
        super().__init__(*args, **kwargs)
        self.worker, self.handoff = worker, handoff
        self.route = self.session = None
        self._executor = _Executor()
        self.before_turn = None
        self.topic_origin = None
        self.native_topic = None
        self.desktop_mode = None

    @property
    def running(self):
        return self._executor.running

    def topic_session(self, before_turn):
        """Seleção independente, com o mesmo executor, mutex e recibos do privado."""
        session = copy(self)
        session.route = session.session = session.selected = None
        session.before_turn = before_turn
        session.topic_origin = None
        session.native_topic = None
        session.desktop_mode = None
        return session

    def configure_topic(self, row):
        """A preferência assinada só escolhe o transporte. Não concede acesso."""
        self.topic_origin = row.get("origin")
        self.native_topic = row.get("native_topic")
        self.desktop_mode = row.get("desktop_mode")
        if "desktop_mode" in row:
            mode = self.desktop_mode
            if (not isinstance(mode, dict) or not mode.get("session") or not mode.get("fork")
                    or row.get("priority") or row.get("exhausted")):
                raise DesktopError(f"Modo incompatível. Confira {command_ref('mode')}.")
            marker = dict(tid=row["saved"]["thread_id"], fork=mode["fork"])
            if self.native_topic is not None and self.native_topic != marker:
                raise DesktopError(f"Origem alterada. Confira {command_ref('mode')}.")
            self.native_topic = marker

    def routes(self, owner):
        return choices(self.gate, owner, self.project)

    def exclusive(self, owner, tid, *, enforce=False):
        bindings = exclusive_chats(self.gate, owner, scope_for(self.gate, owner))
        if not tid or tid not in bindings.values():
            return False
        if enforce:
            if not self.route or bindings.get(exclusive_key(self.route)) != tid:
                raise DesktopError(EXCLUSIVE)
            self._check(owner, self.route)
        return True

    async def topic_candidates(self, owner, query="", cursor=None, *, since=None):
        # Uma conversa exclusiva só é publicada pela escolha explícita do proprietário.
        rows, cursor = await super().topic_candidates(owner, query, cursor, since=since)
        locked = set(exclusive_chats(self.gate, owner, scope_for(self.gate, owner)).values())
        return [row for row in rows if row[0] not in locked], cursor

    def _check(self, owner, route):
        if not self.allow_input:
            raise DesktopError("Entrada desabilitada no PC.")
        verify_route(self.gate, owner, self.project, route)
        if route != self.route or not self.session:
            raise DesktopError(f"Selecione a conta novamente em {command_ref('accounts')}.")

    async def permission(self, owner, route, grant):
        if self._lock.locked():
            raise DesktopError("Há outra operação em andamento. Aguarde a conclusão.")
        async with self._lock:
            if self.running or (self.outbox.busy() and not (grant and self.outbox.owned_by(route.tag))):
                raise DesktopError("Conclua o envio pendente com /status.")
            await authorize_project(self.gate, owner, self.project, route, grant=grant)
            if self.route == route:
                self.route = self.session = None

    async def choose(self, owner, route, *, thread_id=None):
        if self._lock.locked():
            raise DesktopError("Conclua a confirmação no PC antes de escolher outra conta.")
        async with self._lock:
            # Uma seleção sem destino continua protegida contra troca global acidental.
            pending = self.outbox.pending(thread_id) if thread_id else None
            conflict = (pending is not None and pending.owner != route.tag if thread_id
                        else not self.outbox.owned_by(route.tag))
            if self.running or conflict:
                raise DesktopError("Conclua o envio na conta anterior. Use /status.")
            verify_route(self.gate, owner, self.project, route)
            async with asyncio.timeout(25), profile_connection(route.profile_id) as rpc:
                identity = await verify_identity(rpc, self.gate, owner, route)
            verify_route(self.gate, owner, self.project, route)
            self.route, self.session = route, identity.session

    async def _quota(self, owner, route, now):
        verify_route(self.gate, owner, self.project, route)
        async with asyncio.timeout(12), profile_connection(route.profile_id) as rpc:
            identity = await verify_identity(rpc, self.gate, owner, route)
            data = await checked_limits(rpc, self.gate, owner, route.scope, route.tag, identity, details=True)
        verify_route(self.gate, owner, self.project, route)
        return identity.session, observed(self.gate, owner, route.scope, route.tag, data, now)

    async def _candidates(self, owner, source, now, *, slots=4):
        slots = asyncio.Semaphore(slots)

        limits, sessions = {}, {}

        async def inspect(row):
            try:
                async with slots:
                    sessions[row.tag], limits[row.tag] = await self._quota(owner, row, now)
            except (DesktopError, TimeoutError, OSError, ValueError, TypeError, KeyError):
                return

        rows = self.routes(owner)
        await asyncio.gather(*(inspect(row) for row in rows if row.granted and row.tag != source.tag))
        return [(row, sessions[row.tag], limits[row.tag]) for row in self.ranked_alternatives(rows, source, limits)]

    @staticmethod
    def ranked_alternatives(rows, source, limits):
        eligible = (row for row in rows if row.granted and (source is None or row.tag != source.tag)
                    and row.tag in limits and limits[row.tag].eligible)
        return sorted(eligible, key=lambda row: (order_key(row.name, limits[row.tag], True), row.number))

    async def replacement(self, owner, expected, *, after_reply=False, priority=False, exhausted=False, follow=False):
        """Preparar uma alternativa isolada, sem trocar a seleção durante as consultas."""
        source = self.route
        if source and self.exclusive(owner, expected.thread_id, enforce=True):
            if priority:
                raise DesktopError(EXCLUSIVE)
            return None
        if follow and (not source or (self.native_topic and not self.isolated_topics)):
            raise DesktopError("Conta global indisponível para esta conversa.")
        if (self.native_topic and not self.isolated_topics) or not source or not (priority or exhausted or follow or switch_enabled(
                self.gate, owner, source.scope, source.project_key)):
            return None
        self._check(owner, source)
        if (self._lock.locked() or self.running or self.outbox.pending(expected.thread_id)
                or expected.stamp != (source.tag, self.session)):
            raise DesktopError("Seleção alterada ou envio pendente. Confira /status.")
        now = time.time()
        if follow:
            from core.conversation_routes import global_route
            session = self.session
            target = global_route(self, owner)
            if target == source:
                return None
            login, limits = await self._quota(owner, target, now)
            if not limits.eligible:
                raise DesktopError("Conta global sem saldo confirmado. Nada enviado.")
            candidates = [(target, login, limits)]
        elif priority:
            # Neste modo ambas as consultas são obrigatórias. Manter até quatro perfis simultâneos.
            alternatives = asyncio.create_task(self._candidates(owner, source, now, slots=3))
            try:
                session, current = await self._quota(owner, source, now)
                candidates = await alternatives
            finally:
                if not alternatives.done():
                    alternatives.cancel()
                await asyncio.gather(alternatives, return_exceptions=True)
        else:
            session, current = await self._quota(owner, source, now)
        if session != self.session:
            raise DesktopError(f"A sessão mudou. Confira {command_ref('accounts')}.")
        if not priority and not follow:
            if 0 not in current.remaining[:2] and not current.frozen:
                return None
            candidates = await self._candidates(owner, source, now)
        # A mesma referência de tempo evita trocar por diferenças de latência entre perfis.
        if priority and not follow and current.eligible:
            from core.prompt_usage import recent_account
            recent = recent_account(self, owner, expected, source.scope, now)
            current_key = (order_key(source.name, current, True), source.number)
            candidates = [(row, login, status) for row, login, status in candidates
                          if (order_key(row.name, status, True), row.number) < current_key
                          and not (recent == source.tag and status.priority == current.priority)]
        if after_reply and candidates:
            expected, _, _, _ = await self.history(owner, expected.thread_id, previous=expected, structured=True)
        for row, login, limits in candidates:
            # Nenhum outro painel pode observar uma conta provisória.
            probe = self.topic_session(None)
            probe.topic_origin = self.topic_origin
            probe.native_topic = self.native_topic
            probe.route, probe.session = row, login
            try:
                view, title, _, _ = await probe.history(owner, expected.thread_id, previous=expected, structured=True)
            except (DesktopError, OSError, ValueError, KeyError):
                continue
            if (view.method != "turn/start" or view.availability != "available"
                    or replace(view, stamp=expected.stamp, number=expected.number,
                               workspace_type=expected.workspace_type) != expected):
                continue
            self._check(owner, source)
            verify_route(self.gate, owner, self.project, row)
            if (self.session != session or self._lock.locked() or self.running or self.outbox.pending(expected.thread_id)
                    or (not priority and not exhausted and not follow and not switch_enabled(self.gate, owner, source.scope, source.project_key))):
                raise DesktopError("A seleção mudou. Confira /status.")
            if follow:
                if global_route(self, owner) != row:
                    raise DesktopError("Conta global alterada. Confira a conversa.")
                return row, view, " ".join(title.split()), limits.remaining, "global"
            reason = "reservado" if current.frozen else "semanal" if current.remaining[1] == 0 else "de 5h"
            return row, view, " ".join(title.split()), limits.remaining, "priority" if priority else reason
        if follow:
            raise DesktopError("Conta global sem acesso confirmado ao histórico original. Nada enviado.")
        if current.frozen:
            from core.weekly_reserve import BLOCK
            raise DesktopError(BLOCK)
        if priority:
            self._check(owner, source)
            if self.session != session or self._lock.locked() or self.running or self.outbox.pending(expected.thread_id):
                raise DesktopError("A seleção mudou. Confira /status.")
            if current.eligible:
                return None
            raise DesktopError(f"Nenhuma conta autorizada com saldo e acesso verificados. Nada enviado. Confira {command_ref('usage')}.")
        raise DesktopError("Limite atingido. Nenhuma outra conta autorizada com saldo e acesso "
                           f"à conversa livre foi confirmada. Confira {command_ref('accounts')}.")

    @property
    def isolated_topics(self):
        return not self.desktop_mode and self.worker is conversation_connection

    def _channel(self, route, channel=None, *, managed=False):
        if self.desktop_mode:
            return native_connection(self.native_topic["tid"], channel, project=self.project)
        if self.native_topic and self.isolated_topics:
            return self.worker(route.profile_id, channel, topic=self.native_topic, project=self.project, managed=managed)
        if self.native_topic:
            return native_connection(self.native_topic["tid"], channel) if channel else native_connection(self.native_topic["tid"])
        if self.isolated_topics:
            return self.worker(route.profile_id, channel, project=self.project, managed=managed)
        return self.worker(route.profile_id, channel) if channel else self.worker(route.profile_id)

    def _native_stamp(self, thread, rpc):
        import hashlib
        marker = self.native_topic
        if (thread["id"] != marker["tid"] or thread.get("archived")
                or hashlib.sha256((thread.get("forkedFromId") or "").encode()).hexdigest() != marker["fork"]):
            raise DesktopError("A origem da conversa mudou.")
        return (None if self.isolated_topics else rpc.native_session), history_stamp(thread, reading=True)

    async def _check_native(self, rpc, owner, route):
        if rpc.native_tid != self.native_topic["tid"]:
            raise DesktopError("Executor de outro tópico.")
        if self.isolated_topics:
            # Durante uma aprovação, o leitor do turno já está consumindo o stdio.
            if rpc.started:
                async with profile_connection(route.profile_id) as login:
                    active = await verify_identity(login, self.gate, owner, route)
            else:
                active = await verify_identity(rpc, self.gate, owner, route)
            if not rpc.isolated or active.session != self.session or rpc.native_session != active.session:
                raise DesktopError("Sessão do tópico alterada.")
            return
        async with self.connector(allow_input=False) as proxy:
            active = await verify_identity(proxy, self.gate, owner, route)
        if (active.session != rpc.native_session
                or self.desktop_mode and active.session != self.desktop_mode["session"]):
            raise DesktopError(f"Sessão do Desktop alterada. Confira a conta e use {command_ref('mode')}.")

    async def _bound(self, rpc, owner, route, *, quota=False):
        self._check(owner, route)
        identity = await verify_identity(rpc, self.gate, owner, route, quota=quota)
        if self.native_topic:
            if self.desktop_mode and (rpc.isolated or not rpc.integrated):
                raise DesktopError("Executor diferente do modo escolhido.")
            if getattr(rpc, "native_session", identity.session) != identity.session:
                raise DesktopError("A sessão nativa mudou.")
            rpc.native_session = identity.session
            await self._check_native(rpc, owner, route)
            # A autorização assinada do tópico continua vinculada à sessão isolada.
            if not self.isolated_topics:
                async with profile_connection(route.profile_id) as isolated:
                    identity = await verify_identity(isolated, self.gate, owner, route)
        self._check(owner, route)
        if identity.session != self.session:
            raise DesktopError(f"O login mudou. Selecione a conta novamente em {command_ref('accounts')}.")
        return ExecutionIdentity(route.number, route.tag, identity.session, identity.workspace_type)

    @asynccontextmanager
    async def _connection(self, user_id, writing=False):
        if writing:
            raise DesktopError("Use a confirmação de envio da conta selecionada.")
        if self.running:
            raise DesktopError("Execução em andamento. Aguarde o encerramento e consulte /status.")
        route = self.route
        if not route:
            async with super()._connection(user_id) as pair:
                yield pair
            return
        self._check(user_id, route)
        async with asyncio.timeout(40), self._channel(route) as rpc:
            account = await self._bound(rpc, user_id, route)
            yield rpc, account
            await self._bound(rpc, user_id, route)

    def _empty_topic(self, thread):
        if (not self.route or not self.topic_origin or thread["id"] != self.topic_origin
                or thread.get("sessionId") != self.topic_origin or not self._in_scope(thread)
                or thread.get("archived")):
            return False
        original_file(thread, Path.home() / ".codex")
        return True

    async def _visible(self, rpc, tid, *, archived=False):
        # O Codex omite sessões sem turnos de thread/list. A exceção exige a origem
        # assinada deste tópico e só vale enquanto não há uma única mensagem.
        if self.topic_origin == tid and not archived:
            thread, turn, _ = await self._read(rpc, tid, full=False)
            from core.desktop import EmptyTopic
            if isinstance(turn, EmptyTopic):
                rpc.empty_origin = tid
                return
        await super()._visible(rpc, tid, archived=archived)

    async def create_topic(self, owner, name, reserve, guard, *, exclusive=False):
        check_visible(name)
        if self._lock.locked() or self.running or self.outbox.busy() or not self.route:
            raise DesktopError("Aguarde a conclusão da operação em andamento.")
        async with self._lock, self._connection(owner):
            # O perfil nativo cria o arquivo original. O perfil isolado só executa
            # depois da confirmação individual, com a trava e o recibo normais.
            await guard()
            self._check(owner, self.route)
            async with self.connector(allow_input=True) as client:
                if exclusive:
                    from core.telegram_settings import reserve_exclusive
                    from core.security import policy
                    self._check(owner, self.route)
                    policy.require()
                    reserve_exclusive(self.gate, owner, self.route, None)
                self.topic_origin = await client.create_topic_thread(self.project, name, reserve)
        return self.topic_origin

    async def rename_exclusive(self, owner, tid):
        route = self.route

        def guard():
            if (self.running or self.outbox.busy() or not self.exclusive(owner, tid, enforce=True)
                    or self.route != route or not any(r == route and r.name == route.name for r in self.routes(owner))):
                raise DesktopError(EXCLUSIVE)

        guard()
        if self._lock.locked():
            raise DesktopError("Aguarde o fim da operação atual.")
        async with self._lock:
            view, name, _, _ = await self.history(owner, tid, structured=True)
            if view.availability != "available":
                raise DesktopError("Aguarde a liberação da conversa para sincronizar o apelido.")
            if name != route.name:
                async with self.connector(allow_input=True) as client:
                    await client.rename_exclusive(self.project, tid, route.name, guard)
                view, name, _, _ = await self.history(owner, tid, previous=view, structured=True)
            guard()
            if name != route.name:
                raise DesktopError("Sincronização do título pendente.")
            return view

    async def _latest_view(self, rpc, thread, view):
        # Executar na mesma conexão, dentro das verificações de identidade do histórico.
        # notLoaded só descreve este servidor. Outra janela pode deter a trava.
        state = "unknown"
        locked = False
        if view.status[0] == "active" or view.status[1] == "inProgress":
            state = "busy"
        else:
            try:
                locked = await asyncio.to_thread(writer_in_use, view.thread_id)
                if locked or view.status[0] == "idle":
                    state = "busy"
                elif view.method and view.status in (("notLoaded", "completed"), ("notLoaded", "interrupted")):
                    if view.status[1] == "interrupted":
                        view = replace(view, abort_stamp=interrupted_stamp(
                            thread, view.turn_id, reading=bool(self.native_topic)))
                    if self.native_topic:
                        view = replace(view, native_revision=self._native_stamp(thread, rpc))
                    else:
                        original_file(thread, Path.home() / ".codex")
                    queue = await rpc.call("thread/queue/list", {"threadId": view.thread_id, "limit": 1})
                    if isinstance(queue, dict) and isinstance(queue.get("data"), list):
                        state = "busy" if queue["data"] or queue.get("nextCursor") else "available"
            except (DesktopError, OSError):
                # Preservar a leitura, sem liberar o rascunho se a consulta falhar.
                logger.info("Disponibilidade da conversa não confirmada.")
        method = "turn/start" if self.route and state == "available" else None
        return replace(view, method=method, availability=state, writer_locked=locked and bool(view.method))

    async def history(self, user_id, thread_id, cursor=None, *, previous=None, structured=False):
        route = self.route
        locked = self.exclusive(user_id, thread_id, enforce=True)
        if locked:
            self.topic_origin = thread_id
        view, name, body, older = await super().history(user_id, thread_id, cursor,
                                                       previous=previous, structured=structured)
        if locked and (view.thread_id != thread_id or view.session != thread_id):
            raise DesktopError(EXCLUSIVE)
        if route != self.route:
            raise DesktopError(f"Seleção alterada. Use {command_ref('refresh')}.")
        if route:
            from core.prompt_usage import choice
            view = replace(view, preference=choice(self, user_id, view, route.scope))
            if self.desktop_mode and view.method == "turn/start":
                from core.project_access import mode
                view = replace(view, desktop_access=mode(self))
        return view, name, body, older

    async def _check_head(self, rpc, owner, route, expected, *, resumed=False, quota=False):
        tid = expected.thread_id
        if self.exclusive(owner, tid, enforce=True) and expected.session != tid:
            raise DesktopError(EXCLUSIVE)
        account = await self._bound(rpc, owner, route, quota=quota)
        if not resumed:
            await self._visible(rpc, tid)
        thread, turn, _ = await self._read(rpc, tid, full=False)
        interrupted = expected.status[1] == "interrupted"
        current = revision(thread, turn, account, resumed_interruption=resumed and interrupted)
        if interrupted:
            current = replace(current, abort_stamp=interrupted_stamp(
                thread, current.turn_id, reading=bool(self.native_topic)))
        if self.native_topic:
            current = replace(current, native_revision=self._native_stamp(thread, rpc))
        if resumed:
            # Antes da trava, exigir updatedAt exato. Depois, confirmar o mesmo
            # arquivo sob exclusão, além do turno, estado, sessão e conta.
            current = replace(current, updated=rpc.verified_update(thread))
        state = ("idle" if resumed else "notLoaded", expected.status[1])
        if (not current.method or current.status != state
                or replace(current, method="turn/start", status=expected.status) != expected):
            raise DesktopError(f"A conversa ou a conta mudou. Use {command_ref('refresh')} antes de confirmar.")
        queue = await rpc.call("thread/queue/list", {"threadId": tid, "limit": 1})
        if queue.get("data") != [] or queue.get("nextCursor"):
            raise DesktopError("Há uma mensagem na fila original ou a consulta foi incompleta. Confira o PC.")
        return thread

    async def send(self, user_id, expected, text, *, review=None, ticket=None):
        if (expected.method != "turn/start"
                or expected.status not in (("notLoaded", "completed"), ("notLoaded", "interrupted"))
                or (expected.status[1] == "interrupted" and not expected.abort_stamp)
                or not text.strip() or not self.route):
            raise DesktopError(f"Selecione uma conta em {command_ref('accounts')} e abra o turno mais recente.")
        check_visible(text)
        if self._lock.locked():
            raise DesktopError(f"Outra operação está em andamento. Use {command_ref('refresh')} depois de concluí-la.")
        async with self._lock:
            self._check(user_id, self.route)
            if self.running or self.outbox.pending(expected.thread_id):
                raise DesktopError("Já há uma mensagem em acompanhamento. Consulte /status.")
            if self.exclusive(user_id, expected.thread_id, enforce=True) and expected.session != expected.thread_id:
                raise DesktopError(EXCLUSIVE)
            receipt = self.outbox.reserve(expected.thread_id, self.route.tag, ticket=ticket)
            if ticket:
                cid = receipt.client_id
                self.outbox.live[cid] = asyncio.current_task()
                asyncio.current_task().add_done_callback(lambda _: self.outbox.live.pop(cid, None))
            self._executor.phase = "checking"
            self._executor.detail = "Verificando o Codex e a trava da conversa."
            accepted = asyncio.get_running_loop().create_future()
            task = asyncio.create_task(self._execute(user_id, self.route, expected, text, receipt, accepted, review))
            self._executor.running = (receipt, task)
        try:
            return await accepted
        except asyncio.CancelledError:
            task.cancel()
            raise

    @asynccontextmanager
    async def _turn_channel(self, owner, route, expected, review, client_id):
        from core.project_access import Execution
        from core.project_channel import Channel
        run = Execution(self, owner, route, expected, review, client_id)
        if self.desktop_mode and run.level != expected.desktop_access:
            raise DesktopError(f"Permissões do projeto alteradas. Confira {command_ref('refresh')} antes de confirmar.")
        if not run.level:
            async with self._channel(route, managed=not self.desktop_mode) as rpc:
                yield rpc, None
            return
        async with Channel(run) as channel:
            connection = self._channel(route, channel)
            async with connection as rpc:
                try:
                    yield rpc, run
                finally:
                    run.rpc = None

    def _check_private_global(self, owner, route, expected):
        from core.telegram_settings import preferences, priority_thread
        from core.conversation_routes import global_route
        if self.before_turn or not preferences(self.gate, owner, route.scope).get("global_threads"):
            return
        tree = self.gate.usage_catalog_proof(owner, "selection:v1:tree:" + route.scope,
                                             (expected.session, expected.provider))
        saved = dict(thread_id=expected.thread_id, tree=tree)
        if (priority_thread(self.gate, owner, route.scope, route.project_key, saved, follow=True)
                and global_route(self, owner) != route):
            raise DesktopError("Conta global alterada. Revise o envio.")

    async def _execute(self, owner, route, expected, text, receipt, accepted, review):
        from core.prompt_usage import Meter, catalog, choice, save_meter, store, week
        meter = None
        attempted = False
        tid = receipt.thread_id
        try:
            with registration_lock():
                self._check(owner, route)
                async with (self._turn_channel(owner, route, expected, review, receipt.client_id) as (rpc, run),
                            AsyncExitStack() as clients):
                    # A primeira verificação pode ler várias instalações do Codex.
                    # Ela ocorre antes da retomada e não consome o prazo de envio.
                    try:
                        async with asyncio.timeout(300):
                            await self.handoff(tid, rpc)
                            # O PC pode reassumir a conversa depois da liberação. Recusar
                            # antes de preparar o perfil, sem substituir a trava de resume.
                            if await asyncio.to_thread(writer_in_use, tid):
                                raise ConversationBusy()
                    except TimeoutError:
                        raise DesktopError("A verificação do Codex demorou demais. Nada enviado. "
                                           f"Use {command_ref('refresh')} para conferir o último turno.") from None
                    async with asyncio.timeout(65):
                        self._executor.detail = "Conferindo conta, limites e histórico original."
                        thread = await self._check_head(rpc, owner, route, expected, quota=True)
                        if self.before_turn:
                            await self.before_turn()
                        self._check_private_global(owner, route, expected)
                        pref = choice(self, owner, expected, route.scope)
                        if pref != expected.preference:
                            raise DesktopError("Modelo alterado. Atualize a conversa antes de confirmar.")
                        if pref and pref[:2] not in await catalog(rpc):
                            raise DesktopError(f"Modelo ou esforço indisponível nesta conta. Use {command_ref('model')}.")
                        cli = None
                        if not run and self.isolated_topics and rpc.cli_executable:
                            from core.managed_cli import managed_cli
                            cli = rpc.cli = await clients.enter_async_context(
                                managed_cli(rpc.cli_executable, tid, text))
                            text = await cli.resume(rpc, thread, self.project, text)
                        else:
                            await rpc.resume(thread, self.project)
                        if cli or run or self.desktop_mode:
                            servers = await rpc._request("mcpServerStatus/list", {})
                            rows = servers["data"]
                            if (servers.get("nextCursor") or (not run and rows != [])
                                    or run and (len(rows) != 1 or rows[0]["name"] != "telecode"
                                                or set(rows[0]["tools"]) != {"project"})):
                                raise DesktopError("Ferramentas não confirmadas. Confira o modo no PC.")
                        await self.handoff(tid, rpc)
                        self._executor.detail = "Validando a sessão retomada e as permissões."
                        await self._check_head(rpc, owner, route, expected, resumed=True)
                        self._check(owner, route)
                        if self.before_turn:
                            await self.before_turn()
                        self._check_private_global(owner, route, expected)
                        if pref != choice(self, owner, expected, route.scope):
                            raise DesktopError(f"Modelo alterado. Use {command_ref('refresh')}.")
                        from core.prompt_usage import effective_pair, recent_account
                        original = (thread.get("model"), thread.get("reasoningEffort"))
                        if original != expected.model_pair and not pref:
                            raise DesktopError("Modelo ou esforço mudou. Atualize a conversa antes de enviar.")
                        pair, origin = await effective_pair(rpc, original, pref)
                        rpc.turn_options = (dict(model=pair[0], effort=pair[1])
                                            if pref or pair != getattr(rpc, "defaults", pair) else {})
                        from core.telegram_settings import preferences
                        from core.live_progress import LiveProgress
                        from core.security import policy
                        settings = preferences(self.gate, owner, route.scope)
                        enabled = settings.get("monitor", True)
                        meter = Meter(receipt.client_id, tid, pair,
                                      self._executor.emit if enabled else None)
                        last_tag = recent_account(self, owner, expected, route.scope, time.time())
                        meter.switched = bool(last_tag and last_tag != route.tag)
                        meter.origin = origin
                        meter.changed = bool(all(original) and pair != original)
                        meter.live = enabled
                        if enabled:
                            meter.progress = LiveProgress(not policy.level and settings.get("live_summaries", True))
                        self._executor.meter = rpc.meter = meter
                        if self.native_topic:
                            await self._check_native(rpc, owner, route)
                        rpc.verify_writer(tid)
                        # A sessão pode vencer durante a retomada. Uma recusa local
                        # ainda não é tentativa de envio e deve liberar o recibo.
                        policy.require()
                        self.exclusive(owner, tid, enforce=True)
                        if cli:
                            cli.check()
                        if cli or self.desktop_mode:
                            from core.project_access import mode
                            if mode(self) != (0 if cli else expected.desktop_access):
                                raise DesktopError(f"Permissões do projeto alteradas. Use {command_ref('refresh')}.")
                        self._executor.detail = "Aguardando a confirmação do Codex."
                        self._executor.phase = 'sending'
                        attempted = True
                        turn_id = await rpc.start_turn(tid, receipt.client_id, text)
                        if run:
                            run.rpc = rpc
                        self.outbox.mark(receipt, "running")
                        self.outbox.timing(receipt.client_id)
                        self._executor.phase = "running"
                        accepted.set_result(receipt.client_id)
                        meter.publish()
                        if pref and pref[2] == "once":
                            with store(self, owner, expected, route.scope) as state:
                                if state.get("once") == list(pref):
                                    state.pop("once")
                    async with asyncio.timeout(900) as turn_timeout:
                        if run:
                            run.turn_timeout = turn_timeout
                        try:
                            try:
                                await self._watch(rpc, turn_id, owner, route, tid)
                                self.outbox.timing(receipt.client_id, completed=True)
                            except (Exception, asyncio.CancelledError) as failure:
                                # Apenas uma etapa enumerada. Não persistir mensagens do transporte.
                                stage = "cancelled" if isinstance(failure, asyncio.CancelledError) else rpc.check_stage
                                if getattr(rpc, "session_changed", False) is True:
                                    stage = "session"
                                if stage == "events" and isinstance(failure, EventError):
                                    policy.record(failure.stage)
                                    self.outbox.mark(receipt, failure.stage)
                                elif stage in ("clients", "writer", "proxy", "identity", "events", "cancelled", "session"):
                                    if stage == "clients" and isinstance(failure, ClientCheckError):
                                        stage = failure.stage
                                    self.outbox.mark(receipt, stage)
                                raise
                        finally:
                            if run:
                                run.rpc = None
                        await self._bound(rpc, owner, route)
                        if cli:
                            await cli.finish(rpc, rpc.terminal_event)
                    if meter.previous and getattr(rpc, "week_before", None) and receipt.client_id in self.outbox.live:
                        meter.pending_week = (rpc.week_before, expected, route, turn_id)
                    elif meter.previous and getattr(rpc, "week_before", None):
                        try:
                            before, reset = rpc.week_before
                            async with asyncio.timeout(6):
                                identity = await verify_identity(rpc, self.gate, owner, route)
                                data = await checked_limits(rpc, self.gate, owner, route.scope, route.tag, identity)
                            after, end = week(data)
                            if reset and reset == end and None not in (before, after) and before >= after:
                                meter.delta = before - after
                        except Exception:
                            logger.info("Sem comparação semanal para o turno.")
                    if meter.previous:
                        try:
                            save_meter(self, owner, expected, route, meter, turn_id)
                        except Exception:
                            logger.warning("Medição local indisponível.")
                    from core.token_history import note_turn
                    await asyncio.to_thread(note_turn, self.gate, owner, route, tid, turn_id)
        except Exception as exc:
            if isinstance(exc, ConversationBusy) and not attempted:
                logger.info("Envio recusado por conversa em uso.")
            else:
                logger.warning("Execução de conversa interrompida (%s)", type(exc).__name__)
            if not accepted.done():
                if attempted:
                    error = DesktopError("Envio sem confirmação. Confira /status antes de repetir.")
                elif isinstance(exc, ConversationBusy):
                    error = exc
                elif isinstance(exc, ClientCheckError):
                    error = PreparationError(exc.diagnostic())
                elif isinstance(exc, DesktopError):
                    error = PreparationError(str(exc))
                elif isinstance(exc, TimeoutError):
                    error = PreparationError("Tempo esgotado ao preparar a sessão. Nada enviado.")
                else:
                    error = PreparationError("Não foi possível preparar a sessão de conversa no PC.")
                accepted.set_exception(error)
        finally:
            if meter and attempted:
                meter.publish(True)
            if not attempted:
                self.outbox.finish(receipt)
            if not accepted.done():
                accepted.cancel()
            self._executor.running = None

    async def finish_metrics(self, owner, meter):
        """A comparação de cota é opcional e não deve atrasar a resposta."""
        pending = getattr(meter, "pending_week", None)
        if not pending or self.running:
            return
        meter.pending_week = None
        (before, reset), view, route, turn = pending
        from core.prompt_usage import save_meter, week
        try:
            self._check(owner, route)
            if view.stamp != (route.tag, self.session):
                return
            async with asyncio.timeout(6), profile_connection(route.profile_id) as rpc:
                identity = await verify_identity(rpc, self.gate, owner, route)
                if identity.session != self.session:
                    return
                data = await checked_limits(rpc, self.gate, owner, route.scope, route.tag, identity)
            self._check(owner, route)
            after, end = week(data)
            if (not self.running and view.stamp == (route.tag, self.session) and reset and reset == end
                    and None not in (before, after) and before >= after):
                meter.delta = before - after
                save_meter(self, owner, view, route, meter, turn)
        except Exception:
            logger.info("Sem comparação semanal para o turno.")

    async def _watch(self, rpc, turn_id, owner, route, tid):
        rpc.check_stage = "events"
        pending = asyncio.create_task(rpc.completed(turn_id))
        try:
            while True:
                if (await asyncio.wait([pending], timeout=5))[0]:
                    return await pending
                rpc.check_stage = "identity"
                self._check(owner, route)
                await self.handoff(tid, rpc)
                rpc.check_stage = "events"
        finally:
            if not pending.done():
                pending.cancel()
            await asyncio.gather(pending, return_exceptions=True)

    async def status(self, user_id, tid, client_id=None, *, expected=None):
        if self.running and self.running[0].thread_id == tid:
            self._check(user_id, self.route)
            return (self._executor.phase, "") if client_id in (None, self.running[0].client_id) else ("none", "")
        if expected and self.exclusive(user_id, tid, enforce=True) and expected.session != tid:
            raise DesktopError(EXCLUSIVE)
        state, answer = await super().status(user_id, tid, client_id, expected=expected)
        if state != "uncertain" or self.running:
            return state, answer
        # Só o executor que recebeu turn/start pode comprovar uma interrupção.
        receipt = self.outbox.pending(tid)
        if receipt and (not client_id or receipt.client_id == client_id):
            if await self.recover_interruption(user_id, receipt):
                return "interrupted", ""
        return state, answer

    async def recover_interruption(self, owner, receipt):
        if self.running or not receipt.accepted or self.outbox.pending(receipt.thread_id) != receipt:
            return False
        try:
            async with asyncio.timeout(60):
                view, *_ = await self.history(owner, receipt.thread_id)
                if view.status != ("notLoaded", "interrupted"):
                    return False
                proof = await self.review_receipt(owner, view, receipt)
                await self.review_receipt(owner, view, receipt, confirm=proof, automatic=True)
        except (DesktopError, OSError, TimeoutError):
            return False
        return True

    async def review_receipt(self, owner, view, receipt, *, confirm=None, automatic=False):
        """Revalida o envio exato. A confirmação consome só o recibo local."""
        from core.security import policy
        error = "O recibo, a conta ou a conversa mudou. Confira /status."
        tid = view.thread_id
        route = self.route
        # Um envio sem confirmação de recebimento não autoriza retomar o último pedido.
        missing = receipt.state == "unknown" and view.status == ("notLoaded", "completed")

        def stamp(thread):
            if missing:
                return history_stamp(thread, reading=bool(self.native_topic))
            return interrupted_stamp(thread, view.turn_id, reading=bool(self.native_topic))

        async with self._lock:
            policy.require()
            if (self.running or not route or receipt.owner != route.tag or self.outbox.pending(tid) != receipt
                    or view.stamp != (route.tag, self.session)
                    or (self.exclusive(owner, tid, enforce=True) and view.session != tid)):
                raise DesktopError(error)
            async with self._connection(owner) as (rpc, account):
                await self._visible(rpc, tid)
                thread, turn, _ = await self._read(rpc, tid)
                current = revision(thread, turn, account)
                if ((not missing and current.status != ("notLoaded", "interrupted")) or not current.method
                        or replace(current, method=None) != view or turn.get("itemsView") != "full"
                        or thread.get("archived") or account.active != receipt.owner):
                    raise DesktopError(error)
                if self.native_topic:
                    self._native_stamp(thread, rpc)
                users = [item for item in turn["items"] if item.get("type") == "userMessage"]
                if missing:
                    if any(i.get("clientId") == receipt.client_id for i in users):
                        raise DesktopError(error)
                elif (len(users) != 1 or users[0].get("clientId") != receipt.client_id
                        or any(i.get("type") == "agentMessage" and i.get("phase") in (None, "final_answer")
                               and i.get("text") for i in turn["items"])):
                    raise DesktopError(error)
                queue = await rpc.call("thread/queue/list", {"threadId": tid, "limit": 1})
                if queue.get("data") != [] or queue.get("nextCursor"):
                    raise DesktopError("Há uma fila ou a consulta está incompleta. Aguarde e use /status.")
                proof = stamp(thread)
            if self.before_turn:
                await self.before_turn()
            policy.require()
            self._check(owner, route)
            locked = writer_in_use(tid)
            if automatic and (missing or confirm is None or not receipt.accepted):
                raise DesktopError(error)
            if locked:
                if missing:
                    raise ConversationBusy()
                from core.conversation_release import check_idle_receipt
                await asyncio.to_thread(check_idle_receipt, tid, proof[0])
            elif automatic:
                from core.conversation_release import check_idle_receipt
                await asyncio.to_thread(check_idle_receipt, tid, proof[0], locked=False)
            if locked or automatic:
                policy.require()
                self._check(owner, route)
            if (self.running or view.stamp != (route.tag, self.session) or self.outbox.pending(tid) != receipt
                    or writer_in_use(tid) != locked or stamp(thread) != proof):
                raise DesktopError(error)
            if confirm is not None:
                if confirm != proof:
                    raise DesktopError(error)
                self.outbox.finish_review(receipt)
            return proof

    async def acknowledge(self, user_id, tid, client_id):
        if self.running:
            raise DesktopError("Aguarde o encerramento da execução atual.")
        receipt = self.outbox.pending(tid)
        if receipt and receipt.client_id == client_id and self.route:
            view, *_ = await self.history(user_id, tid)
            if view.status[1] == "interrupted":
                raise DesktopError("O estado mudou. Verifique a interrupção em /status antes de encerrar.")
            if writer_in_use(tid):
                raise ConversationBusy()
        await super().acknowledge(user_id, tid, client_id)

    async def stop_worker(self):
        if self.running:
            task = self.running[1]
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        self.route = self.session = self.selected = None
