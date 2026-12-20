"""Entrega incremental dos itens visíveis. Guardar somente identificadores e resumos criptográficos."""
import asyncio
import hashlib
import logging
from pathlib import Path

from bot.desktop_ui import body_pages
from bot.topic_media import publish
from config import Config
from core.chat_artifacts import Attachment, PAGES, split_answer
from core.html_preview import preview
from core.desktop import check_visible
from core.desktop_rpc import DesktopError
from core.turn_media import computer_item, public_photos, screenshots

INTERVAL = 5
logger = logging.getLogger(__name__)


def visible(item):
    kind = item.get("type")
    if kind == "agentMessage":
        return {"type":kind, "text":item.get("text")}
    if kind == "imageGeneration":
        return {k:item.get(k) for k in ("type", "savedPath", "status")}
    if kind == "userMessage":
        return {k:item.get(k) for k in ("type", "content", "clientId")}
    if computer_item(item):
        images = list(screenshots(item))
        if images:
            return {"type":"captures", "frames":images}
    return None


def digest(data):
    return hashlib.sha256(data).hexdigest()[:32]


def parts(items, folder, home, tid, hidden_user=False):
    output, images, counts = [], set(), {}
    for item in items:
        kind = item["type"]
        if kind == "userMessage" and hidden_user:
            continue
        if kind == "userMessage":
            texts = [p.get("text") for p in item.get("content") or [] if p.get("type") == "text"]
        elif kind == "agentMessage":
            texts = [item.get("text")]
        else:
            texts = []
        for text in texts:
            if not text:
                continue
            try:
                check_visible(text)
            except DesktopError:
                text = "🔒 Trecho protegido. Consulte o PC."
            role = "Você" if kind == "userMessage" else "Codex"
            pieces = split_answer(text, folder, home, tid) if kind == "agentMessage" else [text]
            for part in pieces:
                if isinstance(part, Attachment):
                    key = digest(part.name.encode()+part.data)
                    if key not in images:
                        images.add(key)
                        if Path(part.name).suffix.lower() in PAGES:
                            output.append(("p"+key, part))
                        output.append(("d"+key, part))
                elif isinstance(part, tuple):
                    key = "i"+digest(part[1])
                    if key not in images:
                        images.add(key)
                        output.append((key, part))
                else:
                    for body in body_pages([(role, part)]):
                        key = digest(body.text.encode())
                        counts[key] = counts.get(key, 0)+1
                        output.append((f"t{key}.{counts[key]}", body))
        if kind == "agentMessage":
            continue
        if kind == "captures":
            item = dict(type="userMessage", content=[dict(type="image",url=url) for url in item["frames"]])
        for sender, photo in public_photos(dict(items=[item]), folder, home, tid):
            key = "i"+digest(photo)
            if key not in images:
                images.add(key)
                output.append((key, ("🖥 Codex" if kind == "captures" else sender, photo)))
    return output


async def show(room, items, sent, *, hidden_user=False, save=None, check=None, output=None):
    home = Path.home()/".codex" if room.row.get("desktop") else Config.CODEX_HOME
    if output is None:
        output = await asyncio.to_thread(parts, items, Path(room.row["folder"]), home, room.tid, hidden_user)
    pending = [(key, part) for key,part in output if key not in sent]
    while pending:
        if check:
            check()
        key, value = pending.pop(0)
        keys = [key]
        if key.startswith("t"):
            await room.post(value.text, body=value)
        elif key.startswith("p"):
            try:
                frames = await preview(value)
            except Exception as exc:
                logger.warning("Prévia HTML indisponível (%s)", type(exc).__name__)
                frames = []
            if check:
                check()
            if frames:
                await publish(room, [("Prévia", frame) for frame in frames], "Codex")
        elif key.startswith("d"):
            await document(room, value)
        else:
            gallery = [value]
            while len(gallery) < 10 and pending and pending[0][0].startswith("i"):
                key, value = pending.pop(0)
                gallery.append(value)
                keys.append(key)
            await publish(room, gallery, "Codex")
        sent.update(keys)
        if save:
            save(sorted(sent))


async def document(room, value):
    await room.forum.guard()
    room.validate()
    caption = value.label or value.name
    if Path(value.name).suffix.lower() in (".html", ".htm"):
        caption = "🌐 Versão interativa · baixe e abra no navegador"
    result = await room.forum.bot.send_document(chat_id=room.forum.chat, message_thread_id=room.number,
        document=value.data, filename=value.name, caption=caption, protect_content=True, disable_notification=True,
        read_timeout=60, write_timeout=60)
    if result.chat_id != room.forum.chat or result.message_thread_id != room.number:
        raise DesktopError("Destino do arquivo não confirmado.")


class PrivateFeed:
    """Mesma ordem e formatação do tópico na conversa privada pareada."""
    def __init__(self, bot, owner, folder, tid):
        self.bot, self.chat, self.tid = bot, owner, tid
        self.row, self.forum, self.number = dict(folder=folder), self, None

    def validate(self):
        if not Config.is_user_allowed(self.chat):
            raise DesktopError("Pareamento alterado.")

    async def guard(self):
        self.validate()

    async def post(self, text, *, body):
        from bot.desktop_ui import styled
        from bot.telegram_rich import content, send_rich
        self.validate()
        opts = dict(chat_id=self.chat, protect_content=True)
        if await send_rich(self.bot, content(text, body), **opts) is None:
            self.validate()
            await self.bot.send_message(text=text, **styled(text, body=body), **opts)
