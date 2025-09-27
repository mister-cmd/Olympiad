import sqlite3
import asyncio
import logging
from aiogram import Bot, Dispatcher, Router
from aiogram.filters import Command
from aiogram.types import Message, InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.enums import ParseMode
from datetime import datetime, timedelta
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from dotenv import load_dotenv
import os

# Загрузка переменных из .env
load_dotenv()
BOT_TOKEN = os.getenv("BOT_TOKEN")
ADMIN_ID = int(os.getenv("ADMIN_ID"))

# Настройка логирования
logging.basicConfig(level=logging.INFO)

# Инициализация бота и диспетчера
bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()
router = Router()
dp.include_router(router)

# --- Функции для работы с базой данных ---
def init_db():
    conn = sqlite3.connect('olympics_bot.db')
    cursor = conn.cursor()
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS olympiads (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            date TEXT NOT NULL,  -- Формат: YYYY-MM-DD
            time TEXT,           -- Оставляем для совместимости, но не используем
            description TEXT
        )
    ''')
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS user_subscriptions (
            user_id INTEGER NOT NULL,
            olympiad_id INTEGER NOT NULL,
            FOREIGN KEY (olympiad_id) REFERENCES olympiads (id),
            PRIMARY KEY (user_id, olympiad_id)
        )
    ''')
    conn.commit()
    conn.close()

def add_olympiad(name, date, description=None):
    conn = sqlite3.connect('olympics_bot.db')
    cursor = conn.cursor()
    cursor.execute('''
        INSERT INTO olympiads (name, date, description)
        VALUES (?, ?, ?)
    ''', (name, date, description))
    conn.commit()
    conn.close()

def subscribe_user(user_id, olympiad_id):
    conn = sqlite3.connect('olympics_bot.db')
    cursor = conn.cursor()
    cursor.execute('''
        INSERT OR IGNORE INTO user_subscriptions (user_id, olympiad_id)
        VALUES (?, ?)
    ''', (user_id, olympiad_id))
    conn.commit()
    conn.close()

def get_olympiads():
    conn = sqlite3.connect('olympics_bot.db')
    cursor = conn.cursor()
    cursor.execute('SELECT id, name, date, description FROM olympiads')
    olympiads = cursor.fetchall()
    conn.close()
    return olympiads

def get_user_subscriptions(user_id):
    conn = sqlite3.connect('olympics_bot.db')
    cursor = conn.cursor()
    cursor.execute('''
        SELECT o.id, o.name, o.date, o.description
        FROM olympiads o
        JOIN user_subscriptions us ON o.id = us.olympiad_id
        WHERE us.user_id = ?
    ''', (user_id,))
    subscriptions = cursor.fetchall()
    conn.close()
    return subscriptions

# --- Функция для отправки напоминаний ---
async def send_reminders():
    now = datetime.now()
    today = now.strftime("%Y-%m-%d")
    tomorrow = (now + timedelta(days=1)).strftime("%Y-%m-%d")
    
    conn = sqlite3.connect('olympics_bot.db')
    cursor = conn.cursor()
    cursor.execute('''
        SELECT DISTINCT us.user_id, o.id, o.name, o.date, o.description
        FROM olympiads o
        JOIN user_subscriptions us ON o.id = us.olympiad_id
        WHERE o.date IN (?, ?)
    ''', (today, tomorrow))
    reminders = cursor.fetchall()
    conn.close()

    for user_id, olympiad_id, name, date, description in reminders:
        if date == today:
            message = f"🚨 *Напоминание!* Сегодня олимпиада: *{name}*! 🔥\n{description or ''}"
        elif date == tomorrow:
            message = f"⏰ *Завтра* олимпиада: *{name}*. Готовься! 🚀\n{description or ''}"
        
        try:
            await bot.send_message(user_id, message, parse_mode=ParseMode.MARKDOWN)
            logging.info(f"Напоминание отправлено пользователю {user_id} про {name}")
        except Exception as e:
            logging.error(f"Ошибка отправки напоминания пользователю {user_id}: {e}")

# --- Обработчики команд бота ---
@router.message(Command("start"))
async def cmd_start(message: Message):
    await message.answer(
        "Привет! 😎 Я бот для напоминаний про олимпиады. "
        "Используй /olympiads, чтобы посмотреть доступные олимпиады и подписаться, "
        "или /mysubscriptions, чтобы увидеть свои подписки.\n"
        "Напоминания будут приходить за день и в день олимпиады! 📅",
        parse_mode=ParseMode.MARKDOWN
    )

