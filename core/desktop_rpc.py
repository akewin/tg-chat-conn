"""JSON-RPC pelo proxy local do Codex. Não inicia, autentica ou encerra o servidor."""

import asyncio
import json
import os
import shutil
import re
import time
import subprocess
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import UUID

from wsproto import ConnectionType, WSConnection
from wsproto.events import AcceptConnection, Ping, Pong, Request, TextMessage


class DesktopError(Exception):
    """Mensagem segura para exibição, sem o corpo de erros do Codex."""


def canonical_id(value):
    try:
        return isinstance(value, str) and str(UUID(value)) == value
    except ValueError:
        return False


class LocalRPC:
    READ = frozenset({"initialize", "account/read", "thread/list", "thread/read", "thread/turns/list",
                      "accountSession/list", "thread/loaded/list", "thread/queue/list", "thread/goal/get",
                      "account/rateLimits/read"})
    MAX_MESSAGE = 16 * 1024 * 1024

    def __init__(self, process, *, allow_input=False):
        self.process = process
        self.allow_input = allow_input
        self._restored = False
        self.ws = WSConnection(ConnectionType.CLIENT)
        self.events = self._events()
        self.sequence = 0

    async def _send(self, event):
        self.process.stdin.write(self.ws.send(event))
        await self.process.stdin.drain()

    async def _events(self):
        while data := await self.process.stdout.read(65536):
            self.ws.receive_data(data)
            for event in self.ws.events():
                if isinstance(event, Ping):
                    await self._send(event.response())
                elif not isinstance(event, Pong):
                    yield event
        raise DesktopError("O canal local do Codex foi encerrado.")

    async def _handshake(self):
        await self._send(Request(host="localhost", target="/"))
        if not isinstance(await anext(self.events), AcceptConnection):
            raise DesktopError("Conexão local recusada pelo Codex.")
        info = await self.call("initialize", {
            "clientInfo": {"name": "telecodeai_local", "version": "1.1.0"},
            "capabilities": {"experimentalApi": True},
        })
        if Path(info.get("codexHome") or "").resolve() != (Path.home() / ".codex").resolve():
            raise DesktopError("O servidor está usando outro perfil do Codex.")
        await self._send(TextMessage(data='{"method":"initialized"}'))

    async def call(self, method, params):
        if method not in self.READ and not (self.allow_input and method == "thread/queue/add"):
            raise DesktopError("Operação não autorizada no Desktop.")
        if method == "thread/goal/get" and (set(params) != {"threadId"} or not canonical_id(params["threadId"])):
            raise DesktopError("Consulta inválida para esta conversa.")
        if method == "account/rateLimits/read" and (
                not isinstance(params, dict) or set(params) != {"excludeResetCreditDetails"}
                or type(params["excludeResetCreditDetails"]) is not bool):
            raise DesktopError("A consulta de limites aceita apenas a leitura do saldo.")
        if method == "accountSession/list" and params != {"refreshWorkspaceMetadata": False}:
            raise DesktopError("Somente as sessões locais podem ser consultadas.")
        if method == "thread/queue/add":
            from core.security import policy
            policy.require()
            parts = params.get("input")
            if (set(params) != {"threadId", "clientUserMessageId", "input"} or not params["threadId"]
                    or not params["clientUserMessageId"] or not isinstance(parts, list) or len(parts) != 1
                    or set(parts[0]) != {"type", "text"} or parts[0]["type"] != "text"
                    or not isinstance(parts[0]["text"], str) or not parts[0]["text"].strip()):
                raise DesktopError("A fila aceita somente uma mensagem de texto confirmada.")
        return await self._request(method, params)

    async def create_topic_thread(self, project, name, reserve):
        """Cria só uma sessão local vazia. Nunca envia o título como instrução."""
        if (not self.allow_input or getattr(self, "_created", False) or not project.is_dir()
                or not isinstance(name, str) or not name.strip() or len(name.encode("utf-16-le")) > 256):
            raise DesktopError("Criação não autorizada.")
        from core.security import policy
        policy.require()
        self._created = True
        result = await self._request("thread/start", {
            "cwd": str(project), "ephemeral": False, "approvalPolicy": "on-request", "sandbox": "read-only",
        })
        thread = result["thread"]
        tid = thread["id"]
        if (not canonical_id(tid) or thread.get("sessionId") != tid or thread.get("ephemeral")
                or thread.get("parentThreadId") or thread.get("attachedToThreadId")
                or thread.get("historyMode") != "paginated" or thread.get("turns")
                or thread.get("status", {}).get("type") != "idle"
                or not project.samefile(thread["cwd"]) or not project.samefile(result["cwd"])
                or result["sandbox"]["type"] != "readOnly" or result["approvalPolicy"] != "on-request"):
            raise DesktopError("O Codex não confirmou o projeto ou a sessão vazia.")
        reserve(tid)
        await self._request("thread/name/set", {"threadId": tid, "name": name})
        await self._request("thread/unsubscribe", {"threadId": tid})
        return tid

    async def rename_exclusive(self, project, tid, name, guard):
        """Operação restrita. Nunca autorizar thread/name/set no transporte genérico."""
        from core.security import policy
        if (not self.allow_input or not canonical_id(tid) or not name.strip()
                or len(name) > 20 or not project.is_dir()):
            raise DesktopError("Renomeação não autorizada.")

        async def current():
            thread = (await self.call("thread/read", {"threadId": tid, "includeTurns": False}))["thread"]
            if (thread.get("id") != tid or thread.get("sessionId") != tid or thread.get("archived")
                    or thread.get("ephemeral") or thread.get("parentThreadId") or thread.get("forkedFromId")
                    or thread.get("attachedToThreadId") or not thread.get("cwd")
                    or not project.samefile(thread["cwd"]) or thread.get("status", {}).get("type") == "active"):
                raise DesktopError("A conversa original não está disponível para renomeação.")
            return thread.get("name")

        if await current() != name:
            guard()
            policy.require()
            await self._request("thread/name/set", {"threadId": tid, "name": name})
            if await current() != name:
                raise DesktopError("O Codex ainda não confirmou o novo título.")

    async def restore_archived(self, tid):
        """Apenas no perfil nativo. Não há operação de arquivamento no bot."""
        if not self.allow_input or self._restored or not canonical_id(tid):
            raise DesktopError("Restauração não autorizada.")
        from core.security import policy
        policy.require()
        self._restored = True
        result = await self._request("thread/unarchive", {"threadId": tid})
        if result["thread"]["id"] != tid:
            raise DesktopError("O Codex não confirmou a restauração da conversa original.")

    async def _request(self, method, params):
        self.sequence += 1
        packet = {"id": self.sequence, "method": method, "params": params}
        await self._send(TextMessage(data=json.dumps(packet)))
        parts, size = [], 0
        async for event in self.events:
            if not isinstance(event, TextMessage):
                raise DesktopError("Resposta inesperada no canal local.")
            size += len(event.data.encode("utf-8"))
            if size > self.MAX_MESSAGE:
                raise DesktopError("Resposta muito grande. Abra esta conversa no Desktop.")
            parts.append(event.data)
            if not event.message_finished:
                continue
            message = json.loads("".join(parts))
            parts, size = [], 0
            if "method" in message:
                # Nunca responder a aprovações nem a pedidos de credenciais.
                if "id" in message or (message["method"] == "account/updated" and self.sequence > 2):
                    raise DesktopError("Confirme a conta e os pedidos pendentes no Desktop.")
                continue
            if message.get("id") == self.sequence:
                if "error" in message or not isinstance(message.get("result"), dict):
                    raise DesktopError("O Codex não confirmou a operação. Verifique o Desktop.")
                return message["result"]


