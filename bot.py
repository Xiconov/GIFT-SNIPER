import asyncio
import logging
import os
from aiogram import Bot, Dispatcher
from aiogram.filters import Command
from aiogram.types import Message
from aiogram.enums import ParseMode
from aiogram.client.default import DefaultBotProperties
from dotenv import load_dotenv
from database import init_db, get_stats

load_dotenv()
TOKEN = os.getenv("BOT_TOKEN", "").strip()
OWNER_ID = int(os.getenv("OWNER_ID", "0") or 0)
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

dp = Dispatcher()

@dp.message(Command("start"))
async def start(message: Message):
    if OWNER_ID and message.from_user.id != OWNER_ID:
        await message.answer("Этот бот приватный.")
        return
    await message.answer(
        "🎁 <b>GIFT SNIPER запущен</b>\n\n"
        "Команды:\n"
        "/status — состояние мониторинга\n"
        "/help — справка\n\n"
        "Важно: текущий источник Telegram MTProto предоставляет публичные "
        "объявления перепродажи коллекционных подарков. Он не раскрывает "
        "глобальный поток всех только что улучшенных, но не выставленных подарков."
    )

@dp.message(Command("help"))
async def help_cmd(message: Message):
    await message.answer(
        "Бот ищет новые коллекционные подарки в публичном Telegram Gift Marketplace.\n"
        "Интервал опроса задаётся POLL_INTERVAL_SECONDS (по умолчанию 10).\n"
        "Не отправляйте BOT_TOKEN, API_HASH или строку MTProto-сессии посторонним."
    )

@dp.message(Command("status"))
async def status(message: Message):
    if OWNER_ID and message.from_user.id != OWNER_ID:
        return
    stats = await get_stats()
    await message.answer(
        "🛰 <b>GIFT SNIPER</b>\n"
        f"Найдено уникальных объявлений: <b>{stats['seen']}</b>\n"
        f"Новых уведомлений: <b>{stats['sent']}</b>\n"
        f"Интервал: <b>{os.getenv('POLL_INTERVAL_SECONDS', '10')} сек.</b>\n"
        "Источник: Telegram Gift Marketplace (публичная перепродажа)"
    )

async def main():
    if not TOKEN:
        raise RuntimeError("BOT_TOKEN is missing")
    await init_db()
    bot = Bot(TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
