from src.gui import fonts, windowing, theme
import os
import re
import socket
import threading
import tkinter as tk
from tkinter import ttk
from urllib.parse import urlparse

from src.tools.fuzz import FuzzEngine
from src.tools.fuzz.engine import ALL_CODES, HTTP_METHODS
from src.machines import store
from src.machines import machine_db
from src.machines import domain_db
from src.webscheme import HTTPS_PORTS
from .target_section import TargetSection as _TargetSection

BG = "#111111"
BG_WIDGET = "#000000"
FG = "#ffffff"
FG_DIM = "#888888"
SEL_BG = "#333333"
SUCCESS = "#00cc66"
ERR_COLOR = "#f44747"
INFO_COLOR = "#5ba3ec"


class _WordlistSection:
    def __init__(self, parent, row):
        self._parent = parent
        tk.Label(
            parent, text="Wordlist", font=fonts.view_font_bold(11),
            fg=FG, bg=BG,
        ).grid(row=row, column=0, sticky="nw", padx=15, pady=(10, 5))

        self._path = tk.StringVar()

        path_frame = tk.Frame(parent, bg=BG)
        path_frame.grid(row=row, column=1, sticky="ew", padx=15, pady=(10, 5))

        path_label = tk.Label(path_frame, textvariable=self._path, fg=FG, bg=BG,
                              font=fonts.view_font(9), anchor="w")
        path_label.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 10))

        browse_btn = theme.button(path_frame, "  Browse...  ",
                                  command=self._browse, padx=10, pady=4)
        browse_btn.pack(side=tk.LEFT)

    def _browse(self):
        from src.elwand_paths import browse_lst_dir
        f = windowing.ask_open_file(
            self._parent, title="Select wordlist",
            initialdir=str(browse_lst_dir()),
            filetypes=[("Text files", "*.txt"), ("All files", "*.*")])
        if f:
            self._path.set(f)

    def selected(self):
        return self._path.get() or None


