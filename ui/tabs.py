# =====================================================================
# FILE: ui/tabs.py
# Embedded Notebook Tabs: About & Help / Guide
# =====================================================================
import tkinter as tk
from tkinter import ttk
import config
from ui.dialogs import get_operator_guide_text


def build_about_tab(app, parent):
    outer = ttk.Frame(parent)
    outer.place(relx=0.5, rely=0.45, anchor="center")

    card = tk.Frame(outer, bg="#ffffff", bd=1, relief=tk.SOLID, padx=36, pady=28)
    card.pack()

    tk.Label(
        card,
        text="Battery/Cell 3mOhm Short Test",
        font=("Segoe UI", 16, "bold"),
        bg="#ffffff",
        fg="#1864ab",
    ).grid(row=0, column=0, columnspan=2, pady=(0, 14))

    ttk.Separator(card, orient=tk.HORIZONTAL).grid(
        row=1, column=0, columnspan=2, sticky="ew", pady=(0, 14)
    )

    meta_rows = [
        ("Version:", config.APP_VERSION),
        ("Developed by:", "Muhammad Asraf"),
        ("Role / Dept:", "Safety Eng, PSRC"),
    ]
    for idx, (label_txt, val_txt) in enumerate(meta_rows, start=2):
        tk.Label(
            card,
            text=label_txt,
            font=("Segoe UI", 10, "bold"),
            bg="#ffffff",
            fg="#495057",
            anchor="e",
        ).grid(row=idx, column=0, sticky="e", padx=(0, 14), pady=5)
        tk.Label(
            card,
            text=val_txt,
            font=("Segoe UI", 10),
            bg="#ffffff",
            fg="#212529",
            anchor="w",
        ).grid(row=idx, column=1, sticky="w", pady=5)


def build_help_tab(app, parent):
    outer = ttk.Frame(parent, padding=24)
    outer.pack(fill=tk.BOTH, expand=True)

    card = tk.Frame(outer, bg="#ffffff", bd=1, relief=tk.SOLID, padx=36, pady=28)
    card.pack(fill=tk.BOTH, expand=True)

    tk.Label(
        card,
        text="Operator Guide & Safety Reference",
        font=("Segoe UI", 16, "bold"),
        bg="#ffffff",
        fg="#1864ab",
        anchor="w",
    ).pack(fill=tk.X, pady=(0, 14))

    ttk.Separator(card, orient=tk.HORIZONTAL).pack(fill=tk.X, pady=(0, 14))

    body = tk.Frame(card, bg="#ffffff")
    body.pack(fill=tk.BOTH, expand=True)

    vbar = ttk.Scrollbar(body, orient=tk.VERTICAL)
    vbar.pack(side=tk.RIGHT, fill=tk.Y)

    app.txt_help_guide = tk.Text(
        body,
        wrap=tk.WORD,
        font=("Segoe UI", 10),
        bg="#ffffff",
        fg="#212529",
        relief=tk.FLAT,
        padx=8,
        pady=6,
        yscrollcommand=vbar.set,
    )
    app.txt_help_guide.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
    vbar.config(command=app.txt_help_guide.yview)
    app.txt_help_guide.insert(tk.END, get_operator_guide_text())
    app.txt_help_guide.config(state=tk.DISABLED)

    def _on_help_wheel(event):
        app.txt_help_guide.yview_scroll(int(-1 * (event.delta / 120)), "units")
        return "break"

    app.txt_help_guide.bind("<MouseWheel>", _on_help_wheel)

