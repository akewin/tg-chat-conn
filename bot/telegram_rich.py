"""Rich Messages do Telegram. Só o bot gera tags, atributos e botões."""
from dataclasses import dataclass
from html import escape
import re

from core.command_names import COMMAND

from telegram import Bot, Message, MessageEntity
from telegram.error import BadRequest, EndPointNotFound


@dataclass(frozen=True)
class Block:
    tokens: list
    html: str
    group: str = ""
    header: str = ""


def literal(value):
    return escape(value, quote=False).replace("\n", "<br>")


def inline(tokens):
    tags = {MessageEntity.BOLD: "b", MessageEntity.CODE: "code", MessageEntity.PRE: "pre"}
    parts = []
    for value, kind in tokens:
        if not value:
            continue
        tag = tags.get(kind)
        text = escape(value, quote=False) if tag == "pre" else literal(value)
        parts.append(f"<{tag}>{text}</{tag}>" if tag else text)
    return "".join(parts)


def rich_body(parts):
    """Reabrir a tabela com os cabeçalhos ao mudar de página."""
    if not any(isinstance(p, Block) for p in parts):
        return ""
    html, group, header = [], "", ""
    for part in parts:
        block = isinstance(part, Block)
        current = part.group if block else ""
        if group and (group != current or (current == "table" and part.header and part.header != header)):
            html.append(f"</{group}>")
            group = ""
        if current and not group:
            group, header = current, part.header
            html.append(("<table bordered striped>" if group == "table" else f"<{group}>") + header)
        html.append(part.html if block else inline([part]))
    if group:
        html.append(f"</{group}>")
    return "".join(html)


DIVIDER = "━━━━━━━━━━━━━━"
EXPAND = "\n▸ "


def _field(line):
    """Somente rótulos do bot recebem destaque. Todo valor permanece literal."""
    safe = literal(line)
    if line.startswith("🎯 ") and len(line) > 12 and set(line[2:11]) <= set("─┼●") and "●" in line[2:11]:
        return f"🎯 <code>{line[2:11]}</code> {literal(line[12:])}"
    if line.startswith("📊 Saldo médio · "):
        return "<b>📊 Saldo médio</b><br>" + "<br>".join(safe.split(" · ")[1:])
    if line.startswith("Leituras · "):
        return safe.replace("  ·  ", "<br>")
    if line.startswith(("📁 ", "🕒 ", "📧 ", "Página ", "Parte ", "Amostra ·", "Ritmo inicial",
                        "Ritmo observado", "Sessão de limites", "Servidor de conversas")):
        return f"<i>{safe}</i>"
    if line.startswith(("⏳ 5h · ", "📆 Semanal · ")):
        parts = safe.split(" · ")
        if len(parts) == 4 and parts[2].startswith(("█", "░")):
            title, balance, bar, reset = parts
            label = "⏳ 5h" if title == "⏳ 5h" else "📆 7d"
            return f"{label} <code>{bar}</code> <b>{balance}</b> · {reset}"
    if line.startswith(("▰", "▱", "█", "░")):
        return f"<code>{safe}</code>"
    if line.startswith(("⚠", "🔒", "🔴", "🟠", "⚪", "🟢", "✅", "🔔", "🔕", "❌", "⏹", "🔐", "❓", "👁", "🙈")):
        return f"<b>{safe}</b>"
    label, sep, value = safe.partition(" · ")
    if sep and len(label) <= 32:
        return f"<b>{label}</b> · {value}"
    if line.startswith(("👤 ", "💬 ", "🔹 ", "🎯 ", "📊 ", "📈 ", "🧠 ", "📋 ", "🗓 ", "🗂 ")):
        return f"<b>{safe}</b>"
    return safe


def _paragraph(lines):
    return "<p>" + "<br>".join(_field(line) for line in lines) + "</p>"


