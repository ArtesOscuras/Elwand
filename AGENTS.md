# AGENTS.md

# Elwand (Your AI-Powered Security Workbench)

## Project Overview

Elwand is a Python-based penetration testing platform that provides both a command-line interface and a graphical user interface within the same application.

The application is intended to assist security professionals during assessments by combining interactive workflows, browser navigation recording, and structured data visualization.

The project must remain maintainable, portable, and suitable for installation through `pipx`.

---

## Core Principles

* Prioritize simplicity and maintainability.
* Minimize external dependencies whenever possible.
* Avoid introducing heavy frameworks unless there is a clear and justified benefit.
* Preserve backward compatibility unless explicitly instructed otherwise.
* Favor explicit, readable code over clever implementations.
* Keep the project compatible with Python 3.11 or newer.

---

## Architecture Overview

The application consists of two major UI areas:

### Lower Section: Interactive Console

The bottom portion of the interface contains an interactive console.

This console allows users to operate Elwand through command-line interactions while the graphical interface remains active.

Features implemented for the GUI should not break console-based workflows, and vice versa.

---

### Upper Section: Views

The upper portion of the interface displays graphical views.

These views present information that Elwand has collected and stored in its databases during operation.

Views should primarily act as visual representations of persisted data rather than independent sources of truth.

---

### Navigation Bar

The navigation bar is implemented in:

```
src/gui/views/nav.py
```

It is located at the top of the views section.

The nav bar includes a **settings gear icon** (`settings.png`, `icons.scaled(34)`) on the far left that opens `SettingsDialog` via a callback (`set_settings_callback(fn)`) registered by `App.__init__` **before** `_register_views()` so the callback is available when views construct their nav bars. The icon follows the same hover pattern as buttons (`bg="#000000"` → `bg="#222222"`, no cursor change).

When modifying navigation behavior:

* Preserve consistency across all views.
* Avoid introducing view-specific hacks.
* Keep navigation logic centralized whenever possible.

### Main Window and Fullscreen

The main window opens in **true fullscreen** (`self.attributes("-fullscreen", True)`). It is applied via `self.after(0, self._enter_fullscreen)` so it runs after the window is mapped; `_enter_fullscreen` re-measures the active view's labels (`_refresh_labels`) to avoid the macOS Aqua stale-metrics issue. `F11` toggles fullscreen (`_toggle_fullscreen`); on macOS `<Command-Control-f>` is bound as well because the system may intercept F11 for "Show Desktop". A centered restore geometry (90% of the screen, capped at 1280x800) is set before entering fullscreen so leaving it does not drop to the 800x600 minimum.

Dialog sizing is handled by the central `windowing` module (see "Modal Dialogs and Cross-Platform `grab_set()`"); the main window geometry itself is not run through it.

---

### Keyboard Shortcuts

App-wide shortcuts are registered in **one place**: `App._bind_global_shortcuts()` (called from `App.__init__`), using `bind_all` so they fire regardless of which widget (or dialog) has focus. Every shortcut binds **both** `<Control-...>` (Linux/Windows) and `<Command-...>` (macOS) so the same behaviour works everywhere.

| Shortcut | Action |
|---|---|
| `Ctrl/Command+F` | Focus the console input |
| `F11` / `Cmd+Ctrl+F` (macOS) | Toggle fullscreen |
| `Ctrl/Command+W` | Close the topmost dialog (`_close_active_dialog`) — no-op if none is open |
| `Ctrl/Command+Q` | Quit the whole application (`_quit_app` → `_on_close`) |
| `Esc` (console, no autocomplete popup) | Interrupt the running agent/consultor exchange (`_stop_llm`) |

`_close_active_dialog` finds the open dialog via `grab_current()` (falling back to the focused widget's toplevel) and closes it by **invoking its `WM_DELETE_WINDOW` protocol handler** (so per-dialog cleanup runs), falling back to `destroy()` when none is set. When adding a new global shortcut, add it to `_bind_global_shortcuts()` (not scattered `bind` calls) and bind both `Control` and `Command`.

**Shell terminals** (`src/gui/views/shell_detail.py`, inherited by `ReverseShellDetailView`/`SSHDetailView`) follow real-terminal conventions: `Ctrl+C` is **always** sent to the target as SIGINT (never copies), so copy with `Ctrl+Shift+C` (or `Cmd+C` on macOS / `Ctrl+Insert`), and paste with `Ctrl+Shift+V` (or `Cmd+V` / `Shift+Insert`); `Cmd+A` selects all on macOS. Mouse drag selects text normally. While a selection exists, `_append_output` does **not** auto-scroll, and typing clears the selection and goes to the prompt (never edits the output). The terminal uses real Tk marks (`freeze`, `prompt`) rather than index strings so appended output stays in order before the prompt after any selection. Reverse/SSH shells keep a one-space local prompt separator; the remote prompt's trailing space is dropped when it would double that gap. Elwand-driven commands (the reverse-shell `stty rows/cols` resize and the listener's PTY-upgrade commands) are rendered in grey — the prompt line that runs them, the command and its output — via the `auto` tag: `shell_db.set_auto_output(sid, duration)` marks all output in that window, `append_output` stores `(text, auto)` and `drain_output` returns those segments, and the view's `_send_auto()` echoes the command in grey and strips its remote echo. Only the final prompt (the last line) is left white — intermediate prompts stay grey — and a view-sent auto command ends the window when its prompt arrives; typing or pressing Return also ends it and whitens the current prompt, so the user's next command starts on a normal prompt. User commands stay bright. Pressing Return on an empty line in a reverse/SSH terminal sends the blank line to the target (the empty echo is stripped) so the remote prints a fresh prompt, matching a real shell; other shell types just open a new local prompt. The listener upgrades a non-PTY reverse shell with a Python `pty` wrapper (it does not call `tcgetattr` on the socket, so it also works with `/dev/tcp` bash) or `script`, then runs `stty sane` so ISIG/Ctrl+C are enabled. Ctrl+C starts a local discard (`shell_db.start_discard`): pending output is dropped and incoming output is reduced to the last 4 KB until it is quiet for 0.4 s, so the terminal returns to a prompt immediately while the remote processes SIGINT. The listener/PTY readers use 64 KB reads and a 256 KB socket receive buffer so the remote `pty.spawn` is not blocked by output backpressure and can read the SIGINT. `_resize_terminal` remembers the last `(rows, cols)` and only re-sends `stty`/`resize_pty` when the size actually changes (the `<Configure>` debounce and the activation resize would otherwise send it twice). The remote echo of a typed/auto command is stripped with a small cross-chunk buffer (`_resolve_echo`), so an echo split across reads is not duplicated. Long outputs are bounded: `shell_db` caps the pending buffer (800k chars; drops the oldest to 400k and marks `_truncated`, shown as `[output truncated]` in the title). While the backlog stays >400k and output is recent (<0.5 s) the view pauses rendering (`[flooding…]`) so the GUI stays responsive; it drains 150k chars per poll normally, 50k/100ms when the backlog exceeds 400k (`buffer_chars`), trims the line Text to `_MAX_TERM_LINES`/`_MAX_TERM_CHARS` (5k lines/400k chars, skipped while a selection exists), scrolls once per batch, uses `wrap=char`, and no longer keeps a whole-text `protected` tag (it was O(n) per key). `shell_db.append_output` no longer logs per chunk and caps the agent buffer.

**Raw terminal (reverse/SSH):** the `Raw` toggle switches the view to a real VT screen, rendered from `pyte.Screen` (pure-Python dependency `pyte`, added to `pyproject.toml`). Keys are sent raw via `send_raw` (imported from `src.shells`): arrows/Home/End/PgUp/PgDn/F1–F12, `Ctrl+C` (`\x03`), `Ctrl+L` (`\x0c`), `Ctrl+O`/`Ctrl+X` for nano, etc.; copy stays `Ctrl+Shift+C`/`Cmd+C`, and paste sends the clipboard. The screen is re-rendered with tags for fg/bg/bold/underline/reverse and pauses while a selection exists. Alternate-screen sequences (`?1049h/l`, `?47`, `?1047`) are tracked; turning Raw off while a full-screen app is active asks for a second click. It also switches automatically: a line-mode output batch containing an alternate-screen enter sequence enters raw (feeding that batch to `pyte`), and leaving the alternate screen returns to line mode; the manual toggle remains for explicit use. Entering/exiting raw syncs the TTY size (`stty`/`resize_pty`) and sends a newline for a fresh prompt. The toggle is only shown for reverse/SSH (not FTP/SFTP/WinRM). `shell_db.append_output` keeps `\r` intact for `pyte`; the line mode (and `drain_agent_output`) normalizes CR/LF when consuming output, and the raw grid uses the last `(rows, cols)` sent to the TTY (`_last_tty_size`) so its columns/rows match the remote app.

---

### Mouse and Clickable Elements

Elwand uses a **hover-only** interaction model. The mouse cursor never changes (`cursor` is always the system default, never `"hand2"`). Clickability is communicated through visual hover effects:

**Clickable text** (nav links, machine names, domain links, hash types, etc.):
- Normal state: no underline, `fg="#ffffff"` (bright) or `fg="#888888"` (muted)
- Hover state: **underline** + slightly lighter color
- Pattern: `<Enter>` sets `font=(..., "underline")`, `<Leave>` restores

```python
btn.bind("<Enter>", lambda e: btn.config(font=fonts.view_font_bold_under(11)))
btn.bind("<Leave>", lambda e: btn.config(font=fonts.view_font_bold(11)))
```

**Buttons** (clickable Labels styled as buttons):
- Normal state: `bg="#222222"`
- Hover state: `bg="#333333"` (subtle lightening)
- Pattern: `<Enter>` sets `bg="#333333"`, `<Leave>` restores `bg="#222222"`

```python
btn.bind("<Enter>", lambda e: btn.config(bg="#333333"))
btn.bind("<Leave>", lambda e: btn.config(bg="#222222"))
```

**Rules:**
- Never set `cursor="hand2"` or any custom cursor.
- Do not change font weight on hover (bold stays bold, regular stays regular).
- For underlined hover on bold text, use `view_font_bold_under(size)` which preserves `"bold"` weight while adding underline.
- All text widgets (non-clickable) set `cursor=""` explicitly to prevent I-beam on disabled widgets.
- This section covers the general model. For `Toplevel` dialogs follow the dedicated **"Dialog Aesthetic Guide"** (`src/gui/theme.py`), which builds on these rules and forbids `tk.Checkbutton`/`tk.Radiobutton` and `relief=tk.RAISED`.

---

### Event Bus (`src/event_bus.py`)

The event bus decouples background threads (scanner, tools) from the GUI main thread.

* Background threads call `event_bus.submit({"type": "...", ...})` without touching tkinter.
* The `EventAggregator` drains events from a thread-safe queue and delivers them to the main thread in batches via `root.after()`.
* Default flush interval: 300ms (configurable). If the queue fills, flushes every 10ms with a max of 15 events per batch to prevent Tcl bridge saturation.
* All GUI callbacks (`_process_scanner_events`) run exclusively in the main thread.

Future tools (hydra, hashcat) should follow the same pattern: submit events to the bus, never call `after()` or touch tkinter from worker threads/processes.

---

### Named Fonts and Zoom (`src/gui/fonts.py`)

The application uses **named tkinter fonts** for all view components. This enables live zoom via named font reconfiguration — when `fonts.set_view_scale(factor)` is called, ALL widgets using `view_font(N)` or `view_font_bold(N)` update their font size instantly without requiring widget re-creation.

Key functions:

* `view_font(size)` / `view_font_bold(size)` — return named `tkinter.font.Font` objects.
* `view_font_under(size)` / `view_font_bold_under(size)` — underlined variants for hover effects.
* `set_view_scale(factor)` — reconfigures all named fonts. Clamped to [0.5, 4.0].
* `set_root(root)` — must be called once after `tk.Tk()` is created, before any view is instantiated.

When adding new views, **always use `view_font` / `view_font_bold` instead of raw font tuples**. This ensures the view responds to zoom without additional work.

**Icons (`src/gui/icons.py`):** icon sizes are reference sizes that must be scaled with `icons.scaled(base)`, which multiplies by the global scale (`windowing.ui_scale() * fonts.view_scale()`). Pass the scaled value to `icons.icon(name, size=icons.scaled(base))` and use the same value in any manual pixel layout (row widths, tab stops), otherwise icons and columns will drift after a zoom or on a HiDPI screen. `icons.delete_icon()` and `all_icons()` already scale internally. On zoom, `nav._zoom()` calls `set_zoom_callback` (wired by `App._on_zoom_changed`) to force the active view to re-render so the new icon sizes take effect immediately.

---

### GUI Layout Stability on macOS Aqua

Tkinter on macOS Aqua has a known issue where `Label` widgets created before their parent window is fully mapped cache incorrect font metrics. This causes navigation bars, view titles, and other `Label`-based components to render with compressed or incorrect sizing. The layout corrects itself only when an explicit widget reconfiguration (e.g., font change on hover) triggers a full re-measurement.

**Symptoms:**

* Navigation bar buttons appear compressed (too close together) and spread apart only when the mouse hovers over them.
* View titles appear clipped or truncated.
* The problem occurs on every application startup and every GUI resize.
* Switching away from the window and back (alt+tab) temporarily fixes the layout, as does pressing Tab or clicking a nav button.

**Root Cause:**

All views are constructed during `_register_views()` (called from `App.__init__`). At construction time, each view calls `_build_ui()` which creates its widget tree — including the nav bar and title labels — but the view has not yet been gridded into the visualizer. The parent widget width is 1 pixel.

`tk.Label` (and the underlying Tcl `label` widget) calculates its preferred size using CoreText font metrics. On macOS, these metrics may be computed differently when the parent is unmapped or has a degenerate width. The cached preferred size persists even after the view is later gridded at its real width, because `Label` does not re-measure unless explicitly reconfigured (e.g., via `config(font=...)`).

When the user hovers over a nav button, the `<Enter>` handler calls `btn.config(font=hover_font)`, which triggers a full re-measurement of the Label. The new preferred size is correct (computed against the now-mapped parent), and the `pack` layout manager recalculates positions. This is why the layout "fixes itself" on hover.

After `set_initial_zoom()` (which calls `fonts.set_view_scale()`), all named fonts are reconfigured with new sizes. This triggers a resize of all Labels using those fonts, but the Labels again use potentially-stale metrics from before the view was properly mapped.

**Solution (implemented in `src/gui/visualizer.py`):**

After every view activation (`activate_view()`), and after the initial zoom configuration in `App.__init__`, force all `Label` widgets in the active view to re-measure by calling a recursive `_refresh_labels()` helper, then process pending geometry with `update_idletasks()`.

```python
# visualizer.py - activate_view()
self._active_view.grid(row=0, column=0, sticky="nsew")
self._active_view.on_activate()
self.winfo_toplevel().update_idletasks()
self._active_view.update_idletasks()
self._refresh_labels(self._active_view)
self.winfo_toplevel().update_idletasks()
```

```python
# visualizer.py - _refresh_labels (static method)
@staticmethod
def _refresh_labels(widget):
    if isinstance(widget, tk.Label):
        try:
            f = widget.cget("font")
            if f:
                widget.config(font=f)  # idempotent, forces re-measurement
        except Exception:
            pass
    for child in widget.winfo_children():
        Visualizer._refresh_labels(child)
```

The same `_refresh_labels()` call is made in `App.__init__` after `set_initial_zoom()` to handle the startup zoom configuration:

```python
# app.py - after set_initial_zoom()
self.visualizer.winfo_toplevel().update_idletasks()
self.visualizer._refresh_labels(self.visualizer.get_active_view())
self.visualizer.winfo_toplevel().update_idletasks()
```

**Rules for future development:**

* Do NOT modify the navigation bar layout from `pack` to `grid` or vice versa — the original `pack`-based centering with expandable springs is correct and must be preserved.
* Do NOT add `<Configure>` event handlers to nav bar frames as a workaround — these fire unpredictably on macOS and cause multiple redundant layout passes.
* When adding new views with `Label`-based components (titles, nav bars, headers), the `_refresh_labels` mechanism in `activate_view()` handles them automatically — no per-view workaround is needed.
* If a new view is constructed AFTER the initial `activate_view("tools")` call (e.g., lazy-created detail views), it will be built when the visualizer is already mapped, so its Labels will have correct metrics from the start. Only views created during startup registration are affected.

---

### Dialog Aesthetic Guide (`src/gui/theme.py`)

Every `tk.Toplevel` dialog shares **one minimalist look**, defined once in `src/gui/theme.py` (palette + `install()` + widget factories). The reference look is the **Fuzzer** tab style combined with the **WifiOperator** flat controls. Do **not** re-style a dialog inline — import `theme` and use it. This keeps all dialogs visually identical and zoom-aware.

#### 1. Fonts (mandatory)

Every widget and ttk style uses the **bundled named fonts** via `fonts.view_font(size)` / `fonts.view_font_bold(size)`. Never raw tuples (`("Helvetica", 10)`) or OS font names. Because they are named fonts, `fonts.set_view_scale()` reconfigures them and the whole dialog (including ttk tabs/comboboxes) follows live zoom. All theme factories already do this correctly.

#### 2. Palette (import from `theme`, never hardcode)

| Constant | Value | Use |
|---|---|---|
| `theme.BG` | `#111111` | dialog background |
| `theme.PANEL` | `#000000` | list/text/entry surfaces |
| `theme.FG` | `#ffffff` | primary text |
| `theme.MUTED` | `#888888` | labels, section headers, inactive state |
| `theme.SUCCESS` | `#00cc66` | success log |
| `theme.ERROR` | `#f44747` | error log / warnings |
| `theme.INFO` | `#5ba3ec` | info accents |
| `theme.WARN` | `#ce9178` | warnings |
| `theme.SEL_BG` | `#2d6cdf` | active/selected highlight (toggles, segments, listbox selection) |
| `theme.BTN_BG` | `#222222` | button / toggle inactive background |
| `theme.BTN_HOVER` | `#333333` | button / toggle hover, selected tab |
| `theme.SCROLL_BG` / `SCROLL_ACTIVE` / `TROUGH` | `#333333` / `#555555` / `#1a1a1a` | scrollbars |
| `theme.BORDER` | `#333333` | subtle borders |

#### 3. Tabs (`ttk.Notebook`)

The global look is set **once** by `theme.install()` in `App.__init__` (after `fonts.init()`/`windowing.init()`, before any dialog is created):

```python
style.configure("TNotebook", background=theme.BG, borderwidth=0)
style.configure("TNotebook.Tab", background="#222222", foreground=theme.FG,
                padding=[20, 6], font=fonts.view_font(10), borderwidth=0)
style.map("TNotebook.Tab", background=[("selected", "#333333")])
```

ttk styles are **global per interpreter**, so a dialog must **never** call `style.configure("TNotebook.Tab", ...)` or `style.theme_use(...)` — doing so silently overrides the shared look for every other dialog. Just create the `ttk.Notebook` and add frames.

#### 4. Buttons — flat, hover-only

Use `theme.button(parent, text, command=...)`. It returns a flat `tk.Label` (no `relief`, no border) with the standard hover (`#222222` → `#333333`) and `cursor=""`. It also exposes `.enable()` / `.disable()` (disabled = dimmed to `BG`/`MUTED` and ignores clicks). **Never** use `relief=tk.RAISED`/`bd=1` or `tk.Button`.

```python
btn = theme.button(frame, "  Start  ", command=self._start)
btn.pack(side=tk.RIGHT, padx=(5, 0))
```

#### 5. Toggles & segmented controls — **no bright checkboxes**

The default `tk.Checkbutton` / `tk.Radiobutton` indicator renders as a **bright white box** on Linux regardless of `selectcolor` — never use them in dialogs. Instead:

* **`theme.Toggle(parent, text, variable=<BooleanVar>, command=...)`** — a Label on/off switch. Wraps an optional `BooleanVar` (so existing `.get()`/`.set()` code keeps working); highlights with `SEL_BG` when on, `BTN_BG`/`MUTED` when off. Has `.pack()`/`.grid()`/`.config()`/`.get()`/`.set()`/`.refresh()`.
* **`theme.Segmented(parent, [(value, label), ...], variable, command=...)`** — a row of mutually-exclusive Label options for mode/protocol selection; active option uses `SEL_BG`.

#### 6. Lists, entries, output, scrollbars

* `theme.listbox(parent, height=...)` — `PANEL` surface, `SEL_BG` selection, no border, `exportselection=False`.
* `theme.scrollbar(parent, widget)` — styled (`SCROLL_BG`/`TROUGH`/`SCROLL_ACTIVE`), wired to the widget's `yview`.
* `theme.entry(parent, textvariable=..., width=..., center=...)` — `PANEL` surface, flat, no highlight ring.
* `theme.output(parent, height=...)` — disabled `Text` with the `success` / `error` / `info` / `muted` tags preconfigured; enable it around inserts as usual.
* `theme.combo(parent, textvariable=..., values=..., width=...)` — dark `ttk.Combobox` (styled globally). On macOS, where ttk readonly comboboxes ignore the dark theme, prefer `tk.OptionMenu` styled with `theme.PANEL`/`theme.BTN_HOVER`.

#### 7. Spacing & layout

