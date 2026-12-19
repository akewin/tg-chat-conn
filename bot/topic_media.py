from telegram import InputMediaPhoto

from core.desktop_rpc import DesktopError
from core.turn_media import MAX_COUNT


async def publish(room, frames, label="Galeria"):
    """Álbuns protegidos, sempre no tópico confirmado."""
    for start in range(0, len(frames), MAX_COUNT):
        chunk = frames[start:start+MAX_COUNT]
        options = dict(chat_id=room.forum.chat, message_thread_id=room.number,
                       protect_content=True, disable_notification=True)
        await room.forum.guard()
        room.validate()
        if len(chunk) == 1:
            sender, photo = chunk[0]
            result = [await room.forum.bot.send_photo(photo=photo, caption=f"🖼 {label} · {sender}", **options)]
        else:
            media = [InputMediaPhoto(media=photo, caption=f"{sender} · {start+i+1} de {len(frames)}")
                     for i, (sender, photo) in enumerate(chunk)]
            result = await room.forum.bot.send_media_group(media=media, **options)
        if len(result) != len(chunk) or any(m.chat_id != room.forum.chat or m.message_thread_id != room.number
                                            for m in result):
            raise DesktopError("Destino das imagens não confirmado.")
