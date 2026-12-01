import asyncio
from collections import defaultdict

from fastapi import HTTPException


class Events:
    def __init__(self):
        self.changed = asyncio.Event()
        self.online: dict[str, dict[str, int]] = defaultdict(dict)

    def notify(self) -> None:
        previous = self.changed
        self.changed = asyncio.Event()
        previous.set()

    def connect(self, code: str, user: str) -> None:
        players = self.online[code]
        players[user] = players.get(user, 0) + 1
        self.notify()

    def disconnect(self, code: str, user: str) -> None:
        players = self.online[code]
        players[user] -= 1
        if not players[user]:
            del players[user]
        if not players:
            del self.online[code]
        self.notify()


class Throttle:
    def __init__(self):
        self.buckets: dict[tuple[str, str], tuple[float, int]] = {}

    def hit(self, scope: str, key: str, count: int, window: int) -> None:
        now = asyncio.get_running_loop().time()
        bucket = scope, key
        if len(self.buckets) >= 8192:
            self.expire(now)
        if bucket not in self.buckets and len(self.buckets) >= 8192:
            raise HTTPException(429, "Забагато запитів", headers={"Retry-After": "10"})
        end, used = self.buckets.get(bucket, (0, 0))
        if end <= now:
            end, used = now + window, 0
        if used >= count:
            raise HTTPException(
                429,
                "Зачекайте перед новою спробою",
                headers={"Retry-After": str(max(1, int(end - now)))},
            )
        self.buckets[bucket] = end, used + 1

    def expire(self, now: float) -> None:
        self.buckets = {key: value for key, value in self.buckets.items() if value[0] > now}
