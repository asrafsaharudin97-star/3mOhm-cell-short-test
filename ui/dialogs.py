# =====================================================================
# FILE: ui/dialogs.py
# Modal dialogs: Help Guide, Scope Setup, Datalogger Setup, Pre-Test Gate
# =====================================================================
import hashlib
import hmac
import threading
from datetime import datetime
import tkinter as tk
from tkinter import ttk, messagebox, scrolledtext
import config
from ui.widgets import ToolTip


def open_help_dialog(app):
    win = tk.Toplevel(app.root)
    win.title("Operator Guide & Safety Reference")
    win.geometry("720x560")
    win.transient(app.root)
    win.grab_set()

    txt = scrolledtext.ScrolledText(
        win, wrap=tk.WORD, font=("Segoe UI", 9), bg="#ffffff", fg="#212529", padx=12, pady=10
    )
    txt.pack(fill=tk.BOTH, expand=True, padx=10, pady=(10, 6))

    guide_text = (
        "========================================================================\n"
        "  3mOhm CELL SHORT CIRCUIT TEST AUTOMATION — OPERATOR GUIDE\n"
        "========================================================================\n\n"
        "1. OPERATION MODES GUIDE (SIMULATION vs. LIVE HARDWARE)\n"
        "------------------------------------------------------------------------\n"
        "  [SAFE SIMULATION — NO REAL HARDWARE ACTIVATED]\n"
        "  (Safe for operator training & dry runs — zero real output voltage)\n\n"
        "  • SIMULATION (Dry Test):\n"
        "      What it does : Practices the full cell short-circuit test using\n"
        "                     fake simulated data. No real PSU, chamber, or\n"
        "                     MOSFET will turn ON.\n"
        "      How to use   : Select this mode -> enter Sample ID -> keep\n"
        "                     'Fast-Forward' checked -> click '▶ START TEST'.\n\n"
        "  [LIVE HARDWARE — CAUTION: REAL POWER & HIGH CURRENT!]\n\n"
        "  • VERIFY RESISTANCE (< 3mOhm):\n"
        "      ALERT        : DO NOT install any battery/cell! Real MOSFET PSU\n"
        "                     and Injection PSU will turn ON automatically\n"
        "                     (zero-arcing order: MOSFET ON -> Inj. PSU ON).\n"
        "      What it does : Injects test current (e.g., 10A) through the empty\n"
        "                     cell holder to confirm total cable + SSR + shunt\n"
        "                     resistance is below 3.0 mOhm before testing a real\n"
        "                     battery. Saves reports separately in the\n"
        "                     'resistance_checks/' subfolder.\n"
        "      How to use   : Remove any battery -> connect Injection PSU leads\n"
        "                     & Channel 3 sense leads across the cell holder ->\n"
        "                     click 'AUTO-DETECT EQUIPMENT' -> set Inject Current\n"
        "                     (10A) -> click '▶ START TEST' and confirm all 3\n"
        "                     safety checkboxes.\n\n"
        "  • CELL/BATTERY SHORT TEST:\n"
        "      ALERT        : LIVE HIGH-CURRENT SHORT CIRCUIT! Real battery will\n"
        "                     be shorted and can get very hot (>75°C / >130°C).\n"
        "                     Close safety enclosure!\n"
        "      What it does : Runs the actual IEC 60079-11 cell/battery\n"
        "                     short-circuit test (with optional Chamber ramping/\n"
        "                     soaking and Scope capture) and auto cuts off if\n"
        "                     temperature exceeds 130°C. Saves reports in the\n"
        "                     main Save Folder ('test_logs/').\n"
        "      How to use   : Mount live cell inside safety enclosure -> attach\n"
        "                     thermocouples (Ch1 & Ch2), voltage sense (Ch3),\n"
        "                     and 3mOhm shunt loop (Ch4) -> click 'AUTO-DETECT\n"
        "                     EQUIPMENT' -> verify Test Temp, Soak Time &\n"
        "                     MOSFET Volt -> click '▶ START TEST' and confirm\n"
        "                     all 3 safety checkboxes.\n\n"
        "2. QUICK 4-STEP OPERATOR WORKFLOW\n"
        "------------------------------------------------------------------------\n"
        "  Step 1 — Select Mode & Sample ID:\n"
        "    • Choose a '[SAFE SIMULATION]' mode to verify setup safely without\n"
        "      hardware, or a '[LIVE HARDWARE]' mode for actual lab measurements\n"
        "      (simulation controls are automatically locked out in live mode).\n"
        "    • Enter the Sample ID and verify the Excel Save Folder (Browse...).\n\n"
        "  Step 2 — Auto-Detect (Optional) & Verify Equipment:\n"
        "    • Use 'Auto-Detect' (secondary button) for initial setup or when IPs\n"
        "      change — it scans USB, GPIB, LAN, and Serial/COM to auto-fill fields.\n"
        "    • Click '✔ VERIFY EQUIPMENT' (primary button) to run a fast, safe\n"
        "      health check on all configured addresses (required before starting\n"
        "      any live hardware test) and confirm green 'OK' badges.\n"
        "    • Uncheck 'Use Chamber PDL-3J' for room-temperature bench tests.\n"
        "    • Click '⚙ Configure Datalogger Channels...' to verify Channel 1–4\n"
        "      mapping or add Extra Channels (e.g., Battery_Body_Temp).\n\n"
        "  Step 3 — Set Test Parameters:\n"
        "    • Select Test Temp preset and Soak duration (30–45 min STANDARD).\n"
        "    • Confirm MOSFET Voltage (4.5V–32.0V, default 12.0V), Shunt Ratio\n"
        "      (default 10.0 A/mV for 500A/50mV shunt), and Pre-Short Delay (5.0s).\n\n"
        "  Step 4 — Start & Monitor:\n"
        "    • Click '▶ START TEST'. Monitor the live status banner, 5 metric cards\n"
        "      (including the MM:SS Soak Timer), live plots, and System Event Log.\n"
        "    • When finished, a completion popup summarizes PASS/FAIL & Excel path.\n\n"
        "3. BUTTON & CONTROL REFERENCE\n"
        "------------------------------------------------------------------------\n"
        "  • ▶ START TEST         : Starts the automated sequence & crash-safe logging.\n"
        "  • ⏸ PAUSE / ▶ RESUME  : Pauses test safely — turns PSU outputs OFF\n"
        "                           safely and freezes the Soak Timer.\n"
        "  • ■ EMERGENCY STOP     : Immediate hardware cut-off (PSUs OFF, Chamber\n"
        "                           STANDBY) and saves all partial data to .xlsx.\n"
        "  • ✔ VERIFY EQUIPMENT   : Primary pre-test health check on configured\n"
        "                           addresses (forces PSUs OFF, checks SCPI errors &\n"
        "                           live TC/OCV; required before live START TEST).\n"
        "  • Auto-Detect          : Secondary discovery scan (USB/GPIB/LAN/COM) to\n"
        "                           auto-fill addresses during initial setup.\n"
        "  • ⚙ Configure Channels : Maps Channel 1–4 + unlimited Extra Channels.\n"
        "  • ⚙ Configure Scope    : Sets Horizontal Scale, per-Channel Vertical Scale\n"
        "                           (Active Channels only) and Trigger Source/Slope/Level.\n\n"
        "4. IEC 60079-11 SAFETY RULES\n"
        "------------------------------------------------------------------------\n"
        "  • MOSFET Startup/Shutdown : PSU is forced 'OUTP OFF' on connect & close.\n"
        "  • Caution Warning (>=75°C): Red banner warns operator not to approach cell.\n"
        "  • Fail & Auto Cut-Off     : Cell Temp (or any safety-checked extra TC)\n"
        "                              > 130.0°C marks test FAIL and cuts MOSFET OFF.\n"
        "  • Normal Completion (PASS): Cell Voltage < 0.10V AND Cell Temp cooled to\n"
        "                              <= (Ref Temp + 10.0°C), or 2-hour max limit.\n"
        "  • Crash-Safe Excel Export : Every reading is flushed to a recovery CSV\n"
        "                              and compiled into a formatted .xlsx workbook\n"
        "                              (Summary + Charts + Raw_Data) on completion.\n\n"
        "5. HOW TO CHECK OSCILLOSCOPE PROBE / CABLE ATTENUATION (1X / 10X / 100X)\n"
        "------------------------------------------------------------------------\n"
        "  • Direct BNC Cable (BNC-to-BNC / BNC-to-Alligator / Banana):\n"
        "      Always select '1X (Direct BNC Cable)' — recommended for CH2 Shunt\n"
        "      mV measurements to preserve millivolt resolution.\n"
        "  • Standard Passive Scope Probe:\n"
        "      Check the printed ratio on the probe body AND the physical slide\n"
        "      switch (1X vs 10X). Ensure the software setting matches the\n"
        "      physical switch position.\n"
        "  • High-Voltage / Differential Probe:\n"
        "      Check the fixed label (e.g., 100:1 = 100X) or range selector\n"
        "      button on the probe body/box.\n"
        "  • Quick Verification Check:\n"
        "      Connect the probe to a known DC voltage (e.g., cell OCV verified\n"
        "      by multimeter) or the scope front-panel calibration terminal. If\n"
        "      the reading is off by a factor of 10 (e.g., 4.2V reads as 0.42V\n"
        "      or 42V), the selected probe ratio does not match the physical probe.\n\n"
        "6. RECOMMENDED & SUPPORTED EQUIPMENT\n"
        "------------------------------------------------------------------------\n"
        "  • Temperature Chamber (Optional — GPIB):\n"
        "      - ESPEC PDL-3J (Platinous J / SCP-220) [Recommended, Default GPIB0::1::INSTR]\n\n"
        "  • Programmable DC Power Supply (MOSFET Gate PSU & Injection PSU — GPIB / USB):\n"
        "      - Keysight / Agilent Single SCPI: E3633A, E3632A, 6652A, N5770A, N8759A [Recommended]\n"
        "      - Keysight / Agilent Dual SCPI: E3647A, E3648A (Channel 1 / Channel 2)\n"
        "      - HP Legacy Single (HP-IB): 6032A, 6033A\n"
        "      - HP Legacy Multi-Channel (HP-IB): 6621A, 6624A (Channel 1–4)\n\n"
        "  • Datalogger / Recorder (Ethernet TCP/IP):\n"
        "      - Yokogawa GP10 / GP20 (SMARTDAC+, Port 34318, Type J default TC) [Recommended]\n"
        "      - Yokogawa DX / FX1000 Series (Port 34318)\n"
        "      - Graphtec GL820 / GL840 (Port 8023)\n\n"
        "  • Oscilloscope (Optional — GPIB / USB / Ethernet VISA):\n"
        "      - Keysight InfiniiVision: MSO6104A, DSOX2024A [Recommended]\n"
        "      - Keysight Infiniium: MSO9104A\n"
        "      - Rohde & Schwarz: RTO1024\n"
        "      - Teledyne LeCroy: WP950\n\n"
        "  • Short-Circuit Switch & Current Sensing Hardware:\n"
        "      - MOSFET Solid-State Relay (SSR): Celduc SCM0150100 (4.5–32 VDC gate drive, 12V default)\n"
        "      - Current Shunt Resistor: 500 A / 50 mV (10.0 A/mV default ratio)\n"
        "      - Thermocouples: Type J (Default; Type K, T, E, N also supported)\n"
    )
    txt.insert(tk.END, guide_text)
    txt.config(state=tk.DISABLED)

    ttk.Button(win, text="Close", command=win.destroy).pack(pady=(0, 10))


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