def panel_html(text, *, tight=False):
    """Preservar os parágrafos e separar controles, avisos e grupos de campos."""
    title, _, rest = text.partition("\n")
    if not rest.strip():
        return ""
    html = [f"<h3>{literal(title)}</h3>"]
    for part in rest.lstrip("\n").split("\n\n"):
        lines = part.strip().splitlines()
        if not lines:
            continue
        if lines == [DIVIDER]:
            html.append("<hr/>")
            continue
        if lines[0] == "📊 Metas e cálculo" and title in ("🎯 Risco de sobrar saldo semanal", "🟢 Cota disponível novamente"):
            html.append("<details><summary>📊 Metas e cálculo</summary>" + _paragraph(lines[1:]) + "</details>")
        elif lines[0] == "📝 Prévia da resposta" and len(lines) > 1:
            html.append("<blockquote><b>📝 Prévia da resposta</b><br>" + literal("\n".join(lines[1:])) + "</blockquote>")
        elif lines[0].startswith(("⚠", "🚫")):
            html.append("<blockquote>" + "<br>".join(_field(line) for line in lines) + "</blockquote>")
        else:
            html.append(_paragraph(lines))
    return ("" if tight else "<br>").join(html)


def topics_html(text):
    """Separar tópicos e manter pendências fora dos detalhes recolhidos."""
    title, _, rest = text.partition("\n")
    html = [f"<h3>{literal(title)}</h3>"]
    for part in rest.strip().split("\n\n"):
        lines = part.splitlines()
        if not lines:
            continue
        if (len(lines) == 3 and lines[0] == "🔄 Sincronização"
                and lines[1].startswith("Codex → Telegram · ") and lines[2].startswith("Telegram → Codex · ")):
            rows = []
            for line in lines[1:]:
                direction, mode = line.split(" · ", 1)
                rows.append(f"<tr><td>{literal(direction)}</td><td>{literal(mode)}</td></tr>")
            html.append("<b>🔄 Sincronização</b><table bordered striped>" + "".join(rows) + "</table>")
        elif lines[0].startswith("📚 Históricos · ") and len(lines) > 1:
            details = [s for s in lines[2:] if s.startswith("📖 ")]
            visible = [s for s in lines if s not in details]
            html.append(_paragraph(visible))
            if details:
                html.append("<details><summary>📖 Detalhes da verificação</summary>"
                            + _paragraph(details) + "</details>")
        elif lines[0].startswith("💬 "):
            html.append("<p><b>" + literal(lines[0]) + "</b><br>"
                        + "<br>".join(literal(s) if s.startswith("👤 ") else _field(s)
                                     for s in lines[1:]) + "</p>")
        else:
            html.append(_paragraph(lines))
    return "<br>".join(html)


def accounts_html(text):
    """Cartões por conta. Não buscar e-mails ou alterar a seleção ao formatar."""
    overview, *cards = text.split("\n\n" + DIVIDER + "\n\n")
    html = [panel_html(overview, tight=True)]
    for card in cards:
        name, _, rest = card.strip().partition("\n")
        html.append("<hr/>")
        if not name.startswith(("✅ ", "🔹 ")):
            if name:
                html.append(_paragraph(card.strip().splitlines()))
            continue
        html.append(f"<h4>{literal(name)}</h4>")
        fields, windows, notes = [], [], []
        for line in rest.splitlines():
            if line.startswith(("5h · ", "Semanal · ")):
                label, value = line.split(" · ", 1)
                amount, _, reset = value.partition(" · ")
                if amount.startswith("renova"):
                    amount, reset = "", amount
                windows.append((label, amount, reset))
            elif line.startswith(("📧 ", "Conversas e limites", "Só limites")):
                fields.append(line)
            elif line.startswith(("🔴 ", "🟠 ")):
                status, _, renewal = line.partition(" · ")
                notes.append(status)
                if renewal:
                    notes.append(renewal.capitalize())
            elif line.startswith("🎟"):
                count, _, expiry = line.rpartition(" · ")
                if expiry.startswith(("expira ", "primeiro expira ")):
                    notes.extend([count, expiry.capitalize()])
                else:
                    notes.append(line)
            elif line:
                notes.append(line)
        if fields or notes:
            html.append(_paragraph(fields + notes))
        if windows:
            rows = []
            for label, amount, reset in windows:
                value = f"<b>{literal(amount)}</b>" if amount else ""
                if reset:
                    value += ("<br>" if value else "") + literal(reset)
                rows.append(f"<tr><th>{literal(label)}</th><td>{value}</td></tr>")
            html.append("<table bordered striped>" + "".join(rows) + "</table>")
    return "".join(html)


