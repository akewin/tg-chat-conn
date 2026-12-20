"""Permissões locais por pareamento e pasta. Nunca aceite comandos livres."""
import asyncio
import hashlib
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

MODES = ("💬 Conversa", "🔎 Análise", "🛠 Desenvolvimento", "📲 Desenvolvimento remoto")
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


def postgres_enabled(gate, root):
    owner = gate.paired_user_id()
    saved = preferences(gate, owner, scope_for(gate, owner))
    key, identity = folder(root)
    return saved.get("postgres_tests", {}).get(key) == identity and configure(gate, root) in (2, 3)


def configure(gate, root, level=None, *, postgres=False):
    owner = gate.paired_user_id()
    scope = scope_for(gate, owner)
    saved = preferences(gate, owner, scope)
    modes = saved.setdefault("execution", {})
    key = project_key(root)
    if level is None:
        if key not in modes:
            return 0
        entry = modes[key]
        require(entry[1:] == folder(root)[1] and entry[0] in (1, 2, 3))
        return entry[0]
    require(type(level) is int and level in range(4))
    if level:
        modes[key] = [level, *folder(root)[1]]
    else:
        modes.pop(key, None)
    profiles = saved.setdefault("postgres_tests", {})
    if postgres is True and level in (2, 3):
        profiles[key] = folder(root)[1]
    else:
        profiles.pop(key, None)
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
        count = args.get("count", 200)
        require(type(count) is int and 1 <= count <= 200)
        return "".join(lines[start-1:start-1+count])[:12000]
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


class EditError(DesktopError):
    def __init__(self, code):
        self.code = code
        super().__init__(security.EDIT_ERRORS[code])


def review_pages(preview):
    """Dividir a prévia completa sem truncar, respeitando pares UTF-16."""
    heading, _, body = preview.partition("\n")
    room = 2800 - len(heading.encode("utf-16-le")) // 2
    pages = []
    while body:
        if len(pages) >= 16:
            raise EditError("edit_pages")
        size = 0
        cut = 0
        for char in body:
            size += 2 if ord(char) > 65535 else 1
            if size > room:
                break
            cut += 1
        if cut < len(body):
            line = body.rfind("\n", 0, cut)
            if line > 0:
                cut = line + 1
        pages.append(heading + "\n" + body[:cut])
        body = body[cut:]
    return pages


def grouped_plan(root, name, args):
    edits = args["edits"]
    require(set(args) == {"op", "path", "edits"} and args["op"] == "replace"
            and isinstance(edits, list) and 2 <= len(edits) <= 8 and isinstance(name, str))
    parts = []
    size = len(name)
    for pair in edits:
        require(isinstance(pair, dict) and set(pair) == {"old", "text"}
                and all(isinstance(value, str) for value in pair.values()))
        size += len(pair["old"]) + len(pair["text"])
        if size > 16000:
            raise EditError("edit_size")
        # Every fragment is checked against the same original, never against a prior edit.
        path, before, changed, preview = plan(root, "replace", name, pair)
        if parts and before != original:
            raise EditError("edit_changed")
        original = before
        old = pair["old"]
        if "\r\n" in before:
            old = old.replace("\r\n", "\n").replace("\n", "\r\n")
        start = before.index(old)
        end = start + len(old)
        parts.append((start, end, changed[start:len(changed)-(len(before)-end)], preview))
    parts.sort()
    after = original
    boundary = len(original)
    for start, end, replacement, _ in reversed(parts):
        if end > boundary:
            raise EditError("edit_overlap")
        after = after[:start] + replacement + after[end:]
        boundary = start
    require(len(after.encode()) <= 512000 and after != original)
    safe(after)
    preview = f"{name} · {len(parts)} alterações em uma gravação\n" + "\n\n".join(p[3] for p in parts)
    review_pages(preview)
    return path, original, after, preview


