import asyncio
import logging
import os
import sqlite3

from threading import Thread
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from flask import Flask

from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart, Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    Message,
    CallbackQuery,
    ReplyKeyboardMarkup,
    KeyboardButton,
    InlineKeyboardMarkup,
    InlineKeyboardButton
)

# ==============================
# НАСТРОЙКИ
# ==============================

TOKEN = os.getenv("BOT_TOKEN")

ADMIN_GROUP_ID = -1004499808141

ADMIN_IDS = {
    6521440750,
    8705699939,
    7346829772,
    8646925814,
    7624443296,
    6463544523,
    5642293471
}

MOSCOW = ZoneInfo("Europe/Moscow")

if not TOKEN:
    raise ValueError("Не задан BOT_TOKEN в Render")

bot = Bot(token=TOKEN)
dp = Dispatcher(storage=MemoryStorage())

# ==============================
# ПРОВЕРКА АДМИНА
# ==============================

def is_admin(user_id):
    return user_id in ADMIN_IDS

# ==============================
# FLASK ДЛЯ RENDER
# ==============================

app = Flask(__name__)

@app.route("/")
def home():
    return "TM SUPPORT работает!"

def run_flask():
    port = int(os.getenv("PORT", "10000"))
    app.run(host="0.0.0.0", port=port)

# ==============================
# БАЗА ДАННЫХ
# ==============================

db = sqlite3.connect("tickets.db", check_same_thread=False)
cursor = db.cursor()

cursor.execute("""
CREATE TABLE IF NOT EXISTS tickets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER,
    username TEXT,
    category TEXT,
    description TEXT,
    status TEXT DEFAULT 'pending',
    created_at TEXT
)
""")

cursor.execute("""
CREATE TABLE IF NOT EXISTS ideas_weekly (
    user_id INTEGER PRIMARY KEY,
    username TEXT,
    accepted_count INTEGER DEFAULT 0
)
""")

cursor.execute("""
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT
)
""")

db.commit()

# ==============================
# РАБОТА С ОБРАЩЕНИЯМИ
# ==============================

def save_ticket(user_id, username, category, description):
    cursor.execute("""
    INSERT INTO tickets
    (user_id, username, category, description, created_at)
    VALUES (?, ?, ?, ?, ?)
    """, (
        user_id,
        username,
        category,
        description,
        datetime.now(MOSCOW).isoformat()
    ))

    db.commit()
    return cursor.lastrowid


def get_ticket(ticket_id):
    cursor.execute(
        "SELECT * FROM tickets WHERE id = ?",
        (ticket_id,)
    )
    return cursor.fetchone()


def change_status(ticket_id, status):
    cursor.execute(
        "UPDATE tickets SET status = ? WHERE id = ?",
        (status, ticket_id)
    )
    db.commit()


def get_stats():
    cursor.execute("SELECT COUNT(*) FROM tickets")
    total = cursor.fetchone()[0]

    cursor.execute(
        "SELECT COUNT(*) FROM tickets WHERE status='pending'"
    )
    pending = cursor.fetchone()[0]

    cursor.execute(
        "SELECT COUNT(*) FROM tickets WHERE status='accepted'"
    )
    accepted = cursor.fetchone()[0]

    cursor.execute(
        "SELECT COUNT(*) FROM tickets WHERE status='rejected'"
    )
    rejected = cursor.fetchone()[0]

    return total, pending, accepted, rejected

# ==============================
# РЕЙТИНГ ИДЕЙ
# ==============================

def accept_idea(user_id, username):
    cursor.execute("""
    INSERT INTO ideas_weekly (user_id, username, accepted_count)
    VALUES (?, ?, 1)
    ON CONFLICT(user_id)
    DO UPDATE SET
    username=excluded.username,
    accepted_count=accepted_count+1
    """, (user_id, username))

    db.commit()


def get_ideas():
    cursor.execute("""
    SELECT username, accepted_count
    FROM ideas_weekly
    ORDER BY accepted_count DESC
    """)

    return cursor.fetchall()


