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
from monitor import run_monitor

load_dotenv()
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
TOKEN = os.getenv("BOT_TOKEN", "").strip()
OWNER_ID = int(os.getenv("OWNER_ID", "0") or 0)

dp = Dispatcher()

def allowed(message: Message):
    return not OWNER_ID or (message.from_user and message.from_user.id == OWNER_ID)

@dp.message(Command("start"))
async def start(message: Message):
    if not allowed(message):
        return
    await message.answer(
        "🎁 <b>GIFT SNIPER запущен</b>\n\n"
        "Команды: /status, /help\n\n"
        "Источник: новые события улучшения подарков в чатах, доступных подключённому аккаунту. "
        "Бот не сканирует весь Telegram и не видит чаты, в которых аккаунт не состоит."
    )

@dp.message(Command("help"))
async def help_cmd(message: Message):
    if not allowed(message):
        return
    await message.answer(
        "Бот отслеживает новые сервисные события улучшения подарков в доступных аккаунту чатах.\n"
        "Проверяются новые события после подключения; весь Telegram глобально не сканируется.\n"
        "Не передавайте BOT_TOKEN, API_HASH или TG_SESSION другим людям."
    )

@dp.message(Command("status"))
async def status(message: Message):
    if not allowed(message):
        return
    stats = await get_stats()
    await message.answer(
        "🛰 <b>GIFT SNIPER</b>\n"
        f"Найдено новых улучшений: <b>{stats['seen']}</b>\\n"
        f"Отправлено уведомлений: <b>{stats['sent']}</b>\\n"
        f"Интервал: <b>{os.getenv('POLL_INTERVAL_SECONDS', '10')} сек.</b>"
    )

async def main():
    if not TOKEN:
        raise RuntimeError("BOT_TOKEN is missing")
    await init_db()
    bot = Bot(TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    try:
        await asyncio.gather(
            dp.start_polling(bot),
            run_monitor(bot),
        )
    finally:
        await bot.session.close()

if __name__ == "__main__":
    asyncio.run(main())