def open_datalogger_setup_dialog(app):
    if app._gp10_win is not None and app._gp10_win.winfo_exists():
        app._gp10_win.lift()
        return

    dl_short = config.get_datalogger_short_name(app.var_dl_profile.get())
    win = tk.Toplevel(app.root)
    win.title(f"Configure Datalogger Channels — {dl_short}")
    win.geometry("850x540")
    win.transient(app.root)
    app._gp10_win = win

    # Scrollable container
    outer = ttk.Frame(win, padding=10)
    outer.pack(fill=tk.BOTH, expand=True)

    canvas = tk.Canvas(outer, highlightthickness=0)
    vbar = ttk.Scrollbar(outer, orient=tk.VERTICAL, command=canvas.yview)
    scroll_frm = ttk.Frame(canvas)
    scroll_frm.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
    canvas.create_window((0, 0), window=scroll_frm, anchor="nw")
    canvas.configure(yscrollcommand=vbar.set)
    canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
    vbar.pack(side=tk.RIGHT, fill=tk.Y)

    mode_display_vals = [config.GP10_MODE_DISPLAY[m] for m in config.GP10_MODES]

    # --- PRIMARY CHANNELS TABLE (4 rows: Channel 1 -> Channel 4) ---
    ttk.Label(
        scroll_frm,
        text=f"Active Profile: {app.var_dl_profile.get()}  |  Channel ID mapping -> GP10/GP20: 0001 | DX/FX: 001 | GL820/840: CH1 (auto-converted)",
        foreground="#495057", font=("Segoe UI", 8, "italic")
    ).pack(anchor="w", pady=(0, 6))

    core_box = ttk.LabelFrame(scroll_frm, text="Primary Channels (Required: Channel 1 -> Channel 4)", padding=8)
    core_box.pack(fill=tk.X, pady=(0, 8))

    headers_core = ["Channel Role", "Channel ID", "Input Mode", "Type / Range"]
    for c_idx, h in enumerate(headers_core):
        ttk.Label(core_box, text=h, font=("Segoe UI", 8, "bold")).grid(row=0, column=c_idx, padx=6, pady=2, sticky="w")

    core_row_vars = []
    for r_idx, ch_cfg in enumerate(app.gp10_core_channels, start=1):
        role_txt = f"Channel {r_idx}: {ch_cfg['label']}"
        ttk.Label(core_box, text=role_txt, width=24).grid(row=r_idx, column=0, padx=6, pady=3, sticky="w")

        v_ch = tk.StringVar(value=ch_cfg["ch"])
        v_mode_disp = tk.StringVar(value=config.GP10_MODE_DISPLAY.get(ch_cfg["mode"], "TC (Temp)"))
        v_rng = tk.StringVar(value=ch_cfg["range"])

        ttk.Entry(core_box, textvariable=v_ch, width=10).grid(row=r_idx, column=1, padx=6, pady=3, sticky="w")
        cmb_mode = ttk.Combobox(core_box, textvariable=v_mode_disp, values=mode_display_vals, state="readonly", width=13)
        cmb_mode.grid(row=r_idx, column=2, padx=6, pady=3, sticky="w")

        init_rngs = config.GP10_TC_TYPES if ch_cfg["mode"] == "TC" else config.GP10_VOLT_RANGES
        cmb_rng = ttk.Combobox(core_box, textvariable=v_rng, values=init_rngs, state="readonly", width=12)
        cmb_rng.grid(row=r_idx, column=3, padx=6, pady=3, sticky="w")

        def _make_mode_cb(vm, vr, cr):
            def _on_mode(_evt=None):
                m = config.GP10_DISPLAY_TO_MODE.get(vm.get(), "TC")
                vals = config.GP10_TC_TYPES if m == "TC" else config.GP10_VOLT_RANGES
                cr.config(values=vals)
                if vr.get() not in vals:
                    vr.set(vals[0])
            return _on_mode

        cmb_mode.bind("<<ComboboxSelected>>", _make_mode_cb(v_mode_disp, v_rng, cmb_rng))
        core_row_vars.append((ch_cfg["role"], ch_cfg["label"], ch_cfg.get("safety_check", False), v_ch, v_mode_disp, v_rng))

    # --- EXTRA MEASUREMENT CHANNELS SECTION ---
    extra_box = ttk.LabelFrame(scroll_frm, text="Extra Measurement Channels (Optional - Unlimited)", padding=8)
    extra_box.pack(fill=tk.X, pady=(0, 8))

    extra_hdr = ttk.Frame(extra_box)
    extra_hdr.pack(fill=tk.X, pady=(0, 4))
    for txt, w in [
        ("En", 4), ("Label (Excel Header)", 20), ("Ch ID", 9),
        ("Input Mode", 14), ("Type / Range", 12), ("130°C Safety?", 13), ("Action", 8)
    ]:
        ttk.Label(extra_hdr, text=txt, width=w, font=("Segoe UI", 8, "bold")).pack(side=tk.LEFT, padx=3)

    extra_rows_container = ttk.Frame(extra_box)
    extra_rows_container.pack(fill=tk.X)
    extra_row_items = []

    def _next_ch_id():
        used_nums = []
        for _, _, _, v_c, _, _ in core_row_vars:
            s = v_c.get().strip()
            if s.isdigit():
                used_nums.append(int(s))
        for item in extra_row_items:
            s = item["v_ch"].get().strip()
            if s.isdigit():
                used_nums.append(int(s))
        nxt = max(used_nums, default=4) + 1
        return f"{nxt:04d}"

    def _add_extra_row(init_cfg=None):
        row_f = ttk.Frame(extra_rows_container)
        row_f.pack(fill=tk.X, pady=2)

        if init_cfg is None:
            ch_id = _next_ch_id()
            init_cfg = {
                "enabled": True,
                "label": f"Extra_Temp_{len(extra_row_items) + 1}",
                "ch": ch_id,
                "mode": "TC",
                "range": "J",
                "span": (-50.0, 300.0),
                "safety_check": False,
            }

        v_en = tk.BooleanVar(value=init_cfg.get("enabled", True))
        v_lbl = tk.StringVar(value=init_cfg.get("label", ""))
        v_ch = tk.StringVar(value=init_cfg.get("ch", ""))
        v_mode_disp = tk.StringVar(value=config.GP10_MODE_DISPLAY.get(init_cfg.get("mode", "TC"), "TC (Temp)"))
        v_rng = tk.StringVar(value=init_cfg.get("range", "J"))
        v_safe = tk.BooleanVar(value=init_cfg.get("safety_check", False))

        ttk.Checkbutton(row_f, variable=v_en).pack(side=tk.LEFT, padx=(4, 8))
        ttk.Entry(row_f, textvariable=v_lbl, width=21).pack(side=tk.LEFT, padx=3)
        ttk.Entry(row_f, textvariable=v_ch, width=8).pack(side=tk.LEFT, padx=3)

        cmb_m = ttk.Combobox(row_f, textvariable=v_mode_disp, values=mode_display_vals, state="readonly", width=12)
        cmb_m.pack(side=tk.LEFT, padx=3)

        init_vals = config.GP10_TC_TYPES if init_cfg.get("mode", "TC") == "TC" else config.GP10_VOLT_RANGES
        cmb_r = ttk.Combobox(row_f, textvariable=v_rng, values=init_vals, state="readonly", width=10)
        cmb_r.pack(side=tk.LEFT, padx=3)

        chk_safe = ttk.Checkbutton(row_f, text="Trip >130°C", variable=v_safe)
        chk_safe.pack(side=tk.LEFT, padx=6)
        if init_cfg.get("mode", "TC") != "TC":
            v_safe.set(False)
            chk_safe.config(state=tk.DISABLED)

        def _on_extra_mode(_evt=None):
            m = config.GP10_DISPLAY_TO_MODE.get(v_mode_disp.get(), "TC")
            vals = config.GP10_TC_TYPES if m == "TC" else config.GP10_VOLT_RANGES
            cmb_r.config(values=vals)
            if v_rng.get() not in vals:
                v_rng.set(vals[0])
            if m == "TC":
                chk_safe.config(state=tk.NORMAL)
            else:
                v_safe.set(False)
                chk_safe.config(state=tk.DISABLED)

        cmb_m.bind("<<ComboboxSelected>>", _on_extra_mode)

        item = {
            "frame": row_f, "v_en": v_en, "v_lbl": v_lbl, "v_ch": v_ch,
            "v_mode_disp": v_mode_disp, "v_rng": v_rng, "v_safe": v_safe
        }

        def _remove_row():
            extra_row_items.remove(item)
            row_f.destroy()

        ttk.Button(row_f, text="Remove", width=8, command=_remove_row).pack(side=tk.LEFT, padx=4)
        extra_row_items.append(item)

    for ex_cfg in app.gp10_extra_channels:
        _add_extra_row(ex_cfg)

    ttk.Button(extra_box, text="+ Add Extra Channel", command=lambda: _add_extra_row(None)).pack(anchor="w", pady=(6, 0))

    # --- VALIDATE & COLLECT ---
    def _collect_and_validate():
        new_core = []
        new_extra = []
        seen_chs = set()
        seen_labels = set()

        for role, lbl, safe_def, v_ch, v_md, v_rng in core_row_vars:
            ch = v_ch.get().strip()
            if not ch:
                messagebox.showerror("Validation Error", f"Channel ID for '{lbl}' cannot be empty.", parent=win)
                return None, None
            if ch in seen_chs:
                messagebox.showerror("Duplicate Channel ID", f"Duplicate {dl_short} Channel ID '{ch}' detected.", parent=win)
                return None, None
            seen_chs.add(ch)
            seen_labels.add(lbl.lower())
            mode = config.GP10_DISPLAY_TO_MODE.get(v_md.get(), "TC")
            rng = v_rng.get().strip()
            new_core.append({
                "role": role,
                "label": lbl,
                "ch": ch,
                "mode": mode,
                "range": rng,
                "span": config.get_default_gp10_span(mode, rng),
                "safety_check": safe_def,
            })

        for idx, item in enumerate(extra_row_items, start=1):
            lbl = app._sanitize_label(item["v_lbl"].get())
            ch = item["v_ch"].get().strip()
            if not lbl:
                messagebox.showerror("Validation Error", f"Extra channel #{idx} must have a valid alphanumeric label.", parent=win)
                return None, None
            if not ch:
                messagebox.showerror("Validation Error", f"Extra channel '{lbl}' must have a Channel ID.", parent=win)
                return None, None
            if ch in seen_chs:
                messagebox.showerror("Duplicate Channel ID", f"Duplicate {dl_short} Channel ID '{ch}' on '{lbl}'.", parent=win)
                return None, None
            if lbl.lower() in seen_labels:
                messagebox.showerror("Duplicate Label", f"Duplicate channel label '{lbl}' detected.", parent=win)
                return None, None
            seen_chs.add(ch)
            seen_labels.add(lbl.lower())
            mode = config.GP10_DISPLAY_TO_MODE.get(item["v_mode_disp"].get(), "TC")
            rng = item["v_rng"].get().strip()
            new_extra.append({
                "enabled": item["v_en"].get(),
                "label": lbl,
                "ch": ch,
                "mode": mode,
                "range": rng,
                "span": config.get_default_gp10_span(mode, rng),
                "safety_check": item["v_safe"].get() if mode == "TC" else False,
            })

        return new_core, new_extra

    # --- BOTTOM BUTTON BAR ---
    btn_bar = ttk.Frame(win, padding=(10, 0, 10, 10))
    btn_bar.pack(fill=tk.X)

    def _on_apply_now():
        c_list, e_list = _collect_and_validate()
        if c_list is None:
            return
        app.gp10_core_channels = c_list
        app.gp10_extra_channels = e_list
        app._gp10_channels_manually_edited = True
        app._invalidate_equipment_verification()
        app._update_gp10_btn_label()
        app.on_push_gp10_config()

    def _on_save_close():
        c_list, e_list = _collect_and_validate()
        if c_list is None:
            return
        app.gp10_core_channels = c_list
        app.gp10_extra_channels = e_list
        app._gp10_channels_manually_edited = True
        app._invalidate_equipment_verification()
        app._update_gp10_btn_label()
        app._append_log(
            f"{dl_short} channel configuration saved (4 Primary + "
            f"{sum(1 for c in e_list if c['enabled'])} Enabled Extra)."
        )
        win.destroy()

    ttk.Button(btn_bar, text=f"Apply to {dl_short} Now", command=_on_apply_now).pack(side=tk.LEFT, padx=(0, 6))
    ttk.Button(btn_bar, text="Save & Close", command=_on_save_close).pack(side=tk.RIGHT)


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


def open_chamber_diagnostic_dialog(app):
    """Admin-gated modal diagnostic dialog to test ONLY the ESPEC temperature chamber."""
    if getattr(app, "_chamber_diag_win", None) is not None and app._chamber_diag_win.winfo_exists():
        app._chamber_diag_win.lift()
        return app._chamber_diag_win

    from hardware_real import RealHardware
    from hardware_sim import SimulatedHardware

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
