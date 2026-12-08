"""Caché de respuestas que no puede cruzar permisos (ver docs/adr/0007).

La clave incluye los **roles** (no solo la pregunta) y la **versión del índice**, que cambia con
cualquier alta, baja, edición o cambio de permisos. Así una revocación no deja respuestas viejas.
"""

from __future__ import annotations

import threading
import time
from collections import OrderedDict

from .models import Answer, Principal
from .text import normalize

Key = tuple[str, tuple[str, ...], int, str]


class AnswerCache:
    def __init__(self, ttl_seconds: int, max_entries: int = 1000) -> None:
        self.ttl = ttl_seconds
        self.max_entries = max_entries
        self._entries: OrderedDict[Key, tuple[float, Answer]] = OrderedDict()
        self._lock = threading.Lock()

    @staticmethod
    def key(principal: Principal, question: str, index_version: int, generator: str) -> Key:
        return (normalize(question), tuple(sorted(set(principal.roles))), index_version, generator)

    def get(self, key: Key) -> Answer | None:
        with self._lock:
            entry = self._entries.get(key)
            if not entry or entry[0] < time.monotonic():
                self._entries.pop(key, None)
                return None
            self._entries.move_to_end(key)
            return entry[1]

    def put(self, key: Key, answer: Answer) -> None:
        with self._lock:
            self._entries[key] = (time.monotonic() + self.ttl, answer)
            self._entries.move_to_end(key)
            while len(self._entries) > self.max_entries:
                self._entries.popitem(last=False)
