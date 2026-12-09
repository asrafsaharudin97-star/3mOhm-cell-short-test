# =====================================================================
# FILE: ui/dialog_scope.py
# Oscilloscope Setup Dialog
# =====================================================================
import tkinter as tk
from tkinter import ttk, messagebox
import config
from ui.widgets import ToolTip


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

    frm = ttk.Frame(win, padding=12)
    frm.pack(fill=tk.BOTH, expand=True)

    cur = config.normalize_scope_config(app.scope_cfg)
    preset_labels = list(config.SCOPE_CURRENT_PRESETS.keys())
    probe_labels = [lbl for lbl, _ in config.SCOPE_PROBE_OPTIONS]
    probe_to_val = {lbl: val for lbl, val in config.SCOPE_PROBE_OPTIONS}
    val_to_probe = {val: lbl for lbl, val in config.SCOPE_PROBE_OPTIONS}
    slope_labels = list(config.SCOPE_TRIGGER_SLOPES.keys())

    v_preset = tk.StringVar(value=cur.get("preset_name", config.DEFAULT_SCOPE_CONFIG["preset_name"]))
    v_tb = tk.StringVar(value=config.format_timebase(cur["timebase_s"]))
    v_trig_src = tk.StringVar(value=f"CH{cur['trigger_source']}")
    v_trig_slope = tk.StringVar(value=cur["trigger_slope"])
    v_trig_lvl = tk.StringVar(value=f"{cur['trigger_level_v']:g}")
    v_trig_info = tk.StringVar(value="")

    # --- OSCILLOSCOPE TYPE & PROFILE HELPER ---
    top_box = ttk.LabelFrame(frm, text="Oscilloscope & Battery Profile", padding=8)
    top_box.pack(fill=tk.X, pady=(0, 6))

    ttk.Label(top_box, text="Oscilloscope Type:").grid(row=0, column=0, sticky="w", pady=3)
    cmb_popup_scope = ttk.Combobox(
        top_box, textvariable=app.var_scope_profile,
        values=list(config.SCOPE_PROFILES.keys()), state="readonly", width=40
    )
    cmb_popup_scope.grid(row=0, column=1, columnspan=2, padx=(8, 0), pady=3, sticky="ew")

    ttk.Label(top_box, text="Battery / Peak Current Profile:").grid(row=1, column=0, sticky="w", pady=3)
    ttk.Combobox(top_box, textvariable=v_preset, values=preset_labels, state="readonly", width=30).grid(
        row=1, column=1, padx=(8, 0), pady=3, sticky="ew"
    )
    btn_autofill = ttk.Button(top_box, text="Auto-Fill Scales from Profile")
    btn_autofill.grid(row=1, column=2, padx=(6, 0), pady=3, sticky="ew")

    # --- HORIZONTAL SCALE (TIMEBASE) ---
    hz_box = ttk.LabelFrame(frm, text="Horizontal Scale (Timebase)", padding=8)
    hz_box.pack(fill=tk.X, pady=(0, 6))
    ttk.Label(hz_box, text="Horizontal Scale:").grid(row=0, column=0, sticky="w", pady=3)
    cmb_tb = ttk.Combobox(hz_box, textvariable=v_tb, values=config.SCOPE_TIMEBASE_PRESETS, width=16)
    cmb_tb.grid(row=0, column=1, padx=(8, 0), pady=3, sticky="w")
    ttk.Label(
        hz_box, text="Pick a preset or type a custom value (e.g. 15ms/div, 250us/div, 0.005).",
        foreground="#495057", font=("Segoe UI", 8, "italic")
    ).grid(row=0, column=2, padx=(8, 0), sticky="w")
    ToolTip(cmb_tb, "Horizontal Scale per division. Accepts us/div, ms/div, s/div or plain seconds.")

    # --- VERTICAL CHANNELS (ACTIVE ONLY) ---
    vt_box = ttk.LabelFrame(frm, text="Vertical Channels (Settings Applied to Active Channels Only)", padding=8)
    vt_box.pack(fill=tk.X, pady=(0, 6))
    for c_idx, h in enumerate(["Active", "Channel", "Role", "Probe", "Vertical Scale"]):
        ttk.Label(vt_box, text=h, font=("Segoe UI", 8, "bold")).grid(row=0, column=c_idx, padx=6, pady=2, sticky="w")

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
        st = "readonly" if row["active"].get() else tk.DISABLED
        row["cmb_probe"].config(state=st)
        row["cmb_scale"].config(state=tk.NORMAL if row["active"].get() else tk.DISABLED)

    for r_idx, ch_cfg in enumerate(cur["channels"], start=1):
        n = ch_cfg["ch"]
        row = {
            "ch": n,
            "active": tk.BooleanVar(value=ch_cfg["active"]),
            "probe": tk.StringVar(value=val_to_probe.get(ch_cfg["probe"], probe_labels[0])),
            "scale": tk.StringVar(value=config.format_volts_per_div(ch_cfg["scale_v"])),
        }
        chk = ttk.Checkbutton(vt_box, variable=row["active"])
        chk.grid(row=r_idx, column=0, padx=6, pady=2)
        ttk.Label(vt_box, text=f"CH{n}").grid(row=r_idx, column=1, padx=6, pady=2, sticky="w")
        ttk.Label(vt_box, text=config.SCOPE_CHANNEL_ROLES.get(n, "Auxiliary")).grid(
            row=r_idx, column=2, padx=6, pady=2, sticky="w"
        )
        row["cmb_probe"] = ttk.Combobox(
            vt_box, textvariable=row["probe"], values=probe_labels, state="readonly", width=26
        )
        row["cmb_probe"].grid(row=r_idx, column=3, padx=6, pady=2, sticky="ew")
        row["cmb_scale"] = ttk.Combobox(
            vt_box, textvariable=row["scale"], values=config.SCOPE_VSCALE_PRESETS, width=14
        )
        row["cmb_scale"].grid(row=r_idx, column=4, padx=6, pady=2, sticky="ew")
        ToolTip(row["cmb_scale"], f"CH{n} Vertical Scale. Pick a preset or type a custom value (e.g. 15mV/div, 1.5V/div).")
        ch_rows.append(row)

        def _on_toggle(r=row):
            _apply_row_state(r)
            _refresh_trigger_sources()

        chk.config(command=_on_toggle)
        row["scale"].trace_add("write", lambda *_a: _update_trig_info())

    # --- TRIGGER (ALWAYS EDITABLE) ---
    tr_box = ttk.LabelFrame(frm, text="Trigger", padding=8)
    tr_box.pack(fill=tk.X, pady=(0, 6))
    ttk.Label(tr_box, text="Trigger Source:").grid(row=0, column=0, sticky="w", pady=3)
    cmb_trig_src = ttk.Combobox(tr_box, textvariable=v_trig_src, state="readonly", width=8)
    cmb_trig_src.grid(row=0, column=1, padx=(8, 12), pady=3, sticky="w")
    ttk.Label(tr_box, text="Trigger Slope:").grid(row=0, column=2, sticky="w", pady=3)
    ttk.Combobox(tr_box, textvariable=v_trig_slope, values=slope_labels, state="readonly", width=10).grid(
        row=0, column=3, padx=(8, 0), pady=3, sticky="w"
    )
    ttk.Label(tr_box, text="Trigger Level (V):").grid(row=1, column=0, sticky="w", pady=3)
    ent_trig = ttk.Entry(tr_box, textvariable=v_trig_lvl, width=10)
    ent_trig.grid(row=1, column=1, padx=(8, 12), pady=3, sticky="w")
    btn_calc = ttk.Button(tr_box, text="Calc 75% OCV")
    btn_calc.grid(row=1, column=2, columnspan=2, padx=(0, 0), pady=3, sticky="w")
    ttk.Label(tr_box, textvariable=v_trig_info, foreground="#495057", font=("Segoe UI", 8, "italic")).grid(
        row=2, column=0, columnspan=4, sticky="w", pady=(2, 0)
    )
    ToolTip(ent_trig, "Trigger Level in volts. Must lie inside the trigger Channel visible span (offset +/- 4 div).")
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
            v_trig_info.set(f"CH{r['ch']} Vertical Scale is invalid.")
            return
        lo, hi = config.get_channel_visible_window(r["ch"], scale)
        v_trig_info.set(f"Allowed Trigger Level for CH{r['ch']} at {config.format_volts_per_div(scale)}: {lo:.3g} V to {hi:.3g} V")

    def _nominal_ocv():
        try:
            if config.is_hardware_dry_run_mode(app.var_mode.get()):
                return float(app.var_dummy_ocv.get().strip())
        except Exception:
            pass
        return config.DEFAULT_DUMMY_CELL_OCV_V

    def _on_calc_trigger():
        v_trig_lvl.set(f"{round(_nominal_ocv() * 0.75, 2):g}")

    def _on_autofill():
        ocv = _nominal_ocv()
        try:
            shunt_ratio = float(app.var_shunt.get().strip())
        except Exception:
            shunt_ratio = config.SHUNT_RATIO_A_PER_MV
        max_a = config.SCOPE_CURRENT_PRESETS.get(v_preset.get(), 300.0)
        ch_rows[0]["scale"].set(config.format_volts_per_div(max(0.5, round(ocv / 4.5, 2))))
        ch_rows[1]["scale"].set(config.format_volts_per_div(config.compute_auto_ch2_scale_v(max_a, shunt_ratio)))
        v_trig_lvl.set(f"{round(ocv * 0.75, 2):g}")
        _update_trig_info()

    btn_calc.config(command=_on_calc_trigger)
    btn_autofill.config(command=_on_autofill)

    def _collect_scope():
        errs = []
        try:
            tb_s = config.parse_timebase_s(v_tb.get())
        except ValueError as exc:
            errs.append(str(exc))
            tb_s = cur["timebase_s"]
        channels = []
        for r in ch_rows:
            try:
                scale_v = config.parse_volts_per_div(r["scale"].get())
            except ValueError as exc:
                if r["active"].get():
                    errs.append(f"CH{r['ch']}: {exc}")
                scale_v = 1.0
            channels.append({
                "ch": r["ch"],
                "active": bool(r["active"].get()),
                "probe": probe_to_val.get(r["probe"].get(), 1),
                "scale_v": scale_v,
            })
        try:
            trig_lvl = float(v_trig_lvl.get().strip())
        except ValueError:
            errs.append(f"Trigger Level '{v_trig_lvl.get()}' must be numeric.")
            trig_lvl = cur["trigger_level_v"]
        src_txt = v_trig_src.get().strip().upper().replace("CH", "")
        trig_src = int(src_txt) if src_txt.isdigit() else 0

        cfg = config.normalize_scope_config({
            "preset_name": v_preset.get(),
            "advanced_manual": True,
            "timebase_s": tb_s,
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
        v_preset.set(c["preset_name"])
        v_tb.set(config.format_timebase(c["timebase_s"]))
        for r, ch_cfg in zip(ch_rows, c["channels"]):
            r["active"].set(ch_cfg["active"])
            r["probe"].set(val_to_probe.get(ch_cfg["probe"], probe_labels[0]))
            r["scale"].set(config.format_volts_per_div(ch_cfg["scale_v"]))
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

    def _on_save_scope():
        cfg = _collect_scope()
        if cfg is None:
            return
        _store_cfg(cfg)
        sc_short = config.get_scope_short_name(app.var_scope_profile.get())
        active_txt = ", ".join(f"CH{n}" for n in config.get_active_scope_channels(cfg))
        app._append_log(
            f"Oscilloscope ({sc_short}) configuration saved (Timebase {config.format_timebase(cfg['timebase_s'])}, "
            f"Active: {active_txt}, Trigger CH{cfg['trigger_source']} {cfg['trigger_slope']} @ {cfg['trigger_level_v']:g} V)."
        )
        win.destroy()

    btn_util = ttk.Frame(frm)
    ttk.Button(btn_util, text="Clear Scope Error (*CLS)", command=app.on_clear_scope_errors).pack(side=tk.LEFT, padx=(0, 6))
    ttk.Button(btn_util, text="Reset to Safe Defaults", command=_on_reset_defaults).pack(side=tk.LEFT)
    btn_util.pack(fill=tk.X, pady=(6, 0))

    btn_bar = ttk.Frame(frm)
    ttk.Button(btn_bar, text="Test & Apply to Scope Now", command=_on_apply_scope).pack(side=tk.LEFT, padx=(0, 6))
    ttk.Button(btn_bar, text="Save & Close", command=_on_save_scope).pack(side=tk.RIGHT)
    btn_bar.pack(fill=tk.X, pady=(6, 0))

    def _sync_scope_popup(_evt=None):
        sc_short = config.get_scope_short_name(app.var_scope_profile.get())
        win.title(f"Configure Oscilloscope — {sc_short}")
        app._update_scope_btn_label()

    cmb_popup_scope.bind("<<ComboboxSelected>>", _sync_scope_popup)
    for r in ch_rows:
        _apply_row_state(r)
    _refresh_trigger_sources()

