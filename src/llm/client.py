import re as _re
import secrets as _secrets
import socket as _socket
import threading as _threading
import time as _time
import types as _types
from openai import OpenAI, RateLimitError, Omit

from src.llm import env as _env
from src.llm import op_big_pickle

_XML_TOOL_PATTERN = _re.compile(r'<[^>]*DSML', _re.IGNORECASE)

_RATE_LIMIT_ATTEMPTS = 6
_RATE_LIMIT_BASE_DELAY = 3
_RATE_LIMIT_MAX_DELAY = 60

_OPENCODE_ID_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
_OPENCODE_UA = "opencode/latest/1.18.35/cli"
# Real opencode sends the project id (sha1 of the git remote, or the root
# commit). Elwand has no project concept, so a fixed plausible value is used.
_OPENCODE_PROJECT = "6c78d5ddfa295e8275259c14454357df7bbf6a4b"

_STAINLESS_HEADER_KEYS = (
    "x-stainless-lang",
    "x-stainless-package-version",
    "x-stainless-os",
    "x-stainless-arch",
    "x-stainless-runtime",
    "x-stainless-runtime-version",
    "x-stainless-async",
    "x-stainless-read-timeout",
    "x-stainless-retry-count",
)


def _generate_opencode_id(prefix, descending=True):
    """Generate a26-char ID matching OpenCode's identifier.ts format."""
    ts = _time.time_ns() // 1_000_000
    counter = 0
    val = ts * 0x1000 + counter
    if descending:
        val = ~val
    raw = val.to_bytes(8, byteorder="big", signed=True)
    time_hex = raw[:6].hex()
    random_part = "".join(
        _OPENCODE_ID_CHARS[b % 62]
        for b in _secrets.token_bytes(14)
    )
    return prefix + time_hex + random_part


def _msg_attr(msg, key, default=None):
    if isinstance(msg, dict):
        return msg.get(key, default)
    return getattr(msg, key, default)


def _tool_call_ids(msg):
    ids = []
    for tc in _msg_attr(msg, "tool_calls") or []:
        tid = tc.get("id") if isinstance(tc, dict) else getattr(tc, "id", None)
        if tid:
            ids.append(tid)
    return ids


def validate_messages(messages):
    """Repair tool-call history so the next request can never fail with a 400.

    Every ``assistant`` message with ``tool_calls`` is paired with exactly one
    ``tool`` result per id; orphan tool messages are dropped and missing results
    are synthesized. Mutates ``messages`` in place and returns True if it changed.
    """
    changed = False
    out = []
    i = 0
    while i < len(messages):
        msg = messages[i]
        if _msg_attr(msg, "role") == "tool":
            changed = True
            i += 1
            continue
        out.append(msg)
        ids = _tool_call_ids(msg) if _msg_attr(msg, "role") == "assistant" else []
        if not ids:
            i += 1
            continue
        i += 1
        provided = {}
        while i < len(messages) and _msg_attr(messages[i], "role") == "tool":
            tid = _msg_attr(messages[i], "tool_call_id")
            if tid in ids and tid not in provided:
                provided[tid] = messages[i]
            else:
                changed = True
            i += 1
        for tid in ids:
            if tid in provided:
                out.append(provided[tid])
            else:
                out.append({"role": "tool", "tool_call_id": tid,
                            "content": "Tool result missing (interrupted)."})
                changed = True
    if changed:
        messages[:] = out
    return changed


def _find_sockets(obj, max_depth=10, limit=8):
    """Best-effort list of the sockets reachable from ``obj``.

    httpx/httpcore keep the network socket several wrappers deep; walking the
    instance attributes is version-independent enough for cancellation.
    """
    found = []
    seen = set()

    def walk(node, depth):
        if len(found) >= limit or depth < 0:
            return
        if isinstance(node, _socket.socket):
            found.append(node)
            return
        if isinstance(node, (str, bytes, bytearray, int, float, bool, type(None))):
            return
        if isinstance(node, (type, _types.ModuleType)) or callable(node):
            return
        ident = id(node)
        if ident in seen:
            return
        seen.add(ident)
        try:
            attrs = vars(node)
        except TypeError:
            return
        for value in list(attrs.values()):
            if isinstance(value, (list, tuple, set, frozenset)):
                for item in list(value)[:10]:
                    walk(item, depth - 1)
            elif isinstance(value, dict):
                for item in list(value.values())[:10]:
                    walk(item, depth - 1)
            else:
                walk(value, depth - 1)

    try:
        walk(obj, max_depth)
    except Exception:
        pass
    return found