* Size dialogs with `windowing.size_dialog(...)` (see "DPI-aware sizing"); never hardcode pixels.
* Outer padding `padx/pady = 15`; inner groups `10`; tight control rows `4`–`6`. Buttons use `padx=15, pady=6` (compact rows `padx=10, pady=4`).
* Section headers: `tk.Label(..., fg=theme.MUTED, font=fonts.view_font_bold(10 or 11))`.
* Keep `self.protocol("WM_DELETE_WINDOW", self._on_close)` and the modal pattern (below).

#### 8. Checklist for a new/changed dialog

- [ ] Imports `theme` and uses `theme.*` constants (no hardcoded hex).
- [ ] Creates `ttk.Notebook` without any local `style.configure`/`theme_use`.
- [ ] All buttons via `theme.button` (flat, no `relief=tk.RAISED`).
- [ ] No `tk.Checkbutton`/`tk.Radiobutton` — use `theme.Toggle`/`theme.Segmented`.
- [ ] List/text/entry/scrollbar via the factories.
- [ ] Fonts only via `fonts.view_font*`.
- [ ] `windowing.size_dialog` + `wait_visibility()` before `grab_set()`.

#### 9. Minimal example

```python
import tkinter as tk
from tkinter import ttk
from src.gui import fonts, theme, windowing

class ExampleDialog(tk.Toplevel):
    def __init__(self, parent):
        super().__init__(parent)
        self.title("Example")
        windowing.size_dialog(self, 600, 400)
        self.configure(bg=theme.BG)
        self.transient(parent)

        nb = ttk.Notebook(self)                    # tabs come from theme.install()
        nb.grid(row=0, column=0, sticky="nsew")

        tab = tk.Frame(nb, bg=theme.BG)
        nb.add(tab, text="Main")

        tk.Label(tab, text="Mode", fg=theme.MUTED, bg=theme.BG,
                 font=fonts.view_font_bold(11)).grid(row=0, column=0, sticky="w",
                                                     padx=15, pady=(10, 4))
        self._mode = tk.StringVar(value="a")
        theme.Segmented(tab, [("a", "Option A"), ("b", "Option B")],
                        self._mode).grid(row=0, column=1, sticky="w")

        self._light = tk.BooleanVar(value=False)
        theme.Toggle(tab, "Light mode", variable=self._light).grid(
            row=1, column=1, sticky="w", padx=15, pady=4)

        theme.button(tab, "  Close  ", command=self.destroy).grid(
            row=2, column=1, sticky="e", padx=15, pady=(10, 15))

        self.update_idletasks()
        self.wait_visibility()
        self.grab_set()
```

---

### Modal Dialogs and Cross-Platform `grab_set()`

When opening a `tk.Toplevel` dialog that uses `grab_set()` (modal behavior), always call `self.wait_visibility()` before `self.grab_set()`. Without this, Linux X11/Wayland window managers may not have finished mapping the window, causing `tkinter.TclError: grab failed: window not viewable`.

**Correct pattern:**

```python
self.transient(parent)
# Build ALL widgets here (labels, entries, buttons, etc.)
self.minsize(width, 1)      # minimum width, let height be natural
self.update_idletasks()     # force layout calculation
self.wait_visibility()      # must precede grab_set on Linux
self.grab_set()
```

**Important:** Build all widgets **before** `wait_visibility()` so the dialog sizes to its natural content height. Avoid fixed `geometry("WxH")` — prefer `minsize(width, 1)` for minimum width and let the grid/pack layout determine the height. This prevents empty wasted space at the bottom of the dialog.

**DPI-aware sizing (`src/gui/windowing.py`):** never hardcode a dialog's pixel size. Use the central helper so dialogs scale with the display DPI (Linux X11/Wayland is not HiDPI-aware in Tk, so raw pixel sizes look tiny on high-DPI screens):

```python
from src.gui import windowing

windowing.size_dialog(self, 800, 700)                        # reference size at 96 DPI
windowing.size_dialog(self, 900, 640, min_w=760, min_h=520)  # + scaled minimum size
windowing.min_size(dialog, 620, 1)                           # for content-sized dialogs
```

`windowing.init(root)` is called once in `App.__init__` (right after `elwand_settings.load()`). On Linux it sets `tk scaling` from the display DPI and multiplies reference sizes by `dpi/96` (clamped to 95% of the screen); on macOS it is a no-op, preserving the tuned look. Override with the `ELWAND_UI_SCALE`/`ELWAND_DPI` env vars or the `ui_scale` key in `settings.json`.

This pattern is already used in `HashcatDialog`, `InitDialog`, `_CredentialGenerator`, `SettingsDialog`, `_AddUserDialog`, `_AddPersonDialog`, `_UserEditDialog`, `_PersonEditDialog`, and others. New dialogs must follow it.

**File choosers (`windowing.ask_open_file` / `windowing.ask_save_file`):** never call `tkinter.filedialog.askopenfilename`/`asksaveasfilename` directly. Use the central helpers, which force `parent=` to the active window (normalized to its toplevel). Without a parent, on Linux the file chooser can open **behind** the modal dialog (`grab_set`) and be unreachable. The parent may be a `Toplevel` or any widget (a `Frame` is resolved to its toplevel).

On **macOS/Windows** the helpers use the **native** chooser. On **Linux**, Tk's classic chooser has a light background that clashes with the dark theme, so the helpers use the themed in-app chooser `src/gui/file_dialog.py` (`FileChooser`): a minimal dark `Toplevel` built with `theme.*` factories (path entry + `Up`, file list with `[dir]` markers, file-name entry, file-type combo, Cancel/Open-Save buttons), with directory navigation on double-click, `Enter` to accept, and `defaultextension` applied on save. Keep it themed (no `relief=tk.RAISED`, named fonts, `theme` colors) and modal via `wait_visibility()` before `grab_set()`.

---

### Path Centralization (`src/elwand_paths.py`)

All filesystem paths are defined in a single module. Never use `os.path.dirname(__file__)` to locate resources.

