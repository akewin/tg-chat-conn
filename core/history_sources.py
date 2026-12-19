"""Visão transitória das origens de um tópico, sem copiar históricos."""
import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path

from core.command_names import command_ref
from core.desktop_rpc import DesktopError, canonical_id

ERROR = "Não foi possível confirmar a integridade dos arquivos de origem. Envio bloqueado."


class SourceError(DesktopError):
    """Diagnóstico seguro, sem caminhos nem conteúdo da conversa."""


class SourceBusy(SourceError):
    def __init__(self, tid):
        self.tid = tid
        super().__init__("O PC está usando uma origem do histórico.")


def require(condition):
    if not condition:
        raise SourceError(ERROR)


def header(path, project):
    if path.suffix == ".zst":
        from compression import zstd
        stream = zstd.open(path, "rb")
    else:
        stream = path.open("rb")
    with stream:
        line = stream.readline(4 * 1024 * 1024)
    require(line.endswith(b"\n"))
    record = json.loads(line)
    data = record["payload"]
    require(record["type"] == "session_meta" and canonical_id(data["id"])
            and project.samefile(data["cwd"]))
    return data


def find(root, uid, known=()):
    require(canonical_id(uid))
    candidates = [p for folder, prefix in (("sessions", "*/*/*/"), ("archived_sessions", ""))
                  for p in (root / folder).glob(prefix + "rollout-*" + uid + ".jsonl*")
                  if p.name.endswith((uid + ".jsonl", uid + ".jsonl.zst"))]
    if not candidates:
        raise SourceError(f"Falta um arquivo de origem. Aguarde a sincronização e use {command_ref('refresh')}.")
    if len(candidates) != 1:
        raise SourceError("Há mais de um arquivo para a mesma origem. Envio bloqueado.")
    path = candidates[0]
    require(path.resolve(strict=True) == path and path.is_file() and path.stat().st_nlink == (2 if path in known else 1))
    return path


class Sources(list):
    def __init__(self):
        super().__init__()
        self.predecessors = []
        self.compressed = []


def validate_compressed(entries):
    """Confere cada fluxo inteiro sem gravar texto descompactado."""
    from compression import zstd
    try:
        remaining = 4 * 1024**3
        for path, offset in entries:
            size = 0
            with zstd.open(path, "rb") as stream:
                while chunk := stream.read(1024**2):
                    remaining -= len(chunk)
                    require(remaining >= 0)
                    if size < offset <= size + len(chunk):
                        require(chunk[offset - size - 1] == 10)
                    size += len(chunk)
            require(size >= offset)
    except (EOFError, OSError, zstd.ZstdError, SourceError):
        raise SourceError("Origem compactada incompleta, inválida ou acima do limite de leitura. Envio bloqueado.") from None


def predecessor(root, project, path, uid, tid, session, known=(), guarded=()):
    """A trava de outra conversa não identifica qual segmento ela escreve."""
    if not canonical_id(session):
        return False
    # Um segmento ainda sem compressão só é elegível sob a guarda de
    # expose, com identidade própria e diferente do arquivo inicial.
    plain = path.suffix != ".zst"
    if plain and (path not in guarded or uid == tid or not path.name.endswith(f"-{tid}_{uid}.jsonl")):
        return False
    try:
        index = root / "state_5.sqlite"
        if index.resolve(strict=True) != index or index.stat().st_nlink != 1:
            return False
        with closing(sqlite3.connect(index.as_uri() + "?mode=ro", uri=True, timeout=1)) as db:
            row = db.execute("SELECT rollout_path, cwd FROM threads WHERE id=? AND archived=0",
                             (tid,)).fetchone()
        if not row or not project.samefile(row[1]):
            return False
        # Reconstruir sob sessions mesmo se o caminho vier com o prefixo longo do Windows.
        indexed = Path(row[0])
        if not indexed.is_absolute() or len(indexed.parts) < 5:
            return False
        current = root.joinpath("sessions", *indexed.parts[-4:])
        stem = current.stem
        if (current.suffix != ".jsonl" or not stem.startswith("rollout-")
                or not stem.endswith("-" + tid + "_" + stem[-36:])
                or not canonical_id(stem[-36:]) or stem[-36:] == uid
                or current.resolve(strict=True) != current or not current.samefile(indexed)
                or current.samefile(path) or current.stat().st_nlink != 1):
            return False
        active = header(current, project)
        seen = {stem[-36:]}
        while len(seen) < 64:
            if active["id"] != tid or active.get("session_id") != session:
                return False
            base = active.get("history_base") or {}
            parent = base.get("rollout_id") or base.get("thread_id")
            offset = base.get("end_byte_offset")
            if parent in seen or type(offset) is not int or offset <= 0:
                return False
            if parent == uid:
                return not plain or path.stat().st_size >= offset
            seen.add(parent)
            previous = find(root, parent, known)
            if previous.suffix == ".jsonl":
                if (previous not in guarded or previous.stat().st_size < offset
                        or not previous.name.endswith(f"-{tid}_{parent}.jsonl")):
                    return False
            elif not previous.name.endswith(f"-{tid}_{parent}.jsonl.zst"):
                return False
            active = header(previous, project)
        return False
    except (OSError, sqlite3.Error, KeyError, TypeError, ValueError, DesktopError):
        return False


