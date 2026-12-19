"""Mídia do chat. Só imagens tipadas, sem argumentos, logs ou resultados textuais."""
import base64
import binascii
import io
import re
import tempfile
from pathlib import Path
from urllib.parse import unquote

from PIL import Image, ImageOps

from core.desktop_rpc import DesktopError

MAX_SOURCE = 10 * 1024 * 1024
MAX_BATCH = 6 * 1024 * 1024
MAX_COUNT = 10


def computer_item(item):
    return (item.get("type") == "mcpToolCall"
            and item.get("server") in ("cua_repl", "mcp__cua_repl", "computer_use", "chrome")
            and item.get("tool") in ("js", "screenshot", "computer", "browser_screenshot"))


def screenshots(item):
    if not computer_item(item) or item.get("status") != "completed":
        return
    result = item.get("result")
    if not isinstance(result, dict) or result.get("isError"):
        return
    for part in result.get("content") or ():
        if not isinstance(part, dict) or part.get("type") != "image":
            continue
        mime, data = part.get("mimeType"), part.get("data")
        if (mime in ("image/png", "image/jpeg", "image/webp") and isinstance(data, str)
                and 0 < len(data) <= MAX_SOURCE * 4 // 3):
            yield "data:" + mime + ";base64," + data


def jpeg(data, edge=1920):
    if not data or len(data) > MAX_SOURCE:
        raise ValueError("Tamanho de imagem inválido.")
    with Image.open(io.BytesIO(data), formats=["PNG", "JPEG", "WEBP"]) as image:
        if image.width * image.height > 32_000_000 or max(image.size) > 20 * min(image.size):
            raise ValueError("Dimensões de imagem inválidas.")
        image.thumbnail((edge, edge), Image.Resampling.LANCZOS)
        photo = ImageOps.exif_transpose(image)
        if photo.has_transparency_data:
            rgba = photo.convert("RGBA")
            photo = Image.new("RGB", photo.size, "white")
            photo.paste(rgba, mask=rgba.getchannel("A"))
        out = io.BytesIO()
        photo.convert("RGB").save(out, "JPEG", quality=88, optimize=True)
        return out.getvalue()


def photo_inputs(photos):
    if (not isinstance(photos, tuple) or len(photos) > MAX_COUNT
            or any(not isinstance(p, bytes) or not p.startswith(b"\xff\xd8") or not p.endswith(b"\xff\xd9")
                   for p in photos) or sum(map(len, photos)) > MAX_BATCH):
        raise DesktopError("Lote de fotos inválido. Envie menos imagens.")
    return [{"type": "image", "url": "data:image/jpeg;base64," + base64.b64encode(p).decode("ascii")}
            for p in photos]


def local_photo(value, root, *, clipboard=False):
    if not isinstance(value, str) or not value or len(value) > 1024:
        return None
    raw = unquote(value)
    if re.match(r"^/[A-Za-z]:/", raw):
        raw = raw[1:]
    if raw.startswith(("\\\\", "//")) or ":" in raw[2:] or "://" in raw:
        return None
    path = Path(raw)
    if not path.is_absolute():
        path = root / path
    if clipboard and re.fullmatch(r"codex-clipboard-[0-9a-f-]{36}\.png", path.name):
        root = Path(tempfile.gettempdir())
    if (path.suffix.lower() not in (".png", ".jpg", ".jpeg", ".webp") or not path.is_relative_to(root)
            or any(part.startswith(".") or part.lower() in ("data", "node_modules")
                   for part in path.relative_to(root).parts)
            or root.resolve() != root or path.resolve() != path or not path.is_file()):
        return None
    if path.stat().st_nlink != 1 or path.stat().st_size > MAX_SOURCE:
        return None
    with path.open("rb") as handle:
        return handle.read(MAX_SOURCE + 1)


def public_photos(turn, project, home, tid, *, include_user=True):
    """Anexos, imagens geradas, capturas do Codex e Markdown explícito do assistente."""
    seen = set()
    for item in turn.get("items", ()):
        kind = item.get("type")
        sources = []
        if kind == "userMessage" and include_user:
            for part in item.get("content", ()):
                if part.get("type") == "localImage":
                    sources.append(("Você", part.get("path"), project))
                elif part.get("type") == "image":
                    sources.append(("Você", part.get("url"), None))
        elif computer_item(item):
            sources.extend(("🖥 Codex", url, None) for url in screenshots(item))
        elif kind == "imageGeneration" and item.get("status") in ("completed", "success"):
            sources.append(("Codex", item.get("savedPath"), home / "generated_images" / tid))
            sources.append(("Codex", item.get("savedPath"), project))
        elif kind == "agentMessage":
            for ref in re.findall(r"!\[[^\]\n]*\]\(([^)\n]+)\)", item.get("text") or ""):
                sources.append(("Codex", ref.strip(" <>"), project))
                sources.append(("Codex", ref.strip(" <>"), home / "generated_images" / tid))
        for label, value, root in sources:
            if not isinstance(value, str) or value in seen:
                continue
            try:
                if root is None:
                    head, _, body = value.partition(",")
                    if head not in ("data:image/jpeg;base64", "data:image/png;base64", "data:image/webp;base64"):
                        continue
                    if len(body) > MAX_SOURCE * 4 // 3:
                        continue
                    data = base64.b64decode(body, validate=True)
                else:
                    data = local_photo(value, root, clipboard=label == "Você")
                if data:
                    yield label, jpeg(data)
                    seen.add(value)
            except (OSError, ValueError, RuntimeError, Image.DecompressionBombError, binascii.Error):
                continue
