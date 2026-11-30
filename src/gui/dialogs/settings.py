import tkinter as tk
from tkinter import ttk
from src.gui import fonts, windowing
from src import llm
from src import settings as _app_settings

BG = "#111111"
BG_WIDGET = "#000000"
FG = "#ffffff"
FG_DIM = "#888888"
SEL_BG = "#333333"
SUCCESS = "#00cc66"
ERR = "#f44747"
INFO = "#5ba3ec"


class SettingsDialog(tk.Toplevel):
    def __init__(self, parent):
        super().__init__(parent)
        self.title("Elwand — Settings")
        sh = self.winfo_screenheight()
        h = max(680, min(int(sh * 0.85), sh - 40))
        w = max(850, int(self.winfo_screenwidth() * 0.75))
        x = (self.winfo_screenwidth() - w) // 2
        y = max(0, (sh - h) // 2 - 20)
        self.geometry(f"{w}x{h}+{x}+{y}")
        windowing.min_size(self, 800, 660)
        self.configure(bg=BG)
        self.transient(parent)
        self.wait_visibility()
        self.grab_set()

        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)

        self._nb = ttk.Notebook(self)
        self._nb.grid(row=0, column=0, sticky="nsew", padx=10, pady=(10, 10))

        self._tab_models = tk.Frame(self._nb, bg=BG)
        self._nb.add(self._tab_models, text="  Models  ")
        self._build_models_tab(self._tab_models)

        self._tab_prompts = tk.Frame(self._nb, bg=BG)
        self._nb.add(self._tab_prompts, text="  Prompts  ")
        self._build_prompts_tab(self._tab_prompts)

        self._tab_safety = tk.Frame(self._nb, bg=BG)
        self._nb.add(self._tab_safety, text="  Safety  ")
        self._build_safety_tab(self._tab_safety)

        self._tab_console = tk.Frame(self._nb, bg=BG)
        self._nb.add(self._tab_console, text="  Console  ")
        self._build_console_tab(self._tab_console)

        self._nb.select(0)

        self.protocol("WM_DELETE_WINDOW", self.destroy)

    # ─── Prompts Tab ─────────────────────────────────────────

    def _build_prompts_tab(self, parent):
        parent.columnconfigure(0, weight=1)
        parent.rowconfigure(0, weight=0)
        parent.rowconfigure(1, weight=1)
        parent.rowconfigure(2, weight=0)
        parent.rowconfigure(3, weight=0)
        parent.rowconfigure(4, weight=0)

        tk.Label(
            parent, text="System prompt",
            font=fonts.view_font_bold(11), fg=FG, bg=BG,
        ).grid(row=0, column=0, sticky="w", padx=15, pady=(10, 5))

        system_frame = tk.Frame(parent, bg=BG_WIDGET)
        system_frame.grid(row=1, column=0, sticky="nsew", padx=15, pady=(0, 6))
        system_frame.columnconfigure(0, weight=1)
        system_frame.rowconfigure(0, weight=1)

        self._system_text = tk.Text(
            system_frame, bg=BG_WIDGET, fg=FG, insertbackground=FG,
            font=fonts.view_font(10), borderwidth=0, highlightthickness=0,
            wrap=tk.WORD, pady=8, padx=12,
        )
        self._system_text.grid(row=0, column=0, sticky="nsew")
        system_scroll = tk.Scrollbar(system_frame, orient=tk.VERTICAL,
                                     command=self._system_text.yview)
        system_scroll.configure(bg="#333333", troughcolor="#1a1a1a",
                                activebackground="#555555", width=10,
                                borderwidth=0, highlightthickness=0,
                                elementborderwidth=0)
        system_scroll.grid(row=0, column=1, sticky="ns")
        self._system_text.configure(yscrollcommand=system_scroll.set)

        header = tk.Frame(parent, bg=BG)
        header.grid(row=2, column=0, sticky="ew", padx=15, pady=(4, 4))
        header.columnconfigure(0, weight=1)
        tk.Label(
            header, text="Recurrent prompt",
            font=fonts.view_font_bold(11), fg=FG, bg=BG,
        ).grid(row=0, column=0, sticky="w")

        self._recurrent_var = tk.BooleanVar(value=True)
        self._recurrent_toggle = tk.Label(
            header, text="", bg=BG, font=fonts.view_font_bold(11),
            cursor="", padx=8, pady=2,
        )
        self._recurrent_toggle.grid(row=0, column=1, sticky="e")
        self._recurrent_toggle.bind("<Button-1>", lambda e: self._toggle_recurrent())

        recurrent_frame = tk.Frame(parent, bg=BG_WIDGET)
        recurrent_frame.grid(row=3, column=0, sticky="ew", padx=15, pady=(0, 6))
        recurrent_frame.columnconfigure(0, weight=1)

        self._recurrent_text = tk.Text(
            recurrent_frame, bg=BG_WIDGET, fg=FG, insertbackground=FG,
            font=fonts.view_font(10), borderwidth=0, highlightthickness=0,
            wrap=tk.WORD, height=5, pady=8, padx=12,
        )
        self._recurrent_text.grid(row=0, column=0, sticky="ew")
        recurrent_scroll = tk.Scrollbar(recurrent_frame, orient=tk.VERTICAL,
                                        command=self._recurrent_text.yview)
        recurrent_scroll.configure(bg="#333333", troughcolor="#1a1a1a",
                                   activebackground="#555555", width=10,
                                   borderwidth=0, highlightthickness=0,
                                   elementborderwidth=0)
        recurrent_scroll.grid(row=0, column=1, sticky="ns")
        self._recurrent_text.configure(yscrollcommand=recurrent_scroll.set)

        btn_frame = tk.Frame(parent, bg=BG)
        btn_frame.grid(row=4, column=0, sticky="ew", padx=15, pady=(5, 10))

        save_btn = tk.Label(
            btn_frame, text="  Save  ", bg="#222222", fg=SUCCESS,
            font=fonts.view_font(10), relief=tk.FLAT, bd=0,
            padx=15, pady=6,
        )
        save_btn.pack()
        save_btn.bind("<Button-1>", lambda e: self._prompts_save())
        save_btn.bind("<Enter>", lambda e: save_btn.config(bg="#333333"))
        save_btn.bind("<Leave>", lambda e: save_btn.config(bg="#222222"))

        self._refresh_prompts()

    def _refresh_prompts(self):
        prompts = self._config.get("prompts", {})
        self._system_text.delete("1.0", tk.END)
        self._system_text.insert("1.0", prompts.get("system", ""))

        data = _app_settings.get("recurrent_prompt")
        if not isinstance(data, dict):
            enabled = True
            text = _app_settings.DEFAULT_RECURRENT_PROMPT
        else:
            enabled = bool(data.get("enabled", True))
            text = data.get("text", _app_settings.DEFAULT_RECURRENT_PROMPT)
        self._recurrent_var.set(enabled)
        self._recurrent_text.delete("1.0", tk.END)
        self._recurrent_text.insert("1.0", text or "")
        self._refresh_recurrent_toggle()

    def _refresh_recurrent_toggle(self):
        on = self._recurrent_var.get()
        self._recurrent_toggle.config(
            text="  ON  " if on else " OFF ",
            fg=SUCCESS if on else FG_DIM,
        )

    def _toggle_recurrent(self):
        current = self._recurrent_var.get()
        self._recurrent_var.set(not current)
        data = _app_settings.get("recurrent_prompt")
        if not isinstance(data, dict):
            data = {"text": _app_settings.DEFAULT_RECURRENT_PROMPT}
        data["enabled"] = not current
        _app_settings.set("recurrent_prompt", data)
        _app_settings.save()
        self._refresh_recurrent_toggle()

    def _prompts_save(self):
        prompts = self._config.setdefault("prompts", {})
        prompts["system"] = self._system_text.get("1.0", "end-1c").strip()
        llm.config.save(self._config)
        _app_settings.set("recurrent_prompt", {
            "enabled": bool(self._recurrent_var.get()),
            "text": self._recurrent_text.get("1.0", "end-1c").rstrip(),
        })
        _app_settings.save()
        self._refresh_prompts()

    # ─── Safety Tab ──────────────────────────────────────────

    def _build_safety_tab(self, parent):
        parent.columnconfigure(0, weight=1)
        parent.rowconfigure(0, weight=0)
        parent.rowconfigure(1, weight=1)

        tk.Label(
            parent, text="Agent Safety",
            font=fonts.view_font_bold(11), fg=FG, bg=BG,
        ).grid(row=0, column=0, sticky="w", padx=15, pady=(10, 5))

        content = tk.Frame(parent, bg=BG_WIDGET)
        content.grid(row=1, column=0, sticky="nsew", padx=15, pady=(0, 5))
        content.columnconfigure(1, weight=1)

        tk.Label(
            content, text="  Agent has default access to shells",
            font=fonts.view_font(11), fg=FG, bg=BG_WIDGET,
        ).grid(row=0, column=0, sticky="w", padx=15, pady=(12, 6))

        self._shell_access_var = tk.BooleanVar(
            value=_app_settings.get("agent_default_shell_access", False))
        self._shell_access_toggle = tk.Label(
            content, text="", bg=BG_WIDGET,
            font=fonts.view_font_bold(11),
            cursor="", padx=8, pady=4,
        )
        self._shell_access_toggle.grid(row=0, column=1, sticky="e", padx=15, pady=(12, 6))
        self._shell_access_toggle.bind("<Button-1>", lambda e: self._toggle_shell_access())
        self._refresh_shell_access_toggle()

        tk.Label(
            content, text="  Agent can write/execute outside the working directory",
            font=fonts.view_font(11), fg=FG, bg=BG_WIDGET,
        ).grid(row=1, column=0, sticky="w", padx=15, pady=(6, 12))

        self._outside_var = tk.BooleanVar(
            value=_app_settings.get("agent_write_exec_outside", False))
        self._outside_toggle = tk.Label(
            content, text="", bg=BG_WIDGET,
            font=fonts.view_font_bold(11),
            cursor="", padx=8, pady=4,
        )
        self._outside_toggle.grid(row=1, column=1, sticky="e", padx=15, pady=(6, 12))
        self._outside_toggle.bind("<Button-1>", lambda e: self._toggle_outside_access())
        self._refresh_outside_toggle()

        tk.Label(
            content,
            text="  Record HTTP traffic from bash (curl/wget/python)",
            font=fonts.view_font(11), fg=FG, bg=BG_WIDGET,
        ).grid(row=2, column=0, sticky="w", padx=15, pady=(6, 12))

        self._bash_http_var = tk.BooleanVar(
            value=_app_settings.get("record_bash_http", True))
        self._bash_http_toggle = tk.Label(
            content, text="", bg=BG_WIDGET,
            font=fonts.view_font_bold(11),
            cursor="", padx=8, pady=4,
        )
        self._bash_http_toggle.grid(row=2, column=1, sticky="e", padx=15, pady=(6, 12))
        self._bash_http_toggle.bind("<Button-1>", lambda e: self._toggle_bash_http())
        self._refresh_bash_http_toggle()

        tk.Label(
            content,
            text="  Browser runs headless (restart the browser to apply)",
            font=fonts.view_font(11), fg=FG, bg=BG_WIDGET,
        ).grid(row=3, column=0, sticky="w", padx=15, pady=(6, 12))

        self._headless_var = tk.BooleanVar(
            value=_app_settings.get("browser_headless", False))
        self._headless_toggle = tk.Label(
            content, text="", bg=BG_WIDGET,
            font=fonts.view_font_bold(11),
            cursor="", padx=8, pady=4,
        )
        self._headless_toggle.grid(row=3, column=1, sticky="e", padx=15, pady=(6, 12))
        self._headless_toggle.bind("<Button-1>", lambda e: self._toggle_headless())
        self._refresh_headless_toggle()

    def _refresh_shell_access_toggle(self):
        on = self._shell_access_var.get()
        self._shell_access_toggle.config(
            text="  ON  " if on else " OFF ",
            fg="#cc3333" if on else "#00cc66",
        )

    def _toggle_shell_access(self):
        current = self._shell_access_var.get()
        self._shell_access_var.set(not current)
        _app_settings.set("agent_default_shell_access", not current)
        _app_settings.save()
        self._refresh_shell_access_toggle()

    def _refresh_outside_toggle(self):
        on = self._outside_var.get()
        self._outside_toggle.config(
            text="  ON  " if on else " OFF ",
            fg="#cc3333" if on else "#00cc66",
        )

    def _toggle_outside_access(self):
        current = self._outside_var.get()
        self._outside_var.set(not current)
        _app_settings.set("agent_write_exec_outside", not current)
        _app_settings.save()
        self._refresh_outside_toggle()

    def _refresh_bash_http_toggle(self):
        on = self._bash_http_var.get()
        self._bash_http_toggle.config(
            text="  ON  " if on else " OFF ",
            fg="#00cc66" if on else "#888888",
        )

    def _toggle_bash_http(self):
        current = self._bash_http_var.get()
        self._bash_http_var.set(not current)
        _app_settings.set("record_bash_http", not current)
        _app_settings.save()
        self._refresh_bash_http_toggle()

    def _refresh_headless_toggle(self):
        on = self._headless_var.get()
        self._headless_toggle.config(
            text="  ON  " if on else " OFF ",
            fg="#00cc66" if on else "#888888",
        )

    def _toggle_headless(self):
        current = self._headless_var.get()
        self._headless_var.set(not current)
        _app_settings.set("browser_headless", not current)
        _app_settings.save()
        self._refresh_headless_toggle()

    def _build_console_tab(self, parent):
        parent.columnconfigure(0, weight=1)
        parent.rowconfigure(0, weight=0)
        parent.rowconfigure(1, weight=1)

        tk.Label(
            parent, text="Console",
            font=fonts.view_font_bold(11), fg=FG, bg=BG,
        ).grid(row=0, column=0, sticky="w", padx=15, pady=(10, 5))

        content = tk.Frame(parent, bg=BG_WIDGET)
        content.grid(row=1, column=0, sticky="nsew", padx=15, pady=(0, 5))
        content.columnconfigure(1, weight=1)

        tk.Label(
            content, text="  Markdown interpretation",
            font=fonts.view_font(11), fg=FG, bg=BG_WIDGET,
        ).grid(row=0, column=0, sticky="w", padx=15, pady=(12, 12))

        self._md_var = tk.BooleanVar(
            value=_app_settings.get("console_markdown", True))
        self._md_toggle = tk.Label(
            content, text="", bg=BG_WIDGET,
            font=fonts.view_font_bold(11),
            cursor="", padx=8, pady=4,
        )
        self._md_toggle.grid(row=0, column=1, sticky="e", padx=15, pady=(12, 12))
        self._md_toggle.bind("<Button-1>", lambda e: self._toggle_markdown())
        self._refresh_md_toggle()

    def _refresh_md_toggle(self):
        on = self._md_var.get()
        self._md_toggle.config(
            text="  ON  " if on else " OFF ",
            fg="#00cc66" if on else "#888888",
        )

    def _toggle_markdown(self):
        current = self._md_var.get()
        self._md_var.set(not current)
        _app_settings.set("console_markdown", not current)
        _app_settings.save()
        self._refresh_md_toggle()
        console = getattr(getattr(self, "master", None), "console", None)
        if console is not None:
            try:
                console.restore_segments(console.get_segments())
            except Exception:
                pass

    # ─── Models Tab ──────────────────────────────────────────

    def _build_models_tab(self, parent):
        parent.columnconfigure(0, weight=1)
        parent.rowconfigure(0, weight=0)
        parent.rowconfigure(1, weight=1)
        parent.rowconfigure(2, weight=0)

        self._config = llm.config.load()

        tk.Label(
            parent, text="Models Configuration",
            font=fonts.view_font_bold(11), fg=FG, bg=BG,
        ).grid(row=0, column=0, sticky="w", padx=15, pady=(10, 5))

        list_frame = tk.Frame(parent, bg=BG_WIDGET)
        list_frame.grid(row=1, column=0, sticky="nsew", padx=15, pady=(0, 5))
        list_frame.columnconfigure(0, weight=1)
        list_frame.rowconfigure(0, weight=1)

        self._prov_text = tk.Text(
            list_frame, bg=BG_WIDGET, fg=FG, insertbackground=FG,
            font=fonts.view_font(11), borderwidth=0, highlightthickness=0,
            state=tk.DISABLED, cursor="", wrap=tk.WORD, pady=8, padx=12,
        )
        self._prov_text.grid(row=0, column=0, sticky="nsew")

        scrollbar = tk.Scrollbar(list_frame, orient=tk.VERTICAL,
                                 command=self._prov_text.yview)
        scrollbar.configure(bg="#333333", troughcolor="#1a1a1a",
                            activebackground="#555555",
                            width=10, borderwidth=0, highlightthickness=0,
                            elementborderwidth=0)
        scrollbar.grid(row=0, column=1, sticky="ns")
        self._prov_text.configure(yscrollcommand=scrollbar.set)

        self._prov_text.tag_configure("active", foreground=SUCCESS)
        self._prov_text.tag_configure("bright", foreground=FG)
        self._prov_text.tag_configure("muted", foreground=FG_DIM)
        self._prov_text.tag_configure("info", foreground=INFO)
        self._prov_text.tag_configure("error", foreground=ERR)

        btn_frame = tk.Frame(parent, bg=BG)
        btn_frame.grid(row=2, column=0, sticky="ew", padx=15, pady=(5, 10))

        close_btn = tk.Label(
            btn_frame, text="  Close  ", bg="#222222", fg=FG,
            font=fonts.view_font(10), relief=tk.FLAT, bd=0,
            padx=15, pady=6,
        )
        close_btn.pack(side=tk.RIGHT, padx=(5, 0))
        close_btn.bind("<Button-1>", lambda e: self.destroy())
        close_btn.bind("<Enter>", lambda e: close_btn.config(bg="#333333"))
        close_btn.bind("<Leave>", lambda e: close_btn.config(bg="#222222"))

        add_btn = tk.Label(
            btn_frame, text="  Add provider  ", bg="#222222", fg=FG,
            font=fonts.view_font(10), relief=tk.FLAT, bd=0,
            padx=15, pady=6,
        )
        add_btn.pack(side=tk.RIGHT, padx=(5, 0))
        add_btn.bind("<Button-1>", lambda e: self._open_provider_dialog(is_new=True))
        add_btn.bind("<Enter>", lambda e: add_btn.config(bg="#333333"))
        add_btn.bind("<Leave>", lambda e: add_btn.config(bg="#222222"))

        edit_btn = tk.Label(
            btn_frame, text="  Edit / Set active  ", bg="#222222", fg=FG,
            font=fonts.view_font(10), relief=tk.FLAT, bd=0,
            padx=15, pady=6,
        )
        edit_btn.pack(side=tk.RIGHT, padx=(5, 0))
        edit_btn.bind("<Button-1>", lambda e: self._open_provider_dialog())
        edit_btn.bind("<Enter>", lambda e: edit_btn.config(bg="#333333"))
        edit_btn.bind("<Leave>", lambda e: edit_btn.config(bg="#222222"))

        save_btn = tk.Label(
            btn_frame, text="  Save  ", bg="#222222", fg=FG,
            font=fonts.view_font(10), relief=tk.FLAT, bd=0,
            padx=15, pady=6,
        )
        save_btn.pack(side=tk.RIGHT, padx=(5, 0))

        def _main_save():
            llm.config.save(self._config)
            self._refresh_providers()

        save_btn.bind("<Button-1>", lambda e: _main_save())
        save_btn.bind("<Enter>", lambda e: save_btn.config(bg="#333333"))
        save_btn.bind("<Leave>", lambda e: save_btn.config(bg="#222222"))

        self._prov_entries = []
        self._refresh_providers()

    def _refresh_providers(self):
        self._prov_text.configure(state=tk.NORMAL)
        self._prov_text.delete("1.0", tk.END)
        self._prov_entries = []

        providers = self._config.get("providers", {})
        active = self._config.get("active_provider", "")
        active_models = self._config.get("active_models", {})

        if not providers:
            self._prov_text.insert(tk.END, "\n  No providers configured.\n", "muted")
            self._prov_text.configure(state=tk.DISABLED)
            self._prov_view = providers
            return

        self._prov_view = providers

        for pid, p in providers.items():
            is_active = pid == active
            marker = "\u25cf" if is_active else "\u25cb"
            tag_marker = f"p_{pid}_marker"
            tag_name = f"p_{pid}_name"

            self._prov_text.tag_configure(tag_marker, foreground=SUCCESS if is_active else FG_DIM,
                                          underline=False)
            self._prov_text.tag_configure(tag_name, foreground=FG, underline=False)

            self._prov_text.insert(tk.END, f"  {marker}  ", (tag_marker,))
            self._prov_text.insert(tk.END, f"{pid}", (tag_name,))
            if is_active:
                self._prov_text.insert(tk.END, "  \u2190 active", "active")
            self._prov_text.insert(tk.END, "\n")

            url = p.get("base_url", "") or "(no URL set)"
            self._prov_text.insert(tk.END, f"      {url}\n", "muted")

            models = p.get("models", [])
            am = active_models.get(pid, "")
            active_model = am or (models[0] if models else "")
            if active_model:
                self._prov_text.insert(tk.END, f"      Model: {active_model}\n", "info")
            else:
                self._prov_text.insert(tk.END, "      Model: (none)\n", "muted")

            self._prov_text.insert(tk.END, "\n")
            self._prov_entries.append(pid)

            self._prov_text.tag_bind(tag_name, "<Enter>",
                                     lambda e, t=tag_name: self._prov_text.tag_configure(t, underline=True))
            self._prov_text.tag_bind(tag_name, "<Leave>",
                                     lambda e, t=tag_name: self._prov_text.tag_configure(t, underline=False))
            self._prov_text.tag_bind(tag_name, "<Button-1>",
                                     lambda e, p=pid: self._open_provider_dialog(preselected=p))

            self._prov_text.tag_bind(tag_marker, "<Enter>",
                                     lambda e, t=tag_marker: self._prov_text.tag_configure(t, underline=True))
            self._prov_text.tag_bind(tag_marker, "<Leave>",
                                     lambda e, t=tag_marker: self._prov_text.tag_configure(t, underline=False))
            self._prov_text.tag_bind(tag_marker, "<Button-1>",
                                     lambda e, p=pid: self._set_active(p))

        self._prov_text.configure(state=tk.DISABLED)

    def _set_active(self, pid):
        if pid not in self._config.get("providers", {}):
            return
        self._config["active_provider"] = pid
        llm.config.save(self._config)
        self._refresh_providers()

    # ─── Provider Edit Dialog ────────────────────────────────

    def _open_provider_dialog(self, is_new=False, preselected=None):
        open_provider_dialog(self, self._config, self._refresh_providers,
                             is_new=is_new, preselected=preselected)


