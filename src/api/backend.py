"""Backend contract for the remote API.

The HTTP layer knows nothing about tkinter or Elwand internals: the GUI
provides an object exposing the methods below. Keeping this boundary small
makes the server testable with a fake backend.
"""


class ApiError(Exception):
    """An error that maps directly to an HTTP status code."""

    def __init__(self, status, message):
        super().__init__(message)
        self.status = int(status)
        self.message = str(message)


class Backend:
    """Duck-typed interface implemented by ``src.gui.remote.RemoteBackend``.

    Required attributes/methods:

    ``hub``
        :class:`src.api.events.EventHub` instance.
    ``server_info()``
        Dict with at least ``name``, ``version`` and ``protocol``.
    ``status()``
        Snapshot used by ``GET /api/v1/status``.
    ``sessions()``
        Dict with ``sessions`` (list) and ``active`` (session id or None).
    ``create_session(name)`` / ``rename_session(sid, name)`` /
    ``delete_session(sid, force)`` / ``activate_session(sid)``
        Session mutations. Raise :class:`ApiError` on failure.
    ``skills()`` / ``set_skill(key, enabled)``
        Skills listing and toggling.
    ``history(limit)``
        Structured conversation history.
    ``submit(text)`` / ``stop()``
        Agent turn control.
    """

    hub = None
