import asyncio
import logging
import os
import sqlite3
from threading import Thread
from datetime import datetime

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

ADMIN_IDS = [
    6521440750,
    8705699939,
    7346829772,
    8646925814,
    7624443296,
    6463544523,
    5642293471,
]

DB_PATH = os.getenv("DB_PATH", "tickets.db")

if not TOKEN:
    raise ValueError("Не задан BOT_TOKEN!")

bot = Bot(token=TOKEN)
dp = Dispatcher(storage=MemoryStorage())

logging.basicConfig(level=logging.INFO)

# =====================================
# FLASK ДЛЯ RENDER
# =====================================

app = Flask(__name__)

@app.route("/")
def home():
    return "TMHelpBot 2.0 is running!"

@app.route("/health")
def health():
    return {"status": "online", "bot": "TMHelpBot"}

def run_web():
    port = int(os.environ.get("PORT", 10000))
    app.run(host="0.0.0.0", port=port)

def start_web():
    Thread(target=run_web, daemon=True).start()


# =====================================
# БАЗА ДАННЫХ
# =====================================

def db_connect():
    return sqlite3.connect(DB_PATH)

def init_db():
    with db_connect() as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS tickets (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                username TEXT,
                full_name TEXT,
                category TEXT NOT NULL,
                reason TEXT NOT NULL,
                target TEXT NOT NULL,
                description TEXT NOT NULL,
                evidence_type TEXT,
                evidence_file_id TEXT,
                status TEXT DEFAULT 'pending',
                admin_id INTEGER,
                created_at TEXT NOT NULL
            )
        """)

def save_ticket(data):
    with db_connect() as db:
        cursor = db.execute("""
            INSERT INTO tickets (
                user_id, username, full_name,
                category, reason, target, description,
                evidence_type, evidence_file_id,
                status, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?)
        """, (
            data["user_id"],
            data["username"],
            data["full_name"],
            data["category"],
            data["reason"],
            data["target"],
            data["description"],
            data.get("evidence_type"),
            data.get("evidence_file_id"),
            datetime.now().strftime("%d.%m.%Y %H:%M")
        ))

        return cursor.lastrowid

def get_ticket(ticket_id):
    with db_connect() as db:
        db.row_factory = sqlite3.Row
        return db.execute(
            "SELECT * FROM tickets WHERE id = ?",
            (ticket_id,)
        ).fetchone()

def change_ticket_status(ticket_id, status, admin_id):
    with db_connect() as db:
        cursor = db.execute("""
            UPDATE tickets
            SET status = ?, admin_id = ?
            WHERE id = ? AND status = 'pending'
        """, (status, admin_id, ticket_id))

        return cursor.rowcount > 0

def ticket_stats():
    with db_connect() as db:
        total = db.execute(
            "SELECT COUNT(*) FROM tickets"
        ).fetchone()[0]

        pending = db.execute(
            "SELECT COUNT(*) FROM tickets WHERE status='pending'"
        ).fetchone()[0]

        accepted = db.execute(
            "SELECT COUNT(*) FROM tickets WHERE status='accepted'"
        ).fetchone()[0]

        rejected = db.execute(
            "SELECT COUNT(*) FROM tickets WHERE status='rejected'"
        ).fetchone()[0]

        return total, pending, accepted, rejected


# =====================================
# КАТЕГОРИИ И ПРИЧИНЫ
# =====================================

CATEGORIES = [
    "🚫 Подозрение в читах",
    "⚠️ Жалоба на игрока",
    "🛡️ Жалоба на администрацию",
    "🏆 Жалоба на лиги",
    "💡 Предложить улучшение ТМ"
]

REASONS = {
    "🚫 Подозрение в читах": [
        "Подозрение в использовании читов",
        "Подозрительное поведение",
        "Другое"
    ],

    "⚠️ Жалоба на игрока": [
        "Обман / скам",
        "Оскорбления",
        "Мошенничество при обмене",
        "Нарушение правил",
        "Другое"
    ],

    "🛡️ Жалоба на администрацию": [
        "Несправедливый бан",
        "Злоупотребление полномочиями",
        "Оскорбления",
        "Предвзятое отношение",
        "Нарушение правил администрации",
        "Другое"
    ],

    "🏆 Жалоба на лиги": [
        "Несправедливое решение лиги",
        "Нарушение правил лиги",
        "Обман / скам со стороны лиги",
        "Нечестное проведение турнира",
        "Проблема с трансфером",
        "Другое"
    ]
}

TARGET_LABELS = {
    "🚫 Подозрение в читах": "Roblox Username игрока",
    "⚠️ Жалоба на игрока": "Roblox Username игрока",
    "🛡️ Жалоба на администрацию": "Ник администратора",
    "🏆 Жалоба на лиги": "Название лиги"
}


# =====================================
# КЛАВИАТУРЫ
# =====================================

menu = ReplyKeyboardMarkup(
    keyboard=[
        [KeyboardButton(text=CATEGORIES[0])],
        [KeyboardButton(text=CATEGORIES[1])],
        [KeyboardButton(text=CATEGORIES[2])],
        [KeyboardButton(text=CATEGORIES[3])],
        [KeyboardButton(text=CATEGORIES[4])]
    ],
    resize_keyboard=True
)

def reason_keyboard(category):
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=reason,
                    callback_data=f"reason:{i}"
                )
            ]
            for i, reason in enumerate(REASONS[category])
        ]
    )

def evidence_keyboard():
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="⏭ Пропустить",
                    callback_data="evidence:skip"
                )
            ]
        ]
    )

def admin_keyboard(ticket_id):
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✅ Принять",
                    callback_data=f"decision:accept:{ticket_id}"
                ),
                InlineKeyboardButton(
                    text="❌ Отклонить",
                    callback_data=f"decision:reject:{ticket_id}"
                )
            ]
        ]
    )


# =====================================
# СОСТОЯНИЯ
# =====================================

class Complaint(StatesGroup):
    reason = State()
    target = State()
    description = State()
    evidence = State()
    # =====================================
# /START
# =====================================

@dp.message(CommandStart())
async def start(message: Message, state: FSMContext):
    await state.clear()

    await message.answer(
        "👋 Привет!\n\n"
        "Ты написал в поддержку Transfer Market.\n"
        "Выбери в меню, с чем хочешь обратиться.",
        reply_markup=menu
    )


# =====================================
# ВЫБОР КАТЕГОРИИ
# =====================================

@dp.message(F.text.in_(CATEGORIES))
async def choose_category(message: Message, state: FSMContext):
    category = message.text

    await state.update_data(
        category=category,
        user_id=message.from_user.id,
        username=message.from_user.username or "Не указан",
        full_name=message.from_user.full_name
    )

    # Отдельная обработка предложения по ТМ
    if category == "💡 Предложить улучшение ТМ":
        await state.update_data(
            reason="Предложение по улучшению ТМ",
            target="Не требуется"
        )

        await state.set_state(Complaint.description)

        await message.answer(
            "💡 **Предложение по улучшению ТМ**\n\n"
            "Расскажи подробно, какое нововведение или улучшение "
            "ты предлагаешь для Transfer Market.\n\n"
            "Постарайся объяснить, как будет работать твоя идея.",
            parse_mode="Markdown"
        )
        return

    await state.set_state(Complaint.reason)

    await message.answer(
        f"📌 Выбрана категория:\n{category}\n\n"
        "Выбери причину обращения:",
        reply_markup=reason_keyboard(category)
    )


# =====================================
# ВЫБОР ПРИЧИНЫ
# =====================================

@dp.callback_query(F.data.startswith("reason:"))
async def choose_reason(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()

    category = data.get("category")

    if category not in REASONS:
        await callback.answer("Ошибка категории", show_alert=True)
        return

    try:
        index = int(callback.data.split(":")[1])
        reason = REASONS[category][index]
    except (ValueError, IndexError):
        await callback.answer("Некорректный выбор", show_alert=True)
        return

    await state.update_data(reason=reason)

    await state.set_state(Complaint.target)

    target_label = TARGET_LABELS[category]

    await callback.message.edit_reply_markup(
        reply_markup=None
    )

    await callback.message.answer(
        f"✏️ Укажи {target_label}:"
    )

    await callback.answer()


# =====================================
# ПОЛУЧЕНИЕ ЦЕЛИ ЖАЛОБЫ
# =====================================

@dp.message(Complaint.target)
async def get_target(message: Message, state: FSMContext):
    target = message.text.strip()

    if len(target) < 2:
        await message.answer("❗ Напиши корректное название или ник.")
        return

    await state.update_data(target=target)

    await state.set_state(Complaint.description)

    await message.answer(
        "📝 Теперь подробно опиши ситуацию.\n\n"
        "Расскажи, что произошло и когда."
    )


# =====================================
# ПОЛУЧЕНИЕ ОПИСАНИЯ
# =====================================

@dp.message(Complaint.description)
async def get_description(message: Message, state: FSMContext):
    description = message.text

    if not description:
        await message.answer("❗ Отправь описание текстом.")
        return

    if len(description) < 5:
        await message.answer(
            "❗ Описание слишком короткое. Напиши подробнее."
        )
        return

    if len(description) > 3000:
        await message.answer(
            "❗ Слишком длинное сообщение. Максимум 3000 символов."
        )
        return

    await state.update_data(description=description)

    await state.set_state(Complaint.evidence)

    await message.answer(
        "📎 Можешь прикрепить доказательства:\n\n"
        "• Скриншот\n"
        "• Видео\n"
        "• Документ\n\n"
        "Если доказательств нет, нажми «Пропустить».",
        reply_markup=evidence_keyboard()
    )


# =====================================
# ПОЛУЧЕНИЕ ДОКАЗАТЕЛЬСТВ
# =====================================

@dp.message(Complaint.evidence)
async def get_evidence(message: Message, state: FSMContext):
    evidence_type = None
    evidence_file_id = None

    if message.photo:
        evidence_type = "photo"
        evidence_file_id = message.photo[-1].file_id

    elif message.video:
        evidence_type = "video"
        evidence_file_id = message.video.file_id

    elif message.document:
        evidence_type = "document"
        evidence_file_id = message.document.file_id

    else:
        await message.answer(
            "❗ Отправь фото, видео или документ.\n"
            "Или нажми «Пропустить»."
        )
        return

    await state.update_data(
        evidence_type=evidence_type,
        evidence_file_id=evidence_file_id
    )

    await submit_ticket(message, state)


# =====================================
# ПРОПУСК ДОКАЗАТЕЛЬСТВ
# =====================================

@dp.callback_query(F.data == "evidence:skip")
async def skip_evidence(callback: CallbackQuery, state: FSMContext):
    await state.update_data(
        evidence_type=None,
        evidence_file_id=None
    )

    await callback.message.edit_reply_markup(
        reply_markup=None
    )

    await callback.answer()

    await submit_ticket(callback.message, state)


# =====================================
# ОТПРАВКА ОБРАЩЕНИЯ
# =====================================

async def submit_ticket(message: Message, state: FSMContext):
    data = await state.get_data()

    try:
        ticket_id = save_ticket(data)

        ticket_number = f"TM-{ticket_id:06d}"

        category = data["category"]

        if category == "💡 Предложить улучшение ТМ":
            report = (
                "💡 **НОВОЕ ПРЕДЛОЖЕНИЕ ПО ТМ**\n\n"
                f"🎫 Номер: `{ticket_number}`\n"
                f"👤 Пользователь: {data['full_name']}\n"
                f"🔗 Username: @{data['username']}\n"
                f"🆔 ID: `{data['user_id']}`\n\n"
                f"📌 Категория: {category}\n"
                f"💡 Тема: {data['reason']}\n\n"
                f"📝 Предложение:\n{data['description']}\n\n"
                "⏳ Статус: Ожидает рассмотрения"
            )
        else:
            report = (
                "📩 **НОВОЕ ОБРАЩЕНИЕ**\n\n"
                f"🎫 Номер: `{ticket_number}`\n"
                f"👤 Пользователь: {data['full_name']}\n"
                f"🔗 Username: @{data['username']}\n"
                f"🆔 ID: `{data['user_id']}`\n\n"
                f"📌 Категория: {category}\n"
                f"⚠️ Причина: {data['reason']}\n"
                f"🎯 Объект жалобы: {data['target']}\n\n"
                f"📝 Описание:\n{data['description']}\n\n"
                "⏳ Статус: Ожидает рассмотрения"
            )

        await bot.send_message(
            ADMIN_GROUP_ID,
            report,
            parse_mode="Markdown",
            reply_markup=admin_keyboard(ticket_id)
        )

        if data.get("evidence_file_id"):
            if data["evidence_type"] == "photo":
                await bot.send_photo(
                    ADMIN_GROUP_ID,
                    data["evidence_file_id"],
                    caption=f"📎 Доказательство к {ticket_number}"
                )

            elif data["evidence_type"] == "video":
                await bot.send_video(
                    ADMIN_GROUP_ID,
                    data["evidence_file_id"],
                    caption=f"📎 Доказательство к {ticket_number}"
                )

            elif data["evidence_type"] == "document":
                await bot.send_document(
                    ADMIN_GROUP_ID,
                    data["evidence_file_id"],
                    caption=f"📎 Доказательство к {ticket_number}"
                )

        if category == "💡 Предложить улучшение ТМ":
            confirmation = (
                "💡 **ПРЕДЛОЖЕНИЕ ОТПРАВЛЕНО!**\n\n"
                "Спасибо за идею!\n"
                "Твоё предложение передано администрации "
                "Transfer Market на рассмотрение.\n\n"
                f"🎫 Номер: `{ticket_number}`\n"
                "⏳ Статус: Ожидает рассмотрения."
            )
        else:
            confirmation = (
                "✅ **ОБРАЩЕНИЕ ОТПРАВЛЕНО!**\n\n"
                "Твоё обращение передано администрации.\n\n"
                f"🎫 Номер: `{ticket_number}`\n"
                "⏳ Статус: Ожидает рассмотрения."
            )

        await message.answer(
            confirmation,
            parse_mode="Markdown",
            reply_markup=menu
        )

    except Exception:
        logging.exception("Ошибка при отправке обращения")

        await message.answer(
            "❌ Не удалось отправить обращение. "
            "Попробуй ещё раз позже.",
            reply_markup=menu
        )

    finally:
        await state.clear()
        # =====================================
# РЕШЕНИЕ АДМИНИСТРАЦИИ
# =====================================

@dp.callback_query(F.data.startswith("decision:"))
async def admin_decision(callback: CallbackQuery):
    if callback.from_user.id not in ADMIN_IDS:
        await callback.answer(
            "У тебя нет доступа!",
            show_alert=True
        )
        return

    try:
        _, decision, ticket_id_text = callback.data.split(":")
        ticket_id = int(ticket_id_text)
    except (ValueError, IndexError):
        await callback.answer("Ошибка данных", show_alert=True)
        return

    ticket = get_ticket(ticket_id)

    if not ticket:
        await callback.answer(
            "Обращение не найдено",
            show_alert=True
        )
        return

    if ticket["status"] != "pending":
        await callback.answer(
            "Это обращение уже рассмотрено",
            show_alert=True
        )
        return

    if decision == "accept":
        status = "accepted"
    elif decision == "reject":
        status = "rejected"
    else:
        await callback.answer("Неизвестное решение")
        return

    changed = change_ticket_status(
        ticket_id,
        status,
        callback.from_user.id
    )

    if not changed:
        await callback.answer(
            "Обращение уже обработано",
            show_alert=True
        )
        return

    ticket_number = f"TM-{ticket_id:06d}"

    is_idea = ticket["category"] == "💡 Предложить улучшение ТМ"

    if is_idea:
        if status == "accepted":
            user_text = (
                "✅ **ТВОЁ ПРЕДЛОЖЕНИЕ ПРИНЯТО!**\n\n"
                "Администрация Transfer Market одобрила твою идею.\n"
                "Спасибо за помощь в развитии ТМ!\n\n"
                f"🎫 Номер: `{ticket_number}`"
            )
        else:
            user_text = (
                "❌ **ТВОЁ ПРЕДЛОЖЕНИЕ НЕ ПРИНЯТО**\n\n"
                "К сожалению, администрация Transfer Market "
                "не одобрила твою идею.\n\n"
                f"🎫 Номер: `{ticket_number}`"
            )
    else:
        if status == "accepted":
            user_text = (
                "✅ **ТВОЁ ОБРАЩЕНИЕ ПРИНЯТО!**\n\n"
                "Администрация рассмотрела твоё обращение "
                "и приняла положительное решение.\n\n"
                f"🎫 Номер: `{ticket_number}`"
            )
        else:
            user_text = (
                "❌ **ТВОЁ ОБРАЩЕНИЕ ОТКЛОНЕНО**\n\n"
                "Администрация рассмотрела обращение, "
                "но не нашла оснований для его принятия.\n\n"
                f"🎫 Номер: `{ticket_number}`"
            )

    try:
        await bot.send_message(
            ticket["user_id"],
            user_text,
            parse_mode="Markdown"
        )
    except Exception:
        logging.exception("Не удалось уведомить пользователя")

    decision_text = (
        "✅ ПРИНЯТО"
        if status == "accepted"
        else "❌ ОТКЛОНЕНО"
    )

    try:
        await callback.message.edit_reply_markup(
            reply_markup=None
        )
        await callback.message.reply(
            f"{decision_text}\n"
            f"🎫 Обращение: {ticket_number}\n"
            f"👮 Администратор: {callback.from_user.full_name}"
        )
    except Exception:
        logging.exception("Не удалось обновить сообщение")

    await callback.answer("Решение сохранено!")


# =====================================
# СТАТИСТИКА
# =====================================

@dp.message(Command("stats"))
async def stats(message: Message):
    if message.from_user.id not in ADMIN_IDS:
        await message.answer("⛔ Нет доступа.")
        return

    total, pending, accepted, rejected = ticket_stats()

    await message.answer(
        "📊 **СТАТИСТИКА TMHelpBot**\n\n"
        f"📩 Всего обращений: {total}\n"
        f"⏳ Ожидают рассмотрения: {pending}\n"
        f"✅ Принято: {accepted}\n"
        f"❌ Отклонено: {rejected}",
        parse_mode="Markdown"
    )


# =====================================
# ОТВЕТ ПОЛЬЗОВАТЕЛЮ
# =====================================

@dp.message(Command("reply"))
async def admin_reply(message: Message):
    if message.from_user.id not in ADMIN_IDS:
        await message.answer("⛔ Нет доступа.")
        return

    parts = message.text.split(maxsplit=2)

    if len(parts) < 3:
        await message.answer(
            "Использование:\n"
            "/reply TM-000001 Текст ответа"
        )
        return

    ticket_number = parts[1]
    answer_text = parts[2]

    try:
        ticket_id = int(ticket_number.replace("TM-", ""))
    except ValueError:
        await message.answer("❌ Неверный номер обращения.")
        return

    ticket = get_ticket(ticket_id)

    if not ticket:
        await message.answer("❌ Обращение не найдено.")
        return

    try:
        await bot.send_message(
            ticket["user_id"],
            "📩 **Ответ администрации**\n\n"
            f"{answer_text}\n\n"
            f"🎫 Обращение: `{ticket_number}`",
            parse_mode="Markdown"
        )

        await message.answer("✅ Ответ отправлен пользователю!")

    except Exception:
        logging.exception("Ошибка отправки ответа")
        await message.answer(
            "❌ Не удалось отправить ответ пользователю."
        )


# =====================================
# ОТМЕНА ОБРАЩЕНИЯ
# =====================================

@dp.message(Command("cancel"))
async def cancel(message: Message, state: FSMContext):
    await state.clear()

    await message.answer(
        "❌ Создание обращения отменено.",
        reply_markup=menu
    )


# =====================================
# ЗАПУСК
# =====================================

async def main():
    init_db()
    start_web()

    logging.info("TMHelpBot запущен!")

    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
