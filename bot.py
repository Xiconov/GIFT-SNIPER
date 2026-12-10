"""Compatibility entry point. Use app.py for the event-based gift-upgrade watcher."""
from app import main
import asyncio

if __name__ == "__main__":
    asyncio.run(main())
