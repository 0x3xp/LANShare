"""
events.py — in-process pub/sub event bus for LANShare.
Every HTTP hit, upload, download, and auth event is emitted here.
Both the Rich/Textual terminal dashboard and the WebSocket log stream
(for the web GUI) subscribe to this bus. Thread-safe, async-friendly.
"""
from __future__ import annotations
import asyncio
import time
import itertools
from dataclasses import dataclass, field, asdict
from typing import Optional

_counter = itertools.count(1)


@dataclass
class LogEvent:
    id: int = field(default_factory=lambda: next(_counter))
    ts: float = field(default_factory=time.time)
    ip: str = ""
    method: str = ""
    path: str = ""
    status: int = 0
    kind: str = "http"          # http | upload | download | auth_fail | auth_ok | system
    detail: str = ""
    bytes: int = 0
    duration_ms: float = 0.0
    user_agent: str = ""

    def as_dict(self):
        return asdict(self)


class EventBus:
    def __init__(self, maxlen: int = 2000):
        self._subscribers: list[asyncio.Queue] = []
        self.history: list[LogEvent] = []
        self.maxlen = maxlen
        self.stats = {
            "requests": 0,
            "uploads": 0,
            "downloads": 0,
            "bytes_up": 0,
            "bytes_down": 0,
            "auth_fail": 0,
            "started_at": time.time(),
        }

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue()
        self._subscribers.append(q)
        return q

    def unsubscribe(self, q: asyncio.Queue):
        if q in self._subscribers:
            self._subscribers.remove(q)

    def _update_stats(self, ev: LogEvent):
        self.stats["requests"] += 1
        if ev.kind == "upload":
            self.stats["uploads"] += 1
            self.stats["bytes_up"] += ev.bytes
        elif ev.kind == "download":
            self.stats["downloads"] += 1
            self.stats["bytes_down"] += ev.bytes
        elif ev.kind == "auth_fail":
            self.stats["auth_fail"] += 1

    def emit(self, ev: LogEvent):
        self._update_stats(ev)
        self.history.append(ev)
        if len(self.history) > self.maxlen:
            self.history.pop(0)
        for q in list(self._subscribers):
            try:
                q.put_nowait(ev)
            except Exception:
                pass


bus = EventBus()
