"""Telegram handlerlari."""

import logging
import time
from collections import Counter
from collections.abc import Iterator
from datetime import date
from io import BytesIO

from aiogram import Bot, F, Router
from aiogram.enums import ChatType
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.types import (
    BufferedInputFile,
    KeyboardButton,
    Message,
    ReplyKeyboardMarkup,
)
from aiogram.utils.chat_action import ChatActionSender

from admin import BTN_ADMIN
from config import Settings
from gemini_service import Emotion, GeminiService, GeminiServiceError

logger = logging.getLogger(__name__)

# Stiker file_id'larini shu yerga qo'ying ("FILE_ID" bilan boshlanganlar e'tiborsiz qoladi)
STICKERS_MAP: dict[str, str] = {
    "happy": "FILE_ID_HAPPY",
    "thinking": "FILE_ID_THINKING",
    "sad": "FILE_ID_SAD",
    "wow": "FILE_ID_WOW",
}
STICKER_COOLDOWN = 60.0  # bitta chatga stikerlar orasidagi eng kam vaqt (soniya)

MAX_IMAGE_BYTES = 10 * 1024 * 1024
SUPPORTED_IMAGE_MIMES = {"image/jpeg", "image/png", "image/webp", "image/heic", "image/heif"}
TELEGRAM_LIMIT = 4096

# Panel tugmalari
BTN_CHAT = "💬 AI Chat"
BTN_INFO = "📊 Limit & Info"
BTN_RESET = "🧹 Tarixni tozalash"
BTN_HELP = "ℹ️ Yordam"
BTN_BACK = "⬅️ Orqaga"


def main_menu(is_admin: bool) -> ReplyKeyboardMarkup:
    rows = [
        [KeyboardButton(text=BTN_CHAT), KeyboardButton(text=BTN_INFO)],
        [KeyboardButton(text=BTN_RESET), KeyboardButton(text=BTN_HELP)],
    ]
    if is_admin:
        rows.append([KeyboardButton(text=BTN_ADMIN)])
    return ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True)


BACK_MENU = ReplyKeyboardMarkup(
    keyboard=[[KeyboardButton(text=BTN_BACK)]], resize_keyboard=True
)


class UsageLimiter:
    """Foydalanuvchining kunlik limiti (xotirada, har kuni nolga tushadi)."""

    def __init__(self) -> None:
        self._day = date.today()
        self._used: Counter[tuple[str, int]] = Counter()

    def left(self, kind: str, user_id: int, limit: int) -> int:
        used = self._used[kind, user_id] if date.today() == self._day else 0
        return max(limit - used, 0)

    def take(self, kind: str, user_id: int, limit: int) -> bool:
        if date.today() != self._day:
            self._day = date.today()
            self._used.clear()
        if self._used[kind, user_id] >= limit:
            return False
        self._used[kind, user_id] += 1
        return True


def split_text(text: str, limit: int = TELEGRAM_LIMIT) -> Iterator[str]:
    """Telegram uzunlikni UTF-16 birliklarida sanaydi (emoji = 2 birlik)."""
    while text:
        size = cut = 0
        for char in text:
            size += 2 if ord(char) > 0xFFFF else 1
            if size > limit:
                break
            cut += 1
        if cut < len(text):
            # Iloji bo'lsa qator yoki so'z chegarasidan bo'lamiz
            newline = text.rfind("\n", 0, cut)
            space = text.rfind(" ", 0, cut)
            best = newline if newline > cut // 2 else space
            if best > cut // 2:
                cut = best + 1
        chunk, text = text[:cut].strip(), text[cut:]
        if chunk:
            yield chunk


