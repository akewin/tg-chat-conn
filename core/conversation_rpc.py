"""Sessão de conversa efêmera no perfil escolhido. Nenhum login ou mudança de conta."""

import asyncio
import hashlib
import json
import re
from contextlib import asynccontextmanager
from pathlib import Path

from core.command_names import command_ref
from core.conversation_lock import ConversationBusy, check_clients, check_writer
from core.desktop_rpc import DesktopError, canonical_id, connect
from core.usage_rpc import EventError, UsageRPC, profile_path, run_profile

PROVIDER = "openai"


async def check_handoff(tid, rpc):
    # O proxy só enxerga suas próprias conversas. A exclusão entre processos
    # cabe à trava nativa de thread/resume, mantida até o encerramento do filho.
    rpc.check_stage = "clients"
    await asyncio.to_thread(check_clients, rpc.process.pid)
    rpc.check_stage = "writer"
    if rpc.bound:
        rpc.verify_writer(tid)
    rpc.check_stage = "proxy"
    control = Path.home() / ".codex/app-server-control/app-server-control.sock"
    if not control.exists():
        return
    async with connect(allow_input=False) as proxy:
        cursor, seen = None, set()
        while True:
            page = await proxy.call("thread/loaded/list", {"cursor": cursor, "limit": 100})
            if tid in page["data"]:
                raise ConversationBusy()
            cursor = page.get("nextCursor")
            if not cursor:
                return
            if cursor in seen:
                raise DesktopError("Não foi possível conferir as conversas carregadas.")
            seen.add(cursor)


def original_file(thread, home, *, reading=False):
    tid = thread["id"]
    path = Path(thread.get("path") or "")
    if (not canonical_id(tid) or not path.is_absolute() or not path.is_file()
            or thread.get("historyMode") != "paginated" or thread.get("attachedToThreadId")
            or thread.get("ephemeral") or thread.get("parentThreadId")
            or thread.get("modelProvider") != PROVIDER
            or not thread.get("sessionId")):
        raise DesktopError("Este histórico não permite execução independente com segurança.")
    # O servidor pode devolver o prefixo de caminho longo do Windows após retomar.
    expected = home / "sessions"
    folders = path.parent.parts[-3:]
    if (len(folders) != 3 or not re.fullmatch(r"\d{4}/\d{2}/\d{2}", "/".join(folders))
            or not path.parents[3].samefile(expected)):
        raise DesktopError("O arquivo da conversa está fora do histórico original.")
    target = expected.joinpath(*folders, path.name)
    if target.resolve() != target or not target.samefile(path):
        raise DesktopError("O arquivo da conversa foi redirecionado.")
    if not path.name.endswith(f"-{tid}.jsonl"):
        # Apenas o leitor nativo aceita o formato segmentado. Nunca ampliar a permissão de escrita.
        match = re.fullmatch(r"rollout-[0-9T-]+-" + re.escape(tid) + r"_([a-f0-9-]{36})\.jsonl", path.name)
        if not reading or not match or not canonical_id(match[1]):
            raise DesktopError("Arquivo de histórico incompatível.")
        with target.open("rb") as stream:
            record = json.loads(stream.readline(1024 * 1024))
        header = record["payload"]
        if (record["type"] != "session_meta" or header["id"] != tid
                or header["session_id"] != thread["sessionId"]):
            raise DesktopError("Origem do histórico divergente.")
    return target


def history_stamp(thread, *, reading=False):
    # O índice e a sessão carregada podem informar updatedAt diferentes.
    # Verificar a revisão do arquivo original sem ler ou duplicar o histórico.
    target = original_file(thread, Path.home() / ".codex", reading=reading)
    info = target.stat()
    return target, info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, thread.get("name")


