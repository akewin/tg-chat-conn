"""Entidades nativas do Telegram, sem entregar texto dinâmico a um interpretador de marcação."""

import re
from dataclasses import dataclass
from itertools import chain

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, MessageEntity
from telegram.error import BadRequest

from bot.telegram_rich import Block, command_matches, content, edit_rich, inline, reply_rich, rich_body, send_rich
from core.desktop import check_visible
from core.telegram_settings import copy_allowed

HOME = ("🏠 Menu principal", ("home",))
CHATS = ("💬 Conversas", ("list", None))
ACCOUNTS = ("👤 Contas", ("accounts",))
USAGE = ("📊 Limites", ("usage",))
HELP = ("❔ Ajuda", ("help",))
PRIVACY = ("🔐 Permissões", ("privacy",))

# Navegação e preferências visuais, sem ações de conta ou envio. O bot consulta os
# dados atuais ao abrir a tela, inclusive depois de um reinício.
NAV = {
    "cycles": ("cycles",),
    "accounts_alpha": ("order", "accounts", False), "accounts_rank": ("order", "accounts", True),
    "usage_compact": ("usage", False), "usage_detail": ("usage", True),
    "usage_alpha": ("order", "usage", False), "usage_rank": ("order", "usage", True),
    "topics": ("topics",), "home": ("home",), "chats": ("list", None), "accounts": ("accounts",),
    "changes": ("changes",), "charts": ("charts",), "usage": ("usage",), "help": ("help",), "current": ("current",),
    "aliases": ("aliases",), "status": ("active_status",), "privacy": ("privacy",), "language": ("language",),
}


def ordering(data, scope):
    saved = data.get("account_order")
    return saved[1] if saved and saved[0] == scope else True


def order_button(priority, menu):
    return ("🔤 Ordenar por apelido", menu + "_alpha") if priority else ("⚡ Prioridade de uso", menu + "_rank")


def account_summary(tags, limits):
    available = exhausted = frozen = 0
    for tag in tags:
        if status := limits.get(tag):
            short, week = status.remaining[:2]
            if short == 0 or week == 0:
                exhausted += 1
            elif getattr(status, "frozen", False):
                frozen += 1
            elif short is not None and week is not None:
                available += 1
    unknown = len(tags) - available - exhausted - frozen
    summary = f"Total · {len(tags)}\n🟢 Disponíveis · {available}\n🔴 Esgotadas · {exhausted}"
    if frozen:
        summary += f"\n❄️ Reservadas · {frozen}"
    if unknown:
        summary += f"\n⚪ Não verificadas · {unknown}"
    from core.capacity import compact
    return summary + ("\n\n" + compact(tags, limits) if limits else "")


def account_status(status):
    if not status:
        return "⚪ Disponibilidade não confirmada"
    return status.compact


def quick_keys(rows, prefix="nav"):
    return InlineKeyboardMarkup([[InlineKeyboardButton(text, callback_data=f"{prefix}:{key}")
                                  for text, key in row] for row in rows])


def _units(value):
    return len(value.encode("utf-16-le")) // 2


# Somente marcas de apresentação da resposta do Codex. Links, HTML,
# sublinhados em identificadores e toda a fala do usuário ficam literais.
_INLINE = re.compile(r"(?P<bold>\*\*[^*\n]+\*\*)|(?P<code>\x60[^\x60\n]+\x60)")


def _inline(line, default=None):
    pos = 0
    for token in _INLINE.finditer(line):
        yield line[pos:token.start()], default
        if token.lastgroup == "bold":
            yield token[0][2:-2], MessageEntity.BOLD
        else:
            yield token[0][1:-1], MessageEntity.CODE
        pos = token.end()
    yield line[pos:], default


def _cells(line):
    """Separadores literais escapados ou dentro de código pertencem à célula."""
    line = line.strip()
    if "|" not in line:
        return []
    cells, pos = [], 0
    for token in re.finditer(r"\\.|[\x60][^\x60\n]*[\x60]|\|", line):
        if token[0] == "|":
            if token.start():
                cells.append(line[pos:token.start()].strip().replace(r"\|", "|"))
            pos = token.end()
    if pos < len(line):
        cells.append(line[pos:].strip().replace(r"\|", "|"))
    return cells


