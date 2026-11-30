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
# ПРИВЕТСТВИЕ
# =====================================

@dp.message(CommandStart())
async def start(message: Message, state: FSMContext):
    await state.clear()

    await message.answer(
        "👋 НА СВЯЗИ TM SUPPORT!\n\n"
        "Что-то пошло не так? Не получается решить "
        "проблему самостоятельно?\n\n"
        "Не переживай — расскажи нам о ситуации, "
        "а команда Transfer Market займётся её рассмотрением.\n\n"
        "👇 Выбери категорию обращения в меню ниже.\n\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "⚽ TRANSFER MARKET\n"
        "🛡️ SUPPORT SERVICE",
        reply_markup=menu
    )


# =====================================
# ОТМЕНА
# =====================================

@dp.message(Command("cancel"))
async def cancel(message: Message, state: FSMContext):
    await state.clear()

    await message.answer(
        "❌ Подача обращения отменена.\n\n"
        "Ты можешь начать заново в любое время.",
        reply_markup=menu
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
        user_id=message.from_user.id,
        username=message.from_user.username or "Не указан",
        full_name=message.from_user.full_name
    )

    # ПЯТЫЙ ПУНКТ — ПРЕДЛОЖЕНИЕ ПО ТМ
    if category == "💡 Предложить улучшение ТМ":
        await state.update_data(
            reason="Предложение по улучшению ТМ",
            target="Не требуется",
            evidence_type=None,
            evidence_file_id=None
        )

        await state.set_state(Complaint.description)

        await message.answer(
            "💡 ПРЕДЛОЖЕНИЕ ПО УЛУЧШЕНИЮ ТМ\n\n"
            "━━━━━━━━━━━━━━━━━━\n\n"
            "Расскажи, какую идею или нововведение "
            "ты предлагаешь для Transfer Market.\n\n"
            "Опиши подробно, как должна работать твоя идея "
            "и чем она будет полезна.\n\n"
            "📌 Доказательства не требуются!"
        )
        return

    await state.set_state(Complaint.reason)

    await message.answer(
        f"{category}\n\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "📌 Выбери причину обращения:",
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
        await callback.answer(
            "Начни заново через /start",
            show_alert=True
        )
        await state.clear()
        return

    try:
        index = int(callback.data.split(":")[1])
        reason = REASONS[category][index]
    except (ValueError, IndexError):
        await callback.answer("Ошибка выбора")
        return

    await state.update_data(reason=reason)
    await state.set_state(Complaint.target)

    await callback.answer()

    await callback.message.answer(
        f"👤 Укажи {TARGET_LABELS[category]}.\n\n"
        "Напиши название или ник текстом."
    )


# =====================================
# ПОЛУЧЕНИЕ ИМЕНИ НАРУШИТЕЛЯ / ЛИГИ
# =====================================

@dp.message(Complaint.target)
async def get_target(message: Message, state: FSMContext):
    if not message.text:
        await message.answer("❌ Напиши название или ник текстом.")
        return

    if len(message.text) > 100:
        await message.answer(
            "❌ Слишком длинное название. Максимум 100 символов."
        )
        return

    await state.update_data(target=message.text)
    await state.set_state(Complaint.description)

    await message.answer(
        "📝 Теперь подробно опиши ситуацию.\n\n"
        "Расскажи, что произошло, когда это случилось "
        "и почему ты обращаешься к администрации."
    )


# =====================================
# ОПИСАНИЕ СИТУАЦИИ / ИДЕИ
# =====================================

@dp.message(Complaint.description)
async def get_description(message: Message, state: FSMContext):
    if not message.text:
        await message.answer(
            "❌ Пожалуйста, напиши описание текстом."
        )
        return

    if len(message.text) < 10:
        await message.answer(
            "❌ Добавь немного подробностей (минимум 10 символов)."
        )
        return

    await state.update_data(description=message.text)

    data = await state.get_data()

    # ИДЕЯ ПО ТМ ОТПРАВЛЯЕТСЯ СРАЗУ
    if data.get("category") == "💡 Предложить улучшение ТМ":
        await state.update_data(
            evidence_type=None,
            evidence_file_id=None
        )

        await message.answer(
            "💡 Спасибо за идею!\n\n"
            "Отправляю твоё предложение администрации..."
        )

        await submit_ticket(state)
        return

    # ДЛЯ ОСТАЛЬНЫХ КАТЕГОРИЙ ДОКАЗАТЕЛЬСТВА ОСТАЮТСЯ
    await state.set_state(Complaint.evidence)

    await message.answer(
        "📎 ДОКАЗАТЕЛЬСТВА\n\n"
        "Если у тебя есть скриншоты, видео или документы, "
        "отправь их следующим сообщением.\n\n"
        "Если доказательств нет, нажми кнопку «Пропустить».\n\n"
        "⚠️ Отправляется один файл.",
        reply_markup=evidence_keyboard()
    )


# =====================================
# СОХРАНЕНИЕ ДОКАЗАТЕЛЬСТВ
# =====================================

@dp.message(
    Complaint.evidence,
    F.photo | F.video | F.document
)
async def get_evidence(message: Message, state: FSMContext):

    if message.photo:
        evidence_type = "photo"
        file_id = message.photo[-1].file_id

    elif message.video:
        evidence_type = "video"
        file_id = message.video.file_id

    else:
        evidence_type = "document"
        file_id = message.document.file_id

    await state.update_data(
        evidence_type=evidence_type,
        evidence_file_id=file_id
    )

    await message.answer(
        "📎 Доказательство получено! Отправляю обращение..."
    )

    await submit_ticket(state)


# =====================================
# ПРОПУСК ДОКАЗАТЕЛЬСТВ
# =====================================

@dp.callback_query(F.data == "evidence:skip")
async def skip_evidence(callback: CallbackQuery, state: FSMContext):
    if await state.get_state() != Complaint.evidence.state:
        await callback.answer(
            "Обращение уже завершено.",
            show_alert=True
        )
        return

    await callback.answer("Отправляем обращение!")

    await submit_ticket(state)


# =====================================
# СОЗДАНИЕ И ОТПРАВКА ОБРАЩЕНИЯ
# =====================================

async def submit_ticket(state: FSMContext):

    data = await state.get_data()

    if not data.get("user_id"):
        await state.clear()
        return

    try:
        ticket_id = save_ticket(data)
        ticket_number = f"TM-{ticket_id:06d}"

        is_idea = (
            data["category"] == "💡 Предложить улучшение ТМ"
        )

        if is_idea:
            report = (
                "💡 НОВОЕ ПРЕДЛОЖЕНИЕ ПО ТМ\n"
                "━━━━━━━━━━━━━━━━━━\n\n"
                f"🎫 Номер: {ticket_number}\n"
                f"📂 Категория: {data['category']}\n"
                f"📌 Тема: {data['reason']}\n\n"
                f"📝 Идея:\n{data['description']}\n\n"
                "━━━━━━━━━━━━━━━━━━\n"
                f"📱 Username: @{data['username']}\n\n"
                "🟡 Статус: ОЖИДАЕТ РАССМОТРЕНИЯ"
            )

        else:
            report = (
                "🚨 НОВОЕ ОБРАЩЕНИЕ\n"
                "━━━━━━━━━━━━━━━━━━\n\n"
                f"🎫 Номер: {ticket_number}\n"
                f"📂 Категория: {data['category']}\n"
                f"📌 Причина: {data['reason']}\n"
                f"👤 Объект жалобы: {data['target']}\n\n"
                f"📝 Описание:\n{data['description']}\n\n"
                "━━━━━━━━━━━━━━━━━━\n"
                f"📱 Username: @{data['username']}\n"
                f"📎 Доказательства: "
                f"{'Есть' if data.get('evidence_file_id') else 'Нет'}\n\n"
                "🟡 Статус: ОЖИДАЕТ РАССМОТРЕНИЯ"
            )

        await bot.send_message(
            ADMIN_GROUP_ID,
            report,
            reply_markup=admin_keyboard(ticket_id)
        )

        # ОТПРАВКА ДОКАЗАТЕЛЬСТВ, ЕСЛИ ОНИ ЕСТЬ
        if data.get("evidence_file_id"):
            file_id = data["evidence_file_id"]
            evidence_type = data["evidence_type"]

            if evidence_type == "photo":
                await bot.send_photo(
                    ADMIN_GROUP_ID,
                    file_id,
                    caption=f"📎 Доказательство к {ticket_number}"
                )

            elif evidence_type == "video":
                await bot.send_video(
                    ADMIN_GROUP_ID,
                    file_id,
                    caption=f"📎 Доказательство к {ticket_number}"
                )

            else:
                await bot.send_document(
                    ADMIN_GROUP_ID,
                    file_id,
                    caption=f"📎 Доказательство к {ticket_number}"
                )

        # СООБЩЕНИЕ ПОЛЬЗОВАТЕЛЮ
        if is_idea:
            user_text = (
                "💡 ПРЕДЛОЖЕНИЕ ОТПРАВЛЕНО!\n\n"
                "Спасибо за твою идею!\n"
                "Твоё предложение передано администрации "
                "Transfer Market на рассмотрение.\n\n"
                f"🎫 Номер обращения: {ticket_number}\n"
                "🟡 Статус: Ожидает рассмотрения\n\n"
                "Когда администрация примет решение, "
                "ты получишь уведомление.\n\n"
                "⚽ Спасибо за помощь в развитии ТМ!"
            )
        else:
            user_text = (
                "✅ ОБРАЩЕНИЕ ОТПРАВЛЕНО!\n\n"
                "Твоя жалоба успешно передана администрации.\n\n"
                f"🎫 Номер обращения: {ticket_number}\n"
                "🟡 Статус: Ожидает рассмотрения\n\n"
                "Когда администрация примет решение, "
                "ты получишь уведомление.\n\n"
                "⚽ Спасибо за помощь Transfer Market!"
            )

        await bot.send_message(
            data["user_id"],
            user_text,
            reply_markup=menu
        )

    except Exception:
        logging.exception("Ошибка отправки обращения")

        await bot.send_message(
            data["user_id"],
            "❌ Не удалось передать обращение.\n"
            "Попробуй ещё раз позже.",
            reply_markup=menu
        )

    finally:
        await state.clear()


# =====================================
# РЕШЕНИЕ АДМИНИСТРАТОРА
# =====================================

@dp.callback_query(F.data.startswith("decision:"))
async def admin_decision(callback: CallbackQuery):

    if callback.from_user.id not in ADMIN_IDS:
        await callback.answer(
            "⛔ У тебя нет доступа!",
            show_alert=True
        )
        return

    try:
        _, decision, ticket_id = callback.data.split(":")
        ticket_id = int(ticket_id)
    except (ValueError, TypeError):
        await callback.answer("Ошибка обращения")
        return

    ticket = get_ticket(ticket_id)

    if not ticket:
        await callback.answer(
            "Обращение не найдено.",
            show_alert=True
        )
        return

    if decision not in ("accept", "reject"):
        await callback.answer("Неизвестное решение.")
        return

    status = "accepted" if decision == "accept" else "rejected"

    result = change_ticket_status(
        ticket_id,
        status,
        callback.from_user.id
    )

    if not result:
        await callback.answer(
            "Это обращение уже рассмотрено.",
            show_alert=True
        )
        return

    ticket_number = f"TM-{ticket_id:06d}"

    is_idea = (
        ticket["category"] == "💡 Предложить улучшение ТМ"
    )

    if is_idea:
        if decision == "accept":
            result_text = "✅ ПРЕДЛОЖЕНИЕ ПРИНЯТО"

            user_text = (
                "✅ ТВОЁ ПРЕДЛОЖЕНИЕ ПРИНЯТО!\n\n"
                "Администрация Transfer Market одобрила твою идею.\n\n"
                f"🎫 Номер: {ticket_number}\n\n"
                "Спасибо за помощь в развитии ТМ!"
            )
        else:
            result_text = "❌ ПРЕДЛОЖЕНИЕ ОТКЛОНЕНО"

            user_text = (
                "❌ ТВОЁ ПРЕДЛОЖЕНИЕ НЕ ПРИНЯТО\n\n"
                "К сожалению, администрация Transfer Market "
                "не одобрила твою идею.\n\n"
                f"🎫 Номер: {ticket_number}\n\n"
                "Спасибо за то, что предложил улучшение!"
            )

    else:
        if decision == "accept":
            result_text = "✅ ЖАЛОБА ПРИНЯТА"

            user_text = (
                "✅ ТВОЁ ОБРАЩЕНИЕ ПРИНЯТО\n\n"
                f"🎫 Номер: {ticket_number}\n\n"
                "Администрация рассмотрела твою жалобу "
                "и приняла её.\n\n"
                "Спасибо за обращение в Transfer Market!"
            )
        else:
            result_text = "❌ ЖАЛОБА ОТКЛОНЕНА"

            user_text = (
                "❌ ТВОЁ ОБРАЩЕНИЕ ОТКЛОНЕНО\n\n"
                f"🎫 Номер: {ticket_number}\n\n"
                "Администрация рассмотрела твою жалобу, "
                "но не приняла её.\n\n"
                "Если у тебя есть дополнительные доказательства, "
                "ты можешь обратиться повторно."
            )

    try:
        await bot.send_message(
            ticket["user_id"],
            user_text,
            reply_markup=menu
        )
    except Exception:
        logging.exception("Не удалось уведомить заявителя")

    await callback.message.edit_reply_markup(
        reply_markup=None
    )

    await callback.message.answer(
        f"{result_text}\n\n"
        f"🎫 Номер: {ticket_number}\n"
        f"👮 Администратор: {callback.from_user.full_name}"
    )

    await callback.answer("Решение сохранено!")


# =====================================
# СТАТИСТИКА АДМИНИСТРАЦИИ
# =====================================

@dp.message(Command("stats"))
async def stats(message: Message):

    if message.from_user.id not in ADMIN_IDS:
        return

    total, pending, accepted, rejected = ticket_stats()

    await message.answer(
        "📊 СТАТИСТИКА TM SUPPORT\n"
        "━━━━━━━━━━━━━━━━━━\n\n"
        f"📨 Всего обращений: {total}\n"
        f"🟡 Ожидают: {pending}\n"
        f"🟢 Приняты: {accepted}\n"
        f"🔴 Отклонены: {rejected}\n\n"
        "⚽ TRANSFER MARKET"
    )


# =====================================
# ОТВЕТ АДМИНИСТРАТОРА
# =====================================

@dp.message(Command("reply"))
async def admin_reply(message: Message):

    if message.from_user.id not in ADMIN_IDS:
        await message.answer("⛔ Нет доступа.")
        return

    parts = message.text.split(maxsplit=2)

    if len(parts) < 3:
        await message.answer(
            "📝 Формат команды:\n\n"
            "/reply TM-000001 Текст ответа"
        )
        return

    ticket_number = parts[1].upper()
    reply_text = parts[2]

    if not ticket_number.startswith("TM-"):
        await message.answer("❌ Неверный номер обращения.")
        return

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
            "💬 ОТВЕТ АДМИНИСТРАЦИИ\n\n"
            f"🎫 Обращение: {ticket_number}\n\n"
            f"📝 Ответ:\n{reply_text}\n\n"
            "⚽ TRANSFER MARKET SUPPORT"
        )

        await message.answer(
            f"✅ Ответ отправлен заявителю {ticket_number}!"
        )

    except Exception:
        logging.exception("Ошибка ответа игроку")

        await message.answer(
            "❌ Не удалось отправить ответ. "
            "Возможно, игрок не запускал бота."
        )


# =====================================
# ЗАПУСК
# =====================================

async def main():
    init_db()
    start_web()

    print("TMHelpBot 2.0 успешно запущен!")

    await dp.start_polling(
        bot,
        drop_pending_updates=True
    )


if __name__ == "__main__":
    asyncio.run(main())
