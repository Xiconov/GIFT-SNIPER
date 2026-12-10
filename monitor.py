import asyncio
import html
import json
import logging
import os
import time
from pathlib import Path

from aiogram import Bot
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramRetryAfter, TelegramAPIError
from aiogram.types import FSInputFile
from dotenv import load_dotenv
from telethon import TelegramClient, events
from telethon.sessions import StringSession

from database import init_db, add_upgrade_if_new, get_pending_upgrades, mark_upgrade_sent

load_dotenv()
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
API_ID = int(os.getenv("API_ID", "0") or 0)
API_HASH = os.getenv("API_HASH", "").strip()
TG_SESSION = os.getenv("TG_SESSION", "").strip()
OWNER_ID = int(os.getenv("OWNER_ID", "0") or 0)
INTERVAL = max(10, int(os.getenv("POLL_INTERVAL_SECONDS", "10")))
DB_PATH = os.getenv("DB_PATH", "/data/gifts.db")
IMAGE_DIR = Path(os.getenv("GIFT_IMAGE_DIR", str(Path(DB_PATH).parent / "gift_images")))
IMAGE_DIR.mkdir(parents=True, exist_ok=True)


def get_attr(obj, name, default=None):
    return getattr(obj, name, default) if obj is not None else default


def rarity_text(value):
    if value is None:
        return ""
    permille = get_attr(value, "permille")
    if permille is not None:
        return f" ({permille / 10:g}%)"
    return ""


def extract_gift_data(gift):
    attrs = get_attr(gift, "attributes", []) or []
    model = pattern = backdrop = None
    for attr in attrs:
        cls = type(attr).__name__.lower()
        if "model" in cls:
            model = attr
        elif "pattern" in cls:
            pattern = attr
        elif "backdrop" in cls:
            backdrop = attr
    return {
        "title": get_attr(gift, "title", "Коллекционный подарок") or "Коллекционный подарок",
        "number": get_attr(gift, "num"),
        "slug": get_attr(gift, "slug", "") or "",
        "model": get_attr(model, "name", "—") or "—",
        "model_document": get_attr(model, "document"),
        "model_rarity": rarity_text(get_attr(model, "rarity")),
        "pattern": get_attr(pattern, "name", "—") or "—",
        "pattern_rarity": rarity_text(get_attr(pattern, "rarity")),
        "background": get_attr(backdrop, "name", "—") or "—",
        "owner_id": get_attr(gift, "owner_id"),
        "owner_name": get_attr(gift, "owner_name"),
        "gift_id": get_attr(gift, "id"),
    }


async def resolve_owner(client, data, message):
    peer = data.get("owner_id") or get_attr(get_attr(message, "action"), "peer")
    if peer is not None:
        try:
            entity = await client.get_entity(peer)
            username = get_attr(entity, "username")
            full_name = " ".join(filter(None, [get_attr(entity, "first_name"), get_attr(entity, "last_name")]))
            user_id = get_attr(entity, "id")
            if username:
                return f"@{username}", f"https://t.me/{username}"
            if user_id:
                label = full_name or data.get("owner_name") or f"ID {user_id}"
                return label, f"tg://user?id={user_id}"
        except Exception as exc:
            logging.debug("Could not resolve gift owner: %s", exc)
    if data.get("owner_name"):
        return html.escape(str(data["owner_name"])), None
    return "Не удалось определить", None


async def save_model_preview(client, data, key):
    document = data.get("model_document")
    if document is None:
        return None
    safe_key = "".join(ch for ch in str(key) if ch.isalnum())[:48] or "gift"
    target = IMAGE_DIR / f"{safe_key}.jpg"
    try:
        result = await client.download_media(document, file=str(target), thumb="m")
        if result and Path(result).exists() and Path(result).stat().st_size:
            return str(result)
    except Exception as exc:
        logging.debug("Could not download gift preview: %s", exc)
    try:
        result = await client.download_media(document, file=str(target))
        if result and Path(result).exists() and Path(result).stat().st_size:
            return str(result)
    except Exception as exc:
        logging.debug("Could not download gift model document: %s", exc)
    return None


