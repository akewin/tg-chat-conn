"""Helper isolado do Windows. O fechamento do Job encerra apenas os descendentes desta execução."""
import ctypes
from ctypes import wintypes as w
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys


def contain():
    dll = ctypes.WinDLL("kernel32", use_last_error=True)
    create = dll.CreateJobObjectW
    create.argtypes = [w.LPVOID, w.LPCWSTR]
    create.restype = w.HANDLE
    configure = dll.SetInformationJobObject
    configure.argtypes = [w.HANDLE, w.INT, w.LPVOID, w.DWORD]
    assign = dll.AssignProcessToJobObject
    assign.argtypes = [w.HANDLE, w.HANDLE]

    class Basic(ctypes.Structure):
        _fields_ = [("times", ctypes.c_int64 * 2), ("flags", w.DWORD),
                    ("min", ctypes.c_size_t), ("max", ctypes.c_size_t), ("active", w.DWORD),
                    ("affinity", ctypes.c_size_t), ("priority", w.DWORD), ("scheduling", w.DWORD)]

    class Extended(ctypes.Structure):
        _fields_ = [("basic", Basic), ("io", ctypes.c_uint64 * 6), ("memory", ctypes.c_size_t * 4)]

    limits = Extended()
    limits.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    job = create(None, None)
    # Handle não herdável, mantido pelo próprio helper até a saída.
    if not job or not configure(job, 9, ctypes.byref(limits), ctypes.sizeof(limits)) or not assign(job, -1):
        raise ctypes.WinError(ctypes.get_last_error())


def postgres_test(binary, root, command):
    # Somente cluster novo. Sem URL, serviço ou credencial fornecidos pelo usuário.
    password = secrets.token_hex(32)
    data = root / "db"
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    pwfile = root / "init.pw"
    try:
        with pwfile.open("x", encoding="ascii") as stream:
            stream.write(password + "\n")
        subprocess.run([binary/"initdb.exe", "-D", data, "-U", "postgres", "--auth=scram-sha-256",
                        f"--pwfile={pwfile}", "--encoding=UTF8", "--locale=C"], cwd=root,
                       stdin=subprocess.DEVNULL, check=True, timeout=90)
    finally:
        pwfile.unlink(missing_ok=True)
    ctl = [binary/"pg_ctl.exe", "-D", data, "-w", "-t", "60"]
    subprocess.run([*ctl, "-o", f"-h 127.0.0.1 -p {port}", "start"], cwd=root, check=True, timeout=75)
    try:
        connection = (f"Host=127.0.0.1;Port={port};Username=postgres;Password={password};"
                      "Database=postgres;SSL Mode=Disable;Pooling=false")
        return subprocess.call(command, stdin=subprocess.DEVNULL, env={**os.environ, "SPOROS_TEST_POSTGRES": connection})
    finally:
        subprocess.run([*ctl, "-m", "fast", "stop"], cwd=root, check=True, timeout=75)


if __name__ == "__main__":
    contain()
    if sys.argv[1] == "--postgres":
        raise SystemExit(postgres_test(Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4:]))
    raise SystemExit(subprocess.call(sys.argv[1:], stdin=subprocess.DEVNULL))
