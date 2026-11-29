
import asyncio
import logging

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

TOKEN = "9029796903:AAGeN_oN4BF7TdER89hYxnPC41HUhXeZdY0"

ADMIN_GROUP_ID = -1004499808141

# ID всех администраторов
ADMIN_IDS = [
    6521440750,
    8705699939,
    7346829772,
    8646925814,
    7624443296,
    6463544523,
    5642293471,
]

bot = Bot(token=TOKEN)
dp = Dispatcher(storage=MemoryStorage())


# =====================================
# ГЛАВНОЕ МЕНЮ
# =====================================

menu = ReplyKeyboardMarkup(
    keyboard=[
        [KeyboardButton(text="🚫 Подозрение в читах")],
        [KeyboardButton(text="⚠️ Жалоба на игрока")],
        [KeyboardButton(text="🛡️ Жалоба на администрацию")]
    ],
    resize_keyboard=True
)


# =====================================
# ПРИЧИНЫ ЖАЛОБ
# =====================================

reasons = {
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
        "Другое"
    ]
}


# =====================================
# СОСТОЯНИЯ
# =====================================

class Complaint(StatesGroup):
    reason = State()
    player = State()
    description = State()


# =====================================
# КЛАВИАТУРА ПРИЧИН
# =====================================

def reason_keyboard(category):
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=reason,
                    callback_data=f"reason:{i}"
                )
            ]
            for i, reason in enumerate(reasons[category])
        ]
    )


# =====================================
# СТАРТ
# =====================================

@dp.message(CommandStart())
async def start(message: Message, state: FSMContext):
    await state.clear()

    await message.answer(
        "👋 Добро пожаловать в TMHelpBot!\n\n"
        "🛡️ Официальная система жалоб Transfer Market.\n\n"
        "Выбери нужный раздел:",
        reply_markup=menu
    )


# =====================================
# ОТМЕНА
# =====================================

@dp.message(Command("cancel"))
async def cancel(message: Message, state: FSMContext):
    await state.clear()

    await message.answer(
        "❌ Подача жалобы отменена.",
        reply_markup=menu
    )


# =====================================
# ПОДОЗРЕНИЕ В ЧИТАХ
# =====================================

@dp.message(F.text == "🚫 Подозрение в читах")
async def cheat_complaint(message: Message, state: FSMContext):
    await state.clear()

    await state.update_data(
        category="🚫 Подозрение в читах",
        reason="Подозрение в использовании читов"
    )

    await state.set_state(Complaint.player)

    await message.answer(
        "🚫 ЖАЛОБА НА ЧИТЫ\n\n"
        "Напиши Roblox Username игрока, "
        "который подозревается в использовании читов."
    )


# =====================================
# ЖАЛОБЫ НА ИГРОКА И АДМИНИСТРАЦИЮ
# =====================================

@dp.message(F.text.in_(list(reasons.keys())))
async def choose_category(message: Message, state: FSMContext):
    await state.clear()

    category = message.text

    await state.update_data(category=category)
    await state.set_state(Complaint.reason)

    await message.answer(
        f"{category}\n\n"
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

    if category not in reasons:
        await callback.answer(
            "Начни заново через /start",
            show_alert=True
        )
        await state.clear()
        return

    try:
        index = int(callback.data.split(":")[1])
        reason = reasons[category][index]
    except (ValueError, IndexError):
        await callback.answer("Ошибка выбора")
        return

    await state.update_data(reason=reason)
    await state.set_state(Complaint.player)

    await callback.answer()

    await callback.message.answer(
        "👤 Напиши Roblox Username игрока, "
        "на которого подаёшь жалобу."
    )


# =====================================
# ПОЛУЧЕНИЕ НИКА
# =====================================

@dp.message(Complaint.player)
async def get_player(message: Message, state: FSMContext):
    if not message.text:
        await message.answer("Пожалуйста, напиши ник текстом.")
        return

    await state.update_data(player=message.text)

    await state.set_state(Complaint.description)

    await message.answer(
        "📝 Теперь подробно опиши ситуацию.\n\n"
        "Расскажи, что произошло и почему ты "
        "подаёшь жалобу."
    )


# =====================================
# ПОЛУЧЕНИЕ ОПИСАНИЯ И ОТПРАВКА
# =====================================

@dp.message(Complaint.description)
async def get_description(message: Message, state: FSMContext):
    if not message.text:
        await message.answer("Пожалуйста, опиши ситуацию текстом.")
        return

    data = await state.get_data()

    username = (
        f"@{message.from_user.username}"
        if message.from_user.username
        else "Не указан"
    )

    report = (
        "🚨 НОВАЯ ЖАЛОБА\n"
        "━━━━━━━━━━━━━━━━━━\n\n"
        f"📂 Категория: {data['category']}\n"
        f"📌 Причина: {data['reason']}\n"
        f"👤 Нарушитель: {data['player']}\n"
        f"📝 Описание: {message.text}\n\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"👤 Отправитель: {username}\n"
        f"🆔 Telegram ID: {message.from_user.id}"
    )

    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✅ Принять",
                    callback_data="accept"
                ),
                InlineKeyboardButton(
                    text="❌ Отклонить",
                    callback_data="reject"
                )
            ]
        ]
    )

    try:
        await bot.send_message(
            ADMIN_GROUP_ID,
            report,
            reply_markup=keyboard
        )

    except Exception:
        logging.exception("Ошибка отправки жалобы")

        await message.answer(
            "❌ Не удалось отправить заявку.\n"
            "Попробуй немного позже.",
            reply_markup=menu
        )

        await state.clear()
        return

    await message.answer(
        "✅ Спасибо за обращение!\n\n"
        "Ваша заявка успешно отправлена администрации "
        "Transfer Market.\n\n"
        "Она будет рассмотрена в ближайшее время.\n\n"
        "Благодарим за помощь проекту! ❤️",
        reply_markup=menu
    )

    await state.clear()


# =====================================
# ПРИНЯТИЕ И ОТКЛОНЕНИЕ ЖАЛОБ
# =====================================

@dp.callback_query(F.data.in_(["accept", "reject"]))
async def admin_decision(callback: CallbackQuery):

    if callback.from_user.id not in ADMIN_IDS:
        await callback.answer(
            "⛔ У тебя нет доступа!",
            show_alert=True
        )
        return

    result = (
        "✅ ЖАЛОБА ПРИНЯТА"
        if callback.data == "accept"
        else "❌ ЖАЛОБА ОТКЛОНЕНА"
    )

    await callback.message.edit_reply_markup(
        reply_markup=None
    )

    await callback.message.answer(
        f"{result}\n\n"
        f"Администратор: {callback.from_user.full_name}"
    )

    await callback.answer("Решение сохранено!")


# =====================================
# ЗАПУСК БОТА
# =====================================

async def main():
    logging.basicConfig(level=logging.INFO)

    print("TMHelpBot успешно запущен!")

    await dp.start_polling(
        bot,
        drop_pending_updates=True
    )


if __name__ == "__main__":
    asyncio.run(main())