def expose(stack, home, root, target, tid, project):
    # Um handle aberto sem FILE_SHARE_WRITE impede escrita por qualquer nome.
    # DELETE_ON_CLOSE remove apenas o nome temporário, inclusive se o bot cair.
    import _winapi
    from core.conversation_lock import writer_in_use

    # No executor do próprio Desktop não há nomes temporários. As mesmas
    # conferências e handles de leitura protegem toda a cadeia até o fim.
    require(root.resolve() == root and (home is None or home.resolve() == home and root != home))
    data = header(target, project)
    require(data["id"] == tid)
    # Um histórico segmentado pode retornar ao arquivo inicial, cujo ID é o
    # da própria conversa. Detectar ciclos pelo ID do arquivo em cada etapa.
    stem = target.name.removesuffix(".jsonl")
    current = stem[-36:]
    require(canonical_id(current) and (stem.endswith("-" + tid)
            or stem.endswith("-" + tid + "_" + current)))
    seen, links = {current}, Sources()
    while (base := data.get("history_base")) is not None:
        uid = base.get("rollout_id") or base["thread_id"]
        require(uid not in seen and len(seen) < 64 and type(base.get("end_byte_offset")) is int and base["end_byte_offset"] > 0)
        seen.add(uid)
        path = find(root, uid)
        try:
            guard = _winapi.CreateFile(str(path), 0x80000000, 1 if home is None else 5, 0, 3, 0, 0)
        except OSError as exc:
            if getattr(exc, "winerror", None) != 32:
                raise
            raise SourceBusy(header(path, project)["id"]) from exc
        stack.callback(_winapi.CloseHandle, guard)
        data = header(path, project)
        name = path.name.removesuffix(".zst").removesuffix(".jsonl")
        require((data["id"] == uid and name.endswith("-" + uid))
                or name.endswith("-" + data["id"] + "_" + uid))
        require(not target.samefile(path))
        # A trava é por conversa, inclusive nos segmentos anteriores dela.
        # Apenas a origem compactada do próprio alvo pode ser lida sob essa
        # trava. O handle continua negando escrita e resume verifica o alvo.
        own_segment = (current != tid and data["id"] == tid and path.suffix == ".zst")
        if not own_segment and writer_in_use(data["id"]):
            proof = (root, project, path, uid, data["id"], data.get("session_id"),
                     tuple(p for p, link, _ in links if p != link),
                     (*[p for p, _, _ in links], path))
            if data["id"] == tid or not predecessor(*proof):
                raise SourceBusy(data["id"])
            links.predecessors.append(proof)
        require(path.suffix == ".zst" or path.stat().st_size >= base["end_byte_offset"])
        if path.suffix == ".zst":
            links.compressed.append((path, base["end_byte_offset"]))
        if home is None:
            links.append((path, path, path.stat()))
            continue
        for folder in (home / "sessions", home / "archived_sessions"):
            require(folder.resolve() == folder and not any(folder.rglob("*" + uid + ".jsonl*")))
        link = home / path.relative_to(root)
        require(link.parent.resolve() == link.parent)
        link.parent.mkdir(parents=True, exist_ok=True)
        require(link.parent.resolve(strict=True) == link.parent)
        os.link(path, link)
        try:
            handle = _winapi.CreateFile(str(link), 0x80010000, 5, 0, 3, 0x04000000, 0)
        except BaseException:
            if link.samefile(path):
                link.unlink()
            raise
        stack.callback(_winapi.CloseHandle, handle)
        links.append((path, link, path.stat()))
    verify(links)
    return links


def verify(links):
    for proof in links.predecessors:
        require(predecessor(*proof))
    for path, link, info in links:
        current = path.stat()
        require(path.resolve() == path and link.resolve() == link and link.samefile(path)
                and current.st_nlink == (1 if path == link else 2) and os.path.samestat(info, current)
                and current.st_size == info.st_size and current.st_mtime_ns == info.st_mtime_ns)
