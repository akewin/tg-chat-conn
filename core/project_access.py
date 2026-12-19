"""Permissões locais por pareamento e pasta. Nunca aceite comandos livres."""
import asyncio
from contextlib import contextmanager
import os
from pathlib import Path
import re
import secrets
import shutil
import stat
import subprocess
import time
import unicodedata

from config import INSTALLED
from core import security
from core.conversation_routes import project_key
from core.desktop import check_visible
from core.desktop_rpc import DesktopError
from core.telegram_settings import preferences, _save
from core.usage_profiles import confirm_at_pc, scope_for
from core.usage_rpc import clean_environment

MODES = ("💬 Conversa", "🔎 Análise", "🛠 Desenvolvimento")
SOURCE = set(".py .cs .js .jsx .ts .tsx .css .scss .html .md .txt .go .java .rs .kt .swift .vue .dart .rb .php .cpp .c .h .xaml .sql".split())
SKIP = {"node_modules", "vendor", "bin", "obj", "build", "dist", "data", "__pycache__", "runtime"}
SENSITIVE = re.compile(r"(?i)secret|credential|password|auth\.json|private.key|token\.txt")
CHECKS = {"python-test": ("python.exe", "-I", "-m", "unittest", "discover", "-s", "tests"),
          "python-build": ("python.exe", "-I", "-m", "compileall", "-q", "."),
          "dotnet-test": ("dotnet.exe", "test", "--no-restore"),
          "dotnet-build": ("dotnet.exe", "build", "--no-restore"),
          "npm-test": ("node.exe", "test"), "npm-build": ("node.exe", "run", "build"),
          "git-check": ("git.exe", "diff", "--check")}


def require(ok):
    if not ok:
        raise DesktopError("Operação recusada. Confira a pasta e a permissão de execução no PC.")


def folder(root):
    key = project_key(root)
    info = root.stat()
    require(root.is_absolute() and root.parent != root and root != Path.home()
            and root != Path(__file__).resolve().parents[1] and info.st_ino and len(root.drive) <= 2)
    return key, [str(info.st_dev), str(info.st_ino)]


def configure(gate, root, level=None):
    owner = gate.paired_user_id()
    scope = scope_for(gate, owner)
    saved = preferences(gate, owner, scope)
    modes = saved.setdefault("execution", {})
    key = project_key(root)
    if level is None:
        if key not in modes:
            return 0
        entry = modes[key]
        require(entry[1:] == folder(root)[1] and entry[0] in (1, 2))
        return entry[0]
    require(type(level) is int and level in range(3))
    if level:
        modes[key] = [level, *folder(root)[1]]
    else:
        modes.pop(key, None)
    _save(gate, owner, scope, saved)
    return level


def mode(service):
    if not INSTALLED or not service.project or not getattr(service, "allow_input", False):
        return 0
    return configure(service.gate, service.project)


def indicator(service):
    try:
        return MODES[mode(service)]
    except Exception:
        return "🔒 Acesso suspenso"


def valid_name(part):
    return (part and len(part) <= 160 and part[0] not in ".- " and not part.endswith((" ", "."))
            and part.lower() not in SKIP and not SENSITIVE.search(part)
            and not os.path.isreserved(part) and all(ch.isalnum() or ch in " ._-()[]@" for ch in part))


def resolve(root, name, directory=False, new=False):
    require(isinstance(name, str) and len(name) < 420)
    if directory and name in ("", "."):
        return root
    parts = name.replace("\\", "/").split("/")
    path = root
    for index, part in enumerate(parts):
        require(valid_name(part))
        path /= part
        if new and index == len(parts)-1 and not os.path.lexists(path):
            break
        info = path.lstat()
        require(not (getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)
                and not path.is_symlink() and path.resolve(strict=True) == path)
        if directory or index < len(parts)-1:
            require(stat.S_ISDIR(info.st_mode))
        else:
            require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size <= 512000)
    require(directory or path.suffix.lower() in SOURCE)
    return path


def safe(text):
    require("\x00" not in text and not re.search(
        r"(?i)(?:\b(?:password|senha|secret|api[_-]?key|token)\b[\"']?\s*[:=]\s*[\"'][^\"'\n]{6}|"
        r"://[^/\s]+:[^/\s]+@|sk-[\w-]{20,}|gh[pousr]_[\w]{20,})", text))
    return check_visible(text)


def read(path):
    return safe(path.read_bytes().decode("utf8"))


