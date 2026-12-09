# =====================================================================
# FILE: ui/dialog_datalogger.py
# Datalogger Channel Configuration Dialog
# =====================================================================
import tkinter as tk
from tkinter import ttk, messagebox
from src import config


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
        text=f"Active Profile: {app.var_dl_profile.get()}  |  Channel ID mapping -> GP10/GP20: 0001 | DX/FX: 001 (auto-converted)",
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

