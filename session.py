import asyncio
import os
from telethon import TelegramClient
from telethon.sessions import StringSession
from dotenv import load_dotenv

load_dotenv()
API_ID = int(os.getenv("API_ID", "0") or 0)
API_HASH = os.getenv("API_HASH", "").strip()

async def main():
    if not API_ID or not API_HASH:
        raise SystemExit("Заполни API_ID и API_HASH в .env перед запуском.")
    client = TelegramClient(StringSession(), API_ID, API_HASH)
    await client.start()
    print("\nТвоя строка TG_SESSION (секретная, никому не отправляй):\n")
    print(client.session.save())
    await client.disconnect()

if __name__ == "__main__":
    asyncio.run(main())