def windows_server():
    """Repetir somente a descoberta, antes de criar um processo ou enviar um pedido."""
    from core.conversation_lock import _validated_build
    root = Path.home() / ".codex/packages/app-server-daemon"
    primary = root / "current/bin/codex.exe"
    marker = root / "auto-update-version"
    unavailable = False
    for attempt in range(3):
        if attempt:
            time.sleep(0.35)
        try:
            if primary.is_file():
                return primary
            primary.stat()
            unavailable = True
        except FileNotFoundError:
            pass
        except OSError:
            unavailable = True

    try:
        if marker.resolve() != marker:
            raise DesktopError("Seleção do servidor do Codex redirecionada. Acesso bloqueado.")
        with marker.open("rb") as stream:
            selected = stream.read(128).strip()
        match = re.fullmatch(rb"(\d{1,4}\.\d{1,4}\.\d{1,4})-x86_64-pc-windows-msvc", selected)
        if not match:
            raise DesktopError("Versão selecionada pelo Codex não reconhecida. Confira o Desktop.")
        alternate = root / "releases" / selected.decode() / "bin/codex.exe"
        if alternate.resolve(strict=True) != alternate or _validated_build(alternate) != match[1].decode():
            raise DesktopError("Executável alternativo do Codex não validado. Confira as atualizações do Telecode AI.")
        return alternate
    except FileNotFoundError:
        if not unavailable and not marker.exists() and not root.exists():
            raise DesktopError("Instalação gerenciada do servidor do Codex não encontrada. Abra o Codex Desktop.") from None
    except OSError:
        pass
    raise DesktopError("Servidor do Codex temporariamente indisponível. Confira o Desktop e tente novamente.")


def proxy_options():
    home = Path.home() / ".codex"
    sock = home / "app-server-control" / "app-server-control.sock"
    exe = "codex.exe" if os.name == "nt" else "codex"
    managed = home / "packages" / "app-server-daemon" / "current" / "bin" / exe
    if os.name == "nt":
        binary = str(windows_server())
    else:
        binary = str(managed) if managed.is_file() else shutil.which(exe)
    if not binary or not sock.exists():
        raise DesktopError("Canal local ausente. Verifique 'codex app-server daemon version' no PC.")
    # Um proxy não precisa herdar tokens do bot, do Codex ou de serviços do usuário.
    keys = {"PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "HOME", "USERPROFILE", "LOCALAPPDATA", "APPDATA"}
    env = {k: v for k, v in os.environ.items() if k.upper() in keys}
    return [binary, "app-server", "proxy", "--sock", str(sock)], env


@asynccontextmanager
async def connect(*, allow_input=False, history_page=False):
    if history_page and allow_input:
        raise DesktopError("Consulta de histórico somente para leitura.")
    command, env = await asyncio.to_thread(proxy_options)
    process = await asyncio.create_subprocess_exec(
        *command, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL, env=env,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    client = LocalRPC(process, allow_input=allow_input)
    try:
        async with asyncio.timeout(210 if history_page else 20):
            await asyncio.wait_for(client._handshake(), 20)
            yield client
    finally:
        await client.events.aclose()
        if process.returncode is None:
            try:
                process.terminate()  # Somente o proxy filho criado acima.
            except ProcessLookupError:
                pass
        await process.communicate()
