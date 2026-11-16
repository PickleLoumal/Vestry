"""Size-accounted caches for immutable plugin views."""

from collections import OrderedDict
from collections.abc import Callable, Hashable
from threading import RLock
from typing import TypeVar

Key = TypeVar("Key", bound=Hashable)
Value = TypeVar("Value")


class WeightedCache[Key: Hashable, Value]:
    def __init__(self, *, max_entries: int, max_bytes: int):
        if min(max_entries, max_bytes) < 1:
            raise ValueError("Cache budgets must be positive")
        self.max_entries = max_entries
        self.max_bytes = max_bytes
        self._items: OrderedDict[Key, tuple[Value, int]] = OrderedDict()
        self._bytes = 0
        self._lock = RLock()

    @property
    def size_bytes(self) -> int:
        with self._lock:
            return self._bytes

    def __len__(self) -> int:
        with self._lock:
            return len(self._items)

    def get(self, key: Key) -> Value | None:
        with self._lock:
            item = self._items.get(key)
            if item is None:
                return None
            self._items.move_to_end(key)
            return item[0]

    def put(self, key: Key, value: Value, size_bytes: int) -> None:
        with self._lock:
            previous = self._items.pop(key, None)
            if previous is not None:
                self._bytes -= previous[1]
            if size_bytes > self.max_bytes:
                return
            self._items[key] = (value, size_bytes)
            self._bytes += size_bytes
            while len(self._items) > self.max_entries or self._bytes > self.max_bytes:
                _, (_, size) = self._items.popitem(last=False)
                self._bytes -= size

    def discard_where(self, predicate: Callable[[Key], bool]) -> None:
        with self._lock:
            for key in tuple(self._items):
                if predicate(key):
                    _, size = self._items.pop(key)
                    self._bytes -= size