async def notification_worker(bot):
    while True:
        pending = await get_pending_upgrades(limit=1)
        if not pending:
            await asyncio.sleep(1)
            continue
        item = pending[0]
        payload = json.loads(item["payload"])
        text = payload["text"]
        image_path = payload.get("image_path")
        try:
            sent_with_photo = False
            if image_path and Path(image_path).is_file():
                try:
                    await bot.send_photo(OWNER_ID, FSInputFile(image_path), caption=text, parse_mode=ParseMode.HTML)
                    sent_with_photo = True
                except TelegramRetryAfter:
                    raise
                except TelegramAPIError as photo_error:
                    logging.warning("Gift preview could not be sent as photo; sending text instead: %s", photo_error)
            if not sent_with_photo:
                await bot.send_message(OWNER_ID, text, disable_web_page_preview=True, parse_mode=ParseMode.HTML)
            await mark_upgrade_sent(item["gift_key"])
            logging.info("Upgrade alert sent: %s", item["gift_key"])
            await asyncio.sleep(1.1)
        except TelegramRetryAfter as exc:
            wait_for = max(1, int(exc.retry_after))
            logging.warning("Telegram flood limit: waiting %s seconds; alert remains queued", wait_for)
            await asyncio.sleep(wait_for + 1)
        except TelegramAPIError as exc:
            logging.error("Telegram send failed; alert remains queued: %s", exc)
            await asyncio.sleep(10)
        except Exception:
            logging.exception("Unexpected notification error; alert remains queued")
            await asyncio.sleep(10)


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

    @client.on(events.Raw)
    async def on_raw_update(update):
        message = get_attr(update, "message")
        if message is None or "MessageService" not in type(message).__name__:
            return
        action = get_attr(message, "action")
        if action is None or "StarGiftUnique" not in type(action).__name__:
            return
        # Only a real upgrade event; crafted gifts and transfers are not upgrades.
        if not get_attr(action, "upgrade", False):
            return
        gift = get_attr(action, "gift")
        if gift is None:
            return

        data = extract_gift_data(gift)
        # gift_id identifies the collection/type, not an individual NFT.
        # Prefer the unique slug; otherwise combine collection ID and NFT number.
        if data.get("slug"):
            gift_key = str(data["slug"])
        elif data.get("gift_id") is not None and data.get("number") is not None:
            gift_key = f"{data['gift_id']}:{data['number']}"
        else:
            chat_id = get_attr(message, "chat_id", "unknown-chat")
            message_id = get_attr(message, "id", int(time.time() * 1000))
            gift_key = f"{chat_id}:{message_id}"
        owner_label, owner_url = await resolve_owner(client, data, message)
        lines = [
            "🎁 <b>НОВОЕ УЛУЧШЕНИЕ ПОДАРКА</b>",
            f"Подарок: <b>{html.escape(str(data['title']))} #{html.escape(str(data['number'] or '?'))}</b>",
            f"Модель: <b>{html.escape(str(data['model']))}{html.escape(data['model_rarity'])}</b>",
            f"Узор: <b>{html.escape(str(data['pattern']))}{html.escape(data['pattern_rarity'])}</b>",
            f"Фон: <b>{html.escape(str(data['background']))}</b>",
            f"Владелец: <a href=\"{html.escape(owner_url, quote=True)}\">{html.escape(owner_label)}</a>" if owner_url else f"Владелец: <b>{html.escape(owner_label)}</b>",
            f"NFT: <a href=\"https://t.me/nft/{html.escape(data['slug'], quote=True)}\">открыть подарок</a>" if data["slug"] else "NFT-ссылка: недоступна",
            f"Обнаружен: {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime())}",
            "<i>Источник: новое событие улучшения в чате, доступном подключённому аккаунту.</i>",
        ]
        image_path = await save_model_preview(client, data, gift_key)
        is_new = await add_upgrade_if_new(gift_key, data["title"], data["slug"], data["number"], int(time.time()),
                                          payload={"text": "\n".join(lines), "image_path": image_path})
        if is_new:
            logging.info(
                "New gift upgrade detected: %s (#%s), owner=%s, chat_id=%s, message_id=%s",
                data["title"], data["number"], owner_label,
                get_attr(message, "chat_id"), get_attr(message, "id")
            )

    worker = asyncio.create_task(notification_worker(bot))
    logging.info("Upgrade watcher active: listening for new gift-upgrade service messages in accessible chats")
    try:
        await client.run_until_disconnected()
    finally:
        worker.cancel()
        try:
            await worker
        except asyncio.CancelledError:
            pass
        await client.disconnect()
        if owns_bot:
            await bot.session.close()


if __name__ == "__main__":
    asyncio.run(run_monitor())
