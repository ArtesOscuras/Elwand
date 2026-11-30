"""In-page API collector for the agent browser.

Installed with ``Page.addScriptToEvaluateOnNewDocument`` so it hooks ``fetch``,
``XMLHttpRequest`` and ``WebSocket`` *before* the application code runs. The
collected entries live in ``window.__elwand_api_log`` and are read back with
``browser action=api_log``.

This is an Elwand-native implementation (the idea is inspired by Artex's
api-recon preload; no code is copied from it).
"""

COLLECTOR_JS = r"""
(() => {
  if (window.__elwand_api_log) return;
  const log = [];
  window.__elwand_api_log = log;
  const MAX = 600;
  const MAX_BODY = 2000;

  const add = (entry) => {
    try {
      log.push(entry);
      if (log.length > MAX) log.splice(0, log.length - MAX);
    } catch (e) {}
  };
  const bodyOf = (value) => {
    try {
      if (value == null) return null;
      if (typeof value === "string") return value.slice(0, MAX_BODY);
      if (value instanceof URLSearchParams) return value.toString().slice(0, MAX_BODY);
      if (typeof FormData !== "undefined" && value instanceof FormData) {
        const parts = [];
        value.forEach((v, k) => parts.push(k + "=" + (typeof v === "string" ? v : "<file>")));
        return parts.join("&").slice(0, MAX_BODY);
      }
      if (typeof Blob !== "undefined" && value instanceof Blob) return "<blob>";
      return String(value).slice(0, MAX_BODY);
    } catch (e) { return null; }
  };
  const abs = (url) => {
    try { return new URL(String(url), location.href).href; } catch (e) { return String(url); }
  };

  // fetch
  const origFetch = window.fetch;
  if (origFetch) {
    window.fetch = function(input, init) {
      const entry = {
        ts: Date.now(),
        kind: "fetch",
        method: String((init && init.method) || (input && input.method) || "GET").toUpperCase(),
        url: abs(typeof input === "string" ? input : (input && input.url) || ""),
        body: init && init.body != null ? bodyOf(init.body) : null,
        status: null,
      };
      const promise = origFetch.apply(this, arguments);
      promise.then((resp) => {
        try { entry.status = resp && resp.status; } catch (e) {}
        add(entry);
      }).catch(() => add(entry));
      return promise;
    };
  }

  // XMLHttpRequest
  const XHR = window.XMLHttpRequest;
  if (XHR) {
    const origOpen = XHR.prototype.open;
    const origSend = XHR.prototype.send;
    XHR.prototype.open = function(method, url) {
      this.__elwand_req = {
        ts: Date.now(), kind: "xhr",
        method: String(method || "GET").toUpperCase(),
        url: abs(url || ""), body: null, status: null,
      };
      return origOpen.apply(this, arguments);
    };
    XHR.prototype.send = function(body) {
      const entry = this.__elwand_req ||
        {ts: Date.now(), kind: "xhr", method: "GET", url: "", body: null, status: null};
      if (body != null) entry.body = bodyOf(body);
      this.addEventListener("loadend", () => {
        try { entry.status = this.status; } catch (e) {}
        if (entry.url) add(entry);
      });
      return origSend.apply(this, arguments);
    };
  }

  // WebSocket
  const NativeWS = window.WebSocket;
  if (NativeWS) {
    const Wrapped = function(url, protocols) {
      add({ts: Date.now(), kind: "ws", method: "GET", url: abs(url || ""),
           body: null, status: null});
      return protocols === undefined
        ? new NativeWS(url)
        : new NativeWS(url, protocols);
    };
    Wrapped.prototype = NativeWS.prototype;
    try {
      ["CONNECTING", "OPEN", "CLOSING", "CLOSED"].forEach((k) => {
        Wrapped[k] = NativeWS[k];
      });
    } catch (e) {}
    window.WebSocket = Wrapped;
  }

  // Resource timing (bundles, XHR endpoints seen before the hook)
  window.__elwand_api_resources = () => {
    try {
      return performance.getEntriesByType("resource").map((e) => ({
        name: e.name,
        initiatorType: e.initiatorType,
        transferSize: e.transferSize,
      }));
    } catch (e) { return []; }
  };
})()
"""