def reset_ideas():
    cursor.execute("DELETE FROM ideas_weekly")
    db.commit()

# ==============================
# КАТЕГОРИИ
# ==============================

CATEGORIES = [
    "🚫 Подозрение в читах",
    "⚠️ Жалоба на игрока",
    "🛡️ Жалоба на администрацию",
    "🏆 Жалоба на лиги",
    "💡 Предложить улучшение ТМ"
]

# ==============================
# КЛАВИАТУРЫ
# ==============================

main_keyboard = ReplyKeyboardMarkup(
    keyboard=[
        [KeyboardButton(text="🚫 Подозрение в читах")],
        [KeyboardButton(text="⚠️ Жалоба на игрока")],
        [KeyboardButton(text="🛡️ Жалоба на администрацию")],
        [KeyboardButton(text="🏆 Жалоба на лиги")],
        [KeyboardButton(text="💡 Предложить улучшение ТМ")]
    ],
    resize_keyboard=True
)


def admin_keyboard(ticket_id):
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✅ Принять",
                    callback_data=f"accept:{ticket_id}"
                ),
                InlineKeyboardButton(
                    text="❌ Отклонить",
                    callback_data=f"reject:{ticket_id}"
                )
            ],
            [
                InlineKeyboardButton(
                    text="✉️ Ответить",
                    callback_data=f"reply:{ticket_id}"
                )
            ]
        ]
    )

# ==============================
# СОСТОЯНИЯ
# ==============================

class Complaint(StatesGroup):
    category = State()
    description = State()
    evidence = State()


class AdminReply(StatesGroup):
    waiting_text = State()
    ticket_id = State()
    # ==============================
# ЗАПУСК И СОЗДАНИЕ ОБРАЩЕНИЙ
# ==============================

@dp.message(CommandStart())
async def start(message: Message, state: FSMContext):
    await state.clear()

    await message.answer(
        "Привет! Ты написал в поддержку Transfer Market.\n\n"
        "Выбери, что хочешь отправить:",
        reply_markup=main_keyboard
    )


@dp.message(Command("cancel"))
async def cancel(message: Message, state: FSMContext):
    await state.clear()
    await message.answer(
        "Действие отменено.",
        reply_markup=main_keyboard
    )


# ==============================
# ВЫБОР КАТЕГОРИИ
# ==============================

@dp.message(F.text.in_(CATEGORIES))
async def choose_category(message: Message, state: FSMContext):
    category = message.text

    await state.update_data(category=category)

    if category == "💡 Предложить улучшение ТМ":
        await state.set_state(Complaint.description)

        await message.answer(
            "💡 Напиши свою идею или предложение по улучшению ТМ:"
        )
    else:
        await state.set_state(Complaint.description)

        await message.answer(
            "📝 Подробно опиши свою жалобу.\n\n"
            "Можешь использовать /cancel для отмены."
        )


# ==============================
# ОПИСАНИЕ ОБРАЩЕНИЯ
# ==============================

@dp.message(Complaint.description, F.text)
async def get_description(message: Message, state: FSMContext):
    description = message.text.strip()

    if len(description) < 5:
        await message.answer("Напиши немного подробнее.")
        return

    await state.update_data(description=description)

    data = await state.get_data()

    if data["category"] == "💡 Предложить улучшение ТМ":
        await submit_ticket(message, state)
    else:
        await state.set_state(Complaint.evidence)

        await message.answer(
            "📎 Отправь доказательство (скриншот или видео).\n\n"
            "Если доказательств нет, нажми кнопку ниже.",
            reply_markup=ReplyKeyboardMarkup(
                keyboard=[
                    [KeyboardButton(text="Пропустить")]
                ],
                resize_keyboard=True
            )
        )


# ==============================
# ОТПРАВКА ОБРАЩЕНИЯ
# ==============================

