
import asyncio
import logging
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart, Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    Message, CallbackQuery,
    ReplyKeyboardMarkup, KeyboardButton,
    InlineKeyboardMarkup, InlineKeyboardButton
)

# =====================================
# НАСТРОЙКИ
# =====================================

TOKEN = "9160030267:AAE9cv4OB8yEVSEN3WJERCilWgVJ0oFfTT8"
ADMIN_GROUP_ID = -1004499808141
OWNER_ID = 6521440750

MOSCOW = ZoneInfo("Europe/Moscow")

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
        "🛡️ Система жалоб Transfer Market.\n\n"
        "Выбери, на кого хочешь подать жалобу:",
        reply_markup=menu
    )


# =====================================
# ОТМЕНА
# =====================================

@dp.message(Command("cancel"))
async def cancel(message: Message, state: FSMContext):
    await state.clear()

    await message.answer(
        "❌ Жалоба отменена.",
        reply_markup=menu
    )


# =====================================
# ПОДОЗРЕНИЕ В ЧИТАХ
# =====================================

@dp.message(F.text == "🚫 Подозрение в читах")
async def cheat_complaint(message: Message, state: FSMContext):
    await state.clear()

    await state.update_data(
        category="🚫 Подозрение в читах"
    )

    await state.set_state(Complaint.player)

    await message.answer(
        "🚫 ЖАЛОБА НА ЧИТЫ\n\n"
        "Напиши Roblox Username игрока, "
        "который подозревается в использовании читов."
    )


# =====================================
# ЖАЛОБЫ НА ИГРОКОВ И АДМИНИСТРАЦИЮ
# =====================================

@dp.message(F.text.in_(list(reasons.keys())))
async def choose_category(message: Message, state: FSMContext):
    await state.clear()

    category = message.text

    await state.update_data(category=category)

    await message.answer(
        f"{category}\n\nВыбери причину жалобы:",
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

    await callback.answer()
    await callback.message.answer(
        "👤 Напиши Roblox Username нарушителя."
    )

    await state.set_state(Complaint.player)


# =====================================
# ПОЛУЧЕНИЕ НИКА
# =====================================

@dp.message(Complaint.player)
async def get_player(message: Message, state: FSMContext):
    if not message.text:
        await message.answer("Напиши ник текстом.")
        return

    await state.update_data(player=message.text)

    await message.answer(
        "📝 Теперь подробно опиши ситуацию.\n\n"
        "Напиши, что именно произошло."
    )

    await state.set_state(Complaint.description)


# =====================================
# ПОЛУЧЕНИЕ ОПИСАНИЯ И ОТПРАВКА
# =====================================

@dp.message(Complaint.description)
async def get_description(message: Message, state: FSMContext):
    if not message.text:
        await message.answer("Напиши описание текстом.")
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
        f"📌 Причина: {data.get('reason', 'Не выбрана')}\n"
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
            "❌ Не удалось отправить жалобу. Попробуй позже.",
            reply_markup=menu
        )

        await state.clear()
        return

    await message.answer(
        "✅ ТВОЯ ЖАЛОБА ОТПРАВЛЕНА!\n\n"
        "Администрация Transfer Market рассмотрит её.\n\n"
        "Спасибо за обращение! ❤️",
        reply_markup=menu
    )

    await state.clear()


# =====================================
# РЕШЕНИЕ АДМИНИСТРАЦИИ
# =====================================

@dp.callback_query(F.data.in_(["accept", "reject"]))
async def admin_decision(callback: CallbackQuery):

    if callback.from_user.id != OWNER_ID:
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

    await callback.message.answer(result)
    await callback.answer("Готово!")


# =====================================
# РАСПИСАНИЕ 07:00 - 00:00 МСК
# =====================================

async def main():
    logging.basicConfig(level=logging.INFO)

    while True:
        now = datetime.now(MOSCOW)

        if now.hour < 7:
            target = now.replace(
                hour=7,
                minute=0,
                second=0,
                microsecond=0
            )

            await asyncio.sleep(
                (target - now).total_seconds()
            )

        polling = asyncio.create_task(
            dp.start_polling(
                bot,
                drop_pending_updates=True
            )
        )

        now = datetime.now(MOSCOW)

        midnight = (
            now + timedelta(days=1)
        ).replace(
            hour=0,
            minute=0,
            second=0,
            microsecond=0
        )

        await asyncio.sleep(
            (midnight - now).total_seconds()
        )

        await dp.stop_polling()
        await polling


if __name__ == "__main__":
    asyncio.run(main())
