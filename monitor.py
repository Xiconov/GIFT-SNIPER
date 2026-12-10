import asyncio
import logging
import os
import time
from types import SimpleNamespace

from aiogram import Bot
from aiogram.enums import ParseMode
from aiogram.client.default import DefaultBotProperties
from aiogram.exceptions import TelegramRetryAfter
from dotenv import load_dotenv
from telethon import TelegramClient
from telethon.sessions import StringSession
from telethon.tl.functions.payments import GetStarGiftsRequest, GetResaleStarGiftsRequest

from database import init_db, add_if_new, mark_notified, get_pending

load_dotenv()
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
API_ID = int(os.getenv("API_ID", "0") or 0)
API_HASH = os.getenv("API_HASH", "").strip()
TG_SESSION = os.getenv("TG_SESSION", "").strip()
OWNER_ID = int(os.getenv("OWNER_ID", "0") or 0)
INTERVAL = max(10, int(os.getenv("POLL_INTERVAL_SECONDS", "10")))
PAGE_LIMIT = min(100, max(10, int(os.getenv("PAGE_LIMIT", "100"))))
SEND_INTERVAL = max(1.1, float(os.getenv("SEND_INTERVAL_SECONDS", "1.1")))

def attr_value(obj, name, default=None):
    return getattr(obj, name, default)

def gift_link(gift):
    slug = attr_value(gift, "slug")
    if slug:
        return f"https://t.me/nft/{slug}"
    return None

def gift_title(gift):
    title = attr_value(gift, "title", None) or "Collectible Gift"
    number = attr_value(gift, "num", None)
    return f"{title} #{number}" if number else title

async def send_alert(bot, gift, gift_type_id):
    title = gift_title(gift)
    url = gift_link(gift)
    lines = [
        "🎁 <b>Найден новый коллекционный подарок</b>",
        f"Название: <b>{title}</b>",
        f"Тип подарка ID: <code>{gift_type_id}</code>",
        "Источник: Telegram Gift Marketplace",
        "Статус: <b>объявление о перепродаже активно</b>",
        "Проверка передачи: <b>отдельное поле недоступно в публичном ответе этого метода</b>",
    ]
    if url:
        lines.append(f'Ссылка: <a href="{url}">открыть подарок</a>')
    await bot.send_message(OWNER_ID, "\n".join(lines), disable_web_page_preview=True)

async def notification_worker(bot):
    """Sends persisted pending notifications sequentially; retries Telegram flood limits."""
    while True:
        pending = await get_pending(limit=20)
        if not pending:
            await asyncio.sleep(1)
            continue

        for item in pending:
            gift = SimpleNamespace(
                title=item["title"],
                slug=item["slug"],
                num=item["gift_num"],
            )
            while True:
                try:
                    await send_alert(bot, gift, item["gift_type_id"])
                    await mark_notified(item["gift_key"])
                    logging.info("Notification sent for %s", item["gift_key"])
                    await asyncio.sleep(SEND_INTERVAL)
                    break
                except TelegramRetryAfter as exc:
                    wait_for = max(1, int(exc.retry_after)) + 1
                    logging.warning(
                        "Telegram rate limit: waiting %s seconds; pending gift %s",
                        wait_for, item["gift_key"]
                    )
                    await asyncio.sleep(wait_for)
                except Exception:
                    logging.exception("Notification failed for %s; retrying in 15 seconds",
                                      item["gift_key"])
                    await asyncio.sleep(15)
                    # Leave it pending in SQLite; retry without losing the gift.

async def run_monitor(bot=None):
    if not all([BOT_TOKEN, API_ID, API_HASH, TG_SESSION, OWNER_ID]):
        raise RuntimeError("Missing BOT_TOKEN, API_ID, API_HASH, TG_SESSION or OWNER_ID")
    await init_db()

    owns_bot = bot is None
    if bot is None:
        bot = Bot(BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    client = TelegramClient(StringSession(TG_SESSION), API_ID, API_HASH)

    await client.start()
    me = await client.get_me()
    logging.info("MTProto connected as %s", getattr(me, "username", None) or me.id)

    sender_task = asyncio.create_task(notification_worker(bot))
    try:
        while True:
            started = time.monotonic()
            try:
                catalog = await client(GetStarGiftsRequest(hash=0))
                base_gifts = getattr(catalog, "gifts", [])
                active_types = [
                    g for g in base_gifts
                    if getattr(g, "id", None) is not None
                    and (getattr(g, "availability_resale", None) or 0) > 0
                ]

                for base_gift in active_types:
                    gift_type_id = int(base_gift.id)
                    offset = ""
                    pages = 0
                    while pages < 5:
                        result = await client(GetResaleStarGiftsRequest(
                            gift_id=gift_type_id,
                            offset=offset,
                            limit=PAGE_LIMIT,
                            sort_by_price=False,
                            sort_by_num=False,
                        ))
                        for gift in getattr(result, "gifts", []):
                            gift_num = getattr(gift, "num", 0) or 0
                            slug = getattr(gift, "slug", "") or ""
                            gift_id = getattr(gift, "id", None)
                            key = str(gift_id or slug or f"{gift_type_id}:{gift_num}")
                            title = gift_title(gift)
                            await add_if_new(
                                key, title, slug, gift_num, gift_type_id, int(time.time())
                            )
                        offset = getattr(result, "next_offset", None) or ""
                        pages += 1
                        if not offset:
                            break
            except Exception:
                logging.exception("Monitor cycle failed; will retry")

            elapsed = time.monotonic() - started
            await asyncio.sleep(max(1, INTERVAL - elapsed))
    finally:
        sender_task.cancel()
        await asyncio.gather(sender_task, return_exceptions=True)
        await client.disconnect()
        if owns_bot:
            await bot.session.close()

if __name__ == "__main__":
    asyncio.run(run_monitor())
