# =====================================================================
# FILE: ui/dialog_chamber.py
# Admin-Only ESPEC Temperature Chamber Diagnostic Dialog
# =====================================================================
import threading
from datetime import datetime
import tkinter as tk
from tkinter import ttk, messagebox, scrolledtext
from src import config


def open_chamber_diagnostic_dialog(app):
    """Admin-gated modal diagnostic dialog to test ONLY the ESPEC temperature chamber."""
    if getattr(app, "_chamber_diag_win", None) is not None and app._chamber_diag_win.winfo_exists():
        app._chamber_diag_win.lift()
        return app._chamber_diag_win

    from src.drivers.hardware_real import RealHardware
    from src.drivers.hardware_sim import SimulatedHardware

    is_real = config.is_real_hardware_mode(app.var_mode.get())
    hw = RealHardware() if is_real else SimulatedHardware()
    mode_tag = "REAL HARDWARE" if is_real else "SIMULATION"

    win = tk.Toplevel(app.root)
    win.title(f"Test Chamber Only — ESPEC Diagnostic ({mode_tag})")
    win.resizable(False, False)
    win.transient(app.root)
    win.grab_set()
    app._chamber_diag_win = win

    poll_stop = threading.Event()
    state = {"connected": False, "started": False, "poll_thread": None, "closing": False}
    io_lock = threading.Lock()

    frm = ttk.Frame(win, padding=12)
    frm.pack(fill=tk.BOTH, expand=True)

    tk.Label(
        frm,
        text=f"ISOLATED ESPEC CHAMBER DIAGNOSTIC [{mode_tag}] — PSU, Datalogger & Scope NOT initialized",
        font=("Segoe UI", 9, "bold"),
        bg="#e7f5ff" if is_real else "#fff3bf",
        fg="#1864ab" if is_real else "#d9480f",
        padx=8, pady=5, relief=tk.GROOVE,
    ).pack(fill=tk.X, pady=(0, 8))

    # --- CONNECTION ---
    conn_box = ttk.LabelFrame(frm, text="1. Chamber Connection", padding=8)
    conn_box.pack(fill=tk.X, pady=(0, 6))

    ttk.Label(conn_box, text="Chamber VISA Address:").grid(row=0, column=0, sticky="w", pady=2)
    v_addr = tk.StringVar(value=app.var_ch_gpib.get().strip() or config.DEFAULT_CHAMBER_GPIB)
    ent_addr = ttk.Entry(conn_box, textvariable=v_addr, width=28)
    ent_addr.grid(row=0, column=1, padx=(8, 8), pady=2, sticky="ew")
    btn_connect = ttk.Button(conn_box, text="Connect & Read Temp")
    btn_connect.grid(row=0, column=2, pady=2)

    v_id = tk.StringVar(value="ID / Status: Not connected")
    v_temp = tk.StringVar(value="Live Temp: -- °C")
    ttk.Label(conn_box, textvariable=v_id, foreground="#495057").grid(
        row=1, column=0, columnspan=3, sticky="w", pady=(4, 1)
    )
    tk.Label(conn_box, textvariable=v_temp, font=("Consolas", 12, "bold"), fg="#1971c2").grid(
        row=2, column=0, columnspan=3, sticky="w", pady=(2, 0)
    )

    # --- ACTIVE CONTROL ---
    ctrl_box = ttk.LabelFrame(frm, text="2. Active Temperature Control (Optional)", padding=8)
    ctrl_box.pack(fill=tk.X, pady=(0, 6))

    ttk.Label(ctrl_box, text="Setpoint (°C):").grid(row=0, column=0, sticky="w", pady=2)
    v_sp = tk.StringVar(value="35.0")
    ent_sp = ttk.Entry(ctrl_box, textvariable=v_sp, width=10)
    ent_sp.grid(row=0, column=1, padx=(8, 10), pady=2, sticky="w")
    btn_run = tk.Button(
        ctrl_box, text="Start Chamber (RUN)", bg="#2b8a3e", fg="white",
        font=("Segoe UI", 8, "bold"), padx=10, pady=3,
    )
    btn_run.grid(row=0, column=2, padx=(0, 6), pady=2)
    btn_stop = tk.Button(
        ctrl_box, text="Stop (STANDBY)", bg="#c92a2a", fg="white",
        font=("Segoe UI", 8, "bold"), padx=10, pady=3,
    )
    btn_stop.grid(row=0, column=3, pady=2)

    # --- DIAGNOSTIC LOG ---
    log_box = ttk.LabelFrame(frm, text="Diagnostic Log", padding=6)
    log_box.pack(fill=tk.BOTH, expand=True, pady=(0, 8))
    txt_log = scrolledtext.ScrolledText(log_box, width=68, height=10, font=("Consolas", 9), state=tk.DISABLED)
    txt_log.pack(fill=tk.BOTH, expand=True)

    def _ui_log(msg):
        ts = datetime.now().strftime("%H:%M:%S")
        line = f"[{ts}] {msg}"

        def _append():
            if not win.winfo_exists():
                return
            txt_log.config(state=tk.NORMAL)
            txt_log.insert(tk.END, line + "\n")
            txt_log.see(tk.END)
            txt_log.config(state=tk.DISABLED)
            app._append_log(f"[CHAMBER DIAG] {msg}")

        if win.winfo_exists():
            win.after(0, _append)

    def _set_temp_display(temp_c, raw_temp, status_resp):
        def _upd():
            if not win.winfo_exists():
                return
            t_str = f"{temp_c:.2f} °C" if temp_c is not None else f"raw='{raw_temp}'"
            v_temp.set(f"Live Temp: {t_str}   |   Status: {status_resp or '--'}")

        if win.winfo_exists():
            win.after(0, _upd)

    def _stop_polling():
        poll_stop.set()
        t = state.get("poll_thread")
        if t is not None and t.is_alive() and t is not threading.current_thread():
            t.join(timeout=1.0)
        state["poll_thread"] = None

    def _on_connect():
        addr = v_addr.get().strip()
        if not addr:
            messagebox.showerror("Input Error", "Please enter a Chamber VISA address.", parent=win)
            return

        def _worker():
            _ui_log(f"Connecting to ESPEC chamber at '{addr}'...")
            try:
                with io_lock:
                    info = hw.connect_chamber_only(addr)
                state["connected"] = True
                if win.winfo_exists():
                    win.after(0, lambda: v_id.set(f"ID / Status ({info['id_cmd']}): {info['id_resp']}"))
                _set_temp_display(info["temp_c"], info["raw_temp"], info["status_resp"])
                t_msg = f"{info['temp_c']:.2f} °C" if info["temp_c"] is not None else info["raw_temp"]
                _ui_log(f"[PASS] Connected: {info['id_resp']} | Live Temp: {t_msg}")
            except Exception as exc:
                state["connected"] = False
                _ui_log(f"[FAIL] Connect failed ({addr}): {exc}")

        threading.Thread(target=_worker, daemon=True).start()

    def _on_run():
        try:
            sp = float(v_sp.get().strip())
        except ValueError:
            messagebox.showerror("Input Error", "Setpoint must be a numeric temperature (°C).", parent=win)
            return
        addr = v_addr.get().strip() or config.DEFAULT_CHAMBER_GPIB

        def _worker():
            _stop_polling()
            try:
                with io_lock:
                    if not state["connected"]:
                        info = hw.connect_chamber_only(addr)
                        state["connected"] = True
                        if win.winfo_exists():
                            win.after(0, lambda: v_id.set(f"ID / Status ({info['id_cmd']}): {info['id_resp']}"))
                    hw.set_chamber_temp(sp)
                    state["started"] = True
                _ui_log(f"[PASS] Chamber RUN started -> Setpoint {sp:.1f} °C (MODE,CONSTANT). Polling every 2s...")
                poll_stop.clear()

                def _poll_loop():
                    while not poll_stop.is_set() and not state["closing"]:
                        try:
                            with io_lock:
                                if not state["connected"]:
                                    break
                                st = hw.read_chamber_status()
                            _set_temp_display(st["temp_c"], st["raw_temp"], st["status_resp"])
                            t_str = f"{st['temp_c']:.2f} °C" if st["temp_c"] is not None else st["raw_temp"]
                            _ui_log(f"Poll -> Live Temp: {t_str} | Status: {st['status_resp']}")
                        except Exception as p_exc:
                            _ui_log(f"[FAIL] Poll error: {p_exc}")
                            break
                        poll_stop.wait(timeout=2.0)

                pt = threading.Thread(target=_poll_loop, daemon=True)
                state["poll_thread"] = pt
                pt.start()
            except Exception as exc:
                _ui_log(f"[FAIL] Start Chamber failed: {exc}")

        threading.Thread(target=_worker, daemon=True).start()

    def _on_stop():
        def _worker():
            _stop_polling()
            if not state["connected"]:
                _ui_log("Chamber is not connected.")
                return
            try:
                with io_lock:
                    hw.stop_chamber()
                    state["started"] = False
                    st = hw.read_chamber_status()
                _set_temp_display(st["temp_c"], st["raw_temp"], st["status_resp"])
                _ui_log(f"[PASS] STANDBY command sent -> Readback status: {st['status_resp']}")
            except Exception as exc:
                _ui_log(f"[FAIL] Stop (STANDBY) failed: {exc}")

        threading.Thread(target=_worker, daemon=True).start()

    def _on_close():
        if state["closing"]:
            return
        state["closing"] = True
        _stop_polling()
        try:
            with io_lock:
                st_resp = hw.close_chamber_only()
            if state["connected"] or state["started"]:
                app._append_log(
                    f"[CHAMBER DIAG] Dialog closed safely — STANDBY sent (Readback: '{st_resp or 'closed'}')."
                )
        except Exception as exc:
            app._append_log(f"[CHAMBER DIAG] Warning during safe close: {exc}")
        state["connected"] = False
        state["started"] = False
        app._chamber_diag_win = None
        if win.winfo_exists():
            win.destroy()

    btn_connect.config(command=_on_connect)
    btn_run.config(command=_on_run)
    btn_stop.config(command=_on_stop)

    ttk.Button(frm, text="Close (Safe Standby)", command=_on_close).pack(anchor="e")

    win.protocol("WM_DELETE_WINDOW", _on_close)
    win._diag_hw = hw
    win._diag_state = state
    win._diag_close = _on_close
    win._diag_connect = _on_connect
    win._diag_run = _on_run
    win._diag_stop = _on_stop
    return win
