"""Clean, friendly branded startup splash screen for OwlManager76."""

from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import ttk

from . import VERSION_NAME
from .theme import ThemePalette, resolve_theme


class StartupSplash:
    """Frameless centered splash window showing logo, live load step, and accent bar."""

    def __init__(self, root: tk.Tk, theme_mode: str = "system") -> None:
        self.root = root
        self.pal: ThemePalette = resolve_theme(theme_mode)
        self.win = tk.Toplevel(root)
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        self.win.configure(bg=self.pal.accent)

        width, height = 470, 235
        sw = self.win.winfo_screenwidth()
        sh = self.win.winfo_screenheight()
        x = (sw - width) // 2
        y = (sh - height) // 2
        self.win.geometry(f"{width}x{height}+{x}+{y}")

        # 2px accent outer frame
        inner = tk.Frame(self.win, bg=self.pal.header_bg, padx=26, pady=22)
        inner.pack(fill=tk.BOTH, expand=True, padx=2, pady=2)

        top = tk.Frame(inner, bg=self.pal.header_bg)
        top.pack(fill=tk.X)

        self._photo: tk.PhotoImage | None = None
        icon_path = Path(__file__).resolve().parent.parent / "assets" / "owlmanager76.ico"
        if icon_path.is_file():
            try:
                from PIL import Image, ImageTk  # type: ignore[import-not-found]

                img = Image.open(icon_path).resize((68, 68), Image.Resampling.LANCZOS)
                self._photo = ImageTk.PhotoImage(img)
                tk.Label(top, image=self._photo, bg=self.pal.header_bg).pack(side=tk.LEFT, padx=(0, 16))
            except Exception:
                pass

        brand = tk.Frame(top, bg=self.pal.header_bg)
        brand.pack(side=tk.LEFT, fill=tk.Y, anchor="w")
        tk.Label(
            brand,
            text="OWLMANAGER76",
            font=("Segoe UI Black", 19),
            bg=self.pal.header_bg,
            fg=self.pal.accent,
        ).pack(anchor="w")
        tk.Label(
            brand,
            text=f"v{VERSION_NAME}  •  Fallout 76 Mod & BA2 Suite",
            font=("Segoe UI Semibold", 9),
            bg=self.pal.header_bg,
            fg=self.pal.header_fg,
        ).pack(anchor="w", pady=(1, 0))
        tk.Label(
            brand,
            text="Steam  •  Game Pass  •  PTS  •  Linux Proton / Vulkan",
            font=("Segoe UI", 8),
            bg=self.pal.header_bg,
            fg=self.pal.fg_muted,
        ).pack(anchor="w", pady=(4, 0))

        self.status_var = tk.StringVar(value="Starting up...")
        tk.Label(
            inner,
            textvariable=self.status_var,
            font=("Segoe UI", 9),
            bg=self.pal.header_bg,
            fg=self.pal.fg_muted,
            anchor="w",
        ).pack(fill=tk.X, pady=(26, 6))

        style = ttk.Style(self.win)
        try:
            style.configure(
                "Splash.Horizontal.TProgressbar",
                background=self.pal.accent,
                troughcolor=self.pal.pill_bg,
                bordercolor=self.pal.border,
            )
            bar_style = "Splash.Horizontal.TProgressbar"
        except tk.TclError:
            bar_style = "Horizontal.TProgressbar"

        self.progress = ttk.Progressbar(inner, mode="determinate", maximum=100, style=bar_style)
        self.progress.pack(fill=tk.X)
        self.win.update()

    def update(self, message: str, percent: float) -> None:
        self.status_var.set(message)
        self.progress.configure(value=max(0.0, min(100.0, percent)))
        self.win.update()

    def close(self) -> None:
        try:
            self.win.destroy()
        except tk.TclError:
            pass