class FuzzDialog(tk.Toplevel):
    def __init__(self, parent):
        super().__init__(parent)
        self._engine = None
        self._dir_results = []
        self._dir_url_template = None
        self._vhost_results = []
        self._dns_results = []
        self._http_method_var = tk.StringVar(value="GET")
        self._follow_redirects_var = tk.BooleanVar(value=False)
        self._impersonate_var = tk.BooleanVar(value=True)
        self._dns_only_var = tk.BooleanVar(value=False)

        self.title("Fuzz")
        windowing.size_dialog(self, 800, 760)
        self.configure(bg=BG)

        self.transient(parent)
        self.wait_visibility(); self.grab_set()

        self.columnconfigure(0, weight=1)
        self.columnconfigure(1, weight=1)

        self._notebook = ttk.Notebook(self)
        self._notebook.grid(row=0, column=0, columnspan=2, sticky="nsew", padx=5, pady=(15, 0))

        self._tab_dir = tk.Frame(self._notebook, bg=BG)
        self._tab_vhost = tk.Frame(self._notebook, bg=BG)
        self._tab_dns = tk.Frame(self._notebook, bg=BG)

        self._notebook.add(self._tab_dir, text="Directory")
        self._notebook.add(self._tab_vhost, text="Vhost subdomain")
        self._notebook.add(self._tab_dns, text="DNS subdomain")
        self._notebook.bind("<<NotebookTabChanged>>", self._on_tab_changed)

        self._tab_dir.columnconfigure(0, weight=1)
        self._tab_dir.columnconfigure(1, weight=1)
        self._tab_vhost.columnconfigure(0, weight=1)
        self._tab_vhost.columnconfigure(1, weight=1)
        self._tab_dns.columnconfigure(0, weight=1)
        self._tab_dns.columnconfigure(1, weight=1)

        self._build_directory_tab()
        self._build_vhost_tab()
        self._build_dns_tab()
        self._build_output_section()
        self._build_buttons()

        self.protocol("WM_DELETE_WINDOW", self._on_close)

    def _add_options(self, tab, row, dns=False):
        if not dns:
            tk.Label(
                tab, text="Method", font=fonts.view_font_bold(11),
                fg=FG, bg=BG,
            ).grid(row=row, column=0, sticky="w", padx=15, pady=(10, 0))
            menu = tk.OptionMenu(tab, self._http_method_var, *HTTP_METHODS)
            menu.config(
                bg=theme.PANEL, fg=theme.FG,
                activebackground=theme.BTN_HOVER, activeforeground=theme.FG,
                highlightthickness=0, bd=0, font=fonts.view_font(11))
            menu["menu"].config(
                bg=theme.PANEL, fg=theme.FG,
                activebackground=theme.BTN_HOVER, activeforeground=theme.FG,
                font=fonts.view_font(10))
            menu.grid(row=row, column=1, sticky="w", padx=15, pady=(10, 0))
            row += 1
        toggles = tk.Frame(tab, bg=BG)
        toggles.grid(row=row, column=1, sticky="w", padx=15, pady=(10, 0))
        theme.Toggle(toggles, "Follow redirects",
                     variable=self._follow_redirects_var).pack(
            side=tk.LEFT, padx=(0, 8))
        theme.Toggle(toggles, "Simulate browser (curl_cffi)",
                     variable=self._impersonate_var).pack(side=tk.LEFT)
        row += 1
        if dns:
            theme.Toggle(tab, "DNS only (resolve, no HTTP)",
                         variable=self._dns_only_var).grid(
                row=row, column=1, sticky="w", padx=15, pady=(10, 0))

    def _build_directory_tab(self):
        tab = self._tab_dir

        self._url_var = tk.StringVar()
        self._scheme_cache = {}
        self._probing = set()
        self._probe_job = None

        self._target_dir = _TargetSection(tab, 0, mode="both", on_select=self._on_target_change)

        tk.Label(
            tab, text="URL", font=fonts.view_font_bold(11),
            fg=FG, bg=BG,
        ).grid(row=2, column=0, sticky="w", padx=15, pady=(10, 0))

        self._url_entry = tk.Entry(
            tab, textvariable=self._url_var,
            bg=BG_WIDGET, fg=FG, insertbackground=FG,
            font=fonts.view_font(11), borderwidth=1, relief=tk.FLAT,
            highlightthickness=1, highlightcolor="#333333", highlightbackground="#333333",
        )
        self._url_entry.grid(row=2, column=1, sticky="ew", padx=15, pady=(10, 0))

        self._wl_dir = _WordlistSection(tab, 3)

        thread_row = 4
        tk.Label(
            tab, text="Threads", font=fonts.view_font_bold(11),
            fg=FG, bg=BG,
        ).grid(row=thread_row, column=0, sticky="w", padx=15, pady=(10, 0))
        self._thread_dir_var = tk.StringVar(value="20")
        tk.Entry(
            tab, textvariable=self._thread_dir_var, width=6,
            bg=BG_WIDGET, fg=FG, insertbackground=FG,
            font=fonts.view_font(11), borderwidth=1, relief=tk.FLAT,
            highlightthickness=1, highlightcolor="#333333", highlightbackground="#333333",
        ).grid(row=thread_row, column=1, sticky="w", padx=15, pady=(10, 0))

        row = 5
        tk.Label(
            tab, text="Show codes", font=fonts.view_font_bold(11),
            fg=FG, bg=BG,
        ).grid(row=row, column=0, sticky="w", padx=15, pady=(10, 0))
        self._filter_dir_var = tk.StringVar(value=",".join(str(c) for c in ALL_CODES))
        tk.Entry(
            tab, textvariable=self._filter_dir_var,
            bg=BG_WIDGET, fg=FG, insertbackground=FG,
            font=fonts.view_font(11), borderwidth=1, relief=tk.FLAT,
            highlightthickness=1, highlightcolor="#333333", highlightbackground="#333333",
        ).grid(row=row, column=1, sticky="ew", padx=15, pady=(10, 0))

        row += 1
        tk.Label(
            tab, text="Hide size range", font=fonts.view_font_bold(11),
            fg=FG, bg=BG,
        ).grid(row=row, column=0, sticky="w", padx=15, pady=(10, 0))
        self._range_dir_var = tk.StringVar()
        tk.Entry(
            tab, textvariable=self._range_dir_var,
            bg=BG_WIDGET, fg=FG, insertbackground=FG,
            font=fonts.view_font(11), borderwidth=1, relief=tk.FLAT,
            highlightthickness=1, highlightcolor="#333333", highlightbackground="#333333",
        ).grid(row=row, column=1, sticky="ew", padx=15, pady=(10, 0))

        self._wildcard_dir_var = tk.BooleanVar(value=True)
        theme.Toggle(tab, "Wildcard detection",
                     variable=self._wildcard_dir_var).grid(
            row=row + 1, column=1, sticky="w", padx=15, pady=(10, 0))
        self._add_options(tab, row + 2)

    def _on_target_change(self, value):
        """Fill the URL, using the target's known http/https protocol."""
        if not value:
            return
        host = self._host_for_url(value)
        path = self._url_path()
        scheme = self._scheme_for_target(value)
        if scheme:
            self._url_var.set(f"{scheme}://{host}/{path}")
            return
        self._url_var.set(f"http://{host}/{path}")
        if not self._is_ip(value):
            self._schedule_probe(value)

    def _url_path(self):
        current = self._url_var.get()
        if "://" in current:
            rest = current.split("://", 1)[1]
            if "/" in rest:
                return rest.split("/", 1)[1]
        return "FUZZ"

    @staticmethod
    def _host_for_url(value):
        if ":" in value and not value.startswith("["):
            return f"[{value}]"
        return value

    @staticmethod
    def _is_ip(value):
        return bool(re.match(r"^\d+\.\d+\.\d+\.\d+$", value)) or ":" in value

    def _scheme_for_target(self, value):
        """Stored protocol for a domain, or inferred from machine data."""
        try:
            if self._is_ip(value):
                m = store.get(value)
                if m:
                    protocols = {p for _, _, p in machine_db.load_domains(m.id) if p}
                    if len(protocols) == 1:
                        return protocols.pop()
                    ports = [p for p, _ in machine_db.load_web_services(m.id)]
                    if ports:
                        return "https" if any(p in HTTPS_PORTS for p in ports) else "http"
                return None
            if domain_db.exists(value):
                info = domain_db.load_domain_info(value)
                if info and info.get("protocol"):
                    return info["protocol"]
        except Exception:
            pass
        return None

    def _schedule_probe(self, value):
        if self._probe_job is not None:
            try:
                self.after_cancel(self._probe_job)
            except (tk.TclError, ValueError):
                pass
            self._probe_job = None
        self._probe_job = self.after(400, lambda: self._start_probe(value))

    def _start_probe(self, value):
        self._probe_job = None
        if value in self._scheme_cache:
            cached = self._scheme_cache[value]
            if cached:
                self._url_var.set(f"{cached}://{self._host_for_url(value)}/{self._url_path()}")
            return
        if value in self._probing:
            return
        self._probing.add(value)
        threading.Thread(target=self._probe_scheme, args=(value,), daemon=True).start()
        self._poll_probe(value, 0)

    def _probe_scheme(self, value):
        from src.webscheme import detect_scheme
        self._scheme_cache[value] = detect_scheme(value)

    def _poll_probe(self, value, tries):
        """Main-thread poll; only touches Tk from here, never from the worker."""
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return
        if value in self._scheme_cache:
            self._probing.discard(value)
            scheme = self._scheme_cache[value]
            if scheme:
                sel = self._target_dir.selected()
                if sel and sel[1] == value:
                    self._url_var.set(
                        f"{scheme}://{self._host_for_url(value)}/{self._url_path()}")
            return
        if tries >= 200:
            self._probing.discard(value)
            return
        try:
            self.after(100, lambda: self._poll_probe(value, tries + 1))
        except tk.TclError:
            pass

    def _build_vhost_tab(self):
        tab = self._tab_vhost
        self._target_vhost = _TargetSection(tab, 0, mode="domains")

        self._wl_vhost = _WordlistSection(tab, 2)

        tk.Label(
            tab, text="Threads", font=fonts.view_font_bold(11),
            fg=FG, bg=BG,
        ).grid(row=3, column=0, sticky="w", padx=15, pady=(10, 0))
        self._thread_vhost_var = tk.StringVar(value="20")
        tk.Entry(
            tab, textvariable=self._thread_vhost_var, width=6,
            bg=BG_WIDGET, fg=FG, insertbackground=FG,
            font=fonts.view_font(11), borderwidth=1, relief=tk.FLAT,
            highlightthickness=1, highlightcolor="#333333", highlightbackground="#333333",
        ).grid(row=3, column=1, sticky="w", padx=15, pady=(10, 0))

        tk.Label(
            tab, text="Show codes", font=fonts.view_font_bold(11),
            fg=FG, bg=BG,
        ).grid(row=4, column=0, sticky="w", padx=15, pady=(10, 0))
        self._filter_vhost_var = tk.StringVar(value=",".join(str(c) for c in ALL_CODES))
        tk.Entry(
            tab, textvariable=self._filter_vhost_var,
            bg=BG_WIDGET, fg=FG, insertbackground=FG,
            font=fonts.view_font(11), borderwidth=1, relief=tk.FLAT,
            highlightthickness=1, highlightcolor="#333333", highlightbackground="#333333",
        ).grid(row=4, column=1, sticky="ew", padx=15, pady=(10, 0))

        tk.Label(
            tab, text="Hide size range", font=fonts.view_font_bold(11),
            fg=FG, bg=BG,
        ).grid(row=5, column=0, sticky="w", padx=15, pady=(10, 0))
        self._range_vhost_var = tk.StringVar()
        tk.Entry(
            tab, textvariable=self._range_vhost_var,
            bg=BG_WIDGET, fg=FG, insertbackground=FG,
            font=fonts.view_font(11), borderwidth=1, relief=tk.FLAT,
            highlightthickness=1, highlightcolor="#333333", highlightbackground="#333333",
        ).grid(row=5, column=1, sticky="ew", padx=15, pady=(10, 0))

        self._wildcard_vhost_var = tk.BooleanVar(value=True)
        theme.Toggle(tab, "Wildcard detection",
                     variable=self._wildcard_vhost_var).grid(
            row=6, column=1, sticky="w", padx=15, pady=(10, 0))
        self._add_options(tab, 7)

    def _build_dns_tab(self):
        tab = self._tab_dns
        self._target_dns = _TargetSection(tab, 0, mode="domains")

        self._wl_dns = _WordlistSection(tab, 2)

        tk.Label(
            tab, text="Threads", font=fonts.view_font_bold(11),
            fg=FG, bg=BG,
        ).grid(row=3, column=0, sticky="w", padx=15, pady=(10, 0))
        self._thread_dns_var = tk.StringVar(value="20")
        tk.Entry(
            tab, textvariable=self._thread_dns_var, width=6,
            bg=BG_WIDGET, fg=FG, insertbackground=FG,
            font=fonts.view_font(11), borderwidth=1, relief=tk.FLAT,
            highlightthickness=1, highlightcolor="#333333", highlightbackground="#333333",
        ).grid(row=3, column=1, sticky="w", padx=15, pady=(10, 0))

        tk.Label(
            tab, text="Show codes", font=fonts.view_font_bold(11),
            fg=FG, bg=BG,
        ).grid(row=4, column=0, sticky="w", padx=15, pady=(10, 0))
        self._filter_dns_var = tk.StringVar(value=",".join(str(c) for c in ALL_CODES))
        tk.Entry(
            tab, textvariable=self._filter_dns_var,
            bg=BG_WIDGET, fg=FG, insertbackground=FG,
            font=fonts.view_font(11), borderwidth=1, relief=tk.FLAT,
            highlightthickness=1, highlightcolor="#333333", highlightbackground="#333333",
        ).grid(row=4, column=1, sticky="ew", padx=15, pady=(10, 0))

        tk.Label(
            tab, text="Hide size range", font=fonts.view_font_bold(11),
            fg=FG, bg=BG,
        ).grid(row=5, column=0, sticky="w", padx=15, pady=(10, 0))
        self._range_dns_var = tk.StringVar()
        tk.Entry(
            tab, textvariable=self._range_dns_var,
            bg=BG_WIDGET, fg=FG, insertbackground=FG,
            font=fonts.view_font(11), borderwidth=1, relief=tk.FLAT,
            highlightthickness=1, highlightcolor="#333333", highlightbackground="#333333",
        ).grid(row=5, column=1, sticky="ew", padx=15, pady=(10, 0))

        self._wildcard_dns_var = tk.BooleanVar(value=True)
        theme.Toggle(tab, "Wildcard detection",
                     variable=self._wildcard_dns_var).grid(
            row=6, column=1, sticky="w", padx=15, pady=(10, 0))
        self._add_options(tab, 7, dns=True)

    def _build_output_section(self):
        tk.Label(
            self, text="Output", font=fonts.view_font_bold(11),
            fg=FG, bg=BG,
        ).grid(row=1, column=0, sticky="nw", padx=15, pady=(10, 5))

        frame = tk.Frame(self, bg=BG_WIDGET)
        frame.grid(row=1, column=0, columnspan=2, sticky="nsew", padx=15, pady=(0, 5))
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(0, weight=1)

        self._output_text = theme.output(frame)
        self._output_text.tag_configure("info", foreground=INFO_COLOR)
        self._output_text.grid(row=0, column=0, sticky="nsew")

        scrollbar = theme.scrollbar(frame, self._output_text)
        scrollbar.grid(row=0, column=1, sticky="ns")

        self.rowconfigure(1, weight=1)

    def _build_buttons(self):
        row = 2
        self._progress_var = tk.IntVar(value=0)
        self._progress_bar = ttk.Progressbar(
            self, variable=self._progress_var, maximum=100,
        )
        self._progress_bar.grid(row=row, column=0, columnspan=2, sticky="ew", padx=15, pady=(5, 2))

        row = 3
        self._progress_label = tk.Label(
            self,             text="Ready", font=fonts.view_font(9),
            fg=FG_DIM, bg=BG, anchor="w",
        )
        self._progress_label.grid(row=row, column=0, columnspan=2, sticky="ew", padx=15)

        row = 4
        btn_frame = tk.Frame(self, bg=BG)
        btn_frame.grid(row=row, column=0, columnspan=2, sticky="ew", padx=15, pady=(10, 15))

        close_btn = theme.button(btn_frame, "  Close  ", command=self._on_close)
        close_btn.pack(side=tk.RIGHT, padx=(5, 0))
        self._close_btn = close_btn

        self._save_dir_btn = theme.button(
            btn_frame, "  Save  ", command=self._save_dir_results)
        self._save_vhost_btn = theme.button(
            btn_frame, "  Save  ", command=self._save_vhost_results)
        self._save_dns_btn = theme.button(
            btn_frame, "  Save  ", command=self._save_dns_results)

        self._save_buttons = [self._save_dir_btn, self._save_vhost_btn, self._save_dns_btn]

        clear_btn = theme.button(btn_frame, "  Clear  ", command=self._clear)
        clear_btn.pack(side=tk.RIGHT, padx=(5, 0))

        stop_btn = theme.button(btn_frame, "  Stop  ", command=self._stop)
        stop_btn.pack(side=tk.RIGHT, padx=(5, 0))

        start_btn = theme.button(btn_frame, "  Start  ", command=self._start)
        start_btn.pack(side=tk.RIGHT, padx=(5, 0))

    def _write_output(self, text, color=None):
        self.after(0, lambda: self._do_write(text, color))

    def _do_write(self, text, color=None):
        if not self.winfo_exists():
            return
        self._output_text.configure(state=tk.NORMAL)
        is_at_bottom = self._output_text.yview()[1] >= 1.0
        if color:
            self._output_text.insert(tk.END, text, color)
        else:
            self._output_text.insert(tk.END, text)
        if is_at_bottom:
            self._output_text.see(tk.END)
        self._output_text.configure(state=tk.DISABLED)

    @staticmethod
    def _worker_count(var):
        try:
            return int(var.get())
        except (TypeError, ValueError):
            return 20

    def _start(self):
        if self._engine:
            self._engine.stop()
            self._engine = None
        tab = self._notebook.index(self._notebook.select())
        if tab == 0:
            target = self._target_dir.selected()
            wordlist = self._wl_dir.selected()
            if not target or not wordlist:
                return
            target_type, target_val, target_label, target_ip = target
            workers = self._worker_count(self._thread_dir_var)
            url_template = self._url_var.get()
            self._dir_url_template = url_template
            self._dir_results = []
            show_codes = self._parse_codes(self._filter_dir_var.get()) or None
            hide_size = self._parse_range(self._range_dir_var.get())
            self._write_output(
                f"\n[*] Starting directory fuzz: url={url_template} "
                f"wordlist={os.path.basename(wordlist)} threads={workers} "
                f"method={self._http_method_var.get()} "
                f"redirects={'on' if self._follow_redirects_var.get() else 'off'} "
                f"browser={'curl_cffi' if self._impersonate_var.get() else 'urllib'}\n",
                "info")
            self._engine = self._start_engine(
                "directory", target_val, wordlist, workers, url_template,
                target_ip, show_codes, hide_size,
                self._wildcard_dir_var.get(), "path", target)
            return
        if tab == 1:
            target = self._target_vhost.selected()
            wordlist = self._wl_vhost.selected()
            if not target or not wordlist:
                return
            target_type, target_val, target_label, target_ip = target
            workers = self._worker_count(self._thread_vhost_var)
            ip = target_ip if target_type == "machine" and target_ip else target_val
            self._vhost_results = []
            show_codes = self._parse_codes(self._filter_vhost_var.get()) or None
            hide_size = self._parse_range(self._range_vhost_var.get())
            self._write_output(
                f"\n[*] Starting vhost fuzz: target={target_label} "
                f"wordlist={os.path.basename(wordlist)} threads={workers} "
                f"method={self._http_method_var.get()} "
                f"redirects={'on' if self._follow_redirects_var.get() else 'off'} "
                f"browser={'curl_cffi' if self._impersonate_var.get() else 'urllib'}\n",
                "info")
            self._engine = self._start_engine(
                "vhost", target_val, wordlist, workers, None, ip,
                show_codes, hide_size, self._wildcard_vhost_var.get(), "vhost",
                target)
            return
        target = self._target_dns.selected()
        wordlist = self._wl_dns.selected()
        if not target or not wordlist:
            return
        target_type, target_val, target_label, target_ip = target
        workers = self._worker_count(self._thread_dns_var)
        self._dns_results = []
        show_codes = self._parse_codes(self._filter_dns_var.get()) or None
        hide_size = self._parse_range(self._range_dns_var.get())
        self._write_output(
            f"\n[*] Starting dns fuzz: target={target_label} "
            f"wordlist={os.path.basename(wordlist)} threads={workers} "
            f"dns_only={'on' if self._dns_only_var.get() else 'off'} "
            f"redirects={'on' if self._follow_redirects_var.get() else 'off'} "
            f"browser={'curl_cffi' if self._impersonate_var.get() else 'urllib'}\n",
            "info")
        self._engine = self._start_engine(
            "dns", target_val, wordlist, workers, None, None,
            show_codes, hide_size, self._wildcard_dns_var.get(), "subdomain",
            target)

    def _start_engine(self, method, target_val, wordlist, workers,
                      url_template, target_ip, show_codes, hide_size,
                      wildcard, label, target_info):
        dns_only = method == "dns" and self._dns_only_var.get()
        verb = "GET" if method == "dns" else self._http_method_var.get()
        engine = FuzzEngine(
            target=target_val, wordlist_path=wordlist, method=method,
            target_ip=target_ip, url_template=url_template,
            on_result=self._write_output, workers=workers,
            on_progress=self._on_progress,
            on_found=lambda word, display: self._on_found_for(
                method, target_info, word, display),
            show_codes=show_codes, hide_size_range=hide_size,
            impersonate=self._impersonate_var.get(),
            follow_redirects=self._follow_redirects_var.get(),
            http_method=verb,
            dns_only=dns_only,
        )
        if wildcard:
            self._write_output("[*] Checking wildcard...\n", "info")
            hit, info = engine.check_wildcard()
            if info.get("error"):
                self._write_output(
                    f"[*] Wildcard test skipped: {info['error']}\n", "info")
            elif hit:
                if dns_only:
                    addrs = ", ".join(info.get("addresses") or []) or "(none)"
                    self._write_output(
                        f"[!] WILDCARD DNS DETECTED — a random DNS name "
                        f"resolved to {addrs}. Fuzzing aborted.\n", "error")
                else:
                    self._write_output(
                        f"[!] WILDCARD DETECTED — a random {label} responded "
                        f"with status {info.get('status')}, "
                        f"{info.get('length', 0)} bytes. Adjust show codes "
                        f"or hide size range filters. Fuzzing aborted.\n",
                        "error")
                return None
            elif dns_only:
                self._write_output(
                    "[*] Wildcard test passed (no DNS answer for a random "
                    "name).\n", "info")
            else:
                self._write_output(
                    f"[*] Wildcard test passed (status {info.get('status')}, "
                    f"{info.get('length', 0)} bytes).\n", "info")
        engine.start()
        return engine

    def _stop(self):
        if self._engine:
            self._engine.stop()

    def _on_progress(self, done, total, found):
        if not self.winfo_exists():
            return
        self.after(0, lambda: self._progress_var.set(int(done * 100 / max(total, 1))) if self.winfo_exists() else None)
        self.after(0, lambda: self._progress_label.config(
            text=f"  {done}/{total}  found: {found}"
        ) if self.winfo_exists() else None)

    def _on_found_for(self, method, target_info, word, display):
        if method == "directory":
            if self._dir_url_template:
                full_url = self._dir_url_template.replace("FUZZ", word)
                self._dir_results.append((display, full_url))
        elif method == "vhost":
            if target_info:
                self._vhost_results.append((word, target_info))
        else:
            if target_info:
                self._dns_results.append((word, target_info))

    def _on_tab_changed(self, event):
        for btn in self._save_buttons:
            btn.pack_forget()
        tab = self._notebook.index(self._notebook.select())
        self._save_buttons[tab].pack(side=tk.LEFT, padx=(0, 5))

    def _save_dir_results(self):
        if not self._dir_results:
            return
        self._write_output(f"\n[*] Saving {len(self._dir_results)} directory results...\n", "info")
        for display, full_url in self._dir_results:
            parsed = urlparse(full_url)
            host = parsed.hostname
            path = parsed.path or "/"
            port = parsed.port or (443 if parsed.scheme == "https" else 80)
            if not host:
                self._write_output(f"  [!] Cannot parse URL: {full_url}\n", "error")
                continue

            if re.match(r"^\d+\.\d+\.\d+\.\d+$", host):
                machine = store.get(host)
                if not machine:
                    machine = store.add_or_update(ip=host, method="manual")
                    machine.device_type = "device unknown"
                    machine_db.save_machine_info(machine)
                machine_db.save_directory(machine.id, path, port, parsed.scheme)
                self._write_output(f"  [+] {path} → machine #{machine.id} ({host})\n", "success")
            else:
                if not domain_db.exists(host):
                    try:
                        info = socket.getaddrinfo(host, None, socket.AF_INET, socket.SOCK_STREAM)
                        ip = info[0][4][0] if info else None
                    except Exception:
                        ip = None
                    if ip:
                        machine = store.get(ip)
                        if not machine:
                            machine = store.add_or_update(ip=ip, method="manual")
                            machine.device_type = "device unknown"
                            machine_db.save_machine_info(machine)
                        domain_db.init_or_update(host, machine.id, machine.ip, "fuzz", parsed.scheme)
                        machine_db.save_domain(machine.id, host, "fuzz", parsed.scheme)
                domain_db.save_directory(host, path, port, parsed.scheme)
                self._write_output(f"  [+] {path} → domain {host}\n", "success")
        self._write_output("[*] Done.\n", "info")

    def _save_vhost_results(self):
        if not self._vhost_results:
            return
        self._write_output(f"\n[*] Saving {len(self._vhost_results)} vhost results...\n", "info")
        for word, target in self._vhost_results:
            target_type, target_val, target_label, target_ip = target
            subdomain = f"{word}.{target_val}"
            domain_db.save_subdomain(target_val, subdomain, "vhost")
            self._write_output(f"  [+] {subdomain} → domain {target_val}\n", "success")
        self._write_output("[*] Done.\n", "info")

    def _save_dns_results(self):
        if not self._dns_results:
            return
        self._write_output(f"\n[*] Saving {len(self._dns_results)} dns results...\n", "info")
        for word, target in self._dns_results:
            target_type, target_val, target_label, target_ip = target
            subdomain = f"{word}.{target_val}"
            domain_db.save_subdomain(target_val, subdomain, "dns")
            self._write_output(f"  [+] {subdomain} → domain {target_val}\n", "success")
        self._write_output("[*] Done.\n", "info")

    def _clear(self):
        self._output_text.configure(state=tk.NORMAL)
        self._output_text.delete("1.0", tk.END)
        self._output_text.configure(state=tk.DISABLED)
        self._progress_var.set(0)
        self._progress_label.config(text="Ready")

    @staticmethod
    def _parse_codes(text):
        codes = set()
        for part in text.split(","):
            part = part.strip()
            if part.isdigit():
                codes.add(int(part))
        return codes

    @staticmethod
    def _parse_range(text):
        text = text.strip()
        if not text:
            return None
        if "-" in text:
            parts = text.split("-", 1)
            if parts[0].isdigit() and parts[1].isdigit():
                return (int(parts[0]), int(parts[1]))
        if text.isdigit():
            n = int(text)
            return (n, n)
        return None

    def _on_close(self):
        if self._probe_job is not None:
            try:
                self.after_cancel(self._probe_job)
            except (tk.TclError, ValueError):
                pass
            self._probe_job = None
        self._stop()
        self.destroy()