def create_router(settings: Settings, gemini: GeminiService) -> Router:
    """Har chaqiruvda yangi router: holat global o'zgaruvchilarda saqlanmaydi."""
    router = Router(name="main")
    # Guruhlarda ishlamaydi: tasodifiy xabarlar uchun pul sarflanmasin
    router.message.filter(F.chat.type == ChatType.PRIVATE, F.from_user)

    limiter = UsageLimiter()
    busy: set[int] = set()
    last_sticker: dict[int, float] = {}

    def allowed(user_id: int) -> bool:
        ids = settings.allowed_user_ids
        return not ids or user_id in ids or user_id in settings.admin_ids

    def history_key(message: Message) -> str:
        return f"{message.chat.id}:{message.from_user.id}"

    async def send_sticker(message: Message, emotion: Emotion) -> None:
        file_id = STICKERS_MAP.get(emotion)
        if not file_id or file_id.startswith("FILE_ID"):
            return
        now = time.monotonic()
        previous = last_sticker.get(message.chat.id)
        if previous is not None and now - previous < STICKER_COOLDOWN:
            return
        try:
            await message.answer_sticker(file_id)
            last_sticker[message.chat.id] = now
        except TelegramAPIError as exc:
            logger.warning("Stiker yuborilmadi (%s): %s", emotion, exc)

    async def send_image(message: Message, bot: Bot, prompt: str) -> None:
        if not limiter.take("image", message.from_user.id, settings.daily_image_limit):
            await message.answer("🖼 Bugungi rasm limiti tugadi. Ertaga urinib ko'ring.")
            return
        try:
            async with ChatActionSender.upload_photo(chat_id=message.chat.id, bot=bot):
                image = await gemini.generate_image(prompt)
                extension = image.mime_type.split("/")[-1]
                file = BufferedInputFile(image.data, filename=f"image.{extension}")
                # Telegram 10 MB dan katta rasmni "photo" sifatida qabul qilmaydi
                if len(image.data) <= MAX_IMAGE_BYTES:
                    await message.answer_photo(file)
                else:
                    await message.answer_document(file)
        except GeminiServiceError as exc:
            await message.answer(exc.user_message)
        except TelegramAPIError:
            logger.exception("Rasmni Telegram'ga yuborib bo'lmadi")
            await message.answer("🖼 Rasm yaratildi, lekin yuborib bo'lmadi.")

    async def process(
        message: Message,
        bot: Bot,
        text: str,
        *,
        photo_id: str | None = None,
        mime_type: str = "image/jpeg",
        use_pro: bool = False,
    ) -> None:
        user_id = message.from_user.id
        if not allowed(user_id):
            await message.answer("⛔ Bu botdan foydalanishga ruxsatingiz yo'q.")
            return
        if user_id in busy:
            # Albomdagi har bir rasmga alohida ogohlantirish yubormaymiz
            if not message.media_group_id:
                await message.answer("⏳ Oldingi so'rovingiz ustida ishlayapman, biroz kuting.")
            return
        # "await" dan oldin band qilinadi, aks holda ikki xabar birga o'tib ketadi
        busy.add(user_id)
        try:
            if use_pro and not limiter.take("pro", user_id, settings.daily_pro_limit):
                await message.answer("Bugungi /pro limiti tugadi. Oddiy xabar yozing.")
                return
            async with ChatActionSender.typing(chat_id=message.chat.id, bot=bot):
                image = None
                if photo_id:
                    buffer = BytesIO()
                    await bot.download(photo_id, destination=buffer)
                    image = (buffer.getvalue(), mime_type)
                decision = await gemini.ask(
                    history_key(message), text, image, use_pro=use_pro
                )
            # parse_mode yo'q: model matnidagi belgilar xato yoki soxta link hosil qilmaydi
            for chunk in split_text(decision.text_reply):
                await message.answer(chunk, parse_mode=None)
            if decision.need_image and decision.image_prompt:
                await send_image(message, bot, decision.image_prompt)
            await send_sticker(message, decision.emotion_sticker)
        except GeminiServiceError as exc:
            await message.answer(exc.user_message)
        finally:
            busy.discard(user_id)

    @router.message(CommandStart())
    async def start(message: Message) -> None:
        await message.answer(
            "🤖 WELCOME TO KAIRO AI\n\n"
            f"Assalomu alaykum, {message.from_user.first_name}!\n"
            "Quyidagi paneldan kerakli bo'limni tanlang.",
            parse_mode=None,
            reply_markup=main_menu(message.from_user.id in settings.admin_ids),
        )

    @router.message(F.text == BTN_CHAT)
    async def chat_button(message: Message) -> None:
        await message.answer(
            "💬 Savolingizni yozing. Chiqish uchun «Orqaga» tugmasini bosing.",
            reply_markup=BACK_MENU,
        )

    @router.message(F.text == BTN_BACK)
    async def back_button(message: Message) -> None:
        await message.answer("🏠 Bosh menyu", reply_markup=main_menu(message.from_user.id in settings.admin_ids))

    @router.message(F.text == BTN_INFO)
    async def info_button(message: Message) -> None:
        user_id = message.from_user.id
        images = limiter.left("image", user_id, settings.daily_image_limit)
        pro_left = limiter.left("pro", user_id, settings.daily_pro_limit)
        await message.answer(
            "📊 Limit & Info\n\n"
            f"🆔 ID: {user_id}\n"
            f"🖼 Bugun qolgan rasmlar: {images}\n"
            f"🧠 Bugun qolgan /pro: {pro_left}\n"
            f"🤖 Model: {settings.gemini_model}",
            parse_mode=None,
            reply_markup=main_menu(message.from_user.id in settings.admin_ids),
        )

    @router.message(Command("help"))
    @router.message(F.text == BTN_HELP)
    async def help_button(message: Message) -> None:
        await message.answer(
            "Savol yozing yoki rasm yuboring.\n\n"
            "/pro savol - murakkab tahlil\n"
            "/reset - suhbat tarixini tozalash\n"
            "/id - Telegram ID'ingiz",
            parse_mode=None,
            reply_markup=main_menu(message.from_user.id in settings.admin_ids),
        )

    @router.message(Command("id"))
    async def my_id(message: Message) -> None:
        await message.answer(f"Sizning ID: {message.from_user.id}")

    @router.message(Command("reset"))
    @router.message(F.text == BTN_RESET)
    async def reset(message: Message) -> None:
        if message.from_user.id in busy:
            await message.answer("Javob tayyor bo'lgach /reset ni qayta yuboring.")
            return
        await gemini.clear_history(history_key(message))
        await message.answer("🧹 Suhbat tarixi tozalandi.")

    @router.message(Command("pro"))
    async def pro(message: Message, command: CommandObject, bot: Bot) -> None:
        if not command.args:
            await message.answer("Masalan: /pro Ikki arxitekturani taqqoslab ber")
            return
        await process(message, bot, command.args, use_pro=True)

    @router.message(F.sticker)
    async def sticker_helper(message: Message) -> None:
        if message.from_user.id in settings.admin_ids:
            await message.answer(
                f"file_id:\n<code>{message.sticker.file_id}</code>", parse_mode="HTML"
            )
        else:
            await message.answer("😊 Savolingizni matn yoki rasm ko'rinishida yuboring.")

    @router.message(F.photo)
    async def photo(message: Message, bot: Bot) -> None:
        await process(
            message,
            bot,
            message.caption or "Bu rasmni tahlil qilib ber.",
            photo_id=message.photo[-1].file_id,
        )

    @router.message(F.document.mime_type.in_(SUPPORTED_IMAGE_MIMES))
    async def image_document(message: Message, bot: Bot) -> None:
        document = message.document
        if not document.file_size or document.file_size > MAX_IMAGE_BYTES:
            await message.answer("Rasm hajmi 10 MB dan oshmasin.")
            return
        await process(
            message,
            bot,
            message.caption or "Bu rasmni tahlil qilib ber.",
            photo_id=document.file_id,
            mime_type=document.mime_type,
        )

    @router.message(F.text.startswith("/"))
    async def unknown_command(message: Message) -> None:
        await message.answer("Noma'lum buyruq. /help ni bosing.")

    @router.message(F.text)
    async def text_message(message: Message, bot: Bot) -> None:
        await process(message, bot, message.text)

    @router.message()
    async def unsupported(message: Message) -> None:
        await message.answer("Hozircha faqat matn va rasm bilan ishlayman.")

    return router
