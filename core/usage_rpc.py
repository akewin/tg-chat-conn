"""Transporte nativo com autenticação separada. UsageRPC aceita somente identidade e limites."""

import asyncio
import json
import logging
import os
import re
import subprocess
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit

from core.command_names import command_ref
from core.desktop_rpc import DesktopError
from core.login_clipboard import COPY_SECONDS, clear_login, copy_login

class EventError(DesktopError):
    def __init__(self, stage, message):
        super().__init__(message)
        self.stage = stage


logger = logging.getLogger(__name__)
LIMIT_PARAMS = {"excludeResetCreditDetails": True}
_READ = {
    "account/read": {"refreshToken": False},
    "accountSession/list": {"refreshWorkspaceMetadata": False},
    "account/rateLimits/read": LIMIT_PARAMS,
}
_WINDOWS_ENV = {
    "PATH", "SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT", "TEMP", "TMP",
    "USERPROFILE", "LOCALAPPDATA", "APPDATA", "PROGRAMFILES", "PROGRAMFILES(X86)",
}


class IdentityError(DesktopError):
    pass


class CommunicationError(DesktopError):
    pass


class LoginRequired(DesktopError):
    def __init__(self):
        super().__init__("Conecte este espaço novamente no PC.")


def usage_root():
    # Fora do clone e dos perfis do Desktop e do modo isolado.
    if os.name != "nt":
        raise DesktopError("O cadastro de limites requer o Windows.")
    base = Path(os.environ["LOCALAPPDATA"]).resolve()
    root = base / "TeleCodeAI" / "usage"
    if root.resolve() != root:
        raise DesktopError("A pasta de limites foi redirecionada.")
    return root


def profile_path(profile_id):
    if not isinstance(profile_id, str) or not re.fullmatch("[0-9a-f]{32}", profile_id):
        raise DesktopError("Identificador de perfil inválido.")
    home = usage_root() / "profiles" / profile_id
    if home.resolve() != home or (home / "auth.json").exists() or (home / "config.toml").exists():
        raise DesktopError("Perfil de limites incompatível. Conecte a conta novamente.")
    return home


def clean_environment():
    return {k: v for k, v in os.environ.items() if k.upper() in _WINDOWS_ENV}


def process_options(home, *, native=False):
    from core.desktop_rpc import windows_server
    exe = windows_server()
    env = clean_environment()
    env.update(CODEX_HOME=str(home), CODEX_SQLITE_HOME=str(home))
    command = [
        str(exe), "app-server", "--stdio",
        *([] if native else ["-c", 'cli_auth_credentials_store="keyring"']),
        "-c", 'sandbox_mode="read-only"', "-c", 'approval_policy="on-request"',
    ]
    return command, env


_BROWSERS = {
    "edge": ("Edge InPrivate", "Microsoft/Edge/Application/msedge.exe", ("--inprivate", "--new-window")),
    "chrome": ("Chrome anônimo", "Google/Chrome/Application/chrome.exe", ("--incognito", "--new-window")),
    "firefox": ("Firefox privativo", "Mozilla Firefox/firefox.exe", ("-private-window",)),
    "brave": ("Brave privado", "BraveSoftware/Brave-Browser/Application/brave.exe", ("--incognito", "--new-window")),
}


def _browser(relative):
    for key in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
        if os.environ.get(key):
            path = Path(os.environ[key]) / relative
            if path.is_absolute() and path.is_file():
                return path


def default_browser():
    # Somente o identificador da associação. Nunca executar comandos do registro.
    try:
        import winreg
        path = r"Software\Microsoft\Windows\Shell\Associations\UrlAssociations\https\UserChoice"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
            prog = winreg.QueryValueEx(key, "ProgId")[0].casefold()
    except (ImportError, OSError, AttributeError):
        return None
    for prefix, name in (("chromehtml", "chrome"), ("msedgehtm", "edge"),
                         ("firefoxurl", "firefox"), ("bravehtml", "brave")):
        if prog == prefix or prog.startswith(prefix + "-") or prog.startswith(prefix + "."):
            return name


def login_destinations():
    options = {key: label for key, (label, relative, _) in _BROWSERS.items() if _browser(relative)}
    normal = {"normal_" + key: title.split()[0] for key, title in options.items()}
    default = default_browser()
    if default in options:
        normal["private_" + default] = "Navegador padrão · anônimo"
    return {**normal, "copy": "Copiar link no PC"}


