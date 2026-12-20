"""Catálogo oficial de ícones do Telegram e preferências do fórum pessoal."""

import asyncio
import logging
import time

from telegram.error import RetryAfter

logger = logging.getLogger(__name__)
MODES = {"icon": "Ícone oficial", "title": "Emoji no título", "off": "Desativado"}
# Alternativas semânticas distintas. O catálogo do Telegram varia ao longo do tempo.
SYMBOLS = {
    "🟢": ("Disponível", ("💬", "🆒")),
    "⚙️": ("Executando", ("⚡", "🤖")),
    "🟡": ("Pergunta", ("❓", "⁉")),
    "🟠": ("Aprovação", ("✍", "👀")),
    "🔒": ("Em uso no PC", ("💻", "🖥")),
    "🔴": ("Limite ou falha", ("❗", "‼")),
    "✅": ("Concluída", ("✅", "🏁")),
    "📦": ("Arquivada", ("📦", "🗄")),
    "⚪": ("A verificar", ("🔎", "🔍")),
}


def mode(group):
    # A preferência anterior era booleana. Respeitar quem já desativou.
    if not group.get("indicators", True):
        return "off"
    return group.get("indicator_mode", "icon")


def original(event):
    # Ausência de emoji no resultado da criação significa o balão padrão.
    # Na edição, ausência significa que o ícone não mudou (tratada pelo chamador).
    return getattr(event, "icon_custom_emoji_id", None) or ""


class Catalog:
    def __init__(self):
        self.until = 0
        self.allowed = set()
        self.selected = {}
        self.lock = asyncio.Lock()

    def load(self, stickers):
        choices = {}
        allowed = set()
        for sticker in stickers:
            identifier = sticker.custom_emoji_id
            if not identifier or not identifier.isascii() or not identifier.isdigit():
                continue
            allowed.add(identifier)
            emoji = (sticker.emoji or "").replace("\ufe0f", "")
            for key, (_, options) in SYMBOLS.items():
                if emoji in options:
                    rank = (not (sticker.is_animated or sticker.is_video), options.index(emoji), identifier)
                    if key not in choices or rank < choices[key][0]:
                        choices[key] = rank, emoji, identifier
        self.allowed = allowed
        self.selected = {key: (emoji, identifier) for key, (_, emoji, identifier) in choices.items()}

    async def refresh(self, bot):
        async with self.lock:
            if time.monotonic() < self.until:
                return
            try:
                async with asyncio.timeout(6):
                    self.load(await bot.get_forum_topic_icon_stickers())
                ttl = 86400 if self.selected else 300
            except RetryAfter as exc:
                self.load(())
                delay = exc.retry_after
                self.until = time.monotonic() + max(30, delay.total_seconds()
                                                    if hasattr(delay, "total_seconds") else delay)
                raise
            except Exception as exc:
                self.load(())
                logger.warning("Catálogo de ícones indisponível (%s)", type(exc).__name__)
                ttl = 300
            self.until = time.monotonic() + ttl

    def restorable(self, row):
        value = row.get("original_icon")
        return value == "" or value in self.allowed

    def target(self, row, style, symbol):
        """None omite o campo. Uma string vazia devolve o balão colorido original."""
        if style == "icon" and symbol:
            if not self.restorable(row) or symbol not in self.selected:
                return None
            desired = self.selected[symbol][1]
        elif "applied_icon" in row or row.get("icon_uncertain"):
            desired = row.get("original_icon")
        else:
            return None
        if not row.get("icon_uncertain") and desired == row.get("applied_icon", row.get("original_icon")):
            return None
        return desired


def candidates(forum, group):
    """Congelar grupo, vínculo e nome exibido. O callback leva apenas o índice do botão."""
    from bot.forum import title_hash
    return tuple((int(num), row["version"], title_hash(forum.topic_name(int(num))),
                  group.get("indicator_revision"))
                 for num, row in group["topics"].items()
                 if int(num) > 1 and "original_icon" not in row
                 and not row.get("applied_icon") and not row.get("icon_uncertain"))


