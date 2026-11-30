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

# =====================================
# НАСТРОЙКИ
# =====================================

TOKEN = os.getenv("BOT_TOKEN")
ADMIN_GROUP_ID = -1004499808141

ADMIN_IDS = {
    6521440750,
    8705699939,
    7346829772,
    8646925814,
    7624443296,
    6463544523,
    5642293471,
    2090818435,
    8664234160,
    1972691908
}

MOSCOW = ZoneInfo("Europe/Moscow")

if not TOKEN:
    raise ValueError("Не задан BOT_TOKEN в Render")

bot = Bot(token=TOKEN)
dp = Dispatcher(storage=MemoryStorage())

logging.basicConfig(level=logging.INFO)

def is_admin(user_id):
    return user_id in ADMIN_IDS


# =====================================
# FLASK ДЛЯ RENDER
# =====================================

app = Flask(__name__)

@app.route("/")
def home():
    return "TM SUPPORT 2.0 ONLINE"

def run_flask():
    port = int(os.getenv("PORT", "10000"))
    app.run(host="0.0.0.0", port=port)


# =====================================
# БАЗА ДАННЫХ
# =====================================

db = sqlite3.connect(
    "tickets.db",
    check_same_thread=False
)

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

# Добавляем поле target для старой базы данных

cursor.execute("PRAGMA table_info(tickets)")
columns = [row[1] for row in cursor.fetchall()]

if "target" not in columns:
    cursor.execute(
        "ALTER TABLE tickets ADD COLUMN target TEXT DEFAULT ''"
    )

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


# =====================================
# ОБРАЩЕНИЯ
# =====================================

def save_ticket(user_id, username, category, target, description):
    cursor.execute("""
    INSERT INTO tickets
    (user_id, username, category, target, description, status, created_at)
    VALUES (?, ?, ?, ?, ?, 'pending', ?)
    """, (
        user_id,
        username,
        category,
        target,
        description,
        datetime.now(MOSCOW).isoformat()
    ))

    db.commit()
    return cursor.lastrowid


def get_ticket(ticket_id):
    cursor.execute("""
    SELECT id, user_id, username, category,
           target, description, status, created_at
    FROM tickets
    WHERE id = ?
    """, (ticket_id,))

    return cursor.fetchone()


def change_status(ticket_id, status):
    cursor.execute("""
    UPDATE tickets
    SET status = ?
    WHERE id = ?
    """, (status, ticket_id))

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


# =====================================
# РЕЙТИНГ ИДЕЙ
# =====================================

