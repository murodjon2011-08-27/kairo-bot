"""Botni ishga tushirish nuqtasi."""

import asyncio
import hashlib
import logging
import os
import sys

from aiogram import Bot, Dispatcher
from aiogram.enums import ChatType
from aiogram.exceptions import TelegramAPIError
from aiogram.types import BotCommand, ErrorEvent, Message
from aiogram.webhook.aiohttp_server import SimpleRequestHandler, setup_application
from aiohttp import web
from pydantic import ValidationError

from admin import create_admin_router
from config import Settings, get_settings
from gemini_service import GeminiService, InMemoryHistoryStore
from handlers import create_router
from users import UserStore

logger = logging.getLogger(__name__)


def create_dispatcher(
    settings: Settings, gemini: GeminiService, store: UserStore
) -> Dispatcher:
    dispatcher = Dispatcher()

    @dispatcher.message.outer_middleware()
    async def remember_user(handler, message: Message, data: dict):
        user = message.from_user
        if user and message.chat.type == ChatType.PRIVATE:
            try:
                await store.add(user.id, user.full_name, user.username)
            except Exception:
                # Baza ishlamasa ham bot javob berishda davom etadi
                logger.exception("Foydalanuvchini saqlab bo'lmadi")
        return await handler(message, data)

    # Admin router oldin turadi, aks holda e'lon matni Gemini'ga ketadi
    dispatcher.include_router(create_admin_router(settings, store))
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


WEBHOOK_PATH = "/webhook"


def create_web_app(dispatcher: Dispatcher, bot: Bot, secret: str) -> web.Application:
    app = web.Application()

    async def health(_: web.Request) -> web.Response:
        return web.Response(text="ok")

    app.router.add_get("/", health)
    # secret_token: Telegram'dan kelmagan so'rovlar rad etiladi
    SimpleRequestHandler(dispatcher, bot, secret_token=secret).register(app, path=WEBHOOK_PATH)
    setup_application(app, dispatcher, bot=bot)
    return app


async def run_webhook(dispatcher: Dispatcher, bot: Bot, base_url: str) -> None:
    secret = hashlib.sha256(bot.token.encode()).hexdigest()
    runner = web.AppRunner(create_web_app(dispatcher, bot, secret))
    await runner.setup()
    try:
        port = int(os.environ.get("PORT", "10000"))
        await web.TCPSite(runner, "0.0.0.0", port).start()
        # To'xtaganda webhook o'chirilmaydi: uxlagan servisni Telegram so'rovi uyg'otadi
        await bot.set_webhook(
            base_url.rstrip("/") + WEBHOOK_PATH,
            secret_token=secret,
            allowed_updates=dispatcher.resolve_used_update_types(),
        )
        logger.info("Webhook rejimida ishlayapti, port=%d", port)
        await asyncio.Event().wait()
    finally:
        await runner.cleanup()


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
    dsn = settings.database_url.get_secret_value() if settings.database_url else None
    store = UserStore(dsn, settings.users_db_path)
    await store.open()
    bot = Bot(settings.bot_token.get_secret_value())
    dispatcher = create_dispatcher(settings, gemini, store)

    try:
        await bot.set_my_commands(
            [
                BotCommand(command="start", description="Boshlash"),
                BotCommand(command="pro", description="Murakkab tahlil"),
                BotCommand(command="reset", description="Tarixni tozalash"),
                BotCommand(command="id", description="Mening ID'im"),
            ]
        )
        # Render web service bu o'zgaruvchini o'zi beradi
        base_url = os.environ.get("RENDER_EXTERNAL_URL")
        if base_url:
            await run_webhook(dispatcher, bot, base_url)
        else:
            await bot.delete_webhook()
            await dispatcher.start_polling(
                bot,
                allowed_updates=dispatcher.resolve_used_update_types(),
                tasks_concurrency_limit=100,
            )
    finally:
        await gemini.close()
        await store.close()
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