def _row(headers, values):
    yield "• ", None
    yield from _inline(values[0] or "—", MessageEntity.BOLD)
    for heading, value in zip(headers[1:], values[1:]):
        yield "\n   ", None
        if len(headers) > 2:
            yield from _inline(heading, MessageEntity.BOLD)
            yield " · ", None
        yield from _inline(value or "—")


def _answer(value):
    lines = value.splitlines(keepends=True)
    i = 0
    while i < len(lines):
        line = lines[i]
        i += 1
        fence = re.fullmatch(r" {0,3}(\x60{3,}|~{3,})[^\n]*\n?", line)
        if fence:
            start = i
            marker = fence[1]
            closing = re.compile(r" {0,3}" + re.escape(marker[0]) + "{%d,}" % len(marker) + r"\s*")
            while i < len(lines) and not closing.fullmatch(lines[i]):
                i += 1
            if i < len(lines):
                yield "".join(lines[start:i]) or line + lines[i], MessageEntity.PRE
                i += 1
            else:
                yield line + "".join(lines[start:]), MessageEntity.PRE
            continue
        if heading := re.match(r"^(#{1,6}) (.+)", line):
            level = min(6, len(heading[1]) + 1)
            yield Block([(line.split(" ", 1)[1], MessageEntity.BOLD)],
                        f"<h{level}>{inline(_inline(heading[2]))}</h{level}>")
            continue
        if i + 1 < len(lines) and "|" in line and "|" in lines[i] and "-" in lines[i]:
            headers = _cells(line)
            rule = _cells(lines[i])
            if (2 <= len(headers) == len(rule) and all(headers) and len(line) <= 400
                    and all(re.fullmatch(r":?-+:?", cell) for cell in rule)
                    and len(_cells(lines[i+1])) == len(headers)):
                i += 1
                heading = "  →  ".join(headers) if len(headers) == 2 else headers[0]
                first = True
                header = "<tr>" + "".join(f"<th>{inline(_inline(c))}</th>" for c in headers) + "</tr>"
                while i < len(lines):
                    values = _cells(lines[i])
                    if len(values) != len(headers):
                        break
                    row = list(_row(headers, values))
                    if first:
                        row = [*_inline(heading, MessageEntity.BOLD), ("\n\n", None), *row]
                        first = False
                    i += 1
                    if lines[i-1].endswith("\n"):
                        row.append(("\n", None))
                    if i < len(lines) and len(_cells(lines[i])) == len(headers):
                        row.append(("\n", None))
                    cells = "".join(f"<td>{inline(_inline(c)) or '—'}</td>" for c in values)
                    if len(headers) <= 20:
                        yield Block(row, "<tr>" + cells + "</tr>", "table", header)
                    else:
                        yield from row
                continue
        if item := re.fullmatch(r"([-*+]|\d{1,6}[.)]|>) (.+)", line.rstrip("\r\n")):
            mark, value = item.groups()
            if mark == ">":
                yield Block(list(_inline(line)), inline(_inline(value)) + "<br>", "blockquote")
            else:
                ordered = mark[0].isdigit()
                attr = f' value="{int(mark[:-1])}"' if ordered else ""
                check = ""
                if not ordered and re.match(r"\[[ xX]\] ", value):
                    check = "<input type=\"checkbox\"" + (" checked" if value[1] != " " else "") + ">"
                    value = value[4:]
                yield Block(list(_inline(line)), f"<li{attr}>{check}{inline(_inline(value))}</li>",
                            "ol" if ordered else "ul")
            continue
        yield from _inline(line)


@dataclass(frozen=True)
class Body:
    text: str
    spans: tuple
    html: str = ""