def browse(root, op, name, args):
    if op == "read":
        lines = read(resolve(root, name)).splitlines(keepends=True)
        start = args.get("line", 1)
        require(type(start) is int and start >= 1)
        return "".join(lines[start-1:start+199])[:12000]
    location = resolve(root, name, directory=True)
    term = args.get("text")
    require(op == "list" or (isinstance(term, str) and 1 <= len(term) <= 150))
    rows, todo, budget = [], [location], 1000
    while todo and budget > 0 and len(rows) < 120:
        for p in todo.pop().iterdir():
            budget -= 1
            if budget < 0 or len(rows) >= 120:
                break
            try:
                rel = p.relative_to(root).as_posix()
                directory = p.is_dir()
                resolve(root, rel, directory)
                if op == "list":
                    rows.append(rel + ("/" if directory else ""))
                elif directory:
                    todo.append(p)
                else:
                    for line, content in enumerate(read(p).splitlines(), 1):
                        if term in content:
                            rows.append(f"{rel}:{line} {content[:200]}")
                            break
            except (DesktopError, OSError, ValueError):
                continue
    return safe("\n".join(rows)[:12000]) or "Nenhum resultado permitido na amostra."


def plan(root, op, name, args):
    new = op == "create"
    path = resolve(root, name, new=new)
    require(path.name.lower() not in {"agents.md", "claude.md", "conftest.py"})
    text, old = args["text"], args.get("old", "")
    require(isinstance(text, str) and isinstance(old, str) and len(text)+len(old)+len(name) <= 2400)
    require(all(c in "\n\t\r" or not unicodedata.category(c).startswith(("C", "Zl", "Zp")) for c in old+text))
    require(all("\r" not in s.replace("\r\n", "") for s in (old, text)))
    if new:
        require(not old and not os.path.lexists(path) and text.strip())
        before, after = None, text
    else:
        before = read(path)
        if "\r\n" in before:
            old, text = [x.replace("\r\n", "\n").replace("\n", "\r\n") for x in (old, text)]
        require(old.strip() and before.count(old) == 1 and old != text)
        after = before.replace(old, text, 1)
    safe(after)
    require(len(after.encode()) <= 512000)
    context = f"linha {before[:before.index(old)].count(chr(10))+1}" if before is not None else "novo arquivo"
    preview = f"{name} · {context}\n"
    for prefix, fragment in (("−", old), ("+", text)):
        if fragment:
            preview += "\n" + "\n".join(prefix + " " + line for line in fragment.replace("\r\n", "\n").split("\n"))
    require(len(preview.encode("utf-16-le")) < 6000)
    return path, before, after, preview


def publish(root, name, path, before, after):
    # A pasta também pode ter sido alterada enquanto o operador revisava.
    require(resolve(root, name, new=before is None) == path)
    temp = path.with_name(".tc-" + secrets.token_hex(16))
    with temp.open("xb") as out:
        try:
            out.write(after.encode())
            out.flush()
            os.fsync(out.fileno())
        except Exception:
            out.close()
            temp.unlink(missing_ok=True)
            raise
    try:
        require(resolve(root, name, new=before is None) == path)
        if before is None:
            require(not os.path.lexists(path))
            temp.rename(path)  # Windows recusa um destino existente
        else:
            require(read(path) == before)
            import ctypes
            replace = ctypes.WinDLL("kernel32", use_last_error=True).ReplaceFileW
            replace.argtypes = [ctypes.c_wchar_p]*3 + [ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p]
            require(replace(str(path), str(temp), None, 0, None, None))
    finally:
        temp.unlink(missing_ok=True)


