from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import aiosqlite


DEFAULT_DB_PATH = Path(__file__).with_name("expenses.db")


class Database:
    def __init__(
        self,
        db_path: str | Path = DEFAULT_DB_PATH,
        timezone_name: str = "Europe/Moscow",
    ) -> None:
        self.db_path = Path(db_path)
        self.timezone = ZoneInfo(timezone_name)

    async def initialize(self) -> None:
        async with aiosqlite.connect(self.db_path) as connection:
            await connection.execute(
                """
                CREATE TABLE IF NOT EXISTS expenses (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    telegram_user_id INTEGER NOT NULL,
                    username TEXT,
                    title TEXT NOT NULL,
                    amount INTEGER NOT NULL,
                    category TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )
            await connection.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_expenses_user_created_at
                ON expenses (telegram_user_id, created_at)
                """
            )
            await connection.commit()

    async def add_expense(
        self,
        telegram_user_id: int,
        username: str | None,
        title: str,
        amount: int,
        category: str,
    ) -> None:
        created_at = datetime.now(timezone.utc).isoformat()

        async with aiosqlite.connect(self.db_path) as connection:
            await connection.execute(
                """
                INSERT INTO expenses (
                    telegram_user_id,
                    username,
                    title,
                    amount,
                    category,
                    created_at
                )
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    telegram_user_id,
                    username,
                    title,
                    amount,
                    category,
                    created_at,
                ),
            )
            await connection.commit()

    async def get_today_expenses(
        self, telegram_user_id: int
    ) -> list[aiosqlite.Row]:
        now = datetime.now(self.timezone)
        start_local = now.replace(hour=0, minute=0, second=0, microsecond=0)
        end_local = start_local + timedelta(days=1)
        start_utc = start_local.astimezone(timezone.utc).isoformat()
        end_utc = end_local.astimezone(timezone.utc).isoformat()

        async with aiosqlite.connect(self.db_path) as connection:
            connection.row_factory = aiosqlite.Row
            cursor = await connection.execute(
                """
                SELECT title, amount, category
                FROM expenses
                WHERE telegram_user_id = ?
                  AND created_at >= ?
                  AND created_at < ?
                ORDER BY created_at, id
                """,
                (telegram_user_id, start_utc, end_utc),
            )
            return await cursor.fetchall()

    async def get_month_summary(
        self, telegram_user_id: int
    ) -> list[aiosqlite.Row]:
        now = datetime.now(self.timezone)
        start_local = now.replace(
            day=1, hour=0, minute=0, second=0, microsecond=0
        )
        if start_local.month == 12:
            end_local = start_local.replace(
                year=start_local.year + 1, month=1
            )
        else:
            end_local = start_local.replace(month=start_local.month + 1)

        start_utc = start_local.astimezone(timezone.utc).isoformat()
        end_utc = end_local.astimezone(timezone.utc).isoformat()

        async with aiosqlite.connect(self.db_path) as connection:
            connection.row_factory = aiosqlite.Row
            cursor = await connection.execute(
                """
                SELECT category, SUM(amount) AS total
                FROM expenses
                WHERE telegram_user_id = ?
                  AND created_at >= ?
                  AND created_at < ?
                GROUP BY category
                ORDER BY total DESC, category
                """,
                (telegram_user_id, start_utc, end_utc),
            )
            return await cursor.fetchall()
