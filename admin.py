"""Admin panel: foydalanuvchilar ro'yxati, hammaga xabar va e'lon rejimi."""

import asyncio
import logging
from datetime import timedelta, timezone

from aiogram import Bot, F, Router
from aiogram.enums import ChatType
from aiogram.exceptions import TelegramAPIError, TelegramForbiddenError, TelegramRetryAfter
from aiogram.filters import Command
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    Message,
    ReplyKeyboardMarkup,
)

from config import Settings
from users import UserStore

logger = logging.getLogger(__name__)

TASHKENT = timezone(timedelta(hours=5))
PAGE_SIZE = 15

BTN_ADMIN = "🛠 Admin panel"
BTN_USERS = "👥 Foydalanuvchilar"
BTN_ONE = "📢 Hammaga xabar"
BTN_LIVE = "📣 E'lon rejimi"
BTN_EXIT = "🚪 Chiqish"
BTN_BACK = "⬅️ Orqaga"

ADMIN_MENU = ReplyKeyboardMarkup(
    keyboard=[
        [KeyboardButton(text=BTN_USERS), KeyboardButton(text=BTN_ONE)],
        [KeyboardButton(text=BTN_LIVE), KeyboardButton(text=BTN_BACK)],
    ],
    resize_keyboard=True,
)
EXIT_MENU = ReplyKeyboardMarkup(
    keyboard=[[KeyboardButton(text=BTN_EXIT)]], resize_keyboard=True
)