class Execution:
    def __init__(self, service, owner, route, view, review, client_id):
        self.client_id = client_id
        self.service, self.owner, self.route, self.view = service, owner, route, view
        self.root, self.level, self.review = service.project, mode(service), review
        self.rpc = None
        self.files = {}
        self.deadline = time.monotonic() + 900
        self.calls = 0

    @contextmanager
    def _waiting(self, label):
        # Sinal local e temporário, sem dados da ação nem conteúdo da revisão.
        meter = getattr(self.rpc, "meter", None)
        live = meter.progress if meter and meter.client == self.client_id else None
        if live:
            live.waiting = label
        try:
            yield
        finally:
            if live:
                live.waiting = ""

    async def guard(self):
        service = self.service
        require(self.rpc and service.running and service.running[0].thread_id == self.view.thread_id)
        if service.before_turn:
            await service.before_turn()
        if service.native_topic:
            await service._check_native(self.rpc, self.owner, self.route)
        service._check(self.owner, self.route)
        require(self.rpc and service.running and service.running[0].client_id == self.client_id
                and service.running[0].thread_id == self.view.thread_id)
        require((self.route.tag, service.session) == self.view.stamp and mode(service) == self.level
                and service.project == self.root and time.monotonic() < self.deadline)
        self.rpc.verify_writer(self.view.thread_id)
        security.policy.require()

    async def __call__(self, args):
        try:
            return await self.perform(args)
        except (Exception, asyncio.CancelledError):
            security.policy.record("tool_denied")
            raise

    async def perform(self, args):
        self.calls += 1
        require(self.level and self.calls <= 100 and isinstance(args, dict))
        await self.guard()
        op, name = args["op"], args.get("path", "")
        if op in ("read", "list", "search"):
            result = await asyncio.to_thread(browse, self.root, op, name, args)
            await self.guard()
            security.policy.audit.history("tool_read")
            return result
        require(self.level == 2)
        if op in ("replace", "create"):
            path, before, after, preview = plan(self.root, op, name, args)
            with self._waiting("Aguardando aprovação no privado"):
                require(self.review and await self.review(self, preview))
            await self.guard()
            security.policy.audit.history("tool_approved")
            publish(self.root, name, path, before, after)
            first = self.files.get(path, (before,))[0]
            self.files[path] = first, after
            security.policy.record("tool_write")
            return "Alteração gravada."
        require(op in ("check", "commit"))
        return await self.check(op, args["text"])

    async def check(self, op, text):
        started = time.monotonic()
        require(isinstance(text, str))
        if op == "commit":
            require(self.files and len(self.files) <= 10 and 3 <= len(text) <= 180 and text.isprintable())
            require(all(before is not None for before, after in self.files.values()))
            paths = [p.relative_to(self.root).as_posix() for p in self.files]
            cmd = ["git.exe", "--literal-pathspecs", "commit", "--only", "-m", safe(text), "--", *paths]
        else:
            cmd = list(CHECKS[text])
        env = clean_environment()
        exe = shutil.which(cmd[0], path=env["PATH"])
        require(exe and Path(exe).is_absolute() and self.root not in Path(exe).resolve().parents)
        cmd[0] = str(Path(exe).resolve(strict=True))
        if text in ("npm-test", "npm-build") and op == "check":
            cmd.insert(1, str(Path(exe).parent / "node_modules/npm/bin/npm-cli.js"))
        prompt = (f"Projeto · {self.root}\nConta · {self.route.title}\nConversa · {self.view.thread_id[:8]}\n\n{subprocess.list2cmdline(cmd)}\n\n"
                  "Executa fora do isolamento com seus direitos no Windows. Scripts e hooks podem acessar a rede "
                  "e outros arquivos. Confira o código antes de autorizar. Executar uma vez?")
        require(len(prompt) < 1450)
        if self.review:
            await self.review.local(self, op)
        await self.guard()
        with self._waiting("Aguardando aprovação no PC"):
            require(await asyncio.to_thread(confirm_at_pc, prompt, "Telecode AI · Aprovação local"))
        await self.guard()
        if op == "commit":
            for p, (before, after) in self.files.items():
                rel = p.relative_to(self.root).as_posix()
                require(read(resolve(self.root, rel)) == after)
                result = await asyncio.to_thread(subprocess.run,
                    [cmd[0], "show", "HEAD:./"+rel], cwd=self.root, env=env, stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=5, creationflags=subprocess.CREATE_NO_WINDOW)
                require(result.returncode == 0 and result.stdout.replace(b"\r\n", b"\n") ==
                        before.encode().replace(b"\r\n", b"\n"))
        await self.guard()
        if op == "commit":
            staged = await asyncio.to_thread(subprocess.run,
                [cmd[0], "--literal-pathspecs", "diff", "--cached", "--quiet", "--", *paths],
                cwd=self.root, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, timeout=5, creationflags=subprocess.CREATE_NO_WINDOW)
            require(staged.returncode == 0)
            await self.guard()
            for p, (_, after) in self.files.items():
                require(read(resolve(self.root, p.relative_to(self.root).as_posix())) == after)
        require(self.deadline - time.monotonic() > 65 and time.monotonic() - started < 100)
        security.policy.audit.history("tool_local")
        proc = await asyncio.create_subprocess_exec(*cmd, cwd=self.root, env=env,
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            result = await asyncio.wait_for(proc.wait(), 60)
        finally:
            if proc.returncode is None:
                proc.kill()
                await proc.wait()
        security.policy.record("tool_failed" if result else "tool_done")
        if op == "commit" and not result:
            self.files.clear()
        return f"Processo concluído com código {result}. Saída mantida fora do Telegram."