def interrupted_stamp(thread, turn_id, *, reading=False):
    """Exigir o evento terminal do próprio turno no arquivo canônico, sem ler o texto."""
    error = "O arquivo original ainda não confirma o fim desse turno. Confira /status."
    if not canonical_id(turn_id):
        raise DesktopError(error)
    try:
        stamp = history_stamp(thread, reading=reading)
        with stamp[0].open("rb") as stream:
            stream.seek(max(0, stamp[3] - 8192))
            tail = stream.read(8193)
        event = json.loads(tail.splitlines()[-1])
        payload = event["payload"]
        if (not tail.endswith(b"\n") or event["type"] != "event_msg"
                or payload["type"] != "turn_aborted" or payload["turn_id"] != turn_id
                or payload["reason"] != "interrupted" or history_stamp(thread, reading=reading) != stamp):
            raise DesktopError(error)
        return stamp
    except (OSError, KeyError, ValueError, TypeError, IndexError) as exc:
        raise DesktopError(error) from exc


class MissingHistory(DesktopError):
    """O índice existe, mas o Codex não localizou o histórico do turno."""


class ConversationRPC(UsageRPC):
    """Sem método genérico de escrita. Uma retomada e um turno por processo."""

    isolated = False
    integrated = False
    native_tid = None
    private_reader = False
    recovered_tid = None
    source_thread = None
    bound = None
    started = False
    empty_digest = None
    cli_executable = None
    cli = None

    async def start(self, home):
        self.server_info = await super().start(home)
        self.home = home

    def response_error(self, method, reason):
        if (method == "thread/turns/list" and "invalid" in reason and "history" in reason
                and "missing source rollout" in reason):
            return MissingHistory("O Codex não localizou o histórico original.")
        if method == "thread/resume":
            if "already has an active writer" in reason:
                return ConversationBusy()
            return DesktopError("O Codex recusou a retomada. Verifique a conta de origem e o projeto.")
        return DesktopError("O Codex não confirmou a operação nessa conta.")

    async def call(self, method, params):
        if method == "thread/goal/get" and (
                set(params) != {"threadId"} or not canonical_id(params["threadId"])):
            raise DesktopError("Consulta inválida para esta conversa.")
        if method in ("thread/list", "thread/read", "thread/turns/list", "thread/queue/list", "thread/goal/get"):
            if self.bound and params.get("threadId") != self.bound:
                raise DesktopError("Conversa diferente da retomada.")
            tid = params.get("threadId")
            if self.recovered_tid and tid and tid != self.recovered_tid:
                raise DesktopError("Origem fora da conversa verificada.")
            if (self.isolated or self.integrated or self.recovered_tid) and method == "thread/turns/list":
                await self.checked_sources(tid)
            try:
                result = await self._request(method, params)
            except MissingHistory:
                # Só repete a consulta de leitura, nunca resume ou turn/start.
                if (method != "thread/turns/list" or not self.private_reader or self.recovered_tid
                        or self.bound or not canonical_id(tid) or not self.source_thread):
                    raise
                self.recovered_tid = tid
                await self.checked_sources(tid)
                if not self.sources:
                    raise
                result = await self._request(method, params)
            if (self.isolated or self.integrated or self.private_reader) and method == "thread/read":
                self.source_thread = result["thread"]
            return result
        return await super().call(method, params)

    async def checked_sources(self, tid):
        from core.history_sources import validate_compressed, verify
        self.prepare_sources(tid)
        if self.sources.compressed:
            await asyncio.to_thread(validate_compressed, tuple(self.sources.compressed))
            verify(self.sources)
            self.sources.compressed.clear()

    def prepare_sources(self, tid):
        from core.history_sources import expose, verify
        if tid != (self.native_tid or self.recovered_tid):
            raise DesktopError("Origem fora do tópico.")
        if self.sources is None:
            thread = self.source_thread
            if thread["id"] != tid or not self.project.samefile(thread["cwd"]):
                raise DesktopError("Projeto divergente.")
            root = Path.home() / ".codex"
            target = original_file(thread, root, reading=True)
            self.sources = expose(self.handles, None if self.integrated else self.home,
                                  root, target, tid, self.project)
        verify(self.sources)

    async def models(self, cursor=None):
        if self.started:
            raise DesktopError("Envio em andamento.")
        return await self._request("model/list", {"limit": 100, "includeHidden": False, "cursor": cursor})

    async def resume(self, thread, project):
        if self.bound:
            raise DesktopError("Já existe uma conversa nesta execução.")
        if self.native_tid and self.native_tid != thread["id"]:
            raise DesktopError("Conversa fora da autorização.")
        self.snapshot = history_stamp(thread, reading=bool(self.native_tid))
        target = self.snapshot[0]
        self.original_updated = thread["updatedAt"]
        tid = thread["id"]
        self.empty_digest = None
        if getattr(self, "empty_origin", None) == tid:
            with target.open("rb") as stream:
                self.empty_digest = hashlib.file_digest(stream, "sha256").digest()
            self.empty_project = project
        if self.isolated or self.integrated or self.recovered_tid:
            await self.checked_sources(tid)
        if self.native_tid and not self.isolated:
            check_writer(self.home, tid, prepare=True, native=True)
        else:
            check_writer(self.home, tid, prepare=True)
        self.bound = tid
        result = await self._request("thread/resume", {
            "threadId": tid, "excludeTurns": True, "cwd": str(project),
            "sandbox": "read-only", "approvalPolicy": "on-request",
        })
        resumed = result["thread"]
        if (any(resumed.get(k) != thread.get(k) for k in ("id", "sessionId", "modelProvider", "historyMode"))
                or not target.samefile(resumed["path"]) or not project.samefile(resumed["cwd"])
                or not project.samefile(result["cwd"]) or result["modelProvider"] != PROVIDER
                or result["sandbox"]["type"] != "readOnly" or result["approvalPolicy"] != "on-request"
                or resumed["status"].get("type") != "idle" or resumed.get("canAcceptDirectInput") is not True):
            raise DesktopError("A retomada mudou de conversa, projeto ou permissões.")
        self.verify_writer(tid)
        self.defaults = result.get("model"), result.get("reasoningEffort")
        self.ready = True
        return result

    def _initial_settings(self, current):
        # O primeiro resume da sessão vazia acrescenta exatamente um evento
        # de configuração. Conferir o prefixo completo e o único registro novo.
        old = self.snapshot
        if (not self.empty_digest or old[:3] != current[:3] or old[-1] != current[-1]
                or not 0 < current[3] - old[3] <= 65536 or old[3] > 4 * 1024 * 1024):
            return False
        try:
            with current[0].open("rb") as stream:
                if hashlib.sha256(stream.read(old[3])).digest() != self.empty_digest:
                    return False
                extra = stream.read(65537)
            if len(extra) != current[3] - old[3] or len(extra.splitlines()) != 1:
                return False
            event = json.loads(extra)
            data = event["payload"]
            settings = data["thread_settings"]
            return (event["type"] == "event_msg" and data["type"] == "thread_settings_applied"
                    and data["thread_id"] == self.bound and settings["approval_policy"] == "on-request"
                    and settings["permission_profile"]["type"] == "managed"
                    and settings["permission_profile"]["network"] == "restricted"
                    and settings["permission_profile"]["file_system"]["type"] == "restricted"
                    and all(e["access"] == "read" for e in settings["permission_profile"]["file_system"]["entries"])
                    and settings["model_provider_id"] == PROVIDER
                    and self.empty_project.samefile(settings["cwd"]))
        except (KeyError, TypeError, ValueError, OSError):
            return False

    def verified_update(self, thread):
        current = history_stamp(thread, reading=bool(self.native_tid))
        if (self.bound != thread["id"] or
                ((abs(thread["updatedAt"] - self.original_updated) > 1 or current != self.snapshot)
                 and not self._initial_settings(current))):
            raise DesktopError(f"O histórico mudou durante a retomada. Use {command_ref('refresh')}.")
        return self.original_updated

    def verify_writer(self, tid):
        if self.bound != tid or self.process.returncode is not None:
            raise DesktopError("O executor da conversa não está disponível.")
        if self.isolated or self.integrated or self.recovered_tid:
            self.prepare_sources(tid)
        if self.native_tid and not self.isolated:
            check_writer(self.home, tid, native=True)
        else:
            check_writer(self.home, tid)

    async def start_turn(self, tid, client_id, text):
        if (not getattr(self, "ready", False) or self.bound != tid or self.started
                or not canonical_id(client_id) or not isinstance(text, str) or not text.strip()):
            raise DesktopError("Envio inválido para esta sessão.")
        self.started = True
        result = await self._request("turn/start", {
            "threadId": tid, "clientUserMessageId": client_id,
            **({"turnTrigger": "exec"} if self.cli else {}),
            "input": [{"type": "text", "text": text}], "environments": [],
            **{k: v for k, v in getattr(self, "turn_options", {}).items() if k in ("model", "effort")},
        })
        turn_id = result["turn"]["id"]
        if not turn_id:
            raise DesktopError("Turno sem confirmação. Confira /status.")
        if self.cli:
            await self.cli.accepted(result)
        return turn_id

    async def completed(self, turn_id):
        while True:
            try:
                event = await self._receive()
                if not isinstance(event, dict):
                    raise ValueError()
            except ValueError:
                raise EventError("rpc_invalid", "Evento inválido do Codex.") from None
            if event.get("method") == "account/updated":
                self.session_changed = True
                raise DesktopError("A sessão mudou durante a execução.")
            meter = getattr(self, "meter", None)
            live = getattr(meter, "progress", None)
            params = event.get("params")
            if (meter and meter.tid == self.bound and isinstance(params, dict)
                    and params.get("threadId") == self.bound and params.get("turnId") == turn_id
                    and event.get("method") in ("item/started", "item/completed")):
                meter.observe_item(params.get("item"))
            if (live and meter.live and meter.tid == self.bound and isinstance(params, dict)
                    and params.get("threadId") == self.bound and params.get("turnId") == turn_id):
                live.event(event.get("method"), params)
            if event.get("method") == "thread/tokenUsage/updated":
                params = event.get("params") or {}
                if (isinstance(params, dict) and params.get("threadId") == self.bound
                        and params.get("turnId") == turn_id and getattr(self, "meter", None)):
                    self.meter.update(params.get("tokenUsage"))
            if event.get("method") == "turn/completed":
                if (not isinstance(params, dict) or not isinstance(params.get("turn"), dict)
                        or not isinstance(params["turn"].get("status"), str)):
                    raise EventError("rpc_invalid", "Evento final inválido.")
                if params.get("threadId") != self.bound or params["turn"].get("id") != turn_id:
                    raise EventError("rpc_turn", "A resposta pertence a outro turno.")
                if self.cli:
                    self.terminal_event = event
                return params["turn"]["status"]