def plan(root, op, name, args):
    if "edits" in args:
        return grouped_plan(root, name, args)
    new = op == "create"
    path = resolve(root, name, new=new)
    require(path.name.lower() not in {"agents.md", "claude.md", "conftest.py"})
    text, old = args["text"], args.get("old", "")
    require(isinstance(text, str) and isinstance(old, str))
    if len(text)+len(old)+len(name) > 16000:
        raise EditError("edit_size")
    require(all(c in "\n\t\r" or not unicodedata.category(c).startswith(("C", "Zl", "Zp")) for c in old+text))
    require(all("\r" not in s.replace("\r\n", "") for s in (old, text)))
    if new:
        require(not old and not os.path.lexists(path) and text.strip())
        before, after = None, text
    else:
        before = read(path)
        if "\r\n" in before:
            old, text = [x.replace("\r\n", "\n").replace("\n", "\r\n") for x in (old, text)]
        if not old.strip() or old == text:
            raise EditError("edit_same")
        matches = before.count(old)
        if matches != 1:
            raise EditError("edit_many" if matches else "edit_missing")
        after = before.replace(old, text, 1)
    safe(after)
    require(len(after.encode()) <= 512000)
    context = f"linha {before[:before.index(old)].count(chr(10))+1}" if before is not None else "novo arquivo"
    preview = f"{name} · {context}\n"
    for prefix, fragment in (("−", old), ("+", text)):
        if fragment:
            preview += "\n" + "\n".join(prefix + " " + line for line in fragment.replace("\r\n", "\n").split("\n"))
    review_pages(preview)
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
            if read(path) != before:
                raise EditError("edit_changed")
            import ctypes
            replace = ctypes.WinDLL("kernel32", use_last_error=True).ReplaceFileW
            replace.argtypes = [ctypes.c_wchar_p]*3 + [ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p]
            require(replace(str(path), str(temp), None, 0, None, None))
    finally:
        temp.unlink(missing_ok=True)


class ProjectWatch:
    """Observe subtree writes during consent, including newly added build inputs."""
    def __init__(self, root):
        import ctypes
        from ctypes import wintypes as w
        dll = ctypes.WinDLL("kernel32", use_last_error=True)
        create = dll.FindFirstChangeNotificationW
        create.argtypes = [w.LPCWSTR, w.BOOL, w.DWORD]
        create.restype = w.HANDLE
        self.wait = dll.WaitForSingleObject
        self.wait.argtypes = [w.HANDLE, w.DWORD]
        self.wait.restype = w.DWORD
        self.close = dll.FindCloseChangeNotification
        self.close.argtypes = [w.HANDLE]
        self.close.restype = w.BOOL
        # File/dir names, attributes, size, last write, creation and ACL; exclude reads.
        self.handle = create(str(root), True, 0x15F)
        if self.handle in (None, w.HANDLE(-1).value):
            raise EditError("remote_watch")

        self.details = []
        for mask, reason in ((3, "remote_names"), (0x104, "remote_acl")):
            handle = create(str(root), True, mask)
            if handle not in (None, w.HANDLE(-1).value):
                self.details.append((handle, reason))

    def dispose(self):
        for handle, _ in self.details:
            self.close(handle)
        self.close(self.handle)

    def verify(self):
        if self.wait(self.handle, 0) != 258:
            for handle, reason in self.details:
                if self.wait(handle, 0) == 0:
                    raise EditError(reason)
            raise EditError("remote_changed")


def postgres_bin():
    base = Path(os.environ["ProgramFiles"]) / "PostgreSQL"
    for version in ("18", "17", "16"):
        directory = base / version / "bin"
        if all((directory / name).is_file() and (directory / name).resolve() == directory / name
               for name in ("initdb.exe", "postgres.exe", "pg_ctl.exe")):
            return directory
    raise EditError("remote_profile")


