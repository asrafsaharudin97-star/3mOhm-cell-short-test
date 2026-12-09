# =====================================================================
# FILE: ui/dialog_safety.py
# Pre-Test Safety Gate, Resistance Verification & Admin Login Dialogs
# =====================================================================
import hashlib
import hmac
import tkinter as tk
from tkinter import ttk, messagebox
from src import config


def show_pretest_verification_dialog(
    app, sample_id, mode_str, use_chamber, target_temp, soak_min, pre_short_delay_s, mosfet_v
):
    """Upfront mandatory 3-checkbox safety verification modal triggered before test_engine starts."""
    dlg = tk.Toplevel(app.root)
    dlg.title("Mandatory Pre-Test Safety Verification")
    dlg.transient(app.root)
    dlg.grab_set()
    dlg.resizable(False, False)

    confirmed = {"ok": False}

    outer = ttk.Frame(dlg, padding=16)
    outer.pack(fill=tk.BOTH, expand=True)

    tk.Label(
        outer,
        text="MANDATORY PRE-TEST SAFETY VERIFICATION",
        font=("Segoe UI", 11, "bold"),
        fg="#a61e4d",
    ).pack(anchor="w")

    flow_desc = (
        f"Ramping ({target_temp:.1f}°C) -> Soaking ({soak_min:.1f} min) -> "
        f"Pre-Short ({pre_short_delay_s:.1f}s) -> Short Circuit ({mosfet_v:.1f}V)"
        if use_chamber
        else f"Ambient Direct -> Pre-Short ({pre_short_delay_s:.1f}s) -> Short Circuit ({mosfet_v:.1f}V)"
    )
    summary_txt = (
        f"Sample ID: {sample_id}  |  Mode: {mode_str}\n"
        f"Automated Sequence: {flow_desc}\n"
        "Once confirmed, the sequence runs automatically through Short Circuit activation with no further prompts."
    )
    tk.Label(
        outer,
        text=summary_txt,
        justify=tk.LEFT,
        bg="#fff3bf",
        fg="#5c3c00",
        font=("Segoe UI", 9),
        padx=10,
        pady=8,
        relief=tk.SOLID,
        bd=1,
        wraplength=520,
    ).pack(fill=tk.X, pady=(8, 12))

    chk_vars = [tk.BooleanVar(value=False) for _ in range(3)]
    chk_texts = [
        "1. Cell / battery sample is properly mounted inside the safety enclosure and thermocouples (Channel 1 & Channel 2) are securely attached.",
        "2. High-current 3mOhm short-circuit loop, shunt resistor (Channel 4), voltage sense leads (Channel 3), and MOSFET SSR wiring are verified.",
        "3. Safety perimeter is clear, fire/thermal precautions are in place, and I authorize automatic transition into short-circuit activation.",
    ]

    chk_frame = ttk.Frame(outer)
    chk_frame.pack(fill=tk.X, pady=(0, 14))

    btn_row = ttk.Frame(outer)
    btn_row.pack(fill=tk.X)

    def _on_cancel():
        confirmed["ok"] = False
        dlg.destroy()

    def _on_confirm():
        if not all(v.get() for v in chk_vars):
            return
        confirmed["ok"] = True
        dlg.destroy()

    btn_confirm = tk.Button(
        btn_row,
        text="CONFIRM & START TEST",
        font=("Segoe UI", 10, "bold"),
        bg="#2b8a3e",
        fg="white",
        activebackground="#237032",
        activeforeground="white",
        state=tk.DISABLED,
        padx=14,
        pady=6,
        command=_on_confirm,
    )
    btn_confirm.pack(side=tk.RIGHT)
    ttk.Button(btn_row, text="Cancel", command=_on_cancel).pack(side=tk.RIGHT, padx=(0, 8))

    def _update_confirm_state(*_args):
        all_checked = all(v.get() for v in chk_vars)
        btn_confirm.config(state=tk.NORMAL if all_checked else tk.DISABLED)

    for var, txt in zip(chk_vars, chk_texts):
        cb = tk.Checkbutton(
            chk_frame,
            text=txt,
            variable=var,
            command=_update_confirm_state,
            anchor="w",
            justify=tk.LEFT,
            wraplength=510,
            font=("Segoe UI", 9),
        )
        cb.pack(fill=tk.X, anchor="w", pady=4)

    dlg.protocol("WM_DELETE_WINDOW", _on_cancel)
    dlg.update_idletasks()
    x = app.root.winfo_rootx() + max(0, (app.root.winfo_width() - dlg.winfo_width()) // 2)
    y = app.root.winfo_rooty() + max(0, (app.root.winfo_height() - dlg.winfo_height()) // 2)
    dlg.geometry(f"+{x}+{y}")
    app.root.wait_window(dlg)
    return confirmed["ok"]


def show_resistance_verification_dialog(
    app, sample_id, mode_str, mosfet_v, inj_current_a, inj_volt_limit
):
    """Mandatory 3-checkbox safety verification modal for Dual-PSU < 3mOhm Loop Resistance Check."""
    dlg = tk.Toplevel(app.root)
    dlg.title("Mandatory Resistance Check Safety Verification")
    dlg.transient(app.root)
    dlg.grab_set()
    dlg.resizable(False, False)

    confirmed = {"ok": False}

    outer = ttk.Frame(dlg, padding=16)
    outer.pack(fill=tk.BOTH, expand=True)

    tk.Label(
        outer,
        text="MANDATORY LOOP RESISTANCE CHECK SAFETY VERIFICATION",
        font=("Segoe UI", 11, "bold"),
        fg="#1864ab",
    ).pack(anchor="w")

    summary_txt = (
        f"Fixture / Sample ID: {sample_id}  |  Mode: {mode_str}\n"
        f"Zero-Arcing Sequence: MOSFET ON ({mosfet_v:.1f}V) -> Injection PSU ON ({inj_current_a:.1f}A, Limit {inj_volt_limit:.1f}V) -> "
        f"{config.VERIFY_RES_SAMPLES} Samples -> Injection PSU OFF -> MOSFET OFF\n"
        f"Report Subfolder: <Save Folder>/{config.RESISTANCE_SUBFOLDER}/"
    )
    tk.Label(
        outer,
        text=summary_txt,
        justify=tk.LEFT,
        bg="#e7f5ff",
        fg="#1864ab",
        font=("Segoe UI", 9),
        padx=10,
        pady=8,
        relief=tk.SOLID,
        bd=1,
        wraplength=540,
    ).pack(fill=tk.X, pady=(8, 12))

    chk_vars = [tk.BooleanVar(value=False) for _ in range(3)]
    chk_texts = [
        "1. NO battery or cell is mounted in the test fixture (terminals are isolated for empty-loop 4-wire resistance verification only).",
        f"2. Constant-current Injection PSU ({inj_current_a:.1f}A / {inj_volt_limit:.1f}V limit) and Datalogger Channel 3 voltage-sense leads are securely connected across the 3mOhm loop.",
        f"3. High-current 3mOhm loop, shunt resistor (Channel 4), and MOSFET SSR ({mosfet_v:.1f}V) wiring are verified, and I authorize automated dual-PSU energizing.",
    ]

    chk_frame = ttk.Frame(outer)
    chk_frame.pack(fill=tk.X, pady=(0, 14))

    btn_row = ttk.Frame(outer)
    btn_row.pack(fill=tk.X)

    def _on_cancel():
        confirmed["ok"] = False
        dlg.destroy()

    def _on_confirm():
        if not all(v.get() for v in chk_vars):
            return
        confirmed["ok"] = True
        dlg.destroy()

    btn_confirm = tk.Button(
        btn_row,
        text="CONFIRM & START RESISTANCE CHECK",
        font=("Segoe UI", 10, "bold"),
        bg="#1864ab",
        fg="white",
        activebackground="#14528c",
        activeforeground="white",
        state=tk.DISABLED,
        padx=14,
        pady=6,
        command=_on_confirm,
    )
    btn_confirm.pack(side=tk.RIGHT)
    ttk.Button(btn_row, text="Cancel", command=_on_cancel).pack(side=tk.RIGHT, padx=(0, 8))

    def _update_confirm_state(*_args):
        all_checked = all(v.get() for v in chk_vars)
        btn_confirm.config(state=tk.NORMAL if all_checked else tk.DISABLED)

    for var, txt in zip(chk_vars, chk_texts):
        cb = tk.Checkbutton(
            chk_frame,
            text=txt,
            variable=var,
            command=_update_confirm_state,
            anchor="w",
            justify=tk.LEFT,
            wraplength=530,
            font=("Segoe UI", 9),
        )
        cb.pack(fill=tk.X, anchor="w", pady=4)

    dlg.protocol("WM_DELETE_WINDOW", _on_cancel)
    dlg.update_idletasks()
    x = app.root.winfo_rootx() + max(0, (app.root.winfo_width() - dlg.winfo_width()) // 2)
    y = app.root.winfo_rooty() + max(0, (app.root.winfo_height() - dlg.winfo_height()) // 2)
    dlg.geometry(f"+{x}+{y}")
    app.root.wait_window(dlg)
    return confirmed["ok"]


def show_admin_login_dialog(app):
    """Modal Admin Login dialog comparing SHA-256 digests with hmac.compare_digest."""
    dlg = tk.Toplevel(app.root)
    dlg.title("Admin Login")
    dlg.transient(app.root)
    dlg.grab_set()
    dlg.resizable(False, False)

    result = {"ok": False}

    outer = ttk.Frame(dlg, padding=16)
    outer.pack(fill=tk.BOTH, expand=True)

    tk.Label(
        outer,
        text="ADMIN LOGIN — UNLOCK SIMULATION MODE",
        font=("Segoe UI", 10, "bold"),
        fg="#1864ab",
    ).grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 10))

    ttk.Label(outer, text="Admin ID:").grid(row=1, column=0, sticky="w", pady=4)
    v_id = tk.StringVar()
    ent_id = ttk.Entry(outer, textvariable=v_id, width=26)
    ent_id.grid(row=1, column=1, padx=(8, 0), pady=4, sticky="ew")

    ttk.Label(outer, text="Password:").grid(row=2, column=0, sticky="w", pady=4)
    v_pw = tk.StringVar()
    ent_pw = ttk.Entry(outer, textvariable=v_pw, width=26, show="*")
    ent_pw.grid(row=2, column=1, padx=(8, 0), pady=4, sticky="ew")

    def _on_cancel():
        result["ok"] = False
        dlg.destroy()

    def _on_login(_evt=None):
        id_digest = hashlib.sha256(v_id.get().strip().encode("utf-8")).hexdigest()
        pw_digest = hashlib.sha256(v_pw.get().encode("utf-8")).hexdigest()
        id_ok = hmac.compare_digest(id_digest, config.ADMIN_ID_HASH)
        pw_ok = hmac.compare_digest(pw_digest, config.ADMIN_PASS_HASH)
        if id_ok and pw_ok:
            result["ok"] = True
            dlg.destroy()
        else:
            v_pw.set("")
            messagebox.showerror("Admin Login Failed", "Invalid Admin ID or Password.", parent=dlg)
            ent_pw.focus_set()

    btn_row = ttk.Frame(outer)
    btn_row.grid(row=3, column=0, columnspan=2, sticky="ew", pady=(12, 0))
    ttk.Button(btn_row, text="Login", command=_on_login).pack(side=tk.RIGHT)
    ttk.Button(btn_row, text="Cancel", command=_on_cancel).pack(side=tk.RIGHT, padx=(0, 6))

    ent_id.bind("<Return>", _on_login)
    ent_pw.bind("<Return>", _on_login)
    dlg.protocol("WM_DELETE_WINDOW", _on_cancel)
    dlg.update_idletasks()
    x = app.root.winfo_rootx() + max(0, (app.root.winfo_width() - dlg.winfo_width()) // 2)
    y = app.root.winfo_rooty() + max(0, (app.root.winfo_height() - dlg.winfo_height()) // 2)
    dlg.geometry(f"+{x}+{y}")
    ent_id.focus_set()
    app.root.wait_window(dlg)
    return result["ok"]

