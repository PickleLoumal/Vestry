"""
TTL cache with optional Redis backend for Scout queries.
"""

from __future__ import annotations

import json
import os
import time

# JSON-serializable value type
JsonValue = str | int | float | bool | None | list["JsonValue"] | dict[str, "JsonValue"]
CacheEntry = dict[str, float | JsonValue]


class TTLCache:
    def __init__(
        self,
        ttl_seconds: int = 3600,
        prefix: str = "scout",
        redis_url: str | None = None,
    ):
        self.ttl = ttl_seconds
        self.prefix = prefix
        self.redis_url = redis_url or os.getenv("REDIS_URL")
        self._memory: dict[str, CacheEntry] = {}
        self._redis = self._connect_redis()

    def _connect_redis(self):
        if not self.redis_url:
            return None
        try:
            import redis  # type: ignore

            return redis.Redis.from_url(self.redis_url, decode_responses=True)
        except Exception:
            return None

    def _prefixed(self, key: str) -> str:
        return f"{self.prefix}:{key}"

    def get(self, key: str) -> JsonValue:
        cache_key = self._prefixed(key)
        now = time.time()

        if self._redis:
            try:
                raw = self._redis.get(cache_key)
                if raw:
                    return json.loads(raw)
            except Exception:
                pass

        entry = self._memory.get(cache_key)
        if not entry:
            return None
        if now - entry["ts"] < self.ttl:
            return entry["value"]
        return None

    def set(self, key: str, value: JsonValue) -> None:
        cache_key = self._prefixed(key)
        now = time.time()
        self._memory[cache_key] = {"ts": now, "value": value}

        if self._redis:
            try:
                self._redis.setex(cache_key, self.ttl, json.dumps(value))
            except Exception:
                pass
