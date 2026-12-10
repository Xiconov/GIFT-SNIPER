import asyncio
import logging
import os
import time
from datetime import datetime, timezone

from aiogram import Bot
from aiogram.enums import ParseMode
from aiogram.client.default import DefaultBotProperties
from dotenv import load_dotenv
from telethon import TelegramClient
from telethon.sessions import StringSession
from telethon.tl.functions.payments import GetStarGiftsRequest, GetResaleStarGiftsRequest

from database import init_db, add_if_new, mark_notified

load_dotenv()
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
API_ID = int(os.getenv("API_ID", "0") or 0)
API_HASH = os.getenv("API_HASH", "").strip()
TG_SESSION = os.getenv("TG_SESSION", "").strip()
OWNER_ID = int(os.getenv("OWNER_ID", "0") or 0)
INTERVAL = max(10, int(os.getenv("POLL_INTERVAL_SECONDS", "10")))
PAGE_LIMIT = min(100, max(10, int(os.getenv("PAGE_LIMIT", "100"))))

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
    slug = attr_value(gift, "slug", "") or ""
    gift_num = attr_value(gift, "num", 0) or 0
    gift_id = attr_value(gift, "id", None)
    key = str(gift_id or slug or f"{gift_type_id}:{gift_num}")
    title = gift_title(gift)
    url = gift_link(gift)
    # A resale listing is a public marketplace listing. The MTProto resale
    # result does not expose SavedStarGift.can_transfer_at for every listing.
    # Do not claim that a transfer-time field was independently verified.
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
    text = "\n".join(lines)
    await bot.send_message(OWNER_ID, text, disable_web_page_preview=True)
    await mark_notified(key)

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
                            is_new = await add_if_new(
                                key, title, slug, gift_num, gift_type_id, int(time.time())
                            )
                            if is_new:
                                try:
                                    await send_alert(bot, gift, gift_type_id)
                                except Exception:
                                    logging.exception("Could not send alert for %s", key)
                        offset = getattr(result, "next_offset", None) or ""
                        pages += 1
                        if not offset:
                            break
            except Exception:
                logging.exception("Monitor cycle failed; will retry")

            elapsed = time.monotonic() - started
            await asyncio.sleep(max(1, INTERVAL - elapsed))
    finally:
        await client.disconnect()
        if owns_bot:
            await bot.session.close()

if __name__ == "__main__":
    asyncio.run(run_monitor())
