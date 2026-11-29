import tkinter as tk

from src.gui import fonts, icons
from .base import BaseView
from .nav import build as build_nav
from src.llm import skills as skills_mod

MUTED = "#888888"
BRIGHT = "#ffffff"
ON = "#00cc66"
OFF = "#888888"
ICON_BASE = 30


class SkillsView(BaseView):
    """Tree of bundled skills grouped by category, with per-skill toggles."""

    name = "skills"
    description = "Bundled skills"

    def _build_ui(self):
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=0)
        self.rowconfigure(1, weight=1)

        header = tk.Frame(self, bg="#000000")
        header.grid(row=0, column=0, sticky="ew", pady=(15, 5))

        nav_frame = tk.Frame(header, bg="#000000")
        nav_frame.pack(pady=(0, 10))
        build_nav(header, "skills", self.master)

        tk.Label(
            header, text="Skills",
            font=fonts.view_font_bold(22), fg=BRIGHT, bg="#000000",
        ).pack(anchor="center")

        text_frame = tk.Frame(self, bg="#000000")
        text_frame.grid(row=1, column=0, sticky="nsew")
        text_frame.columnconfigure(0, weight=1)
        text_frame.rowconfigure(0, weight=1)

        self.text = tk.Text(
            text_frame, bg="#000000", fg=BRIGHT,
            font=fonts.view_font(15), borderwidth=0, highlightthickness=0,
            pady=16, padx=78, state=tk.DISABLED, cursor="",
            wrap=tk.WORD, spacing1=6, spacing3=6,
        )
        self.text.grid(row=0, column=0, sticky="nsew")
        self.text.tag_configure("bright", foreground=BRIGHT)
        self.text.tag_configure("muted", foreground=MUTED)
        self.text.tag_configure("category",
                                font=fonts.view_font_bold(17),
                                foreground=BRIGHT)
        # Wrapped lines indent under the skill name instead of the icon.
        self.text.tag_configure("row", lmargin1=0,
                                lmargin2=icons.scaled(ICON_BASE) + 18)

        scrollbar = tk.Scrollbar(text_frame, orient=tk.VERTICAL,
                                 command=self.text.yview)
        scrollbar.configure(bg="#333333", troughcolor="#1a1a1a",
                            activebackground="#555555",
                            width=10, borderwidth=0, highlightthickness=0,
                            elementborderwidth=0)
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.text.configure(yscrollcommand=scrollbar.set)
        self.text.bind("<Configure>", self._on_resize)

        self._last_hash = None
        self._poll_id = None
        self._resize_id = None
        self._dynamic_tags = []
        self._images = []

    # ─── lifecycle ───────────────────────────────────────────

    def _on_resize(self, event):
        if self._resize_id:
            self.after_cancel(self._resize_id)
            self._resize_id = None
        self._last_hash = None
        self._resize_id = self.after(200, self._poll)

    def on_activate(self):
        self.after(100, self._poll)

    def on_deactivate(self):
        if self._poll_id:
            self.after_cancel(self._poll_id)
            self._poll_id = None

    def refresh(self):
        self._last_hash = None
        self._render(skills_mod.categories())

    # ─── polling / rendering ─────────────────────────────────

    def _poll(self):
        groups = skills_mod.categories()
        signature = tuple(
            (label, tuple((skill["key"], skills_mod.is_enabled(skill))
                          for skill in items))
            for label, items in groups)
        current = hash(signature)
        if current != self._last_hash or self.text.index("end-1c") == "1.0":
            self._last_hash = current
            self._render(groups)
        self._poll_id = self.after(2000, self._poll)

    def _drop_dynamic_tags(self):
        for tag in self._dynamic_tags:
            try:
                self.text.tag_delete(tag)
            except tk.TclError:
                pass
        self._dynamic_tags = []
        self._images = []

    def _render(self, groups):
        self.text.configure(state=tk.NORMAL)
        self._drop_dynamic_tags()
        self.text.delete("1.0", tk.END)
        if not groups:
            self.text.insert(tk.END, "No skills found in ", "muted")
            self.text.insert(tk.END, skills_mod.skills_dir(), "bright")
            self.text.insert(tk.END, ".\n", "muted")
        else:
            for label, items in groups:
                self.text.insert(tk.END, label, "category")
                self.text.insert(tk.END, f"  ({len(items)})\n", "muted")
                for skill in items:
                    self._render_skill(skill)
                self.text.insert(tk.END, "\n")
        self.text.configure(state=tk.DISABLED)

    def _render_skill(self, skill):
        enabled = skills_mod.is_enabled(skill)

        icon = icons.icon("poc.png", size=icons.scaled(ICON_BASE))
        if icon:
            start = self.text.index(tk.END)
            self.text.image_create(tk.END, image=icon)
            self.text.tag_add("row", start, self.text.index(tk.END))
            self._images.append(icon)
        self.text.insert(tk.END, "  ", "row")

        name_tag = f"sk_name_{skill['key']}"
        self.text.tag_configure(name_tag, underline=False)
        self.text.tag_bind(name_tag, "<Button-1>",
                           lambda e, k=skill["key"]: self._toggle(k))
        self.text.tag_bind(name_tag, "<Enter>",
                           lambda e, t=name_tag:
                           self.text.tag_configure(t, underline=True))
        self.text.tag_bind(name_tag, "<Leave>",
                           lambda e, t=name_tag:
                           self.text.tag_configure(t, underline=False))
        self.text.insert(tk.END, skill["name"], ("row", "bright", name_tag))

        state_tag = f"sk_state_{skill['key']}"
        self.text.tag_configure(
            state_tag, font=fonts.view_font_bold(11),
            foreground=ON if enabled else OFF)
        self.text.tag_bind(state_tag, "<Button-1>",
                           lambda e, k=skill["key"]: self._toggle(k))
        self.text.tag_bind(state_tag, "<Enter>",
                           lambda e, t=state_tag:
                           self.text.tag_configure(t, underline=True))
        self.text.tag_bind(state_tag, "<Leave>",
                           lambda e, t=state_tag:
                           self.text.tag_configure(t, underline=False))
        self.text.insert(tk.END, "   ", "row")
        self.text.insert(tk.END, " ON " if enabled else " OFF ",
                         ("row", state_tag))
        self.text.insert(tk.END, "   ", "row")

        description = skill["description"] or ""
        self.text.insert(tk.END, description, ("row", "muted"))
        self.text.insert(tk.END, "\n")

        self._dynamic_tags.extend((name_tag, state_tag))

    def _toggle(self, key):
        skills_mod.set_enabled(key, not skills_mod.is_enabled_key(key))
        self._last_hash = None
        self._render(skills_mod.categories())
