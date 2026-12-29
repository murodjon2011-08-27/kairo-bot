import asyncio
import logging
import os
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

import aiohttp
from aiohttp import web
from aiogram import Bot, Dispatcher, F, Router
from aiogram.exceptions import TelegramAPIError, TelegramRetryAfter
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import KeyboardButton, Message, ReplyKeyboardMarkup
from aiogram.utils.chat_action import ChatActionSender


# ==================== SOZLAMALAR ====================
def load_env_file(path: str = ".env") -> None:
    """Lokal ishga tushirish uchun .env faylini o'qiydi."""
    if not os.path.isfile(path):
        return
    with open(path, encoding="utf-8") as file:
        for line in file:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


load_env_file()

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "").strip()
DAILY_LIMIT = int(os.getenv("DAILY_LIMIT") or 20)
DB_FILE = os.getenv("DB_FILE") or "kairo_bot.db"
PORT = int(os.getenv("PORT") or 10000)
# Bir nechta admin vergul bilan yoziladi
ADMIN_IDS = {
    int(item)
    for item in (os.getenv("ADMIN_ID") or "2073047533,6422507739,7710463922").split(",")
    if item.strip()
}
GROQ_MODEL = os.getenv("GROQ_MODEL") or "openai/gpt-oss-120b"
GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"

TASHKENT = timezone(timedelta(hours=5))
SYSTEM_PROMPT = (
    "Sen Kairo AI ismli yordamchisan. Foydalanuvchi qaysi tilda yozsa, "
    "o'sha tilda javob ber (asosan o'zbek tilida). Javoblaring aniq va foydali bo'lsin. "
    "Markdown belgilaridan foydalanma."
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")
logger = logging.getLogger("kairo")


# ==================== MA'LUMOTLAR BAZASI ====================
def today() -> str:
    return datetime.now(TASHKENT).date().isoformat()


def db_execute(query: str, params: tuple = ()) -> int:
    with closing(sqlite3.connect(DB_FILE, timeout=10)) as conn, conn:
        return conn.execute(query, params).rowcount


def db_fetch(query: str, params: tuple = ()) -> list[tuple]:
    with closing(sqlite3.connect(DB_FILE, timeout=10)) as conn:
        return conn.execute(query, params).fetchall()


def init_db() -> None:
    Path(DB_FILE).parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(DB_FILE)) as conn, conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                joined_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS usage (
                user_id INTEGER NOT NULL,
                day TEXT NOT NULL,
                count INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (user_id, day)
            );
            CREATE TABLE IF NOT EXISTS tasks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                text TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS notes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                text TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            """
        )


def save_user(user_id: int) -> None:
    db_execute(
        "INSERT OR IGNORE INTO users (user_id, joined_at) VALUES (?, ?)",
        (user_id, datetime.now(TASHKENT).isoformat()),
    )


def get_usage(user_id: int) -> int:
    rows = db_fetch("SELECT count FROM usage WHERE user_id = ? AND day = ?", (user_id, today()))
    return rows[0][0] if rows else 0


def reserve_request(user_id: int, day: str) -> bool:
    """So'rovni hisobga oladi. Limit tugagan bo'lsa False qaytaradi.

    Tekshirish va oshirish bitta SQL so'rovida bajariladi, shuning uchun
    ketma-ket tez yuborilgan xabarlar limitni chetlab o'ta olmaydi.
    Admin so'rovlari statistikaga kiradi, lekin cheklanmaydi.
    """
    is_admin = user_id in ADMIN_IDS
    if not is_admin and DAILY_LIMIT <= 0:
        return False
    changed = db_execute(
        """
        INSERT INTO usage (user_id, day, count) VALUES (?, ?, 1)
        ON CONFLICT (user_id, day) DO UPDATE SET count = count + 1
        WHERE ? OR usage.count < ?
        """,
        (user_id, day, int(is_admin), DAILY_LIMIT),
    )
    return changed > 0


def refund_request(user_id: int, day: str) -> None:
    db_execute(
        "UPDATE usage SET count = count - 1 WHERE user_id = ? AND day = ? AND count > 0",
        (user_id, day),
    )


# ==================== TUGMALAR ====================
BTN_AI = "💬 AI Chat"
BTN_TASKS = "✅ My Tasks"
BTN_NOTES = "📝 My Notes"
BTN_INFO = "📊 Limit & Info"
BTN_ADMIN = "👑 Admin Panel"
BTN_ADD_TASK = "➕ Add Task"
BTN_DEL_TASK = "🗑 Delete Task"
BTN_ADD_NOTE = "➕ Add Note"
BTN_STATS = "📊 Statistika"
BTN_BROADCAST = "📢 Xabar yuborish (Broadcast)"
BTN_BACK = "⬅️ Orqaga"


def keyboard(*rows: list[str]) -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text=text) for text in row] for row in rows],
        resize_keyboard=True,
    )


def main_kb(user_id: int) -> ReplyKeyboardMarkup:
    rows = [[BTN_AI, BTN_TASKS], [BTN_NOTES, BTN_INFO]]
    if user_id in ADMIN_IDS:
        rows.append([BTN_ADMIN])
    return keyboard(*rows)


BACK_KB = keyboard([BTN_BACK])
TASKS_KB = keyboard([BTN_ADD_TASK, BTN_DEL_TASK], [BTN_BACK])
NOTES_KB = keyboard([BTN_ADD_NOTE], [BTN_BACK])
ADMIN_KB = keyboard([BTN_STATS], [BTN_BROADCAST], [BTN_BACK])


class Form(StatesGroup):
    ai_chat = State()
    add_task = State()
    delete_task = State()
    add_note = State()
    broadcast = State()


router = Router()
router.message.filter(F.chat.type == "private")


async def send_long(message: Message, text: str, **kwargs) -> None:
    """Telegram limiti (4096 belgi) uchun uzun matnni bo'lib yuboradi."""
    # Emojilar Telegramda 2 birlik hisoblanadi, shuning uchun bo'lak 2000 belgi
    for start in range(0, len(text), 2000):
        await message.answer(text[start:start + 2000], **kwargs)


