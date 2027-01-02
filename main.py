"""Botni ishga tushirish nuqtasi."""

import asyncio
import logging
import sys

from aiogram import Bot, Dispatcher
from aiogram.exceptions import TelegramAPIError
from aiogram.types import BotCommand, ErrorEvent
from pydantic import ValidationError

from config import Settings, get_settings
from gemini_service import GeminiService, InMemoryHistoryStore
from handlers import create_router

logger = logging.getLogger(__name__)


def create_dispatcher(settings: Settings, gemini: GeminiService) -> Dispatcher:
    dispatcher = Dispatcher()
    dispatcher.include_router(create_router(settings, gemini))

    @dispatcher.errors()
    async def on_error(event: ErrorEvent) -> bool:
        """Kutilmagan xatolar uchun oxirgi himoya."""
        logger.error("Kutilmagan xato", exc_info=event.exception)
        message = event.update.message
        if message:
            try:
                await message.answer("⚠️ Kutilmagan xatolik yuz berdi. Qayta urinib ko'ring.")
            except TelegramAPIError:
                logger.warning("Xato haqida xabar yuborib bo'lmadi")
        return True

    return dispatcher


async def main() -> None:
    try:
        settings = get_settings()
    except ValidationError as exc:
        # Qiymatlarni chop etmaymiz, faqat maydon nomlarini
        fields = ", ".join(str(error["loc"][0]).upper() for error in exc.errors())
        sys.exit(f".env da xato yoki yetishmayotgan qiymatlar: {fields}")

    logging.basicConfig(
        level=settings.log_level.upper(),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    # HTTP kutubxonalarining ortiqcha loglarini kamaytiramiz
    logging.getLogger("httpx2").setLevel(logging.WARNING)

    history = InMemoryHistoryStore(settings.history_max_turns, settings.history_max_users)
    gemini = GeminiService(settings, history)
    bot = Bot(settings.bot_token.get_secret_value())
    dispatcher = create_dispatcher(settings, gemini)

    try:
        await bot.set_my_commands(
            [
                BotCommand(command="start", description="Boshlash"),
                BotCommand(command="pro", description="Murakkab tahlil"),
                BotCommand(command="reset", description="Tarixni tozalash"),
                BotCommand(command="id", description="Mening ID'im"),
            ]
        )
        await bot.delete_webhook()
        await dispatcher.start_polling(
            bot,
            allowed_updates=dispatcher.resolve_used_update_types(),
            tasks_concurrency_limit=100,
        )
    finally:
        await gemini.close()
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())