def _close_stream_quietly(stream):
    try:
        stream.close()
    except Exception:
        pass
    response = getattr(stream, "response", None)
    if response is not None:
        try:
            response.close()
        except Exception:
            pass


class LLMClient:
    def __init__(self, config=None, purpose="consultor", request_id=None,
                 session_id=None, project_id=None, provider_id=None):
        import src.llm.config as _cfg
        if config is None:
            config = _cfg.load()
        self._config = config

        pid = provider_id or config.get("active_provider", "")
        provider = _cfg.get_provider(config, pid)
        self._provider = provider
        self._base_url = provider.get("base_url", "")
        self._api_key = provider.get("api_key", "")
        self._provider_id = pid
        self._model = _cfg.get_active_model(config, pid)
        self._purpose = purpose
        self._system_prompt = config.get("prompts", {}).get("system", "")
        self._client = None
        self.last_prompt_tokens = 0
        self._cancel_lock = _threading.Lock()
        self._cancelled = _threading.Event()
        self._active_stream = None

        if not pid or not provider:
            raise RuntimeError(
                "No LLM provider configured. "
                "Use 'settings' to add a provider."
            )
        if not self._model:
            raise RuntimeError(
                "No active model selected for provider "
                f"'{pid}'. Use 'settings' to configure it."
            )

        if pid == op_big_pickle.PROVIDER_ID:
            if not self._base_url:
                self._base_url = op_big_pickle.BASE_URL
            if not self._api_key:
                self._api_key = op_big_pickle.API_KEY
            # This provider is exclusive to big-pickle; ignore a stale model
            # selection from llm.json.
            self._model = op_big_pickle.MODEL
            # The free tier rejects legacy session IDs (counter 0 / high-half
            # timestamp) and any ID that is not shaped like opencode's.
            if session_id and op_big_pickle.is_valid_session_id(session_id):
                self._session_id = session_id
            else:
                self._session_id = op_big_pickle.generate_id("ses_", descending=True)
            self._request_id = request_id or op_big_pickle.generate_id(
                "msg_", descending=False)
            self._project_id = project_id or op_big_pickle.PROJECT
        elif pid == "opencode":
            # The provider now points at OpenCode Go, which needs the user's
            # own API key. Keep the legacy "public" fallback only for the old
            # free Zen endpoint if the user sets it manually.
            if not self._api_key and "zen/go" not in self._base_url:
                self._api_key = "public"
            # Session id is stable for the whole session (it is persisted by
            # the caller and only rotated on reset); request id identifies the
            # user turn and is shared by all tool-call round-trips within it.
            self._session_id = session_id or _generate_opencode_id("ses_", descending=True)
            self._request_id = request_id or _generate_opencode_id("msg_", descending=False)
            self._project_id = project_id or _OPENCODE_PROJECT
        else:
            self._session_id = None
            self._request_id = None
            self._project_id = None

    def cancel(self):
        """Abort the in-flight request immediately (safe from the UI thread).

        A thread blocked in ``socket.recv()`` is **not** woken by closing the
        response from another thread (the fd stays alive until the interrupted
        call returns), so the worker would hang forever in the stream loop.
        ``shutdown()`` does wake it, so the socket is shut down first; the
        response is then closed in a helper thread because ``close()`` can wait
        on the transport and must never freeze Tk.
        """
        self._cancelled.set()
        with self._cancel_lock:
            stream = self._active_stream
        if stream is None:
            return
        socks = _find_sockets(getattr(stream, "response", None) or stream)
        if not socks:
            socks = _find_sockets(getattr(self, "_client", None))
        for sock in socks:
            try:
                sock.shutdown(_socket.SHUT_RDWR)
            except OSError:
                pass
        _threading.Thread(target=_close_stream_quietly, args=(stream,),
                          daemon=True).start()

    def _set_active_stream(self, stream):
        with self._cancel_lock:
            self._active_stream = stream

    def _clear_active_stream(self, stream=None):
        with self._cancel_lock:
            if stream is None or self._active_stream is stream:
                self._active_stream = None

    def _ensure_client(self):
        if self._client is None:
            from src.llm import ollama
            if ollama.is_ollama_base(self._base_url, self._provider_id):
                self._apply_ollama_context(ollama)
                self._check_ollama_model(ollama)
            if self._provider_id == op_big_pickle.PROVIDER_ID:
                try:
                    http_client = op_big_pickle.build_http_client()
                except Exception as exc:
                    raise RuntimeError(
                        "The 'op-big-pickle' provider requires the 'utls' "
                        "package. Reinstall Elwand or run: pip install utls"
                    ) from exc
                self._client = OpenAI(
                    base_url=self._base_url,
                    api_key=self._api_key,
                    timeout=300,
                    http_client=http_client,
                    default_headers={"User-Agent": op_big_pickle.UA},
                )
            elif self._provider_id == "opencode":
                if "zen/go" in self._base_url and not self._api_key:
                    raise RuntimeError(
                        "The 'opencode' provider uses OpenCode Go and needs "
                        "your own API key. Add it in Settings, or use "
                        "'op-big-pickle' for the free big-pickle tier."
                    )
                # Mimic the official OpenCode client: override the UA; the
                # x-stainless-* headers are removed per request (Omit).
                self._client = OpenAI(
                    base_url=self._base_url,
                    api_key=self._api_key,
                    timeout=300,
                    default_headers={"User-Agent": _OPENCODE_UA},
                )
            else:
                kwargs = {"base_url": self._base_url, "timeout": 300}
                if self._api_key:
                    kwargs["api_key"] = self._api_key
                else:
                    kwargs["api_key"] = ""
                    kwargs["_enforce_credentials"] = False
                self._client = OpenAI(**kwargs)

    def _apply_ollama_context(self, ollama):
        """Use a context-pinned derivative when the provider sets context_limit.

        Ollama's OpenAI endpoint ignores `num_ctx`, so a user-specified context
        is enforced by creating/using `<model>-ctx<N>` (references the base blobs).
        """
        desired = self._provider.get("context_limit")
        if not isinstance(desired, int) or desired <= 0:
            return
        try:
            derived = ollama.ensure_context_model(self._base_url, self._model, desired)
        except Exception:
            return
        if derived:
            self._model = derived

    def _check_ollama_model(self, ollama):
        """Fail early with an actionable message when the model is not pulled."""
        try:
            models = ollama.list_models(self._base_url)
        except Exception:
            return
        if models is None:
            return
        if not models:
            raise RuntimeError(
                "The Ollama server has no models installed. "
                f"Run: ollama pull {self._model}")
        if self._model not in models:
            raise RuntimeError(
                f"Ollama model '{self._model}' is not installed on the server. "
                f"Available: {', '.join(models)}. "
                f"Run: ollama pull {self._model}")

    def _opencode_headers(self):
        if self._provider_id == op_big_pickle.PROVIDER_ID:
            headers = {
                "x-opencode-project": self._project_id,
                "x-opencode-session": self._session_id,
                "x-opencode-session-id": self._session_id,
                "x-opencode-request": self._request_id,
                "x-opencode-client": "cli",
            }
        elif self._provider_id == "opencode":
            headers = {
                "x-opencode-project": self._project_id,
                "x-opencode-session": self._session_id,
                "x-opencode-request": self._request_id,
                "x-opencode-client": "cli",
            }
        else:
            return None
        for k in _STAINLESS_HEADER_KEYS:
            headers[k] = Omit()
        return headers

    def _rate_limit_retry(self, fn, stop_event=None, on_warning=None):
        last = None
        for attempt in range(_RATE_LIMIT_ATTEMPTS):
            if self._cancelled.is_set() or (stop_event is not None and stop_event.is_set()):
                raise RuntimeError("cancelled")
            try:
                return fn()
            except RateLimitError as e:
                if (self._provider_id == op_big_pickle.PROVIDER_ID
                        and op_big_pickle.is_free_limit_error(e)):
                    # The free-tier quota is exhausted for ~12h; retrying is
                    # pointless and would freeze the UI for minutes.
                    raise
                last = e
                if stop_event is not None and stop_event.is_set():
                    raise
                delay = min(_RATE_LIMIT_MAX_DELAY, _RATE_LIMIT_BASE_DELAY * (2 ** attempt))
                if on_warning:
                    try:
                        on_warning(f"Rate limit reached — retrying in {delay}s...")
                    except Exception:
                        pass
                slept = 0.0
                while slept < delay:
                    if self._cancelled.is_set() or (stop_event is not None and stop_event.is_set()):
                        raise e
                    _time.sleep(0.25)
                    slept += 0.25
        raise last

    def _create_stream_attempt(self, m, messages, tools):
        extra = {"tools": tools} if tools else {}
        try:
            return self._client.chat.completions.create(
                model=m,
                messages=self._messages(messages),
                stream=True,
                stream_options={"include_usage": True},
                extra_headers=self._opencode_headers(),
                **extra,
            )
        except RateLimitError:
            raise
        except Exception:
            return self._client.chat.completions.create(
                model=m,
                messages=self._messages(messages),
                stream=True,
                extra_headers=self._opencode_headers(),
                **extra,
            )

    def _messages(self, messages):
        result = []
        system_prompt = self._system_prompt

        # Ignore Elwand's own system messages (state snapshot, progress block,
        # compaction summary) when deciding whether the caller supplied a
        # system prompt; only a real caller prompt (compaction) suppresses the
        # environment block and the skills.
        def _caller_system(msg):
            return (_msg_attr(msg, "role") == "system"
                    and not (_msg_attr(msg, "_is_context")
                             or _msg_attr(msg, "_is_progress")
                             or _msg_attr(msg, "_is_compaction")))

        caller_supplied = any(_caller_system(m) for m in messages)
        skills_block = ""
        try:
            if (self._purpose in ("agent", "consultor")
                    and not caller_supplied):
                from src.llm import skills as _skills
                skills_block = _skills.render_prompt()
        except Exception:
            skills_block = ""
        if skills_block:
            system_prompt = ((system_prompt or "").rstrip()
                             + "\n\n" + skills_block).strip()
        # The environment block goes last: the base prompt + skills stay a
        # stable cacheable prefix and the (dynamic) workspace listing is the
        # only part that changes between turns.
        if self._provider_id == op_big_pickle.PROVIDER_ID:
            # The free tier rejects requests without the OpenCode <env> block.
            # Compaction calls already carry a summary; skip the file listing
            # there to keep the context budget.
            system_prompt = _env.apply_env(
                system_prompt, include_git=True,
                with_files=not caller_supplied)
        elif (self._purpose in ("agent", "consultor")
              and not caller_supplied):
            system_prompt = _env.apply_env(system_prompt, include_git=False)
        if system_prompt:
            result.append(
                {"role": "system", "content": system_prompt})
        if self._purpose == "agent":
            result.append({"role": "system", "content": "[MODE: AGENT] You may use tools via the function calling API. Never use XML or markup to invoke tools."})
        else:
            result.append({"role": "system", "content": (
                "[MODE: CONSULTOR] You may use only read-only tools for research and "
                "inspection: check_status, check_machine, check_domain, check_inventory, "
                "check_hash, check_shells, check_navigations, check_fuzz_results, webfetch, "
                "websearch, list_repo, read, grep, glob, progress_append "
                "(append-only to reports/progress.md), nslookup, "
                "list_interfaces, ping, dicma_generate_users, dicma_find_related, "
                "dicma_generate_passwords, dicma_generate_rules. All other mutation, "
                "scanning, and attack tools are disabled — do NOT attempt to call them."
            )})
        for m in messages:
            if isinstance(m, dict) and "_elwand_mode" in m:
                m = {k: v for k, v in m.items() if k != "_elwand_mode"}
            result.append(m)
        return result

    def chat(self, messages, model=None, stream=False, **kwargs):
        self._ensure_client()
        m = model or self._model

        def _call():
            return self._client.chat.completions.create(
                model=m,
                messages=self._messages(messages),
                stream=stream,
                extra_headers=self._opencode_headers(),
                **kwargs,
            )

        return self._rate_limit_retry(_call)

    def chat_stream(self, messages, model=None):
        self._ensure_client()
        m = model or self._model

        def _call():
            return self._client.chat.completions.create(
                model=m,
                messages=self._messages(messages),
                stream=True,
                extra_headers=self._opencode_headers(),
            )

        return self._rate_limit_retry(_call)

    def chat_text_stream(self, messages, stop_event=None):
        """Stream a one-shot text completion, abortable via cancel()/stop_event."""
        self._ensure_client()
        self._cancelled.clear()
        m = self._model

        def _stopped():
            return self._cancelled.is_set() or bool(stop_event and stop_event.is_set())

        try:
            stream = self._rate_limit_retry(
                lambda: self._create_stream_attempt(m, messages, None),
                stop_event=stop_event,
            )
        except Exception:
            if _stopped():
                return ""
            raise
        self._set_active_stream(stream)
        parts = []
        try:
            for chunk in stream:
                if _stopped():
                    try:
                        stream.close()
                    except Exception:
                        pass
                    return ""
                if getattr(chunk, "choices", None):
                    delta = chunk.choices[0].delta
                    if delta is not None and getattr(delta, "content", None):
                        parts.append(delta.content)
        except Exception:
            if _stopped():
                return ""
            raise
        finally:
            self._clear_active_stream(stream)
        return "".join(parts)

    def chat_text(self, messages, model=None, **kwargs):
        """Return the assistant text for a one-shot prompt.

        `op-big-pickle` must use the streaming/tool-bearing path required by
        the free tier; every other provider keeps the previous `chat()`
        behavior.
        """
        if self._provider_id == op_big_pickle.PROVIDER_ID:
            return self.raw_complete(messages, model=model, **kwargs)
        resp = self.chat(messages, model=model, **kwargs)
        return resp.choices[0].message.content if resp and resp.choices else ""

    def raw_complete(self, messages, model=None, **kwargs):
        """Return the assistant text for a verbatim (self-contained) prompt.

        The opencode free tier (and the dedicated `op-big-pickle` provider)
        only serves requests that look like the official client, i.e. they
        must be **streaming and carry the tool schemas**; `tool_choice="none"`
        keeps the model from actually calling a tool. Other providers use a
        plain (non-streaming) request.
        """
        self._ensure_client()
        m = model or self._model

        if self._provider_id not in ("opencode", op_big_pickle.PROVIDER_ID):
            resp = self._rate_limit_retry(
                lambda: self._client.chat.completions.create(
                    model=m, messages=messages,
                    extra_headers=self._opencode_headers(), **kwargs,
                )
            )
            return resp.choices[0].message.content

        from src.llm.tools import TOOLS as _TOOLS

        msgs = (op_big_pickle.with_env(messages)
                if self._provider_id == op_big_pickle.PROVIDER_ID
                else messages)

        def _call(use_tool_choice):
            kw = dict(kwargs)
            if use_tool_choice:
                kw["tool_choice"] = "none"
            return self._client.chat.completions.create(
                model=m, messages=msgs, tools=_TOOLS, stream=True,
                extra_headers=self._opencode_headers(), **kw,
            )

        try:
            stream = self._rate_limit_retry(lambda: _call(True))
        except RateLimitError:
            raise
        except Exception as e:
            if "tool_choice" not in str(e).lower():
                raise
            stream = self._rate_limit_retry(lambda: _call(False))

        parts = []
        for chunk in stream:
            if not getattr(chunk, "choices", None):
                continue
            delta = chunk.choices[0].delta
            if delta is not None and delta.content:
                parts.append(delta.content)
        return "".join(parts)

    def chat_with_tools(self, messages, on_tool=None, model=None, tool_context=None, on_text=None, stop_event=None, on_warning=None, allowed_tools=None, on_flush=None, on_tool_start=None):
        from src.llm.tools import TOOLS as _TOOLS, execute as _execute

        self._ensure_client()
        self._cancelled.clear()
        m = model or self._model
        consecutive_xml_errors = 0
        self._safe_len = len(messages)

        def _stopped():
            return self._cancelled.is_set() or bool(stop_event and stop_event.is_set())

        def _persist():
            if tool_context and hasattr(tool_context, '_save_session'):
                try:
                    tool_context._save_session()
                except Exception:
                    pass

        def _abort(stream):
            try:
                stream.close()
            except Exception:
                pass
            response = getattr(stream, "response", None)
            if response is not None:
                try:
                    response.close()
                except Exception:
                    pass

        while True:
            if _stopped():
                return None
            # Repair the tool-call history before every request so a previous
            # interruption can never cause an orphaned tool_calls error.
            validate_messages(messages)
            self._safe_len = len(messages)
            try:
                stream = self._rate_limit_retry(
                    lambda: self._create_stream_attempt(m, messages, _TOOLS),
                    stop_event=stop_event, on_warning=on_warning,
                )
            except Exception:
                if _stopped():
                    return None
                raise
            self._set_active_stream(stream)
            content_parts = []
            tool_calls = {}
            finish_reason = None
            try:
                for chunk in stream:
                    if _stopped():
                        _abort(stream)
                        return None
                    if getattr(chunk, 'usage', None):
                        self.last_prompt_tokens = chunk.usage.prompt_tokens
                        if tool_context and not getattr(tool_context, '_closing', False):
                            tool_context._total_api_tokens = chunk.usage.prompt_tokens
                            try:
                                tool_context.after(0, tool_context._update_mode_prompt)
                            except RuntimeError:
                                pass
                    if not chunk.choices:
                        continue
                    choice = chunk.choices[0]
                    delta = choice.delta
                    if delta is not None:
                        if delta.content:
                            content_parts.append(delta.content)
                            if on_text:
                                try:
                                    on_text(delta.content)
                                except RuntimeError:
                                    pass
                        if delta.tool_calls:
                            for tc in delta.tool_calls:
                                acc = tool_calls.setdefault(tc.index, {"id": "", "name": "", "arguments": ""})
                                if tc.id:
                                    acc["id"] = tc.id
                                if tc.function is not None:
                                    if tc.function.name:
                                        acc["name"] += tc.function.name
                                    if tc.function.arguments:
                                        acc["arguments"] += tc.function.arguments
                    if choice.finish_reason:
                        finish_reason = choice.finish_reason
            except Exception:
                if _stopped():
                    return None
                raise
            finally:
                self._clear_active_stream(stream)

            content = "".join(content_parts)
            if on_flush:
                try:
                    on_flush()
                except RuntimeError:
                    pass

            if finish_reason == "tool_calls" and tool_calls:
                if _stopped():
                    return None
                consecutive_xml_errors = 0
                tool_calls_list = [
                    {
                        "id": tool_calls[i]["id"],
                        "type": "function",
                        "function": {
                            "name": tool_calls[i]["name"],
                            "arguments": tool_calls[i]["arguments"],
                        },
                    }
                    for i in sorted(tool_calls)
                ]
                boundary = len(messages)
                messages.append({
                    "role": "assistant",
                    "content": content or None,
                    "tool_calls": tool_calls_list,
                })
                _persist()
                try:
                    for i in sorted(tool_calls):
                        tc = tool_calls[i]
                        args = {}
                        try:
                            import json
                            args = json.loads(tc["arguments"])
                        except Exception:
                            pass
                        allowed = (allowed_tools is None
                                   or tc["name"] in allowed_tools)
                        if allowed and on_tool_start:
                            try:
                                on_tool_start(tc["name"], args, tc["id"])
                            except Exception:
                                pass
                        if allowed:
                            result = _execute(tc["name"], args, tool_context)
                        else:
                            result = f"Tool '{tc['name']}' is not available in consultor mode (read-only tools only)."
                        if on_tool:
                            try:
                                on_tool(tc["name"], args, result, tc["id"])
                            except TypeError:
                                on_tool(tc["name"], args, result)
                        messages.append({
                            "role": "tool",
                            "tool_call_id": tc["id"],
                            "content": result,
                        })
                        _persist()
                except Exception:
                    # Never leave an assistant tool_calls message without its
                    # results: roll the whole batch back to a valid boundary.
                    del messages[boundary:]
                    raise
                self._safe_len = len(messages)
                if _stopped():
                    return None
                if tool_context and hasattr(tool_context, '_compact_if_needed'):
                    try:
                        if tool_context._compact_if_needed():
                            self._safe_len = len(messages)
                    except Exception:
                        pass
                continue

            if not content:
                return None

            if _XML_TOOL_PATTERN.search(content):
                consecutive_xml_errors += 1
                if on_warning:
                    try:
                        on_warning("Tool calling error")
                    except RuntimeError:
                        pass
                if consecutive_xml_errors >= 5:
                    return content
                messages.append({"role": "assistant", "content": content})
                messages.append({
                    "role": "system",
                    "content": (
                        "INVALID TOOL CALL FORMAT. You used XML tags like "
                        "<invoke> which is not supported. You MUST use the "
                        "proper function calling mechanism to invoke tools. "
                        "The tool was NOT executed — nothing happened. "
                        "Do NOT emit raw XML. Retry your tool calls correctly."
                    ),
                })
                _persist()
                continue

            consecutive_xml_errors = 0
            return content

    @property
    def provider_id(self):
        return self._provider_id

    @property
    def model(self):
        return self._model

    @property
    def base_url(self):
        return self._base_url
