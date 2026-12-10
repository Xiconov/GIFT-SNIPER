import aiosqlite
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

async def get_stats():
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT COUNT(*) FROM seen_gifts")
        seen = (await cur.fetchone())[0]
        cur = await db.execute("SELECT COUNT(*) FROM seen_gifts WHERE notified=1")
        sent = (await cur.fetchone())[0]
        return {"seen": seen, "sent": sent}


async def get_pending(limit=20):
    """Return discovered gifts whose notification has not been delivered yet."""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT gift_key, title, slug, gift_num, gift_type_id "
            "FROM seen_gifts WHERE notified=0 ORDER BY first_seen ASC LIMIT ?",
            (limit,)
        )
        rows = await cur.fetchall()
        return [dict(row) for row in rows]
