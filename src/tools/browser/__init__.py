"""Agent browser: CDP-driven Chromium with ref-based snapshots."""

from .engine import BrowserEngine, get_engine, shutdown

__all__ = ["BrowserEngine", "get_engine", "shutdown"]