def _limit_fields(text, *, spaced=False):
    """Nos detalhes, preservar o intervalo entre assuntos mesmo em clientes sem margens."""
    html = []
    for part in text.strip().split("\n\n"):
        lines = part.strip().splitlines()
        if not lines:
            continue
        if html and spaced:
            html.append("<br>")
        if (len(lines) == 4 and lines[0].startswith("Saldo médio · ")
                and all(" · 5h " in line and " · semanal " in line for line in lines[1:])):
            html.append("<br><b>" + literal(lines[0]) + "</b><table bordered striped>"
                        "<tr><th>Limite</th><th>5h</th><th>Semanal</th></tr>")
            for line in lines[1:]:
                label, _, values = line.partition(" · 5h ")
                five, _, week = values.partition(" · semanal ")
                if label == "Usável agora":
                    html.append(f"<tr><th>{literal(label)}</th><td><b>{literal(five)}</b></td>"
                                f"<td><b>{literal(week)}</b></td></tr>")
                else:
                    html.append(f"<tr><td>{literal(label)}</td><td>{literal(five)}</td><td>{literal(week)}</td></tr>")
            html.append("</table><br>")
        elif (len(lines) >= 3 and lines[0].startswith(("⏳ 5h · ", "📆 Semanal · "))
                and lines[1].startswith(("█", "░"))):
            name, amount = lines[0].split(" · ", 1)
            balance = amount.removesuffix(" disponível")
            html.append("<p><b>" + literal(name) + "</b><br><code>" + literal(lines[1])
                        + "</code> <b>" + literal(balance) + "</b><br>"
                        + "<br>".join(_field(line) for line in lines[2:]) + "</p>")
        elif lines[:2] == ["🗓 Metas acumuladas", "Prazo · Meta · No ritmo atual"]:
            html.append("<b>🗓 Metas acumuladas</b><table bordered striped>")
            for index, row in enumerate(lines[1:]):
                tag = "th" if not index else "td"
                cells = "".join(f"<{tag}>{literal(cell)}</{tag}>" for cell in row.split(" · "))
                html.append("<tr>" + cells + "</tr>")
            html.append("</table>")
        else:
            html.append(_paragraph(lines))
    return "".join(html)


def _limit_section(rest):
    preview, marker, extra = rest.partition(EXPAND)
    if marker:
        label, _, expanded = extra.partition("\n")
        return (_limit_fields(preview) + "<details><summary>" + literal(label) + "</summary>"
                + _limit_fields(expanded, spaced=True) + "</details>")
    lines = rest.splitlines()
    start = next((i for i, line in enumerate(lines)
                  if line in ("🎯 Meta de consumo semanal", "🎯 Sem tempo útil até o prazo")), None)
    spaced = any(line.startswith(("█", "░", "📊 Capacidade geral", "📨 ")) for line in lines)
    if start is None:
        return _limit_fields(rest, spaced=spaced)
    end = next((i for i in range(start+1, len(lines))
                if lines[i].startswith(("⚠", "🧠", "📊 Saldo", "📨 "))), len(lines))
    return (_limit_fields("\n".join(lines[:start]), spaced=True)
            + "<details><summary>🎯 Metas e previsão de consumo</summary>"
            + _limit_fields("\n".join(lines[start:end]), spaced=True) + "</details>"
            + _limit_fields("\n".join(lines[end:])))


def limits_html(text):
    html = []
    for section in text.split("\n\n" + DIVIDER + "\n\n"):
        title, _, rest = section.partition("\n")
        tag = "h4" if html else "h3"
        html.append(f"<{tag}>{literal(title)}</{tag}>" + _limit_section(rest))
    return "<hr/>".join(html)


class _CommandPanel(str):
    """HTML de instruções que permite a detecção nativa do Telegram."""


def command_matches(text, body=None):
    """Somente instruções fora da conversa e da prévia. Índices em caracteres Python."""
    start = text.rfind(body.text) if body and body.text else -1
    preview = text.find("📝 Prévia da resposta\n")
    for match in COMMAND.finditer(text):
        pos = match.start()
        if (start >= 0 and start <= pos < start + len(body.text)) or (preview >= 0 and pos >= preview):
            continue
        line = text[text.rfind("\n", 0, pos) + 1:pos]
        if line.startswith(("📁 ", "📧 ", "📨 Enviar à ")):
            continue
        if line.startswith(("💬 ", "👤 ", "🗂 ")) and not text.startswith(("❔ Como continuar", "❔ Using Telecode")):
            continue
        yield match


