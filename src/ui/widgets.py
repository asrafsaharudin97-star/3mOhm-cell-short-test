# =====================================================================
# FILE: ui/widgets.py
# Reusable Tkinter UI widgets (ToolTip)
# =====================================================================
import tkinter as tk


class ToolTip:
    """Lightweight hover tooltip with delay, screen-edge clamping, and clean dismissal."""
    def __init__(self, widget, text, delay_ms=400):
        self.widget = widget
        self.text = text
        self.delay_ms = delay_ms
        self._after_id = None
        self._tip_win = None
        widget.bind("<Enter>", self._schedule, add="+")
        widget.bind("<Leave>", self._hide, add="+")
        widget.bind("<ButtonPress>", self._hide, add="+")
        widget.bind("<Destroy>", self._hide, add="+")

    def _schedule(self, _evt=None):
        self._cancel()
        self._after_id = self.widget.after(self.delay_ms, self._show)

    def _cancel(self):
        if self._after_id is not None:
            try:
                self.widget.after_cancel(self._after_id)
            except Exception:
                pass
            self._after_id = None

    def _show(self):
        if self._tip_win is not None or not self.widget.winfo_exists():
            return
        win = tk.Toplevel(self.widget)
        win.wm_overrideredirect(True)
        tip_text = self.text() if callable(self.text) else self.text
        lbl = tk.Label(
            win, text=tip_text, justify=tk.LEFT, wraplength=320,
            bg="#fffbe6", fg="#212529", font=("Segoe UI", 8),
            relief=tk.SOLID, bd=1, padx=6, pady=4,
            highlightbackground="#868e96", highlightthickness=1
        )
        lbl.pack()
        win.update_idletasks()

        w, h = win.winfo_reqwidth(), win.winfo_reqheight()
        sw, sh = win.winfo_screenwidth(), win.winfo_screenheight()
        # Reserve space for the Windows taskbar (~48px) and parent window bottom edge
        max_bottom = sh - 56
        try:
            top = self.widget.winfo_toplevel()
            top_bottom = top.winfo_rooty() + top.winfo_height() - 8
            if top_bottom < max_bottom:
                max_bottom = top_bottom
        except Exception:
            pass
        x = self.widget.winfo_rootx() + 14
        y = self.widget.winfo_rooty() + self.widget.winfo_height() + 6
        if x + w > sw - 8:
            x = max(8, sw - w - 8)
        if y + h > max_bottom:
            y = self.widget.winfo_rooty() - h - 6
        if y < 8:
            y = 8
        elif y + h > sh - 56:
            y = max(8, sh - 56 - h)
        try:
            win.wm_attributes("-topmost", True)
        except Exception:
            pass
        win.wm_geometry(f"+{x}+{y}")
        self._tip_win = win

    def _hide(self, _evt=None):
        self._cancel()
        if self._tip_win is not None:
            try:
                self._tip_win.destroy()
            except Exception:
                pass
            self._tip_win = None