def open_login(url, destination="edge"):
    try:
        parsed = urlsplit(url)
        valid = (url.isascii() and url.isprintable() and " " not in url and "\\" not in url
                 and parsed.scheme == "https" and parsed.hostname in {"auth.openai.com", "chatgpt.com", "www.chatgpt.com"}
                 and parsed.port in (None, 443) and parsed.username is None and parsed.password is None)
    except (ValueError, AttributeError, TypeError):
        valid = False
    if not valid:
        raise DesktopError("Endereço de login inesperado.")
    if destination == "copy":
        return copy_login(url)
    if destination.startswith("private_"):
        destination = destination.removeprefix("private_")
        if default_browser() != destination:
            raise DesktopError(f"O navegador padrão mudou. Abra {command_ref('accounts')} novamente.")
    normal = destination.startswith("normal_")
    destination = destination.removeprefix("normal_")
    if destination not in _BROWSERS:
        raise DesktopError("Destino de login inválido.")
    _, relative, flags = _BROWSERS[destination]
    if normal:
        flags = ("-new-window" if destination == "firefox" else "--new-window",)
    browser = _browser(relative)
    if not browser:
        raise DesktopError(f"Navegador indisponível. Escolha outro em {command_ref('accounts')}.")
    subprocess.Popen([str(browser), *flags, url], env=clean_environment(),
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, close_fds=True)


class UsageRPC:
    def __init__(self, process):
        self.process = process
        self.sequence = 0

    async def _send(self, obj):
        self.process.stdin.write((json.dumps(obj) + "\n").encode())
        await self.process.stdin.drain()

    async def _receive(self):
        raw = await self.process.stdout.readline()
        if not raw:
            raise EventError("rpc_closed", "O Codex encerrou a consulta de limites.")
        msg = json.loads(raw)
        if not isinstance(msg, dict):
            raise EventError("rpc_invalid", "Evento inválido do Codex.")
        if "method" in msg and "id" in msg:
            raise EventError("rpc_request", "Pedido inesperado do servidor de limites.")
        return msg

    def response_error(self, method, reason):
        return DesktopError("O Codex não concluiu a consulta. Verifique o perfil no PC.")

    async def _request(self, method, params):
        self.sequence += 1
        await self._send({"method": method, "id": self.sequence, "params": params})
        while True:
            msg = await self._receive()
            if msg.get("id") != self.sequence:
                continue
            if "error" in msg:
                reason = str(msg["error"].get("message", "")).lower()
                if re.search(r"\b401\b", reason) or "token_revoked" in reason:
                    raise LoginRequired()
                if method in ("account/read", "account/rateLimits/read"):
                    if re.search(r"\b403\b|invalid_grant|invalid_token", reason):
                        raise IdentityError("O Codex não confirmou o acesso ao espaço.")
                    if re.search(r"\b(?:408|429|50[0234])\b|timeout|timed out|connection reset|connection refused", reason):
                        raise CommunicationError("Comunicação temporariamente indisponível.")
                raise self.response_error(method, reason)
            return msg["result"]

    async def start(self, home):
        info = await self._request("initialize", {
            "clientInfo": {"name": "telecodeai_usage", "version": "1.0.0"},
            "capabilities": {"experimentalApi": True},
        })
        if not info.get("codexHome") or Path(info["codexHome"]).resolve() != home:
            raise DesktopError("O Codex não confirmou o perfil exclusivo de limites.")
        await self._send({"method": "initialized"})
        return info

    async def call(self, method, params):
        details = method == "account/rateLimits/read" and params == {"excludeResetCreditDetails": False}
        if (method not in _READ or (not details and params != _READ[method])
                or any(type(value) is not bool for value in params.values())):
            raise DesktopError("Este perfil aceita somente consultas de limites e identidade.")
        result = await self._request(method, params)
        if method == "account/read" and not result.get("account"):
            raise LoginRequired()
        return result


class EnrollmentRPC(UsageRPC):
    """Disponível apenas em um perfil vazio criado para um novo login local."""

    async def sign_in(self, destination="edge", *, on_copied=None):
        if (await self._request("account/read", {"refreshToken": False})).get("account"):
            raise DesktopError("O perfil de cadastro já tem um login.")
        result = await self._request("account/login/start", {
            "type": "chatgpt", "codexStreamlinedLogin": False, "useHostedLoginSuccessPage": False,
        })
        serial = open_login(result["authUrl"], destination)
        cleanup = None
        if serial is not None:
            cleanup = asyncio.get_running_loop().call_later(COPY_SECONDS, clear_login, serial)
        try:
            if cleanup and on_copied:
                await on_copied()  # Somente o aviso. A URL nunca sai deste fluxo local.
            while True:
                msg = await self._receive()
                if msg.get("method") == "account/login/completed":
                    details = msg["params"]
                    if details.get("loginId") != result["loginId"] or details.get("success") is not True:
                        raise DesktopError("O login local não foi concluído. Confira o cofre do Windows.")
                    return
        finally:
            if cleanup:
                cleanup.cancel()
                clear_login(serial)


