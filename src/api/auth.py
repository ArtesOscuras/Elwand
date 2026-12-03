"""Authentication helpers for the remote API.

The server requires a bearer token on every endpoint except ``ping`` and
``pair``. Pairing codes are one-time, short-lived and rate-limited; redeeming a
code returns the long-lived token, which the mobile app stores.
"""

import hmac
import secrets
import threading
import time

# No ambiguous characters (0/O, 1/I/L).
_CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"


def new_token():
    """Return a 256-bit URL-safe token."""
    return secrets.token_urlsafe(32)


def normalize_code(code):
    return "".join(ch for ch in str(code or "").upper()
                   if ch in _CODE_ALPHABET)


class RateLimiter:
    """Sliding-window limiter keyed by client address."""

    def __init__(self, limit, window_seconds):
        self._limit = max(1, int(limit))
        self._window = max(1.0, float(window_seconds))
        self._lock = threading.Lock()
        self._hits = {}

    def allow(self, key):
        now = time.monotonic()
        with self._lock:
            # Opportunistic pruning keeps the dict tiny.
            for k in [k for k, v in self._hits.items()
                      if not v or now - v[-1] > self._window]:
                self._hits.pop(k, None)
            hits = [t for t in self._hits.get(key, [])
                    if now - t <= self._window]
            if len(hits) >= self._limit:
                self._hits[key] = hits
                return False
            hits.append(now)
            self._hits[key] = hits
            return True

    def reset(self, key=None):
        with self._lock:
            if key is None:
                self._hits.clear()
            else:
                self._hits.pop(key, None)


class PairingCodes:
    """One-time pairing codes valid for ``ttl`` seconds."""

    def __init__(self, ttl=300, attempts=12, window=60):
        self._ttl = max(30, int(ttl))
        self._lock = threading.Lock()
        self._codes = {}            # normalized code -> expiry (epoch)
        self._limiter = RateLimiter(attempts, window)

    @staticmethod
    def format(code):
        return f"{code[:4]}-{code[4:]}"

    def new_code(self):
        """Create a fresh code. Returns ``(formatted, expires_at)``."""
        with self._lock:
            now = time.time()
            self._codes = {c: exp for c, exp in self._codes.items()
                           if exp > now}
            raw = "".join(secrets.choice(_CODE_ALPHABET) for _ in range(8))
            expires_at = now + self._ttl
            self._codes[raw] = expires_at
        return self.format(raw), expires_at

    def redeem(self, code, client_ip=""):
        """Consume a code. Returns True when it was valid and unused."""
        if not self._limiter.allow(client_ip or "?"):
            return False
        raw = normalize_code(code)
        if len(raw) != 8:
            return False
        now = time.time()
        with self._lock:
            expires_at = self._codes.get(raw)
            if expires_at is None:
                return False
            del self._codes[raw]
            return expires_at > now

    def clear(self):
        with self._lock:
            self._codes.clear()
