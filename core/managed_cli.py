"""Um codex exec resume por envio. O servidor privado mantém a trava e o recibo."""
import asyncio
from contextlib import asynccontextmanager
import logging
import secrets
import subprocess
import tempfile

from aiohttp import web

from core.conversation_lock import _validated_build
from core.desktop_rpc import DesktopError, canonical_id
from core.usage_rpc import clean_environment

logger = logging.getLogger(__name__)
VERSION = "0.179.0"
REFUSED = "A CLI não confirmou a conversa original. Nada enviado. Confira /status."


def require(condition):
    if not condition:
        raise DesktopError(REFUSED)


def validate_request(packet, method, tid, text=None):
    """Não repassar parâmetros livres, caminhos, histórico, políticas ou ferramentas."""
    require(isinstance(packet, dict) and packet.get("method") == method
            and type(packet.get("id")) is int)
    params = packet.get("params")
    require(isinstance(params, dict) and canonical_id(tid))
    supplied = {key: value for key, value in params.items() if value is not None}
    if method == "thread/resume":
        require(supplied == {"threadId": tid, "excludeTurns": True}
                and supplied["excludeTurns"] is True)
    elif method == "turn/start":
        require(isinstance(text, str) and text.strip() and supplied == {
            "threadId": tid, "turnTrigger": "exec",
            "input": [{"type": "text", "text": text, "text_elements": []}],
        })
    else:
        raise DesktopError(REFUSED)
    return packet["id"]


class Client:
    """Uma chave aleatória por processo descartável, aceita em uma só conexão."""

    def __init__(self, tid):
        self.tid = tid
        self.key = secrets.token_hex(32)
        self.connected = asyncio.get_running_loop().create_future()
        self.stop = asyncio.Event()
        self.claimed = False
        self.process = None
        self.ws = None
        self.turn_id = None
        self.released = False

    async def accept(self, request):
        auth = request.headers.get("Authorization", "")
        if (self.claimed or request.remote != "127.0.0.1" or "Origin" in request.headers
                or not auth.isascii() or not secrets.compare_digest(auth, "Bearer " + self.key)):
            raise web.HTTPForbidden()
        self.claimed = True
        ws = web.WebSocketResponse(compress=False, max_msg_size=256 * 1024)
        await ws.prepare(request)
        if not self.connected.done():
            self.connected.set_result(ws)
        await self.stop.wait()
        return ws

    async def packet(self):
        packet = await self.ws.receive_json()
        require(isinstance(packet, dict))
        return packet

    async def reply(self, seq, result):
        await self.ws.send_json({"id": seq, "result": result})

    async def resume(self, rpc, thread, project, text):
        require(thread["id"] == self.tid)
        first = await self.packet()
        require(first.get("method") == "initialize" and first.get("id") == "initialize"
                and first["params"]["clientInfo"]["name"] == "codex_exec"
                and first["params"]["clientInfo"]["version"] == VERSION)
        await self.reply(first["id"], rpc.server_info)
        initialized = await self.packet()
        require(initialized.get("method") == "initialized" and "id" not in initialized)
        seq = validate_request(await self.packet(), "thread/resume", self.tid)
        # A retomada e a conferência final ocorrem na MESMA conexão que enviará o turno.
        result = await rpc.resume(thread, project)
        await self.reply(seq, result)
        request = await self.packet()
        self.seq = validate_request(request, "turn/start", self.tid, text)
        require(self.seq != seq)
        return request["params"]["input"][0]["text"]

    def check(self):
        require(not self.ws.closed and self.process.returncode is None and self.turn_id is None)

    async def accepted(self, result):
        self.turn_id = result["turn"]["id"]
        try:
            async with asyncio.timeout(2):
                await self.reply(self.seq, result)
        except Exception:
            # A perda do leitor não cancela um turno aceito nem autoriza repeti-lo.
            logger.warning("CLI desconectada após a confirmação do envio.")

    async def finish(self, rpc, event):
        """Não dar à CLI acesso ao histórico por meio de consultas genéricas."""
        try:
            async with asyncio.timeout(5):
                params = event["params"]
                turn = params["turn"]
                require(event["method"] == "turn/completed" and params["threadId"] == self.tid
                        and turn["id"] == self.turn_id)
                # A saída do cliente não é fonte de resposta, nem recebe itens de raciocínio.
                await self.ws.send_json({"method": "turn/completed", "params": {
                    "threadId": self.tid, "turn": {**turn, "items": [], "error": None}}})
                packet = await self.packet()
                if packet.get("method") == "thread/items/list":
                    require(packet["params"]["threadId"] == self.tid
                            and packet["params"]["turnId"] == self.turn_id)
                    # O consumidor da resposta é o Telecode, pelo clientId do recibo.
                    await self.ws.send_json({"id": packet["id"], "error": {
                        "code": -32601, "message": "Items unavailable on this channel"}})
                    packet = await self.packet()
                require(packet.get("method") == "thread/unsubscribe"
                        and packet.get("params") == {"threadId": self.tid})
                result = await rpc._request("thread/unsubscribe", {"threadId": self.tid})
                await self.reply(packet["id"], result)
                require(result.get("status") == "unsubscribed")
                self.released = True
        except Exception:
            # O encerramento do servidor do turno também libera sua própria inscrição.
            logger.warning("A CLI não confirmou a saída. Conferir o recibo antes de outro envio.")


@asynccontextmanager
async def managed_cli(executable, tid, text):
    require(canonical_id(tid) and await asyncio.to_thread(_validated_build, executable) == VERSION)
    client = Client(tid)
    app = web.Application()
    app.router.add_get("/", client.accept)
    # Sem registro de cabeçalhos, corpo de requisições ou respostas do modelo.
    silent = logging.Logger("telecode.cli.local")
    silent.disabled = True
    runner = web.AppRunner(app, access_log=None, logger=silent, shutdown_timeout=1)
    await runner.setup()
    with tempfile.TemporaryDirectory(prefix="telecode-cli-") as folder:
        try:
            site = web.TCPSite(runner, "127.0.0.1", 0)
            await site.start()
            url = f"ws://127.0.0.1:{runner.addresses[0][1]}"
            # O perfil e a conta pertencem ao servidor. A CLI não herda credenciais.
            env = dict(clean_environment(), CODEX_HOME=folder, CODEX_SQLITE_HOME=folder,
                       TC_CLI_KEY=client.key)
            command = [str(executable), "exec", "resume", "--remote", url,
                       "--remote-auth-token-env", "TC_CLI_KEY", "--json",
                       "--skip-git-repo-check", tid, "-"]
            process = client.process = await asyncio.create_subprocess_exec(
                *command, cwd=folder, env=env, stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW)
            process.stdin.write(text.encode("utf-8"))
            await process.stdin.drain()
            process.stdin.close()
            exited = asyncio.create_task(process.wait())
            done, _ = await asyncio.wait([client.connected, exited], timeout=15,
                                         return_when=asyncio.FIRST_COMPLETED)
            require(client.connected in done and exited not in done)
            client.ws = client.connected.result()
            await site.stop()
            yield client
        finally:
            client.stop.set()
            await runner.cleanup()
            if client.process and client.process.returncode is None:
                try:
                    await asyncio.wait_for(client.process.wait(), 3)
                except TimeoutError:
                    if client.process.returncode is None:
                        client.process.terminate()
                    await client.process.wait()
