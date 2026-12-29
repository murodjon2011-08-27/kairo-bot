import os
import sqlite3
import asyncio
from datetime import date
import aiohttp
from aiohttp import web
from dotenv import load_dotenv

from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart
from aiogram.types import Message, ReplyKeyboardMarkup, KeyboardButton
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN")
GROQ_API_KEY = os.getenv("GROQ_API_KEY")
DAILY_LIMIT = int(os.getenv("DAILY_LIMIT", 20))
DB_FILE = os.getenv("DB_FILE", "kairo_bot.db")


def init_db():
    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS usage (
            user_id INTEGER,
            day TEXT,
            count INTEGER,
            PRIMARY KEY (user_id, day)
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS tasks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            text TEXT
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS notes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            text TEXT
        )
    """)
    conn.commit()
    conn.close()


def check_and_increment_limit(user_id: int) -> tuple[bool, int]:
    today = str(date.today())
    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()
    cur.execute("SELECT count FROM usage WHERE user_id = ? AND day = ?", (user_id, today))
    row = cur.fetchone()
    current = row[0] if row else 0
    if current >= DAILY_LIMIT:
        conn.close()
        return False, 0
    new_count = current + 1
    cur.execute(
        "INSERT OR REPLACE INTO usage (user_id, day, count) VALUES (?, ?, ?)",
        (user_id, today, new_count)
    )
    conn.commit()
    conn.close()
    return True, DAILY_LIMIT - new_count


async def ask_groq(prompt: str) -> str:
    if not GROQ_API_KEY:
        return "⚠️ GROQ_API_KEY sozlanmagan."
    api_host = "https://groq.com"
    api_path = "/openai/v1/chat/completions"
    url = f"https://{api_host}{api_path}"

    headers = {
        "Authorization": f"Bearer {GROQ_API_KEY}",
        "Content-Type": "application/json"
    }
    payload = {
        "model": "llama-3.3-70b-versatile",
        "messages": [
            {"role": "system", "content": "You are KAIRO AI, an intelligent and helpful personal assistant."},
            {"role": "user", "content": prompt}
        ],
        "temperature": 0.7
    }
    async with aiohttp.ClientSession() as session:
        async with session.post(url, headers=headers, json=payload, timeout=30) as resp:
            if resp.status != 200:
                err = await resp.text()
                return f"⚠️ AI xatoligi ({resp.status}): {err[:150]}"
            data = await resp.json()
            return data["choices"][0]["message"]["content"]


main_kb = ReplyKeyboardMarkup(
    keyboard=[
        [KeyboardButton(text="💬 AI Chat"), KeyboardButton(text="✅ My Tasks")],
        [KeyboardButton(text="📝 My Notes"), KeyboardButton(text="📊 Limit & Info")]
    ],
    resize_keyboard=True
)


class BotStates(StatesGroup):
    adding_task = State()
    deleting_task = State()
    adding_note = State()


dp = Dispatcher(storage=MemoryStorage())


@dp.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext):
    await state.clear()
    await message.answer(
        "👋 **WELCOME TO KAIRO AI**\n\n"
        "Men sizning shaxsiy AI yordamchingizman. Menga istalgan savolingizni yozishingiz yoki menyudan bo‘lim tanlashingiz mumkin:",
        reply_markup=main_kb,
        parse_mode="Markdown"
    )


@dp.message(F.text == "💬 AI Chat")
async def menu_chat(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("💬 **AI CHAT**\nSavolingizni yozing, men javob beraman:", parse_mode="Markdown")


@dp.message(F.text == "📊 Limit & Info")
async def menu_info(message: Message, state: FSMContext):
    await state.clear()
    today = str(date.today())
    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()
    cur.execute("SELECT count FROM usage WHERE user_id = ? AND day = ?", (message.from_user.id, today))
    row = cur.fetchone()
    conn.close()
    used = row[0] if row else 0
    left = max(0, DAILY_LIMIT - used)
    await message.answer(
        f"ℹ️ **KAIRO AI | Version 1.0**\n\n"
        f"📅 Bugungi limit: **{left} / {DAILY_LIMIT}** ta so‘rov qoldi.",
        parse_mode="Markdown"
    )


@dp.message(F.text == "✅ My Tasks")
async def menu_tasks(message: Message, state: FSMContext):
    await state.clear()
    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()
    cur.execute("SELECT id, text FROM tasks WHERE user_id = ?", (message.from_user.id,))
    rows = cur.fetchall()
    conn.close()

    kb = ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="➕ Add Task"), KeyboardButton(text="🗑 Delete Task")],
            [KeyboardButton(text="🔙 Back")]
        ],
        resize_keyboard=True
    )
    if not rows:
        text = "✅ **MY TASKS**\n\nHozircha vazifalar yo‘q."
    else:
        lines = [f"{idx}. {r[1]}" for idx, r in enumerate(rows, 1)]
        text = "✅ **MY TASKS**\n\n" + "\n".join(lines)
    await message.answer(text, reply_markup=kb, parse_mode="Markdown")


@dp.message(F.text == "➕ Add Task")
async def add_task_prompt(message: Message, state: FSMContext):
    await state.set_state(BotStates.adding_task)
    await message.answer("✍️ Yangi vazifa matnini yozing:")


@dp.message(BotStates.adding_task)
async def save_task(message: Message, state: FSMContext):
    if message.text == "🔙 Back":
        await state.clear()
        return await cmd_start(message, state)
    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()
    cur.execute("INSERT INTO tasks (user_id, text) VALUES (?, ?)", (message.from_user.id, message.text.strip()))
    conn.commit()
    conn.close()
    await state.clear()
    await message.answer("✅ Vazifa qo‘shildi!", reply_markup=main_kb)


@dp.message(F.text == "🗑 Delete Task")
async def delete_task_prompt(message: Message, state: FSMContext):
    await state.set_state(BotStates.deleting_task)
    await message.answer("🔢 O‘chirmoqchi bo‘lgan vazifa raqamini yozing (masalan: `1`):", parse_mode="Markdown")


@dp.message(BotStates.deleting_task)
async def perform_delete_task(message: Message, state: FSMContext):
    if message.text == "🔙 Back":
        await state.clear()
        return await cmd_start(message, state)
    if not message.text.isdigit():
        return await message.answer("⚠️ Iltimos, faqat raqam kiriting.")
    idx = int(message.text) - 1
    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()
    cur.execute("SELECT id FROM tasks WHERE user_id = ?", (message.from_user.id,))
    rows = cur.fetchall()
    if 0 <= idx < len(rows):
        cur.execute("DELETE FROM tasks WHERE id = ?", (rows[idx][0],))
        conn.commit()
        msg = "🗑 Vazifa o‘chirildi!"
    else:
        msg = "⚠️ Bunday raqamli vazifa topilmadi."
    conn.close()
    await state.clear()
    await message.answer(msg, reply_markup=main_kb)


@dp.message(F.text == "📝 My Notes")
async def menu_notes(message: Message, state: FSMContext):
    await state.clear()
    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()
    cur.execute("SELECT text FROM notes WHERE user_id = ? ORDER BY id DESC LIMIT 10", (message.from_user.id,))
    rows = cur.fetchall()
    conn.close()

    kb = ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="➕ Add Note")],
            [KeyboardButton(text="🔙 Back")]
        ],
        resize_keyboard=True
    )
    if not rows:
        text = "📝 **MY NOTES**\n\nHozircha qaydlar yo‘q."
    else:
        lines = [f"• {r[0]}" for r in rows]
        text = "📝 **MY NOTES**\n\n" + "\n".join(lines)
    await message.answer(text, reply_markup=kb, parse_mode="Markdown")


@dp.message(F.text == "➕ Add Note")
async def add_note_prompt(message: Message, state: FSMContext):
    await state.set_state(BotStates.adding_note)
    await message.answer("✍️ Qayd matnini yozing:")


@dp.message(BotStates.adding_note)
async def save_note(message: Message, state: FSMContext):
    if message.text == "🔙 Back":
        await state.clear()
        return await cmd_start(message, state)
    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()
    cur.execute("INSERT INTO notes (user_id, text) VALUES (?, ?)", (message.from_user.id, message.text.strip()))
    conn.commit()
    conn.close()
    await state.clear()
    await message.answer("📝 Qayd saqlandi!", reply_markup=main_kb)


@dp.message(F.text == "🔙 Back")
async def go_back(message: Message, state: FSMContext):
    await cmd_start(message, state)


@dp.message(F.text)
async def handle_ai_chat(message: Message):
    allowed, left = check_and_increment_limit(message.from_user.id)
    if not allowed:
        return await message.answer(f"⏳ Bugungi {DAILY_LIMIT} ta bepul so‘rov limitingiz tugadi. Ertaga yana urinib ko‘ring!")
    wait_msg = await message.answer("⏳ KAIRO o‘ylamoqda...")
    reply = await ask_groq(message.text)
    await wait_msg.edit_text(f"{reply}\n\n_(Qolgan limit: {left}/{DAILY_LIMIT})_", parse_mode="Markdown")


async def health_check(request):
    return web.Response(text="KAIRO AI Bot is running!")


async def main():
    init_db()
    bot = Bot(token=BOT_TOKEN)
    await bot.delete_webhook(drop_pending_updates=True)

    app = web.Application()
    app.router.add_get("/", health_check)
    runner = web.AppRunner(app)
    await runner.setup()
    port = int(os.environ.get("PORT", 10000))
    site = web.TCPSite(runner, "0.0.0.0", port)
    await site.start()

    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
