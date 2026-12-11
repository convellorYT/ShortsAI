# -*- coding: utf-8 -*-
"""Editor sencillo de estilo de subtítulos para ShortsAI."""
import json
import sys
from pathlib import Path
import tkinter as tk
from tkinter import ttk, colorchooser

APP_DIR = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
CONFIG_PATH = APP_DIR / "config_subtitulos.json"

DEFAULTS = {
    "font": "Arial",
    "size": 68,
    "text_color": "#FFFFFF",
    "highlight_color": "#FFFF00",
    "outline_color": "#000000",
    "outline": 5,
    "shadow": 2,
    "position": "Centro inferior",
    "background": "Sin fondo",
    "animation": "Palabra por palabra",
    "bold": True,
    "preset": "Gaming"
}

PRESETS = {
    "Gaming": dict(DEFAULTS),
    "MrBeast": {**DEFAULTS, "font": "Arial", "size": 78, "outline": 7, "shadow": 3, "position": "Centro"},
    "Cinemático": {**DEFAULTS, "size": 48, "highlight_color": "#FFFFFF", "outline": 2, "shadow": 1, "position": "Inferior", "animation": "Frase completa"},
    "Minimalista": {**DEFAULTS, "size": 52, "highlight_color": "#FFFFFF", "outline": 1, "shadow": 0, "position": "Inferior", "bold": False, "animation": "Frase completa"}
}


def load_settings():
    try:
        data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        return {**DEFAULTS, **data}
    except Exception:
        return dict(DEFAULTS)


def save_settings(settings):
    CONFIG_PATH.write_text(json.dumps(settings, ensure_ascii=False, indent=2), encoding="utf-8")


class SubtitleEditor:
    def __init__(self, parent, initial=None):
        self.result = None
        self.settings = {**DEFAULTS, **(initial or load_settings())}
        self.window = tk.Toplevel(parent)
        self.window.title("Editor de subtítulos")
        self.window.geometry("560x650")
        self.window.transient(parent)
        self.window.grab_set()
        self.vars = {}
        self._build()

    def _build(self):
        root = ttk.Frame(self.window, padding=16)
        root.pack(fill="both", expand=True)
        ttk.Label(root, text="Estilo de subtítulos", font=("Segoe UI", 17, "bold")).pack(anchor="w")
        form = ttk.Frame(root)
        form.pack(fill="x", pady=10)

        def combo(label, key, values):
            row = ttk.Frame(form); row.pack(fill="x", pady=4)
            ttk.Label(row, text=label, width=20).pack(side="left")
            var = tk.StringVar(value=str(self.settings[key])); self.vars[key] = var
            ttk.Combobox(row, textvariable=var, values=values, state="readonly").pack(side="left", fill="x", expand=True)

        def spin(label, key, low, high):
            row = ttk.Frame(form); row.pack(fill="x", pady=4)
            ttk.Label(row, text=label, width=20).pack(side="left")
            var = tk.IntVar(value=int(self.settings[key])); self.vars[key] = var
            ttk.Spinbox(row, textvariable=var, from_=low, to=high, width=8).pack(side="left")

        def color(label, key):
            row = ttk.Frame(form); row.pack(fill="x", pady=4)
            ttk.Label(row, text=label, width=20).pack(side="left")
            var = tk.StringVar(value=self.settings[key]); self.vars[key] = var
            sample = tk.Label(row, textvariable=var, width=12, relief="sunken", bg=var.get())
            sample.pack(side="left")
            def choose():
                chosen = colorchooser.askcolor(color=var.get(), parent=self.window)[1]
                if chosen:
                    var.set(chosen.upper()); sample.configure(bg=chosen)
            ttk.Button(row, text="Elegir...", command=choose).pack(side="left", padx=8)

        combo("Preajuste", "preset", list(PRESETS))
        self.vars["preset"].trace_add("write", self._apply_preset)
        combo("Fuente", "font", ["Arial", "Segoe UI", "Impact", "Verdana", "Tahoma"])
        spin("Tamaño", "size", 20, 120)
        color("Color del texto", "text_color")
        color("Color resaltado", "highlight_color")
        color("Color del contorno", "outline_color")
        spin("Grosor del contorno", "outline", 0, 12)
        spin("Sombra", "shadow", 0, 10)
        combo("Posición", "position", ["Superior", "Centro", "Centro inferior", "Inferior"])
        combo("Fondo", "background", ["Sin fondo", "Caja translúcida"])
        combo("Animación", "animation", ["Palabra por palabra", "Frase completa", "Sin animación"])
        bold = tk.BooleanVar(value=bool(self.settings["bold"])); self.vars["bold"] = bold
        ttk.Checkbutton(form, text="Negrita", variable=bold).pack(anchor="w", pady=5)

        ttk.Label(root, text="Vista previa aproximada", font=("Segoe UI", 10, "bold")).pack(anchor="w", pady=(12, 4))
        preview = tk.Label(root, text="¡ESTO ES UN SHORT!", font=("Arial", 22, "bold"),
                           fg=self.settings["highlight_color"], bg="#333333", padx=12, pady=22)
        preview.pack(fill="x")
        def update_preview(*_):
            preview.configure(font=(self.vars["font"].get(), max(12, int(self.vars["size"].get()) // 2),
                                    "bold" if self.vars["bold"].get() else "normal"),
                              fg=self.vars["highlight_color"].get())
        for key in ("font", "size", "bold", "highlight_color"):
            self.vars[key].trace_add("write", update_preview)

        buttons = ttk.Frame(root); buttons.pack(fill="x", pady=16)
        ttk.Button(buttons, text="Cancelar", command=self.window.destroy).pack(side="right")
        ttk.Button(buttons, text="Guardar estilo", command=self._save).pack(side="right", padx=8)

    def _apply_preset(self, *_):
        name = self.vars["preset"].get()
        preset = PRESETS.get(name)
        if not preset:
            return
        for key, value in preset.items():
            if key in self.vars and key != "preset":
                try:
                    self.vars[key].set(value)
                except tk.TclError:
                    pass

    def _save(self):
        self.result = {key: var.get() for key, var in self.vars.items()}
        save_settings(self.result)
        self.window.destroy()


def open_editor(parent, initial=None):
    dialog = SubtitleEditor(parent, initial)
    parent.wait_window(dialog.window)
    return dialog.result
