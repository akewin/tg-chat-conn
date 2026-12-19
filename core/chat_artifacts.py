"""Arquivos publicados explicitamente na resposta do assistente."""
import io
import json
import os
import re
import zipfile
from PIL import Image
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote

from core.desktop import check_visible
from core.desktop_rpc import DesktopError
from core.turn_media import MAX_SOURCE, jpeg


@dataclass(frozen=True)
class Attachment:
    name: str
    data: bytes
    label: str


PICTURES = {".png", ".jpeg", ".jpg", ".webp"}
PAGES = {".html", ".htm", ".svg"}
FILES = PAGES | PICTURES | {".zip", ".pdf", ".md", ".csv", ".xlsx", ".pptx", ".docx",
                            ".gif", ".mp4", ".webm", ".mp3", ".wav", ".ogg"}
TOKEN = re.compile(
    r"(?P<fence>```(?P<lang>[^\n]*)\n(?P<code>.*?)```)"
    r"|(?P<visual>\ue200visualize\ue202(?P<spec>[^\ue201]{1,4096})\ue201)"
    r"|!?\[(?P<label>[^\]\n]*)\]\((?P<link><[^>\n]+>|(?:[^()\n]|\([^()\n]*\))+)\)"
    r"|`(?P<inline>[^`\n]+)`"
    r"|(?m:^[ \t]*(?P<bare>(?:[A-Za-z]:[\\/]|\./|/)[^\r\n]{1,1024})[ \t]*$)", re.S)


def local_path(ref):
    raw = unquote(ref.strip(" <>"))
    if raw.startswith("file:///"):
        raw = raw[7:]
    if re.match(r"^/[a-zA-Z]:/", raw):
        raw = raw[1:]
    if (len(raw) > 1024 or raw.startswith(("\\\\", "//")) or ":" in raw[2:]
            or "://" in raw or "\x00" in raw):
        return None
    path = Path(raw)
    if path.suffix.lower() not in FILES or ".." in path.parts or getattr(os.path, "isreserved", lambda p: False)(path):
        return None
    return path


def read_asset(path, root, limit):
    if not path.is_absolute():
        path = root / path
    if not path.is_relative_to(root):
        return None
    if path.is_relative_to(root / ".codex-artifacts"):
        root = root / ".codex-artifacts"
    if any(p.startswith(".") or p.casefold() in ("data", "node_modules", "venv", "secrets")
           for p in path.relative_to(root).parts):
        return None
    if root.resolve() != root or path.resolve() != path or not path.is_file():
        return None
    stat = path.stat()
    if stat.st_nlink != 1 or not 0 < stat.st_size <= limit:
        return None
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) != stat.st_size:
        return None
    if path.suffix.lower() in PAGES | {".md", ".csv", ".css", ".js"}:
        check_visible(data.decode("utf-8-sig"))
    return data


def archived_image(path, archives):
    # Não ler a pasta de outra conversa. Usar a cópia publicada no ZIP do projeto.
    for data in archives:
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                entries = [i for i in archive.infolist() if Path(i.filename).name == path.name]
                if len(entries) == 1 and entries[0].file_size <= MAX_SOURCE:
                    with archive.open(entries[0]) as handle:
                        return handle.read(MAX_SOURCE + 1)
        except (OSError, ValueError, RuntimeError, zipfile.BadZipFile):
            continue


def split_answer(text, project, home, tid):
    if text.lstrip().lower().startswith(("<!doctype html", "<html")) and text.rstrip().lower().endswith("</html>"):
        text = "```html\n" + text + "\n```"
    roots = [project, home / "generated_images" / tid]
    visuals = Path.home() / ".codex" / "visualizations"
    archives, budget, offset = [], 48 * 1024 * 1024, 0
    for match in TOKEN.finditer(text):
        try:
            data = None
            label = match["label"] or ""
            if match["fence"]:
                if match["lang"].strip().lower() != "html" or "</html>" not in match["code"].lower():
                    continue
                path = Path("visualizacao.html")
                data = match["code"].encode()
            else:
                ref = match["link"] or match["inline"] or match["bare"]
                if match["visual"]:
                    ref = json.loads(match["spec"])["path"]
                path = local_path(ref)
                if not path:
                    continue
                if not match["link"] and path.suffix.lower() not in PAGES | PICTURES:
                    continue
                allowed = roots
                if path.is_relative_to(visuals):
                    parts = path.relative_to(visuals).parts
                    if len(parts) >= 5 and parts[3] == tid and all(p.isdigit() for p in parts[:3]):
                        allowed = [visuals.joinpath(*parts[:4])]
                    elif path.suffix.lower() in PICTURES:
                        data = archived_image(path, archives)
                for root in allowed:
                    if data:
                        break
                    data = read_asset(path, root, min(budget, 32 * 1024 * 1024))
            if not data or len(data) > budget:
                if match["inline"]:
                    continue
                part = "📎 " + (label or path.name) + " · arquivo indisponível para envio"
            else:
                budget -= len(data)
                if path.suffix.lower() == ".zip":
                    archives.append(data)
                if path.suffix.lower() in PICTURES:
                    part = (label[:160] or "Codex", jpeg(data))
                else:
                    part = Attachment(path.name, data, label[:160])
        except (ValueError, TypeError, KeyError, AttributeError, RuntimeError, DesktopError, OSError,
                Image.DecompressionBombError):
            if match["inline"]:
                continue
            part = "📎 Arquivo indisponível para envio."
        if text[offset:match.start()].strip():
            yield text[offset:match.start()].strip()
        yield part
        offset = match.end()
    if text[offset:].strip():
        yield text[offset:].strip()
