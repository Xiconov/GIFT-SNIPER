import aiosqlite
import json
import os
from pathlib import Path

DB_PATH = os.getenv("DB_PATH", "/data/gifts.db")
Path(DB_PATH).parent.mkdir(parents=True, exist_ok=True)

async def init_db():
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS seen_gifts (
                gift_key TEXT PRIMARY KEY,
                title TEXT,
                slug TEXT,
                gift_num INTEGER,
                gift_type_id INTEGER,
                first_seen INTEGER,
                notified INTEGER DEFAULT 0
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS gift_upgrades (
                gift_key TEXT PRIMARY KEY,
                title TEXT,
                slug TEXT,
                gift_num INTEGER,
                first_seen INTEGER,
                payload TEXT NOT NULL,
                sent INTEGER DEFAULT 0
            )
        """)
        await db.commit()

async def add_if_new(gift_key, title, slug, gift_num, gift_type_id, first_seen):
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "INSERT OR IGNORE INTO seen_gifts "
            "(gift_key,title,slug,gift_num,gift_type_id,first_seen) VALUES (?,?,?,?,?,?)",
            (gift_key, title, slug, gift_num, gift_type_id, first_seen)
        )
        await db.commit()
        return cur.rowcount == 1

async def mark_notified(gift_key):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE seen_gifts SET notified=1 WHERE gift_key=?", (gift_key,))
        await db.commit()

async def add_upgrade_if_new(gift_key, title, slug, gift_num, first_seen, payload=None):
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "INSERT OR IGNORE INTO gift_upgrades "
            "(gift_key,title,slug,gift_num,first_seen,payload) VALUES (?,?,?,?,?,?)",
            (gift_key, title, slug, gift_num, first_seen, json.dumps(payload or {}, ensure_ascii=False))
        )
        if cur.rowcount == 0 and payload:
            await db.execute("UPDATE gift_upgrades SET payload=? WHERE gift_key=? AND sent=0",
                             (json.dumps(payload, ensure_ascii=False), gift_key))
        await db.commit()
        return cur.rowcount == 1

async def get_pending_upgrades(limit=10):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT gift_key,payload FROM gift_upgrades WHERE sent=0 ORDER BY first_seen LIMIT ?", (limit,)
        )
        return [dict(row) for row in await cur.fetchall()]

async def mark_upgrade_sent(gift_key):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE gift_upgrades SET sent=1 WHERE gift_key=?", (gift_key,))
        await db.commit()

async def get_stats():
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT COUNT(*) FROM gift_upgrades")
        seen = (await cur.fetchone())[0]
        cur = await db.execute("SELECT COUNT(*) FROM gift_upgrades WHERE sent=1")
        sent = (await cur.fetchone())[0]
        return {"seen": seen, "sent": sent}
