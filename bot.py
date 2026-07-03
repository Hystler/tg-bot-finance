from __future__ import annotations

import asyncio
import logging
import os
import sqlite3
import uuid
from dataclasses import dataclass
from html import escape

from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandStart
from aiogram.types import BotCommand, CallbackQuery, Message
from dotenv import load_dotenv

from database import Database
from keyboards import CATEGORIES, category_keyboard


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger(__name__)

router = Router()
database: Database


@dataclass(frozen=True, slots=True)
class PendingExpense:
    telegram_user_id: int
    username: str | None
    title: str
    amount: int


pending_expenses: dict[str, PendingExpense] = {}

START_TEXT = (
    "Привет! Я помогу вести учёт личных расходов.\n\n"
    "Напиши расход в формате:\n"
    "<code>кофе 300</code>\n\n"
    "Название может состоять из нескольких слов, а сумма должна быть "
    "последним целым числом."
)

HELP_TEXT = (
    "<b>Как добавить расход</b>\n\n"
    "Отправь название и сумму одним сообщением:\n"
    "<code>кофе 300</code>\n"
    "<code>бизнес ланч 750</code>\n"
    "<code>такси до дома 1200</code>\n\n"
    "После этого выбери категорию на inline-клавиатуре.\n\n"
    "<b>Команды</b>\n"
    "/start — приветствие\n"
    "/today — расходы за сегодня\n"
    "/month — расходы за текущий месяц\n"
    "/help — эта инструкция"
)


def format_amount(amount: int) -> str:
    return f"{amount:,}".replace(",", " ")


def parse_expense(text: str) -> tuple[str, int]:
    parts = text.strip().rsplit(maxsplit=1)
    if len(parts) != 2:
        if text.strip().lstrip("+-").isdigit():
            raise ValueError("Добавь название расхода перед суммой.")
        raise ValueError(
            "Не вижу сумму. Напиши расход в формате: <code>кофе 300</code>"
        )

    title, amount_text = parts
    title = " ".join(title.split())

    try:
        amount = int(amount_text)
    except ValueError as error:
        raise ValueError(
            "Сумма должна быть последним целым числом. "
            "Например: <code>кофе 300</code>"
        ) from error

    if amount <= 0:
        raise ValueError("Сумма должна быть больше нуля.")
    if not title:
        raise ValueError("Добавь название расхода перед суммой.")

    return title[:1].upper() + title[1:], amount


@router.message(CommandStart())
async def command_start(message: Message) -> None:
    await message.answer(START_TEXT)


@router.message(Command("help"))
async def command_help(message: Message) -> None:
    await message.answer(HELP_TEXT)


@router.message(Command("today"))
async def command_today(message: Message) -> None:
    if message.from_user is None:
        return

    try:
        expenses = await database.get_today_expenses(message.from_user.id)
    except sqlite3.Error:
        logger.exception("Не удалось получить расходы за сегодня")
        await message.answer(
            "Не удалось прочитать расходы из базы. Попробуй ещё раз позже."
        )
        return

    if not expenses:
        await message.answer("Сегодня расходов пока нет.")
        return

    lines = ["<b>Сегодня:</b>", ""]
    total = 0
    for index, expense in enumerate(expenses, start=1):
        amount = int(expense["amount"])
        total += amount
        lines.append(
            f"{index}. {escape(expense['title'])} — "
            f"{format_amount(amount)} ₽ — {escape(expense['category'])}"
        )

    lines.extend(("", f"<b>Итого: {format_amount(total)} ₽</b>"))
    await message.answer("\n".join(lines))


@router.message(Command("month"))
async def command_month(message: Message) -> None:
    if message.from_user is None:
        return

    try:
        summary = await database.get_month_summary(message.from_user.id)
    except sqlite3.Error:
        logger.exception("Не удалось получить расходы за месяц")
        await message.answer(
            "Не удалось прочитать расходы из базы. Попробуй ещё раз позже."
        )
        return

    if not summary:
        await message.answer("В этом месяце расходов пока нет.")
        return

    lines = ["<b>Расходы за месяц:</b>", ""]
    total = 0
    for row in summary:
        category_total = int(row["total"])
        total += category_total
        lines.append(
            f"{escape(row['category'])}: {format_amount(category_total)} ₽"
        )

    lines.extend(("", f"<b>Итого: {format_amount(total)} ₽</b>"))
    await message.answer("\n".join(lines))


