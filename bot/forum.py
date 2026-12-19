"""Fórum pessoal no modo Desktop. Cadastro e mudanças de vínculo somente no privado."""

import asyncio
import logging
import secrets
import time
import unicodedata
from pathlib import Path

from telegram.ext import ApplicationHandlerStop

from core.command_names import command_ref, instructions
from bot.desktop_panels import panel
from bot.desktop_ui import CHATS, HOME, send_panel, styled
from bot.selection import account_proof, snapshot
from bot.telegram_rich import content, send_rich
from bot.topic import Topic
from bot import topic_icons
from bot.group_commands import register, unregister
from bot.i18n import select_language, GROUP_COMMANDS, canonical, help_text, locale, preference
from core import security
from core.conversation_routes import project_key
from core.desktop import check_visible
from core.desktop_rpc import DesktopError
from core.telegram_settings import copy_allowed, preferences, save_forum, forums
from core.usage_profiles import confirm_at_pc, scope_for, verify_scope

logger = logging.getLogger(__name__)
TOPICS = ("🗂 Tópicos", ("topics",))
SETUP = ("Use um grupo privado com ou sem tópicos, sem canal vinculado e só com você e o bot. "
         "Você deve ser o dono. Dê ao bot as permissões de gerenciar tópicos e fixar mensagens. "
         "Envie /vincular no grupo ou no Geral e confirme no privado e no PC.\n\n"
         "Não compartilhe convites. Quem entrar poderá ver mensagens anteriores.")
STALE = "Vínculo alterado. Abra /topicos no privado."
UNSAFE = "Grupo não autorizado ou permissões insuficientes. Confira /topicos no privado."


def title_hash(name):
    from hashlib import sha256
    return sha256(title_forum(name).encode()).hexdigest()


def title_forum(name):
    text = " ".join(check_visible(name).split())
    text = "".join(c for c in text if unicodedata.category(c) not in ("Cc", "Cf") or c == "\u200d")
    return text.encode("utf-16-le")[:256].decode("utf-16-le", "ignore").rstrip() or "Conversa"


async def inspect_group(bot, owner, chat, *, plain=False):
    info, member, admin, count = await asyncio.gather(
        bot.get_chat(chat), bot.get_chat_member(chat, owner),
        bot.get_chat_member(chat, bot.id), bot.get_chat_member_count(chat))
    actual = not bool(info.is_forum)
    if (info.id != chat or chat >= 0 or info.type not in ("group", "supergroup")
            or (not actual and info.type != "supergroup")
            or info.username or info.active_usernames or info.linked_chat_id or info.location
            or member.user.id != owner or member.status != "creator"
            or admin.user.id != bot.id or admin.status in ("left", "kicked") or count != 2):
        raise DesktopError(instructions(UNSAFE))
    if plain is not None and plain != actual:
        raise FormatChanged(instructions(UNSAFE))
    missing = []
    if admin.status != "administrator":
        missing.append("Adicionar como administrador")
    if not getattr(admin, "can_pin_messages", False):
        missing.append("Fixar mensagens")
    if not actual and not getattr(admin, "can_manage_topics", False):
        missing.append("Gerenciar tópicos")
    if missing:
        raise MissingPermissions(missing)
    return (title_forum(info.title), actual) if plain is None else title_forum(info.title)


async def group_names(bot, groups):
    """Rótulos de exibição. Nunca identificar ou autorizar um grupo pelo título."""
    async def label(chat):
        try:
            info = await bot.get_chat(chat)
            if info.id == chat:
                return title_forum(info.title)[:55]
        except Exception:
            pass
        return "Grupo indisponível"
    ids = [g["chat"] for g in groups]
    names = await asyncio.gather(*(label(cid) for cid in ids))
    return {cid: name if names.count(name) == 1 else f"{name} · …{str(cid)[-4:]}"
            for cid, name in zip(ids, names)}


class MissingPermissions(DesktopError):
    def __init__(self, missing):
        self.missing = tuple(missing)
        super().__init__("🔐 Permissões necessárias\n\n" + "\n".join("• " + item for item in missing) +
                         "\n\nNo Telegram, abra o grupo e toque no nome dele.\n"
                         "1. Abra Editar → Administradores.\n"
                         "2. Selecione o bot ou adicione-o como administrador.\n"
                         "3. Ative as permissões acima e salve.\n\n"
                         f"Volte ao privado e abra {command_ref('topics')} para conferir.")


class FormatChanged(DesktopError):
    pass


