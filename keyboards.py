from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder


CATEGORIES = (
    "Еда",
    "Кафе",
    "Транспорт",
    "Покупки",
    "Развлечения",
    "Здоровье",
    "Дом",
    "Другое",
)


def category_keyboard(expense_id: str) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()

    for category_index, category in enumerate(CATEGORIES):
        builder.add(
            InlineKeyboardButton(
                text=category,
                callback_data=f"expense:{expense_id}:{category_index}",
            )
        )

    builder.adjust(2)
    return builder.as_markup()