def create_admin_router(settings: Settings, store: UserStore) -> Router:
    router = Router(name="admin")
    is_admin = F.from_user.id.in_(settings.admin_ids)
    router.message.filter(F.chat.type == ChatType.PRIVATE, is_admin)
    router.callback_query.filter(is_admin)

    modes: dict[int, str] = {}  # admin_id -> "one" yoki "live"
    drafts: dict[int, int] = {}  # admin_id -> tasdiqlanishi kutilayotgan message_id
    sending = asyncio.Lock()  # e'lonlar navbat bilan, tartibi buzilmasdan ketadi

    def reset(admin_id: int) -> None:
        modes.pop(admin_id, None)
        drafts.pop(admin_id, None)

    async def broadcast(bot: Bot, from_chat: int, message_id: int) -> str:
        sent = failed = 0
        async with sending:
            for user_id in await store.active_ids():
                if user_id == from_chat:
                    continue
                for attempt in range(2):
                    try:
                        await bot.copy_message(user_id, from_chat, message_id)
                        sent += 1
                    except TelegramRetryAfter as exc:
                        await asyncio.sleep(exc.retry_after)
                        if attempt == 0:
                            continue
                        failed += 1
                    except TelegramForbiddenError:
                        await store.deactivate(user_id)  # botni bloklagan
                        failed += 1
                    except TelegramAPIError as exc:
                        logger.warning("Xabar yetmadi user=%s: %s", user_id, exc)
                        failed += 1
                    break
                await asyncio.sleep(0.05)  # Telegram limiti: soniyasiga ~30 xabar
        return f"✅ Yuborildi: {sent}\n❌ Yetib bormadi: {failed}"

    async def users_page(page: int) -> tuple[str, InlineKeyboardMarkup | None]:
        total = await store.count()
        pages = max((total + PAGE_SIZE - 1) // PAGE_SIZE, 1)
        page = min(max(page, 0), pages - 1)
        lines = [f"👥 Jami: {total} (sahifa {page + 1}/{pages})\n"]
        for number, user in enumerate(
            await store.page(page * PAGE_SIZE, PAGE_SIZE), page * PAGE_SIZE + 1
        ):
            username = f"@{user.username}" if user.username else "username yo'q"
            joined = user.joined_at.astimezone(TASHKENT).strftime("%d.%m.%Y %H:%M")
            lines.append(f"{number}. {user.name[:60]} ({username})\n   ID: {user.id} | {joined}")
        buttons = []
        if page > 0:
            buttons.append(InlineKeyboardButton(text="◀️", callback_data=f"users:{page - 1}"))
        if page < pages - 1:
            buttons.append(InlineKeyboardButton(text="▶️", callback_data=f"users:{page + 1}"))
        markup = InlineKeyboardMarkup(inline_keyboard=[buttons]) if buttons else None
        return "\n".join(lines), markup

    @router.message(F.text == BTN_ADMIN)
    @router.message(Command("admin"))
    async def panel(message: Message) -> None:
        reset(message.from_user.id)
        note = "" if store.persistent else (
            "\n\n⚠️ DATABASE_URL yo'q: server qayta ishga tushsa ro'yxat o'chishi mumkin."
        )
        await message.answer(f"🛠 Admin panel{note}", reply_markup=ADMIN_MENU)

    @router.message(F.text == BTN_EXIT)
    async def leave(message: Message) -> None:
        reset(message.from_user.id)
        await message.answer("Rejim o'chirildi.", reply_markup=ADMIN_MENU)

    @router.message(F.text == BTN_USERS)
    async def show_users(message: Message) -> None:
        reset(message.from_user.id)
        text, markup = await users_page(0)
        await message.answer(text, reply_markup=markup, parse_mode=None)

    @router.callback_query(F.data.startswith("users:"))
    async def turn_page(callback: CallbackQuery, bot: Bot) -> None:
        text, markup = await users_page(int(callback.data.split(":")[1]))
        await bot.edit_message_text(
            text,
            chat_id=callback.from_user.id,
            message_id=callback.message.message_id,
            reply_markup=markup,
        )
        await callback.answer()

    @router.message(F.text == BTN_ONE)
    async def start_one(message: Message) -> None:
        reset(message.from_user.id)
        modes[message.from_user.id] = "one"
        await message.answer(
            "Hammaga yuboriladigan xabarni yozing (matn, rasm, video...).",
            reply_markup=EXIT_MENU,
        )

    @router.message(F.text == BTN_LIVE)
    async def start_live(message: Message) -> None:
        reset(message.from_user.id)
        modes[message.from_user.id] = "live"
        await message.answer(
            "📣 E'lon rejimi yoqildi. Bundan keyin yozgan HAR BIR xabaringiz "
            "darhol hammaga boradi.\nTo'xtatish: «Chiqish».",
            reply_markup=EXIT_MENU,
        )

    # Buyruqlar va «Orqaga» hech qachon e'lon qilib yuborilmaydi: rejimni o'chiradi
    @router.message(
        lambda m: m.from_user.id in modes
        and not (m.text and (m.text.startswith("/") or m.text == BTN_BACK))
    )
    async def capture(message: Message, bot: Bot) -> None:
        admin_id = message.from_user.id
        if modes[admin_id] == "live":
            await message.reply(await broadcast(bot, message.chat.id, message.message_id))
            return
        drafts[admin_id] = message.message_id
        count = len([i for i in await store.active_ids() if i != admin_id])
        await message.reply(
            f"Shu xabar {count} kishiga yuborilsinmi?",
            reply_markup=InlineKeyboardMarkup(
                inline_keyboard=[[
                    InlineKeyboardButton(text="✅ Ha", callback_data=f"send:{message.message_id}"),
                    InlineKeyboardButton(text="❌ Yo'q", callback_data="send:no"),
                ]]
            ),
        )

    @router.callback_query(F.data.startswith("send:"))
    async def confirm(callback: CallbackQuery, bot: Bot) -> None:
        admin_id = callback.from_user.id
        choice = callback.data.split(":")[1]
        draft = drafts.get(admin_id)
        # Eski tugma yoki ikki marta bosish qayta yubormaydi
        if choice != "no" and choice != str(draft):
            await callback.answer("Bu so'rov eskirgan.", show_alert=True)
            return
        reset(admin_id)
        await callback.answer()
        if choice == "no":
            await bot.send_message(admin_id, "Bekor qilindi.", reply_markup=ADMIN_MENU)
            return
        await bot.send_message(admin_id, "⏳ Yuborilyapti...")
        report = await broadcast(bot, admin_id, draft)
        await bot.send_message(admin_id, report, reply_markup=ADMIN_MENU)

    @router.message.outer_middleware()
    async def leave_on_command(handler, message: Message, data: dict):
        text = message.text or ""
        if message.from_user and (text.startswith("/") or text == BTN_BACK):
            reset(message.from_user.id)
        return await handler(message, data)

    return router