@router.message(F.text.startswith("/"))
async def unknown_command(message: Message) -> None:
    await message.answer(
        "Неизвестная команда. Посмотреть список команд можно через /help."
    )


@router.message(F.text)
async def handle_expense_text(message: Message) -> None:
    if message.from_user is None or message.text is None:
        return

    try:
        title, amount = parse_expense(message.text)
    except ValueError as error:
        await message.answer(f"Не получилось добавить расход.\n{error}")
        return

    expense_id = uuid.uuid4().hex[:12]
    pending_expenses[expense_id] = PendingExpense(
        telegram_user_id=message.from_user.id,
        username=message.from_user.username,
        title=title,
        amount=amount,
    )

    await message.answer(
        "Выбери категорию для расхода:\n"
        f"<b>{escape(title)} — {format_amount(amount)} ₽</b>",
        reply_markup=category_keyboard(expense_id),
    )


@router.message()
async def unsupported_message(message: Message) -> None:
    await message.answer(
        "Я понимаю только текст. Напиши расход в формате: "
        "<code>кофе 300</code>"
    )


@router.callback_query(F.data.startswith("expense:"))
async def choose_category(callback: CallbackQuery) -> None:
    if callback.data is None or callback.from_user is None:
        return

    parts = callback.data.split(":")
    if len(parts) != 3:
        await callback.answer("Некорректная кнопка.", show_alert=True)
        return

    _, expense_id, category_index_text = parts
    try:
        category = CATEGORIES[int(category_index_text)]
    except (ValueError, IndexError):
        await callback.answer("Некорректная категория.", show_alert=True)
        return

    expense = pending_expenses.get(expense_id)
    if expense is None or expense.telegram_user_id != callback.from_user.id:
        await callback.answer(
            "Этот расход уже сохранён или больше не доступен.",
            show_alert=True,
        )
        return

    # Удаляем запись до await, чтобы двойное нажатие не создало дубликат.
    pending_expenses.pop(expense_id, None)
    try:
        await database.add_expense(
            telegram_user_id=expense.telegram_user_id,
            username=expense.username,
            title=expense.title,
            amount=expense.amount,
            category=category,
        )
    except sqlite3.Error:
        pending_expenses.setdefault(expense_id, expense)
        logger.exception("Не удалось сохранить расход")
        await callback.answer(
            "Ошибка базы данных. Попробуй нажать кнопку ещё раз.",
            show_alert=True,
        )
        return

    await callback.answer("Расход сохранён")
    if callback.message is not None:
        text = (
            "✅ <b>Расход сохранён:</b>\n"
            f"{escape(expense.title)} — {format_amount(expense.amount)} ₽\n"
            f"Категория: {escape(category)}"
        )
        try:
            await callback.message.edit_text(text)
        except TelegramBadRequest:
            # Например, исходное сообщение уже было изменено вручную.
            await callback.message.answer(text)


async def set_commands(bot: Bot) -> None:
    await bot.set_my_commands(
        [
            BotCommand(command="start", description="Начать работу"),
            BotCommand(command="today", description="Расходы за сегодня"),
            BotCommand(command="month", description="Итоги за месяц"),
            BotCommand(command="help", description="Инструкция"),
        ]
    )


async def main() -> None:
    load_dotenv()
    token = os.getenv("BOT_TOKEN")
    if not token:
        raise RuntimeError(
            "Не задан BOT_TOKEN. Скопируйте .env.example в .env "
            "и вставьте токен бота."
        )

    timezone_name = os.getenv("BOT_TIMEZONE", "Europe/Moscow")

    global database
    database = Database(timezone_name=timezone_name)
    await database.initialize()

    bot = Bot(
        token=token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dispatcher = Dispatcher()
    dispatcher.include_router(router)

    await set_commands(bot)
    logger.info("Бот запущен в режиме polling")
    try:
        await dispatcher.start_polling(bot)
    finally:
        await bot.session.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        logger.info("Бот остановлен")
