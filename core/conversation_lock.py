"""Coordenação entre os App Servers locais do Codex no Windows."""

import ctypes
import hashlib
import json
import os
import stat
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path

from core.command_names import command_ref
from core.desktop_rpc import DesktopError, canonical_id
from core.usage_rpc import clean_environment

# O layout é interno ao Codex. Validar novamente a exclusão e a retomada antes
# de admitir um binário diferente. Nunca executar caminhos obtidos do inventário.
_BUILDS = {
    # VS Code 26.1215.40051 x64, assinado pela OpenAI. Disputa com Desktop e daemon validada.
    "f09f40219546e0bfb8c3aa397bf4e9970412c6ec598a849e50d7578f077fab0c": "0.179.0-alpha.5.1",
    # Daemon x64 assinado pela OpenAI. Disputa e retomada com contexto verificadas.
    "a6820f2e507da17ca63f7d27b0ab1dae8481895f99f8f3192924c6c0fddd2213": "0.179.0",
    # Desktop Store 26.1212.5555.0 x64. Nove seções PE iguais às do VS Code abaixo.
    "8c6d10591396d6cb23fc81ffb6a837e647e69586a30ca910df54cb08c18ec95d": "0.178.0-alpha.5",
    # VS Code 26.1212.42035 assinado pela OpenAI. writer_lock.rs idêntico ao da 0.178.0.
    "6f212784bac8fed8614e971c6a72e2fcbc4fdeee47fa9e2791dd5bac6bdbd1b1": "0.178.0-alpha.5",
    # Daemon Windows x64 assinado pela OpenAI. Mesma writer_lock.rs da 0.177.4 e disputa validada.
    "6eec5fe53d543a96e588e4c21810824b31154770dea9dac1ad2c1d9c8a177c42": "0.178.0",
    # Desktop Store 26.1209.5187.0, assinado pela OpenAI. Seções PE iguais às do daemon 0.177.4.
    "1b282960b16ec4295ca060ea1dd3f7db6825f6d4c5f030c8e63fb78ab717c418": "0.177.4",
    "c30054e1e11e6362f1f4f30ae50b0100cfc37fc5c5ff47a81ba541532fbbd8ef": "0.177.1",
    "93964f27dbf1e66e88abb933a8dc31e8e8985228ed3a12d001edff8753d082c2": "0.177.3",
    "a7e945068d6eee4c2f6ffbaf0e7532fb1f2fbee787f87c967c0303d81a19b03b": "0.177.4",
}
_INVENTORY = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$clients = Get-CimInstance Win32_Process -Filter "Name='codex.exe' OR Name='codex-x86_64-pc-windows-msvc.exe'" -Property ProcessId,ExecutablePath
if ($env:TELECODE_CHILD -notin $clients.ProcessId) { exit 2 }
if ($clients | Where-Object { -not $_.ExecutablePath }) { exit 3 }
ConvertTo-Json -Compress -InputObject @($clients.ExecutablePath | Sort-Object -Unique)
"""
_LOCKS = "thread-writer-locks"
_UNVERIFIED = "Não foi possível confirmar a trava da conversa. Envio bloqueado. Confira o Codex no PC."


class ConversationBusy(DesktopError):
    def __init__(self):
        super().__init__("🔒 Conversa em uso no PC. Nada enviado.\n"
                         f"Libere só esta conversa e aguarde o Codex. Use {command_ref('refresh')} antes de confirmar de novo.")


def _identity(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


@lru_cache(maxsize=64)
def _build(path, identity):
    # Não memorizar uma leitura que atravessou uma atualização do executável.
    with path.open("rb") as handle:
        if _identity(os.fstat(handle.fileno())) != identity:
            raise ClientCheckError("client_changed")
        sha = hashlib.sha256()
        # Reduzir chamadas de leitura em instalações grandes, sem pular bytes.
        buffer = memoryview(bytearray(4 * 1024 * 1024))
        while size := handle.readinto(buffer):
            sha.update(buffer[:size])
        digest = sha.hexdigest()
        if _identity(os.fstat(handle.fileno())) != identity:
            raise ClientCheckError("client_changed")
        return _BUILDS.get(digest)


def _validated_build(item):
    path = Path(item)
    if not path.is_absolute() or path.drive.startswith("\\"):
        raise DesktopError(_UNVERIFIED)
    identity = _identity(path.stat())
    version = _build(path, identity)
    if _identity(path.stat()) != identity:
        raise ClientCheckError("client_changed")
    return version


class ClientCheckError(DesktopError):
    """Código estável para o recibo, sem caminhos, argumentos ou saída do Windows."""
    def __init__(self, stage, message=_UNVERIFIED):
        super().__init__(message)
        self.stage = stage

    def diagnostic(self):
        return {
            "client_exit": "O executor do Codex não apareceu no Windows.",
            "client_path": "O Windows não confirmou o caminho de um processo do Codex.",
            "client_timeout": "O Windows demorou mais de 12 segundos para listar os processos.",
            "client_inventory": "Não foi possível listar os processos do Codex após nova consulta.",
            "client_version": "Versão do Codex não validada. Confira as atualizações do Telecode AI no PC.",
            "client_launch": "O Windows não iniciou a consulta dos processos do Codex.",
            "client_missing": "Um executável do Codex não foi encontrado durante a verificação.",
            "client_denied": "O Windows negou acesso a um executável do Codex.",
            "client_sharing": "Outro processo bloqueou a leitura de um executável do Codex.",
            "client_changed": "Um executável do Codex mudou durante a verificação.",
            "client_read": "O Windows não conseguiu ler um executável do Codex.",
        }.get(self.stage, _UNVERIFIED)


def check_clients(child):
    # Processos breves podem sair entre a enumeração WMI e a leitura do caminho.
    # Repetir somente a amostragem, nunca o turno ou a validação de um binário desconhecido.
    for attempt in range(2):
        try:
            return _inventory(child)
        except ClientCheckError as exc:
            if attempt or exc.stage not in ("client_inventory", "client_path", "client_missing",
                                             "client_sharing", "client_read", "client_launch"):
                raise
            time.sleep(0.25)


def _inventory(child):
    if os.name != "nt":
        raise DesktopError(_UNVERIFIED)
    reading = False
    try:
        shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
        result = subprocess.run(
            [str(shell), "-NoProfile", "-NonInteractive", "-Command", _INVENTORY],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            env=dict(clean_environment(), TELECODE_CHILD=str(child)), timeout=12,
            creationflags=subprocess.CREATE_NO_WINDOW, check=True)
        paths = json.loads(result.stdout)
        if not isinstance(paths, list) or not paths:
            raise ClientCheckError("client_inventory")
        # Pode haver várias instalações locais do daemon, cada uma com seu binário.
        reading = True
        with ThreadPoolExecutor(max_workers=3) as pool:
            # Python 3.14 limita o trabalho enfileirado se uma versão for recusada.
            if not all(pool.map(_validated_build, paths, buffersize=3)):
                raise ClientCheckError("client_version", "Há uma versão do Codex ainda não validada para envio. "
                                   "Use a leitura e confira a compatibilidade no PC.")
    except subprocess.CalledProcessError as exc:
        raise ClientCheckError({2: "client_exit", 3: "client_path"}.get(exc.returncode, "client_inventory")) from None
    except subprocess.TimeoutExpired:
        raise ClientCheckError("client_timeout") from None
    except OSError as exc:
        if not reading:
            stage = "client_launch"
        elif getattr(exc, "winerror", None) in (32, 33):
            stage = "client_sharing"
        elif isinstance(exc, FileNotFoundError):
            stage = "client_missing"
        elif isinstance(exc, PermissionError):
            stage = "client_denied"
        else:
            stage = "client_read"
        raise ClientCheckError(stage) from None
    except (subprocess.SubprocessError, ValueError, TypeError, KeyError):
        raise ClientCheckError("client_inventory") from None


def _directory(path):
    info = path.lstat()
    if (not stat.S_ISDIR(info.st_mode) or info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or path.resolve(strict=True) != path or path.drive.startswith("\\")):
        raise DesktopError(_UNVERIFIED)


def _regular_lock(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
            or info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise DesktopError(_UNVERIFIED)
    return True


def _shared_lock(home, tid, *, prepare):
    # O índice SQLite compartilhado não compartilha as travas. O próprio Codex
    # cria e remove os arquivos sob .coordination.lock. Nunca criar travas por ID.
    import _winapi

    desktop = Path.home() / ".codex"
    if home == desktop or desktop in home.parents or home in desktop.parents:
        raise DesktopError(_UNVERIFIED)
    _directory(home)
    _directory(desktop)
    root, link = desktop / _LOCKS, home / _LOCKS
    if prepare:
        root.mkdir(exist_ok=True)
    _directory(root)
    lock = root / f"{tid}.lock"
    _regular_lock(root / ".coordination.lock")
    _regular_lock(lock)
    try:
        link.lstat()
    except FileNotFoundError:
        if not prepare:
            raise DesktopError(_UNVERIFIED) from None
        _winapi.CreateJunction(str(root), str(link))
    if (link.lstat().st_reparse_tag != stat.IO_REPARSE_TAG_MOUNT_POINT
            or link.resolve(strict=True) != root or not link.samefile(root)):
        raise DesktopError("Pasta de travas incompatível. Nenhum arquivo substituído. "
                           "Confira o perfil no PC antes de tentar novamente.")
    return lock


def _conflicts(path):
    """Somente ERROR_LOCK_VIOLATION confirma o bloqueio pelo servidor nativo."""
    import msvcrt
    from ctypes import wintypes

    lock = ctypes.WinDLL("kernel32", use_last_error=True).LockFile
    lock.argtypes = [wintypes.HANDLE, *([wintypes.DWORD] * 4)]
    lock.restype = wintypes.BOOL
    with path.open("rb") as handle:
        if lock(msvcrt.get_osfhandle(handle.fileno()), 0, 0, 1, 0):
            return False  # Fechar o handle libera a sondagem imediatamente.
        if ctypes.get_last_error() == 33:
            return True
        raise DesktopError(_UNVERIFIED)


def writer_in_use(tid):
    """Sondagem pontual do PC. Nunca preparar perfil, retomar sessão ou criar arquivo."""
    if os.name != "nt" or not canonical_id(tid):
        raise DesktopError(_UNVERIFIED)
    desktop = Path.home() / ".codex"
    root = desktop / _LOCKS
    path = root / f"{tid}.lock"
    try:
        _directory(desktop)
        _directory(root)
        if not _regular_lock(path):
            return False
        return _conflicts(path)
    except (OSError, ValueError, RuntimeError, AttributeError, ImportError):
        # Se a trava desaparecer entre a verificação e a abertura, pedir atualização.
        raise DesktopError(_UNVERIFIED) from None


def check_writer(home, tid, *, prepare=False, native=False):
    """Preparar só no envio autorizado. Após resume, nunca recriar uma trava perdida."""
    if os.name != "nt" or not canonical_id(tid):
        raise DesktopError(_UNVERIFIED)
    try:
        if native:
            if home != Path.home() / ".codex" or writer_in_use(tid) != (not prepare):
                raise DesktopError(_UNVERIFIED)
            return
        path = _shared_lock(home, tid, prepare=prepare)
        if not prepare and not _conflicts(path):
            raise DesktopError(_UNVERIFIED)
    except (OSError, ValueError, RuntimeError, AttributeError, ImportError):
        raise DesktopError(_UNVERIFIED) from None
