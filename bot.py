
import asyncio
import logging
from datetime import datetime, time, timedelta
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

# ========== НАСТРОЙКИ ==========

TOKEN = "9160030267:AAE9cv4OB8yEVSEN3WJERCilWgVJ0oFfTT8"
ADMIN_GROUP_ID = -1004499808141
OWNER_ID = 6521440750

MOSCOW = ZoneInfo("Europe/Moscow")

bot = Bot(token=TOKEN)
dp = Dispatcher(storage=MemoryStorage())

# ========== МЕНЮ ==========

menu = ReplyKeyboardMarkup(
    keyboard=[
        [KeyboardButton(text="🚫 Жалоба на читы")],
        [KeyboardButton(text="⚠️ Жалоба на игрока")],
        [KeyboardButton(text="🛡️ Жалоба на администрацию")]
    ],
    resize_keyboard=True
)

reasons = {
    "🚫 Жалоба на читы": [
        "Speed Hack", "Fly Hack",
        "Auto Farm", "Другие читы"
    ],
    "⚠️ Жалоба на игрока": [
        "Обман / скам", "Оскорбления",
        "Мошенничество при обмене",
        "Нарушение правил", "Другое"
    ],
    "🛡️ Жалоба на администрацию": [
        "Несправедливый бан",
        "Злоупотребление полномочиями",
        "Оскорбления",
        "Предвзятое отношение",
        "Другое"
    ]
}

class Complaint(StatesGroup):
    reason = State()
    player = State()
    description = State()
    evidence = State()


def reason_keyboard(category):
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(
                text=reason,
                callback_data=f"reason:{i}"
            )]
            for i, reason in enumerate(reasons[category])
        ]
    )


# ========== СТАРТ ==========

@dp.message(CommandStart())
async def start(message: Message, state: FSMContext):
    await state.clear()
    await message.answer(
        "👋 Добро пожаловать в TMHelpBot!\n\n"
        "Официальная система жалоб Transfer Market.\n\n"
        "Выбери категорию:",
        reply_markup=menu
    )


@dp.message(Command("cancel"))
async def cancel(message: Message, state: FSMContext):
    await state.clear()
    await message.answer(
        "❌ Жалоба отменена.",
        reply_markup=menu
    )


# ========== ВЫБОР КАТЕГОРИИ ==========

@dp.message(F.text.in_(list(reasons.keys())))
async def choose_category(message: Message, state: FSMContext):
    await state.clear()
    category = message.text

    await state.update_data(category=category)
    await state.set_state(Complaint.reason)

    await message.answer(
        "Выбери причину жалобы:",
        reply_markup=reason_keyboard(category)
    )


@dp.callback_query(F.data.startswith("reason:"))
async def choose_reason(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    category = data.get("category")

    if category not in reasons:
        await callback.answer("Начни заново через /start", show_alert=True)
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
        "👤 Напиши Roblox Username нарушителя."
    )


# ========== НИК ИГРОКА ==========

@dp.message(Complaint.player)
async def get_player(message: Message, state: FSMContext):
    if not message.text:
        await message.answer("Отправь ник текстом.")
        return

    await state.update_data(player=message.text)
    await state.set_state(Complaint.description)

    await message.answer("📝 Опиши подробно, что произошло.")


# ========== ОПИСАНИЕ ==========

@dp.message(Complaint.description)
async def get_description(message: Message, state: FSMContext):
    if not message.text:
        await message.answer("Отправь описание текстом.")
        return

    await state.update_data(description=message.text)
    await state.set_state(Complaint.evidence)

    await message.answer(
        "📎 Отправь фото, видео, файл или ссылку.\n\n"
        "Если доказательств нет, напиши «Нет»."
    )


# ========== ДОКАЗАТЕЛЬСТВА ==========

@dp.message(Complaint.evidence)
async def get_evidence(message: Message, state: FSMContext):
    if message.text:
        evidence = message.text
    elif message.photo:
        evidence = "Фото приложено"
    elif message.video:
        evidence = "Видео приложено"
    elif message.document:
        evidence = "Файл приложен"
    else:
        await message.answer("Отправь фото, видео, файл или текст.")
        return

    data = await state.get_data()

    username = (
        f"@{message.from_user.username}"
        if message.from_user.username else "Не указан"
    )

    report = (
        "🚨 НОВАЯ ЖАЛОБА\n"
        "━━━━━━━━━━━━━━━━\n\n"
        f"📂 Категория: {data['category']}\n"
        f"📌 Причина: {data['reason']}\n"
        f"👤 Нарушитель: {data['player']}\n"
        f"📝 Описание: {data['description']}\n"
        f"📎 Доказательства: {evidence}\n\n"
        "━━━━━━━━━━━━━━━━\n"
        f"👤 Отправитель: {username}\n"
        f"🆔 Telegram ID: {message.from_user.id}"
    )

    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[[
            InlineKeyboardButton(
                text="✅ Принять",
                callback_data="accept"
            ),
            InlineKeyboardButton(
                text="❌ Отклонить",
                callback_data="reject"
            )
        ]]
    )

    try:
        await bot.send_message(
            ADMIN_GROUP_ID, report,
            reply_markup=keyboard
        )

        if message.photo:
            await bot.send_photo(
                ADMIN_GROUP_ID,
                message.photo[-1].file_id
            )
        elif message.video:
            await bot.send_video(
                ADMIN_GROUP_ID,
                message.video.file_id
            )
        elif message.document:
            await bot.send_document(
                ADMIN_GROUP_ID,
                message.document.file_id
            )

    except Exception:
        logging.exception("Ошибка отправки")
        await message.answer("❌ Ошибка отправки жалобы.")
        await state.clear()
        return

    await message.answer(
        "✅ Жалоба отправлена администрации!\n"
        "Спасибо за помощь Transfer Market ❤️",
        reply_markup=menu
    )

    await state.clear()


# ========== РЕШЕНИЕ АДМИНИСТРАЦИИ ==========

@dp.callback_query(F.data.in_(["accept", "reject"]))
async def admin_decision(callback: CallbackQuery):
    if callback.from_user.id != OWNER_ID:
        await callback.answer("⛔ Нет доступа!", show_alert=True)
        return

    result = (
        "✅ ЖАЛОБА ПРИНЯТА"
        if callback.data == "accept"
        else "❌ ЖАЛОБА ОТКЛОНЕНА"
    )

    await callback.message.edit_reply_markup(reply_markup=None)
    await callback.message.answer(result)
    await callback.answer("Готово!")


# ========== РАСПИСАНИЕ ==========

async def main():
    logging.basicConfig(level=logging.INFO)

    while True:
        now = datetime.now(MOSCOW)

        if now.hour < 7:
            target = now.replace(
                hour=7, minute=0, second=0, microsecond=0
            )
            await asyncio.sleep((target - now).total_seconds())

        polling = asyncio.create_task(
            dp.start_polling(bot, drop_pending_updates=True)
        )

        now = datetime.now(MOSCOW)
        midnight = (now + timedelta(days=1)).replace(
            hour=0, minute=0, second=0, microsecond=0
        )

        await asyncio.sleep((midnight - now).total_seconds())

        await dp.stop_polling()
        await polling


if __name__ == "__main__":
    asyncio.run(main())