@router.message(Command("olympiads"))
async def cmd_olympiads(message: Message):
    olympiads = get_olympiads()
    if not olympiads:
        await message.answer("Пока нет олимпиад. 😔")
        return
    response = "*Доступные олимпиады:*\n\n"
    keyboard = InlineKeyboardMarkup(inline_keyboard=[])
    for olympiad in olympiads:
        olympiad_id, name, date, description = olympiad
        response += f"*ID: {olympiad_id}*\n{name}\n📅 {date}\n{description or 'Нет описания'}\n\n"
        keyboard.inline_keyboard.append(
            [InlineKeyboardButton(text=f"Подписаться на {name}", callback_data=f"subscribe_{olympiad_id}")]
        )
    await message.answer(response, parse_mode=ParseMode.MARKDOWN, reply_markup=keyboard)

@router.message(Command("subscribe"))
async def cmd_subscribe(message: Message):
    try:
        olympiad_id = int(message.text.split()[1])
        user_id = message.from_user.id
        subscribe_user(user_id, olympiad_id)
        olympiads = get_olympiads()
        olympiad_name = next((o[1] for o in olympiads if o[0] == olympiad_id), "неизвестная")
        await message.answer(f"Ты подписался на олимпиаду *{olympiad_name}*! 🎉\nТеперь будешь получать напоминания!", parse_mode=ParseMode.MARKDOWN)
    except (IndexError, ValueError):
        await message.answer("Укажи номер олимпиады, например: /subscribe 1", parse_mode=ParseMode.MARKDOWN)

@router.message(Command("mysubscriptions"))
async def cmd_mysubscriptions(message: Message):
    user_id = message.from_user.id
    subscriptions = get_user_subscriptions(user_id)
    if not subscriptions:
        await message.answer("Ты пока не подписан ни на одну олимпиаду. Используй /olympiads и подпишись! 😔", parse_mode=ParseMode.MARKDOWN)
        return
    response = "*Твои подписки:*\n\n"
    for sub in subscriptions:
        olympiad_id, name, date, description = sub
        response += f"*ID: {olympiad_id}*\n{name}\n📅 {date}\n{description or 'Нет описания'}\n\n"
    await message.answer(response, parse_mode=ParseMode.MARKDOWN)

@router.message(Command("addolympiad"))
async def cmd_add_olympiad(message: Message):
    if message.from_user.id != ADMIN_ID:
        await message.answer("Эта команда только для админа! 😎", parse_mode=ParseMode.MARKDOWN)
        return
    parts = message.text.split(maxsplit=3)
    if len(parts) < 3:
        await message.answer("Формат: /addolympiad <название> <дата YYYY-MM-DD> [описание]", parse_mode=ParseMode.MARKDOWN)
        return
    name = parts[1]
    date = parts[2]
    description = parts[3] if len(parts) > 3 else None
    add_olympiad(name, date, description)
    await message.answer(f"Добавлена олимпиада: *{name}* на {date}! ✅", parse_mode=ParseMode.MARKDOWN)

# --- Обработчик кнопок ---
@router.callback_query(lambda c: c.data.startswith("subscribe_"))
async def process_subscribe_callback(callback_query):
    olympiad_id = int(callback_query.data.split("_")[1])
    user_id = callback_query.from_user.id
    subscribe_user(user_id, olympiad_id)
    olympiads = get_olympiads()
    olympiad_name = next((o[1] for o in olympiads if o[0] == olympiad_id), "неизвестная")
    await callback_query.message.answer(f"Ты подписался на олимпиаду *{olympiad_name}*! 🎉\nТеперь будешь получать напоминания!", parse_mode=ParseMode.MARKDOWN)
    await callback_query.answer()

# --- Основной запуск бота ---
async def main():
    init_db()
    

    add_olympiad("Русский язык", "2025-09-22", "Русский язык")
    add_olympiad("ОБЗР", "2025-09-23", "Основы безопасности и защиты Родины")
    add_olympiad("История", "2025-09-24", "История")
    add_olympiad("Английский язык", "2025-09-26", "Английский язык")
    add_olympiad("Искусство (мировая художественная культура)", "2025-10-03", "Искусство (МХК)")
    add_olympiad("Труд (технология)", "2025-10-06", "Труд (технология)")
    add_olympiad("Физическая культура", "2025-10-08", "Физическая культура")
    add_olympiad("Биология (5-6 классы)", "2025-10-09", "Биология 5–6 класс")
    add_olympiad("География", "2025-10-14", "География")
    add_olympiad("Математика (4-6 классы)", "2025-10-16", "Математика 4–6 класс")
    add_olympiad("Информатика (5-11 классы)", "2025-10-20", "Информатика")

    
    # Настройка планировщика для напоминаний (каждый день в 9:00 утра по Екатеринбургу)
    scheduler = AsyncIOScheduler(timezone="Asia/Yekaterinburg")
    scheduler.add_job(send_reminders, 'cron', hour=9, minute=0)
    scheduler.start()
    
    logging.info("Бот запущен! Напоминания настроены на 9:00 каждый день по Екатеринбургу.")
    
    # Запуск бота
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())