# ==================== UMUMIY HANDLERLAR ====================
@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext) -> None:
    await state.clear()
    save_user(message.from_user.id)
    await message.answer(
        f"🤖 WELCOME TO KAIRO AI\n\nAssalomu alaykum, {message.from_user.first_name}!\n"
        "Quyidagi bo'limlardan birini tanlang:",
        reply_markup=main_kb(message.from_user.id),
    )


@router.message(Command("cancel"))
@router.message(F.text == BTN_BACK)
async def go_back(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer("🏠 Bosh menyu", reply_markup=main_kb(message.from_user.id))


@router.message(F.text == BTN_AI)
async def open_ai(message: Message, state: FSMContext) -> None:
    await state.set_state(Form.ai_chat)
    await message.answer("💬 Savolingizni yozing. Chiqish uchun «Orqaga» tugmasini bosing.",
                         reply_markup=BACK_KB)


@router.message(F.text == BTN_INFO)
async def show_info(message: Message, state: FSMContext) -> None:
    await state.clear()
    user_id = message.from_user.id
    if user_id in ADMIN_IDS:
        limit_text = "Qolgan so'rovlar: Cheksiz ♾"
    else:
        left = max(DAILY_LIMIT - get_usage(user_id), 0)
        limit_text = f"Qolgan so'rovlar: {left} / {DAILY_LIMIT}"
    await message.answer(
        f"📊 Limit & Info\n\n🆔 ID: {user_id}\n{limit_text}\n🧠 Model: {GROQ_MODEL}\n"
        "🕛 Limit har kuni 00:00 da (Toshkent vaqti) yangilanadi.",
        reply_markup=main_kb(user_id),
    )


# ==================== VAZIFALAR ====================
def get_tasks(user_id: int) -> list[tuple]:
    return db_fetch("SELECT id, text FROM tasks WHERE user_id = ? ORDER BY id", (user_id,))


def format_tasks(tasks: list[tuple]) -> str:
    if not tasks:
        return "📭 Hozircha vazifalar yo'q."
    return "✅ Vazifalaringiz:\n\n" + "\n".join(f"{n}. {text}" for n, (_, text) in enumerate(tasks, 1))


@router.message(F.text == BTN_TASKS)
async def show_tasks(message: Message, state: FSMContext) -> None:
    await state.clear()
    await send_long(message, format_tasks(get_tasks(message.from_user.id)), reply_markup=TASKS_KB)


@router.message(F.text == BTN_ADD_TASK)
async def ask_task(message: Message, state: FSMContext) -> None:
    await state.set_state(Form.add_task)
    await message.answer("✍️ Yangi vazifani yozing (500 belgigacha):", reply_markup=BACK_KB)


@router.message(F.text == BTN_DEL_TASK)
async def ask_delete(message: Message, state: FSMContext) -> None:
    tasks = get_tasks(message.from_user.id)
    if not tasks:
        await state.clear()
        await message.answer("📭 O'chirish uchun vazifa yo'q.", reply_markup=TASKS_KB)
        return
    await state.set_state(Form.delete_task)
    # Ko'rsatilgan tartib raqamlari bazadagi ID larga bog'lab qo'yiladi
    await state.update_data(task_ids=[task_id for task_id, _ in tasks])
    await send_long(message, format_tasks(tasks) + "\n\n🗑 O'chiriladigan vazifa raqamini yozing:",
                    reply_markup=BACK_KB)


# ==================== QAYDLAR ====================
@router.message(F.text == BTN_NOTES)
async def show_notes(message: Message, state: FSMContext) -> None:
    await state.clear()
    notes = db_fetch(
        "SELECT text, created_at FROM notes WHERE user_id = ? ORDER BY id DESC LIMIT 10",
        (message.from_user.id,),
    )
    if notes:
        text = "📝 Oxirgi qaydlaringiz:\n\n" + "\n\n".join(
            f"{n}. [{created}]\n{note}" for n, (note, created) in enumerate(notes, 1)
        )
    else:
        text = "📭 Hozircha qaydlar yo'q."
    await send_long(message, text, reply_markup=NOTES_KB)


@router.message(F.text == BTN_ADD_NOTE)
async def ask_note(message: Message, state: FSMContext) -> None:
    await state.set_state(Form.add_note)
    await message.answer("✍️ Qayd matnini yozing (1500 belgigacha):", reply_markup=BACK_KB)


# ==================== ADMIN PANEL ====================
@router.message(F.text == BTN_ADMIN, F.from_user.id.in_(ADMIN_IDS))
async def admin_panel(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer("👑 Admin Panel", reply_markup=ADMIN_KB)


@router.message(F.text == BTN_STATS, F.from_user.id.in_(ADMIN_IDS))
async def admin_stats(message: Message, state: FSMContext) -> None:
    await state.clear()
    users = db_fetch("SELECT COUNT(*) FROM users")[0][0]
    requests = db_fetch("SELECT COALESCE(SUM(count), 0) FROM usage WHERE day = ?", (today(),))[0][0]
    await message.answer(
        f"📊 Statistika\n\n👥 Jami foydalanuvchilar: {users}\n🤖 Bugungi AI so'rovlar: {requests}",
        reply_markup=ADMIN_KB,
    )


@router.message(F.text == BTN_BROADCAST, F.from_user.id.in_(ADMIN_IDS))
async def ask_broadcast(message: Message, state: FSMContext) -> None:
    await state.set_state(Form.broadcast)
    await message.answer("📢 Barcha foydalanuvchilarga yuboriladigan matnni yozing:",
                         reply_markup=BACK_KB)


@router.message(Form.broadcast, F.text, F.from_user.id.in_(ADMIN_IDS))
async def do_broadcast(message: Message, state: FSMContext, bot: Bot) -> None:
    await state.clear()
    user_ids = [row[0] for row in db_fetch("SELECT user_id FROM users")]
    await message.answer(f"⏳ {len(user_ids)} ta foydalanuvchiga yuborilmoqda...")
    sent = failed = 0
    for user_id in user_ids:
        for _ in range(3):
            try:
                await bot.send_message(user_id, message.text, entities=message.entities)
                sent += 1
                break
            except TelegramRetryAfter as error:
                await asyncio.sleep(error.retry_after)
            except TelegramAPIError as error:
                logger.warning("Broadcast %s ga yetmadi: %s", user_id, error)
                failed += 1
                break
        else:
            failed += 1
        await asyncio.sleep(0.05)  # Telegram flood limitidan saqlanish
    await message.answer(
        f"📢 Hisobot\n\n✅ Yetib bordi: {sent}\n❌ Yetib bormadi: {failed}\n👥 Jami: {len(user_ids)}",
        reply_markup=ADMIN_KB,
    )


# ==================== HOLATLAR (FSM) ====================
@router.message(Form.add_task, F.text)
async def save_task(message: Message, state: FSMContext) -> None:
    text = message.text.strip()
    if not text or len(text) > 500:
        await message.answer("⚠️ Vazifa 1–500 belgi bo'lishi kerak. Qayta yozing:")
        return
    db_execute("INSERT INTO tasks (user_id, text) VALUES (?, ?)", (message.from_user.id, text))
    await state.clear()
    await message.answer("✅ Vazifa saqlandi.", reply_markup=TASKS_KB)


@router.message(Form.delete_task, F.text)
async def delete_task(message: Message, state: FSMContext) -> None:
    task_ids = (await state.get_data()).get("task_ids", [])
    try:
        number = int(message.text.strip())
    except ValueError:
        number = 0
    if not 1 <= number <= len(task_ids):
        await message.answer(f"⚠️ 1 dan {len(task_ids)} gacha raqam yozing:")
        return
    db_execute("DELETE FROM tasks WHERE id = ? AND user_id = ?",
               (task_ids[number - 1], message.from_user.id))
    await state.clear()
    await message.answer("🗑 Vazifa o'chirildi.")
    await send_long(message, format_tasks(get_tasks(message.from_user.id)), reply_markup=TASKS_KB)


@router.message(Form.add_note, F.text)
async def save_note(message: Message, state: FSMContext) -> None:
    text = message.text.strip()
    if not text or len(text) > 1500:
        await message.answer("⚠️ Qayd 1–1500 belgi bo'lishi kerak. Qayta yozing:")
        return
    db_execute(
        "INSERT INTO notes (user_id, text, created_at) VALUES (?, ?, ?)",
        (message.from_user.id, text, datetime.now(TASHKENT).strftime("%d.%m.%Y %H:%M")),
    )
    await state.clear()
    await message.answer("📝 Qayd saqlandi.", reply_markup=NOTES_KB)


# ==================== AI CHAT ====================
async def ask_groq(session: aiohttp.ClientSession, prompt: str) -> str:
    payload = {
        "model": GROQ_MODEL,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": prompt},
        ],
        "temperature": 0.7,
        "max_completion_tokens": 2048,
    }
    if GROQ_MODEL.startswith("openai/gpt-oss"):
        payload["reasoning_effort"] = "low"
        payload["include_reasoning"] = False

    async with session.post(
        GROQ_URL, json=payload, headers={"Authorization": f"Bearer {GROQ_API_KEY}"}
    ) as response:
        if response.status != 200:
            body = await response.text()
            raise RuntimeError(f"Groq {response.status}: {body[:500]}")
        data = await response.json()

    answer = (data["choices"][0]["message"].get("content") or "").strip()
    if not answer:
        raise RuntimeError("Groq bo'sh javob qaytardi")
    return answer


@router.message(Form.ai_chat, F.text)
async def ai_chat(message: Message, bot: Bot, http: aiohttp.ClientSession) -> None:
    user_id = message.from_user.id
    day = today()
    if not reserve_request(user_id, day):
        await message.answer("⛔️ Bugungi limit tugadi. Ertaga qayta urinib ko'ring.")
        return
    try:
        async with ChatActionSender.typing(bot=bot, chat_id=message.chat.id):
            answer = await ask_groq(http, message.text)
    except Exception:
        # Javob olinmadi, so'rov limitdan qaytariladi
        refund_request(user_id, day)
        logger.exception("Groq so'rovida xato")
        await message.answer("⚠️ AI xizmatida xatolik yuz berdi. Birozdan so'ng qayta urinib ko'ring.")
        return
    await send_long(message, answer)


@router.message()
async def fallback(message: Message, state: FSMContext) -> None:
    if await state.get_state():
        await message.answer("⚠️ Iltimos, matn yuboring.")
        return
    await message.answer("👇 Menyudan bo'lim tanlang.", reply_markup=main_kb(message.from_user.id))


# ==================== WEB SERVER VA ISHGA TUSHIRISH ====================
async def health(_: web.Request) -> web.Response:
    return web.Response(text="Kairo AI bot ishlayapti")


async def start_web_server() -> web.AppRunner:
    app = web.Application()
    app.router.add_get("/", health)
    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    await web.TCPSite(runner, host="0.0.0.0", port=PORT).start()
    logger.info("Health-check server: 0.0.0.0:%s", PORT)
    return runner


async def remember_user(handler, message: Message, data: dict):
    """Har bir yozgan foydalanuvchi bazaga qo'shiladi (baza tozalansa ham)."""
    if message.from_user and message.chat.type == "private":
        save_user(message.from_user.id)
    return await handler(message, data)


async def main() -> None:
    if not BOT_TOKEN or not GROQ_API_KEY:
        raise SystemExit("BOT_TOKEN va GROQ_API_KEY muhit o'zgaruvchilarini kiriting!")

    init_db()
    runner = await start_web_server()  # Render portni darhol ko'rishi uchun birinchi

    bot = Bot(token=BOT_TOKEN)
    dp = Dispatcher()
    dp.message.outer_middleware(remember_user)
    dp.include_router(router)

    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=60)) as http:
            await bot.delete_webhook(drop_pending_updates=False)
            await dp.start_polling(bot, http=http)
    finally:
        await bot.session.close()
        await runner.cleanup()


if __name__ == "__main__":
    asyncio.run(main())