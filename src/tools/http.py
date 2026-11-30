"""Shared HTTP helpers used by the tools.

The User-Agent is derived from the browser version curl_cffi impersonates so
the UA and the ``sec-ch-ua`` Client Hints stay in sync when curl_cffi is
upgraded. Keep this module free of tkinter and of the LLM client.
"""

try:
    from curl_cffi.requests.impersonate import DEFAULT_CHROME as _DEFAULT_CHROME
    _CHROME_VERSION = _DEFAULT_CHROME.split("_")[0].replace("chrome", "") or "136"
except Exception:
    _CHROME_VERSION = "136"

CHROME_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    f"Chrome/{_CHROME_VERSION}.0.0.0 Safari/537.36"
)
