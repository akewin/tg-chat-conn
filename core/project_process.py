"""Execução limitada. Somente códigos conhecidos e categorias fixas saem do processo."""
import asyncio
from contextlib import suppress
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

from core import security


def budget(name):
    if name.endswith("-test") or name == "dotnet-postgres":
        return 1800, "Testes"
    if name.endswith("-build"):
        return 900, "Build"
    return 60, "Verificação ou commit"


def diagnostic(data):
    # Saída de ferramentas é entrada não confiável. Nunca repassar linhas ou caminhos.
    codes = list(dict.fromkeys(re.findall(rb"\b(?:CS|MSB|NETSDK|NU|TS|CA)[0-9]{3,5}\b", data)))[:6]
    labels = [code.decode("ascii") for code in codes]
    lower = data.lower()
    for pattern, hint in (
        (b"msb1003", "projeto ou solução ausente na pasta"),
        (b"msb1011", "mais de um projeto ou solução"),
        (b"netsdk1004", "restauração de dependências necessária"),
        (b"permission denied", "acesso negado"),
        (b"connection refused", "conexão recusada"),
        (b"postgres", "referência a PostgreSQL"),
        (b"initdb.exe", "falha ao inicializar banco descartável"),
        (b"pg_ctl.exe", "falha ao controlar o serviço de teste"),
        (b"ctypes.winerror", "Windows não confirmou o isolamento do processo"),
        (b"assertionerror", "asserção falhou"),
        (b"modulenotfounderror", "módulo ausente"),
        (b"syntaxerror", "erro de sintaxe"),
        (b"timed out", "tempo esgotado"),
        (b"missing script", "script ausente"),
        (b"trailing whitespace", "espaços no fim da linha"),
    ):
        if pattern in lower:
            labels.append(hint)
    return " · ".join(labels[:9]) or "Sem diagnóstico reconhecido. Consulte a execução local."


async def collect(proc):
    tail = bytearray()
    stream = getattr(proc, "stdout", None)
    if stream:
        while chunk := await stream.read(16384):
            tail.extend(chunk)
            if len(tail) > 131072:
                del tail[:-131072]
    return await proc.wait(), tail


async def execute(run, cmd, env, name, postgres=None):
    if postgres:
        with tempfile.TemporaryDirectory(prefix="telecode-pg-") as folder:
            return await supervise(run, ["--postgres", str(postgres), folder, *cmd], env, name)
    return await supervise(run, cmd, env, name)


async def supervise(run, cmd, env, name):
    from core.project_access import EditError
    limit, label = budget(name)
    started = time.monotonic()
    timeout = getattr(run, "turn_timeout", None)
    original = timeout.when() if timeout else None
    # Só o processo já autorizado desconta tempo do turno, nunca a revisão.
    run.deadline += limit
    if timeout:
        timeout.reschedule(original + limit)
    try:
        proc = await asyncio.create_subprocess_exec(
            sys.executable, "-I", "-S", "-B", str(Path(__file__).with_name("project_worker.py")), *cmd,
            cwd=run.root, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW)
        task = asyncio.create_task(collect(proc))
        try:
            async with asyncio.timeout(max(0, limit - (time.monotonic() - started))):
                last = -30
                with run._waiting(label + " em execução"):
                    while True:
                        elapsed = int(time.monotonic() - started)
                        if elapsed >= limit:
                            raise EditError("remote_timeout")
                        if run.review_message and elapsed - last >= 30:
                            await run.guard()
                            if not run.progress_valid():
                                raise EditError("review_invalid")
                            last = elapsed
                            with suppress(Exception):
                                await asyncio.wait_for(run.review_message.edit_text(
                                    f"⚙️ {label} em execução\n\n⏱ {elapsed//60:02}:{elapsed%60:02} de {limit//60} min",
                                    reply_markup=None), 3)
                        if (await asyncio.wait([task], timeout=5))[0]:
                            result, output = task.result()
                            break
                        await run.guard()
                        if run.review_message and not run.progress_valid():
                            raise EditError("review_invalid")
        except TimeoutError:
            raise EditError("remote_timeout") from None
        finally:
            if proc.returncode is None:
                with suppress(ProcessLookupError):
                    proc.kill()
            await asyncio.gather(task, return_exceptions=True)
            await proc.wait()
        security.policy.record("tool_failed" if result else "tool_done")
        await run.guard()
        if run.review_message and not run.progress_valid():
            raise EditError("review_invalid")
        detail = "\n🔎 " + diagnostic(output) if result else ""
        return result, f"{label} · código {result} · {int(time.monotonic()-started)} s{detail}"
    finally:
        elapsed = min(limit, time.monotonic() - started)
        run.deadline -= limit - elapsed
        if timeout and not timeout.expired():
            timeout.reschedule(original + elapsed)