async def batch(forum, update, context, action, key, snapshot, excluded=frozenset(), page=0):
    from bot.desktop_panels import panel
    from bot.forum import STALE
    from bot.topic_directory import PAGE
    from core import security
    from core.command_names import instructions
    from core.desktop_rpc import DesktopError
    from core.telegram_settings import forums, preferences

    owner = update.effective_user.id
    security.policy.require()
    group = await forum.check(owner, key) if action == "topics_icons_apply" else forum.binding(owner, key)
    prefs = preferences(forum.gate, owner, forum.scope)
    saved = forums(prefs).get(group["chat"])
    if (not snapshot or group.get("plain") or group.get("migration") or mode(group) != "icon"
            or not prefs.get("auto_restore", True) or saved != group or candidates(forum, group) != snapshot):
        raise DesktopError(instructions(STALE))
    numbers = {item[0] for item in snapshot}
    selected = numbers - excluded
    if not excluded <= numbers or page < 0 or page * PAGE >= len(snapshot):
        raise DesktopError(instructions(STALE))
    back = ("❌ Cancelar", ("topics_indicator_menu", key))
    heading = ["🎨 Configurar ícones em lote", "", "🗂 " + (forum.group_name or "Grupo privado")[:70],
               "📁 " + forum.desktop.project.name, "",
               f"Selecionados · {len(selected)} de {len(snapshot)}", f"Exceções · {len(excluded)}"]
    if action == "topics_icons_apply":
        if not selected:
            raise DesktopError(instructions(STALE))
        security.policy.require()
        topics = dict(group["topics"])
        for topic in selected:
            topics[str(topic)] = dict(topics[str(topic)], original_icon="")
        # Uma única gravação. Só o ciclo normal pode editar o Telegram.
        forum.save(owner, dict(group, topics=topics))
        notice = (f"✅ Balões registrados · {len(selected)}\n🛡 Exceções mantidas · {len(excluded)}\n\n"
                  "Atualização gradual, até um tópico a cada 5 segundos.")
        return await settings(forum, update, context, forum.group, notice)

    review = ("topics_icons_review", key, snapshot, excluded, page)
    if action == "topics_icons_exceptions":
        heading += ["", "Toque para alternar entre incluir e preservar.",
                    "✅ Incluir  ·  🛡 Preservar", "", f"Página {page+1} de {(len(snapshot)+PAGE-1)//PAGE}"]
        buttons = []
        for index, (topic, *_) in enumerate(snapshot[page*PAGE:(page+1)*PAGE], page*PAGE+1):
            label = "🛡" if topic in excluded else "✅"
            name = forum.topic_name(topic)
            heading.append(f"{index}. {label} {name}")
            buttons.append((f"{label} {index}. {name[:36]}",
                            (action, key, snapshot, excluded ^ {topic}, page)))
        if page:
            buttons.append(("⬅️ Anteriores", (action, key, snapshot, excluded, page-1)))
        if (page+1)*PAGE < len(snapshot):
            buttons.append(("➡️ Próximos", (action, key, snapshot, excluded, page+1)))
        buttons.append(("📋 Revisar seleção", review))
    else:
        heading += ["", "Confirme apenas os tópicos que usam o balão colorido padrão, sem emoji.",
                    "", "⚠️ Um emoji personalizado incluído por engano poderá ser substituído sem recuperação.",
                    "Os tópicos com ícone original já registrado ficam fora deste lote."]
        buttons = [("🛡 Selecionar exceções", ("topics_icons_exceptions", key, snapshot, excluded, page))]
        if selected:
            buttons.append((f"✅ Confirmar balão padrão · {len(selected)}",
                            ("topics_icons_apply", key, snapshot, excluded, page)))
    return await panel(update, context, "\n".join(heading), buttons + [back])


async def settings(forum, update, context, group, notice):
    from bot.desktop_panels import panel
    from core.telegram_settings import preferences
    style = mode(group)
    restoring = preferences(forum.gate, update.effective_user.id, forum.scope).get("auto_restore", True)
    catalog = forum.indicators.catalog
    if style == "icon" and restoring:
        try:
            await catalog.refresh(forum.bot)
        except RetryAfter as exc:
            forum.indicators.defer(exc)
    lines = ["🎨 Status dos tópicos", "", "🗂 " + (forum.group_name or "Grupo privado")[:70],
             "Modo atual · " + MODES[style]]
    if notice:
        lines += ["", notice]
    if style != "off" and not restoring:
        lines += ["", "⏸ Indicadores pausados. Ative a retomada automática em Permissões "
                  "para que o bot possa guardar os originais."]
    elif style == "icon":
        if not catalog.selected:
            lines += ["", "⚪ Catálogo indisponível. O bot tentará novamente."]
        else:
            lines += [""] + [f"{catalog.selected[key][0]}  {label}" for key, (label, _) in SYMBOLS.items()
                             if key in catalog.selected]
            protected = sum(not catalog.restorable(row) for row in group["topics"].values())
            if protected:
                lines += ["", f"🛡 Ícones preservados · {protected}",
                          "Se o tópico usa o balão padrão, confirme em Gerenciar vínculos → Registrar balão padrão.",
                          "", "Se usa um emoji, edite o ícone no Telegram com o bot ligado. "
                          "Ícones fora do catálogo ficam protegidos."]
    elif style == "title":
        lines += [""] + [f"{key}  {label}" for key, (label, _) in SYMBOLS.items()]
    else:
        lines += ["", "Os tópicos mantêm seus títulos e ícones originais."]
    lines += ["", "A troca é gradual. O Telegram pode mostrar avisos de edição."]
    key = group["key"]
    buttons = [(label, ("topics_indicators", key, group.get("indicator_revision"), choice))
               for choice, label in MODES.items() if choice != style]
    if style == "icon" and restoring:
        unknown = candidates(forum, group)
        if unknown:
            lines += ["", f"❔ Original desconhecido · {len(unknown)}"]
            buttons.insert(0, ("🎨 Configurar ícones em lote", ("topics_icons_review", key, unknown)))
    buttons.append(("↩️ Administração", ("topics_admin", key)))
    return await panel(update, context, "\n".join(lines), buttons)