async def submit_ticket(
    message: Message,
    state: FSMContext,
    evidence=None
):
    data = await state.get_data()

    user_id = message.from_user.id
    username = (
        f"@{message.from_user.username}"
        if message.from_user.username
        else "Не указан"
    )

    ticket_id = save_ticket(
        user_id,
        username,
        data["category"],
        data["description"]
    )

    text = (
        "📩 НОВОЕ ОБРАЩЕНИЕ\n\n"
        f"👤 Пользователь: {username}\n"
        f"🆔 ID: {user_id}\n"
        f"📂 Категория: {data['category']}\n\n"
        f"📝 Описание:\n{data['description']}"
    )

    try:
        sent = await bot.send_message(
            ADMIN_GROUP_ID,
            text,
            reply_markup=admin_keyboard(ticket_id)
        )

        if evidence:
            await evidence.copy_to(
                chat_id=ADMIN_GROUP_ID,
                caption="📎 Доказательство к обращению"
            )

    except Exception:
        logging.exception("Ошибка отправки обращения администраторам")
        change_status(ticket_id, "failed")
        await message.answer(
            "Не удалось отправить обращение. Попробуй позже.",
            reply_markup=main_keyboard
        )
        await state.clear()
        return

    await message.answer(
        "✅ Твоё обращение отправлено администрации!",
        reply_markup=main_keyboard
    )

    await state.clear()


# ==============================
# ДОКАЗАТЕЛЬСТВА
# ==============================

@dp.message(Complaint.evidence, F.text == "Пропустить")
async def skip_evidence(message: Message, state: FSMContext):
    await submit_ticket(message, state)


@dp.message(Complaint.evidence, F.photo | F.video | F.document)
async def get_evidence(message: Message, state: FSMContext):
    await submit_ticket(message, state, evidence=message)


@dp.message(Complaint.evidence)
async def wrong_evidence(message: Message):
    await message.answer(
        "Отправь фото, видео или документ либо нажми «Пропустить»."
    )


# ==============================
# ПРИНЯТИЕ И ОТКЛОНЕНИЕ
# ==============================

