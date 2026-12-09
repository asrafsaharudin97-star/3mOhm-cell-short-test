# =====================================================================
# FILE: ui/dialog_scope.py
# Oscilloscope Setup Dialog
# =====================================================================
import threading
import tkinter as tk
from tkinter import ttk, messagebox
from src import config
from src.drivers.hardware_real import RealHardware
from src.drivers.hardware_sim import SimulatedHardware
from src.ui.widgets import ToolTip

_SHORT_ROLES = {1: "Voltage", 2: "Shunt", 3: "Aux", 4: "Aux"}
_PROBE_CHOICES = [("1X", 1), ("10X", 10)]


def _parse_probe_val(text):
    s = str(text or "").strip().upper()
    if s.startswith("100"):
        return 100
    if s.startswith("10"):
        return 10
    return 1


def open_scope_setup_dialog(app):
    if app._scope_win is not None and app._scope_win.winfo_exists():
        app._scope_win.lift()
        return

    win = tk.Toplevel(app.root)
    init_sc_short = config.get_scope_short_name(app.var_scope_profile.get())
    win.title(f"Configure Oscilloscope — {init_sc_short}")
    win.resizable(False, False)
    win.transient(app.root)
    app._scope_win = win

    frm = ttk.Frame(win, padding=10)
    frm.pack(fill=tk.BOTH, expand=True)

    cur = config.normalize_scope_config(app.scope_cfg)
    probe_labels = [lbl for lbl, _ in _PROBE_CHOICES]
    val_to_probe = {val: lbl for lbl, val in _PROBE_CHOICES}
    slope_labels = list(config.SCOPE_TRIGGER_SLOPES.keys())
    bw_labels = list(config.SCOPE_BW_LIMIT_OPTIONS)
    acq_labels = list(config.SCOPE_ACQUIRE_MODES.keys())

    v_tb = tk.StringVar(value=config.format_timebase(cur["timebase_s"]))
    v_pos = tk.StringVar(value=config.format_time_offset(cur.get("trigger_position_s", 0.0)))
    v_acq = tk.StringVar(value=cur.get("acquisition_mode", "Normal"))
    v_trig_src = tk.StringVar(value=f"CH{cur['trigger_source']}")
    v_trig_slope = tk.StringVar(value=cur["trigger_slope"])
    v_trig_lvl = tk.StringVar(value=f"{cur['trigger_level_v']:g}")
    v_trig_info = tk.StringVar(value="")

    # --- MODEL HEADER (COMPACT SINGLE LINE) ---
    hdr_row = ttk.Frame(frm)
    hdr_row.pack(fill=tk.X, pady=(0, 6))
    ttk.Label(hdr_row, text="Model:").pack(side=tk.LEFT)
    ttk.Label(
        hdr_row, textvariable=app.var_scope_profile,
        font=("Segoe UI", 9, "bold"), foreground="#212529"
    ).pack(side=tk.LEFT, padx=(6, 0))

    # --- TIMEBASE & ACQUIRE ---
    hz_box = ttk.LabelFrame(frm, text="Timebase & Acquire", padding=(8, 6))
    hz_box.pack(fill=tk.X, pady=(0, 6))
    ttk.Label(hz_box, text="Scale:").grid(row=0, column=0, sticky="w", pady=2)
    cmb_tb = ttk.Combobox(hz_box, textvariable=v_tb, values=config.SCOPE_TIMEBASE_PRESETS, width=11)
    cmb_tb.grid(row=0, column=1, padx=(4, 12), pady=2, sticky="w")
    ToolTip(cmb_tb, "Horizontal Scale per division (us/div, ms/div, s/div or seconds).")

    ttk.Label(hz_box, text="Delay:").grid(row=0, column=2, sticky="w", pady=2)
    ent_pos = ttk.Entry(hz_box, textvariable=v_pos, width=9)
    ent_pos.grid(row=0, column=3, padx=(4, 12), pady=2, sticky="w")
    ToolTip(ent_pos, "Trigger Position / horizontal delay (e.g. -150ms, 0ms, 150ms).")

    ttk.Label(hz_box, text="Mode:").grid(row=0, column=4, sticky="w", pady=2)
    cmb_acq = ttk.Combobox(hz_box, textvariable=v_acq, values=acq_labels, state="readonly", width=10)
    cmb_acq.grid(row=0, column=5, padx=(4, 0), pady=2, sticky="w")
    ToolTip(cmb_acq, "Normal (NORM) or High Res (HRES) acquisition.")

    ttk.Label(
        hz_box,
        text="Custom values supported: e.g. 15ms/div, 250us/div, -150ms",
        foreground="#495057", font=("Segoe UI", 8, "italic"),
    ).grid(row=1, column=0, columnspan=6, sticky="w", pady=(2, 0))

    # --- CHANNELS (ACTIVE ONLY) ---
    vt_box = ttk.LabelFrame(frm, text="Channels (Active Only)", padding=(8, 6))
    vt_box.pack(fill=tk.X, pady=(0, 6))
    for c_idx, h in enumerate(["On", "Ch", "Role", "Probe", "Scale", "BW", "Offset (V)"]):
        ttk.Label(vt_box, text=h, font=("Segoe UI", 8, "bold")).grid(row=0, column=c_idx, padx=5, pady=2, sticky="w")

    ch_rows = []

    def _refresh_trigger_sources(*_args):
        active = [f"CH{r['ch']}" for r in ch_rows if r["active"].get()]
        cmb_trig_src.config(values=active)
        if active and v_trig_src.get() not in active:
            v_trig_src.set(active[0])
        if not active:
            v_trig_src.set("")
        _update_trig_info()

    def _apply_row_state(row):
        is_on = bool(row["active"].get())
        st_ro = "readonly" if is_on else tk.DISABLED
        st_ed = tk.NORMAL if is_on else tk.DISABLED
        row["cmb_probe"].config(state=st_ro)
        row["cmb_scale"].config(state=st_ed)
        row["cmb_bw"].config(state=st_ro)
        row["ent_offset"].config(state=st_ed)

    for r_idx, ch_cfg in enumerate(cur["channels"], start=1):
        n = ch_cfg["ch"]
        row = {
            "ch": n,
            "active": tk.BooleanVar(value=ch_cfg["active"]),
            "probe": tk.StringVar(value=val_to_probe.get(_parse_probe_val(ch_cfg["probe"]), "1X")),
            "scale": tk.StringVar(value=config.format_volts_per_div(ch_cfg["scale_v"])),
            "bw_limit": tk.StringVar(value=ch_cfg.get("bw_limit", "Off")),
            "offset": tk.StringVar(value=f"{float(ch_cfg.get('offset_v', 0.0)):g}"),
        }
        chk = ttk.Checkbutton(vt_box, variable=row["active"])
        chk.grid(row=r_idx, column=0, padx=5, pady=2)
        ttk.Label(vt_box, text=f"CH{n}").grid(row=r_idx, column=1, padx=5, pady=2, sticky="w")
        ttk.Label(vt_box, text=_SHORT_ROLES.get(n, "Aux"), width=8).grid(
            row=r_idx, column=2, padx=5, pady=2, sticky="w"
        )
        row["cmb_probe"] = ttk.Combobox(
            vt_box, textvariable=row["probe"], values=probe_labels, state="readonly", width=6
        )
        row["cmb_probe"].grid(row=r_idx, column=3, padx=5, pady=2, sticky="w")
        row["cmb_scale"] = ttk.Combobox(
            vt_box, textvariable=row["scale"], values=config.SCOPE_VSCALE_PRESETS, width=10
        )
        row["cmb_scale"].grid(row=r_idx, column=4, padx=5, pady=2, sticky="w")
        row["cmb_bw"] = ttk.Combobox(
            vt_box, textvariable=row["bw_limit"], values=bw_labels, state="readonly", width=8
        )
        row["cmb_bw"].grid(row=r_idx, column=5, padx=5, pady=2, sticky="w")
        row["ent_offset"] = ttk.Entry(vt_box, textvariable=row["offset"], width=8)
        row["ent_offset"].grid(row=r_idx, column=6, padx=5, pady=2, sticky="w")

        ToolTip(row["cmb_scale"], f"CH{n} Vertical Scale (e.g. 15mV/div, 1.5V/div).")
        ToolTip(row["cmb_bw"], f"CH{n} Bandwidth Limit (20 MHz reduces switching noise).")
        ToolTip(row["ent_offset"], f"CH{n} Vertical Offset in volts (default 0.0).")
        ch_rows.append(row)

        def _on_toggle(r=row):
            _apply_row_state(r)
            _refresh_trigger_sources()

        chk.config(command=_on_toggle)
        row["scale"].trace_add("write", lambda *_a: _update_trig_info())
        row["offset"].trace_add("write", lambda *_a: _update_trig_info())

    # --- TRIGGER ---
    tr_box = ttk.LabelFrame(frm, text="Trigger", padding=(8, 6))
    tr_box.pack(fill=tk.X, pady=(0, 8))
    ttk.Label(tr_box, text="Source:").grid(row=0, column=0, sticky="w", pady=2)
    cmb_trig_src = ttk.Combobox(tr_box, textvariable=v_trig_src, state="readonly", width=6)
    cmb_trig_src.grid(row=0, column=1, padx=(4, 10), pady=2, sticky="w")

    ttk.Label(tr_box, text="Slope:").grid(row=0, column=2, sticky="w", pady=2)
    ttk.Combobox(tr_box, textvariable=v_trig_slope, values=slope_labels, state="readonly", width=8).grid(
        row=0, column=3, padx=(4, 10), pady=2, sticky="w"
    )

    ttk.Label(tr_box, text="Level (V):").grid(row=0, column=4, sticky="w", pady=2)
    ent_trig = ttk.Entry(tr_box, textvariable=v_trig_lvl, width=8)
    ent_trig.grid(row=0, column=5, padx=(4, 8), pady=2, sticky="w")

    btn_calc = ttk.Button(tr_box, text="75% OCV", width=9)
    btn_calc.grid(row=0, column=6, pady=2, sticky="w")
    ToolTip(
        btn_calc,
        "Auto-calculates Trigger Level at 75% of the cell's Open Circuit Voltage "
        "(e.g. 4.20 V -> 3.15 V) for reliable falling-edge capture during short-circuit.",
    )

    ttk.Label(tr_box, textvariable=v_trig_info, foreground="#495057", font=("Segoe UI", 8, "italic")).grid(
        row=1, column=0, columnspan=7, sticky="w", pady=(2, 0)
    )
    ToolTip(ent_trig, "Trigger Level in volts (must lie inside trigger Channel visible span).")
    cmb_trig_src.bind("<<ComboboxSelected>>", lambda _e: _update_trig_info())

    def _row_for(src_label):
        for r in ch_rows:
            if f"CH{r['ch']}" == src_label:
                return r
        return None

    def _update_trig_info(*_args):
        r = _row_for(v_trig_src.get())
        if r is None:
            v_trig_info.set("Select an Active Channel as Trigger Source.")
            return
        try:
            scale = config.parse_volts_per_div(r["scale"].get())
        except ValueError:
            v_trig_info.set(f"CH{r['ch']} Scale is invalid.")
            return
        try:
            offset_v = float(r["offset"].get().strip())
        except ValueError:
            v_trig_info.set(f"CH{r['ch']} Offset (V) must be numeric.")
            return
        lo, hi = config.get_channel_visible_window(r["ch"], scale, offset_v=offset_v)
        v_trig_info.set(f"Allowed: {lo:.3g} V to {hi:.3g} V")

    def _nominal_ocv():
        try:
            if config.is_hardware_dry_run_mode(app.var_mode.get()):
                return float(app.var_dummy_ocv.get().strip())
        except Exception:
            pass
        return config.DEFAULT_DUMMY_CELL_OCV_V

    def _on_calc_trigger():
        v_trig_lvl.set(f"{round(_nominal_ocv() * 0.75, 2):g}")

    btn_calc.config(command=_on_calc_trigger)

    def _collect_scope():
        errs = []
        try:
            tb_s = config.parse_timebase_s(v_tb.get())
        except ValueError as exc:
            errs.append(str(exc))
            tb_s = cur["timebase_s"]
        try:
            pos_s = config.parse_time_offset_s(v_pos.get())
        except ValueError as exc:
            errs.append(str(exc))
            pos_s = cur.get("trigger_position_s", 0.0)
        channels = []
        for r in ch_rows:
            try:
                scale_v = config.parse_volts_per_div(r["scale"].get())
            except ValueError as exc:
                if r["active"].get():
                    errs.append(f"CH{r['ch']}: {exc}")
                scale_v = 1.0
            try:
                offset_v = float(r["offset"].get().strip())
            except ValueError:
                if r["active"].get():
                    errs.append(f"CH{r['ch']} Offset '{r['offset'].get()}' must be numeric.")
                offset_v = 0.0
            channels.append({
                "ch": r["ch"],
                "active": bool(r["active"].get()),
                "probe": _parse_probe_val(r["probe"].get()),
                "scale_v": scale_v,
                "bw_limit": r["bw_limit"].get(),
                "offset_v": offset_v,
            })
        try:
            trig_lvl = float(v_trig_lvl.get().strip())
        except ValueError:
            errs.append(f"Trigger Level '{v_trig_lvl.get()}' must be numeric.")
            trig_lvl = cur["trigger_level_v"]
        src_txt = v_trig_src.get().strip().upper().replace("CH", "")
        trig_src = int(src_txt) if src_txt.isdigit() else 0

        cfg = config.normalize_scope_config({
            "advanced_manual": True,
            "timebase_s": tb_s,
            "trigger_position_s": pos_s,
            "acquisition_mode": v_acq.get(),
            "channels": channels,
            "trigger_auto": False,
            "trigger_source": trig_src,
            "trigger_slope": v_trig_slope.get(),
            "trigger_level_v": trig_lvl,
            "trigger_manual_v": trig_lvl,
        })
        if not errs:
            errs = config.validate_scope_config(cfg)
        if errs:
            messagebox.showerror(
                "Scope Configuration Rejected",
                "Please correct the following before applying:\n\n- " + "\n- ".join(errs),
                parent=win,
            )
            return None
        return cfg

    def _load_into_widgets(c):
        v_tb.set(config.format_timebase(c["timebase_s"]))
        v_pos.set(config.format_time_offset(c.get("trigger_position_s", 0.0)))
        v_acq.set(c.get("acquisition_mode", "Normal"))
        for r, ch_cfg in zip(ch_rows, c["channels"]):
            r["active"].set(ch_cfg["active"])
            r["probe"].set(val_to_probe.get(_parse_probe_val(ch_cfg["probe"]), "1X"))
            r["scale"].set(config.format_volts_per_div(ch_cfg["scale_v"]))
            r["bw_limit"].set(ch_cfg.get("bw_limit", "Off"))
            r["offset"].set(f"{float(ch_cfg.get('offset_v', 0.0)):g}")
            _apply_row_state(r)
        v_trig_src.set(f"CH{c['trigger_source']}")
        v_trig_slope.set(c["trigger_slope"])
        v_trig_lvl.set(f"{c['trigger_level_v']:g}")
        _refresh_trigger_sources()

    def _on_reset_defaults():
        _load_into_widgets(config.normalize_scope_config())

    def _store_cfg(cfg):
        app.scope_cfg = cfg
        app._invalidate_equipment_verification()
        if not config.save_scope_config(cfg):
            app._append_log("WARNING: Failed to persist oscilloscope settings to scope_settings.json.")

    def _on_apply_scope():
        cfg = _collect_scope()
        if cfg is None:
            return
        _store_cfg(cfg)
        app.on_push_scope_config()

    def _on_read_from_scope():
        btn_read.config(state=tk.DISABLED, text="Reading...")
        is_real = config.is_real_hardware_mode(app.var_mode.get())
        sc_addr = app.var_sc_gpib.get().strip() or config.DEFAULT_SCOPE_GPIB
        sc_profile = app.var_scope_profile.get()

        def _worker():
            try:
                if is_real:
                    hw = RealHardware()
                    hw.scope_profile = sc_profile
                    cfg = hw.read_scope_settings(scope_gpib=sc_addr)
                else:
                    hw = SimulatedHardware()
                    hw.scope_cfg = dict(app.scope_cfg)
                    cfg = hw.read_scope_settings(scope_gpib=sc_addr)
                ok, err = True, ""
            except Exception as exc:
                cfg, ok, err = None, False, str(exc)

            def _apply_result():
                if not win.winfo_exists():
                    return
                btn_read.config(state=tk.NORMAL, text="Read Scope")
                if ok and cfg is not None:
                    _load_into_widgets(cfg)
                    sc_short = config.get_scope_short_name(sc_profile)
                    app._append_log(
                        f"Oscilloscope ({sc_short}) settings read from front panel "
                        f"(Timebase {config.format_timebase(cfg['timebase_s'])}, "
                        f"Delay {config.format_time_offset(cfg.get('trigger_position_s', 0.0))}, "
                        f"Mode {cfg.get('acquisition_mode', 'Normal')}). "
                        "Review and click 'Save & Close' to keep."
                    )
                else:
                    app._append_log(f"ERROR: Failed to read settings from Oscilloscope ({sc_addr}): {err}")
                    messagebox.showerror(
                        "Read Scope Failed",
                        f"Could not read settings from Oscilloscope ({sc_addr}):\n\n{err}",
                        parent=win,
                    )

            win.after(0, _apply_result)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_save_scope():
        cfg = _collect_scope()
        if cfg is None:
            return
        _store_cfg(cfg)
        sc_short = config.get_scope_short_name(app.var_scope_profile.get())
        active_txt = ", ".join(f"CH{n}" for n in config.get_active_scope_channels(cfg))
        app._append_log(
            f"Oscilloscope ({sc_short}) configuration saved (Timebase {config.format_timebase(cfg['timebase_s'])}, "
            f"Delay {config.format_time_offset(cfg.get('trigger_position_s', 0.0))}, "
            f"Mode {cfg.get('acquisition_mode', 'Normal')}, "
            f"Active: {active_txt}, Trigger CH{cfg['trigger_source']} {cfg['trigger_slope']} @ {cfg['trigger_level_v']:g} V)."
        )
        win.destroy()

    # --- SINGLE-ROW ACTION BAR ---
    btn_bar = ttk.Frame(frm)
    btn_bar.pack(fill=tk.X, pady=(2, 0))
    btn_cls = ttk.Button(btn_bar, text="Clear (*CLS)", command=app.on_clear_scope_errors)
    btn_cls.pack(side=tk.LEFT, padx=(0, 4))
    ToolTip(btn_cls, "Sends SCPI *CLS to clear the oscilloscope's internal error queue and status registers.")

    btn_def = ttk.Button(btn_bar, text="Default", command=_on_reset_defaults)
    btn_def.pack(side=tk.LEFT)
    ToolTip(btn_def, "Resets all oscilloscope settings in this dialog back to safe lab defaults.")

    ttk.Button(btn_bar, text="Save & Close", command=_on_save_scope).pack(side=tk.RIGHT)
    btn_apply = ttk.Button(btn_bar, text="Apply", command=_on_apply_scope)
    btn_apply.pack(side=tk.RIGHT, padx=(0, 4))
    ToolTip(
        btn_apply,
        "Sends the current dialog settings to the connected oscilloscope immediately via SCPI without closing this window.",
    )
    btn_read = ttk.Button(btn_bar, text="Read Scope", command=_on_read_from_scope)
    btn_read.pack(side=tk.RIGHT, padx=(0, 4))
    ToolTip(
        btn_read,
        "Reads current front-panel settings from the oscilloscope via SCPI and fills them into this dialog (click Save & Close to keep).",
    )

    for r in ch_rows:
        _apply_row_state(r)
    _refresh_trigger_sources()
    win.update_idletasks()
