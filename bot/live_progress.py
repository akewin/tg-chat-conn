"""Editar somente a confirmação daquele envio. Nenhuma publicação em outro destino."""
import asyncio
import time

from telegram import MessageEntity
from telegram.error import BadRequest, RetryAfter

from bot.activity_icons import GEAR, activity, animated
from bot.desktop_ui import Body, _units, styled
from bot.telegram_rich import command_matches, content, edit_rich, edit_rich_at, literal
from core import security
from core.prompt_usage import title
from core.telegram_settings import copy_allowed, preferences

INTERVAL = 3


def _note_commands(note, offset):
    for match in command_matches(note):
        start = offset + _units(note[:match.start()])
        yield MessageEntity.BOT_COMMAND, start, start + _units(match[0])


def _card(meter, heading, elapsed, *, icon="", account="", summary="", recent=(), note=""):
    """O mesmo conteúdo em Rich Message e em entidades com offsets UTF-16."""
    parts, spans, html = [], [], []
    offset = 0

    def add(text, *styles, gap="\n"):
        nonlocal offset
        if parts:
            parts.append(gap)
            offset += _units(gap)
        parts.append(text)
        end = offset + _units(text)
        spans.extend((style, offset, end) for style in styles)
        offset = end

    def details(label, value, *, quote=False):
        add(label, MessageEntity.BOLD, gap="\n\n")
        styles = (MessageEntity.EXPANDABLE_BLOCKQUOTE,)
        if quote:
            styles += (MessageEntity.ITALIC,)
        add(value, *styles)
        body = literal(value)
        if quote:
            body = f"<i>{body}</i>"
        html.append(f"<details><summary>{literal(label)}</summary><p>{body}</p></details>")

    clock = f"{elapsed//60:02}:{elapsed%60:02}"
    prefix = f"{icon} " if icon else ""
    mark = animated(icon) + " " if icon else ""
    add(f"{prefix}{heading} · {clock}", MessageEntity.BOLD)
    header = f"<b>{mark}{literal(heading)}</b> · {clock}"
    if account:
        add(f"👤 {account}")
        header += f"<br>👤 {literal(account)}"
    html.append(f"<p>{header}</p>")
    if summary:
        details("💭 Resumo do Codex", summary, quote=True)

    if meter.previous:
        from bot.turn_report import token_rows
        total = f"{meter.total[0]:,}".replace(",", ".")
        label = f"⚡ {total} tokens" + (" · parcial" if meter.partial else "")
        details(label, "\n".join(token_rows(meter)))
    else:
        waiting = "Aguardando medição de tokens"
        if meter.finished:
            waiting = ("Sem contagem confirmada" if "Medição encerrada" in heading
                       else "Medição encerrada sem contagem confirmada")
        add(waiting)
        html.append(f"<p>{waiting}</p>")
    if meter.total[0] >= 1_000_000:
        warning = "⚠️ Consumo alto · inclui cache"
        add(warning, MessageEntity.BOLD)
        html.append(f"<p><b>{warning}</b></p>")
    if note:
        add(note, gap="\n\n")
        spans.extend(_note_commands(note, offset - _units(note)))
        html.append(f"<p>{literal(note)}</p>")
    info = title(meter.pair)
    if recent:
        info += "\nAntes · " + " → ".join(recent)
    add(info, MessageEntity.ITALIC, gap="\n\n")
    html.append(f"<footer>{literal(info)}</footer>")
    text = "".join(parts)
    return text, Body(text, tuple(spans), "<br>".join(html))


def started(account, *, topic=False):
    """Mostrar a execução confirmada mesmo antes da primeira amostra."""
    heading = "O Codex está respondendo" if topic else "Pedido iniciado"
    note = ("Acompanhe em /status." if topic else
            "Aguarde a conclusão para retomar esta conversa no PC. Use /status para acompanhar.")
    text = f"{GEAR} {heading}\n👤 {account}\n\n{note}"
    html = f"<p>{animated(GEAR)} <b>{heading}</b><br>👤 {literal(account)}</p><br><p>{note}</p>"
    spans = ((MessageEntity.BOLD, 0, _units(f"{GEAR} {heading}")),
             *_note_commands(note, _units(text) - _units(note)))
    return text, Body(text, spans, html)


def frame(meter, summaries, *, account=""):
    live = meter.progress
    elapsed = max(0, int(time.monotonic() - meter.started))
    # O relógio desacelera sem atrasar mudanças de atividade, resumo ou tokens.
    if elapsed >= 30:
        elapsed -= elapsed % 15
    icon, label = activity(live)
    return _card(meter, label, elapsed, icon=icon, account=account,
                 summary=live.summary if summaries else "", recent=live.recent)


def receipt(meter, heading="📊 Medição encerrada", note=""):
    """Nunca conservar atividades ou resumos temporários no recibo."""
    issue = getattr(meter, "edit_issue", None)
    if isinstance(issue, str) and issue:
        note += "\n🔎 Última recusa · " + issue
    if not meter or not (meter.previous or meter.live):
        return heading + ("\n\n" + note if note else ""), None
    elapsed = meter.elapsed if meter.finished else max(0, int(time.monotonic() - meter.started))
    return _card(meter, heading, elapsed, note=note)


async def refresh(service, owner, route, view, meter, message, topic, protected, previous):
    """Revalidar também entre Rich Text e entidades, sem criar outra mensagem."""
    for rich in (True, False):
        if topic:
            await topic.guard()
        security.policy.require()
        service._check(owner, route)
        settings = preferences(service.gate, owner, route.scope)
        if (meter.finished or not meter.progress or not settings.get("monitor", True)
                or service._executor.meter is not meter or view.thread_id != meter.tid
                or view.stamp != (route.tag, service.session)):
            return None
        if topic:
            if topic.tid != meter.tid or (topic.forum.protect(owner) and not protected):
                return None
        elif message.chat_id != owner or (not copy_allowed(service.gate, owner) and not message.has_protected_content):
            return None
        text, body = frame(meter, not security.policy.level and settings.get("live_summaries", True),
                           account=route.title)
        if text == previous:
            return previous
        if rich:
            html = content(text, body)
            changed = (await edit_rich_at(topic.bot, topic.chat, message, html) if topic
                       else await edit_rich(message, html))
            if not changed:
                continue
        elif topic:
            await topic.bot.edit_message_text(chat_id=topic.chat, message_id=message, text=text,
                                              **styled(text, body=body))
        else:
            await message.edit_text(text, **styled(text, body=body))
        return text


async def follow(service, client, worker, owner, route, view, message, *, topic=None, protected=False):
    if not worker:
        return
    previous, delay = "", INTERVAL
    while True:
        if (await asyncio.wait([worker], timeout=delay))[0]:
            return
        delay = INTERVAL
        meter = service._executor.meter
        if not meter or meter.client != client or not meter.live or not meter.progress:
            break
        try:
            # Não consultar participantes do grupo se nem o relógio visível mudou.
            if (previous and not meter.progress.summary
                    and frame(meter, False, account=route.title)[0] == previous):
                continue
            async with asyncio.timeout(15):
                previous = await refresh(service, owner, route, view, meter, message, topic, protected, previous)
            if previous is None:
                break
        except RetryAfter as exc:
            retry = exc.retry_after
            delay = max(INTERVAL, retry.total_seconds() if hasattr(retry, "total_seconds") else retry)
        except BadRequest as exc:
            if "message is not modified" not in str(exc).lower():
                break
        except Exception:
            # Falha de visualização não interrompe o turno nem repete o envio.
            break
    if not worker.done():
        await asyncio.wait([worker])