* **Package data** (bundled with pipx): `fonts_dir()`, `icons_dir()`, `hashcat_db()`, `logs_dir()`, `stock_lst_dir()`, `stock_rules_dir()`.
* **Global** (shared by every work session): `settings_file()`, `models_catalog_file()`, `chrome_profile_dir()`, `antibot_profile_dir()`, `rt2800_*`, `global_lst_dir()`/`global_rules_dir()` (downloaded/shared dictionaries), `global_home()`.
* **Per-session, internal** (session dir root, created on demand, never written by the agent): `databases_dir()`, `credentials_dir()`, `handshakes_dir()`, `runtime_logs_dir()`, `session_file()`.
* **Per-session, working directory** (`workingdirectory()`, the agent's cwd): `reports_dir()`, `lst_dir()`, `rules_dir()`, `navigations_dir()`, `pocs_dir()`, `cache_dir()` — all resolve under `<session>/workingdirectory/`.
* Dictionaries/rules resolve with `resolve_lst(name)` / `resolve_rules(name)` (session → shared → bundled stock), list with `list_lst()` / `list_rules()` (name → `"stock"`/`"session"`), and delete with `delete_lst()` / `delete_rule()` (session files only; bundled/stock files are never removed). `browse_lst_dir()`/`browse_rules_dir()` pick a sensible initial directory for file choosers.
* Runtime directories are created lazily with `os.makedirs(exist_ok=True)`.
* Override the runtime root via the `ELWAND_HOME` environment variable.

**Caching rule:** DB modules must not cache the resolved path across a session switch. `machine_db`/`domain_db`/`credential_db`/`people_db`/`store`/`results_db` recompute their path on every `_init_*()` call, and `mdns_cache` derives its file with `_cache_file()` per call. Do not reintroduce `if _DB_DIR is None:` guards.

---

## Work Sessions (`src/sessions.py`)

Elwand stores each engagement in an isolated **work session** directory. This keeps machines/domains/inventory/navigations/LLM conversation separate and makes save/restore/delete a directory operation.

* Layout: `<global home>/sessions/<id>/` with the Elwand-internal state (`databases/`, `credentials/`, `handshakes/`, `logs/`, `session.json`, `meta.json`) and the agent's **working directory** `workingdirectory/` containing `reports/`, `lst/`, `rules/`, `navigations/`, `pocs/` and `cache/`. Internal dirs are created on demand; the working directory and its six subfolders are created with the session.
* `create()` also seeds `workingdirectory/reports/progress.md` (`_seed_progress`, never overwrites) with only the `# Progress` header, and `workingdirectory/reports/findings.md` (`_seed_findings`, never overwrites) with only the `# Findings` header. The agent maintains progress with `progress_append` (1-2 short Done lines per turn); Elwand appends to every user prompt a one-line note telling the model to call it. Findings are the vulnerability record (see "Findings (`reports/findings.md`)" below); `set_active()` and `bootstrap()` also seed the file in sessions created by older versions.
* `_migrate_layout(d)` moves legacy session folders (`reports/`, `lst/`, `rules/`, `navigations/`, `pocs/`, `cache/` at the session root, plus `evidence/` → `workingdirectory/navigations/`) into the new layout; `bootstrap()` applies it to every session and `set_active()` to the one being switched to. It merges without overwriting and is idempotent.
* `src/sessions.py` (stdlib only) provides `bootstrap()`, `create(name)`, `list_sessions()`, `read_meta()`, `rename()`, `delete()`, `set_active()`, `get_active_id()`, `session_dir()`. The active id is persisted in `<global home>/active_session`.
* `bootstrap()` (called early in `App.__init__`, before `load_mdns_cache()`/`store.load()`) ensures a session exists, applies it via `elwand_paths.set_session_dir()`, and best-effort migrates the old flat layout into a `default` session (moving only user-created dictionaries/rules; seeded stock copies are left behind). Sessions created without a custom name are named `new1`, `new2`, … (`create(None)`); a fresh install starts as `new1`.
* Console (normalized with the other commands): `view session` opens the session list; `view session <id|name>` opens that session's detail view; `set session <id|name>` switches to that session (arg-2 autocomplete by custom name, names with spaces accepted); `add session [name]` creates a session (auto `new1`, `new2`, … when no name) and switches to it; `delete session <id|name> [force]` deletes (a **non-active** one directly, the **active** one only with `force` — creates a fresh session, switches to it and then deletes the old one; same busy guard, a failed/rejected switch removes the freshly created session). Only creating a session prints in green; everything else is grey. `view session`/`delete session` autocomplete inserts the session's **custom name** when unique (names with spaces are accepted; the args are joined).
* Switch flow: save the current session (`store.save()`, `save_mdns_cache()`, `_save_session()`) → stop autosave → clear in-memory state (store/mdns/wifi) while still on the old paths → `sessions.set_active()` → reload store/mdns/LLM + mode/console → refresh views.
* GUI (`src/gui/views/session_view.py`, view name `sessions`, nav item **Session**, first in `nav._ORDER`): lists sessions with the `session.png` icon, the custom name in white (bold for the active one) and the last update (`updated`, small grey) and a delete cross. Clicking a name opens a per-session **detail view** (`src/gui/views/session_detail.py`, registered as `session_<id>`) with the metadata (name/id/status/created/updated/target/notes/path) and **Switch session** / **Rename** / **Delete** / **← Back** buttons at the bottom (like other views); Rename opens a small modal name dialog and refreshes the detail + list. The list cross deletes directly. The detail switch is disabled while that session is active. Both views poll and expose `refresh()` (`App._refresh_session_view`); deleting a session removes its detail view.
* Export/import (zip) is intentionally not implemented yet, but the per-directory layout is designed to allow it.

---

## Working Directory & Permissions (`src/permissions.py`)

The agent's working directory is the active session's `workingdirectory/` folder
(`elwand_paths.workingdirectory()`). Everything the model creates goes there: loose
files at its root, and each artifact in its own subfolder (`reports/`, `lst/`,
`rules/`, `navigations/`, `pocs/`, `cache/`). The session's `databases/`,
`credentials/`, `handshakes/`, `logs/`, `session.json` and `meta.json` are
Elwand-internal: the agent must never write to them (it reaches that data through
the tools).

`reports/progress.md` is seeded by `sessions.create()` with a `# Progress` header
only, and is an **append-only log**: `progress_append` (agent and consultor) adds
1-2 short Done lines per turn, capped and validated in the handler.
`reports/findings.md` is seeded at the same time with a `# Findings` header; it is
the vulnerability record and is written with `write`/`edit` only after the user
authorizes each change (agent mode only, since `write`/`edit` are not consultor
tools). Elwand appends
the editable **recurrent prompt** to every user prompt (default: a `[progress]` line that asks for `progress_append` plus a `[style]` line asking for short, non-repetitive answers). The recurrent prompt lives in the user message, so it does not affect the cached prompt prefix; it is edited in Settings > Prompts with an ON/OFF switch and stored in `settings.json`. The tool is hidden from
the console tool log. It is a normal report file, so it appears in the Reports
view and can be read like any other report.

`src/permissions.py` (pure Python, thread-safe, no tkinter) holds the policy the
agent tools use (`read`/`grep`/`glob` for resolution, `write`/`edit` through
`require`):

* `working_root()` / `resolve(path, base)` — canonical path, with `~` and relative
  paths resolved from the working directory; symlinks are resolved, so a link
  pointing outside is classified as external.
* `require("read"|"write"|"execute", path, tool=..., reason=...)` — raises
  `PermissionDenied`. **Read is allowed by default anywhere. Write and execute are
  allowed inside the working directory; outside they are denied unless the setting
  `agent_write_exec_outside` is enabled** (Settings > Safety, default off; a single
  on/off flag instead of OpenCode's per-request prompt).
* `evaluate` / `is_inside` / `write_allowed` / `execute_allowed` — non-raising
  helpers; `set_audit(cb)` registers an audit callback.

`bash` runs with `cwd` = the working directory (or a `workdir` inside it) and
`TMPDIR`/`TEMP`/`TMP` pointing at the working directory, so temporary files stay
inside the session instead of `/tmp`. External workdirs and external writes are
gated by `agent_write_exec_outside`. The `<env>` block built by
`src/llm/env.py` reports the absolute working directory for every provider
(plus platform, today's date and the bounded workspace listing);
`op-big-pickle` keeps the OpenCode shape (workspace root + git repo), and its
raw `with_env` calls use the minimal block without the file listing. The
one-shot agent context (`_build_model_context`) still reports the working
directory and the machines/domains.

The system prompt has a `Workspace layout:` block explaining each folder, plus
the `Navigations:` and `Findings (reports/findings.md):` blocks. Prompts saved by
older versions are replaced wholesale when they are still the stock prompt
(`_OLD_DEFAULT_PROMPT_MARKER`) and lack the findings block; otherwise
`src/llm/config.py load()` patches them in place (appends missing sections and
removes obsolete lines) — same idempotent approach as `_RENAMED_TOOLS`.

---

## Database and Data Representation

The application stores operational data that is later displayed by the views.

General rules:

* Persist information before presenting it in the GUI.
* Treat databases as the canonical source of application state.
* Avoid duplicating state unnecessarily.
* Ensure database interactions are explicit and easy to trace.

**`edit` command:** `edit <hash|poc|report|user|credential|people> <item>` opens the matching edit dialog directly (arg-2 autocompletes existing items: hash tokens `#id:preview`, POC/report filenames, usernames and person names). Handlers `_cmd_edit*` resolve the item and refresh the relevant list/detail view afterwards.

---

## Skills (`src/skills/`, `src/llm/skills.py`, `src/gui/views/skills.py`)

Bundled, **categorised** guidance injected into the system prompt (on-demand
loading via a tool is planned for later; for now enabled skills are always
injected).

**Layout** (package data next to `lst/` and `rules/`, shipped in the wheel and
sdist via `pyproject.toml` package-data `skills/*`, `skills/*/*`,
`skills/*/*/*` and `MANIFEST.in`):

```
src/skills/
  README.md
  web/
    _category.md          (optional: name / order)
    web-surface/SKILL.md  (folder form)
    api-auth.md           (flat form)
  active-directory/
    ad-enum/SKILL.md
```

`elwand_paths.skills_dir()` → `_PKG/skills`; `ELWAND_SKILLS_DIR` overrides it
(tests/dev). Each `SKILL.md` may start with a tiny frontmatter block (`name`,
`description`; any other key is ignored — activation is **not** read from the
file); the parser is a 10-line regex, **no YAML dependency**. Missing `name`
falls back to the folder/file name, missing `description` to the first
non-heading line. Categories are the first-level folders; `_category.md` can
set the display `name` and numeric `order` (otherwise the slug is Title Cased
and categories are alphabetical). `src/skills/README.md` documents the format
for users adding skills.

**Activation** — per skill, persisted in `settings.json` as
`skills: {"web/web-surface": true, ...}`. **All skills start disabled** (missing
→ off; frontmatter does not enable anything). They are toggled from the
**Skills view** (see below); `src/llm/skills.py::set_enabled` writes the setting
immediately, so the next request picks it up without restarting.
`is_enabled` / `is_enabled_key` expose the state; no master switch.

**Prompt injection** — `LLMClient._messages()` appends `render_prompt()` to the
first system message for `agent`/`consultor` purposes, **unless the caller
already supplied a `system` message** (compaction does, so summaries do not get
skills). Elwand's own `_is_context` / `_is_progress` / `_is_compaction` system
messages are ignored for that check, so the state snapshot and the compaction
summary in the conversation do not suppress skills. `render_prompt()` returns
`""` when no skill is enabled, so nothing is added by default; otherwise the
block is stable (cacheable prefix):

```
## Skills (apply when relevant)

### Web

#### web-surface — description
Path: /.../src/skills/web/web-surface

<body>
```

Limits: 24 KB per skill and 96 KB total (truncated with a marker). Discovery is
cached by the skills tree mtime/size signature for 3 s (`_cache`) so a request
does not re-read unchanged files.

**Skills view** (`src/gui/views/skills.py`, view name `skills`, nav **Skills**;
`Shells` moved to `InventoryView` to make room, action `shells`, icon
`shells.png`). Unlike the other views it is not a flat list: it renders the
category tree (`Web`, `Active Directory`, …) with one row per skill
(`poc.png` icon as a placeholder, name, `ON`/`OFF` switch, description) in a
single `Text` widget with **78 px left/right padding** and **`wrap=WORD`**
(long descriptions are not truncated: they soft-wrap, and the wrapped lines
indent under the name via the `row` tag's `lmargin2`). Clicking the name or the
switch toggles the skill and persists it (`skills.set_enabled`); the state is
green/grey, hover underlines, and the view polls every 2 s so new files appear
without restarting. Empty state names the skills directory. Reachable from the
navbar and `view skills` (`view` arg-1 autocomplete includes `skills`).

Console: **`set skill <category> <skill>`** toggles a skill and prints
`Skill enabled` in green or `Skill disabled` in red. `set skill` alone lists the
categories with their enabled/total count, `set skill <category>` lists that
category's skills in green/red, and a full key (`set skill web/web-surface`) or a
unique skill name are also accepted. Exact-name duplicates inside a category
report `Ambiguous skill` with the candidate keys. The arg-2 popup lists the
**categories** (`App._autocomplete_skill_categories`) and the arg-3 popup lists
that category's **skills with green = enabled / red = disabled**
(`App._autocomplete_skills_in_category`, substring filtering via
`set_arg3_filter_contains`). Arg-2/arg-3 providers may return
`(display, insert, color)` 3-tuples and `Console._show_arg2_popup` /
`Console._show_arg3_popup` apply the colour per listbox item, including
`selectforeground` so the selected row keeps its green/red (2-tuples stay
white). Skill rows also get a `●`/`○` prefix so the state is readable even when
the colour is hard to tell. The Skills view refreshes immediately after a
toggle (and polls every 2 s anyway).

**Future** — inject only the index (category → name + description) and add a
`use_skill(category, name)` tool that returns the body on demand; the file
format stays the same.

## Domains, Directories & HTTP/HTTPS Protocol (`src/machines/*_db.py`, `src/gui/views/*_detail.py`)

Each domain records the **protocol** it serves over (`http`/`https`). Scheme helpers live in `src/webscheme.py`: `HTTPS_PORTS`, `scheme_for_port(port)`, and `detect_scheme(host)` (probes HTTPS then HTTP via `urlopen`, ignores certificates, 5s timeout; returns `"https"`/`"http"`/`None`).

**Persistence (idempotent column migration):**
* `domain_db.init_or_update(..., protocol=None)` — `domain_info` has a `protocol` column; a later update only replaces it when a non-null value is passed (`COALESCE`). `load_domain_info` returns it.
* `machine_db.save_domain(machine_id, domain, source="", protocol="")` / `load_domains` — the machine `domains` table also carries `protocol`; `load_domains` returns `(domain, source, protocol)`.
* Both add the `protocol` column on open when a legacy DB lacks it (`_migrate_domain_info` / `_migrate_domains`); old rows stay `NULL` (fall back to the heuristic).

**Who sets it:** `add domain` (`App._run_domain`) resolves DNS then **probes HTTPS/HTTP** and stores the result; the fuzzer GUI and the webrecorder pass `parsed.scheme`; whatweb/webscan infer from the port (`scheme_for_port`); the agent `add_domain` tool accepts an optional `protocol`; SMB / `use` / `view` paths have no HTTP context and pass `None`.

**Where it shows:** `DomainDetailView` (a `Protocol:` row), `MachineDetailView` (each domain as `name (https, source)`), and the agent `check_domain` output.

### Surface capture (`src/machines/surface.py`, `src/llm/bash_capture.py`)

Every flow that touches the network funnels its observations through
`src/machines/surface.py` so the attack surface stays coherent:

* **`ensure_host(host, source, scheme)`** — resolves the host (cached A lookup),
  links it to a machine when possible and registers it as a domain record.
  If the host is a subdomain of a **registered** domain (`known_parent`, the
  longest dot-suffix in `domain_db.list_all()`), it is also added to that
  domain's `subdomains` table (`save_subdomain(parent, host, source, ip)`) and
  `domain_info.parent` is stored on the new record. New **root** domains are
  only created for explicit sources (`webfetch`, `agent`, `manual`); bash
  capture never invents roots. IP hosts only map to an existing machine (no
  machine is created from a fetched IP).
* **`record_url(url, status, method, source, verified)`** — always touches the
  host (so a 404 still discovers the subdomain) and stores the path under the
  **exact host record** (or the machine for IP URLs) when the caller decided it
  exists. `verified` records whether the canary check ran (webfetch) or the path
  was only observed (bash).
* **`subdomain_rows(domain)`** — subdomains with `ip`, `last_seen`, `method`
  and their endpoint count (used by `check_domain`).
* Schema (idempotent migrations): `domain_info.parent`, and `subdomains.ip` /
  `subdomains.last_seen` (`save_subdomain` upserts: keeps `discovered_at`,
  refreshes `last_seen`/IP). `load_subdomains` returns
  `(subdomain, discovered_at, method, ip, last_seen)`.

**`webfetch`** (`src/llm/tools.py::_webfetch`) uses `surface.record_url`: it
touches the **final URL host** (after redirects, returned by
`fetch_raw`/`fetch_url` in `with_meta`) and the requested host when they differ,
and stores the final path only when `_should_save_directory` (canary) or the
anti-bot challenge says it exists. Example: with `artesoscuras.org` registered,
fetching `https://mapa.artesoscuras.org/admin` creates `mapa.artesoscuras.org`
(with DNS/IP and machine link), lists it under the parent and stores `/admin`
on it.

**`bash`** (`src/llm/bash_capture.py`) captures HTTP traffic **without a proxy**
(so `--resolve`, `--connect-to`, localhost, `pip`, `git` and corporate proxies
behave exactly as before):

1. **PATH shims** for `curl`/`wget` in `<session>/logs/bash_shims/` (internal,
   the agent cannot write there) that run `capture_cli.py` with the venv
   Python: `curl` gets `-D <tmp>` (headers to a file, stdout untouched) to read
   the status, and every URL in argv is logged; `wget` logs URLs/method only.
   Shims never alter argv and always execute the real binary.
2. **Python interposer**: `logs/bash_shims/py/sitecustomize.py` on `PYTHONPATH`
   installs an import hook that wraps `requests`, `urllib.request`,
   `http.client`, `httpx`, `aiohttp` and `curl_cffi.requests` (including
   `curl_cffi` module-level helpers, which go through `Session.request`) and
   logs URL/method/status. It is fail-open and version-agnostic
   (`-E`/`-I`/`-S` bypass it).
3. **URL scan** of the command and of the output file (absolute `http(s)://`
   URLs), the fallback for `node`, `nc`, absolute `curl`, etc.

Both paths append JSONL entries to `<session>/logs/bash_http.jsonl`;
`surface.import_bash_spool()` drains it after each `bash` command
(`bash_capture.finish`) and filters out-of-scope hosts (only IPs with a known
machine, exact registered domains or subdomains of a registered parent are
stored). Settings > Safety → **Record HTTP traffic from bash**
(`record_bash_http`, default ON) disables all three layers.

### Browser (`src/tools/browser/`, agent tool `browser`)

The agent drives a real Chromium-family browser over CDP (no Playwright/Node).
`BrowserEngine` (singleton in `engine.py`) launches Chrome/Brave/Edge via
`browser_finder`, port **9334**, persistent profile `browser_profile`
(`elwand_paths.browser_profile_dir()`), normally **visible** so the user can
finish logins/2FA/captcha; `browser_headless` (Settings > Safety, default off)
switches it to headless. Lazy start, reused between turns, registered in the
Process view as "Browser", stopped by `src.tools.browser.shutdown()` from
`_on_close`. `file://` URLs are rejected. Not available in consultor mode.

**Snapshots** (`snapshot.py`): a JS walker over the visible DOM returns roles,
accessible names and state (`e1 heading "Login"`, `e2 textbox "Email" [empty]`,
`e3 button "Entrar"`), injecting `data-elwand-ref="eN"`. Depth (default 6) and
the node cap (400) bound the output; `find` searches it with context and
`content` returns `body.innerText` for reading. Refs are invalidated by
navigation; `click`/`fill`/`select`/`hover` accept a ref, a CSS selector or
visible text. Interactions use real `Input.dispatchMouseEvent`,
`Input.insertText` and `Input.dispatchKeyEvent` (not `el.click()`/`.value`), so
React/Vue inputs work. Screenshots go to `cache/browser_<ts>.png` (path
returned; the models are text-only).

**Actions:** `open`, `goto`, `snapshot`, `find`, `content`, `click`, `fill`,
`type`, `press`, `select`, `hover`, `scroll`, `back`, `forward`, `reload`,
`tabs` (list/new/select/close), `eval`, `preload`, `api_log`, `cookies`,
`screenshot`, `status`, `close`.

`preload` installs `src/tools/browser/collector.py` (hooks for `fetch`,
`XMLHttpRequest` and `WebSocket` that append to `window.__elwand_api_log`) using
`Page.addScriptToEvaluateOnNewDocument` and reloads; it also accepts a custom
`js` script (used by the api-recon skill to stub login/permissions and mount a
SPA shell). `api_log` returns the captured calls (method, URL, status, body),
deduplicated and size-bounded. The collector is replaced on each preload and
reset when switching tabs.

`cookies` (`cookie_action=get|set|delete|clear`) reads the browser's cookies
**including HttpOnly** (`Storage.getCookies`, falling back to
`Network.getAllCookies`), filtered to the current page host by default
(`all=true` for every domain), and returns a ready `Cookie:` header for
`webfetch`. `set` accepts full attributes (`name`, `value`, `domain`, `path`,
`secure`, `httpOnly`, `sameSite`, `expires`, `url`); `delete` removes by
name/domain and `clear` wipes the domain (or everything with `all=true`). Values
are shown because replay needs them; redact them in reports. Browser cookies are
**not** shared with `webfetch` (each call is a fresh curl_cffi session), so the
flow is export → pass explicitly in `headers.Cookie`.

**Traffic:** the network capture shares the webrecorder CDP layer and feeds
`surface.record_url(..., source="browser")` (Document, XHR, Fetch, EventSource
and WebSocket; images/fonts/css/media are skipped). `goto` registers the target
host as a new root **before** navigating (like webfetch), so the document and
its paths are stored; requests to other hosts are recorded only when those
hosts are already in scope.

**Navigation recording:** every browser session also writes a full navigation
under `navigations/browser_<host>_<timestamp>/` through the shared
`src/tools/webrecorder/writer.py::NavigationWriter` (same `session.json`,
`events.jsonl`, `NNNN_METHOD_path/` request dirs and WS/SSE logs as the
webrecorder). It starts on the first `goto`, records the **active tab**, flushes
`session.json` every 2 s (`_maybe_flush`) and finalizes on `browser close`, when
the browser dies, and in `shutdown()` — so stopping the tool mid-way still leaves
a valid recording with the requests seen so far. The engine consumes CDP events
on a dedicated writer thread (the socket reader only enqueues them), because a
synchronous `getResponseBody` from the reader thread would deadlock.

Shipped skills: `src/skills/web/browser/SKILL.md` and
`src/skills/web/api-recon/` (both disabled by default). The api-recon skill maps
the api-recon methodology to Elwand's tools and ships standard-library
`harvest_static.py` / `spider_mpa.py`; its long-form recipes live in
`reference.md` (read on demand, not injected), and it uses `browser preload` /
`api_log` for the runtime phase.

### Directories as a tree (`src/gui/views/dirtree.py`)

`MachineDetailView` and `DomainDetailView` render the stored `directories` paths as an alphabetical ASCII tree (not a flat list). `dirtree.py` (pure Python; `insert_clickable_tree` lazily imports tkinter) provides:
* `normalize_path` — leading `/`, collapse `//`, strip trailing `/` (lives in `src/dirutil.py`; `dirtree` re-exports it, and the `manage_endpoint` tool uses the same normalization).
* `render_tree(paths)` — nested tree, **sorted case-insensitively per level**, box-drawing connectors; **implied parents are created** (a stored `/admin/login` yields an `admin` node). Root line is `/`.
* `base_url(host, ports, preferred=None)` — `scheme://host[:port]`, preferring a domain's stored `protocol`; otherwise HTTPS inferred from `_HTTPS_PORTS`/web-service ports; standard ports (80/443) omitted, non-standard kept.

**Never a domain as a machine:** the store's `ip` is always an IP. `_cmd_whatweb` resolves a domain (associated machine IP first, then DNS) and aborts without creating anything if it cannot; `webfetch`/`fuzz_start` route directory saves to `domain_db` for hostnames (only IP hosts go to `machine_db`); `_extract_domains_from_whatweb` ignores IP-looking hosts; the agent `add_machine` tool rejects non-IPv4. On startup `App._repair_misplaced_domains()` migrates any legacy machine whose `ip` is a domain (directories/notes/web services to the domain, unlink + delete the bogus machine) and cleans IP-looking/duplicate domain rows.

**Per-port storage:** the `directories` table carries `port INTEGER` and `scheme TEXT` (idempotent migration `_migrate_directories` in both `machine_db` and `domain_db`; legacy rows stay `NULL`). `save_directory(id_or_domain, path, port=None, scheme="")` dedups by `(path, port, scheme)`, and `load_directories` returns `(path, discovered_at, port, scheme)` tuples. `src/dirutil.py` (`group_directories`, `port_label`) groups rows by `(scheme, port)`; the views render **one tree per port** (so a machine/domain with several HTTP/HTTPS services gets separate trees) and the copied URL uses that group's port/scheme. `webfetch`, the webrecorder, the fuzzer GUI and the agent `fuzz_start` pass the real port/scheme; `fuzz_start` also saves to the **domain** (registering it if needed) in addition to the resolved machine.

**Inline actions, notes & delete:** clicking a node expands a compact **inline** row right below it (pushing the tree down; embedded via `Text.window_create`) with mini `copy` / `delete` buttons and a `note:` entry; clicking the same node again collapses it. The row is tracked per view as `_expanded_dir = (scheme, port, path)` plus `_expanded_note` (kept across re-renders), and an expanding an implied parent is allowed (delete is disabled there). Notes are stored per `(path, port, scheme)` in a `directory_notes` table (both DBs: `set_directory_note` / `load_directory_notes`; empty removes it) and rendered inline after the node name in `MUTED`. `delete_directory()` removes the discovered `directories` row (and its note). The agent can manage the same rows/notes with the `manage_endpoint` tool (add/delete/note), which writes the `directories` and `directory_notes` tables through `domain_db`/`machine_db`. The buttons are icon `tk.Label`s using `icons.copy_icon()` / `icons.delete_icon()` (both 20px scaled, optional text fallback), so the copy icon (`src/icons/copy.png`) matches the delete cross (soft white disc + bright glyph). The old `close_menu()`/Toplevel popup was removed. Node tag clicks return `"break"` and a widget-level press/motion guard (installed once per `Text`) prevents Tk's class binding from starting an accidental text selection when a node is clicked/dragged (normal text selection on non-node text still works).

### Fuzzer URL protocol (`src/gui/dialogs/fuzz.py`)

Opening the fuzzer fills the directory-tab URL with the target's real protocol instead of always `http://`: `_scheme_for_target` uses the domain's stored `protocol`, or (for a machine IP) the machine's domains / `web_services` ports. When unknown it defaults to `http://` and probes in the background — **debounced 400 ms**, only for domains, and the worker **never touches Tk** (it writes a cache; a main-thread `_poll_probe` applies the result). The pending probe is cancelled on close.

### Fuzzer engine (`src/tools/fuzz/engine.py`, `src/tools/http.py`)

The engine is shared by the agent tool (`fuzz_start`), the GUI (`FuzzDialog`) and the console (`use fuzzer` opens the dialog).

* **HTTP client:** by default it uses `curl_cffi` with `impersonate="chrome"` (thread-local `Session` per worker, `verify=False`, UA from `src/tools/http.py` so it matches `sec-ch-ua`). With `impersonate=False` it falls back to **`urllib`** (`User-Agent: Elwand/1.0`, no Chrome headers/cookies). The old `elwand` UA is only used in that fallback.
* **Redirects:** `follow_redirects` defaults to **off**. A 3xx is reported with its real status and `Location`; when enabled, the final status/URL is reported.
* **HTTP method:** `http_method` defaults to `GET` and accepts GET/POST/PUT/PATCH/DELETE/HEAD/OPTIONS. It applies to directory/vhost (and HTTP DNS); DNS-only ignores it.
* **DNS-only:** `dns_only=True` (DNS tab toggle / tool param) resolves `word.target` with `resolve_host()` (stdlib `getaddrinfo` in a daemon thread with `TIMEOUT`) instead of sending HTTP. The wildcard check resolves a random name; a wildcard DNS answer aborts. Without it, the DNS method keeps the old HTTP-to-subdomain behavior.
* **Wildcard:** `FuzzEngine.check_wildcard()` probes a random word with the same client, method and redirect setting as the scan; the agent tool and the GUI both call it (no duplicated `urllib` canaries). `show_codes`/`hide_size` still filter the canary and results.
* **Results:** status, real size (`Content-Length` when present, otherwise a bounded read of up to 64 KB), `Content-Type`, `Location` and final URL. The line is `[status] display size bytes -> Location`; DNS hits are `[dns] name -> addresses`.
* **Concurrency:** at most `workers * 2` requests are in flight (no future per word), stop sets the flag and shuts the executor down with `cancel_futures=True`.
* **GUI:** each tab exposes **Method** (directory/vhost), **Follow redirects** (default off) and **Simulate browser (curl_cffi)** (default on); the DNS tab adds **DNS only (resolve, no HTTP)**. The shared `_http_method_var` only applies to directory/vhost; DNS uses GET. Results are routed by the captured method, not by whatever tab is selected when a hit arrives.

---

## Settings Persistence (`src/settings.py`)

User preferences are persisted to `~/.local/share/elwand/settings.json`.

* `load()` / `save()` — read/write JSON with thread-safe I/O.
* `get(key, default)` / `set(key, value)` — access in-memory dict, thread-safe.
* Settings are loaded once at startup (`App.__init__`) and saved on every font/zoom change and on graceful shutdown (`_on_close`).
* Keys in use: `console_font_size`, `view_scale`, `console_markdown`, `recurrent_prompt` (`{enabled, text}`), `skills` (**per-skill enabled map**, e.g. `{"web/web-surface": true}`; missing = disabled), `agent_default_shell_access`, `agent_write_exec_outside`, `record_bash_http`, `browser_headless`, `remote_enabled`, `remote_port`, `remote_bind`, `remote_token`, and the `ui_scale`/`dpi` overrides read by `windowing`.

---

## Remote Mobile Client (HTTP API + Android APK)

Elwand exposes a small **HTTP + SSE** API so the bundled Android app can drive the
agent from a phone on another network. The GUI still owns the agent loop; the
server only marshals work onto the Tk main thread. No new Python dependency is
needed (stdlib `http.server`).

**Layout**

* `src/api/events.py` — `EventHub`: bounded ring buffer, monotonic `seq`,
  `publish()` / `wait(since, timeout)` (thread-safe).
* `src/api/auth.py` — `new_token()`, `PairingCodes` (8 chars, one-time, 5 min) and
  `RateLimiter`.
* `src/api/server.py` — `RemoteServer` + `ThreadingHTTPServer`, routes, SSE and auth.
* `src/gui/remote.py` — `RemoteBackend` (App adapter) and `tailscale_info()`.
* `src/gui/dialogs/settings.py` — **Mobile** tab (enable/stop, bind, port, URL,
  pairing code, token show/copy/regenerate, Tailscale hint).
* The native Android client lives in the separate **Elwand-mobile** repository
  (`https://github.com/ArtesOscuras/Elwand-mobile`); `src/api` here is its server.

**Lifecycle / settings**

* Disabled by default. `remote_enabled`, `remote_port` (8787),
  `remote_bind` (`127.0.0.1`) and `remote_token` live in `settings.json`.
* `App.__init__` creates the hub and starts the server when `remote_enabled`;
  `_on_close` stops it. The Mobile tab can start/stop it and change bind/port
  live (the server is restarted on bind/port changes).
* Bind loopback by default and publish with
  `tailscale serve --bg http://127.0.0.1:8787` (recommended: HTTPS, no open
  ports). `0.0.0.0` is available for a trusted LAN or a direct tailnet IP.
* Auth: `Authorization: Bearer <remote_token>` (or `X-Elwand-Token`);
  `?token=` is accepted only on `/events` for browser testing. Constant-time
  compare; auth failures are rate-limited. The token grants **full agent
  control** (bash included).
* Pairing: `POST /api/v1/pair {code}` returns the token. Codes are one-time,
  expire after 5 minutes and are rate-limited; `ping` and `pair` are the only
  unauthenticated routes.

**Endpoints** (all under `/api/v1`)

| Method | Path | Purpose |
|---|---|---|
| GET | `/ping` | health, version, protocol |
| POST | `/pair` | redeem one-time code → token |
| GET | `/status` | running, queue, context %, provider/model, session, `last_seq` |
| GET/POST | `/sessions` | list / create (and activate) |
| PATCH/DELETE | `/sessions/{id}` | rename / delete (`?force=1` for the active one) |
| POST | `/sessions/{id}/activate` | switch session |
| GET | `/skills` | categories + per-skill state |
| PUT | `/skills/{key}` | enable/disable a skill (key URL-encoded, e.g. `web%2Fbrowser`) |
| GET | `/chat/history?limit=` | structured history (messages + tool calls/results) |
| POST | `/chat` | submit `{text, mode}` (`agent`/`consultor`; 202, queues while a turn runs) |
| POST | `/chat/stop` | interrupt the current turn |
| POST | `/chat/compact` | force the manual context compaction (202; 409 while a turn runs or one is in progress) |
| GET | `/events?since=N` | SSE stream |

**SSE events**: `hello`, `status`, `turn_start`, `user_message`,
`assistant_delta`, `tool_start`, `tool_result`, `turn_end`, `turn_stopped`,
`turn_error`, `warning`, `queue`, `sessions_changed`, `session_activated`,
`skills_changed`, `compaction_start`, `compaction_end`, `reset`, plus `: ping`
comments every 15 s.

* Every event has a monotonic `id` (seq). Reconnect with `since=<last id>`.
* `reset {last_seq, restarted}`: `restarted=true` means the cursor is **ahead**
  of the hub head (the server restarted while the client was offline) → replay
  the new buffer from 0 and keep the chat. Otherwise the client fell behind the
  ring buffer → reload persisted history.
* SSE responses use `Connection: close`; handlers check the server stop flag
  every second so a restart is prompt.
* **Keep-alive:** `_dispatch` consumes `Content-Length` bytes up front. Handlers
  that do not parse the body would otherwise leave `{}` in the socket and the
  next pooled request would be read as `{}` → `501 Unsupported method`.

**App integration (small hooks)**

* `chat_with_tools(..., on_tool_start=None)`; `on_tool_start(name, args, call_id)`
  fires **before** execution and `on_tool(name, args, result, call_id)` after
  (the 4th arg is backward-compatible via a `TypeError` fallback).
* `App._make_stream_emitter` publishes `assistant_delta`; `_make_tool_start` /
  `_make_tool_logger` publish `tool_start` / `tool_result` (with `display`,
  `tokens` and `duration_ms`). Both `_agent_ask` and `_consultor_ask` publish
  turn events (`turn_start.mode` is `agent`/`consultor`), `queue` and `status`.
* `_remote_prompt(text, mode)` mirrors the prompt as a user block (blue for
  agent, orange for consultor) and calls `_agent_ask` / `_consultor_ask`.
* `_remote_compact()` runs the manual compaction for the phone: it refuses while
  a turn is running or one is already in progress, sets `_remote_compacting`
  (reported as `compacting` in `/status`, and `submit` answers 409 while set),
  publishes `compaction_start`, runs `_compact_if_needed(force=True)` plus
  `_save_session()` in a worker and publishes `compaction_end {ok, error}`.
* Assistant messages store `_elwand_mode` (`agent`/`consultor`) in
  `_llm_messages`; `serialize_messages` persists it, `LLMClient._messages` strips
  it before the provider request, and the history endpoint returns it as
  `mode`. Older messages without the marker are reported as `agent`.
* `_remote_create_session`, `_remote_rename_session`,
  `_remote_regenerate_token`, `_remote_new_pairing_code`,
  `_remote_set_host`/`_remote_set_port`.
* Session/skill actions publish `sessions_changed` / `session_activated` /
  `skills_changed`; status reads `_llm_running`, `_prompt_queue`,
  `_last_token_pct` and `_total_api_tokens`.
* History comes from `session.json` (atomic writes) so the worker mutating
  `_llm_messages` never races; system/context/compaction messages are filtered,
  the recurrent-prompt suffix is stripped from user messages and tool names are
  mapped by `tool_call_id`.
* Tk-bound operations use `RemoteBackend._call` (`_safe_after` + timeout, 15 s
  default, 30 s for session switch/delete); a timeout returns 503.

**Android app**

The native Android client (Kotlin + Compose, protocol 2) lives in the separate
**Elwand-mobile** repository: <https://github.com/ArtesOscuras/Elwand-mobile>.
It is not part of this tree, the wheel or the sdist; this repository only owns
the HTTP + SSE API described above. Build/install instructions, the client
design notes and the endpoint summary are in that repository's README/AGENTS.

**Security**

* Treat the token as RCE-equivalent for the host user. Never expose plain HTTP
  on the public internet; use Tailscale Serve/Cloudflare Tunnel/reverse proxy
  with TLS and keep the API on loopback when possible.
* Rotate the token to revoke every paired device. Pairing codes are one-time,
  5 min, rate-limited. Request bodies are capped at 1 MB; no CORS.
* Remote prompts are mirrored in the desktop console (transparency). The app
  keeps the token in app-private storage; `allowBackup=false`.

**Testing**

* `/tmp` scripts: `test_remote_api` (routes/auth/pairing/SSE replay),
  `test_remote_keepalive`, `test_remote_restart`, `test_remote_auth`,
  `test_remote_modes` (agent + consultor events/history), `test_remote_app` (real App
  backend + simulated turn), `test_remote_delete_active`, `test_remote_dialog`
  (Mobile tab start/stop/token rotation).
* Emulator (API 34): `http://10.0.2.2:8787` reaches the host; verified pairing,
  chat streaming, tool cards (expand args/output), session CRUD, skill toggles,
  reconnect and the restarted-server replay.
* A physical phone can be connected with `adb` and pointed at the Tailscale
  HTTPS URL; Tailscale itself requires the user's tailnet.

---

## Session Persistence (`src/llm/session.py`)

The LLM conversation context (and the rendered console output) is persisted to a **single file** inside the **active work session**: `<session dir>/session.json` (path via `session_file()` in `src/elwand_paths.py`), so each workspace keeps its own conversation across restarts and session switches.

* `save(messages, mode=None, context_injected=False, total_api_tokens=0, console_segments=None, session_id=None, project_id=None)` — writes atomically (temp file + `os.replace`) under a `threading.Lock`.
* `load()` — reads and returns the data dict, or `None` if missing/corrupt.
* `clear()` — deletes the file.

The persisted dict holds:
- `messages` — the full `_llm_messages` conversation (serialized via `serialize_messages`, which handles dicts and OpenAI message objects, preserving `tool_calls`, `tool_call_id`, and the markers `_is_context` / `_is_compaction` / `_recent`).
- `mode` — last active mode (`"agent"` / `"consultor"` / `null`).
- `context_injected` — whether the state snapshot was already injected.
- `total_api_tokens` — last `prompt_tokens` from the API (used for the context % and compaction trigger).
- `console_segments` — the rendered console output: `[text, color]` pairs, plus `[text, {"__tool__": details}]` for clickable tool lines and `[text, {"__user__": color}]` / `[text, "__user__"]` for user input blocks (grey background).
- `llm_session_id` — the opencode `x-opencode-session` id (`ses_`), kept stable across restarts.
- `llm_project_id` — the opencode `x-opencode-project` id (fixed default unless changed with `debug rotate_opencode_headers`).
- `updated` — ISO timestamp of the last write.

**Integration (`src/gui/app.py`):**
- `_save_session()` — snapshots `list(self._llm_messages)` and the console segments, and writes the file. It is called in **real time**: after the user prompt is appended (synchronously), after each tool call/result (`_persist()` inside `chat_with_tools`), in the `finally` of each exchange, on the `clear` command (via `Console.set_clear_callback`, wired to `_save_session`, so a cleared console stays cleared across restarts), and on a mode change (`_cycle_mode`) plus at shutdown (`_on_close`, **before** `_closing` is set so the active agent/consultor mode is persisted). It checks `_closing` and skips during shutdown.
- `_load_session()` — on startup (`App.__init__`), loads the messages (stripping `_is_context` so the next prompt re-injects a fresh state snapshot), restores `total_api_tokens`, the console via `console.restore_segments()`, and the opencode `llm_session_id`/`llm_project_id`; returns the saved `mode` so the app re-enters agent/consultor mode.
- `_clear_session()` — deletes the file. Called by the `reset` command (both modes), which also clears `_llm_messages`, `_total_api_tokens`, `_llm_session_id`, `_llm_project_id`, and the cache.
- The console tracks its content as `(text, color)` segments in `Console._segments` (`src/gui/console.py`), updated in `write()` / `_write_segments()` and reset in `_cmd_clear()` (which then fires the clear callback so the empty state is persisted).

**Rules:**
- The machine/domain/inventory databases are already persistent and remain **outside** the session (the session is currently only the model context + console display).
- The session must stay a **single file** so sessions can be loaded/listed easily in the future.
- `_save_session()` performs no tkinter calls (the console segment capture is a plain Python list read), so it is safe to call from worker threads.

---

## Debugging Logs

The following location is reserved for debugging purposes:

```
src/logs/debugging_logs
```

Multiple modules define a `_dbg()` helper that writes timestamped lines to this file. The `_dbg()` implementations silently ignore `PermissionError` and `OSError` — in a pipx installation, the log file at `site-packages/src/logs/` will be non-writable, and logging is automatically suppressed.

Guidelines:

* Use debugging logs only when they provide meaningful diagnostic value.
* Avoid excessive logging.
* Ensure sensitive information is not unnecessarily recorded.
* Temporary debugging mechanisms should be removable once issues are resolved.
* In development, logs go to `src/logs/debugging_logs`. In production (pipx), they fail silently.

---

## Fonts

Elwand must not depend on fonts provided by the operating system.

The application uses its own bundled fonts located at:

```
src/fonts/
```

Requirements:

* Always use the bundled fonts.
* Do not rely on platform-specific font availability.
* Maintain a consistent appearance across operating systems.

---

## Packaging and Distribution

Elwand is intended to be installed using:

```
pipx
```

Requirements:

* The application must function correctly when installed through pipx.
* Avoid assumptions about editable installations.
* Ensure packaged resources are correctly included.
* Verify that non-code assets remain accessible after installation.

---

## Python Compatibility

Target environment:

* Python 3.11 or newer.
* Tcl/Tk 8.6 or newer (included with Python).

Requirements:

* Do not introduce features that require versions older than 3.11.
* Do not rely on unreleased Python functionality.
* Maintain compatibility across supported Python versions.

---

## Dependency Policy

Dependencies must be kept to an absolute minimum.

Before adding a dependency:

1. Determine whether the functionality can be implemented using the Python standard library.
2. Evaluate the maintenance and portability costs.
3. Justify why the dependency is necessary.
4. **Test the dependency in the pipx environment** — some libraries (e.g., `python-nmap`) use `subprocess` with `shell=True` which triggers `fork()` on macOS and corrupts the CoreFoundation event loop used by Tk Aqua, causing 3-6 second GUI freezes.

Avoid introducing large dependency trees.

---

## External Binary Dependencies

Elwand may rely on external security tools that are expected to exist on the host system.

Examples include:

* `nmap`
* `hashcat`
* `whatweb`

Guidelines:

* Detect the presence of required binaries gracefully.
* Provide clear error messages when binaries are unavailable.
* Do not bundle these binaries.
* Do not assume fixed installation paths.
* Support standard discovery mechanisms (e.g., PATH resolution).

**WhatWeb:** `_has_whatweb()` resolves the binary via `PATH` (`direct`), a shell subshell (`subshell`), or a shell alias (`interactive`/explicit path). `_run_whatweb(host, port, mode)` runs `whatweb -a 3 <host:port>` (the `direct` mode must execute `whatweb`, not the mode name). The console `use whatweb` (`App._run_webscan`) prints the whatweb output in the console and stores it in the machine/domain `web_services` table; when whatweb is unavailable it falls back to the internal HTTP probe.

---

## Hashcat (`src/tools/hashcat/`, dialog + console)

`HashcatEngine` (`src/tools/hashcat/engine.py`) wraps the `hashcat` binary for background cracking, used by both the hashcat dialog and the `use hashcat` console command.

**Binary resolution:** `resolve("hashcat")` (`src/resolve_binary.py`) checks `PATH`, then a shell-rc alias, then `$SHELL -ic 'command -v'`. Under `sudo` it reads the real user's rc via `SUDO_USER` (`_real_home`), otherwise `~` is root's home and the alias is missed.

**Kernel cache:** before running, `_clear_unreadable_kernels()` removes `<hashcat>/kernels/*.kernel` files the current user cannot read/write (a previous run as root leaves them root-owned and the kernel build fails with `Permission denied`); the cache is regenerated by hashcat. If the build still fails, an actionable hint is emitted.

**Status stream:** the engine runs hashcat with `--status --status-timer=1` plus `--status-json` (when supported) and reads stdout in chunks (`os.read`) so hashcat's no-newline phase messages surface. Callbacks:
- `on_status(dict)` — normalized status from the JSON line: `state`, `progress`, `rejected`, `recovered`, `speed`, `elapsed`, `eta`, `devices`.
- `on_phase(label)` — coarse phases from the raw stream: `Preparing hashes…`, `Preparing kernels…`, `Initializing backend…`, `Running self-test…`, `Autotuning…`.
- `on_output` — remaining raw lines (errors/warnings); `on_cracked` / `on_done`.
Without `--status-json` support it falls back to regex parsing (`Progress` / `Recovered` / `Rejected`).

**Rejected candidates & prompt noise:** hashcat counts *rejected* candidates (too short / duplicates after rules) in its `Progress` counter, so the bar jumped ahead (e.g. showing 70% instantly on a small wordlist). The engine exposes `rejected` and subtracts it from `progress` (both the human `Progress` line and the JSON); the dialog bar and the console line therefore report `hashed/usable` excluding rejected. hashcat also prints its interactive keyboard prompt (`[s]tatus [p]ause …`) even through pipes, delimited by bare **CRs** (no LF); `_handle_line` splits on CR and drops fragments matching `_PROMPT_RE`, the subprocess runs with `stdin=subprocess.DEVNULL`, and diagnostics such as `Rules:` or `Dictionary cache built` are preserved.

**Clean status view (dialog, `src/gui/dialogs/hashcat.py`):** a shared `_StatusPanel` (Wrdlst and Mask tabs) is compact: a header line that doubles as the live `Status` (no separate heading), the progress bar, then device util/temp + `Elapsed`/`ETA` on a single line, and **one output pane** that interleaves hashcat's real output (`log_raw`) with Elwand's own messages (`log`) — there is no separate "Details" toggle or event log. Output tags: `success`, `error`, `info`, `muted`, `warn`. During the pre-crack phase (kernel compile / autotune) the bar is **indeterminate/animated** and the phase is shown; once running it becomes determinate and it stays at the crack percentage when found. UI updates are **thread-safe**: engine callbacks enqueue into a `queue.Queue` drained on the main thread (`_drain`, every 50 ms); a 1 s ticker keeps `Elapsed`/`ETA` moving.

**`-S` (slow-candidates):** the Wrdlst tab shows a `-S` `theme.Toggle` immediately **left of the rules _Browse_ button** (highlighted `SEL_BG` when on). `build_command(..., slow_candidates=)` appends `-S`; `count_lines()` counts wordlist/rules lines; `detect_hardware()` also sums the GPU compute units (`mcu`, from `hashcat -I` `Processor(s)`). A heuristic auto-enables `-S` when the ruleset is large and the wordlist is small relative to the GPU: `R ≥ 1000`, `W·R ≥ 1e6`, `W < mcu·1024` (W = wordlist lines, R = rules lines). If `-S` is recommended but the user disables it, the panel logs an **orange** (`warn`) recommendation line. The editable command preview always reflects the toggle.

**Detect tab (experimental):** the `Detect` tab (hash type detection) is explicitly labelled **experimental** with an orange (`theme.WARN`) note under its title — detection may be inaccurate or incomplete, so the suggested mode must be verified.

**Console output (`use hashcat`, `app.py`):** collapsed to `[*] Preparing hashcat…`, then `[*] Running hashcat    ETA ~HH:MM:SS` (once), a transient live line via `Console.live_status()` (`hashcat: Running 18% … ETA …`, percentage excludes rejected candidates), then `[+] Cracked: …` / `[+] Hashcat done. …`. Raw phases are not shown in the console (they live in the dialog's output pane). The full hash is printed in the `hashcat -m …` line.

**Hash selection (`app.py`):** `_hash_choices()` returns `(label, token)` pairs — label `#<id>  <truncated hash>…`, token the short `#<id>:<hash prefix>`. `Console` inserts the token so the prompt stays small, and `_find_hash(token)` resolves a full hash, `#id`, `#id:preview`, a bare id, or a unique hash prefix back to the stored row. Used by `use hashcat`, `view hash`, and `delete hash`.

**Console input height:** `Console._input_set()` schedules `_sync_input_height()` so the multi-line input grows when autocomplete inserts a value (not only when typing).

---

## WiFi Monitor (`src/tools/scanner/wifi_monitor.py`)

The WiFi subsystem is **platform-split**: Linux supports monitor capture + injection; macOS supports built-in monitor RX/scan (no injection) plus optional RT2800 USB capture + injection through the bundled userspace driver.

**Platform detection** is centralized in `src/info.py` (populated by `init_dialog` at startup). `wifi_monitor` reads `_info.get("platform") or sys.platform` once at import into `_IS_MACOS` / `_IS_LINUX`. Do not duplicate `sys.platform` checks; use `is_macos()` / `is_linux()` and the capability helpers below.

**Capabilities (do NOT use a single flag):**
* `capture_supported(iface=None)` — monitor-mode RX. Linux: always. macOS: built-in if `tcpdump` exists; RT2800 USB if the bundled driver/adapter is available.
* `injection_supported(iface=None)` — frame injection / deauth / CSA. Linux: yes. macOS: only the RT2800 USB interface.
* `monitor_supported(iface=None)` is kept as an alias of `capture_supported()` (backward compat).
* The no-argument form is a backward-compatible "any interface" check; when an interface is selected, pass it.
* Gate **capture** features (networks/probes/handshakes, and `lock_channel`) on `capture_supported(iface)`; gate **attack** features (Deauther, CSA Spoof) on `injection_supported(iface)`.

**Per-interface monitor (user-activated, no auto-start):**
* The monitor is **never started automatically** at app boot. Each interface is enabled/disabled explicitly by the user.
* `WifiMonitorService` keeps an `_enabled` set; the manager only spawns workers for enabled + free interfaces. API: `enable_iface(iface)`, `disable_iface(iface)`, `is_iface_enabled(iface)`, `enabled_ifaces()`, `active_ifaces()`.
* `is_running()` means "at least one interface is actively capturing".
* UI: one switch per interface — `<iface> Monitor mode` in **Services** (`key = "wifi:<iface>"`) and a `mon` toggle per interface in **WifiView**.
* `reserve_iface(iface)` / `release_iface(iface)` pause/resume one interface (used by the attacks while injecting) without changing its enabled state.

**Linux:**
* Interfaces via `nmcli` / `iw` (monitor-mode interfaces are included too); monitor mode via `iw`/`ip`/`nmcli`; passive capture of beacons, probes, and EAPOL handshakes with `scapy`.
* `WifiView` uses `get_networks()` (live monitor data). Falls back to the `nmcli` system scan when no interface is capturing.
* `deauth()` works whether or not the monitor service is running: if the interface is not in monitor mode it enters it for the burst and restores it afterwards (so it is not sniffing while injecting).
* Handshake files (`.pcap`, `.hc22000`) are written to `handshakes_dir()`.

**macOS:**
* The **built-in** backend lives in `src/tools/scanner/wifi_macos.py`, imported lazily only on darwin. `scan()` uses CoreWLAN via `pyobjc-framework-CoreWLAN` (conditional dependency, installed only when `sys_platform == 'darwin'`) and returns the **same normalized dict shape** as Linux. The USB RT2800 backend is separate (`wifi_rt2800.py`, below).
* **Built-in monitor RX works** on the Apple Silicon radio (no injection; use RT2800 USB for Deauther/CSA). It is done with `tcpdump -I -i <iface> -y IEEE802_11_RADIO -U -w -` (requires **root**/BPF and the interface to be **disassociated**, since monitor mode cannot run while associated). `wifi_macos.capture_loop()` parses the pcap stream and feeds `wifi_monitor._process()` — so networks, client probes and handshakes are collected exactly like on Linux.
* **Channel hopping works via CoreWLAN** (public API). `wifi_macos.set_channel(iface, chan)` uses `CWInterface.setWLANChannel:error:` (the API `airport` used) and always picks the **20 MHz** variant (beacons are 20 MHz wide; 40/80 MHz variants miss them). `wifi_macos.supported_channels(iface)` returns the radio's own channel list (2.4 + 5 GHz incl. DFS). **The radio latches onto the band it is on when `tcpdump` starts** (start it on 5 GHz and it only captures 5 GHz, even while changing channel), so `capture_loop()` runs **one `tcpdump` per band** — it binds each session by setting that band's first channel, then `_hop_band()` cycles the band's channels for `len(band) * HOP_DWELL + 5` s. `HOP_DWELL = 0.6` and the extra **+5 s slack** matter: `set_channel()` adds overhead, so a band pass takes longer than `len(band) * HOP_DWELL`, and without the slack the last channels of the band (e.g. 5 GHz ch161 / Pixel_4431) were cut off before the capture was stopped and their beacons were missed. `setWLANChannel` refuses to change the channel while the interface is associated, which is exactly the monitor-mode state. **Do not** try `dumpcap -k` (prints "Setting 802.11 channels is not supported on this platform") or `ifconfig <iface> channel` ("bad value") — they do not work on macOS 26; CoreWLAN is the only working path. Requires `pyobjc-framework-CoreWLAN` (already a darwin dependency) and root. The user can **lock a channel** (`wifi_monitor.lock_channel`): `capture_loop()` then opens a single `tcpdump` session on that channel and `_hop_band()` parks on it instead of cycling. Because the radio latches its band, a lock is honoured on both platforms, and the session is immediately recreated when the lock changes or is released (detected by `_pump()`/`_hop_band()` comparing `wifi_monitor._locked_channel`), so switching to a channel on the other band rebinds correctly. This lets a user park the radio on an AP's channel to catch a 4-way handshake — but the built-in radio cannot inject, so the handshake only appears if a client naturally (re)connects; use the RT2800 USB backend for Deauther/CSA.
* The old `airport` CLI was removed by Apple (only `airportd.sb` remains); `tcpdump -I` + CoreWLAN `setWLANChannel` replace it.
* Built-in non-root: no capture → `WifiView` falls back to the CoreWLAN scan (scan-only); `WifiDetailView` explains that built-in probe capture needs root. The **RT2800 USB** backend does **not** need root for capture/injection.
* Note: CoreWLAN scanning needs **Location Services** granted to the terminal; running as **root** (sudo) loses that grant and returns empty SSIDs — run Elwand as the normal user for built-in scanning, or as root for built-in monitor capture. The RT2800 USB scan does not use CoreWLAN/Location Services.
* `iface` discovery falls back to parsing `networksetup -listallhardwareports` if CoreWLAN is unavailable.
* No PMF field via CoreWLAN; the RT2800 USB scan reports `pmf` (`no`/`capable`/`required`).

### RT2800 USB backend (macOS)

Elwand bundles a userspace driver for Ralink/MediaTek RT2800 USB adapters
(`148f:3572` RT5592 is the validated reference). It enables monitor RX,
network/probe/handshake capture and frame injection (Deauther + CSA) on macOS
without a kext.

* **Source of truth for the driver:** `src/data/rt2800/source/` (GPLv2 +
  Ralink firmware license). The complete source ships in both the wheel and
  the sdist; `NOTICE` and `BUILD_INFO` in `src/data/rt2800/` record the
  license, provenance and binary SHA-256, and root `THIRD_PARTY_NOTICES.md`
  documents the GPLv2 driver and Ralink firmware. Build and refresh the shipped
  binary with `make -C src/data/rt2800/source/port install`. The runtime
  binary/firmware/licenses are shipped in `src/data/rt2800/` and copied to
  `~/.local/share/elwand/rt2800/` by `elwand_paths.rt2800_dir()` (the source
  directory is not copied to the runtime data dir).
* **Backend:** `src/tools/scanner/wifi_rt2800.py`, imported lazily only on
  darwin. It exposes the synthetic interface `rt2800usb0`; macOS has no real
  `enX` interface for this dongle.
* **Detection:** `ioreg -p IOUSB -l -w 0` filtered by
  `src/data/rt2800/usb_ids.json`. The init dialog shows a **HARDWARE** check
  (`USB Wi-Fi <chip>`) only when an adapter is present; if the driver is
  missing it is shown as a warning, never as a hidden failure. No adapter =
  no section/line.
* **Capabilities are per interface:** `capture_supported(iface)` and
  `injection_supported(iface)`. Built-in macOS = capture only; RT2800 USB =
  capture + injection; Linux = unchanged. `is_usb_iface(iface)` identifies the
  synthetic interface.
* **Driver contract:** stdout is machine data only, diagnostics go to stderr.
  Commands used by Elwand:
  * `rt2800d scan --json`
  * `rt2800d monitor <channel> <seconds> --pcap [--hop]` (radiotap/pcap on
    stdout; `seconds=0` runs until terminated)
  * `rt2800d deauth <channel> <bssid> <client> [count] [reason]
    [--pcap --capture-seconds N] [--dtim-sync]` (pcap mode also captures
    the reauthentication handshake; DTIM sync targets power-save clients)
  * `rt2800d csa <channel> <bssid> <new_channel> [client] [count] [switch_count]`
    (beacon-based CSA; `RT_CSA_ACTION=1` selects the action frame)
* **Timing:** USB Deauther/CSA are **beacon/DTIM-synced** (the driver waits for
  the AP's beacons). The Linux-only `interval`/`rate` and the USB-ignored
  `csa_interval`/`tx_rate` knobs do not change the USB timing; `count`,
  `reason`, `attack_window`, `observe_window` and `switch_count` still apply.
* **Lifecycle:** the USB adapter is exclusive. All driver operations are
  serialized through `wifi_rt2800._op_begin()`/`_claim_capture()`; scans during
  capture/attack return cached data instead of opening the USB device. Never
  call `rt2800d` directly from a UI/worker; go through the backend.
  `WifiMonitorService` starts one `rt2800d monitor` per enabled interface;
  `reserve_iface()` + `wait_iface_released()`/`wifi_rt2800.wait_idle()` stop
  that process before Deauth/CSA. `wifi_monitor.shutdown()`/
  `wifi_rt2800.cleanup()` terminate it. The backend retries/backoffs on
  `0xe00002c5` (device busy); if it persists, close other Elwand/rt2800d
  instances and unplug/replug the adapter. `deauth()` warns when the selected
  client has not been observed recently; keep it awake/connected and verify
  its current MAC (phones may randomize it).
* **Multi-BSSID:** the same SSID (e.g. BTT_LPX) can be exposed on 2.4 GHz and
  5 GHz with different BSSIDs/channels. Deauth/CSA use the selected BSSID's
  channel; the Deauther backend also adds other BSSIDs where the client was
  observed and other BSSIDs of the selected ESSID. Select the BSSID under which
  the client appears in the WifiOperator client list.
* **Power save / broadcast:** targeted USB deauth is beacon/DTIM-synced so
  sleeping clients are hit when they wake. Broadcast deauth affects every
  client on the BSSID; prefer a client MAC when the link carries the test
  environment's internet path.
* **Services/WifiView/WifiOperator:** `rt2800usb0` appears automatically in
  the WiFi interface list and Services toggle. WifiOperator accepts it for
  Deauther/CSA; the built-in macOS radio rejects injection with a clear
  message.
* **Packaging:** keep `"data/rt2800/*"` in `pyproject.toml` package-data and
  `include-package-data = true` plus the `MANIFEST.in` recursive include so
  the source ships in both wheel and sdist. `rt2800_dir()` copies only the
  top-level runtime files to the user data dir, never `source/`. Development
  overrides: `ELWAND_RT2800_BIN` and `ELWAND_RT2800_FW_DIR`.
* **Do not** import `wifi_rt2800` on Linux; every caller is behind
  `_IS_MACOS`/`is_usb_iface()` and the module is imported lazily.
* **Validation:** build the driver, run `scan --json` and `monitor --pcap` on
  the target channel, then Deauther/CSA from WifiOperator against an authorized
  lab network (BTT_LPX). The Pixel hotspot advertises PMF and is not a deauth
  target. For packaging, build the wheel/sdist and verify they contain
  `src/data/rt2800/source`, `NOTICE`, `BUILD_INFO`, the runtime binary/firmware
  and **not** `source/port/build`/`source/port/rt2800d`; reinstall with
  `pipx install --force .` and confirm the source is present in `site-packages`.

### Wifi Operator (`src/gui/dialogs/wifi_operator.py`)

The dialog has two tabs (Deauther / CSA Spoof), each with an interface selector, a network list, a client list, and a **parameter frame**:

* **CSA Spoof** reads its fields from `csa_attack.DEFAULTS` (`target_chan`, `attack_window`, `observe_window`, `count`, `csa_interval`, `tx_rate`, `duration`) plus an "All networks with this ESSID" toggle. On RT2800 USB it routes to `wifi_rt2800.csa_pulse`.
* **Deauther** reads from `wifi_monitor.DEAUTH_DEFAULTS` (`count`, `reason`, `interval`, `rate`) — the same defaults `deauth()` has always used. On Linux `deauth(bssid, client=None, iface=None, count=64, reason=7, interval=0.005, rate=2)` passes them to `_send_deauth()` (radiotap Rate + inter-frame interval). On RT2800 USB it uses the driver's beacon/DTIM-synced targeted deauth and pcap handshake capture. Reason is a plain numeric `Entry`.
* **RT2800 USB targeting:** select the BSSID under which the client appears; the backend expands to other BSSIDs of the same ESSID and sends unicast only to the selected client. Use **Single target**, not Broadcast, when the link carries the test environment's internet path.

### Handshakes (capture → hash → extract)

* The monitor writes `<SSID>_<BSSID>.pcap` (frames) and appends a hashcat 22000 line to `<SSID>_<BSSID>.hc22000` when a 4-way handshake completes. It registers the **raw `WPA*02*…` line** (not the file path) in the `hashes` table (`type="WPA handshake"`, `hascat_mode="22000"`); the same BSSID seen again updates that row with the latest line.
* The RT2800 USB Deauther runs `rt2800d deauth --pcap` and feeds that radiotap pcap through the same `_process` pipeline, so the client's reauthentication handshake is written exactly like monitor traffic.
* `credential_db.repair_handshake_hashes()` (called once at startup) rewrites legacy rows that stored the `.hc22000` path with the last line of that file.
* `wifi_monitor.extract_handshakes_from_pcap(path)` parses a `.pcap` and returns the handshakes it holds (`{bssid, client, ssid, keyver, messages, message_pair, line}`); the ESSID comes from the live networks, the sibling `.hc22000`, or the filename.
* The **Handshakes view** lists `.pcap` files. Clicking a name opens `ExtractHashDialog` with that pcap preselected; the **Extract hash** button opens it with the first pcap. The dialog derives the 22000 line, lets the user select a handshake, and saves it (`origin="manual extract"`).
* Console: `delete handshake <file|all>` removes the `.pcap` and its `.hc22000` sibling; its autocomplete lists every pcap plus `all`. In the Inventory, **Handshakes** sits right below **Hashes**.

**Rules for changes:**
* Never let macOS code run on Linux or vice versa — every platform branch must early-return.
* New scan fields must be added to **all** backends (Linux, built-in macOS, RT2800 USB) with identical keys.
* Keep `wifi_macos` free of tkinter and of module-level CoreWLAN imports (so Linux never touches it). Keep `wifi_rt2800` free of tkinter/CoreWLAN and import it lazily only on darwin.

---

## DICMA (`src/tools/dicma/`)

DICMA is Elwand's wordlist/rule generator, **owned by ArtesOscuras and fully integrated in the repo** (`src/tools/dicma/engine.py` + `__init__.py`). It must stay tracked: it was previously listed in `.gitignore` under "Third-party tools", which excluded it from the repo/wheel and broke `use dicma` on any fresh install (`ModuleNotFoundError: No module named 'src.tools.dicma'`). Never gitignore it again.

* Pure Python (stdlib only; `openai` imported lazily). Four modes: `users`, `related`, `passwords`, `rules`.
* Console: `use dicma <users|related|passwords|rules> ...`; GUI: `DicmaDialog` (`src/gui/dialogs/dicma.py`); agent tools: `dicma_generate_users`, `dicma_find_related`, `dicma_generate_passwords`, `dicma_generate_rules` (`src/llm/tools.py`).
* Output wordlists go to `lst_dir()`; rules go to `rules_dir()`.
* The GUI paths always set `engine._NO_MULTIPROC = True`, so the `massive_mode` multiprocessing branch (RAM-aware `multiprocessing.Pool`) is **not** used from Elwand.
* `related` is the only LLM-backed mode. It goes through **`LLMClient.raw_chat()`** — a verbatim (no system/mode prefix) variant of `chat()` that keeps the opencode header mimic and rate-limit retries — so it behaves exactly like the rest of Elwand. The engine (`ml_expand_words` / `_call_api` / `_call_api_batch`) takes a `complete(messages, **kwargs) -> str` callable instead of a raw OpenAI client, with a fallback when the provider rejects `response_format={"type":"json_object"}`.
* The console (`App._dicma_related_thread`) and the agent (`_dicma_find_related`) use the **active** provider. The `DicmaDialog` (Related Words and Passwords-with-LLM) has **Provider + Model** dropdowns fed from the configured providers (`_make_llm_selector`; `LLMClient(config=..., provider_id=...)` + `config.get_active_model(config, pid)`), so the user picks a Settings provider instead of typing base_url/api_key/model.
* `DicmaDialog` tab switches: `ttk.Notebook` moves focus into the new tab (`ttk::notebook::ActivateTab` → `focusFirst` → `traverseTo`), which would land on the first focusable widget — the **Output file** entry. `_on_tab_changed` clears any selection on the output entries and returns focus to the notebook, so switching tabs never leaves the output-file field focused/selected.

## Process View & Process Registry (`src/gui/views/process.py`, `src/process_registry.py`)

The **Process** view (`ProcessView`, nav name `process`) lists the tools Elwand is running in background threads. It sits in the nav bar between **Skills** and **Services** and is display-only (no stop action; use the `stop <tool>` console commands). **Shells** now lives in the Inventory view. It is reachable via the nav bar or `view process`. Listeners (mDNS/revershell) and the WiFi monitor stay in **Services** and are intentionally NOT shown here.

**`stop` autocomplete is dynamic:** `set_subcommands("stop", App._stop_targets)` filters the arg-1 popup to the tools/services currently running (listeners, scanner, fuzzer, bruteforce, webrecorder, tcp/udp scan, port-inspector, hashcat); `Console.set_subcommands` accepts a zero-arg callable for this. `whatweb`/`bannergrab` are not offered because the `stop` handler does not actually stop them.

**Listeners default to OFF.** The reverse-shell listener and the passive mDNS scanner are not started at boot (the init checks only show the hardware dialog); the user enables them from the **Services** toggles or `start shells-listener` / `start mdns-listener`. The passive mDNS scanner is additionally started on demand whenever the scanner is used — console `scan` / `use scanner`, the Scan dialog, or the agent `scan_interface` tool — via `App._ensure_passive_scanner()` (idempotent, locked).

**Registry (`src/process_registry.py`)** — pure-Python, thread-safe (`threading.Lock`), no tkinter (safe to import from `src/tools/**`):

* `register(name, detail="", icon="service.png") -> pid` — add a running process; `detail` is a short target/status string; `icon` is an icon filename.
* `finish(pid)` — remove it (idempotent; `None` is a no-op).
* `list_active()` — snapshot of active processes, oldest first, each with an `elapsed` (seconds) computed from `started` (`time.time()`).
* `clear()` — drop everything.

**How tasks register:**

* Engines self-register in `start()` by wrapping the worker thread so `finish()` runs in a `finally`:
  * `ActiveScanner` (`src/tools/scanner/active.py`) — registers in `start()`, finishes in `stop()` (name "Active scan", detail `<iface> <cidr>`).
  * `HashcatEngine`, `FuzzEngine`, `BruteForceEngine`, `Recorder` — wrap `_run` in `start()`.

  This covers console-, dialog- and agent-started engines automatically.
* `FuzzEngine` also keeps a class-level set of running instances (`_active`) with `stop_all()` / `active_count()`. The `stop fuzzer` command (and `use fuzzer stop`) calls `FuzzEngine.stop_all()`, so agent-started fuzzers are stopped even though the App only holds one `_fuzz_engine` handle (`_fuzz_start` also assigns it for consistency). The agent `fuzz_start` tool refuses to start a second scan while `active_count() > 0` (Elwand misbehaves with several fuzzers active); the system prompt tells the model to wait for the current scan and read `check_fuzz_results`.
* Inline threads in `App` use `App._tracked_thread(name, detail, icon, target, *args)`, which registers, runs `target(*args)` in a daemon thread, and finishes it in a `finally`. Used for: TCP scan, UDP scan, WhatWeb, Port inspector, Banner grab, Host identify, Ping, Nslookup, DICMA and the System command.

**The view** polls `process_registry.list_active()` every **1 s** (faster than Services, to catch short tasks), rendering columns icon · name · detail · `RUNNING` (green) + elapsed (`Ns` / `Nm Ss` / `Nh Mm`). Empty state: "No processes running.". Like other views it uses named fonts (`view_font`) and `icons.scaled(ICON_BASE)`. All entries currently use `service.png` (the `icon` field is reserved for future per-tool icons).

**TCP/UDP port scans:** `_tcp_scan_connect` / `_udp_scan_connect` submit ports to a `ThreadPoolExecutor` but **must not** use `with ThreadPoolExecutor(...)` — on stop, `__exit__` calls `shutdown(wait=True)` and drains the whole ~65 000-task backlog. They keep the executor on `self._tcpscan_executor` / `self._udpscan_executor`, break on the stop flag, and `shutdown(wait=False, cancel_futures=True)` in a `finally`. `_check` also early-returns if the scan is no longer running. Without this, the scan thread lingers ~16 min and the non-daemon executor threads block interpreter exit (app never closes). `_on_close` and every `stop` path cancel the executors (and kill a running nmap subprocess).

**Rules:**

* Register every new long-running tool: either self-register in the engine's `start()` with the wrap/finally pattern, or use `App._tracked_thread`.
* Keep names/details short; `detail` is a single column.
* Do not add listeners/WiFi monitor here — they belong to Services.

## Navigations (browser recordings)

Elwand records browser navigations through the **Webrecorder** (CDP on port 9222) and keeps
them for later analysis. They used to be called "evidence"; the store, the view, the console
commands and the agent tools are now all named **navigation(s)**.

Navigations are stored under:

```
~/.local/share/elwand/sessions/<id>/workingdirectory/navigations/
```

Layout of each recorded session (`"format": 2` in `session.json`):

```
<name>/session.json        target, browser, started_at, ended_at, request_count,
                           navigations[] (url, frameId, loaderId, type, ...),
                           certificates[] (subject, issuer, cipher, keyExchange,
                           certificateId, SAN, SCT/CT), security_states[],
                           dialogs[], websockets[] and eventsource[] summaries
<name>/events.jsonl        raw CDP event log (dataReceived and ws/SSE frames
                           excluded; those live in their own logs)
<name>/websockets/<id>.jsonl   created/handshake_request/handshake_response/
                               frame(sent|received)/error/closed
<name>/eventsource/<id>.jsonl  server-sent events (eventName/id/data)
<name>/NNNN_<METHOD>_<path>/request.json    url, method, resourceType, headers,
                                            headers_extra, cookies,
                                            associated_cookies, postData,
                                            frameId, loaderId, documentURL,
                                            initiator, priority, isSameSite,
                                            timestamp, wallTime, redirectChain
<name>/NNNN_<METHOD>_<path>/response.json   status, statusText, protocol,
                                            mimeType, charset, headers, cookies
                                            (with attributes), remoteIPAddress,
                                            remotePort, connectionId,
                                            fromDiskCache/ServiceWorker/
                                            PrefetchCache, encodedDataLength,
                                            timing (full CDP breakdown),
                                            securityDetails (cipher, keyExchange,
                                            certificateId, SCT/CT),
                                            blockedReason, corsErrorStatus,
                                            error, body {file,size,encoding,
                                            fetched,skipped,error}
<name>/NNNN_<METHOD>_<path>/body.<ext>      response body with its real
                                            extension (body.html/json/js/png/
                                            bin/...), written even when empty
```

Capture notes: `Network.getResponseBody` failures are recorded (`body.error`),
redirects/HEAD/failed/cached entries are stored with `body.skipped` or no body,
requests still in flight when the recording stops are flushed without a body,
and bodies are never written as text when they are binary.

**Shared writer:** `src/tools/webrecorder/writer.py::NavigationWriter` owns the
layout below; both `Recorder` (webrecorder) and `BrowserEngine` (agent browser)
feed it CDP events. It writes each request as it completes, updates
`session.json` live (every 2 s and on frame navigations) and finalizes the
in-flight requests + WS/SSE/cert summaries on stop, so an interrupted session
still leaves a valid recording.

Reading (agent): use `read` (offset/limit paging, binary files are rejected and
images reported) or `grep`; `check_navigations` lists files with their sizes.

Shell recordings from the terminal ("Record shell") are stored in the same directory as
`<name>/session.json` (`type: "shell_recording"`, shell id/IP) + `shell_output.txt`; the
detail view renders them with their own layout.

Purpose:

* Preserve recorded traffic and shell output generated during operations.
* Support later analysis by Large Language Models (LLMs).
* Maintain a reproducible assessment trail.

Guidelines:

* Store navigations in a structured and consistent manner.
* Prefer machine-readable formats when practical.
* Avoid modifying existing recordings unless explicitly required.
* Preserve timestamps and contextual metadata whenever possible.
* The store was renamed from `evidence/` to `navigations/`; `src/sessions.py`
  (`_migrate_navigations_dir`) moves legacy `evidence/` directories on bootstrap and on
  session switch, and `_LEGACY_RENAMED_DIRS` maps the old flat-layout name.
* The agent learns what a navigation is from the tool descriptions and from the
  `Navigations:` block of the `system` prompt. `src/llm/config.py` patches prompts
  saved by older versions: it replaces `check_evidences`/`read_evidence`/
  `delete_evidence` with the new tool names and appends the block when missing
  (same approach as the decorative `bash` note). When renaming a tool,
  add it to `_RENAMED_TOOLS`.

---

### LLM Integration (`src/llm/`)

Elwand integrates with LLMs via an extensible provider system supporting any OpenAI-compatible API (OpenAI, Anthropic, DeepSeek, Ollama, OpenRouter, etc.).

**Architecture:**

* `config.py` — Persists provider configs to `~/.local/share/elwand/llm.json`. Each provider key doubles as its display name (no separate `name` field). Per-provider `base_url`, `api_key`, `models`, and optional `context_limit` (manual override; blank = auto). Active model is per-provider (`active_models` dict, not global — avoids cross-provider model confusion). System prompts stored in `prompts` dict (deep-merged from defaults on load). The default `system` prompt is the `_SYSTEM_PROMPT` constant (built from `_WEB_SESSIONS_PROMPT` + `_FINDINGS_PROMPT`); `load()` replaces a stock old prompt wholesale when it still carries `_OLD_DEFAULT_PROMPT_MARKER` and lacks the findings block, and otherwise patches the saved prompt in place (removes the obsolete "don't use markdown" and raw-POC-code lines, appends findings/web sections when missing). `_REMOVED_TOOL_PHRASES` also handles the old fuzz/reverse-shell/antibot wording, the POC rules that no longer apply and the consultor tool list. Built-in default providers: `opencode` (free tier at `https://opencode.ai/zen/v1`, empty `api_key` — the free models don't require a key, but a user with an opencode zen subscription can fill their own key) and `ollama` (local). New installs start with `opencode` active and `big-pickle` as the model.
* `models_catalog.py` — resolves the model's real context window the way opencode does: downloads the **models.dev** catalog (`https://models.dev/api.json`) with `urllib.request` (no new deps), caches it to `~/.local/share/elwand/databases/models_catalog.json` (TTL 24h), and exposes `lookup_context_limit(model_name)`. `refresh_async()` prefetches in a daemon thread (never blocks the GUI). The OpenAI `/models` endpoint does **not** return context limits — that's why the catalog is used.
* `ollama.py` — reads server-side state (Elwand never starts/configures the Ollama server): `list_models` (`/api/tags`), `running_context` (`/api/ps` `context_length`), `modelfile_context` (`/api/show` `num_ctx`), and `resolve_context` (running > Modelfile). Ollama's OpenAI-compatible endpoint **ignores `num_ctx`** and uses the Modelfile/server default (~4096), so for an Ollama provider `_get_model_context_limit()` uses the **server value** (cached ~15 s, refreshed in a background thread) instead of the model's theoretical max; fallback is `DEFAULT_CONTEXT` (4096). The provider editor's Detect lists the models and shows the server context (it only pre-fills the field when empty, so a user value is preserved).
* **Ollama per-model context:** a positive provider `context_limit` is treated as the desired window and enforced by creating/using a **derived model** `<model>-ctx<N>` via `POST /api/create` (`from` the base model + `parameters.num_ctx`; it references the base blobs, so it costs almost no disk). `LLMClient._apply_ollama_context()` (called from `_ensure_client`, i.e. in a worker thread) switches the request model to that derivative; `ensure_context_model()` skips creation when it already exists. This is the only way to make a specific context effective without restarting the server (the env var `OLLAMA_CONTEXT_LENGTH` is global and needs a restart). The old `<model>-ctx<N>` variants are not deleted automatically.
* `env.py` — environment block appended to agent/consultor system prompts for **every** provider: absolute working directory, platform, today's date and a bounded workspace listing. The listing covers the working directory and its immediate subdirectories, at most **20 entries per directory** (directories first), with `... (N more)` when there are extras and `(empty)` for empty folders; it is capped at 200 lines / 12 KB. `op-big-pickle` additionally includes `Workspace root folder` and `Is directory a git repo` (its server requires the OpenCode `<env>` shape); other providers omit the git fields. `apply_env()` is idempotent (skips a prompt that already has `<env>`). Pure stdlib, no tkinter.
* `client.py` — `LLMClient` wraps `openai.OpenAI`. `chat()` / `chat_stream()` / `chat_with_tools()`. Prepends purpose-specific system prompt unless the caller supplied a `system` role; Elwand's own `_is_context` / `_is_progress` / `_is_compaction` system messages are ignored for that check (so skills and the environment block stay injected after the state snapshot and after compaction). `_messages()` calls `env.apply_env()` for agent/consultor turns on every provider (and always for `op-big-pickle`, including its compaction calls, where the file listing is skipped to save budget). Timeout: 300s. `chat_with_tools()` is fully streaming (`stream=True` + `stream_options={"include_usage": True}`), checks `stop_event` per chunk, and returns the accumulated final `content` string (or `None`).
* `settings.py` — Settings dialog: **Models** tab (provider cards, click to edit/set active) + **Prompts** tab: a large **System prompt** box (edits `prompts.system`; other prompt keys such as `investigate_interests` are preserved untouched in `llm.json` and are no longer shown) and a smaller **Recurrent prompt** box with an ON/OFF switch (default ON). The recurrent prompt is appended to every user turn in agent and consultor mode and is stored in `settings.json` as `recurrent_prompt: {enabled, text}` (`src/settings.py: DEFAULT_RECURRENT_PROMPT` / `recurrent_prompt()`); the tab's Save button writes the system prompt and the recurrent text, while toggling the switch saves immediately.

**Opencode Headers Mimic (`client.py`):**

Elwand identifies itself as the official OpenCode client to the opencode zen API. This ensures compatibility and avoids spurious `FreeUsageLimitError` (429) from servers that validate the client identity.

When the active provider is `opencode`:

1. **API Key**: `api_key` defaults to `"public"` (the opencode free-tier credential) if left empty. Users with a subscription can override it in Settings.
2. **SDK Suppression**: The Python openai SDK injects `x-stainless-*` headers identifying it as an OpenAI Python SDK consumer. These are removed **per request** by passing them with `Omit()` in `extra_headers` (`_opencode_headers()`); `default_headers` only overrides `User-Agent`.
3. **Request Headers**: Every API call includes `extra_headers` with:
   - `x-opencode-project`: project id. Real opencode sends the sha1 of the git remote (or the root commit), or `global` when there is no repo. Elwand has no project concept, so a fixed plausible sha1 is used as the default (`_OPENCODE_PROJECT`); it is overridable per client via `LLMClient(project_id=...)`, persisted in `session.json`, and rotated with `debug rotate_opencode_headers`.
   - `x-opencode-session`: the **session** id (`ses_` prefix), **stable for the whole Elwand session**, persisted in `session.json` and rotated only on `reset`.
   - `x-opencode-request`: the **user-turn** id (`msg_` prefix), generated once per user prompt and reused by every tool-call round-trip within that turn.
   - `x-opencode-client`: Always `"cli"`.
4. **ID Format**: IDs follow OpenCode's `identifier.ts` format: prefix + 6 bytes hex (timestamp; `descending` = inverted, used for `ses_`; ascending for `msg_`) + 14 random alphanumeric chars (`[0-9A-Za-z]`). Generated by `_generate_opencode_id()`.
5. **User-Agent**: Set to `opencode/latest/1.18.35/cli`.
6. **Reset**: `reset` clears `_llm_session_id`, `_llm_project_id`, and `_llm_request_id`, so the next call gets a fresh session, project, and turn id. The stable session id is stored by `App._llm_session()` and persisted via `session.save(..., session_id=..., project_id=...)`. The `debug rotate_opencode_headers` command rotates the session and project ids on demand (the request id already rotates per turn).
7. **DICMA tools**: `dicma_find_related` also applies the same opencode headers when the active provider is `opencode`.

For all other providers (ollama, custom), the behavior is unchanged — no headers are injected, no API key is forced.

**Console integration:**

* **Consultor / Agent modes** are entered via the **Tab mode cycle** (Normal → Consultor → Agent). The old `consultor`/`agent` console commands were removed, and there is no one-shot `<mode> <prompt>` form anymore.
  * **Consultor** turns the prompt yellow (`Consultor>`); all input is sent to the LLM, which may call only read-only tools (`chat_with_tools(allowed_tools=CONSULTOR_TOOLS)`).
  * **Agent** turns the prompt blue (`Agent>`) with full tool access.
  * Both modes accept the same inline commands: `exit`, `stop`, `reset`, `compact`, `queue`, `clear`, `menu`, and `debug`.
* `settings` — opens LLM configuration dialog.

**`set` command (Elwand> prompt):** `set provider` alone prints the active provider and the available ones; `set provider <name>` switches the active provider, ensuring `active_models[<name>]` is set (defaults to the provider's first model) and persisting `llm.json`. The arg-2 popup lists every configured provider, marking the active one with a leading `*` (registered via `console.set_arg2_provider("set", "provider", App._autocomplete_providers)`; handler `App._cmd_set` → `_cmd_set_providers`). `set session <id|name>` switches the active work session (arg-2 autocomplete by custom name; handler `_cmd_set_session`). `set skill <category> <skill>` toggles a bundled skill (see Skills): `set skill` lists the categories, `set skill <category>` lists its skills in green/red, and the arg-2/arg-3 popups show categories then coloured skills (handler `_cmd_set_skill`).

**Provider management (Elwand> prompt):**
* `add provider` — opens the provider editor dialog in "new" mode (`open_provider_dialog(parent, config, refresh_cb, is_new=True)`); on save it persists `llm.json` and prints a console confirmation via the refresh callback.
* `delete provider` — arg-1 `provider`; the arg-2 popup lists every configured provider (same `*`-marked list as `set provider`), and `delete provider <name>` removes it, switching `active_provider` to the first remaining one if the deleted provider was active and refusing to delete the last provider (`App._cmd_delete_provider`).

Both modes display the model output in white, marked with a colored `▣` (blue for agent, orange for consultor). User input is shown as opencode-style **blocks**: `Console.user_prompt()` writes the echoed `User prompt > ` prefix (mode colour) plus the text with the `user_block` tag (grey `#1f1f1f` background, 10 px l/r margins, 3 px spacing, trailing newline tagged so Tk paints the bar across the line). The same block is used for the `Elwand> ` command echo and `!` system commands, so every user action is visually distinct from the black model background. The prefix is part of the block; segments are stored as `{"__user__": color}` (prefix) and `"__user__"` (text + newline) so `restore_segments()` rebuilds them, with Markdown on or off.

**Markdown rendering:** the agent/consultor output is rendered as markdown, following opencode's dark-theme colors: headers (`#`–`######`) in **bold and the same size as the body**, using the blue accent `MD_HEADER` (`#5ba3ec`) instead of growing each level (they used to reach 19 px and waste vertical space); paragraph breaks are preserved by `_make_stream_emitter` — it drops leading blank lines and collapses runs of empty lines to one (opencode style) instead of discarding them, so text no longer merges with the previous line or the following header; `**bold**` in bold white; `*italic*`/`_italic_` in yellow; inline `` `code` `` in green; blockquotes (`>`) in yellow; links `[text](url)` show the text in cyan; list markers `-`/`*`/`+` in blue and `1.` in cyan; horizontal rules (`---`) in grey; fenced code blocks (```) with a dark background; tables are aligned with `│`/`─` box-drawing. Only agent/consultor output is rendered; all other console messages (info, warnings, `[tool]`) stay plain, and the `User prompt >` echo is not markdown (it is a user block, see above). The markdown logic lives in `MarkdownRenderer` (`src/gui/markdown.py`), a standalone class that renders into any `tk.Text` widget — the console delegates to it (`Console._insert_markdown` → `MarkdownRenderer.insert_line`), and the report detail view uses it directly (`render()`). State (`_in_code_block`, `_table_buffer`) is tracked per line and reset at the start of each exchange (`reset_markdown_state()`), flushed at the end (`flush_markdown()`), and preserved across restarts by re-rendering `"__md__"` segments in `restore_segments()`.

**Restoring the console (`Console.restore_segments`):** the `Text` is re-enabled for **every** segment — `_insert_tool_line()` leaves it `state=disabled` and Tk silently drops inserts into a disabled Text, so enabling it only once at the top lost every message (markdown and notices) that came after the first tool call when the session was reopened. Table rows are buffered by `MarkdownRenderer` and get no newline of their own; a plain/colored/tool segment flushes the pending table first so it keeps its position, and the same buffering rules apply to live writes (`_write_segments` skips the newline of a buffered row, and `Console.write`/`Console.tool` flush the pending table first, re-enabling the widget because it is normally left disabled). Segments stored as plain strings (legacy tool lines) are collapsed to the one-line form on restore, which is why `get_segments()` can differ from the input for old sessions.

**Markdown toggle:** the setting `console_markdown` (default `true`, persisted in `settings.json`) controls whether `"__md__"` segments render as markdown or plain white text. It is toggled from **Settings → Console → Markdown interpretation** (ON green / OFF grey, same Label-switch pattern as the Safety tab). The console checks the setting on every write (`Console._markdown_enabled()`), so new output switches instantly without restart; toggling also re-renders existing history via `restore_segments(get_segments())`. Segments are always stored as `"__md__"` regardless of the toggle, so sessions remain re-renderable when the setting changes.

**Rules:**

* All LLM calls run in daemon threads. Output dispatched to main thread via `app._safe_after(callback, *args)`.
* The `openai` library is used for all providers by setting a custom `base_url`.
* System prompts are configurable per purpose (`system`, `investigate_interests`).

**Turn Notes / Recurrent Prompt:**

Every user turn in agent and consultor mode gets the **recurrent prompt**
appended after the user text (`App._turn_notes()` → `settings.recurrent_prompt()`).
Default (`src/settings.py: DEFAULT_RECURRENT_PROMPT`):

```
[progress] Before finishing, call progress_append with at most 2 short lines of what you did (Done only).
[style] Keep answer short, no recap, no long explanation unless asked. Expand only when the user requests detail.
```

It is stored in `settings.json` as `recurrent_prompt: {"enabled": bool, "text": str}` (missing → enabled with the default; disabled or empty → nothing is appended). It is edited in **Settings → Prompts** in its own box with an ON/OFF switch (ON green, OFF grey); toggling saves immediately, the **Save** button persists the text (and the system prompt). No code change is needed to adjust the wording.

**Provider Edit Dialog:**

The provider editor lives in `src/gui/dialogs/settings.py` as the module-level `open_provider_dialog(parent, config, refresh_cb=None, is_new=False, preselected=None)` (so it can be opened outside the settings dialog, e.g. from the console). `SettingsDialog._open_provider_dialog` is a thin wrapper that passes `self._config` and `self._refresh_providers`. It uses these design patterns:

* **Single "Name" field** — the provider key doubles as its display name. Changing the name renames the provider (updates `active_provider` and `active_models` references automatically).
* **Models** — an editable `ttk.Combobox`. Auto-detection triggers on `<FocusOut>` of the Base URL or API Key fields, running the OpenAI `models.list()` API call in a daemon thread. A "Detect" button provides manual fallback. Callbacks catch `tk.TclError` to avoid crashes if the dialog is closed before detection completes.
* **Provider selector** — uses `tk.OptionMenu` (not `ttk.Combobox` with `state="readonly"`) because macOS Aqua ignores ttk dark theme styling on readonly comboboxes, displaying a bright white background.

### Debug Commands

`debug` is a console command available in **all three prompts** (`Elwand>`, `Consultor>`, `Agent>`). In agent/consultor modes it is intercepted by `App._maybe_debug_command()` only for known subcommands, so a prompt that merely starts with the word "debug" falls through to the model.

* `debug ctx_screenshot` — writes a JSON snapshot of the current LLM context to `runtime_logs_dir()`.
* `debug rotate_opencode_headers` — generates a new opencode session id and a new project id (40-hex sha1), resets the request id, and persists them via `_save_session()`. See "Opencode Headers Mimic".

### Agent Tool-Calling (`src/llm/client.py` → `chat_with_tools()`)

The agent mode gives the LLM the ability to call **57 tool schemas** that read, write, execute and modify application state and trigger network operations. There are no decorative placeholders. It is activated by cycling into agent mode with **Tab** (see "Console integration").

**Tool-calling loop** (fully streaming):

`chat_with_tools()` issues a single streaming request (`stream=True` + `stream_options={"include_usage": True}`, with a fallback when the provider rejects `include_usage`), iterating chunks and:
- checking `stop_event` **per chunk** (aborts immediately and closes the stream — opencode-style interruption),
- emitting text deltas via `on_text` as they arrive,
- accumulating `tool_calls` by `index` from the streaming delta format,
- reading `usage.prompt_tokens` from the final chunk into `_total_api_tokens`.

When the stream ends with `finish_reason == "tool_calls"`, it appends the assistant message (with `tool_calls`), executes each tool (respecting `allowed_tools`), appends the tool results, calls `on_flush()`, and loops. Otherwise it calls `on_flush()` and returns the accumulated final `content` string (or `None` if stopped/no response).

**Method signature:**

```python
def chat_with_tools(self, messages, on_tool=None, model=None, tool_context=None, on_text=None, stop_event=None, on_warning=None, allowed_tools=None, on_flush=None, on_tool_start=None):
```

- `on_tool_start(name, args, call_id)` — callback invoked **before** a tool executes (used by the mobile client to show it running).
- `on_tool(name, args, result, call_id)` — callback invoked after each tool execution (console logging and `tool_result` SSE events).
- `on_text(text)` — callback invoked with each text delta (used for live streaming display).
- `on_flush()` — callback invoked at the end of each stream (flushes any buffered line; resets the `▣` first-line marker).
- `stop_event` — `threading.Event` to cancel the loop cleanly (checked per chunk).
- `on_warning(msg)` — callback invoked when the model outputs invalid XML tool call syntax (corrected via system message injection).
- `allowed_tools` — a `set` of tool names allowed to execute; `None` = all (agent). In consultor mode this is `CONSULTOR_TOOLS`; non-allowed tools return a "not available in consultor mode" string (the tool schemas are still sent so context stays equivalent).
- `tool_context` — passed through to tool handlers. In agent/consultor mode this is the `App` instance.

### Interruption (Esc / `stop`) — safe hard abort

`Esc` (console) and `stop` (agent/consultor) call `App._stop_llm()`: it sets the
turn's `_agent_stop_event`, calls `LLMClient.cancel()` on the active client, stops
the spinner/restores the prompt right away and prints "Interrupting ...".
`_llm_running` stays True until the worker unwinds, so a new turn cannot overlap;
when it does unwind the app prints "Agent stopped."/"Consultor stopped." and (if
the queue is not empty) starts the next queued prompt.

**Why `cancel()` must shut the socket down (not just close the response):** a
worker blocked in `socket.recv()` inside `for chunk in stream` is **not** woken when
another thread calls `stream.close()` — the file descriptor stays alive until the
interrupted call returns, so the worker hung forever (spinner stopped, the tool
loop never ended, `_llm_running` stayed True and no new prompt could run). Tk
could also freeze if the close itself waited on the transport. `cancel()` now:
sets `_cancelled`, finds the underlying `socket.socket` reachable from
`stream.response` (`_find_sockets`, a bounded attribute walk that also covers the
`op-big-pickle` utls client), calls `shutdown(SHUT_RDWR)` on it (which **does**
wake the blocked `recv()`), and closes the response in a short-lived daemon thread
so the UI thread never blocks. The read then raises `APIConnectionError`,
`chat_with_tools` sees `_cancelled` and returns `None` without touching the
messages.

Context safety (the reason cancellation never corrupts the history):

* **Nothing is written while streaming** — content and tool-call deltas are
  accumulated locally; the assistant message is only appended after the stream ends.
* **Closing the stream mid-read** makes `chat_with_tools` catch the exception,
  check `_cancelled`/`stop_event` and return `None` **without mutating messages**.
* **Tool batches are atomic**: `boundary = len(messages)` is recorded, the assistant
  message is appended, and exactly one `tool` result is appended per `tool_call_id`
  (tools after a stop return `"Tool '<name>' cancelled (agent stop requested)."` via
  `execute()`). Any unexpected exception truncates `messages[boundary:]`.
* **`validate_messages(messages)`** runs before every request (and when loading
  `session.json`): it drops orphan `tool` messages and synthesizes
  `"Tool result missing (interrupted)."` for any `tool_call_id` without a result, so
  a later request can never fail with OpenAI's orphaned `tool_calls` 400.
* **`bash` is interruptible**: it polls `ctx._agent_stop_event` every 100 ms while the
  process runs, kills the process group on stop and returns the partial output plus
  `[interrupted by user]` (a normal tool result, keeping the batch valid).
* **Compaction is interruptible**: `compact_messages(..., stop_event=...)` streams the
  summary via `LLMClient.chat_text_stream()`, aborts on stop and returns `False`
  without touching `messages`; the app exposes the compaction client as the active
  `_llm_client` so `cancel()` reaches it.

### Tool Definitions (`src/llm/tools.py`)

Tools are defined as a list of OpenAI function-calling schemas in the `TOOLS` variable. Each entry follows the `{"type": "function", "function": {...}}` format with `name`, `description`, and `parameters` (JSON Schema).

`bash` is a real execution tool (see Files below) and is intentionally **not** in `CONSULTOR_TOOLS`.

**57 functional tools** in eight categories:

**Data tools** (24) — query and manipulate inventory, no `tool_context` needed:

**Query tools:**

| Tool | Description |
|---|---|
| `check_status` | Get current Elwand state summary: all machine IPs with hostname, domain, device type, and port counts; all domain names; plus counts of users, credentials, passwords, hashes, navigations, shell sessions |
| `check_machine` | Get all known info about a machine (IP, hostname, IPv6, MAC, model, device type, OS, domain, timestamps, ports, banners, directories with notes, web services, users) |
| `check_domain` | Get all known info about a domain (subdomains with IP/last seen/endpoint count, directories with notes, web services, machines) |
| `check_inventory` | Get full inventory: users, credentials, passwords, hashes, people, tickets, dictionaries, rules |
| `check_hash` | List all hashes (truncated). With `hash_id`: return full hash value and details |
| `check_shells` | List all shell sessions with ID, type, status, active flag, IP, ports, OS, timestamps |
| `check_navigations` | List recorded navigation sessions with metadata (no file contents; files are listed with their sizes). Without `name`: sessions list, paginated via offset/limit (default 20). With `name`: that session's files + request dirs, paginated via offset/limit (default 60). |
| `check_fuzz_results` | Retrieve fuzz results for a machine: saved directories and subdomains discovered via fuzzing. Uses offset/limit pagination (default: 60 entries per section). |

**Mutation tools:**

| Tool | Description |
|---|---|
| `add_user` | Add a user to inventory (`username`, `utype`, `machine`, `domain`, `origin`) |
| `delete_user` | Delete a user by username |
| `add_machine` | Add a machine (IP) to network inventory |
| `add_domain` | Add a domain to inventory (`domain`, optional `protocol` http/https) |
| `add_subdomain` | Add a subdomain to an existing domain (`domain`, `subdomain`); also registers the host, resolves its IP and links it (`surface.ensure_host`) |
| `add_credential` | Add credential (username + password or 32-char NT hash). Auto-detects NT hash vs plaintext; computes NTLM hash for plaintext passwords |
| `add_hash` | Add hash entry to inventory (`hash_type`, `hash_value`, `hascat_mode` optional) |
| `delete_hash` | Delete hash by ID |
| `add_password` | Add password to inventory |
| `delete_credential` | Delete credential by username |
| `delete_machine` | Delete machine by IP or ID |
| `delete_domain` | Delete domain by name |
| `manage_endpoint` | Add, delete or annotate an endpoint (`action`: add/delete/note; `target`: domain/subdomain, machine IP or #id; `path`; optional `port`/`scheme`; `note`). Normalizes the path, infers port/scheme (https->443, http->80, port->scheme), auto-registers an unknown host on add (machines must exist), requires the endpoint to exist for note/delete, and deleting also removes its note. |
| `delete_password` | Delete password from inventory |
| `add_person` | Add a person to the people inventory (`first_name`, `last_name`, `company`, `domain`, `username`, `role`, `linkedin_url`, `source`, `interests`) |
| `delete_person` | Delete a person by ID |

**File tools** (7) — `read`/`grep`/`glob` are read-only (allowed in consultor), `write`/`edit` mutate, `bash` executes and `progress_append` appends to `progress.md`; no `tool_context` needed:

| Tool | Description |
|---|---|
| `read` | Read a file or directory (`filePath`, optional `offset`/`limit`). Files: 1-based `N: content` lines, max 2000 lines / 50 KB per call, lines clipped at 2000 chars, `offset`/`limit` paging, binary rejected, images reported as MIME/size (no attachment), invalid UTF-8 is an error. Directories: one entry per line, subdirectories end with `/`, paginated. Relative paths resolve from the working directory; absolute paths anywhere are allowed (read is allowed outside). Marks the file in the generic read registry (and in the POC/report registries when applicable). |
| `grep` | Regex content search (`pattern`, optional `path`, `include` file glob, `limit` max 100). Returns matching file paths, line numbers and bounded previews; binary files skipped. |
| `glob` | Files by glob pattern (`*`, `?`, `**`) under `path`; absolute results, `limit` max 100. |
| `write` | Create or overwrite a file (`filePath`, `content`), creating parent directories. Prefer `edit` for existing files and do not create new files unless the task requires it. An existing file MUST be read with `read` first and unchanged. Preserves an existing UTF-8 BOM and writes atomically (temp + `os.replace`, keeping the mode). Returns `Created/Wrote file successfully: <path>`. Outside the working directory it is denied unless `agent_write_exec_outside` is enabled (Settings > Safety). |
| `edit` | Exact replacement in one file (`filePath`, `oldString`, `newString`, `replaceAll`). The file must exist and MUST be read first and unchanged; `oldString` must be non-empty and unique unless `replaceAll` is true; identical strings are rejected. Converts the replacement to the file's line endings, preserves BOM, writes atomically. Returns `Edited file successfully: <path>`, the replacement count and a diff preview. Same outside-directory policy as `write`. |
| `bash` | Execute one shell command (`command`, `description`, optional `workdir`, `timeout` in ms); each call is a fresh shell (cd/exports do not persist). cwd defaults to the working directory; relative `workdir` values resolve from it; an external workdir requires `agent_write_exec_outside` (Settings > Safety). Timeout 120000 ms default, 600000 max. The model sees up to 50 KB (32 KB head + 16 KB tail when truncated); larger output is saved in full to `cache/` and the note names the cache file so the model can `read` or `grep` it. Irreversibly destructive commands (`rm -rf /`, fork bomb, `mkfs`, `dd` to a disk) are blocked. Absolute external path arguments produce advisory warnings. HTTP(S) requests made with curl/wget or Python (`requests`, `urllib`, `httpx`, `aiohttp`, `curl_cffi`) and literal URLs in the command/output are captured into the surface (`record_bash_http`, default ON). |
| `progress_append` | Append 1-2 short Done lines to `workingdirectory/reports/progress.md` (`text`); caps at two lines (~300 chars each), rejects empty/Goal/Next lines, creates the file with `# Progress` when missing, and never rewrites existing entries. Hidden from the console tool log; allowed in consultor. |

Implementation (`src/llm/filesearch.py` for read/grep/glob; `src/llm/tools.py` for write/edit):

* Every handler resolves the path with `permissions.resolve`/`require` (expands `~`,
  relative to the working directory, symlinks resolved). **Reads are not confined**:
  any absolute path the user can read is allowed; `grep`/`glob` default to the
  working directory.
* `read` streams lines (a huge single line is never loaded whole), caps at 2000
  lines / 50 KB per call, clips lines at 2000 chars, rejects binary files (known
  extensions, NUL byte or >30% non-printable; PDF included), requires valid UTF-8
  and reports images (png/jpeg/gif/webp) with MIME and size instead of attaching
  them. It marks files in `_file_reads` (generic) and in `_poc_reads`/`_report_reads`
  when the path is inside those folders.
* `grep` is a pure-Python walk (no ripgrep dependency): regex, optional `include`
  glob, 100-match cap, 2.5 s budget, skips files >10 MB and binary files, and skips
  `.git`/`node_modules`/`__pycache__`/virtualenvs. Output groups matches per file
  with `Line N: preview` and a truncation note.
* `glob` uses `glob.glob(recursive=True)`; only regular files are returned as
  absolute paths, capped at 100 with a truncation note.
* `write`/`edit` resolve through `permissions.require("write", path)`: allowed inside
  the working directory; outside only when the `agent_write_exec_outside` setting is
  on. They keep Elwand's read-before-write guard via the generic `_file_reads`
  registry (`realpath` + `mtime_ns`): an existing file must have been read with
  `read` and not changed since (a changed mtime asks for a re-read). `write` creates
  parent directories and preserves an existing UTF-8 BOM. `edit` rejects an empty
  `oldString` (use `write` to create), rejects identical strings, converts the new
  text to the file's line endings, preserves BOM and returns a diff preview. Both
  write atomically (temp file + `os.replace`) and keep the target mode.
* `TOOL_BYTE_LIMITS["read"]` is 60 KB so a full 50 KB page is not re-truncated by
  `_bound_tool_output`.

**Network tools** (9) — trigger operations, require `tool_context` (App instance):

| Tool | Description |
|---|---|
| `list_interfaces` | List available network interfaces (skips `lo0`) |
| `scan_interface` | Scan local network on an interface (`iface`). Long-running async — results arrive via event bus |
| `scan_ip` | Scan a specific IP for OS/device identification. Synchronous — returns result directly |
| `stop_scan` | Stop the active network scan |
| `port_scan` | Scan TCP or UDP ports on an IP (method: "tcp" or "udp"). Returns common ports immediately; full 65535 scan continues in background (results via `check_machine`) |
| `ping` | Ping an IP address. Synchronous — returns time + TTL directly |
| `nslookup` | DNS lookup on a hostname. Synchronous — returns resolved addresses directly |
| `port_inspector` | Inspect a TCP port by sending service-specific probes. Synchronous — returns identified service banners directly |
| `bannergrab` | Open a raw TCP connection to an IP:port and wait up to 2s for a banner/response. Synchronous — returns received data directly |

**Web tools** (4) — fetch URLs, drive a real browser, search the web, and browse GitHub repos, no `tool_context` needed:

| Tool | Description |
|---|---|
| `webfetch` | Fetch a URL as markdown or raw (`url`, optional `format`, `method`, `body`, `content_type`, `headers`, `antibot`). Uses `curl_cffi` with Chrome impersonation to defeat TLS fingerprinting (the UA is derived from curl_cffi's `DEFAULT_CHROME` in `src/tools/http.py` so the UA and `sec-ch-ua`/Client Hints match; cookies are not persisted between calls — pass `headers.Cookie` explicitly). Default GET; use POST only when submitting data with explicit content_type. Use headers for custom HTTP headers (Cookie, Authorization, etc.). Ignores self-signed TLS certificates. Markdown auto-strips navigation, footers, and cookie banners. Raw format returns HTTP status, all headers, and first 60 lines of untouched body (full body saved to cache). Auto-saves the URL path (with its port/scheme) to the `directories` table only when the host matches a known machine/domain **and** the HTTP status indicates the path exists (2xx/3xx, 401/403/405) — invented/404/5xx paths are not stored. With `antibot=true`, it detects anti-bot challenges (Akamai, Cloudflare) and solves them in a real browser via CDP, falling back to a full browser render when cookie replay is rejected (cookie bound to TLS fingerprint). Registers the host (and its subdomain link) even when the path 404s, using `surface.record_url` and the final URL after redirects. Public reader proxies such as `r.jina.ai` (OSINT only, never with credentials) are **not** registered as targets: `_is_reader_proxy()` makes `_record_webfetch_result` skip host/path capture for them. |
| `browser` | Drive a real Chromium browser over CDP for JS-heavy sites, logins and multi-step flows (`action`, `url`, `ref`, `selector`, `text`, `value`, `key`, `js`, `depth`, `tab`, `index`, `path`, `scroll`). Open/goto, `snapshot` (refs e1, e2…), click/fill/select/press, `find`, `content`, `tabs`, `eval`, `preload` (API collector/stubs), `api_log`, `cookies` (export/set/delete/clear, including HttpOnly), `screenshot`. Persistent profile; requests recorded in the surface. Not in consultor mode. |
| `websearch` | Search the web via Exa MCP (primary) or DuckDuckGo Lite (fallback) and return results with title, URL, and snippet (`query`, optional `num_results`) |
| `list_repo` | List files and directories in a public GitHub repository using the GitHub REST API (`owner`, `repo`, optional `path`). Returns file names, sizes, and raw download URLs. No authentication needed. |

**DICMA tools** (4) — generate wordlists and rules, no `tool_context` needed:

| Tool | Description |
|---|---|
| `dicma_generate_users` | Generate username permutations from a person's full name (`full_name`, optional `output_name`) |
| `dicma_find_related` | Find semantically related words via LLM expansion (`words`, optional `n1`/`n2`/`n3`, `output_name`). Uses active LLM config from Elwand settings |
| `dicma_generate_passwords` | Generate password permutations from seed words (`words`, optional `mode`, `output_name`) |
| `dicma_generate_rules` | Generate hashcat rules from built-in patterns or a custom dictionary (`dictionary` optional, `mode`, `output_name`) |

**Attack tools** (3) — trigger attacks, require `tool_context`:

| Tool | Description |
|---|---|
| `hashcat_crack` | Crack a hash with hashcat (`hash_value` must be in inventory, `wordlist`) |
| `bruteforce_start` | Start a brute force attack (`protocol`, `target`, optional `port`) |
| `fuzz_start` | Start directory/vhost/DNS fuzzing (`method`, `target`, `wordlist`, optional `port`, `scheme`, `skip_codes`, `hide_size`, `workers`, `http_method`, `follow_redirects`, `impersonate`, `dns_only`). Uses `curl_cffi` Chrome impersonation by default (`impersonate=false` → `urllib`), does **not** follow 3xx unless `follow_redirects=true`, and can resolve DNS-only. Refuses while another `FuzzEngine` is active (one scan at a time). Performs wildcard detection before scanning — aborts if catch-all found. Runs asynchronously — directory hits are saved (with port/scheme) to the resolved machine **and**, for domain targets, also to the domain (registered if needed); vhost/DNS hits go to `subdomains`. Use `check_fuzz_results` to retrieve them. |

**Infrastructure tools** (6) — manage services and shell sessions:

| Tool | Description |
|---|---|
| `listener` | Start or stop a background service (action: "start" or "stop", service: "shells-listener" or "mdns-listener"). Requires `tool_context` |
| `delete_shell` | Delete a shell session by ID, or `"all"` |
| `shell_exec` | Send a command to a shell session and wait for output |
| `shell_wait` | Wait for more output from a running shell command |
| `shell_interrupt` | Interrupt a running shell command (sends Ctrl+C) |
| `connect` | Connect to a remote machine via SSH, SFTP, FTP, or WinRM using stored credentials (protocol arg) |

Read tracking: `read` records the file in the generic `_file_reads` registry and, when the path is inside `pocs/`, in `_poc_reads`; `write`/`edit` require a matching read for existing files (a changed mtime asks for a re-read) and mark the file after writing. A module-level dict is the fallback when `tool_context` is `None`.

**POC system overview:**

POCs (Proof of Concept) are Python scripts generated by the LLM agent to demonstrate security vulnerabilities or exploit techniques. They are stored in the session working directory under `workingdirectory/pocs/`.

**Directory and path resolution:**
- `src/elwand_paths.py` — `pocs_dir()` returns `Path` to `<session>/workingdirectory/pocs/`, created lazily with `os.makedirs(exist_ok=True)`.
- Unlike `lst_dir()` and `rules_dir()`, `pocs_dir()` does not seed initial files from the package — POCs are created on-demand by the agent.

**GUI integration:**
- `PocsView` (`src/gui/views/pocs.py`) — lists POC files with icon (`poc.png`), size, and delete button. Same poll-based pattern as `DictionarysView` and `RulesView`.
- `PocDialog` (`src/gui/views/file_detail.py`) — modal dialog (`tk.Toplevel`) opened via `open_file_search(..., file_type="poc")`. Features:
  - **Line numbers** — left panel synced with editor scroll via a single `Scrollbar`. `yscrollcommand` uses `yview_moveto(float)` for cross-platform compatibility.
  - **Editable code** — `Text` widget with undo/redo (max 100 levels), full content shown.
  - **Search bar** — regex toggle, Prev/Next with match counter, Go to line. Supports `Ctrl+F` shortcut.
  - **Draggable divider** — `tk.PanedWindow(orient=tk.VERTICAL)` with `stretch="always"` between code and output panels. Initial output height is 120px.
  - **Execute button** — runs `python3 <file>` in a background thread. Output streams stdout (white) and stderr (red) in real-time. Stop button sends `SIGTERM`.
  - **Auto-save** — saves on Execute if dirty, and on Close if dirty. Dirty indicator (`•`) in info bar.
  - **Keyboard shortcuts** — `Ctrl+F` (search), `Ctrl+S` (save), `F5` (execute), `Esc` (focus editor).
  - **Cross-platform** — `wait_visibility()` before `grab_set()`. Synced scroll uses `_on_editor_scroll` / `_on_scrollbar_move` separation to avoid recursion. `yview_moveto` used for line numbers because `yview(float)` without `moveto` fails on some Tk versions.

**Inventory integration:**
- Added as a category in `InventoryView` (`src/gui/views/inventory.py`): `{"name": "Pocs", "action": "pocs", "icon": "poc.png", "enabled": True}`
- Clicking "Pocs" navigates to `PocsView`, which lists files in the `pocs/` directory.

**Console commands:**
- `view poc` — shows the `PocsView` listing
- `view poc <filename>` — opens the POC in `PocDialog`
- `delete poc <filename|all>` — deletes POC files
- `delete all` — wipes all operational data (machines, domains, users/credentials/passwords/hashes/tickets, people, shells, navigations, POCs, cache, mDNS cache). Preserves dictionaries (`lst/`), rules (`rules/`), and reports (`reports/`), and leaves the LLM session (`session.json`) untouched.

**Context injection:**
- `check_status` tool provides a machine/domain overview and inventory counts.
- `check_inventory` tool provides full user, credential, password, hash, people, dictionary, and POC listings. Lists POC files alongside other inventory items.

**System prompt:**
- POC generation rules (Python 3.11+ recommended, standard library preferred, inputs as globals, no dedicated listener — the reverse-shell listener is off by default and must be started first) are part of the main `system` prompt in `src/llm/config.py`. The agent receives them automatically. POCs are not limited to Python any more; the prompt recommends Python without forbidding other languages.

**Path traversal protection:**
- `_resolve_poc_path(filename)` in `tools.py` validates that the resolved path is within the `pocs/` directory, rejecting `../` attacks.

### Reports System

Reports are markdown documents (`.md`) that record findings. They are stored in the session working directory under `workingdirectory/reports/` (created lazily; the seeded files are `progress.md`, an append-only log written by `progress_append`, and `findings.md`, the vulnerability record). They can be created/edited manually through the GUI, or generated by the agent with `write`/`edit` (read them with `read`).

**Directory and path resolution:**
- `src/elwand_paths.py` — `reports_dir()` returns `Path` to `<session>/workingdirectory/reports/`, created lazily.

**GUI integration:**
- `ReportsView` (`src/gui/views/reports.py`) — lists report files with icon (`report.png`), size, and delete button (same poll-based pattern as `PocsView`). Has a **Back** button (→ `inventory`) and a **New** button that opens `ReportDialog` to create a report manually.
- `ReportView` (`src/gui/views/report_detail.py`) — read-only detail view that renders the report's markdown via `MarkdownRenderer` (`src/gui/markdown.py`). Has **Edit** (opens `ReportDialog` in edit mode) and **Back** (→ `reports`) buttons. Re-reads and re-renders the file on `on_activate()`.
- `ReportDialog` (`src/gui/views/report_dialog.py`) — modal dialog (`tk.Toplevel`) with a filename entry (`.md` suffix forced) and a markdown `Text` editor. Handles both "new" (empty) and "edit" (preloaded) modes. Follows the `wait_visibility()` before `grab_set()` pattern.

**Inventory integration:**
- Added as a category in `InventoryView` (`src/gui/views/inventory.py`): `{"name": "Reports", "action": "reports", "icon": "report.png", "enabled": True}`.

**Console commands:**
- `view report` — shows the `ReportsView` listing
- `view report <filename>` — opens the report in `ReportView`
- `delete report <filename|all>` — deletes report files and clears their read marks
- `delete all` preserves the `reports/` directory (reports are user findings, not transient operational data), so the report read marks are kept too.

**Agent tools:**
- Reports are created/overwritten with `write(filePath="reports/<file>.md", content)` and edited with `edit`; existing files must be read first. Rules in the system prompt: only generate a report when requested by the user; markdown usage recommended.
Read tracking: `read` records the file in `_file_reads` and, when the path is inside `reports/`, in `_report_reads`; `write`/`edit` require a matching read for existing files (a changed mtime asks for a re-read) and mark the file after writing. Manual `ReportDialog` edits change the mtime, so the agent must re-read before writing/editing. Reports are listed in `check_inventory` and `check_status` alongside POCs.

**Findings (`reports/findings.md`):**
- Seeded by `sessions.create()` (`_seed_findings`) with only `# Findings` and never overwritten; `bootstrap()`/`set_active()` seed it in sessions created by older versions.
- It is the vulnerability record for the session (not a progress log, not a free-form report). The system prompt describes the rules; the agent writes it with `write`/`edit`, which enforce read-before-write.
- The agent must ask the user before creating or updating any entry. Entries are numbered `F1`, `F2`, ... in recording order; IDs are never renumbered or reused.
- Statuses: `Confirmed`, `Possible`, `False positive` (`Fixed` was intentionally dropped — remediation usually takes too long to be tracked here). `Confirmed` requires reproducible evidence from this session; anything untriggered goes to `Possible`; a failed retry is `False positive` or stays `Possible`.
- Entry format: `## F1 — <title>` with status, severity, target, date, evidence (secrets redacted), reproduction, impact and remediation; retests update the same entry with a dated note.
- Findings can only be written in agent mode: `write`/`edit` are not in `CONSULTOR_TOOLS`. A consultor can describe a lead in chat, but recording it requires switching to agent mode.
- `delete all` preserves `reports/`, so findings survive an operational-data wipe; `delete report <filename>` removes the file (and its read marks) if the user asks.

**Implementation details for POC generation** (`src/llm/tools.py`):

- `fetch_url()` uses `curl_cffi` (Chrome impersonation); the User-Agent is derived from curl_cffi's `DEFAULT_CHROME` (currently Chrome 152) so it matches the impersonated `sec-ch-ua`/Client Hints.
- On Cloudflare 403 challenges (`cf-mitigated: challenge` header), retries with `"opencode/Elwand"` User-Agent.
- TLS certificate verification is disabled (`verify=False`) to support self-signed certificates on internal targets. `urllib3.disable_warnings()` suppresses insecure request warnings (for the fallback DuckDuckGo search).
- HTML content is converted to markdown via `html2text` or to plain text via `html.parser` (stdlib).
- Response size is capped at 5MB; timeout defaults to 30 seconds.
- `web_search()` uses Exa MCP (`mcp.exa.ai`) as primary, with DuckDuckGo Lite as fallback on failure.
- Exa MCP is called via JSON-RPC 2.0 over HTTP (see `src/llm/mcp.py`), with Server-Sent Events (SSE) response parsing. No API key required — Exa's MCP endpoint has an unauthenticated free tier (same approach as opencode).
- Both handlers are synchronous (blocking HTTP calls) — they run inside the agent's daemon thread.
- `webfetch` saves the URL path to the `directories` table only when the host matches a known machine/domain and `_http_indicates_exists(status)` is true (2xx/3xx, 401/403/405). 404/410 and 4xx/5xx with no existence signal are ignored, so invented directories are not stored.

### Anti-Bot Browser Solver (`src/llm/browser_solver.py`)

`webfetch` supports an optional `antibot` parameter that bypasses JavaScript-based anti-bot challenges (Akamai, Cloudflare) by executing them in a real Chromium-family browser and harvesting the solved cookies.

**Architecture:**

- `detect_protection(status_code, headers, cookies)` — classifies the active challenge as `"akamai"`, `"cloudflare"`, `"perimeterx"`, `"datadome"`, or `None`. Detection is challenge-agnostic and only fires on *solvable* signals: Akamai by an unsolved `_abck` cookie (flag `~-1~`; the `AkamaiGHost` server header alone is a hard "Access Denied" IP/UA/geo block and is intentionally NOT detected); Cloudflare by an explicit challenge signal (`cf-mitigated: challenge` header, or `403`/`503` + `cloudflare` server without `cf_clearance`) — a `200` with `__cf_bm` is not flagged; PerimeterX by `_px*` cookies / `x-px-*` headers; DataDome by `x-datadome` header / `datadome*` cookies.
- `SOLVED_PREDICATES` — a registry mapping each challenge type to a predicate that recognises the solved state (Akamai: `_abck` flag `~0~`; Cloudflare: `cf_clearance` present). Providers without a predicate (perimeterx, datadome) are detected and rendered via `browser_fetch` for an accurate note, but `solve()` returns `None` immediately for them. Adding a new provider means adding a detection rule + a predicate.
- `solve(url, challenge_type)` — launches a browser (headless `--headless=new`, falling back to headed on failure), navigates, polls `Network.getAllCookies` via CDP until the solved predicate holds, then harvests and returns the cookies.
- `CookieBank` — per-host, thread-safe cache of solved cookies with a ~40 min TTL, so repeated fetches don't re-launch the browser.
- `browser_fetch(url)` — full-browser fetch fallback: renders the page (waits for `document.readyState === "complete"` and network idle) and returns the rendered HTML. Used when replaying solved cookies still fails (Akamai/Cloudflare configs that bind the cookie to the TLS fingerprint).

**Flow in `webfetch` (`_curl_resolve` in `src/llm/web.py`):**

1. Perform the `curl_cffi` request (Chrome impersonation).
2. If `antibot=true` and `detect_protection` reports a challenge: reuse `CookieBank` cookies or call `solve()`.
3. Retry with the solved cookies injected into the `curl_cffi` session.
4. If still challenged, fall back to `browser_fetch()` (full browser render).

**Cross-platform browser discovery** is in `src/tools/webrecorder/browser_finder.py` (GUI-free: Chrome, Chromium, Brave, Edge via `shutil.which` + known macOS/Windows paths, so it also works on Linux). `src/tools/webrecorder/browsers.py` re-exports `find_browsers` for backward compatibility.

**Safety:** a browser is launched only when `webfetch` is called with `antibot=true`. The solver runs in the agent's daemon thread and never touches tkinter; CDP runs on a dedicated port (9333) with a dedicated profile (`~/.local/share/elwand/antibot_profile/`), separate from the webrecorder's 9222/`chrome_profile`.

**Known limitations:**

- IP-reputation / geo blocks (Akamai "Access Denied" without a challenge, Cloudflare "Attention Required") are **not** solvable — they require a different IP/proxy.
- Interactive challenges (Cloudflare Turnstile checkbox, CAPTCHAs) may require human interaction.
- Client-side-rendered SPAs may return an empty `<body>` shell; their content lives in XHR calls to protected API endpoints, which must be fetched separately.

### Context Management & Compaction

Elwand automatically manages LLM context to prevent overflow during long agent or consultor sessions.

**Context limit resolution** (`_get_model_context_limit()` in `src/gui/app.py`) — priority order:
1. **Ollama providers:** a positive provider `context_limit` (the user's desired window) wins and is enforced by a context-pinned derived model (see `ollama.py`); otherwise the context the server will actually use, read via `src/llm/ollama.resolve_context()` (`/api/ps` running `context_length`, else `/api/show` Modelfile `num_ctx`), cached ~15 s and refreshed in a background thread; fallback `ollama.DEFAULT_CONTEXT` (4096).
2. Manual override: the active provider's `context_limit` field in `llm.json`.
3. `models_catalog.lookup_context_limit(model_name)` — the models.dev catalog (cached, auto-prefetched at startup).
4. Hardcoded `_MODEL_CONTEXT_LIMITS` table (exact match first, then substring), fallback `_DEFAULT_CONTEXT_LIMIT`.

**Automatic Compaction:**
- Triggers when the actual `prompt_tokens` (`_total_api_tokens`, reported by the API) reach `context_limit - 20,000` (configurable buffer via `DEFAULT_BUFFER` in `src/llm/compaction.py`). Falls back to a chars/4 estimate before the first API response.
- Calls the LLM to generate an incremental summary of old messages using a structured template
- Replaces summarized messages with a single compaction message (`_is_compaction: true`) that includes the summary text and recent verbatim messages
- Recent messages (~8K tokens worth, configurable via `DEFAULT_KEEP_TOKENS`) are preserved intact
- Subsequent compactions update the existing summary (anchored incremental summarization)
- Limits summary output to 4,096 tokens (`SUMMARY_OUTPUT_TOKENS`)
- Manual compaction available via `compact` command in Agent and Consultor modes (forces compaction regardless of overflow)
- **Progress log injection:** after the compaction summary, `compact_messages` appends a `system` message with `_is_progress: True` containing `workingdirectory/reports/progress.md` (the **last 500 lines**, with a `[showing last 500 of N progress lines]` header when truncated; no byte cap — 500 lines are fine in a 1M window). The previous `_is_progress` message is filtered out before summarizing and before keeping the tail, so the block is refreshed on every compaction instead of duplicated. Empty/missing progress → no block. `serialize_messages` preserves `_is_progress`, so a resumed session keeps the last snapshot until the next compaction.

**Compaction Summary Template** (sections preserved across all compactions):
```
## Goal
## Constraints & Preferences
## Targets Discovered
## Credentials & Access
## Progress (Done, In Progress, Blocked)
## Key Findings
## Previously Fetched URLs
## Search Queries Made
## Cache Files Available
## Next Steps
```

The summarizer receives the current cache file listing (with associated URLs where available) to ensure the model knows what resources are available after compaction.

**Tool Output Bounding (`_bound_tool_output`):**
- All tool results pass through `_bound_tool_output()` in `src/llm/tools.py` before entering context
- Checks two thresholds: byte limit and line limit
- Per-tool byte limits in `TOOL_BYTE_LIMITS`; per-tool line limits in `TOOL_LINE_LIMITS`
- If output exceeds limits, full content is saved to `<session>/workingdirectory/cache/` and a truncated preview is returned
- The truncation marker includes the exact `read(filePath="cache/<file>", offset=N)` call to expand
- Preview format: first half of lines (head) + truncation marker + last half of lines (tail)

**Current Tool Limits:**

| Tool | Byte Limit | Line Limit | Rationale |
|------|:---:|:---:|---|
| read | 60,000 | 2,000 | A page is capped at 50 KB; the headroom keeps the numbered page from being re-truncated by the generic limit |
| bash | 60,000 | 30,000 | The handler self-bounds to 50 KB (head + tail) and spills the full output to cache/; the limit only prevents a second truncation |
| port_inspector | 2,000 | default | Service probes return verbose protocol banners |
| websearch | 8,000 | default | ~20 results at ~300 bytes each; larger searches cache automatically |
| check_machine | 3,000 | default | Machine info with banners; full data via `check_machine` again |
| webfetch | 3,000 | 60 | Pages after HTML cleaning are compact; 30 head + 29 tail lines |
| Other tools | 50,000 | 2,000 | Default; most tool outputs fit comfortably |

**Tool Output Truncation in Compaction:**
- During compaction serialization, tool outputs are truncated to 2,000 chars (`TOOL_OUTPUT_MAX_CHARS`) to keep the summary prompt manageable
- This is compression for summarization only — the original tool results in current messages are preserved

**Cache System:**
- Directory: `<session>/workingdirectory/cache/` (created lazily)
- Files named `tool_{timestamp}_{tool_name}.txt`
- Cleaned on `reset` command or `delete cache`
- Tools: `glob` to list (`glob(pattern="cache/*")`), `read(filePath="cache/<file>", offset=1)` to read, or `grep(pattern="...", path="cache")` to search cached files. Use `delete cache` to remove.

**Webfetch HTML Cleaning:**
- Before HTML-to-markdown conversion, non-content elements are stripped via `_strip_html_non_content()` in `src/llm/web.py`
- Removed: `<nav>`, `<footer>`, `<aside>`, and elements with cookie-consent classes (`cookie`, `consent`, `gdpr`, `banner`, `popup`, `sidebar`)
- Preserved: `<header>` (may contain business/title info), `<main>`, `<article>`, `<section>`, and all text content
- If the server responds with a `Set-Cookie` header, the cookie is shown to the model at the top of the output in markdown mode (already visible in raw mode headers)
- The cleaned markdown focuses on page content without navigation noise, menus, or cookie banners
- If the full original page is needed, the uncached raw response is not available (design tradeoff for cleaner context)

**Websearch Exa Response Cleaning:**
- Exa MCP returns raw highlight text that includes verbose metadata and formatting artifacts
- `_parse_exa_results()` in `src/llm/web.py` extracts only title, URL, and compact snippets
- Strips `Published: N/A`, `Author: N/A`, `>` prefix, and `...` separators from highlights
- Snippet duplicates of the page title are removed from snippet text
- Snippets capped at 150 chars; `--` and `#` artifacts cleaned

**Context Repair:**
- When the API returns a 400 error about `tool_calls`/`tool_call_id` mismatch, `_repair_messages()` automatically cleans orphaned tool messages
- Walks backwards through messages to find the last structurally valid conversation boundary
- Logs the repair operation for debugging via `ctx_debug.log`

**Registration pattern** — decorator-based with a `_HANDLERS` dict:

```python
_HANDLERS = {}

def register(name):
    def decorator(fn):
        _HANDLERS[name] = fn
        return fn
    return decorator

def execute(name, args_dict, tool_context=None):
    handler = _HANDLERS.get(name)
    if not handler:
        return f"Unknown tool: {name}"
    try:
        return handler(args_dict, tool_context)
    except Exception as e:
        return f"Tool error: {e}"

@register("add_user")
def _add_user(args, ctx=None):
    from src.machines.credential_db import save_user
    save_user(..., origin="agent")
    return f"User '{args.get('username')}' added."
```

**Rules for adding new tools:**

1. Add the OpenAI function schema to the `TOOLS` list with `name`, `description`, and `parameters` (including `required` fields).
2. Write a handler using `@register("tool_name")` decorator. Signature: `def _handler(args, ctx=None):`.
3. Handlers must **always return a string** — this becomes the tool result sent back to the LLM.
4. Data tools use `origin="agent"` to mark agent-created records.
5. Network tools check `if not ctx: return "Cannot X: no tool context available."` — this guards against usage outside agent mode.
6. Network tools call existing App methods (`ctx._scan_interface(iface)`, `ctx._cmd_tcpscan([ip])`, etc.) — do not duplicate scan logic in tool handlers.
7. Tools that are inherently slow (full port scan, network scanning, fuzzing) should run asynchronously and store results in the database for later retrieval via query tools. Tools that complete quickly (<5s) may run synchronously and return results directly to the LLM (e.g., `ping`, `nslookup`, `port_inspector`, `scan_ip`). Mixed-mode tools (e.g., `port_scan`) return common-port results immediately and continue full scan in background.

### Agent Mode in `app.py`

The agent mode is a **console mode handler**, similar to `consultor`. The `App` class manages the full lifecycle:

**State variables** (initialized in `App.__init__`):

```python
self._agent_mode = False
self._consultor_mode = False
self._closing = False         # set in _on_close; guards worker-thread work during shutdown
self._llm_running = False     # guards against concurrent agent/consultor exchanges
self._agent_stop_event = None
self._prompt_queue = []       # prompts typed while a turn runs ({"text", "mode"})
self._llm_messages = []        # shared conversation history (agent + consultor)
self._llm_request_id = None    # opencode per-turn request id (msg_)
self._llm_session_id = None    # opencode session id (ses_, stable + persisted)
self._llm_project_id = None    # opencode project id (overrides the fixed default)
self._context_injected = False # one-shot: injected on first prompt only
self._total_api_tokens = 0     # last known prompt_tokens reported by the API
```

**Entry:**

There is no `agent`/`consultor` console command. Modes are entered through the **Tab mode cycle**: `Console.set_mode_cycle_callback(self._cycle_mode)` → `_cycle_mode()` → `_enter_agent_mode()` / `_enter_consultor_mode()` (the prompt turns blue/yellow).

**Lifecycle:**

```python
# Interactive handler — all console input routed here while in agent mode
def _agent_handler(self, text):
    if text.strip().lower() == "exit":
        self._on_close()             # closes the app (not just leaving mode)
        return
    if text.strip().lower() == "stop":
        self._agent_stop_event.set()
        return
    # reset / compact / queue / clear / menu / debug are handled here too
    self._agent_ask(text)

# Core request — runs in daemon thread, dispatches to main via _safe_after()
def _agent_ask(self, prompt):
    if self._llm_running:            # reject concurrent exchanges (also stops typos)
        self.console.warning("Still processing...")
        return
    self._llm_running = True
    self._agent_stop_event = threading.Event()
    self._inject_context()           # injects context on first call only
    self._llm_messages.append({"role": "user", "content": prompt})
    self._save_session()
    def _run():
        client = LLMClient(purpose="agent")   # uses "agent" system prompt
        def _on_tool(name, args, result):
            self._safe_after(lambda: ...)
        _emit, _flush = self._make_stream_emitter("#5ba3ec", self.console.agent, clean_fn=_clean)
        content = client.chat_with_tools(
            self._llm_messages, on_tool=_on_tool, tool_context=self,
            on_text=_emit, on_flush=_flush,
            on_warning=lambda msg: self._safe_after(...),
            stop_event=stop)
        _flush()
        if stop.is_set(): ...        # "Agent stopped."
        if content is None: ...      # "(no response)"
        self._llm_messages.append({"role": "assistant", "content": _clean(content)})
        self._llm_running = False    # reset in finally
    threading.Thread(target=_run, daemon=True).start()
```

### Context Injection (`_inject_context`, `_build_model_context`)

On the **first** agent or consultor call of a session, a lightweight state summary is injected at position 0 of `_llm_messages`:

```
Elwand state: Machines: #1 10.0.0.1, #2 10.0.0.2. Domains: acme.local.
Use check_status for details, check_inventory for inventory.
```

This gives the LLM a snapshot of available targets. After the first injection, `_context_injected` is set to `True` and `_inject_context()` returns immediately on all subsequent calls — zero overhead.

**`_build_model_context()`** now returns only machine IPs/IDs and domain names in a single line (~50-200 tokens). The heavy per-machine SQLite queries (ports, banners, web services) and inventory details (users, credentials, hashes, navigations, shells, dictionaries, rules, POCs) are no longer injected — the LLM uses tools (`check_status`, `check_inventory`, `check_machine`, `check_domain`) to query them on demand.

The `reset` command clears `_llm_messages`, resets `_context_injected = False` and `_total_api_tokens = 0`, rotates the opencode ids (`_llm_session_id`/`_llm_project_id`/`_llm_request_id`), clears the cache, and deletes the persisted session (`_clear_session()`), so the next prompt re-injects the current state snapshot.

**Comparison with previous design:**

| Aspect | Old design | New design |
|---|---|---|
| Injection timing | Every agent/consultor call | First call only |
| Context size | ~800-2000 tokens | ~50-200 tokens |
| MD5 hashing | Yes, on every call | Removed |
| Delta messages | Computed via `difflib`, appended | Removed |
| SQLite queries per injection | ~100+ (N+1 per machine/domain) | 1 (in-memory `store.get_all()` + `os.listdir`) |
| Duplicate delta filtering | List comprehension on every change | Not needed |

**`check_status`** (new tool) provides the detailed state overview that `_build_model_context()` used to include: machine IPs with hostname, device type, domain, and port counts; all domain names; inventory counts (users, credentials, passwords, hashes); navigations; shell sessions; dictionary/rule/POC file counts. Use `check_machine` or `check_domain` for per-target details.

This mechanism is **shared** between agent and consultor modes via the shared `self._llm_messages` list.

### Prompt Queue (`src/gui/app.py`)

Prompts typed while a turn is running are **queued** instead of rejected
(opencode behaviour). Queueing is serial: one turn runs at a time and the next
queued prompt starts when the current worker finishes.

* State: `App._prompt_queue`, a list of `{"text", "mode"}` on the main thread.
  No counter is shown in the prompt label.
* `_agent_ask` / `_consultor_ask` enqueue when `_llm_running` is already True
  (`_queue_prompt(text, mode)`) and print `Queued (N waiting).`; the input is
  never blocked while a turn streams (only compaction blocks it).
* Each `_run` `finally` sets `_llm_running = False` and schedules
  `_safe_after(self._drain_prompt_queue)`. `_drain_prompt_queue()` returns
  immediately while `_closing`/`_llm_running`, otherwise pops the first entry,
  prints `Running queued <mode> prompt (N waiting).` and calls the handler of the
  **mode captured at enqueue time** (`_agent_ask` / `_consultor_ask`), so a queued
  agent prompt still runs as agent after the user cycled to consultor.
* `Esc`/`stop` abort only the current turn (`_stop_llm`); the queue **survives**
  and drains when the worker unwinds. Requests typed while closing are dropped
  (`_queue_prompt` checks `_closing`).
* The queue is cleared by `reset`, by a session switch (`_switch_to_session`,
  before reloading the session) and by `_on_close`.
* Console command (intercepted in both mode handlers before the prompt reaches
  the model, via `_cmd_queue`): `queue` lists the pending prompts as
  ` 1. [agent] <preview>`; `queue clear` drops all; `queue drop <n>` drops one
  (1-based). Any other word after `queue` is treated as a normal prompt (so
  "queue the job for tomorrow" still reaches the model). `queue` is in both
  handlers' `commands` dicts and in their `menu` text.

### Agent vs Consultor Comparison

| Feature | **Agent** mode | **Consultor** mode |
|---|---|---|
| Entry | Tab mode cycle | Tab mode cycle |
| Purpose | `"agent"` | `"consultor"` |
| System prompt | Shared `system` prompt + `[MODE: AGENT]` message | Shared `system` prompt + `[MODE: CONSULTOR]` message (lists read-only tools) |
| Tool calling | **Yes** — `chat_with_tools()` (all 57 tool schemas) | **Yes** — `chat_with_tools(allowed_tools=CONSULTOR_TOOLS)` (read-only tools plus `progress_append`; the rest, including `bash`, `browser` and `write`/`edit`, are sent but denied) |
| Prompt color | Blue (`#5ba3ec`) | Yellow (`#e6b422`) |
| Context injection | Yes | Yes |
| Shared history | Yes (`self._llm_messages`) | Yes (`self._llm_messages`) |
| Context % display | Yes (`Agent (45%)>`) | Yes (`Consultor (45%)>`) |
| Spinner while processing | Yes | Yes |
| Commands | `exit`, `stop`, `reset`, `compact`, `queue`, `clear`, `menu`, `debug` | `exit`, `stop`, `reset`, `compact`, `queue`, `clear`, `menu`, `debug` |
| Tab mode cycle | Cycles without interrupting agent | Cycles without interrupting consultor |

### Console Tool Logging

Every model tool call (agent and consultor) is logged by `App._make_tool_logger()` as **one line**:

```
[*]   [tool] <tool> <args> → <display summary> (~N tokens)
```

- `_tool_display()` produces the summary: a few tools get a dedicated one (`webfetch`, `websearch`, `read`, `grep`, `glob`, `write`, `edit`, `bash`, `port_inspector`); `check_*`/`list_repo` use their first line; the default collapses the whole result with `" ".join(str(result).split())`, truncated to 117 chars. **Never emit multi-line tool summaries.**
- `~N tokens` is the existing estimate `len(result) // 4` (the result is already bounded by `_bound_tool_output`).
- **The line never wraps**: `Console._fit_tool_line()` measures it with the console font (`tkfont.measure`) against `output_area.winfo_width()` and shortens the args first (keeping the display) or the display when both are long, appending `…`; the tool name and the `(~N tokens)` suffix are always kept. Fitting happens in `_insert_tool_line`, which rebuilds the line from `details`, so a restored session re-fits to the current window width/zoom. The full args and output are never lost — they live in `details` and appear when the name is clicked.
- `Console.tool(name, args, result, display, tokens)` writes the line at column 0 (no leading indent) and tags only the **tool name** (not the `*`). The name underlines on hover and is clickable on the disabled `Text`; clicking toggles **inline details immediately below the line, in the same console** (no separate window): `Parameters:` with the full JSON args and `Output:` with the result (capped at 50k chars, `... (truncated)` marker). Clicking the name again removes the details.
- Details are inserted dynamically at the line end; the position is recomputed from the tool-name tag each time, so expanding an earlier line does not shift later tool lines' anchors.
- The line is stored in `Console._segments` as `(line, {"__tool__": details})` (`details = {name, args, result, display, tokens, expanded}` — JSON-serializable). `restore_segments()` re-inserts it with `_insert_tool_line(..., record=False)`, and re-expands it when `expanded` is true, so the click state survives restarts and `session.json` persistence.
- Tool lines persisted before this format (plain string colors) have no `__tool__` metadata and are not clickable; on restore, legacy `[*]   [tool] …` segments are collapsed to the same one-line form. Only new calls carry details.

**Rules for agent development:**

- All tool handlers must be in `src/llm/tools.py`. Do not scatter tool logic across the codebase.
- Tool definitions and handlers are statically registered at import time via the `@register` decorator — no dynamic registration needed.
- `tool_context` is always the `App` instance. Tool handlers should only call methods that are safe to invoke from a background thread (scanner start methods, CRUD operations on databases).
- New tools that perform network operations MUST trigger async processes and return immediately — never block the daemon thread.
- Web tools (`webfetch`, `websearch`) are exceptions: they run synchronously inside the daemon thread because the LLM needs the fetched content to reason about it. HTTP requests complete quickly (timeout ≤ 30s).
- Tool results are strings returned to the LLM. Keep them concise and factual.
- The `_llm_messages` list accumulates the full conversation including tool call/result messages. It is **shared** between agent and consultor modes and **persists** across restarts (via `session.json`); it is only cleared by the `reset` command.
- When the LLM outputs invalid XML tool call syntax (e.g. `<invoke>`, `<function_calls>`) instead of proper function calling, the system detects it via regex (`<[^>]*DSML`), warns the model, and retries. A consecutive error counter (`consecutive_xml_errors`, local to `chat_with_tools()`, max 5 followed by abort) prevents infinite loops.
- Pressing Tab cycles through Normal → Consultor → Agent without interrupting the currently running agent thread, **when the input is empty OR is a multi-word prompt whose first word is not a command**. If the first word matches a command (or its prefix), Tab performs command/argument autocomplete. A braille spinner (⠋⠙⠹...) appears next to the prompt while the LLM is processing, visible in all modes.
- The prompt shows context usage percentage for both agent and consultor (e.g. `Agent (45%)>`, `Consultor (45%)>`), updated via `_update_mode_prompt()`. The percentage uses the actual `prompt_tokens` (`_total_api_tokens`) with a chars/4 estimate fallback.
- All GUI updates from agent/consultor daemon threads must use `app._safe_after(callback, *args)` instead of bare `self.after(0, ...)`. This wrapper catches `RuntimeError` if the widget has been destroyed between scheduling and execution.
- `_on_close()` sets `_closing = True`, then `_agent_stop_event`, and calls `console.stop_thinking()` before `destroy()` to prevent agent/consultor threads from accessing dead widgets. `_save_session()` and `chat_with_tools()`'s `after()` call both check `_closing` and skip work during shutdown. The `exit` command handlers in both modes call `_on_close()` to ensure proper cleanup.

---

## Guidelines for AI Agents

When modifying this project:

* Understand the existing architecture before making changes.
* Prefer incremental modifications over large rewrites.
* Respect the separation between console functionality and GUI functionality.
* Preserve the relationship between persisted data and views.
* Keep debugging additions isolated and purposeful.
* Minimize dependencies.
* Maintain pipx compatibility.
* Ensure bundled assets continue to work after packaging.
* Write code suitable for real-world penetration testing workflows.
* Favor reliability, traceability, and portability.
* **Always test installed code via `pipx install --force .`** — running from the project root with `python main.py` does not exercise the same code paths (package data, paths, permissions).

If uncertain about a design decision, choose the approach that is simpler, more maintainable, and introduces the least amount of unnecessary complexity.