class Forum:
    """Cada instância pertence a um único projeto e a um único pareamento por vez."""

    def __init__(self, bot, desktop, chat=None):
        self.chat = chat
        self.children = {}
        self.offers = {}
        self.focus = None
        self.bot, self.desktop = bot, desktop
        self.gate = desktop.gate
        self.scope = self.group = self.request = None
        self.sessions = {}
        self.mode_menus = {}
        from bot.topic_status import TopicStatus
        self.indicators = TopicStatus()
        self.topic_names = {}
        self.topic_icons = {}
        self.linked_titles = {}
        self.recovery_due = {}
        self.release_watches = {}
        self.release_requests = {}
        self.recovery_panels = {}
        self.held_reviews = {}
        self.audit_nav = {}
        self.menu_key, self.menu_due, self.menu_ready = None, 0, False
        self.migration_notice = self.group_name = None
        self.prompt_at = self.last_notice = -100
        self.topic_errors = {}

    def reset(self):
        for child in self.children.values():
            child.reset()
        self.children.clear()
        self.indicators.clear()
        self.mode_menus.clear()
        self.topic_errors.clear()
        self.audit_nav.clear()
        self.recovery_panels.clear()
        self.held_reviews.clear()
        self.release_watches.clear()
        self.release_requests.clear()
        self.offers.clear()
        self.topic_names.clear()
        self.topic_icons.clear()
        self.linked_titles.clear()
        self.focus = None
        self.group = self.scope = self.request = None
        for session in self.sessions.values():
            session.clear()
        self.sessions.clear()

    def load(self, owner):
        scope = scope_for(self.gate, owner)
        settings = preferences(self.gate, owner, scope)
        groups = forums(settings)
        key = project_key(self.desktop.project)
        if self.chat is None:
            self.chat = next((g["chat"] for g in groups.values() if g["project"] == key), None)
        saved = groups.get(self.chat)
        if saved and saved["project"] != key:
            raise DesktopError("Grupo associado a outro projeto.")
        if self.scope != scope:
            self.reset()
            self.scope, self.group = scope, saved
            from bot.topic_directory import restore_names
            restore_names(self, saved)
        if (saved or {}).get("key") != (self.group or {}).get("key"):
            raise DesktopError(instructions(STALE))
        if saved and (saved["chat"] != self.group["chat"] or saved["project"] != self.group["project"]):
            raise DesktopError(instructions(STALE))
        return self.group

    def save(self, owner, group):
        verify_scope(self.gate, owner, self.scope)
        if group:
            if group["project"] != project_key(self.desktop.project) or self.chat not in (None, group["chat"]):
                raise DesktopError(instructions(STALE))
            self.chat = group["chat"]
            group = dict(group, path=str(self.desktop.project))
        save_forum(self.gate, owner, self.scope, group, chat=self.chat,
                   expected=(self.group or {}).get("key"))
        self.group = group

    async def unlink(self, owner):
        self.remove(owner)
        if self.bot:
            await unregister(self.bot, owner, self.chat)

    def remove(self, owner):
        for session in self.sessions.values():
            session.clear()
        self.sessions.clear()
        self.release_requests.clear()
        self.request = None
        self.offers.clear()
        self.topic_names.clear()
        self.topic_icons.clear()
        self.linked_titles.clear()
        self.indicators.clear()
        self.save(owner, None)

    def remember_icon(self, owner, topic, event):
        if not topic or topic <= 1:
            return
        identifier = topic_icons.original(event)
        group = self.load(owner)
        row = group["topics"].get(str(topic))
        if row:
            updated = dict(row, original_icon=identifier)
            updated.pop("applied_icon", None)
            updated.pop("icon_uncertain", None)
            self.save(owner, dict(group, topics={**group["topics"], str(topic): updated}))
            self.indicators.touch(topic)
        else:
            self.topic_icons[topic] = identifier

    def remember_name(self, owner, topic, name, *, edited=False):
        from bot.topic_directory import original_name, seal
        group = self.load(owner)
        row = group["topics"].get(str(topic))
        name = original_name(name)
        prefix = (row or {}).get("indicator")
        if edited and prefix and name and name.startswith(prefix + " ") and name[len(prefix) + 1:].strip():
            name = name[len(prefix) + 1:]
        else:
            prefix = None
        if not edited and self.topic_names.get(topic) == name:
            return
        if row:
            updated = dict(row, name_box=seal(name, exact=True) if name else None, from_codex=False, custom_name=True)
            if not prefix:
                updated.pop("indicator", None)
            self.indicators.touch(topic)
            self.save(owner, dict(group, topics={**group["topics"], str(topic): updated}))
        if name:
            self.topic_names[topic] = name
        else:
            self.topic_names.pop(topic, None)

    def topic_name(self, topic, fallback=None):
        session = self.sessions.get(topic)
        name = self.topic_names.get(topic) or fallback or (session and session.name) or self.linked_titles.get(topic)
        if name:
            return title_forum(name)
        row = (self.group or {}).get("topics", {}).get(str(topic))
        if row and not self.group.get("plain"):
            return "Conversa · " + row["saved"]["thread_id"][-8:]
        return ""

    def link_label(self, topic):
        name = self.topic_name(topic)
        return "Vincular ao tópico · " + name[:36] if name else "Vincular ao tópico solicitado"

    def binding(self, owner, key, topic=None, version=None):
        group = self.load(owner)
        if not group or group["key"] != key:
            raise DesktopError(instructions(STALE))
        if topic is None:
            return group
        row = group["topics"].get(str(topic))
        if not row or row["version"] != version:
            raise DesktopError(instructions(STALE))
        return row

    async def check(self, owner, key):
        group = self.binding(owner, key)
        from bot.group_migration import PAUSED, reserve, notify
        if group.get("migration"):
            raise DesktopError(instructions(PAUSED))
        try:
            self.group_name = await inspect_group(self.bot, owner, group["chat"], plain=group.get("plain", False))
        except FormatChanged:
            if reserve(self, owner, group["chat"]):
                await notify(self, owner)
            raise FormatChanged(instructions(PAUSED)) from None
        except MissingPermissions as exc:
            security.policy.record("deny_group")
            if self.group and self.group["key"] == key:
                await self.unlink(owner)
                await self.private(owner, f"{exc}\n\nGrupo desvinculado por segurança. Após corrigir, use {command_ref('link')} no grupo.")
            raise
        except DesktopError:
            security.policy.record("deny_group")
            if self.group and self.group["key"] == key:
                await self.unlink(owner)
            raise
        current = self.binding(owner, key)
        if current.get("migration"):
            raise DesktopError(instructions(PAUSED))
        return current

    def protect(self, owner):
        group = self.load(owner)
        current = forums(preferences(self.gate, owner, self.scope)).get(self.chat)
        return bool(security.policy.level) or not (group and group == current and group.get("allow_group_copy") is True)

    async def private(self, owner, text):
        verify_scope(self.gate, owner, self.scope)
        await send_panel(self.bot, text, chat_id=owner, protect_content=not copy_allowed(self.gate, owner))

    async def topic_notice(self, owner, session, detail):
        from bot.desktop_panels import _keyboard
        from bot.group_commands import labels
        try:
            row = self.binding(owner, session.key, session.topic, session.version)
        except DesktopError:
            logger.warning("Aviso descartado por vínculo indisponível.")
            return
        if row["saved"] != session.saved:
            return
        route = labels(self, owner).get(row["saved"]["account"])
        name = self.topic_name(session.topic, session.name) or "Conversa vinculada"
        account = route.title if route else "Conta não confirmada"
        group = self.group_name or "Grupo privado"
        text = (f"⚠️ {name[:80]}\n🗂 {group[:70]}\n📁 {self.desktop.project.name}\n👤 {account}\n\n"
                f"{detail}\n\nConfira /status na conversa indicada antes de repetir o pedido.")
        now = time.monotonic()
        fingerprint = (session.version, hash(text))
        previous = self.topic_errors.get(session.topic)
        if previous and previous[0] == fingerprint and now - previous[1] < 60:
            return
        keyboard = None
        if session.chat < -10**12 and session.topic > 1 and not self.group.get("plain"):
            keyboard = _keyboard([("💬 Abrir tópico", ("topic_url", session.chat, session.topic))], "")
        verify_scope(self.gate, owner, self.scope)
        await send_panel(self.bot, text, chat_id=owner, reply_markup=keyboard,
                         protect_content=not copy_allowed(self.gate, owner))
        self.topic_errors[session.topic] = (fingerprint, now)

    async def request_link(self, owner, chat, topic):
        group = self.load(owner)
        if self.request and time.monotonic() - self.request[0] < 5:
            return
        if group and group["chat"] != chat:
            return
        if group:
            await self.check(owner, group["key"])
            plain = group.get("plain", False)
            name = title_forum((await self.bot.get_chat(chat)).title)
        else:
            plain = not bool((await self.bot.get_chat(chat)).is_forum)
            name = await inspect_group(self.bot, owner, chat, plain=plain)
        if group and not topic:
            return await self.private(owner, f"🗂 Grupo já autorizado\n\nUse {command_ref('topics')} para gerenciar conversas.")
        if not group:
            topic = None
        self.request = (time.monotonic(), chat, topic, name, secrets.token_hex(8), plain)
        await self.private(owner, f"🗂 Pedido de vínculo · {name}\n\nAbra {command_ref('topics')} em até 5 minutos para conferir.")

    async def authorize_group(self, owner, request):
        if self.load(owner) or not request or request != self.request or time.monotonic() - request[0] > 300:
            raise DesktopError(instructions(STALE))
        self.request = None
        _, chat, _, name, _ = request[:5]
        plain = request[5] if len(request) > 5 else False
        if chat in forums(preferences(self.gate, owner, self.scope)):
            raise DesktopError("Grupo já associado a um projeto.")
        if time.monotonic() - self.prompt_at < 30:
            raise DesktopError("Aguarde 30 segundos antes de pedir outra confirmação.")
        self.prompt_at = time.monotonic()
        if await inspect_group(self.bot, owner, chat, plain=plain) != name:
            raise DesktopError(instructions(STALE))
        notice = (f"Autorizar o grupo privado do Telecode AI?\n\nGrupo · {name}\nID · {chat}\n"
                  f"Projeto · {self.desktop.project}\n\nOs tópicos escolhidos poderão receber títulos, "
                  "saldos e conversas. Não adicione outras pessoas nem compartilhe convites.")
        if not await asyncio.to_thread(confirm_at_pc, notice, "Telecode AI · Autorizar grupo privado"):
            raise DesktopError("Grupo não autorizado no PC.")
        if await inspect_group(self.bot, owner, chat, plain=plain) != name:
            raise DesktopError(instructions(STALE))
        self.save(owner, dict(chat=chat, plain=plain, key=secrets.token_hex(12), project=project_key(self.desktop.project), topics={}, since=int(time.time())))
        self.group_name = name
        await register(self, owner, self.group)

    def session(self, owner, group, topic):
        row = group["topics"][str(topic)]
        if row.get("recovery"):
            raise DesktopError("Recupere o histórico pelo fixado do tópico.")
        if topic not in self.sessions or self.sessions[topic].version != row["version"]:
            if topic in self.sessions:
                self.sessions[topic].clear()
            self.sessions[topic] = Topic(self, owner, group, topic, row)
        return self.sessions[topic]

    def set_priority(self, owner, key, topic, version, enabled, *, saved=None, exhausted=False, follow=False):
        """Alterar um único vínculo e invalidar painéis e confirmações da versão anterior."""
        row = self.binding(owner, key, topic, version)
        if row.get("desktop_mode"):
            from bot.topic_mode import FIXED
            raise DesktopError(instructions(FIXED))
        if self.desktop.exclusive(owner, row["saved"]["thread_id"]):
            raise DesktopError("🔒 A conta de uma conversa exclusiva não pode ser alterada.")
        if saved is not None:
            follow = row.get("follow_global", False)
        if (row.get("recovery") or (row.get("native_topic") and not self.desktop.isolated_topics) or self.group.get("migration")
                or self.desktop.running or self.desktop.outbox.pending(row["saved"]["thread_id"])
                or (saved is None and row.get("priority", False) == enabled
                    and row.get("exhausted", False) == exhausted and row.get("follow_global", False) == follow)
                or (saved is not None and (not enabled or not row.get("priority")
                    or any(saved[k] != row["saved"][k] for k in ("tree", "thread_id"))))):
            raise DesktopError("Vínculo alterado ou envio pendente. Confira /status.")
        updated = dict(row, version=secrets.token_hex(12), priority=enabled, exhausted=enabled and exhausted, saved=saved or row["saved"])
        if enabled and follow:
            updated["follow_global"] = True
        else:
            updated.pop("follow_global", None)
        self.save(owner, dict(self.group, topics={**self.group["topics"], str(topic): updated}))
        return self.session(owner, self.group, topic)

    def selection(self, owner, context, service=None):
        service = service or self.desktop
        view = context.user_data.get("link")
        route = service.route
        if (not route or not view or view.thread_id != context.user_data.get("selected")
                or view.stamp != (route.tag, service.session) or not view.session or not view.provider):
            raise DesktopError(f"Escolha a conta em {command_ref('accounts')} e abra a conversa em {command_ref('chats')} antes de vincular.")
        return snapshot(service, owner, self.scope, view)

    async def link(self, owner, context, key, topic, expected, title, version, *, service=None, recovery=None):
        service = service or self.desktop
        created_here = topic is None
        group = await self.check(owner, key)
        previous = group["topics"].get(str(topic))
        if (self.selection(owner, context, service) != expected or service.running
                or service.outbox.pending(expected["thread_id"])
                or (previous and service.outbox.pending(previous["saved"]["thread_id"]))):
            raise DesktopError("Seleção alterada ou envio pendente. Confira /status.")
        exclusive = service.exclusive(owner, expected["thread_id"], enforce=True)
        if exclusive and (recovery or version is not None):
            raise DesktopError("🔒 Conversa exclusiva. A conta não pode ser alterada.")
        if recovery:
            from bot.topic_recovery import metadata
            job = group.get("job") or {}
            if (topic is not None or group.get("plain") or not job.get("reserve") or job.get("paused")
                    or job["account"] != group.get("sync_account")
                    or job["account"] != dict(expected, thread_id=None, tree=None)
                    or job["queue"].get(expected["thread_id"]) != title_hash(title)):
                raise DesktopError(instructions(STALE))
            proof, name, updated, marker = await metadata(self, owner, service, expected["thread_id"])
            view = updated.user_data["link"]
            if proof != expected or marker != recovery:
                raise DesktopError(instructions(STALE))
        else:
            from bot.topic_sync import occupied
            marker = getattr(context, "reservation", None)
            tid = expected["thread_id"]
            if created_here and not group.get("plain") and (marker or await asyncio.to_thread(occupied, tid)):
                from bot.topic_import import conflict, excluded
                from bot.topic_recovery import metadata
                if exclusive or tid in excluded(group) or conflict(group, title_hash(title)):
                    raise DesktopError(instructions(STALE))
                proof, name, updated, recovery = await metadata(self, owner, service, tid)
                if proof != expected or (marker and marker != recovery):
                    raise DesktopError(instructions(STALE))
                view = updated.user_data["link"]
            else:
                view, name, _, _ = await service.history(owner, expected["thread_id"], structured=True)
        if (title_forum(name) != title or snapshot(service, owner, self.scope, view) != expected):
            raise DesktopError(instructions(STALE))
        topics = group["topics"]
        old = topics.get(str(topic))
        if (old or {}).get("version") != version:
            raise DesktopError(instructions(STALE))
        if old and old.get("recovery"):
            raise DesktopError("Recupere o histórico antes de trocar a conta.")
        if old and old.get("desktop_mode"):
            from bot.topic_mode import FIXED
            raise DesktopError(instructions(FIXED))
        if old and any(old["saved"][k] != expected[k] for k in ("tree", "thread_id")):
            raise DesktopError("Este tópico pertence a outra conversa.")
        if any(v["saved"]["thread_id"] == view.thread_id and k != str(topic) for k, v in topics.items()):
            raise DesktopError(f"Conversa já vinculada. Abra {command_ref('topics')}.")
        group = await self.check(owner, key)
        # Uma criação manual também pode perder a resposta do Telegram.
        # Cancelar sugestões pendentes e impedir repetição pelo monitor.
        if not group.get("plain"):
            pending = group.get("suggestions", {})
            remaining = {k: v for k, v in pending.items() if v["saved"]["thread_id"] != view.thread_id}
            seen = group.get("seen", [])
            if view.thread_id not in seen or len(remaining) != len(pending):
                self.save(owner, dict(group, seen=sorted(set(seen) | {view.thread_id}), suggestions=remaining))
                group = self.binding(owner, key)
        if group.get("plain"):
            if topic not in (None, 1) or (topic is None and topics):
                raise DesktopError("Desvincule a conversa atual antes de trocar.")
            topic = 1
        elif not topic:
            # Registrar antes do efeito externo. Uma resposta perdida não autoriza repetir.
            if view.thread_id in group.get("uncertain", []):
                raise DesktopError(f"Criação anterior incerta. Confira o grupo e use {command_ref('link')} no tópico existente.")
            self.save(owner, dict(group, uncertain=[*group.get("uncertain", []), view.thread_id]))
            created = await self.bot.create_forum_topic(chat_id=group["chat"], name=title)
            topic = created.message_thread_id
            if type(topic) is not int or topic <= 1 or str(topic) in topics:
                raise DesktopError(instructions(STALE))
        group = self.binding(owner, key)
        topics = group["topics"]
        old = topics.get(str(topic))
        if (old or {}).get("version") != version:
            raise DesktopError(instructions(STALE))
        row = dict(version=secrets.token_hex(12), saved=expected, pin=old["pin"] if old else None)
        if (old or {}).get("native_topic"):
            row["native_topic"] = old["native_topic"]
        if recovery:
            row["recovery"] = recovery
        if not group.get("plain"):
            from bot.topic_directory import seal
            actual = title if created_here else self.topic_names.get(topic)
            row.update(name_box=seal(actual, exact=True) if actual else seal(title), from_codex=not actual)
            if created_here:
                row["original_icon"] = topic_icons.original(created)
            elif topic in self.topic_icons:
                row["original_icon"] = self.topic_icons[topic]
            for field in ("indicator", "custom_name", "original_icon", "applied_icon", "icon_uncertain",
                          "manual_closed", "synced_closed", "missing_notice"):
                if old and field in old:
                    row[field] = old[field]
            if not created_here and actual and not (old or {}).get("title_hash"):
                row["custom_name"] = True
        if not group.get("plain") and (created_here or (old or {}).get("title_hash")):
            row["title_hash"] = (old or {}).get("title_hash") or title_hash(title)
        if (old or {}).get("origin") or getattr(service, "topic_origin", None) == view.thread_id:
            row["origin"] = view.thread_id
        reservations = dict(group.get("origins", {}))
        reservations.pop(str(topic), None)
        self.save(owner, dict(group, topics={**topics, str(topic): row}, origins=reservations,
                              uncertain=[tid for tid in group.get("uncertain", []) if tid != view.thread_id]))
        self.offers.pop(topic, None)
        self.topic_icons.pop(topic, None)
        if created_here and not group.get("plain"):
            self.topic_names[topic] = title
        if recovery:
            from bot.topic_recovery import pin
            try:
                await pin(self, owner, key, topic, row["version"])
            except Exception:
                return f"⚠️ Tópico bloqueado. Use {command_ref('refresh')} nele para fixar a recuperação."
            return "🔒 Tópico vinculado com envio bloqueado."
        session = self.session(owner, self.group, topic)
        session.use(service.route, service.session, view, name)
        self.request = None
        try:
            await session.pin(force=True)
        except Exception as exc:
            logger.warning("Fixação de tópico pendente (%s)", type(exc).__name__)
            self.binding(owner, key, topic, row["version"])
            return f"⚠️ Tópico vinculado. Use {command_ref('refresh')} nele para tentar fixar novamente."
        if group.get("plain"):
            return f"✅ Conversa vinculada ao grupo · {title}"
        return f"✅ Tópico vinculado · {self.topic_name(topic, title)}\nAbra o fixado no grupo para continuar."

    def pause_sync(self):
        for child in self.children.values():
            child.pause_sync()
        if self.group:
            for field in ("sync", "sync_account", "since", "suggestions", "seen", "reverse", "job", "origins", "uncertain"):
                self.group.pop(field, None)

    def persist(self, owner, scope):
        if self.scope == scope:
            if self.group:
                self.save(owner, self.load(owner))
            for child in self.children.values():
                child.persist(owner, scope)

    def target(self, owner, chat):
        self.load(owner)
        if chat == self.chat:
            return self
        saved = forums(preferences(self.gate, owner, self.scope)).get(chat)
        if not saved:
            if self.chat is None and not self.request:
                self.chat = chat
                return self
            if chat not in self.children:
                # Conservar só um pedido sem autorização.
                for cid, child in list(self.children.items()):
                    if not child.group:
                        child.reset()
                        del self.children[cid]
                self.children[chat] = Forum(self.bot, self.desktop, chat)
                self.children[chat].indicators.catalog = self.indicators.catalog
            return self.children[chat]
        project = self.desktop.project
        if saved["project"] != project_key(project):
            project = Path(saved.get("path", ""))
            if not project.is_absolute() or project_key(project) != saved["project"]:
                raise DesktopError("Projeto de origem indisponível.")
        if chat not in self.children:
            service = self.desktop
            if project != service.project:
                service = self.desktop.topic_session(None)
                service.project = project
            self.children[chat] = Forum(self.bot, service, chat)
            self.children[chat].indicators.catalog = self.indicators.catalog
        return self.children[chat]

    async def menu(self, update, context, action="topics", *args):
        owner = update.effective_user.id
        self.load(owner)
        groups = forums(preferences(self.gate, owner, self.scope))
        project = project_key(self.desktop.project)
        local = [g for g in groups.values() if g["project"] == project]
        if action == "topics_open":
            chat, token = args
            if not any(g["chat"] == chat and g["key"] == token for g in local):
                raise DesktopError(instructions(STALE))
            self.focus = chat
            action, args = "topics", ()
        chat = self.focus or self.chat
        if chat in groups and groups[chat]["project"] != project:
            raise DesktopError("Gerencie o grupo no projeto de origem.")
        target = self.target(owner, chat) if chat else self
        names = await group_names(self.bot, [g for g in local if g["chat"] != chat])
        links = [("🗂 " + names[g["chat"]], ("topics_open", g["chat"], g["key"]))
                 for g in local if g["chat"] != chat]
        return await target._menu(update, context, links, action, *args)

    async def _menu(self, update, context, links, action, *args):
        owner = update.effective_user.id
        group = self.load(owner)
        context.user_data.pop("target", None)
        notice = ""
        request = self.request
        if request and time.monotonic() - request[0] > 300:
            self.request = request = None
        if action == "topics_approve":
            await panel(update, context, "🔐 Confirme o grupo no PC em até 90 segundos.")
            await self.authorize_group(owner, *args)
            group, request = self.group, None
        if not group:
            buttons = []
            if request:
                buttons.append(("🔐 Autorizar no PC", ("topics_approve", request)))
                notice = f"📨 {request[3]} · ID {request[1]}\n\n"
            return await panel(update, context, "🗂 Grupo privado\n\n" + notice + instructions(SETUP), buttons + links + [HOME])
        key = group["key"]
        if action == "topics":
            from bot.group_migration import discover
            await discover(self, owner)
            group = self.binding(owner, key)
        if group.get("migration") and not (action in ("topics_remove", "topics_drop") and args == (key,)):
            from bot.group_migration import menu
            return await menu(self, update, context, links, action, *args)
        if action.startswith("topics_setup") or action.startswith("topics_import"):
            from bot.topic_manage import manage
            return await manage(self, update, context, action, *args)
        if action.startswith("topics_life_"):
            from bot.topic_lifecycle import review
            return await review(self, update, context, action, *args)
        if action.startswith("topics_pick"):
            from bot.topic_picker import picker
            return await picker(self, update, context, action, *args)
        if action.startswith("topics_icons_"):
            return await topic_icons.batch(self, update, context, action, *args)
        if action in ("topics_balloon", "topics_balloon_apply"):
            expected, topic, version, revision = args
            group = await self.check(owner, expected)
            row = self.binding(owner, expected, topic, version)
            if (topic <= 1 or group.get("plain") or "original_icon" in row or topic_icons.mode(group) != "icon"
                    or group.get("indicator_revision") != revision):
                raise DesktopError(instructions(STALE))
            if action == "topics_balloon":
                return await panel(update, context,
                    f"🎨 {self.topic_name(topic)}\n🗂 {self.group_name}\n\n"
                    "O tópico usa o balão colorido padrão, sem emoji?\n\n"
                    "Confirme somente se o balão estiver visível. Se houver um emoji, edite o ícone no Telegram "
                    "com o bot ligado para registrar o original. Uma confirmação incorreta pode apagá-lo.",
                    [("✅ Sim, usa o balão padrão", ("topics_balloon_apply", *args)), TOPICS])
            self.remember_icon(owner, topic, None)
            return await panel(update, context, "✅ Balão original registrado. O status será atualizado em breve.", [TOPICS])
        if action in ("topics_indicator_menu", "topics_indicators"):
            group = await self.check(owner, args[0])
            if group.get("plain"):
                raise DesktopError(instructions(STALE))
            if action == "topics_indicators":
                _, revision, choice = args
                if (revision != group.get("indicator_revision") or choice not in topic_icons.MODES
                        or choice == topic_icons.mode(group)):
                    raise DesktopError(instructions(STALE))
                group = dict(group, indicators=choice != "off", indicator_mode=choice,
                             indicator_revision=secrets.token_hex(12))
                self.save(owner, group)
                notice = "✅ Preferência salva para este grupo."
            return await topic_icons.settings(self, update, context, group, notice)
        if action in ("topics_copy", "topics_copy_apply"):
            if security.policy.level:
                raise DesktopError("Cópia protegida pela Central de Segurança no Windows.")
            expected, revision, enable = args
            self.binding(owner, expected)
            if revision != group.get("copy_revision") or enable == bool(group.get("allow_group_copy")):
                raise DesktopError(instructions(STALE))
            if action == "topics_copy":
                return await panel(update, context,
                    f"📋 Cópia · {self.group_name or 'Grupo privado'}\n\n" +
                    ("Permitir copiar e encaminhar novas mensagens, incluindo respostas e históricos?"
                     if enable else "Proteger novas mensagens contra cópia e encaminhamento?") +
                    "\nMensagens antigas e fixados existentes conservam a proteção anterior.",
                    [("✅ Confirmar cópia" if enable else "🔒 Confirmar proteção",
                      ("topics_copy_apply", expected, revision, enable)), TOPICS])
            await self.check(owner, expected)
            group = dict(group, allow_group_copy=enable, copy_revision=secrets.token_hex(12))
            self.save(owner, group)
            notice = "✅ Preferência aplicada às novas mensagens deste grupo."
        if action == "topics_audit":
            expected, epoch, pause = args
            self.binding(owner, expected)
            if group.get("audit_epoch") != epoch:
                raise DesktopError(instructions(STALE))
            group = dict(group, audit_pause=pause, audit_epoch=secrets.token_hex(12))
            self.save(owner, group)
        if action.startswith("topics_dir_") or action in ("topics_admin", "topics_names", "topics_safety", "topics_history", "topics_new", "topics_groups"):
            self.binding(owner, args[0])
        if action == "topics_dir_open":
            group = await self.check(owner, key)
        if action == "topics_names":
            from bot.topic_directory import recover_names
            await panel(update, context, "🔎 Buscando títulos no Codex…\n\nConsultando as contas vinculadas ao grupo.")
            notice = await recover_names(self, owner, key)
            group = self.binding(owner, key)
        if action == "topics_remove":
            self.binding(owner, *args)
            dest = "grupo e todos os vínculos"
            if len(args) > 1:
                dest = "conversa do grupo" if group.get("plain") else "tópico"
                if name := self.topic_name(args[1]):
                    dest += " · " + name
            return await panel(update, context,
                               f"🔓 Desvincular {dest}?\n\nAs mensagens e os fixados já publicados permanecem no Telegram.",
                               [("Desvincular", ("topics_drop", *args)), TOPICS])
        if action == "topics_drop":
            self.binding(owner, *args)
            if len(args) == 1:
                await self.unlink(owner)
                return await panel(update, context, "✅ Grupo desvinculado.", [HOME])
            topic = args[1]
            if topic in self.sessions:
                self.sessions.pop(topic).clear()
            from bot.topic_sync import detached
            self.save(owner, detached(group, str(topic)))
            self.linked_titles.pop(topic, None)
            self.topic_names.pop(topic, None)
            group = self.group
            notice = "✅ Tópico desvinculado."
        if action == "topics_preview":
            self.binding(owner, args[0])
            expected = self.selection(owner, context)
            topic = args[1]
            old = group["topics"].get(str(topic))
            if topic and not old and (not request or request[2] != topic or request[4] != args[2]):
                raise DesktopError(instructions(STALE))
            if old and (old["version"] != args[2] or old["saved"]["thread_id"] != expected["thread_id"]):
                raise DesktopError(instructions(STALE))
            title = title_forum(context.user_data["active_name"])
            verb = ("Vincular conversa ao grupo" if group.get("plain") else
                    "Criar tópico" if not topic else self.link_label(topic))
            await self.check(owner, key)
            return await panel(update, context,
                f"🗂 {verb}?\n\n💬 {title}\n👤 {self.desktop.route.title}\n🗂 {self.group_name}\n\n"
                "O título e os saldos ficarão visíveis no grupo. O histórico será aberto sob demanda. "
                "Cada envio pede confirmação e pode compartilhar o contexto original com esta conta.",
                [(verb, ("topics_link", key, topic, expected, title, (old or {}).get("version"))), TOPICS])
        if action == "topics_link":
            notice = await self.link(owner, context, *args)
            group, request = self.group, None
        plain = group.get("plain")
        size = len(group["topics"])
        count = "1 tópico vinculado" if size == 1 else f"{size} tópicos vinculados"
        lines = ["🗂 " + (self.group_name or "Grupo privado")[:70], "📁 Projeto · " + self.desktop.project.name,
                 "Grupo sem tópicos" if plain else count]
        if notice:
            lines += ["", notice]
        from dataclasses import replace
        from bot.topic_directory import PAGE, STATES, browse, controls
        from bot.topic_sync import MODES
        from bot.history_audit import progress as audit_progress
        admin = action == "topics_admin"
        history = action in ("topics_history", "topics_audit")
        safety = action in ("topics_safety", "topics_copy_apply")
        back_admin = ("↩️ Administração", ("topics_admin", key))
        if action == "topics_groups":
            return await panel(update, context, "🗂 Trocar de grupo\n\nEscolha outro grupo do projeto.", links + [TOPICS])
        mode = group.get("sync", "assist")
        tid = context.user_data.get("selected")
        items = list(group["topics"].items())
        labels = {account_proof(self.desktop, owner, self.scope, r): r.title
                  for r in self.desktop.routes(owner) if r.granted}
        buttons = []
        if group.get("sync_account"):
            sync_name = labels.get(group["sync_account"]["account"], "Revogada")
            lines.extend(["", "👤 Conta padrão · " + sync_name])
        elif not plain:
            lines += ["", "👤 Conta padrão · Escolher"]
        if not plain:
            lines += ["", "🔄 Sincronização", "Codex → Telegram · " + MODES[mode],
                      "Telegram → Codex · " + MODES[group.get("reverse", "assist")]]
            status = audit_progress(group)
            if status:
                lines += status
                if history:
                    pause = not group.get("audit_pause")
                    buttons.append(("⏸ Pausar leitura" if pause else "▶️ Retomar leitura",
                                    ("topics_audit", key, group.get("audit_epoch"), pause)))
                    buttons.append(("🔄 Atualizar progresso", ("topics_history", key)))
            if history:
                buttons.append(("🔄 Buscar nomes no Codex", ("topics_names", key)))
                return await panel(update, context, "\n".join(lines), buttons + [back_admin, TOPICS])
            if group.get("job"):
                from bot.topic_import import progress
                job = group["job"]
                if admin:
                    lines += ["", progress(job)]
                elif job["queue"] or job.get("pending"):
                    lines += ["", "📥 Importação · " + progress(job).splitlines()[0],
                              f"🕓 Pendências · {len(job.get('pending', {}))}"]
                    if job.get("reason"):
                        lines.append(job["reason"])
        if admin and not plain:
            style = topic_icons.MODES[topic_icons.mode(group)]
            buttons.extend([("👤 Conta padrão do grupo", ("topics_setup_account", key, 0)),
                            ("⚙️ Sincronização · " + MODES[mode], ("topics_pick_mode", key)),
                            ("📥 Gerenciar importação" if group.get("job") else "📥 Importar conversas existentes",
                             ("topics_import", key)),
                            ("🎨 Status · " + style, ("topics_indicator_menu", key)),
                            ("📚 Históricos e nomes", ("topics_history", key)),
                            ("🔒 Tópicos exclusivos por conta", ("exclusive", (group["chat"], key))),
                            ("🛡 Segurança do grupo", ("topics_safety", key))])
            return await panel(update, context, "\n".join(lines), buttons + [TOPICS, HOME])
        if safety:
            lines = [lines[0], "", "🛡 Segurança do grupo"]
            if notice:
                lines.extend(["", notice])
            if security.policy.level:
                lines.append("🔒 Cópia protegida pelo Windows")
            else:
                copying = group.get("allow_group_copy") is True
                buttons.append(("📋 Cópia no grupo · " + ("Permitida" if copying else "Protegida"),
                                ("topics_copy", key, group.get("copy_revision"), not copying)))
            if plain and items:
                number, row = items[0]
                buttons.append(("🔓 Desvincular conversa", ("topics_remove", key, int(number), row["version"])))
            buttons.append(("🔓 Desvincular grupo", ("topics_remove", key)))
            return await panel(update, context, "\n".join(lines), buttons + ([TOPICS] if plain else [back_admin, TOPICS]))
        if action == "topics_dir_item":
            from bot.topic_directory import manage_link
            return await manage_link(self, update, context, key, *args[1:], labels, lines[0])
        selection = await controls(update, context, key, action, args, labels, items, lines[0])
        if selection is None:
            return
        matches = list(browse(self, items, labels, selection, tid, context.user_data.get("active_name")))
        page = min(selection.page, max(0, (len(matches)-1)//PAGE))
        selection = replace(selection, page=page)
        visible = matches[page*PAGE:page*PAGE+PAGE]
        if action in ("topics_dir_open", "topics_dir_manage") and not plain:
            opening = action == "topics_dir_open"
            for topic, row, label, _ in visible:
                account = labels.get(row["saved"]["account"], "Revogada")
                target = (("topic_url", group["chat"], topic) if opening else
                          ("topics_dir_item", key, selection, topic, row["version"]))
                buttons.append((f"💬 {label[:38]} · {account[:20]}", target))
            prompt = ("💬 Abrir no Telegram\nA seleção do privado será mantida." if opening else
                      "🛠 Gerenciar vínculos\nEscolha um tópico para atualizar a conta ou desvincular.")
            if not buttons:
                prompt = "Nenhum tópico corresponde aos filtros atuais."
            buttons.append(("↩️ Voltar à lista", ("topics_dir_list", key, selection)))
            return await panel(update, context, lines[0] + "\n\n" + prompt, buttons)
        if not plain and size:
            buttons.extend([("🔎 Pesquisar", ("topics_dir_find", key, selection)),
                            ("🎛 Filtros", ("topics_dir_filters", key, selection))])
            filters = [selection.query, labels.get(selection.account, "Revogada") if selection.account else "",
                       STATES.get(selection.state)]
            if any(filters):
                lines += ["", f"🔎 {len(matches)} de {size} · " + " · ".join(filter(None, filters))]
                buttons.append(("✖️ Limpar filtros", ("topics",)))
            if len(matches) > PAGE:
                lines.extend(["", f"📑 Tópicos · Página {page+1} de {(len(matches)+PAGE-1)//PAGE}"])
                for step, name in ((-1, "⬅️ Anteriores"), (1, "➡️ Próximos")):
                    if 0 <= page+step and (page+step)*PAGE < len(matches):
                        buttons.append((name, ("topics_dir_list", key, replace(selection, page=page+step))))
            if not matches:
                lines.extend(["", "Nenhum tópico encontrado."])
            else:
                if group["chat"] < -10**12:
                    buttons.append(("↗️ Abrir tópico", ("topics_dir_open", key, selection)))
                buttons.append(("🛠 Gerenciar vínculos", ("topics_dir_manage", key, selection)))
        from core.telegram_settings import exclusive_chats
        exclusive = set(exclusive_chats(self.gate, owner, self.scope).values())
        for topic, row, label, name in visible:
            saved = row["saved"]
            label = label or "Conversa do grupo"
            lines.extend(["", "💬 " + label[:64]])
            if row.get("recovery"):
                lines.append(f"📖 Verificado · {command_ref('history')} · 🔒 envio bloqueado" if row.get("audit", {}).get("done")
                             else "🔒 Histórico pendente · envio bloqueado")
            elif saved["thread_id"] in exclusive:
                lines.append("🔒 Exclusiva desta conta")
            elif plain and tid == saved["thread_id"]:
                buttons.append(("👤 Atualizar conta",
                                ("topics_preview", key, topic, row["version"])))
            account = labels.get(saved["account"], "Revogada")
            if row.get("follow_global"):
                account += " · 🌐 Global"
            elif row.get("priority"):
                account += " · 🔄 Ao esgotar" if row.get("exhausted") else " · ⚡ Prioridade automática"
            lines.append("👤 " + account)
            if not plain and name and title_forum(name) != label:
                lines.append("Conversa · " + title_forum(name)[:64])
        if not plain:
            missing = sum(int(num) not in self.topic_names and int(num) not in self.linked_titles
                          for num, _ in items)
            if missing:
                lines += ["", f"🏷 Nomes a confirmar · {missing}", "Administrar grupo → Históricos e nomes"]
            buttons.extend([("➕ Novo tópico", ("topics_new", key)), ("⚙️ Administrar grupo", ("topics_admin", key))])
        else:
            if not size:
                buttons.append(("🔎 Pesquisar e vincular", ("topics_pick_search", key)))
            buttons.append(("🛡 Segurança do grupo", ("topics_safety", key)))
        found = any(row["saved"]["thread_id"] == tid for _, row in items)
        if tid and not found and not (plain and size):
            if request and request[2] and str(request[2]) not in group["topics"]:
                buttons.insert(0, ("🔗 " + self.link_label(request[2]), ("topics_preview", key, request[2], request[4])))
            if plain:
                buttons.insert(0, ("🔗 Vincular conversa ao grupo", ("topics_preview", key, None, None)))
        if action == "topics_new" and not plain:
            options = [("🔎 Buscar conversa", ("topics_pick_search", key)),
                       ("🔍 Conversas não vinculadas", ("topics_pick_missing", key))]
            if tid and not found:
                options.insert(0, ("➕ Criar tópico da conversa", ("topics_preview", key, None, None)))
            return await panel(update, context, lines[0] + "\n\n➕ Novo tópico\n"
                               "Escolha uma conversa do projeto. Para vincular um tópico existente, "
                               f"envie {command_ref('link')} dentro dele.", options + [CHATS, TOPICS])
        if not plain and not size:
            lines.extend(["", f"Para usar uma conversa existente, envie {command_ref('link')} no tópico livre."])
        if links:
            buttons.append(("🗂 Trocar de grupo", ("topics_groups", key)))
        buttons += [CHATS, HOME]
        await panel(update, context, "\n".join(lines), buttons)

    async def refresh_usage(self, owner, scope, balances, started):
        if self.scope != scope:
            return
        self.indicators.limits(balances, started)
        for child in list(self.children.values()):
            await child.refresh_usage(owner, scope, balances, started)
        for session in list(self.sessions.values()):
            route = session.service.route
            if route and route.tag in balances and session.view:
                try:
                    await session.pin(balances[route.tag], started=started)
                except Exception as exc:
                    logger.warning("Fixado do tópico indisponível (%s)", type(exc).__name__)

    async def handle(self, update, context, owner, chat):
        group = self.load(owner)
        if group and group["chat"] != chat:
            return
        message = update.effective_message
        change = update.chat_member or update.my_chat_member
        if change or (update.message and (message.new_chat_members or message.left_chat_member)):
            if self.request and self.request[1] == chat:
                self.request = None
            if group:
                joined = message and any(m.id not in (owner, self.bot.id) for m in message.new_chat_members)
                if (joined or (message and message.left_chat_member)
                        or (change and (change.new_chat_member.user.id not in (owner, self.bot.id)
                                        or change.new_chat_member.status in ("left", "kicked")))):
                    await self.unlink(owner)
                    return await self.private(owner, f"🔒 Grupo desvinculado por mudança de participantes. Confira {command_ref('topics')}.")
                await self.check(owner, group["key"])
            return
        user = update.effective_user
        query = update.callback_query
        if (not user or user.is_bot or user.id != owner or not message or message.chat_id != chat
                or not (update.message or query) or message.sender_chat or message.via_bot
                or message.forward_origin or message.is_automatic_forward):
            return
        if query and (not message.from_user or message.from_user.id != self.bot.id):
            return
        if query and group and isinstance(query.data, str) and query.data.startswith("review:"):
            from bot.project_review import decide
            return await decide(update, context)
        if not query and message.date.timestamp() <= context.bot_data.get("ready_at", 0):
            return
        topic = message.message_thread_id if message.is_topic_message else None
        if not query and group and not group.get("plain"):
            created = getattr(message, "forum_topic_created", None)
            edited = getattr(message, "forum_topic_edited", None)
            reply = getattr(message, "reply_to_message", None)
            origin = getattr(reply, "forum_topic_created", None)
            if (topic and origin and reply.message_id == topic and reply.chat_id == chat
                    and topic not in self.topic_names
                    and not group["topics"].get(str(topic), {}).get("custom_name")):
                self.remember_name(owner, topic, origin.name)
            if edited and topic and getattr(edited, "icon_custom_emoji_id", None) is not None:
                self.remember_icon(owner, topic, edited)
            if edited and topic and getattr(edited, "name", None):
                self.remember_name(owner, topic, edited.name, edited=True)
            if created and message.from_user and message.from_user.id == owner:
                if str(topic or message.message_id) not in group["topics"]:
                    self.remember_icon(owner, topic or message.message_id, created)
                self.remember_name(owner, topic or message.message_id, created.name)
                from bot.topic_origin import incoming
                return await incoming(self, owner, topic or message.message_id, created.name)
            closed = getattr(message, "forum_topic_closed", None)
            reopened = getattr(message, "forum_topic_reopened", None)
            if (closed or reopened) and str(topic) in group["topics"]:
                row = group["topics"][str(topic)]
                updated = dict(row, manual_closed=bool(closed), synced_closed=False)
                self.save(owner, dict(group, topics={**group["topics"], str(topic): updated}))
                return
            if edited or closed:
                self.offers.pop(topic, None)
                return
        if not query and not message.text:
            return
        command = (message.text or "").strip().lower()
        if not query and command.startswith("/"):
            head = canonical(command.split()[0], self.bot.username)
            command = head if head == "/effort" else canonical(command, self.bot.username)
            if command == "/link":
                self.offers.pop(topic, None)
                return await self.request_link(owner, chat, topic if topic and topic > 1 else None)
            if command == "/topics" and group:
                # O link de administração enviado no grupo deve continuar útil sem abrir o painel privado aqui.
                if group["topics"].get(str(topic), {}).get("recovery"):
                    command = "/status"
                else:
                    await self.check(owner, group["key"])
                    return await self.bot.send_message(
                        chat_id=chat, message_thread_id=topic if topic and topic > 1 else None,
                        text="🗂 Gerencie os tópicos na conversa privada com o bot.\n\n"
                             "Aqui, use /status no tópico vinculado para consultar o envio.",
                        protect_content=self.protect(owner))
            if command[1:] not in GROUP_COMMANDS:
                return
        if command == "/help" and group:
            await self.check(owner, group["key"])
            options = dict(chat_id=chat, message_thread_id=topic if topic and topic > 1 else None)
            language = locale(preference(self.gate, owner, self.scope), update.effective_user)
            help_message = help_text(GROUP_COMMANDS, language)
            if sent := await send_rich(self.bot, content(help_message), protect_content=self.protect(owner), **options):
                return sent
            await self.check(owner, group["key"])
            return await self.bot.send_message(text=help_message, protect_content=self.protect(owner), **options, **styled(help_message))
        if group and command in ("/account", "/usage", "/model", "/effort", "/mode", "/release", "/watch", "/unwatch") and str(1 if group.get("plain") else topic) not in group["topics"]:
            await self.check(owner, group["key"])
            return await self.private(owner, f"Abra uma conversa vinculada ou use {command_ref('topics')} para configurar o grupo.")
        if group and (bool(topic and topic > 1) == group.get("plain", False)):
            await self.check(owner, group["key"])
        if group and group.get("plain") and not topic:
            topic = 1
        elif not topic or topic <= 1:
            return
        if not group or str(topic) not in group["topics"]:
            return
        await self.check(owner, group["key"])
        if ((not query and command == "/mode") or
                (query and (query.data or "").startswith("topic:mode:"))):
            from bot.topic_mode import handle
            return await handle(self, owner, group, topic, query)
        if ((not query and command in ("/watch", "/unwatch")) or
                (query and (query.data or "").startswith(("topic:notify:", "topic:unwatch:")))):
            from bot.release_watch import group_request
            return await group_request(self, owner, group, topic, query, command)
        pending = self.release_requests.get(topic)
        if pending and (time.monotonic() > pending.request.expires or pending.key != group["key"]
                        or pending.row != group["topics"][str(topic)]):
            self.release_requests.pop(topic)
        if ((not query and command == "/release") or
                (query and (query.data or "").startswith("topic:release:"))):
            from bot.topic_release import handle_release
            return await handle_release(self, owner, group, topic, query, message)
        if group["topics"][str(topic)].get("recovery"):
            from bot.topic_recovery import handle
            return await handle(self, owner, group, topic, query, message, command, context)
        session = self.session(owner, group, topic)
        try:
            await session.handle(context, message, query, command)
        except DesktopError as exc:
            # Só responder no tópico com vínculo e permissões ainda válidos.
            from bot.group_commands import labels
            row = self.binding(owner, group["key"], topic, session.version)
            name = self.topic_name(topic, session.name) or "Conversa vinculada"
            route = labels(self, owner).get(row["saved"]["account"])
            account = route.title if route else "Conta não confirmada"
            notice = f"💬 {name[:80]}\n👤 {account}\n\n{exc}"
            if session.view and route and session.service.route == route:
                try:
                    await session.guard()
                    now = time.monotonic()
                    fingerprint = (session.version, hash(notice))
                    previous = self.topic_errors.get(topic)
                    if previous and previous[0] == fingerprint and now - previous[1] < 30:
                        if query:
                            await query.answer("Confira o aviso recente neste tópico.")
                        return
                    await session.post(notice)
                    self.topic_errors[topic] = (fingerprint, now)
                    return
                except Exception:
                    pass
            await self.topic_notice(owner, session, str(exc))

    async def intercept(self, update, context):
        """Nenhum evento de grupo pode chegar aos handlers de administração."""
        chat = update.effective_chat
        if not chat or chat.type == "private":
            return
        try:
            owner = self.gate.paired_user_id()
            if owner and chat.type in ("group", "supergroup"):
                try:
                    self.load(owner)
                    groups = forums(preferences(self.gate, owner, self.scope))
                    user = update.effective_user
                    message = update.effective_message
                    if update.message and message and not message.forward_origin:
                        before = getattr(message, "migrate_from_chat_id", None)
                        after = getattr(message, "migrate_to_chat_id", None)
                        if before or after:
                            from bot.group_migration import reserve, notify as notify_move
                            src, dest = (before, chat.id) if before else (chat.id, after)
                            if src in groups and dest not in groups and src != dest:
                                target = self.target(owner, src)
                                if reserve(target, owner, dest):
                                    await notify_move(target, owner)
                            raise ApplicationHandlerStop
                    linking = (user and user.id == owner and update.message and message
                               and canonical((message.text or "").strip(), self.bot.username) == "/link")
                    if (user and user.id == owner and not user.is_bot and message and (update.message or update.callback_query)):
                        known = (chat.id in groups or linking) and not (
                            message.sender_chat or message.via_bot or message.forward_origin or message.is_automatic_forward)
                        security.policy.record("group" if known else "deny_group")
                    if chat.id not in groups and not linking and not (
                            chat.id == self.chat or chat.id in self.children):
                        raise ApplicationHandlerStop
                    select_language(self.gate, owner, user if user and user.id == owner else None, self.scope)
                    target = self.target(owner, chat.id)
                    await target.handle(update, context, owner, chat.id)
                    if linking and target.desktop is self.desktop and (target.group or target.request):
                        self.focus = chat.id
                except ApplicationHandlerStop:
                    raise
                except Exception as exc:
                    logger.warning("Operação de tópico recusada (%s)", type(exc).__name__)
                    user = update.effective_user
                    notify = (user and owner == user.id) or update.chat_member or update.my_chat_member
                    if isinstance(exc, FormatChanged):
                        raise ApplicationHandlerStop
                    if notify and time.monotonic() - self.last_notice > 10:
                        self.last_notice = time.monotonic()
                        detail = str(exc) if isinstance(exc, DesktopError) else "Verifique o grupo e suas permissões."
                        await self.private(owner, f"⚠️ Tópicos\n\n{detail}\nConfira {command_ref('topics')} e /status antes de repetir.")
        except Exception as exc:
            logger.warning("Acesso ao fórum indisponível (%s)", type(exc).__name__)
        raise ApplicationHandlerStop