def accept_idea(user_id, username):
    cursor.execute("""
    INSERT INTO ideas_weekly
    (user_id, username, accepted_count)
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


# =====================================
# КАТЕГОРИИ
# =====================================

CATEGORIES = [
    "🚫 Подозрение в читах",
    "⚠️ Жалоба на игрока",
    "🛡️ Жалоба на администрацию",
    "🏆 Жалоба на лиги",
    "💡 Предложить улучшение ТМ"
]


# =====================================
# ГЛАВНОЕ МЕНЮ
# =====================================

main_keyboard = ReplyKeyboardMarkup(
    keyboard=[
        [KeyboardButton(text=CATEGORIES[0])],
        [KeyboardButton(text=CATEGORIES[1])],
        [KeyboardButton(text=CATEGORIES[2])],
        [KeyboardButton(text=CATEGORIES[3])],
        [KeyboardButton(text=CATEGORIES[4])]
    ],
    resize_keyboard=True
)


# =====================================
# КЛАВИАТУРА АДМИНИСТРАТОРОВ
# =====================================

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


# =====================================
# СОСТОЯНИЯ
# =====================================

class Complaint(StatesGroup):
    category = State()
    target = State()
    description = State()
    evidence = State()


class AdminReply(StatesGroup):
    waiting_text = State()
    # =====================================
# ПРИВЕТСТВИЕ
# =====================================

@dp.message(CommandStart())
async def start(message: Message, state: FSMContext):
    await state.clear()

    await message.answer(
        "<b>TM SUPPORT | TRANSFER MARKET</b>\n\n"
        "Добро пожаловать в официальную систему поддержки ТМ.\n\n"
        "Здесь ты можешь сообщить о нарушениях, подать жалобу "
        "или предложить новые идеи для развития Transfer Market.\n\n"
        "Выбери нужный раздел в меню ниже и опиши свою ситуацию.\n\n"
        "<b>Награда за лучшую идею недели — 15 Telegram Stars.</b>\n\n"
        "<i>Мы ценим каждое обращение и предложение.</i>",
        reply_markup=main_keyboard,
        parse_mode="HTML"
    )


# =====================================
# ОТМЕНА
# =====================================

@dp.message(Command("cancel"))
async def cancel(message: Message, state: FSMContext):
    await state.clear()

    await message.answer(
        "Действие отменено.\n\nВыбери нужный раздел:",
        reply_markup=main_keyboard
    )


# =====================================
# ВЫБОР КАТЕГОРИИ
# =====================================

@dp.message(F.text.in_(CATEGORIES))
async def choose_category(message: Message, state: FSMContext):
    await state.clear()

    category = message.text

    await state.update_data(
        category=category,
        target=""
    )

    if category == CATEGORIES[4]:
        await state.set_state(Complaint.description)

        await message.answer(
            "💡 <b>Предложение по улучшению ТМ</b>\n\n"
            "Напиши свою идею подробно.\n\n"
            "Расскажи, что именно ты предлагаешь изменить "
            "или добавить.",
            parse_mode="HTML"
        )

    elif category == CATEGORIES[3]:
        await state.set_state(Complaint.target)

        await message.answer(
            "🏆 <b>Жалоба на лигу</b>\n\n"
            "Укажи название лиги, на которую хочешь пожаловаться:",
            parse_mode="HTML"
        )

    else:
        await state.set_state(Complaint.target)

        await message.answer(
            f"<b>{category}</b>\n\n"
            "Укажи никнейм игрока или администратора, "
            "на которого хочешь пожаловаться:",
            parse_mode="HTML"
        )


# =====================================
# ПОЛУЧЕНИЕ НИКНЕЙМА ИЛИ НАЗВАНИЯ ЛИГИ
# =====================================

@dp.message(Complaint.target, F.text)
async def get_target(message: Message, state: FSMContext):
    target = message.text.strip()

    if len(target) < 2:
        await message.answer("Укажи корректное название или никнейм.")
        return

    if len(target) > 80:
        await message.answer("Слишком длинное название. Максимум 80 символов.")
        return

    await state.update_data(target=target)
    await state.set_state(Complaint.description)

    data = await state.get_data()

    if data["category"] == CATEGORIES[3]:
        await message.answer(
            f"🏆 Лига: <b>{target}</b>\n\n"
            "Теперь подробно опиши, какие правила нарушила эта лига:",
            parse_mode="HTML"
        )
    else:
        await message.answer(
            f"👤 Нарушитель: <b>{target}</b>\n\n"
            "Теперь подробно опиши ситуацию и нарушение:",
            parse_mode="HTML"
        )


# =====================================
# ПОЛУЧЕНИЕ ОПИСАНИЯ
# =====================================

@dp.message(Complaint.description, F.text)
async def get_description(message: Message, state: FSMContext):
    description = message.text.strip()

    if len(description) < 5:
        await message.answer("Пожалуйста, опиши ситуацию подробнее.")
        return

    if len(description) > 3000:
        await message.answer("Описание слишком длинное. Максимум 3000 символов.")
        return

    await state.update_data(description=description)

    data = await state.get_data()

    if data["category"] == CATEGORIES[4]:
        await submit_ticket(message, state)
    else:
        await state.set_state(Complaint.evidence)

        await message.answer(
            "📎 <b>Доказательства</b>\n\n"
            "Отправь скриншот, видео или документ, "
            "подтверждающий твою жалобу.\n\n"
            "Если доказательств нет, нажми «Пропустить».",
            reply_markup=ReplyKeyboardMarkup(
                keyboard=[
                    [KeyboardButton(text="Пропустить")]
                ],
                resize_keyboard=True
            ),
            parse_mode="HTML"
        )


# =====================================
# ОТПРАВКА ОБРАЩЕНИЯ
# =====================================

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
        data.get("target", ""),
        data["description"]
    )

    target_text = ""

    if data.get("target"):
        if data["category"] == CATEGORIES[3]:
            target_text = f"🏆 Лига: {data['target']}\n"
        else:
            target_text = f"🎯 Нарушитель: {data['target']}\n"

    admin_text = (
        "<b>📩 НОВОЕ ОБРАЩЕНИЕ</b>\n\n"
        f"👤 Пользователь: {username}\n"
        f"🆔 ID: <code>{user_id}</code>\n"
        f"📂 Категория: {data['category']}\n"
        f"{target_text}\n"
        f"<b>📝 Описание:</b>\n{data['description']}"
    )

    try:
        await bot.send_message(
            ADMIN_GROUP_ID,
            admin_text,
            reply_markup=admin_keyboard(ticket_id),
            parse_mode="HTML"
        )

        if evidence:
            await evidence.copy_to(
                chat_id=ADMIN_GROUP_ID,
                caption="📎 Доказательство к обращению"
            )

    except Exception:
        logging.exception("Ошибка отправки обращения")

        change_status(ticket_id, "failed")

        await message.answer(
            "❌ Не удалось отправить обращение. Попробуй позже.",
            reply_markup=main_keyboard
        )

        await state.clear()
        return

    await message.answer(
        "✅ <b>Обращение успешно отправлено!</b>\n\n"
        "Администрация ТМ рассмотрит твоё сообщение.",
        reply_markup=main_keyboard,
        parse_mode="HTML"
    )

    await state.clear()


# =====================================
# ПРОПУСК ДОКАЗАТЕЛЬСТВ
# =====================================

@dp.message(Complaint.evidence, F.text == "Пропустить")
async def skip_evidence(message: Message, state: FSMContext):
    await submit_ticket(message, state)


# =====================================
# ПОЛУЧЕНИЕ ДОКАЗАТЕЛЬСТВ
# =====================================

@dp.message(Complaint.evidence, F.photo | F.video | F.document)
async def get_evidence(message: Message, state: FSMContext):
    await submit_ticket(message, state, evidence=message)


@dp.message(Complaint.evidence)
async def wrong_evidence(message: Message):
    await message.answer(
        "Отправь фото, видео или документ либо нажми «Пропустить»."
    )


# =====================================
# ПРИНЯТИЕ ОБРАЩЕНИЯ
# =====================================

@dp.callback_query(F.data.startswith("accept:"))
async def accept_ticket(callback: CallbackQuery):

    if not is_admin(callback.from_user.id):
        await callback.answer("Нет доступа!", show_alert=True)
        return

    ticket_id = int(callback.data.split(":")[1])
    ticket = get_ticket(ticket_id)

    if not ticket or ticket[6] != "pending":
        await callback.answer("Обращение уже обработано.", show_alert=True)
        return

    change_status(ticket_id, "accepted")

    if ticket[3] == CATEGORIES[4]:
        accept_idea(ticket[1], ticket[2])

    try:
        await bot.send_message(
            ticket[1],
            "✅ Твоё обращение принято администрацией ТМ!"
        )
    except Exception:
        logging.exception("Не удалось уведомить пользователя")

    await callback.message.edit_reply_markup(reply_markup=None)
    await callback.answer("Обращение принято!")


# =====================================
# ОТКЛОНЕНИЕ ОБРАЩЕНИЯ
# =====================================

@dp.callback_query(F.data.startswith("reject:"))
async def reject_ticket(callback: CallbackQuery):

    if not is_admin(callback.from_user.id):
        await callback.answer("Нет доступа!", show_alert=True)
        return

    ticket_id = int(callback.data.split(":")[1])
    ticket = get_ticket(ticket_id)

    if not ticket or ticket[6] != "pending":
        await callback.answer("Обращение уже обработано.", show_alert=True)
        return

    change_status(ticket_id, "rejected")

    try:
        await bot.send_message(
            ticket[1],
            "❌ Твоё обращение отклонено администрацией ТМ."
        )
    except Exception:
        logging.exception("Не удалось уведомить пользователя")

    await callback.message.edit_reply_markup(reply_markup=None)
    await callback.answer("Обращение отклонено!")


# =====================================
# ОТВЕТ АДМИНИСТРАТОРА
# =====================================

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
            "✉️ <b>Ответ администрации ТМ:</b>\n\n"
            + message.text,
            parse_mode="HTML"
        )

        await message.answer("✅ Ответ отправлен!")

    except Exception:
        logging.exception("Ошибка отправки ответа")
        await message.answer("❌ Не удалось отправить ответ.")

    await state.clear()
    # =========================
# АДМИНСКАЯ СТАТИСТИКА
# =========================

@dp.message(Command("stats"))
async def stats_command(message: Message):
    if not is_admin(message.from_user.id):
        return

    total, pending, accepted, rejected = get_stats()

    await message.answer(
        "📊 <b>СТАТИСТИКА TM SUPPORT</b>\n\n"
        f"📨 Всего обращений: {total}\n"
        f"⏳ На рассмотрении: {pending}\n"
        f"✅ Принято: {accepted}\n"
        f"❌ Отклонено: {rejected}",
        parse_mode="HTML"
    )


# =========================
# РЕЙТИНГ ИДЕЙ
# =========================

@dp.message(Command("ideas"))
async def ideas_command(message: Message):
    if not is_admin(message.from_user.id):
        return

    ideas = get_ideas()

    if not ideas:
        await message.answer(
            "💡 <b>РЕЙТИНГ ИДЕЙ</b>\n\n"
            "Пока нет принятых идей на этой неделе.",
            parse_mode="HTML"
        )
        return

    text = "🏆 <b>РЕЙТИНГ ЛУЧШИХ ИДЕЙ НЕДЕЛИ</b>\n\n"

    for place, (username, count) in enumerate(ideas, start=1):
        name = f"@{username}" if username else "Без username"

        text += (
            f"{place}. {name} — "
            f"<b>{count}</b> принятых идей\n"
        )

    text += "\n🥇 Награда за 1 место — 15 Telegram Stars."

    await message.answer(text, parse_mode="HTML")


# =========================
# СТАТИСТИКА ПРЕДЛОЖЕНИЙ
# =========================

@dp.message(Command("ideastats"))
async def ideastats_command(message: Message):
    if not is_admin(message.from_user.id):
        return

    cursor.execute(
        "SELECT COUNT(*) FROM tickets WHERE category = ?",
        ("💡 Предложить улучшение ТМ",)
    )
    total = cursor.fetchone()[0]

    cursor.execute(
        "SELECT COUNT(*) FROM tickets WHERE category = ? AND status = 'accepted'",
        ("💡 Предложить улучшение ТМ",)
    )
    accepted = cursor.fetchone()[0]

    cursor.execute(
        "SELECT COUNT(*) FROM tickets WHERE category = ? AND status = 'pending'",
        ("💡 Предложить улучшение ТМ",)
    )
    pending = cursor.fetchone()[0]

    cursor.execute(
        "SELECT COUNT(*) FROM tickets WHERE category = ? AND status = 'rejected'",
        ("💡 Предложить улучшение ТМ",)
    )
    rejected = cursor.fetchone()[0]

    await message.answer(
        "💡 <b>СТАТИСТИКА ПРЕДЛОЖЕНИЙ ТМ</b>\n\n"
        f"📨 Всего предложений: {total}\n"
        f"✅ Принято: {accepted}\n"
        f"⏳ На рассмотрении: {pending}\n"
        f"❌ Отклонено: {rejected}",
        parse_mode="HTML"
    )


# =========================
# ЕЖЕНЕДЕЛЬНЫЙ СБРОС РЕЙТИНГА
# =========================

async def weekly_reset_worker():
    while True:
        now = datetime.now(MOSCOW)

        days_until_sunday = (6 - now.weekday()) % 7

        reset_time = now.replace(
            hour=23,
            minute=59,
            second=0,
            microsecond=0
        ) + timedelta(days=days_until_sunday)

        if reset_time <= now:
            reset_time += timedelta(days=7)

        seconds = (reset_time - now).total_seconds()

        await asyncio.sleep(seconds)

        reset_ideas()

        logging.info("Еженедельный рейтинг идей сброшен.")


# =========================
# ЗАПУСК БОТА
# =========================

async def main():
    Thread(
        target=run_flask,
        daemon=True
    ).start()

    asyncio.create_task(weekly_reset_worker())

    logging.info("TM SUPPORT запущен!")

    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
