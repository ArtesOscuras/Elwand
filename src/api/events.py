"""Thread-safe event hub for the remote API.

Every event gets a monotonically increasing sequence number so a reconnecting
mobile client can ask for everything it missed (``GET /api/v1/events?since=N``).
The ring buffer is bounded: when it overflows, the oldest events are dropped and
the server tells clients with an older cursor to reload the history.
"""

import json
import threading
import time
from collections import deque


def _encode(payload):
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"),
                      default=str)


class EventHub:
    """Fan-out buffer of JSON events with replay by sequence number.

    ``publish`` is safe from any thread (the agent worker, the Tk main thread,
    API request threads). ``wait`` blocks until events after ``since`` exist or
    the timeout elapses.
    """

    def __init__(self, max_events=4000, max_bytes=8 * 1024 * 1024):
        self._cond = threading.Condition()
        self._events = deque()          # (seq, type, data_json, nbytes)
        self._seq = 0
        self._oldest = 1                # smallest seq still buffered
        self._max_events = max(1, int(max_events))
        self._max_bytes = max(1024, int(max_bytes))
        self._bytes = 0
        self._closed = False

    # ─── producer ────────────────────────────────────────────
    def publish(self, event_type, payload=None):
        """Append one event and wake every waiter. Returns its sequence."""
        data = _encode(payload if payload is not None else {})
        raw = data.encode("utf-8")
        with self._cond:
            self._seq += 1
            seq = self._seq
            self._events.append((seq, str(event_type), data, len(raw)))
            self._bytes += len(raw)
            while (len(self._events) > self._max_events
                   or self._bytes > self._max_bytes):
                old_seq, _t, _d, old_len = self._events.popleft()
                self._bytes -= old_len
                self._oldest = old_seq + 1
            self._cond.notify_all()
            return seq

    # ─── consumers ───────────────────────────────────────────
    def head(self):
        with self._cond:
            return self._seq

    def oldest(self):
        with self._cond:
            return self._oldest

    def wait(self, since, timeout=15.0):
        """Return buffered events with ``seq > since``.

        Waits up to ``timeout`` seconds for at least one event. Returns an empty
        list on timeout or when the hub is closed.
        """
        deadline = time.monotonic() + max(0.0, float(timeout))
        with self._cond:
            while not self._closed and self._seq <= since:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return []
                self._cond.wait(min(remaining, 1.0))
            if self._closed and self._seq <= since:
                return []
            # Cursor older than the buffer: let the caller recover.
            if since and since < self._oldest - 1:
                return []
            return [(seq, etype, data)
                    for seq, etype, data, _n in self._events
                    if seq > since]

    def close(self):
        with self._cond:
            self._closed = True
            self._cond.notify_all()

    @property
    def closed(self):
        with self._cond:
            return self._closed