def body_pages(messages, limit=3300):
    """Páginas completas, inclusive quando a formatação cruza a troca de página."""
    if limit < 2:
        raise ValueError("A página precisa comportar um caractere Unicode.")
    pieces, spans, markup, size = [], [], [], 0
    for index, (role, value) in enumerate(messages):
        prefix = "\n\n" if index else ""
        label = {"Você": "👤 Você", "Codex": "🤖 Codex"}.get(role, "")
        tokens = _answer(value) if role == "Codex" else [(value, None)]
        for token in chain([(prefix, None), (label, MessageEntity.BOLD),
                            ("\n" if label else "", None)], tokens):
            # Uma linha de tabela que cabe na página deve ficar com o próprio resultado.
            native = False
            if isinstance(token, Block):
                group = token.tokens
                width = sum(_units(part) for part, _ in group)
                styles = sum(1 for part, style in group if part and style)
                if size and (size + width > limit or len(spans) + styles > 85):
                    yield Body(check_visible("".join(pieces)), tuple(spans), rich_body(markup))
                    pieces, spans, markup, size = [], [], [], 0
                if width <= limit:
                    native = True
                    markup.append(token)
            else:
                group = [token]
            for piece, kind in group:
                pos = 0
                while pos < len(piece):
                    start, offset = pos, size
                    while pos < len(piece):
                        units = 2 if ord(piece[pos]) > 0xFFFF else 1
                        if size + units > limit:
                            break
                        size += units
                        pos += 1
                    if pos > start:
                        pieces.append(piece[start:pos])
                        if not native:
                            markup.append((piece[start:pos], kind))
                        if kind and spans and spans[-1][0] == kind and spans[-1][2] == offset:
                            spans[-1] = (kind, spans[-1][1], size)
                        elif kind and len(spans) < 85:
                            spans.append((kind, offset, size))
                    if pos < len(piece) or size == limit:
                        yield Body(check_visible("".join(pieces)), tuple(spans), rich_body(markup))
                        pieces, spans, markup, size = [], [], [], 0
    if pieces:
        yield Body(check_visible("".join(pieces)), tuple(spans), rich_body(markup))


def styled(text, *, body=None):
    """Os offsets do Telegram são unidades UTF-16. Conteúdo do usuário permanece literal."""
    entities = []
    header = text if body is None else text[:text.rindex(body.text)]
    offset = 0
    for i, raw in enumerate(header.splitlines(keepends=True)):
        line = raw.rstrip("\r\n")
        if line:
            kind = None
            if i == 0 or line.startswith(("🟢", "🔴", "🟠", "🔒", "⚪", "✅", "👤", "📌", "🟣", "👥", "🔹", "💬", "📋",
                                              "❌", "⏹", "🔐", "❓", "🔔", "📝 Prévia da resposta")):
                kind = MessageEntity.BOLD
            elif line.startswith(("📁", "🕒", "📖", "🗂", "Parte ", "Projeto ·", "Conversa ·", "Sessão de limites",
                                  "Servidor de conversas", "Amostra ·", "Ritmo inicial", "Ritmo observado")):
                kind = MessageEntity.ITALIC
            if kind:
                entities.append(MessageEntity(kind, offset, _units(line)))
            elif line.startswith(("⏳ ", "📆 ", "🎟 ", "🎯 ", "📈 ", "🗓 ", "📊 ", "🔄 ", "⚠️ ", "Meta · ", "Real · ")):
                label = line.split(" · ", 1)[0]
                entities.append(MessageEntity(MessageEntity.BOLD, offset, _units(label)))
        offset += _units(raw)
    if body is not None:
        entities.extend(MessageEntity(kind, offset + start, end - start) for kind, start, end in body.spans)
    commands = [MessageEntity(MessageEntity.BOT_COMMAND, _units(text[:m.start()]), _units(m[0]))
                for m in command_matches(text, body)]
    if commands:
        # Priorizar os atalhos ao atingir o limite de entidades da mensagem.
        entities = (commands + entities)[:100]
        entities.sort(key=lambda entity: (entity.offset, -entity.length))
    return dict(entities=entities[:100], parse_mode=None, disable_web_page_preview=True)


async def send_panel(bot, text, *, fallback_check=None, **options):
    """Aviso privado com os mesmos botões e proteção nos dois formatos."""
    sent = await send_rich(bot, content(text), **options)
    if sent is not None:
        return sent
    if fallback_check is not None:
        text = fallback_check()
        if not text:
            return None
    return await bot.send_message(text=text, **options, **styled(text))


async def edit(message, text, *, gate, owner, body=None, **kwargs):
    # A permissão pode mudar enquanto o Codex ou uma confirmação no PC está em andamento.
    protect = not copy_allowed(gate, owner)
    if bool(getattr(message, "has_protected_content", None)) != protect:
        if sent := await reply_rich(message, content(text, body), protect, kwargs.get("reply_markup")):
            return sent
        return await message.reply_text(text, protect_content=protect, **styled(text, body=body), **kwargs)
    try:
        if changed := await edit_rich(message, content(text, body), kwargs.get("reply_markup")):
            return changed
        return await message.edit_text(text, **styled(text, body=body), **kwargs)
    except BadRequest as exc:
        if "message is not modified" not in str(exc).lower():
            raise