@asynccontextmanager
async def native_connection(tid, project_channel=None, *, project=None):
    from contextlib import ExitStack
    if not canonical_id(tid):
        raise DesktopError("Tópico inválido.")
    with ExitStack() as handles:
        async with run_profile(Path.home() / ".codex", ConversationRPC, conversation=True, native=True,
                               project_channel=project_channel) as client:
            client.native_tid = tid
            if project is not None:
                client.integrated, client.project = True, project
                client.handles, client.sources = handles, None
            yield client


@asynccontextmanager
async def conversation_connection(profile_id, project_channel=None, *, topic=None, project=None, managed=False):
    home = profile_path(profile_id)
    if not home.is_dir():
        raise DesktopError("Perfil indisponível. Reconecte a conta e autorize novamente.")
    from contextlib import ExitStack
    with ExitStack() as handles:
        async with run_profile(home, ConversationRPC, conversation=True, project_channel=project_channel,
                               protected_sources=bool(topic or project), managed=managed) as client:
            if not topic and project:
                client.private_reader, client.project = True, project
                client.handles, client.sources = handles, None
            if topic:
                if not canonical_id(topic["tid"]):
                    raise DesktopError("Tópico inválido.")
                client.isolated = True
                client.native_tid, client.project = topic["tid"], project
                client.handles, client.sources = handles, None
            yield client