def content(text, body=None, *, limits=False):
    commands = sum(1 for _ in command_matches(text, body))
    if body:
        commands += sum(kind == MessageEntity.BOT_COMMAND for kind, _, _ in body.spans)
    if commands:
        # A detecção vale para o documento inteiro. Para conversa original,
        # prévia ou links privados, use só as entidades explícitas.
        mixed = body and (body.text != text or not body.html)
        if (mixed or "📝 Prévia da resposta\n" in text or re.search(r"@|://|[^\W\d_]\.[^\W\d_]|(?<!\w)[#$]\w|\d{7,}", text)
                or commands != len(re.findall(r"(?<!\w)/[a-zA-Z_]\w*", text))):
            return ""
        return _CommandPanel(_content(text, body, limits=limits))
    return _content(text, body, limits=limits)


def _content(text, body=None, *, limits=False):
    if body:
        before, _, after = text.rpartition(body.text) if body.text else (text, "", "")
        if not body.html and not before.strip():
            return ""
        intro = before.strip()
        header = (limits_html(intro) if limits else panel_html(intro)) if intro else ""
        message = body.html
        if not message:
            # As marcas usam offsets UTF-16. Nunca interpretar a fala original como HTML.
            raw = body.text.encode("utf-16-le")
            tokens, pos = [], 0
            for style, start, end in body.spans:
                tokens.append((raw[pos:start*2].decode("utf-16-le"), None))
                tokens.append((raw[start*2:end*2].decode("utf-16-le"), style))
                pos = end*2
            tokens.append((raw[pos:].decode("utf-16-le"), None))
            message = inline(tokens)
        return ((header or literal(intro)) + "<br><hr/><br>" if intro else "") + message + literal(after)
    if limits:
        return limits_html(text)
    if text.startswith(("👤 Minhas contas\n", "👤 Contas autorizadas · ")):
        return accounts_html(text)
    if text.startswith("🗂 ") and "\n📁 Projeto · " in text:
        return topics_html(text)
    return panel_html(text)


def payload(html):
    return {"html": str(html), "skip_entity_detection": not isinstance(html, _CommandPanel)}


async def send_rich(bot, html, **options):
    if not html or not isinstance(bot, Bot):
        return None
    try:
        return await bot.do_api_request("send_rich_message", {**options, "rich_message": payload(html)},
                                        return_type=Message)
    except (BadRequest, EndPointNotFound) as error:
        if isinstance(error, BadRequest) and not _format_error(error, html):
            raise
        return None


def _format_error(error, html=""):
    # Sem reenvio por timeout, erro de destino, permissão, flood ou entrega incerta.
    reason = str(error).lower()
    if "<tg-emoji " in html and any(word in reason for word in (
            "custom emoji", "custom_emoji", "emoji_invalid", "premium_account_required",
            "premium required", "document_invalid", "emoji not allowed")):
        return True
    return any(word in reason for word in ("rich_message", "rich message", "rich text", "rich_text",
                                           "can't parse", "unsupported tag", "message is too long",
                                           "message_too_long", "message text is empty", "text must be non-empty"))


async def edit_rich(message, html, keyboard=None):
    if not html or not isinstance(message, Message):
        return None
    return await edit_rich_at(message.get_bot(), message.chat_id, message.message_id, html, keyboard)


async def edit_rich_at(bot, chat_id, message_id, html, keyboard=None):
    if not html or not isinstance(bot, Bot):
        return None
    try:
        # O PTB 22.8 omite text=None e encaminha o campo novo via api_kwargs.
        return await bot.edit_message_text(
            text=None, chat_id=chat_id, message_id=message_id, reply_markup=keyboard,
            api_kwargs={"rich_message": payload(html)})
    except BadRequest as error:
        if not _format_error(error, html):
            raise
        return None


async def reply_rich(message, html, protect, keyboard=None):
    if not html or not isinstance(message, Message):
        return None
    return await send_rich(message.get_bot(), html, chat_id=message.chat_id,
                           message_thread_id=message.message_thread_id, protect_content=protect, reply_markup=keyboard)
