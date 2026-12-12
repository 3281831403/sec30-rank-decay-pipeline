"""Bounded store for assembled boards.

Keys are the triple a caller asks with.  When a fresh key arrives at a full
store the least recently used resident leaves, so the question just asked is
the one most likely to come back before the sweep moves on.

A board is never handed out by reference.  Every fetch returns fresh dicts,
which keeps a caller that edits its answer from poisoning the next one, and so
the store never holds a list a caller still owns.
"""

from __future__ import annotations

from collections import OrderedDict


class Cache:
    """A small key/value store with a resident cap."""

    def __init__(self, capacity=8):
        self.capacity = max(0, int(capacity))
        self._data = OrderedDict()
        self.hits = 0
        self.misses = 0

    def fetch(self, key):
        if key in self._data:
            self.hits += 1
            self._data.move_to_end(key)
            return [dict(row) for row in self._data[key]]
        self.misses += 1
        return None

    def store(self, key, rows):
        if key not in self._data and len(self._data) >= self.capacity:
            if self.capacity > 0:
                self._data.popitem(last=False)
        if self.capacity > 0:
            self._data[key] = [dict(row) for row in rows]

    def stats(self):
        return {"hits": self.hits, "misses": self.misses, "size": len(self._data)}

    def keys(self):
        return list(self._data)