@asynccontextmanager
async def profile_connection(profile_id, *, enroll=False):
    home = profile_path(profile_id)
    if enroll:
        home.mkdir(parents=True, exist_ok=False)
    if not home.is_dir():
        raise LoginRequired()
    async with run_profile(home, EnrollmentRPC if enroll else UsageRPC) as client:
        yield client


@asynccontextmanager
async def run_profile(home, client_type, *, conversation=False, native=False, project_channel=None, protected_sources=False, cycle=False, managed=False):
    command, env = await asyncio.to_thread(process_options, home, **({"native": True} if native else {}))
    cli = None
    if managed:
        from core.conversation_lock import _validated_build
        from core.cycle_rpc import restrict_tools
        from core.managed_cli import VERSION
        if native or not conversation or project_channel or cycle:
            raise DesktopError("Executor incompatível com o modo escolhido.")
        version = await asyncio.to_thread(_validated_build, command[0])
        if not version:
            raise DesktopError("Versão do Codex não validada para envio.")
        if version == VERSION:
            cli = command[0]
            restrict_tools(command)
    if cycle:
        from core.conversation_lock import _validated_build
        from core.cycle_rpc import CycleRPC, restrict
        if (client_type is not CycleRPC or native or conversation or project_channel
                or home != profile_path(home.name) or not _validated_build(command[0])):
            raise DesktopError("Executor de ciclos incompatível.")
        restrict(command)
    if protected_sources:
        from core.conversation_lock import _validated_build
        if native or not conversation or not _validated_build(command[0]):
            raise DesktopError("Executor isolado incompatível.")
    if native:
        from core.conversation_lock import _validated_build
        if (not conversation or home != Path.home() / ".codex" or home.resolve() != home
                or not _validated_build(command[0])):
            raise DesktopError("Executor local incompatível.")
        # O perfil local usa sua própria credencial. Nunca transportar tokens entre perfis.
        command += [
            "-c", "features.plugins=false", "-c", "features.in_app_browser=false",
            "-c", "features.multi_agent=false", "-c", "features.unified_exec=false",
            "-c", "features.hooks=false", "-c", "mcp_servers={}", "-c", "notify=[]",
        ]
    if conversation:
        # O perfil isolado compartilha só o índice. O executor nativo já usa a raiz original.
        desktop = (Path.home() / ".codex").resolve()
        if (home == desktop and not native) or desktop in home.parents or not (desktop / "state_5.sqlite").is_file():
            raise DesktopError("Índice local de conversas incompatível ou indisponível.")
        env["CODEX_SQLITE_HOME"] = str(desktop)
        command.extend(["-c", 'web_search="disabled"', "-c", "features.apps=false",
                        "-c", "features.memories=false", "-c", "features.shell_tool=false",
                        "-c", "features.view_image=false",
                        "-c", "features.image_generation=false", "-c", "features.computer_use=false",
                        "-c", "features.browser_use=false", "-c", "features.unified_exec=false"])
    if project_channel:
        from core.project_channel import options
        if not conversation:
            raise DesktopError("Canal fora da conversa.")
        options(command, env, project_channel.port, project_channel.key, project_channel.handler.level)
    process = await asyncio.create_subprocess_exec(
        *command, env=env, cwd=home, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL, limit=(16 if conversation else 4) * 1024 * 1024,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    client = client_type(process)
    if cli:
        client.cli_executable = cli
    try:
        async with asyncio.timeout(15):
            await client.start(home)
        yield client
    finally:
        process.stdin.close()
        try:
            async with asyncio.timeout(3):
                await process.wait()
        except TimeoutError:
            if process.returncode is None:
                try:
                    process.terminate()
                except ProcessLookupError:
                    pass
            await process.wait()


async def retire_profile(profile_id):
    """Limpar um cadastro descartado no CODEX_HOME exclusivo. Nunca chamar no proxy."""
    try:
        async with asyncio.timeout(20), profile_connection(profile_id) as client:
            await client._request("account/logout", {})
            info = await client._request("account/read", {"refreshToken": False})
            if info.get("account"):
                raise DesktopError("A sessão isolada continua ativa.")
    except Exception as exc:
        logger.warning("Limpeza da sessão de limites não confirmada (%s)", type(exc).__name__)
        return False
    return True
