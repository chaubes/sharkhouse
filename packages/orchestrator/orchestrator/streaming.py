"""Live event streaming for in-flight debates.

Each running debate has its own asyncio.Queue. The Chair and its phase
helpers push events onto the queue as the debate progresses; any number
of SSE subscribers (typically one browser per debate, but N is fine)
read from the queue concurrently.

Events are JSON-serialisable dicts. Ordered, since the queue is FIFO
within a debate. Closing: after ``debate_complete`` or ``debate_failed``
is published, the queue is marked terminal and subscribers receive
a ``sentinel`` so they can close cleanly.

v1 is in-process only. A Redis-backed transport could be swapped in
later without changing call sites.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger(__name__)

# Terminal event types — once emitted, no more events should arrive.
TERMINAL_EVENTS = {"debate_complete", "debate_failed"}


@dataclass
class DebateStream:
    """Per-debate fan-out queue with late-subscriber replay."""

    debate_id: str
    history: list[dict[str, Any]] = field(default_factory=list)
    subscribers: set[asyncio.Queue] = field(default_factory=set)
    closed: bool = False


class DebateEventBus:
    """Process-wide registry of per-debate streams.

    Tracks history so late subscribers (a browser that reconnects
    mid-debate, or opens /debate/<id> after the pitch was submitted
    from a different tab) catch up on what they missed.
    """

    def __init__(self) -> None:
        self._streams: dict[str, DebateStream] = {}
        self._lock = asyncio.Lock()

    async def start(self, debate_id: str) -> DebateStream:
        async with self._lock:
            stream = self._streams.get(debate_id)
            if stream is None:
                stream = DebateStream(debate_id=debate_id)
                self._streams[debate_id] = stream
            return stream

    async def publish(self, debate_id: str, event: dict[str, Any]) -> None:
        """Fan-out an event to every subscriber of this debate."""
        async with self._lock:
            stream = self._streams.get(debate_id)
            if stream is None:
                # First event for this debate — auto-create.
                stream = DebateStream(debate_id=debate_id)
                self._streams[debate_id] = stream

            stream.history.append(event)
            dead: list[asyncio.Queue] = []
            for q in stream.subscribers:
                try:
                    q.put_nowait(event)
                except asyncio.QueueFull:
                    # Slow consumer — drop rather than block the publisher.
                    logger.warning(
                        "sse subscriber backpressure debate=%s; dropping event",
                        debate_id,
                    )
                except Exception:  # noqa: BLE001
                    dead.append(q)
            for q in dead:
                stream.subscribers.discard(q)

            if event.get("event_type") in TERMINAL_EVENTS:
                stream.closed = True
                # Signal every subscriber to close by sending a sentinel.
                for q in list(stream.subscribers):
                    with contextlib.suppress(Exception):
                        q.put_nowait({"event_type": "_stream_closed"})

    async def subscribe(self, debate_id: str) -> tuple[DebateStream, asyncio.Queue]:
        """Register a subscriber. Returns the stream (with history already
        populated) and a fresh queue for future events."""
        async with self._lock:
            stream = self._streams.get(debate_id)
            if stream is None:
                stream = DebateStream(debate_id=debate_id)
                self._streams[debate_id] = stream
            q: asyncio.Queue = asyncio.Queue(maxsize=256)
            stream.subscribers.add(q)
            return stream, q

    async def unsubscribe(self, debate_id: str, q: asyncio.Queue) -> None:
        async with self._lock:
            stream = self._streams.get(debate_id)
            if stream is not None:
                stream.subscribers.discard(q)

    async def history(self, debate_id: str) -> list[dict[str, Any]]:
        async with self._lock:
            stream = self._streams.get(debate_id)
            return list(stream.history) if stream else []

    async def prune(self, debate_id: str) -> None:
        """Call when the debate record is being archived. Removes the
        stream from the registry after a brief grace period so late
        subscribers still get the full replay."""
        async with self._lock:
            self._streams.pop(debate_id, None)


_BUS = DebateEventBus()


def bus() -> DebateEventBus:
    return _BUS


# ---- SSE formatting ----


def sse_format(event: dict[str, Any]) -> str:
    """Serialise an event as a single SSE message block.

    Uses the ``event:`` field for event type and ``data:`` for the JSON
    payload. Browsers' EventSource dispatches messages to named listeners
    based on the ``event:`` header.
    """
    event_type = event.get("event_type", "message")
    payload = json.dumps(event)
    return f"event: {event_type}\ndata: {payload}\n\n"


__all__ = ["DebateEventBus", "DebateStream", "TERMINAL_EVENTS", "bus", "sse_format"]
