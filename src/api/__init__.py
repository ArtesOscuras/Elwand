"""Elwand remote API (mobile client support).

Pure standard library: a small threaded HTTP server with server-sent events
(SSE). It runs inside the GUI process, on its own thread, and never touches
tkinter directly; the GUI supplies a backend adapter that marshals work onto
the Tk main loop.

Modules:

* :mod:`src.api.events` -- thread-safe event hub with replay.
* :mod:`src.api.auth` -- pairing codes, tokens and rate limiting.
* :mod:`src.api.server` -- HTTP + SSE server and routes.
* :mod:`src.api.backend` -- :class:`ApiError` and the backend contract.
"""

from src.api.backend import ApiError
from src.api.events import EventHub
from src.api.server import RemoteServer

__all__ = ["ApiError", "EventHub", "RemoteServer"]
