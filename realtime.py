"""Redis wakes distributed gateways; the transactional SQLite outbox is truth.

The shared SQLite volume is supported for two processes/containers on one host.
Redis is never the sole copy of a delivery, so dropped Pub/Sub signals are safe.
"""
import asyncio
import json
import logging
import os

logger = logging.getLogger(__name__)

class Gateway:
    def __init__(self, db, lock, fanout):
        self.db, self.lock, self.fanout = db, lock, fanout
        self.wake = asyncio.Event()
        self.redis_wake = asyncio.Event()
        self.url = os.getenv("REDIS_URL", "").strip()
        self.channel = os.getenv("REDIS_CHANNEL", "krikbuzz:demo:outbox")
        self.cursor = 0
        self.tasks = []
        self.redis = None
        self.connected = False

    def append(self, message):
        # Must be invoked in the same database transaction as the domain write.
        self.db.execute("INSERT INTO event_log(body) VALUES(?)", (json.dumps(message, separators=(",",":")),))

    def committed(self):
        # Never wait for network or Redis on the delivery path.
        self.wake.set()
        self.redis_wake.set()

    async def start(self):
        self.cursor = self.db.execute("SELECT COALESCE(MAX(id),0) FROM event_log").fetchone()[0]
        self.tasks.append(asyncio.create_task(self.tail()))
        if self.url:
            try:
                import redis.asyncio as redis
                self.redis = redis.from_url(self.url, decode_responses=True,
                    socket_connect_timeout=1, socket_timeout=2, health_check_interval=15)
                self.tasks += [asyncio.create_task(self.listen()), asyncio.create_task(self.notify())]
            except ImportError:
                logger.warning("REDIS_URL set but redis-py not installed; durable polling active")

    async def listen(self):
        while True:
            try:
                async with self.redis.pubsub(ignore_subscribe_messages=True) as pubsub:
                    await pubsub.subscribe(self.channel)
                    self.connected = True
                    self.wake.set()
                    async for message in pubsub.listen():
                        if message["type"] == "message":
                            self.wake.set()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.warning("Redis subscriber unavailable; durable polling active")
                self.connected = False
                await asyncio.sleep(1)

    async def notify(self):
        while True:
            await self.redis_wake.wait()
            self.redis_wake.clear()
            try:
                await self.redis.publish(self.channel, "new-event")
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.warning("Redis publisher unavailable; durable polling active")

    async def tail(self):
        while True:
            # Wake immediately for Redis/local writes, poll as a loss-repair path.
            try:
                await asyncio.wait_for(self.wake.wait(), timeout=.15)
            except asyncio.TimeoutError:
                pass
            self.wake.clear()
            try:
                async with self.lock:
                    rows = self.db.execute("SELECT id,body FROM event_log WHERE id>? ORDER BY id LIMIT 500",(self.cursor,)).fetchall()
                    for row in rows:
                        self.fanout(json.loads(row["body"]))
                        self.cursor = row["id"]
                    if len(rows) == 500:
                        self.wake.set()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Outbox dispatch failed; will retry")
                await asyncio.sleep(.15)

    async def close(self):
        for task in self.tasks:
            task.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)
        if self.redis:
            await self.redis.aclose()
        self.tasks.clear()
        self.connected = False
