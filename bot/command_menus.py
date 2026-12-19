"""Sugestões específicas do pareamento. O menu nunca substitui a autorização."""
import asyncio
import logging

from telegram.error import TelegramError

from bot.i18n import DEFAULT, LANGUAGES, menu

logger = logging.getLogger(__name__)


def variants(scope):
    for code in LANGUAGES:
        yield {"scope": scope, "language_code": code}
    yield {"scope": scope}


async def publish(bot, scope, keys, preference, check):
    for options in variants(scope):
        lang = options.get("language_code", DEFAULT) if preference == "auto" else preference
        check()
        await bot.set_my_commands(menu(keys, lang), **options)
    check()


async def clear(bot, scope):
    # Uma falha em uma lista não deve impedir a remoção das outras.
    for options in variants(scope):
        try:
            async with asyncio.timeout(5):
                await bot.delete_my_commands(**options)
        except (TelegramError, TimeoutError) as exc:
            logger.warning("Remoção de sugestões pendente (%s)", type(exc).__name__)