def command_snapshot(cmd, postgres=None):
    digest = hashlib.sha256()
    for path in [cmd[0]] + ([cmd[1]] if cmd[1].endswith("npm-cli.js") else []):
        with open(path, "rb") as stream:
            digest.update(hashlib.file_digest(stream, "sha256").digest())
    if postgres:
        for name in ("initdb.exe", "postgres.exe", "pg_ctl.exe"):
            with (postgres / name).open("rb") as stream:
                digest.update(hashlib.file_digest(stream, "sha256").digest())
    return digest.digest()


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
        except (Exception, asyncio.CancelledError) as exc:
            if isinstance(exc, EditError):
                security.policy.record(exc.code)
                meter = getattr(self.rpc, "meter", None)
                if meter and meter.client == self.client_id:
                    meter.edit_issue = str(exc)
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
        require(self.level in (2, 3))
        if op in ("replace", "create"):
            path, before, after, preview = plan(self.root, op, name, args)
            require(self.review)
            self.review_message = self.review_valid = None
            result = "⚠️ Gravação não confirmada. Confira o arquivo antes de repetir."
            try:
                where = getattr(self.review, "__dict__", {}).get("location")
                with self._waiting("Aguardando aprovação " + (where(self) if where else "no privado")):
                    if not await self.review(self, preview):
                        raise EditError("review_no")
                await self.guard()
                if self.review_valid and not self.review_valid():
                    raise EditError("review_expired")
                security.policy.audit.history("tool_approved")
                publish(self.root, name, path, before, after)
                first = self.files.get(path, (before,))[0]
                self.files[path] = first, after
                security.policy.record("tool_write")
                result = "✅ Alteração gravada no PC."
                return "Alteração gravada."
            except EditError as exc:
                result = "🔒 " + str(exc)
                raise
            finally:
                if self.review_message:
                    try:
                        await asyncio.wait_for(self.review_message.edit_text(result, reply_markup=None), 3)
                    except Exception:
                        pass
                    self.review_message = None
        require(op in ("check", "commit"))
        return await self.check(op, args["text"])

    async def check(self, op, text):
        self.watch = None
        self.command_review = self.level == 3 and security.policy.level in (0, 1)
        self.review_message = self.review_valid = None
        outcome = "⚠️ Execução sem confirmação. Confira o estado do projeto."
        try:
            outcome = await self._command(op, text)
            return outcome
        except EditError as exc:
            outcome = "🔒 " + str(exc)
            raise
        finally:
            if self.watch:
                self.watch.dispose()
                self.watch = None
            self.command_review = False
            if self.review_message and self.progress_valid():
                try:
                    await asyncio.wait_for(self.review_message.edit_text(outcome, reply_markup=None), 3)
                except Exception:
                    pass
                self.review_message = None

    async def _command(self, op, text):
        require(isinstance(text, str))
        postgres = None
        if op == "commit":
            require(self.files and len(self.files) <= 10 and 3 <= len(text) <= 180 and text.isprintable())
            require(all(before is not None for before, after in self.files.values()))
            paths = [p.relative_to(self.root).as_posix() for p in self.files]
            cmd = ["git.exe", "--literal-pathspecs", "commit", "--only", "-m", safe(text), "--", *paths]
        else:
            if text == "dotnet-postgres":
                if not postgres_enabled(self.service.gate, self.root):
                    raise EditError("remote_profile")
                postgres = postgres_bin()
            cmd = list(CHECKS["dotnet-test" if postgres else text])
            if text.startswith("dotnet-") and (self.root / "backend").is_dir() and not any(
                    list(self.root.glob(ext)) for ext in ("*.sln", "*.slnx", "*.csproj")):
                backend = resolve(self.root, "backend", directory=True)
                if any(backend.glob("*.sln*")):
                    cmd.insert(2, "backend")
        env = clean_environment()
        exe = shutil.which(cmd[0], path=env["PATH"])
        require(exe and Path(exe).is_absolute() and self.root not in Path(exe).resolve().parents)
        cmd[0] = str(Path(exe).resolve(strict=True))
        if text in ("npm-test", "npm-build") and op == "check":
            cmd.insert(1, str(Path(exe).parent / "node_modules/npm/bin/npm-cli.js"))
        prompt = (f"Projeto · {self.root}\nConta · {self.route.title}\nConversa · {self.view.thread_id[:8]}\n\n{subprocess.list2cmdline(cmd)}\n\n"
                  "Executa fora do isolamento com seus direitos no Windows. Scripts e hooks podem acessar a rede "
                  "e outros arquivos. Confira o código antes de autorizar. Executar uma vez?")
        context = f"\nPostgreSQL descartável em loopback · {postgres}" if postgres else ""
        prompt += context
        require(len(prompt) < 1450)
        if self.command_review:
            require(self.review)
            protection = security.policy.level
            self.watch = ProjectWatch(self.root)
            snapshot = await asyncio.to_thread(command_snapshot, cmd, postgres)
            await self.guard()
            require(security.policy.level == protection)
            preview = safe(subprocess.list2cmdline(cmd) + context + "\n\n⚠️ Scripts e hooks podem acessar arquivos "
                           "e rede fora do projeto, mesmo com a tela bloqueada.")
            where = getattr(self.review, "__dict__", {}).get("location")
            with self._waiting("Aguardando aprovação " + (where(self) if where else "no Telegram")):
                if not await self.review(self, preview):
                    raise EditError("remote_no")
            await self.guard()
            require(self.review_valid and self.review_valid() and security.policy.level == protection)
        else:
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
        if self.command_review:
            if snapshot != await asyncio.to_thread(command_snapshot, cmd, postgres):
                raise EditError("remote_binary")
            await self.guard()
            require(security.policy.level == protection and self.review_valid())
            for p, (_, after) in self.files.items():
                require(read(resolve(self.root, p.relative_to(self.root).as_posix())) == after)
            self.watch.verify()
        if postgres and not postgres_enabled(self.service.gate, self.root):
            raise EditError("remote_profile")
        if self.deadline - time.monotonic() < 15:
            raise EditError("remote_budget")
        security.policy.audit.history("remote_" + op if self.command_review else "tool_local")
        from core.project_process import execute
        result, report = await execute(self, cmd, env, text if op == "check" else "commit", postgres)
        if op == "commit" and not result:
            self.files.clear()
        return report