@dp.callback_query(F.data.startswith("accept:"))
async def accept_ticket(callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        await callback.answer("Нет доступа!", show_alert=True)
        return

    ticket_id = int(callback.data.split(":")[1])
    ticket = get_ticket(ticket_id)

    if not ticket or ticket[5] != "pending":
        await callback.answer("Обращение уже обработано.", show_alert=True)
        return

    change_status(ticket_id, "accepted")

    if ticket[3] == "💡 Предложить улучшение ТМ":
        accept_idea(ticket[1], ticket[2])

    await bot.send_message(
        ticket[1],
        "✅ Твоё обращение принято администрацией!"
    )

    await callback.message.edit_reply_markup(reply_markup=None)
    await callback.answer("Обращение принято!")


@dp.callback_query(F.data.startswith("reject:"))
async def reject_ticket(callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        await callback.answer("Нет доступа!", show_alert=True)
        return

    ticket_id = int(callback.data.split(":")[1])
    ticket = get_ticket(ticket_id)

    if not ticket or ticket[5] != "pending":
        await callback.answer("Обращение уже обработано.", show_alert=True)
        return

    change_status(ticket_id, "rejected")

    await bot.send_message(
        ticket[1],
        "❌ Твоё обращение отклонено администрацией."
    )

    await callback.message.edit_reply_markup(reply_markup=None)
    await callback.answer("Обращение отклонено!")


# ==============================
# ОТВЕТ АДМИНИСТРАТОРА
# ==============================

@dp.callback_query(F.data.startswith("reply:"))
async def reply_ticket(callback: CallbackQuery, state: FSMContext):
    if not is_admin(callback.from_user.id):
        await callback.answer("Нет доступа!", show_alert=True)
        return

    ticket_id = int(callback.data.split(":")[1])
    ticket = get_ticket(ticket_id)

    if not ticket:
        await callback.answer("Обращение не найдено.", show_alert=True)
        return

    await state.update_data(ticket_id=ticket_id)
    await state.set_state(AdminReply.waiting_text)

    await callback.message.answer(
        "✉️ Напиши ответ пользователю.\n"
        "Для отмены используй /cancel."
    )

    await callback.answer()


@dp.message(AdminReply.waiting_text, F.chat.id == ADMIN_GROUP_ID, F.text)
async def send_admin_reply(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        await message.answer("⛔ Нет доступа.")
        return

    data = await state.get_data()
    ticket = get_ticket(data["ticket_id"])

    if not ticket:
        await message.answer("Обращение не найдено.")
        await state.clear()
        return

    try:
        await bot.send_message(
            ticket[1],
            "✉️ Ответ администрации:\n\n" + message.text
        )

        await message.answer("✅ Ответ отправлен пользователю!")

    except Exception:
        await message.answer("❌ Не удалось отправить ответ.")

    await state.clear()
    # ==============================
# СТАТИСТИКА ОБРАЩЕНИЙ
# ==============================

@dp.message(Command("stats"))
async def stats_command(message: Message):
    if not is_admin(message.from_user.id):
        await message.answer("⛔ Команда доступна только администраторам.")
        return

    total, pending, accepted, rejected = get_stats()

    await message.answer(
        "📊 СТАТИСТИКА TM SUPPORT\n\n"
        f"📩 Всего обращений: {total}\n"
        f"🕒 Ожидают: {pending}\n"
        f"✅ Приняты: {accepted}\n"
        f"❌ Отклонены: {rejected}"
    )


# ==============================
# РЕЙТИНГ ИДЕЙ
# ==============================

@dp.message(Command("ideas"))
async def ideas_command(message: Message):
    if not is_admin(message.from_user.id):
        await message.answer("⛔ Команда доступна только администраторам.")
        return

    ideas = get_ideas()

    if not ideas:
        await message.answer("💡 Пока нет принятых идей.")
        return

    text = "🏆 РЕЙТИНГ ИДЕЙ ТМ\n\n"

    for place, (username, count) in enumerate(ideas, start=1):
        name = username or "Не указан"

        text += (
            f"{place}. {name} — {count} ид.\n"
        )

    text += "\n🥇 За первое место — 15 Telegram Stars!"

    await message.answer(text)


# ==============================
# СТАТИСТИКА ИДЕЙ
# ==============================

@dp.message(Command("ideastats"))
async def ideastats_command(message: Message):
    if not is_admin(message.from_user.id):
        await message.answer("⛔ Команда доступна только администраторам.")
        return

    cursor.execute("""
    SELECT COUNT(*)
    FROM tickets
    WHERE category = '💡 Предложить улучшение ТМ'
    """)

    total = cursor.fetchone()[0]

    cursor.execute("""
    SELECT COUNT(*)
    FROM tickets
    WHERE category = '💡 Предложить улучшение ТМ'
    AND status = 'accepted'
    """)

    accepted = cursor.fetchone()[0]

    cursor.execute("""
    SELECT COUNT(*)
    FROM tickets
    WHERE category = '💡 Предложить улучшение ТМ'
    AND status = 'pending'
    """)

    pending = cursor.fetchone()[0]

    await message.answer(
        "💡 СТАТИСТИКА ИДЕЙ\n\n"
        f"📨 Всего предложений: {total}\n"
        f"✅ Принято: {accepted}\n"
        f"🕒 На рассмотрении: {pending}"
    )


# ==============================
# ЕЖЕНЕДЕЛЬНЫЙ СБРОС РЕЙТИНГА
# ==============================

async def weekly_reset_worker():
    while True:
        now = datetime.now(MOSCOW)

        next_sunday = (
            now + timedelta(days=(6 - now.weekday()) % 7)
        ).replace(
            hour=23,
            minute=59,
            second=0,
            microsecond=0
        )

        if next_sunday <= now:
            next_sunday += timedelta(days=7)

        await asyncio.sleep(
            (next_sunday - now).total_seconds()
        )

        reset_ideas()

        logging.info("Недельный рейтинг идей сброшен.")


# ==============================
# ЗАПУСК
# ==============================

async def main():
    logging.basicConfig(level=logging.INFO)

    Thread(
        target=run_flask,
        daemon=True
    ).start()

    asyncio.create_task(weekly_reset_worker())

    logging.info("TM SUPPORT запущен!")

    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
