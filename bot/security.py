"""Política anterior aos handlers privados e de fórum, inclusive para botões."""
from telegram.ext import ApplicationHandlerStop, ExtBot
from telegram.error import TelegramError

from bot.i18n import canonical
from core import security


async def screen(update, context):
    policy = security.policy
    if policy.expired():
        policy.record("expired")
        raise ApplicationHandlerStop
    if not (update.message or update.callback_query):
        return
    user, chat, message = update.effective_user, update.effective_chat, update.effective_message
    owner = context.bot_data["desktop"].gate.paired_user_id()
    private = chat and chat.type == "private"
    valid = owner and user and user.id == owner and not user.is_bot and message and chat
    if private:
        valid = valid and chat.id == owner
        if policy.level and valid and update.message and (
                message.forward_origin or message.sender_chat or message.via_bot):
            policy.record("deny_private")
            raise ApplicationHandlerStop
        policy.record("private" if valid else "deny_private")
        parts = (message.text or "").split(maxsplit=1)
        if valid and update.message and parts and canonical(parts[0].split("@")[0]) == "/lock":
            policy.record("revoke")
    elif not valid or "forum" not in context.bot_data or chat.type not in ("group", "supergroup"):
        policy.record("deny_group")
    # Não interromper mudanças de participantes. Os filtros originais ainda decidem o acesso.


class SecureBot(ExtBot):
    async def _do_post(self, endpoint, data, **kwargs):
        # Última barreira, inclusive Rich Text, arquivos, alertas e tarefas de fundo.
        if security.policy.expired() and endpoint not in ("getUpdates", "getMe", "deleteWebhook"):
            raise TelegramError("Sessão expirada")
        if security.policy.level and endpoint in ("sendMessage", "sendRichMessage", "sendPhoto", "sendDocument"):
            data = dict(data, protect_content=True)
        return await super()._do_post(endpoint, data, **kwargs)
