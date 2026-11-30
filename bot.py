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

ADMIN_IDS = [
    6521440750,
    8705699939,
    7346829772,
    8646925814,
    7624443296,
    6463544523,
    5642293471,
]

OWNER_ID = int(os.getenv("6521440750", "0"))

DB_PATH = os.getenv("DB_PATH", "tickets.db")
MOSCOW_TZ = ZoneInfo("Europe/Moscow")

IDEA_CATEGORY = "💡 Предложить улучшение ТМ"

if not TOKEN:
    raise ValueError("Не задан BOT_TOKEN!")

bot = Bot(token=TOKEN)
dp = Dispatcher(storage=MemoryStorage())

logging.basicConfig(level=logging.INFO)


def is_admin(user_id: int) -> bool:
    return user_id in ADMIN_IDS or (
        OWNER_ID != 0 and user_id == OWNER_ID
    )


# =====================================
# FLASK ДЛЯ RENDER
# =====================================

app = Flask(__name__)


@app.route("/")
def home():
    return "TMHelpBot is running!"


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

        db.execute("""
            CREATE TABLE IF NOT EXISTS ideas_weekly (
                user_id INTEGER PRIMARY KEY,
                username TEXT,
                accepted_count INTEGER NOT NULL DEFAULT 0
            )
        """)

        db.execute("""
            CREATE TABLE IF NOT EXISTS bot_settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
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
            datetime.now(MOSCOW_TZ).strftime("%d.%m.%Y %H:%M")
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
# НЕДЕЛЬНЫЙ РЕЙТИНГ ИДЕЙ
# =====================================

def add_accepted_idea(user_id, username):
    with db_connect() as db:
        db.execute("""
            INSERT INTO ideas_weekly (
                user_id,
                username,
                accepted_count
            )
            VALUES (?, ?, 1)

            ON CONFLICT(user_id)
            DO UPDATE SET
                username = excluded.username,
                accepted_count =
                ideas_weekly.accepted_count + 1
        """, (user_id, username))


def get_ideas_leaderboard():
    with db_connect() as db:
        return db.execute("""
            SELECT username, accepted_count
            FROM ideas_weekly
            ORDER BY accepted_count DESC
        """).fetchall()


# =====================================
# АВТОМАТИЧЕСКИЙ СБРОС ПО ВОСКРЕСЕНЬЯМ
# =====================================

def latest_sunday_reset(now=None):
    if now is None:
        now = datetime.now(MOSCOW_TZ)

    days_since_sunday = (now.weekday() + 1) % 7

    reset_time = (
        now - timedelta(days=days_since_sunday)
    ).replace(
        hour=23,
        minute=59,
        second=0,
        microsecond=0
    )

    if now < reset_time:
        reset_time -= timedelta(days=7)

    return reset_time


def reset_ideas_if_needed():
    current_reset = latest_sunday_reset()

    with db_connect() as db:
        row = db.execute(
            "SELECT value FROM bot_settings "
            "WHERE key = 'ideas_last_reset'"
        ).fetchone()

        if row is None:
            db.execute("""
                INSERT INTO bot_settings (key, value)
                VALUES ('ideas_last_reset', ?)
            """, (current_reset.isoformat(),))
            return

        last_reset = datetime.fromisoformat(row[0])

        if last_reset < current_reset:
            db.execute("DELETE FROM ideas_weekly")

            db.execute("""
                UPDATE bot_settings
                SET value = ?
                WHERE key = 'ideas_last_reset'
            """, (current_reset.isoformat(),))

            logging.info("Недельный рейтинг идей сброшен.")


async def weekly_reset_worker():
    while True:
        try:
            reset_ideas_if_needed()
        except Exception:
            logging.exception("Ошибка сброса рейтинга идей")

        await asyncio.sleep(30)


# =====================================
# КАТЕГОРИИ И ПРИЧИНЫ
# =====================================

CATEGORIES = [
    "🚫 Подозрение в читах",
    "⚠️ Жалоба на игрока",
    "🛡️ Жалоба на администрацию",
    "🏆 Жалоба на лиги",
    IDEA_CATEGORY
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
            ],
            [
                InlineKeyboardButton(
                    text="💬 Ответить",
                    callback_data=f"admin_reply:{ticket_id}"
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
    idea = State()


class AdminReply(StatesGroup):
    waiting_for_text = State()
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
        "❌ Действие отменено.\n\n"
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

    # ПЯТЫЙ ПУНКТ — ПРЕДЛОЖЕНИЕ ИДЕИ

    if category == IDEA_CATEGORY:
        await state.set_state(Complaint.idea)

        await message.answer(
            "💡 ПРЕДЛОЖИТЬ УЛУЧШЕНИЕ ТМ\n\n"
            "Опиши свою идею максимально понятно.\n\n"
            "📌 Если администрация примет идею, "
            "ты попадёшь в недельный рейтинг авторов.\n\n"
            "🥇 Победитель недели получит 15 Telegram Stars.\n\n"
            "📎 Доказательства прикреплять не нужно."
        )

        return

    # ОСТАЛЬНЫЕ ЧЕТЫРЕ ПУНКТА

    await state.set_state(Complaint.reason)

    await message.answer(
        f"{category}\n\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "📌 Выбери причину обращения:",
        reply_markup=reason_keyboard(category)
    )


# =====================================
# ВЫБОР ПРИЧИНЫ ЖАЛОБЫ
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
# ПОЛУЧЕНИЕ ИМЕНИ ИГРОКА / ЛИГИ
# =====================================

@dp.message(Complaint.target)
async def get_target(message: Message, state: FSMContext):
    if not message.text:
        await message.answer(
            "❌ Напиши название или ник текстом."
        )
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
# ОПИСАНИЕ ЖАЛОБЫ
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
# ПОЛУЧЕНИЕ ИДЕИ
# =====================================

@dp.message(Complaint.idea)
async def get_idea(message: Message, state: FSMContext):
    if not message.text:
        await message.answer(
            "❌ Опиши идею текстом."
        )
        return

    if len(message.text) < 10:
        await message.answer(
            "❌ Добавь подробностей (минимум 10 символов)."
        )
        return

    await state.update_data(
        reason="Предложение улучшения ТМ",
        target="—",
        description=message.text
    )

    await message.answer(
        "💡 Идея получена! Отправляю её администрации..."
    )

    await submit_ticket(state)


# =====================================
# ПОЛУЧЕНИЕ ДОКАЗАТЕЛЬСТВ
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
        # Внутренний ID нужен только для работы базы и кнопок.
        # Пользователям и администраторам он не показывается.

        ticket_id = save_ticket(data)

        report = (
            "📨 НОВОЕ ОБРАЩЕНИЕ\n"
            "━━━━━━━━━━━━━━━━━━\n\n"
            f"📂 Категория: {data['category']}\n"
            f"📌 Причина: {data['reason']}\n"
        )

        if data.get("target") and data["target"] != "—":
            report += (
                f"👤 Объект жалобы: {data['target']}\n"
            )

        report += (
            f"\n📝 Описание:\n{data['description']}\n\n"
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
                    caption="📎 Доказательство к обращению"
                )

            elif evidence_type == "video":
                await bot.send_video(
                    ADMIN_GROUP_ID,
                    file_id,
                    caption="📎 Доказательство к обращению"
                )

            else:
                await bot.send_document(
                    ADMIN_GROUP_ID,
                    file_id,
                    caption="📎 Доказательство к обращению"
                )

        # СООБЩЕНИЕ ПОЛЬЗОВАТЕЛЮ

        if data["category"] == IDEA_CATEGORY:
            confirmation = (
                "✅ ИДЕЯ ОТПРАВЛЕНА!\n\n"
                "Твоё предложение передано администрации ТМ.\n\n"
                "🟡 Статус: Ожидает рассмотрения\n\n"
                "Если идею примут, она будет засчитана "
                "в недельный рейтинг.\n\n"
                "🥇 Победитель недели получит 15 Telegram Stars."
            )

        else:
            confirmation = (
                "✅ ОБРАЩЕНИЕ ОТПРАВЛЕНО!\n\n"
                "Твоё обращение успешно передано администрации.\n\n"
                "🟡 Статус: Ожидает рассмотрения\n\n"
                "Когда администрация примет решение, "
                "ты получишь уведомление."
            )

        await bot.send_message(
            data["user_id"],
            confirmation,
            reply_markup=menu
        )

    except Exception:
        logging.exception("Ошибка отправки обращения")

        try:
            await bot.send_message(
                data["user_id"],
                "❌ Не удалось передать обращение.\n"
                "Попробуй ещё раз позже.",
                reply_markup=menu
            )

        except Exception:
            logging.exception(
                "Не удалось уведомить пользователя об ошибке"
            )

    finally:
        await state.clear()


# =====================================
# ОТВЕТ АДМИНИСТРАТОРА ЧЕРЕЗ КНОПКУ
# =====================================

@dp.callback_query(F.data.startswith("admin_reply:"))
async def start_admin_reply(
    callback: CallbackQuery,
    state: FSMContext
):
    if not is_admin(callback.from_user.id):
        await callback.answer(
            "⛔ У тебя нет доступа!",
            show_alert=True
        )
        return

    try:
        ticket_id = int(callback.data.split(":")[1])
    except (ValueError, IndexError):
        await callback.answer("Ошибка обращения")
        return

    ticket = get_ticket(ticket_id)

    if not ticket:
        await callback.answer(
            "Обращение не найдено.",
            show_alert=True
        )
        return

    await state.clear()
    await state.update_data(reply_ticket_id=ticket_id)
    await state.set_state(AdminReply.waiting_for_text)

    await callback.answer()

    await callback.message.answer(
        "💬 ОТВЕТ ИГРОКУ\n\n"
        "Напиши следующим сообщением текст ответа.\n\n"
        "Для отмены используй /cancel."
    )


@dp.message(AdminReply.waiting_for_text)
async def send_admin_reply(
    message: Message,
    state: FSMContext
):
    if not is_admin(message.from_user.id):
        return

    if message.chat.id != ADMIN_GROUP_ID:
        await message.answer(
            "Отправь ответ в административной группе."
        )
        return

    if not message.text:
        await message.answer(
            "❌ Ответ должен быть текстовым сообщением."
        )
        return

    reply_text = message.text.strip()

    if not reply_text:
        await message.answer("❌ Напиши текст ответа.")
        return

    data = await state.get_data()
    ticket_id = data.get("reply_ticket_id")

    if not ticket_id:
        await state.clear()
        await message.answer(
            "❌ Не удалось определить обращение. "
            "Нажми кнопку «Ответить» ещё раз."
        )
        return

    ticket = get_ticket(ticket_id)

    if not ticket:
        await state.clear()
        await message.answer("❌ Обращение не найдено.")
        return

    try:
        await bot.send_message(
            ticket["user_id"],
            "💬 ОТВЕТ АДМИНИСТРАЦИИ\n\n"
            f"👮 Администратор: {message.from_user.full_name}\n\n"
            f"📝 Ответ:\n{reply_text}\n\n"
            "⚽ TRANSFER MARKET SUPPORT"
        )

        await message.answer(
            "✅ Ответ успешно отправлен игроку."
        )

    except Exception:
        logging.exception("Ошибка ответа игроку")

        await message.answer(
            "❌ Не удалось отправить ответ. "
            "Возможно, игрок не запускал бота."
        )

    finally:
        await state.clear()
        # =====================================
# РЕШЕНИЕ АДМИНИСТРАТОРА
# =====================================

@dp.callback_query(F.data.startswith("decision:"))
async def admin_decision(callback: CallbackQuery):

    if not is_admin(callback.from_user.id):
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

    if decision not in ("accept", "reject"):
        await callback.answer("Неизвестное решение")
        return

    ticket = get_ticket(ticket_id)

    if not ticket:
        await callback.answer(
            "Обращение не найдено.",
            show_alert=True
        )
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

    is_idea = ticket["category"] == IDEA_CATEGORY

    # ЕСЛИ ИДЕЯ ИЛИ ЖАЛОБА ПРИНЯТА

    if decision == "accept":

        if is_idea:
            add_accepted_idea(
                ticket["user_id"],
                ticket["username"] or "Не указан"
            )

            result_text = "✅ ИДЕЯ ПРИНЯТА"

            user_text = (
                "✅ ТВОЯ ИДЕЯ ПРИНЯТА!\n\n"
                "Администрация ТМ одобрила твоё предложение.\n\n"
                "Оно засчитано в недельный рейтинг идей.\n\n"
                "🥇 Победитель недели получит 15 Telegram Stars.\n"
                "Удачи в рейтинге!"
            )

        else:
            result_text = "✅ ОБРАЩЕНИЕ ПРИНЯТО"

            user_text = (
                "✅ ТВОЁ ОБРАЩЕНИЕ ПРИНЯТО\n\n"
                "Администрация рассмотрела твоё обращение "
                "и приняла его.\n\n"
                "Спасибо за обращение в Transfer Market!"
            )

    # ЕСЛИ ИДЕЯ ИЛИ ЖАЛОБА ОТКЛОНЕНА

    else:

        if is_idea:
            result_text = "❌ ИДЕЯ ОТКЛОНЕНА"

            user_text = (
                "❌ ТВОЯ ИДЕЯ НЕ ПРИНЯТА\n\n"
                "Администрация рассмотрела предложение, "
                "но пока не одобрила его.\n\n"
                "Ты можешь отправить другую идею."
            )

        else:
            result_text = "❌ ОБРАЩЕНИЕ ОТКЛОНЕНО"

            user_text = (
                "❌ ТВОЁ ОБРАЩЕНИЕ ОТКЛОНЕНО\n\n"
                "Администрация рассмотрела твоё обращение, "
                "но не приняла его.\n\n"
                "Если у тебя есть дополнительные доказательства, "
                "ты можешь обратиться повторно."
            )

    # УВЕДОМЛЕНИЕ ПОЛЬЗОВАТЕЛЯ

    try:
        await bot.send_message(
            ticket["user_id"],
            user_text,
            reply_markup=menu
        )

    except Exception:
        logging.exception(
            "Не удалось уведомить заявителя"
        )

    # УБИРАЕМ КНОПКИ ПОСЛЕ РЕШЕНИЯ

    await callback.message.edit_reply_markup(
        reply_markup=None
    )

    await callback.message.answer(
        f"{result_text}\n\n"
        f"👮 Администратор: {callback.from_user.full_name}"
    )

    await callback.answer("Решение сохранено!")


# =====================================
# ОБЫЧНАЯ СТАТИСТИКА
# =====================================

@dp.message(Command("stats"))
async def stats(message: Message):

    if not is_admin(message.from_user.id):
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
# НЕДЕЛЬНЫЙ РЕЙТИНГ ИДЕЙ
# ТОЛЬКО ДЛЯ ВЛАДЕЛЬЦА
# КОМАНДА: /ideas
# =====================================

@dp.message(Command("ideas"))
@dp.message(Command("ideastats"))
async def ideas_stats(message: Message):

    if OWNER_ID == 0 or message.from_user.id != OWNER_ID:
        await message.answer(
            "⛔ Эта команда доступна только владельцу бота."
        )
        return

    rows = get_ideas_leaderboard()

    if not rows:
        await message.answer(
            "💡 НЕДЕЛЬНЫЙ РЕЙТИНГ ИДЕЙ\n"
            "━━━━━━━━━━━━━━━━━━\n\n"
            "Пока нет принятых идей за эту неделю.\n\n"
            "🥇 Награда за 1 место: 15 Telegram Stars\n"
            "🔄 Сброс: каждое воскресенье в 23:59 МСК."
        )
        return

    lines = []

    previous_count = None
    rank = 0

    for index, row in enumerate(rows, start=1):
        username, count = row

        if count != previous_count:
            rank = index
            previous_count = count

        shown_name = (
            f"@{username}"
            if username and username != "Не указан"
            else "Username не указан"
        )

        if rank == 1:
            medal = "🥇"
        elif rank == 2:
            medal = "🥈"
        elif rank == 3:
            medal = "🥉"
        else:
            medal = "▫️"

        if count == 1:
            word = "идея"
        elif 2 <= count <= 4:
            word = "идеи"
        else:
            word = "идей"

        lines.append(
            f"{medal} {rank}. {shown_name} — {count} {word}"
        )

    await message.answer(
        "💡 НЕДЕЛЬНЫЙ РЕЙТИНГ ИДЕЙ\n"
        "━━━━━━━━━━━━━━━━━━\n\n"
        + "\n".join(lines)
        + "\n\n🥇 Награда за 1 место: 15 Telegram Stars"
        + "\n🔄 Сброс: каждое воскресенье в 23:59 МСК."
        + "\n\nПри равенстве результатов несколько игроков "
        "могут занять первое место."
    )


# =====================================
# ЗАПУСК БОТА
# =====================================

async def main():

    init_db()

    reset_ideas_if_needed()

    start_web()

    asyncio.create_task(
        weekly_reset_worker()
    )

    print("TMHelpBot успешно запущен!")
    print("Рейтинг идей: сброс по воскресеньям в 23:59 МСК.")

    await dp.start_polling(
        bot,
        drop_pending_updates=True
    )


if __name__ == "__main__":
    asyncio.run(main())