def open_provider_dialog(parent, config, refresh_cb=None, is_new=False, preselected=None):
    dialog = tk.Toplevel(parent)
    dialog.title("New Provider" if is_new else "Edit Provider")
    dialog.configure(bg=BG)
    dialog.transient(parent)

    dialog.columnconfigure(0, weight=0)
    dialog.columnconfigure(1, weight=1)

    providers = config.get("providers", {})
    active = config.get("active_provider", "")
    active_models = config.get("active_models", {})

    row = 0

    if not is_new:
        tk.Label(
            dialog, text="Provider:", font=fonts.view_font(11),
            fg=FG_DIM, bg=BG,
        ).grid(row=row, column=0, sticky="w", padx=15, pady=(10, 3))
        pids = list(providers.keys())
        sel = preselected or active
        if not pids:
            pid_var = tk.StringVar(value="")
        else:
            init = sel if sel in pids else pids[0]
            pid_var = tk.StringVar(value=init)
        option = tk.OptionMenu(dialog, pid_var, pid_var.get(),
                                *([p for p in pids if p != pid_var.get()] if pids else []))
        option.config(bg=BG_WIDGET, fg=FG, font=fonts.view_font(11),
                       borderwidth=0, highlightthickness=1,
                       highlightcolor="#333333", highlightbackground="#333333",
                       activebackground=SEL_BG, activeforeground=FG)
        option["menu"].config(bg=BG_WIDGET, fg=FG, font=fonts.view_font(11))
        option.grid(row=row, column=1, sticky="ew", padx=15, pady=(10, 3))
        row += 1
    else:
        pid_var = None

    tk.Label(
        dialog, text="Name:", font=fonts.view_font(11),
        fg=FG_DIM, bg=BG,
    ).grid(row=row, column=0, sticky="w", padx=15, pady=(5, 3))
    name_var = tk.StringVar()
    tk.Entry(
        dialog, textvariable=name_var, bg=BG_WIDGET, fg=FG,
        insertbackground=FG, font=fonts.view_font(11),
        borderwidth=1, relief=tk.FLAT,
        highlightthickness=1, highlightcolor="#333333",
        highlightbackground="#333333",
    ).grid(row=row, column=1, sticky="ew", padx=15, pady=(5, 3))
    row += 1

    tk.Label(
        dialog, text="Base URL:", font=fonts.view_font(11),
        fg=FG_DIM, bg=BG,
    ).grid(row=row, column=0, sticky="w", padx=15, pady=(5, 3))
    url_var = tk.StringVar()
    url_entry = tk.Entry(
        dialog, textvariable=url_var, bg=BG_WIDGET, fg=FG,
        insertbackground=FG, font=fonts.view_font(11),
        borderwidth=1, relief=tk.FLAT,
        highlightthickness=1, highlightcolor="#333333",
        highlightbackground="#333333",
    )
    url_entry.grid(row=row, column=1, sticky="ew", padx=15, pady=(5, 3))
    row += 1

    tk.Label(
        dialog, text="API Key:", font=fonts.view_font(11),
        fg=FG_DIM, bg=BG,
    ).grid(row=row, column=0, sticky="w", padx=15, pady=(5, 3))
    key_var = tk.StringVar()
    key_entry = tk.Entry(
        dialog, textvariable=key_var, show="*",
        bg=BG_WIDGET, fg=FG, insertbackground=FG,
        font=fonts.view_font(11), borderwidth=1, relief=tk.FLAT,
        highlightthickness=1, highlightcolor="#333333",
        highlightbackground="#333333",
    )
    key_entry.grid(row=row, column=1, sticky="ew", padx=15, pady=(5, 3))
    row += 1

    tk.Label(
        dialog, text="Models:", font=fonts.view_font(11),
        fg=FG_DIM, bg=BG,
    ).grid(row=row, column=0, sticky="w", padx=15, pady=(5, 3))

    model_var = tk.StringVar()
    model_combo = ttk.Combobox(
        dialog, textvariable=model_var,
        font=fonts.view_font(11),
    )
    model_combo.grid(row=row, column=1, sticky="ew", padx=15, pady=(5, 3))

    detect_btn = tk.Label(
        dialog, text=" Detect ", bg="#222222", fg=FG,
        font=fonts.view_font(9), relief=tk.FLAT, bd=0,
        padx=8, pady=3,
    )
    detect_btn.grid(row=row, column=2, padx=(5, 15), pady=(5, 3))
    detect_btn.bind("<Enter>", lambda e: detect_btn.config(bg="#333333"))
    detect_btn.bind("<Leave>", lambda e: detect_btn.config(bg="#222222"))

    def _ollama_context(base, model, provider_id=""):
        """Return (source, context) the Ollama server will actually use."""
        from src.llm import ollama as _ollama
        if not model or not _ollama.is_ollama_base(base, provider_id):
            return None, None
        try:
            source, value = _ollama.resolve_context(base, model, timeout=5)
        except Exception:
            return None, None
        if value:
            return source, value
        return "default", _ollama.DEFAULT_CONTEXT

    def _run_detect():
        url = url_var.get().strip()
        key = key_var.get().strip()
        if not url:
            return
        current_model = model_var.get().strip()
        provider = name_var.get().strip()
        feedback.config(text="Detecting models...", fg=SUCCESS)
        detect_btn.config(text=" ... ", fg=FG_DIM)
        def _run():
            try:
                from src.llm import ollama as _ollama
                ids = None
                if _ollama.is_ollama_base(url, provider):
                    ids = _ollama.list_models(url, timeout=5)
                if not ids:
                    from openai import OpenAI
                    client = OpenAI(base_url=url, api_key=key or "none")
                    page = client.models.list()
                    ids = [m.id for m in (getattr(page, "data", None) or [])]
                ids = ids or []
                model = (current_model if (current_model and current_model in ids)
                         else (ids[0] if ids else current_model))
                source, ctx = _ollama_context(url, model, provider)
                dialog.after(0, lambda: _on_detect(ids, ctx, source, model))
            except Exception as e:
                dialog.after(0, lambda err=str(e): _on_error(err))
        def _on_detect(ids, ctx=None, source=None, model=None):
            try:
                ids = list(ids or [])
                model_combo['values'] = ids
                if model:
                    model_var.set(model)
                shown = model or ""
                if ctx:
                    if not ctx_limit_var.get().strip():
                        ctx_limit_var.set(str(ctx))
                    feedback.config(
                        text=f"Found {len(ids)} model(s). "
                             f"{shown}: server context {ctx} ({source}).", fg=SUCCESS)
                elif not ids:
                    from src.llm import ollama as _ollama
                    if _ollama.is_ollama_base(url, provider):
                        feedback.config(
                            text="No models installed. Pull one with: "
                                 f"ollama pull {model or '<model>'}.", fg=ERR)
                    else:
                        feedback.config(text="Found 0 model(s).", fg=SUCCESS)
                else:
                    feedback.config(text=f"Found {len(ids)} model(s).", fg=SUCCESS)
                detect_btn.config(text=" Detect ", fg=FG)
            except tk.TclError:
                pass
        def _on_error(err):
            try:
                feedback.config(text=f"Detection failed: {err}", fg=ERR)
                detect_btn.config(text=" Detect ", fg=FG)
                dialog.after(4000, lambda: feedback.config(text="", fg=SUCCESS))
            except tk.TclError:
                pass
        import threading
        threading.Thread(target=_run, daemon=True).start()

    def _on_focus_out(event):
        if event.widget is url_entry or event.widget is key_entry:
            _run_detect()

    url_entry.bind("<FocusOut>", _on_focus_out)
    key_entry.bind("<FocusOut>", _on_focus_out)

    detect_btn.bind("<Button-1>", lambda e: _run_detect())

    def _on_model_selected(event=None):
        url = url_var.get().strip()
        model = model_var.get().strip()
        provider = name_var.get().strip()
        if not url or not model:
            return
        def _run():
            source, ctx = _ollama_context(url, model, provider)
            if not ctx:
                return
            def _apply():
                try:
                    if not ctx_limit_var.get().strip():
                        ctx_limit_var.set(str(ctx))
                    feedback.config(
                        text=f"{model}: server context {ctx} ({source}).", fg=SUCCESS)
                except tk.TclError:
                    pass
            try:
                dialog.after(0, _apply)
            except tk.TclError:
                pass
        import threading
        threading.Thread(target=_run, daemon=True).start()

    model_combo.bind("<<ComboboxSelected>>", _on_model_selected)

    row += 1

    tk.Label(
        dialog, text="Context limit (tokens):", font=fonts.view_font(11),
        fg=FG_DIM, bg=BG,
    ).grid(row=row, column=0, sticky="w", padx=15, pady=(5, 3))
    ctx_limit_var = tk.StringVar()
    tk.Entry(
        dialog, textvariable=ctx_limit_var, bg=BG_WIDGET, fg=FG,
        insertbackground=FG, font=fonts.view_font(11),
        borderwidth=1, relief=tk.FLAT,
        highlightthickness=1, highlightcolor="#333333",
        highlightbackground="#333333",
    ).grid(row=row, column=1, sticky="ew", padx=15, pady=(5, 3))
    row += 1

    feedback = tk.Label(
        dialog, text="", font=fonts.view_font(9),
        fg=SUCCESS, bg=BG,
    )
    feedback.grid(row=row, column=0, columnspan=2, pady=(8, 0))
    row += 1

    btn_inner = tk.Frame(dialog, bg=BG)
    btn_inner.grid(row=row, column=0, columnspan=2, sticky="ew",
                   padx=15, pady=(10, 10))

    tk.Label(
        btn_inner, text="  Close  ", bg="#222222", fg=FG,
        font=fonts.view_font(10), relief=tk.FLAT, bd=0,
        padx=15, pady=6,
    ).pack(side=tk.RIGHT, padx=(5, 0))
    close_btn = btn_inner.winfo_children()[-1]
    close_btn.bind("<Button-1>", lambda e: dialog.destroy())
    close_btn.bind("<Enter>", lambda e: close_btn.config(bg="#333333"))
    close_btn.bind("<Leave>", lambda e: close_btn.config(bg="#222222"))

    save_btn = tk.Label(
        btn_inner, text="  Save  ", bg="#222222", fg=FG,
        font=fonts.view_font(10), relief=tk.FLAT, bd=0,
        padx=15, pady=6,
    )
    save_btn.pack(side=tk.RIGHT)
    save_btn.bind("<Enter>", lambda e: save_btn.config(bg="#333333"))
    save_btn.bind("<Leave>", lambda e: save_btn.config(bg="#222222"))

    if not is_new:
        del_btn = tk.Label(
            btn_inner, text="  Delete  ", bg="#222222", fg=ERR,
            font=fonts.view_font(10), relief=tk.FLAT, bd=0,
            padx=15, pady=6,
        )
        del_btn.pack(side=tk.RIGHT, padx=(5, 0))
        del_btn.bind("<Enter>", lambda e: del_btn.config(bg="#333333"))
        del_btn.bind("<Leave>", lambda e: del_btn.config(bg="#222222"))

        def _delete():
            pid = pid_var.get().strip()
            if pid not in providers:
                return
            if len(providers) <= 1:
                feedback.config(text="Cannot delete the last provider.")
                dialog.after(1500, lambda: feedback.config(text=""))
                return
            del providers[pid]
            if config["active_provider"] == pid:
                remaining = list(providers.keys())
                config["active_provider"] = remaining[0]
                am = config.get("active_models", {})
                if pid in am:
                    del am[pid]
            config["providers"] = providers
            llm.config.save(config)
            refresh_cb and refresh_cb()
            feedback.config(text=f"Deleted '{pid}'.")
            dialog.after(800, dialog.destroy)

        del_btn.bind("<Button-1>", lambda e: _delete())

    def _load_provider():
        if is_new:
            name_var.set("")
            url_var.set("")
            key_var.set("")
            model_var.set("")
            ctx_limit_var.set("")
            model_combo['values'] = []
            return
        pid = pid_var.get().strip()
        p = providers.get(pid, {})
        name_var.set(pid)
        url_var.set(p.get("base_url", ""))
        key_var.set(p.get("api_key", ""))
        ctx = p.get("context_limit", "")
        ctx_limit_var.set(str(ctx) if ctx else "")
        model_list = p.get("models", [])
        model_combo['values'] = model_list
        am = active_models.get(pid, "")
        if am:
            model_var.set(am)
        elif model_list:
            model_var.set(model_list[0])
        else:
            model_var.set("")

    def _save():
        name = name_var.get().strip()
        if not name:
            return
        if is_new:
            if name in providers:
                feedback.config(text="Name already exists.")
                dialog.after(1500, lambda: feedback.config(text=""))
                return
            new_key = name
        else:
            old_key = pid_var.get().strip()
            new_key = name
            if new_key != old_key:
                if new_key in providers:
                    feedback.config(text="Name already exists.")
                    dialog.after(1500, lambda: feedback.config(text=""))
                    return
                providers[new_key] = providers.pop(old_key)
                if config["active_provider"] == old_key:
                    config["active_provider"] = new_key
                am = active_models
                if old_key in am:
                    am[new_key] = am.pop(old_key)
                    config["active_models"] = am
        combo_models = list(model_combo['values'])
        selected = model_var.get().strip()
        if selected and selected not in combo_models:
            combo_models.append(selected)
        providers[new_key] = {
            "base_url": url_var.get().strip(),
            "api_key": key_var.get().strip(),
            "models": combo_models,
        }
        ctx_raw = ctx_limit_var.get().strip()
        if ctx_raw:
            try:
                ctx_int = int(ctx_raw)
                if ctx_int > 0:
                    providers[new_key]["context_limit"] = ctx_int
            except ValueError:
                pass
        if selected:
            active_models[new_key] = selected
            config["active_models"] = active_models
        config["providers"] = providers
        if is_new:
            config.setdefault("active_provider", new_key)
        else:
            config["active_provider"] = new_key
        llm.config.save(config)
        refresh_cb and refresh_cb()
        from src.llm import ollama as _ollama
        if (_ollama.is_ollama_base(url_var.get().strip(), new_key)
                and providers[new_key].get("context_limit")):
            feedback.config(
                text="Saved. Ollama context will be pinned via a derived model.")
        else:
            feedback.config(text="Saved.")
        dialog.after(800, dialog.destroy)

    if not is_new:
        pid_var.trace_add("write", lambda *_: _load_provider())
        _load_provider()
        if url_var.get().strip():
            _run_detect()

    save_btn.bind("<Button-1>", lambda e: _save())

    windowing.min_size(dialog, 540, 1)
    dialog.update_idletasks()
    dialog.wait_visibility()
    dialog.grab_set()
