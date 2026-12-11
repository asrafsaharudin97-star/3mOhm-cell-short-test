# =====================================================================
# FILE: ui/panel_builder.py
# Main GUI Layout Builder (Notebook, Left Control Panel & Right Monitor)
# =====================================================================
import os
import tkinter as tk
from tkinter import ttk, scrolledtext
from src import config
from src.ui.widgets import ToolTip
from src.ui.plotting import init_plots


def build_main_ui(app):
    app.notebook = ttk.Notebook(app.root)
    app.notebook.pack(fill=tk.BOTH, expand=True)

    tab_main = ttk.Frame(app.notebook)
    app.notebook.add(tab_main, text="  Test Automation  ")

    tab_about = ttk.Frame(app.notebook)
    app.notebook.add(tab_about, text="  About  ")
    app._build_about_tab(tab_about)

    app.tab_help = ttk.Frame(app.notebook)
    app.notebook.add(app.tab_help, text="  Help / Guide  ")
    app._build_help_tab(app.tab_help)

    left = ttk.Frame(tab_main, padding=(8, 8, 4, 8))
    left.pack(side=tk.LEFT, fill=tk.Y)

    right = ttk.Frame(tab_main, padding=(4, 8, 8, 8))
    right.pack(side=tk.RIGHT, fill=tk.BOTH, expand=True)

    # --- PINNED TEST CONTROLS (ALWAYS VISIBLE AT BOTTOM OF LEFT PANEL) ---
    f4 = ttk.Frame(left, padding=6)
    f4.pack(side=tk.BOTTOM, fill=tk.X, pady=(4, 0))
    f4.columnconfigure(0, weight=1)
    f4.columnconfigure(1, weight=1)

    app.btn_start = tk.Button(
        f4, text="▶ START TEST", bg="#1b7f37", fg="#FFFFFF",
        activebackground="#15672c", activeforeground="#FFFFFF", disabledforeground="#DEE2E6",
        font=("Segoe UI", 9, "bold"), height=1, cursor="hand2", command=app.on_start
    )
    app.btn_start.grid(row=0, column=0, sticky="ew", padx=(0, 3), pady=2)

    app.btn_pause = tk.Button(
        f4, text="⏸ PAUSE", bg="#f08c00", fg="#FFFFFF",
        activebackground="#d97706", activeforeground="#FFFFFF", disabledforeground="#DEE2E6",
        font=("Segoe UI", 9, "bold"), height=1, state=tk.DISABLED, command=app.on_pause_resume
    )
    app.btn_pause.grid(row=0, column=1, sticky="ew", padx=(3, 0), pady=2)

    app.btn_stop = tk.Button(
        f4, text="■ EMERGENCY STOP", bg="#c92a2a", fg="#FFFFFF",
        activebackground="#a61e1e", activeforeground="#FFFFFF", disabledforeground="#DEE2E6",
        font=("Segoe UI", 9, "bold"), height=1, state=tk.DISABLED, command=app.on_stop
    )
    app.btn_stop.grid(row=1, column=0, columnspan=2, sticky="ew", pady=2)

    app.btn_sim_overheat = ttk.Button(f4, text="Simulate Overheat (>130°C)", command=app.on_sim_overheat)
    app.btn_sim_overheat.grid(row=2, column=0, columnspan=2, sticky="ew", pady=2)

    # --- SCROLLABLE CONTAINER FOR SECTIONS 1, 2, AND 3 ---
    left_scroll_wrap = ttk.Frame(left)
    left_scroll_wrap.pack(side=tk.TOP, fill=tk.BOTH, expand=True)

    left_canvas = tk.Canvas(left_scroll_wrap, highlightthickness=0, width=400)
    left_vbar = ttk.Scrollbar(left_scroll_wrap, orient=tk.VERTICAL, command=left_canvas.yview)
    left_inner = ttk.Frame(left_canvas)
    left_win_id = left_canvas.create_window((0, 0), window=left_inner, anchor="nw")

    def _sync_left_scroll(_evt=None):
        req_w = left_inner.winfo_reqwidth()
        req_h = left_inner.winfo_reqheight()
        vis_h = left_canvas.winfo_height()
        left_canvas.configure(scrollregion=(0, 0, req_w, max(req_h, vis_h)))
        if req_h <= vis_h:
            left_canvas.yview_moveto(0.0)

    def _on_canvas_configure(e):
        left_canvas.itemconfigure(left_win_id, width=e.width)
        _sync_left_scroll()

    left_inner.bind("<Configure>", _sync_left_scroll)
    left_canvas.bind("<Configure>", _on_canvas_configure)
    left_canvas.configure(yscrollcommand=left_vbar.set)
    left_canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
    left_vbar.pack(side=tk.RIGHT, fill=tk.Y)

    def _on_left_mousewheel(event):
        if left_inner.winfo_reqheight() <= left_canvas.winfo_height():
            left_canvas.yview_moveto(0.0)
            return
        left_canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")

    left_canvas.bind("<Enter>", lambda _e: left_canvas.bind_all("<MouseWheel>", _on_left_mousewheel))
    left_canvas.bind("<Leave>", lambda _e: left_canvas.unbind_all("<MouseWheel>"))

    # --- 1. OPERATION MODE, SAMPLE & SAVE FOLDER ---
    f1 = ttk.LabelFrame(left_inner, text="1. Operation Mode & Data Storage", padding=(6, 4))
    f1.pack(fill=tk.X, pady=2)
    f1.columnconfigure(0, minsize=120)
    f1.columnconfigure(1, weight=1)

    ttk.Label(f1, text="Mode:").grid(row=0, column=0, sticky="w")
    app.var_mode = tk.StringVar(value=config.MODE_REAL_TEST)
    app.cmb_mode = ttk.Combobox(
        f1, textvariable=app.var_mode,
        values=[
            m for m in config.OPERATION_MODES
            if config.is_real_hardware_mode(m) and not config.is_hardware_dry_run_mode(m)
        ],
        state="readonly", width=23
    )
    app.cmb_mode.grid(row=0, column=1, columnspan=2, padx=4, pady=2, sticky="ew")
    app.cmb_mode.bind("<<ComboboxSelected>>", app._on_mode_changed)

    ttk.Label(f1, text="Sample ID:").grid(row=1, column=0, sticky="w")
    app.var_sample = tk.StringVar(value="CELL_01")
    app.ent_sample = ttk.Entry(f1, textvariable=app.var_sample, width=25)
    app.ent_sample.grid(row=1, column=1, columnspan=2, padx=4, pady=2, sticky="ew")

    ttk.Label(f1, text="Operator:").grid(row=2, column=0, sticky="w")
    app.var_operator = tk.StringVar(value="")
    app.ent_operator = ttk.Entry(f1, textvariable=app.var_operator, width=25)
    app.ent_operator.grid(row=2, column=1, columnspan=2, padx=4, pady=2, sticky="ew")

    ttk.Label(f1, text="Battery/Cell Model:").grid(row=3, column=0, sticky="w")
    app.var_cell_model = tk.StringVar(value="")
    app.ent_cell_model = ttk.Entry(f1, textvariable=app.var_cell_model, width=25)
    app.ent_cell_model.grid(row=3, column=1, columnspan=2, padx=4, pady=2, sticky="ew")

    ttk.Label(f1, text="Remarks:").grid(row=4, column=0, sticky="w")
    app.var_remarks = tk.StringVar(value="")
    app.ent_remarks = ttk.Entry(f1, textvariable=app.var_remarks, width=25)
    app.ent_remarks.grid(row=4, column=1, columnspan=2, padx=4, pady=2, sticky="ew")

    ttk.Label(f1, text="Save Folder:").grid(row=5, column=0, sticky="w")
    f1.columnconfigure(1, weight=1)
    app.var_log_dir = tk.StringVar(value=config.DEFAULT_LOG_DIR)
    app.ent_log_dir = ttk.Entry(f1, textvariable=app.var_log_dir, width=20)
    app.ent_log_dir.grid(row=5, column=1, padx=(4, 2), pady=2, sticky="ew")
    app.btn_browse = ttk.Button(f1, text="Browse...", width=9, command=app.on_browse_folder)
    app.btn_browse.grid(row=5, column=2, padx=(2, 4), pady=2)
    app.var_log_dir.trace_add("write", app._on_log_dir_changed)
    app.ent_log_dir.bind("<Configure>", app._on_log_dir_changed, add="+")
    app.ent_log_dir.bind("<FocusOut>", app._on_log_dir_changed, add="+")
    app._on_log_dir_changed()

    ttk.Label(f1, text="Report Format:").grid(row=6, column=0, sticky="w")
    app.var_report_format = tk.StringVar(value="xlsx")
    app.btn_report_fmt = tk.Button(
        f1,
        text="Report: .xlsx",
        font=("Segoe UI", 8, "bold"),
        bg="#e9ecef",
        fg="#212529",
        activebackground="#dee2e6",
        activeforeground="#212529",
        relief=tk.GROOVE,
        bd=1,
        padx=6,
        pady=1,
        cursor="hand2",
        command=app.on_toggle_report_format,
    )
    app.btn_report_fmt.grid(row=6, column=1, columnspan=2, padx=4, pady=2, sticky="ew")

    app.var_ff = tk.BooleanVar(value=True)
    app.chk_ff = ttk.Checkbutton(f1, text="Fast-Forward (Dry Test only)", variable=app.var_ff)
    app.chk_ff.grid(row=7, column=0, columnspan=3, sticky="w", pady=2)
    app.chk_ff.grid_remove()

    # --- 2. Equipment Connections ---
    f2 = ttk.LabelFrame(left_inner, text="2. Equipment Connections", padding=(6, 4))
    f2.pack(fill=tk.X, pady=2)
    f2.columnconfigure(0, minsize=108)
    f2.columnconfigure(1, weight=1)
    f2.columnconfigure(2, minsize=58)

    f2_btn_bar = ttk.Frame(f2)
    f2_btn_bar.grid(row=0, column=0, columnspan=3, sticky="ew", pady=(0, 4))
    f2_btn_bar.columnconfigure(0, weight=3)
    f2_btn_bar.columnconfigure(1, weight=1)

    app.btn_verify_hw = tk.Button(
        f2_btn_bar, text="✔ VERIFY EQUIPMENT", bg="#0ca678", fg="#FFFFFF",
        activebackground="#099268", activeforeground="#FFFFFF", disabledforeground="#DEE2E6",
        font=("Segoe UI", 8, "bold"), cursor="hand2", command=app.on_verify_equipment
    )
    app.btn_verify_hw.grid(row=0, column=0, sticky="ew", padx=(0, 3))

    app.btn_detect = tk.Button(
        f2_btn_bar, text="Auto-Detect", bg="#495057", fg="#FFFFFF",
        activebackground="#343a40", activeforeground="#FFFFFF", disabledforeground="#DEE2E6",
        font=("Segoe UI", 8, "bold"), cursor="hand2", command=app.on_auto_detect
    )
    app.btn_detect.grid(row=0, column=1, sticky="ew", padx=(3, 0))

    app.var_use_chamber = tk.BooleanVar(value=True)
    app.var_ch_gpib = tk.StringVar(value=config.DEFAULT_CHAMBER_GPIB)
    app.var_psu_profile = tk.StringVar(value=config.DEFAULT_PSU_PROFILE)
    app.var_psu_ch = tk.StringVar(value=str(config.DEFAULT_PSU_CHANNEL))
    app.var_psu_gpib = tk.StringVar(value=config.DEFAULT_PSU_GPIB)
    app.var_inj_psu_profile = tk.StringVar(value=config.DEFAULT_PSU_PROFILE)
    app.var_inj_psu_ch = tk.StringVar(value=str(config.DEFAULT_PSU_CHANNEL))
    app.var_inj_psu_gpib = tk.StringVar(value=config.DEFAULT_INJ_PSU_GPIB)
    app.var_dl_profile = tk.StringVar(value=config.DEFAULT_DATALOGGER_PROFILE)
    app.var_gp10_ip = tk.StringVar(value=config.DEFAULT_GP10_IP)
    app.var_gp10_port = tk.StringVar(value=str(config.DEFAULT_GP10_PORT))
    app.var_use_scope = tk.BooleanVar(value=False)
    app.var_scope_profile = tk.StringVar(value=config.DEFAULT_SCOPE_PROFILE)
    app.var_sc_gpib = tk.StringVar(value=config.DEFAULT_SCOPE_GPIB)

    app.chk_use_chamber = ttk.Checkbutton(
        f2, text="Use Chamber PDL-3J", variable=app.var_use_chamber,
        command=app._on_toggle_chamber
    )
    app.chk_use_chamber.grid(row=1, column=0, columnspan=3, sticky="w", pady=(0, 2))

    from src.drivers.visa_utils import NO_VISA_PLACEHOLDER, sanitize_visa_address

    app._last_valid_visa = {}

    def _remember_valid_visa(var):
        val = sanitize_visa_address(var.get())
        if val:
            app._last_valid_visa[id(var)] = val

    def _on_visa_selected(var):
        cur = var.get().strip()
        if cur == NO_VISA_PLACEHOLDER:
            var.set(app._last_valid_visa.get(id(var), ""))
            return
        _remember_valid_visa(var)
        getattr(app, "_save_persisted_settings", lambda: None)()

    def _refresh_visa_dropdowns(target_cb=None, reconcile_startup=False):
        if app.var_mode.get() == config.MODE_SIMULATION:
            detected = [
                config.DEFAULT_CHAMBER_GPIB,
                config.DEFAULT_PSU_GPIB,
                config.DEFAULT_INJ_PSU_GPIB,
                config.DEFAULT_SCOPE_GPIB,
            ]
        else:
            try:
                from src.drivers.visa_utils import list_visa_resources
                detected = list_visa_resources(patterns=("USB?*::INSTR", "GPIB?*::INSTR"))
            except Exception:
                detected = []
        vals = detected if detected else [NO_VISA_PLACEHOLDER]
        targets = (
            [target_cb]
            if target_cb is not None
            else [
                getattr(app, "ent_ch_gpib", None),
                getattr(app, "ent_psu_gpib", None),
                getattr(app, "ent_inj_psu_gpib", None),
                getattr(app, "ent_sc_gpib", None),
            ]
        )
        for cb in targets:
            if cb is not None:
                try:
                    cb.config(values=vals)
                except Exception:
                    pass
        if reconcile_startup:
            live_set = set(detected)
            for _v in (app.var_ch_gpib, app.var_psu_gpib, app.var_inj_psu_gpib, app.var_sc_gpib):
                saved = app._last_valid_visa.get(id(_v), "") or sanitize_visa_address(_v.get())
                if saved:
                    app._last_valid_visa[id(_v)] = saved
                if saved and saved in live_set:
                    _v.set(saved)
                else:
                    _v.set(NO_VISA_PLACEHOLDER)
        return vals

    app._refresh_visa_dropdowns = _refresh_visa_dropdowns
    app._refresh_scope_visa_dropdown = lambda: _refresh_visa_dropdowns(getattr(app, "ent_sc_gpib", None))
    app._on_visa_selected = _on_visa_selected

    for _v in (app.var_ch_gpib, app.var_psu_gpib, app.var_inj_psu_gpib, app.var_sc_gpib):
        _remember_valid_visa(_v)

    ttk.Label(f2, text="Chamber PDL-3J:").grid(row=2, column=0, sticky="w", pady=1)
    app.ent_ch_gpib = ttk.Combobox(
        f2, textvariable=app.var_ch_gpib,
        values=[NO_VISA_PLACEHOLDER], state="normal", width=17,
    )
    app.ent_ch_gpib.config(postcommand=lambda: _refresh_visa_dropdowns(app.ent_ch_gpib))
    app.ent_ch_gpib.bind("<<ComboboxSelected>>", lambda _e: _on_visa_selected(app.var_ch_gpib))
    app.ent_ch_gpib.grid(row=2, column=1, padx=4, pady=1, sticky="ew")
    app.badge_chamber = app._make_badge(f2, 2, 2)

    ttk.Label(f2, text="PSU Type:").grid(row=3, column=0, sticky="w", pady=1)
    app.cmb_psu_profile = ttk.Combobox(
        f2, textvariable=app.var_psu_profile,
        values=list(config.PSU_PROFILES.keys()),
        state="readonly", width=27
    )
    app.cmb_psu_profile.grid(row=3, column=1, columnspan=2, padx=(4, 0), pady=1, sticky="ew")
    app.cmb_psu_profile.bind("<<ComboboxSelected>>", app._on_change_psu_profile)

    ttk.Label(f2, text="DC Power Supply:").grid(row=4, column=0, sticky="w", pady=1)
    psu_addr_frm = ttk.Frame(f2)
    psu_addr_frm.grid(row=4, column=1, padx=4, pady=1, sticky="ew")
    app.ent_psu_gpib = ttk.Combobox(
        psu_addr_frm, textvariable=app.var_psu_gpib,
        values=[NO_VISA_PLACEHOLDER], state="normal", width=11,
    )
    app.ent_psu_gpib.config(postcommand=lambda: _refresh_visa_dropdowns(app.ent_psu_gpib))
    app.ent_psu_gpib.bind("<<ComboboxSelected>>", lambda _e: _on_visa_selected(app.var_psu_gpib))
    app.ent_psu_gpib.pack(side=tk.LEFT, fill=tk.X, expand=True)
    ttk.Label(psu_addr_frm, text="Ch:").pack(side=tk.LEFT, padx=(4, 1))
    app.cmb_psu_ch = ttk.Combobox(
        psu_addr_frm, textvariable=app.var_psu_ch,
        values=["1", "2", "3", "4"], state="disabled", width=2
    )
    app.cmb_psu_ch.pack(side=tk.LEFT)
    app.badge_psu = app._make_badge(f2, 4, 2)

    ttk.Label(f2, text="Inj. PSU Type:").grid(row=5, column=0, sticky="w", pady=1)
    app.cmb_inj_psu_profile = ttk.Combobox(
        f2, textvariable=app.var_inj_psu_profile,
        values=list(config.PSU_PROFILES.keys()),
        state="disabled", width=27
    )
    app.cmb_inj_psu_profile.grid(row=5, column=1, columnspan=2, padx=(4, 0), pady=1, sticky="ew")
    app.cmb_inj_psu_profile.bind("<<ComboboxSelected>>", app._on_change_inj_psu_profile)

    ttk.Label(f2, text="Injection PSU:").grid(row=6, column=0, sticky="w", pady=1)
    inj_addr_frm = ttk.Frame(f2)
    inj_addr_frm.grid(row=6, column=1, padx=4, pady=1, sticky="ew")
    app.ent_inj_psu_gpib = ttk.Combobox(
        inj_addr_frm, textvariable=app.var_inj_psu_gpib,
        values=[NO_VISA_PLACEHOLDER], state="disabled", width=11,
    )
    app.ent_inj_psu_gpib.config(postcommand=lambda: _refresh_visa_dropdowns(app.ent_inj_psu_gpib))
    app.ent_inj_psu_gpib.bind("<<ComboboxSelected>>", lambda _e: _on_visa_selected(app.var_inj_psu_gpib))
    app.ent_inj_psu_gpib.pack(side=tk.LEFT, fill=tk.X, expand=True)
    ttk.Label(inj_addr_frm, text="Ch:").pack(side=tk.LEFT, padx=(4, 1))
    app.cmb_inj_psu_ch = ttk.Combobox(
        inj_addr_frm, textvariable=app.var_inj_psu_ch,
        values=["1", "2", "3", "4"], state="disabled", width=2
    )
    app.cmb_inj_psu_ch.pack(side=tk.LEFT)
    app.badge_inj_psu = app._make_badge(f2, 6, 2)
    app._set_badge(app.badge_inj_psu, "Disabled")

    ttk.Label(f2, text="Datalogger:").grid(row=7, column=0, sticky="w", pady=1)
    app.cmb_dl_profile = ttk.Combobox(
        f2, textvariable=app.var_dl_profile,
        values=list(config.DATALOGGER_PROFILES.keys()),
        state="readonly", width=27
    )
    app.cmb_dl_profile.grid(row=7, column=1, columnspan=2, padx=(4, 0), pady=1, sticky="ew")
    app.cmb_dl_profile.bind("<<ComboboxSelected>>", app._on_change_dl_profile)

    ttk.Label(f2, text="Datalogger IP:").grid(row=8, column=0, sticky="w", pady=1)
    app.ent_gp10_ip = ttk.Entry(f2, textvariable=app.var_gp10_ip, width=19)
    app.ent_gp10_ip.grid(row=8, column=1, padx=4, pady=1, sticky="ew")
    app.badge_gp10 = app._make_badge(f2, 8, 2)

    ttk.Label(f2, text="Port:").grid(row=9, column=0, sticky="w", pady=1)
    app.ent_gp10_port = ttk.Entry(f2, textvariable=app.var_gp10_port, width=19)
    app.ent_gp10_port.grid(row=9, column=1, padx=4, pady=1, sticky="ew")

    app.btn_cfg_gp10 = ttk.Button(
        f2, text=f"⚙ Configure {config.get_datalogger_short_name(app.var_dl_profile.get())} Channels... (4 Primary + 0 Extra)",
        command=app.on_open_gp10_setup
    )
    app.btn_cfg_gp10.grid(row=10, column=0, columnspan=3, sticky="ew", pady=(3, 1))

    app.chk_auto_cfg_dl = ttk.Checkbutton(
        f2, text="Auto-configure Datalogger on Start", variable=app.var_auto_cfg_gp10
    )
    app.chk_auto_cfg_dl.grid(row=11, column=0, columnspan=3, sticky="w", pady=(1, 2))

    app.chk_use_scope = ttk.Checkbutton(
        f2, text="Enable Oscilloscope (Optional)", variable=app.var_use_scope,
        command=app._on_toggle_scope
    )
    app.chk_use_scope.grid(row=12, column=0, columnspan=3, sticky="w", pady=(4, 1))

    ttk.Label(f2, text="Scope Type:").grid(row=13, column=0, sticky="w", pady=1)
    app.lbl_scope_profile = ttk.Label(
        f2, textvariable=app.var_scope_profile,
        foreground="#6c757d", state=tk.DISABLED,
        wraplength=260, justify=tk.LEFT
    )
    app.lbl_scope_profile.grid(row=13, column=1, columnspan=2, padx=(4, 0), pady=1, sticky="w")
    app.cmb_scope_profile = app.lbl_scope_profile

    ttk.Label(f2, text="Oscilloscope:").grid(row=14, column=0, sticky="w", pady=1)
    app.ent_sc_gpib = ttk.Combobox(
        f2, textvariable=app.var_sc_gpib,
        values=[NO_VISA_PLACEHOLDER], state="normal", width=17,
    )
    app.ent_sc_gpib.config(postcommand=lambda: _refresh_visa_dropdowns(app.ent_sc_gpib))
    app.ent_sc_gpib.grid(row=14, column=1, padx=4, pady=1, sticky="ew")
    app.ent_sc_gpib.bind("<<ComboboxSelected>>", lambda _e: _on_visa_selected(app.var_sc_gpib))
    app.badge_scope = app._make_badge(f2, 14, 2)

    app.btn_cfg_scope = ttk.Button(
        f2, text=f"⚙ Configure {config.get_scope_short_name(app.var_scope_profile.get())}...",
        command=app.on_open_scope_setup, state=tk.DISABLED
    )
    app.btn_cfg_scope.grid(row=15, column=0, columnspan=3, sticky="ew", pady=(2, 1))

    app.var_scope_auto_capture = tk.BooleanVar(value=True)
    app.is_capturing_scope = False
    frm_scope_cap = ttk.Frame(f2)
    frm_scope_cap.grid(row=16, column=0, columnspan=3, sticky="ew", pady=(1, 2))
    frm_scope_cap.columnconfigure(0, weight=1)
    frm_scope_cap.columnconfigure(1, weight=1)
    frm_scope_cap.columnconfigure(2, weight=1)

    app.btn_scope_auto = tk.Button(
        frm_scope_cap,
        text="Auto: ON",
        font=("Segoe UI", 8, "bold"),
        bg="#d3f9d8",
        fg="#2b8a3e",
        activebackground="#b2f2bb",
        activeforeground="#2b8a3e",
        relief=tk.GROOVE,
        bd=1,
        padx=4,
        pady=1,
        state=tk.DISABLED,
        command=app.on_toggle_scope_auto_capture,
    )
    app.btn_scope_auto.grid(row=0, column=0, sticky="ew", padx=(0, 2))

    app.btn_cap_png = ttk.Button(
        frm_scope_cap,
        text="cap.png",
        command=lambda: app.on_manual_scope_capture("png"),
        state=tk.DISABLED,
    )
    app.btn_cap_png.grid(row=0, column=1, sticky="ew", padx=2)

    app.btn_cap_csv = ttk.Button(
        frm_scope_cap,
        text="cap.csv",
        command=lambda: app.on_manual_scope_capture("csv"),
        state=tk.DISABLED,
    )
    app.btn_cap_csv.grid(row=0, column=2, sticky="ew", padx=(2, 0))

    # --- 3. TEST PARAMETERS ---
    f3 = ttk.LabelFrame(left_inner, text="3. Test Parameters", padding=(6, 4))
    f3.pack(fill=tk.X, pady=2)
    f3.columnconfigure(0, minsize=128)
    f3.columnconfigure(1, weight=1)

    ttk.Label(f3, text="Test Temp:").grid(row=0, column=0, sticky="w")
    app.var_temp_preset = tk.StringVar(value="Normal (23.0 °C)")
    app.cmb_temp_preset = ttk.Combobox(
        f3, textvariable=app.var_temp_preset,
        values=list(config.TEMP_PRESETS.keys()) + [config.TEMP_PRESET_CUSTOM],
        state="readonly", width=22
    )
    app.cmb_temp_preset.grid(row=0, column=1, padx=4, pady=1, sticky="ew")
    app.cmb_temp_preset.bind("<<ComboboxSelected>>", app._on_temp_preset_changed)

    app.frm_custom_temp = ttk.Frame(f3)
    app.frm_custom_temp.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(0, 1))
    ttk.Label(app.frm_custom_temp, text="Custom Temp:").pack(side=tk.LEFT)
    app.var_custom_temp = tk.StringVar(value="23.0")
    app.ent_custom_temp = ttk.Entry(
        app.frm_custom_temp, textvariable=app.var_custom_temp, width=10, state=tk.DISABLED
    )
    app.ent_custom_temp.pack(side=tk.LEFT, padx=(6, 4))
    ttk.Label(app.frm_custom_temp, text="°C (-40 to 80)").pack(side=tk.LEFT)
    app.frm_custom_temp.grid_remove()

    ttk.Label(f3, text="Soak (30-45 min):").grid(row=2, column=0, sticky="w")
    app.var_soak = tk.StringVar(value=str(config.DEFAULT_SOAK_MIN))
    app.ent_soak = ttk.Entry(f3, textvariable=app.var_soak, width=24)
    app.ent_soak.grid(row=2, column=1, padx=4, pady=1, sticky="ew")

    ttk.Label(f3, text="MOSFET Volt (V):").grid(row=3, column=0, sticky="w")
    app.var_mv = tk.StringVar(value=str(config.MOSFET_DEFAULT_VOLT))
    app.ent_mv = ttk.Entry(f3, textvariable=app.var_mv, width=24)
    app.ent_mv.grid(row=3, column=1, padx=4, pady=1, sticky="ew")

    ttk.Label(f3, text="Shunt Ratio (A/mV):").grid(row=4, column=0, sticky="w")
    app.var_shunt = tk.StringVar(value=str(config.SHUNT_RATIO_A_PER_MV))
    app.ent_shunt = ttk.Entry(f3, textvariable=app.var_shunt, width=24)
    app.ent_shunt.grid(row=4, column=1, padx=4, pady=1, sticky="ew")

    ttk.Label(f3, text="Pre-Short Delay (s):").grid(row=5, column=0, sticky="w")
    app.var_pre_short = tk.StringVar(value=str(config.DEFAULT_PRE_SHORT_DELAY_S))
    app.ent_pre_short = ttk.Entry(f3, textvariable=app.var_pre_short, width=24)
    app.ent_pre_short.grid(row=5, column=1, padx=4, pady=1, sticky="ew")

    ttk.Label(f3, text="Short Duration (min):").grid(row=6, column=0, sticky="w")
    app.var_short_dur = tk.StringVar(value=f"{config.DEFAULT_SHORT_DURATION_MIN:g}")
    app.ent_short_dur = ttk.Entry(f3, textvariable=app.var_short_dur, width=24)
    app.ent_short_dur.grid(row=6, column=1, padx=4, pady=1, sticky="ew")

    ttk.Label(f3, text="Inject Current (A):").grid(row=7, column=0, sticky="w")
    app.var_inj_curr = tk.StringVar(value=str(config.DEFAULT_INJ_CURRENT_A))
    app.ent_inj_curr = ttk.Entry(f3, textvariable=app.var_inj_curr, width=24, state=tk.DISABLED)
    app.ent_inj_curr.grid(row=7, column=1, padx=4, pady=1, sticky="ew")

    ttk.Label(f3, text="Inj. Volt Limit (V):").grid(row=8, column=0, sticky="w")
    app.var_inj_vlim = tk.StringVar(value=str(config.DEFAULT_INJ_VOLT_LIMIT_V))
    app.ent_inj_vlim = ttk.Entry(f3, textvariable=app.var_inj_vlim, width=24, state=tk.DISABLED)
    app.ent_inj_vlim.grid(row=8, column=1, padx=4, pady=1, sticky="ew")

    ttk.Label(f3, text="Dummy Cell OCV (V):").grid(row=9, column=0, sticky="w")
    app.var_dummy_ocv = tk.StringVar(value=str(config.DEFAULT_DUMMY_CELL_OCV_V))
    app.ent_dummy_ocv = ttk.Entry(f3, textvariable=app.var_dummy_ocv, width=24, state=tk.DISABLED)
    app.ent_dummy_ocv.grid(row=9, column=1, padx=4, pady=1, sticky="ew")

    ttk.Label(f3, text="Dummy Cell Current Limit (A):").grid(row=10, column=0, sticky="w")
    app.var_dummy_curr = tk.StringVar(value=str(config.DEFAULT_DUMMY_CELL_CURR_A))
    app.ent_dummy_curr = ttk.Entry(f3, textvariable=app.var_dummy_curr, width=24, state=tk.DISABLED)
    app.ent_dummy_curr.grid(row=10, column=1, padx=4, pady=1, sticky="ew")

    app.var_cutoff = tk.BooleanVar(value=True)
    app.chk_cutoff = ttk.Checkbutton(f3, text="Auto Cut-Off if Cell Temp > 130°C", variable=app.var_cutoff)
    app.chk_cutoff.grid(row=11, column=0, columnspan=2, sticky="w", pady=1)

    app.var_return_ambient = tk.BooleanVar(value=False)
    app.chk_return_ambient = ttk.Checkbutton(
        f3,
        text="Return Chamber to 23°C After Test",
        variable=app.var_return_ambient,
        command=app._on_toggle_return_ambient,
    )
    app.chk_return_ambient.grid(row=12, column=0, columnspan=2, sticky="w", pady=1)

    app.var_turn_off_chamber = tk.BooleanVar(value=False)
    app.chk_turn_off_chamber = ttk.Checkbutton(
        f3,
        text="Turn Off Chamber After Test",
        variable=app.var_turn_off_chamber,
        command=app._on_toggle_turn_off_chamber,
    )
    app.chk_turn_off_chamber.grid(row=13, column=0, columnspan=2, sticky="w", pady=1)

    # --- 4. CHAMBER RAMP TIME ---
    f4_ramp = ttk.LabelFrame(left_inner, text="4. Chamber Ramp Time", padding=(6, 4))
    f4_ramp.pack(fill=tk.X, pady=2)
    app.frm_chamber_ramp_section = f4_ramp

    frm_custom_ramp = ttk.Frame(f4_ramp)
    frm_custom_ramp.pack(fill=tk.X, pady=(1, 2))
    app.var_custom_ramp_enabled = tk.BooleanVar(value=False)
    app.chk_custom_ramp = ttk.Checkbutton(
        frm_custom_ramp,
        text="Custom Ramp Time",
        variable=app.var_custom_ramp_enabled,
        command=app._on_toggle_custom_ramp,
    )
    app.chk_custom_ramp.pack(side=tk.LEFT)
    app.var_ramp_hours = tk.IntVar(value=0)
    app.spn_ramp_hours = ttk.Spinbox(
        frm_custom_ramp, from_=0, to=48, textvariable=app.var_ramp_hours, width=3, state=tk.DISABLED
    )
    app.spn_ramp_hours.pack(side=tk.LEFT, padx=(6, 2))
    ttk.Label(frm_custom_ramp, text="hr").pack(side=tk.LEFT, padx=(0, 4))
    app.var_ramp_minutes = tk.IntVar(value=30)
    app.spn_ramp_minutes = ttk.Spinbox(
        frm_custom_ramp, from_=0, to=59, textvariable=app.var_ramp_minutes, width=3, state=tk.DISABLED
    )
    app.spn_ramp_minutes.pack(side=tk.LEFT, padx=(0, 2))
    ttk.Label(frm_custom_ramp, text="min").pack(side=tk.LEFT)

    # --- RIGHT PANEL: STATUS, METRIC CARDS, SYSTEM EVENT LOG (BOTTOM) & LIVE PLOTS ---
    top_r = ttk.Frame(right)
    top_r.pack(side=tk.TOP, fill=tk.X, pady=(0, 6))

    status_bar = ttk.Frame(top_r)
    status_bar.pack(fill=tk.X, pady=(0, 6))
    status_bar.columnconfigure(0, weight=1)
    status_bar.columnconfigure(1, weight=0)
    status_bar.columnconfigure(2, weight=0)
    status_bar.columnconfigure(3, weight=0)

    app.lbl_status = tk.Label(
        status_bar, text="STATUS: IDLE", bg="#e9ecef", fg="#212529",
        font=("Segoe UI", 11, "bold"), padx=10, pady=8, relief=tk.GROOVE,
        width=1, anchor="w",
    )
    app.lbl_status.grid(row=0, column=0, sticky="nsew")

    app.btn_test_chamber = tk.Button(
        status_bar, text="🌡 Test Chamber", bg="#e7f5ff", fg="#1864ab",
        activebackground="#d0ebff", activeforeground="#1864ab", disabledforeground="#868E96",
        font=("Segoe UI", 8, "bold"), relief=tk.RAISED, bd=1, padx=8,
        command=app.on_open_chamber_diagnostic, state=tk.DISABLED,
    )
    app.btn_test_chamber.grid(row=0, column=1, padx=(6, 0), sticky="ns")
    app.btn_test_chamber.grid_remove()

    app.btn_admin_auth = tk.Button(
        status_bar, text="🔒 Admin", bg="#e9ecef", fg="#212529",
        activebackground="#dee2e6", activeforeground="#212529", disabledforeground="#868E96",
        font=("Segoe UI", 8, "bold"), relief=tk.RAISED, bd=1, padx=8, cursor="hand2",
        command=app.on_toggle_admin_auth,
    )
    app.btn_admin_auth.grid(row=0, column=2, padx=(6, 0), sticky="ns")

    app.btn_open_logs = ttk.Button(
        status_bar, text="📂 Open Logs Folder", cursor="hand2", command=app.on_open_logs_folder
    )
    app.btn_open_logs.grid(row=0, column=3, padx=(6, 0), sticky="ns")

    cards = ttk.Frame(top_r)
    cards.pack(fill=tk.X)
    for c in range(5):
        cards.columnconfigure(c, weight=1)

    app.lbl_tcell = app._make_card(cards, 0, "CELL TEMP", "-- °C", "#d9480f")
    app.lbl_tamb  = app._make_card(cards, 1, "CHAMBER TEMP", "-- °C", "#1971c2")
    app.lbl_volt  = app._make_card(cards, 2, "CELL VOLTAGE", "-- V", "#2b8a3e")
    app.lbl_curr  = app._make_card(cards, 3, "SHORT CURRENT", "-- A", "#e67700")

    # 5th card: unified TIMER + horizontal progress bar
    soak_box = tk.Frame(cards, bd=1, relief=tk.SOLID, bg="white", padx=10, pady=6)
    soak_box.grid(row=0, column=4, padx=4, sticky="nsew")
    tk.Label(soak_box, text="TIMER", font=("Segoe UI", 8, "bold"), fg="#495057", bg="white").pack(anchor="w")
    app.lbl_soak_timer = tk.Label(
        soak_box, text="--:--", font=(app._mono_family(), 13, "bold"), fg="#495057", bg="white"
    )
    app.lbl_soak_timer.pack(anchor="e")
    app.pb_soak = ttk.Progressbar(soak_box, orient=tk.HORIZONTAL, mode="determinate", maximum=100.0)
    app.pb_soak.pack(fill=tk.X, pady=(2, 0))

    # Reserve System Event Log at bottom of Right Panel BEFORE packing Matplotlib canvas
    f5 = ttk.LabelFrame(right, text="System Event Log", padding=6)
    f5.pack(side=tk.BOTTOM, fill=tk.X, pady=(6, 0))
    app.txt_log = scrolledtext.ScrolledText(
        f5, height=6, font=("Consolas", 9), bg="#f8f9fa", fg="#212529", state=tk.DISABLED
    )
    app.txt_log.pack(fill=tk.BOTH, expand=True)

    init_plots(app, right)

    # Apply initial enabled/disabled states for optional hardware & mode
    app._on_toggle_chamber()
    app._on_change_psu_profile()
    app._on_toggle_scope()
    app._on_mode_changed()

    # Invalidate prior equipment verification whenever Mode or any Section 2 setting changes
    for _v in (
        app.var_mode,
        app.var_use_chamber, app.var_ch_gpib,
        app.var_psu_profile, app.var_psu_ch, app.var_psu_gpib,
        app.var_inj_psu_profile, app.var_inj_psu_ch, app.var_inj_psu_gpib,
        app.var_dl_profile, app.var_gp10_ip, app.var_gp10_port, app.var_auto_cfg_gp10,
        app.var_use_scope, app.var_scope_profile, app.var_sc_gpib,
    ):
        _v.trace_add("write", app._invalidate_equipment_verification)

    # Attach plain-English hover tooltips to all key interactive controls
    ToolTip(app.cmb_mode, "Choose SIMULATION (Dry Test) to practice safely without hardware, or CELL/BATTERY SHORT TEST for live lab equipment.")
    app._tt_report_fmt = ToolTip(
        app.btn_report_fmt,
        "Switch output format for all generated reports between Excel (.xlsx) and plain text (.txt) for PCs without Microsoft Excel.",
    )
    ToolTip(app.btn_verify_hw, "Verify that all currently configured instruments respond and are ready before starting a test (does not change addresses).")
    ToolTip(app.btn_detect, "Scan LAN/VISA to discover and auto-fill instrument addresses (use for initial setup or when IPs change).")
    ToolTip(app.ent_ch_gpib, "Chamber VISA address (USB0::..., GPIB0::..., TCPIP0::..., or ASRL...). Pick from dropdown after Auto-Detect or type manually.")
    ToolTip(app.ent_psu_gpib, "DC Power Supply VISA address (USB0::..., GPIB0::..., TCPIP0::..., or ASRL...). Pick from dropdown after Auto-Detect or type manually.")
    ToolTip(
        app.ent_sc_gpib,
        lambda: (
            f"Oscilloscope VISA address:\n{app.var_sc_gpib.get().strip() or '(empty)'}\n"
            "Supports USB (USBTMC), GPIB, and LAN automatically."
        ),
    )
    ToolTip(app.chk_use_chamber, "Enables Espec PDL-3J thermal ramping and soaking. Uncheck to run a room-temperature bench test using ambient reference.")
    ToolTip(app.cmb_psu_profile, "Select the programmable DC Power Supply family driving the MOSFET SSR (Standard SCPI or Dual SCPI).")
    ToolTip(app.cmb_psu_ch, "Output channel (1-2) for dual-output SCPI PSUs (e.g., E3647A/E3648A). Locked to 1 for single-output PSUs.")
    ToolTip(app.cmb_inj_psu_profile, "Constant-current Injection PSU model used ONLY in Verify Resistance (< 3mOhm) modes.")
    ToolTip(app.ent_inj_psu_gpib, "Injection PSU VISA address (USB/GPIB/LAN/COM) used ONLY in Verify Resistance (< 3mOhm) modes.")
    ToolTip(app.cmb_inj_psu_ch, "Output channel (1-4) for multi-channel Injection PSUs (active only in Verify Resistance modes).")
    ToolTip(app.ent_inj_curr, "Constant-current setpoint (1.0–50.0 A, default 10.0 A) injected through the empty 3mOhm loop during resistance verification.")
    ToolTip(app.ent_inj_vlim, "Voltage compliance limit (0.5–5.0 V, default 2.0 V) on the Injection PSU during resistance verification.")
    ToolTip(app.btn_cfg_gp10, "Configure the 4 required Primary Channels (Chamber Temp, Cell Temp, Cell Volt, Shunt mV) and add unlimited Extra Channels.")
    ToolTip(app.chk_auto_cfg_dl, "Automatically pushes your configured channel ranges to the datalogger over LAN right before starting the test.")
    ToolTip(app.chk_use_scope, "Enable an optional GPIB oscilloscope to capture millisecond-scale initial peak short-circuit current and minimum voltage.")
    ToolTip(app.btn_cfg_scope, "Customize Horizontal Scale, per-Channel Vertical Scale (Active Channels only), probe ratio and Trigger Source/Slope/Level.")
    app._tt_scope_auto = ToolTip(
        app.btn_scope_auto,
        "Toggle automatic oscilloscope capture during a test. When OFF, automatic scope arming and saving are skipped so you can capture manually.",
    )
    app._tt_cap_png = ToolTip(
        app.btn_cap_png,
        "Manually capture the current oscilloscope screen image (.png) immediately and save it to the oscilloscope folder in test_logs.",
    )
    app._tt_cap_csv = ToolTip(
        app.btn_cap_csv,
        "Manually capture the current oscilloscope waveform data (.csv) immediately and save it to the oscilloscope folder in test_logs.",
    )
    ToolTip(app.ent_pre_short, "Safe baseline logging countdown (seconds) before firing the MOSFET. Allows clean pre-short baseline recording.")
    ToolTip(app.ent_short_dur, f"Active MOSFET short-circuit duration in minutes ({config.MIN_SHORT_DURATION_MIN:g} to {config.MAX_SHORT_DURATION_MIN:g} min; decimals allowed, e.g., 0.5 = 30s).")
    ToolTip(app.ent_custom_temp, f"Custom chamber target temperature in °C (allowed safety range: {config.MIN_TEST_TEMP_C:.0f} to {config.MAX_TEST_TEMP_C:.0f} °C).")
    ToolTip(app.chk_cutoff, "Safety: Immediately turns MOSFET PSU OFF and marks FAIL if Cell Temp (or any safety-checked TC) exceeds 130°C.")
    app._tt_return_ambient = ToolTip(
        app.chk_return_ambient,
        "How to use: Check this box (enabled when Test Temp is not Normal 23.0°C) for safe post-test cooldown; "
        "selecting it automatically unchecks 'Turn Off Chamber After Test' so conflicting commands cannot be sent. "
        "What happens: Once the test finishes, the chamber stays powered ON and automatically returns to a safe "
        "23.0°C ambient temperature. If neither box is checked, the chamber holds its current test temperature.",
    )
    app._tt_turn_off_chamber = ToolTip(
        app.chk_turn_off_chamber,
        "How to use: Check this box to shut down the chamber after testing; selecting it automatically unchecks "
        "'Return Chamber to 23°C After Test' so only one post-test safety action runs. "
        "What happens: Once the test finishes, the controller immediately turns off chamber heating/cooling. "
        "If neither box is checked, the chamber remains running at its current setpoint.",
    )
    app._tt_custom_ramp = ToolTip(
        app.chk_custom_ramp,
        "How to use: Check this box to enable the 'hr' and 'min' inputs and set a custom chamber ramp duration; "
        "leave unchecked to use the default chamber ramping rule. "
        "What happens: When checked, the chamber ramps linearly from its current temperature to the target setpoint "
        "over the exact hours and minutes set (with automatic timeout adjustment and active safety cutoffs) before "
        "soaking. When unchecked, the chamber ramps immediately using the standard default rule.",
    )
    app._tt_ramp_hours = ToolTip(
        app.spn_ramp_hours,
        "How to use: First check 'Custom Ramp Time', then enter the desired ramp duration in hours (hr) and minutes (min). "
        "What happens: The controller steps the chamber temperature smoothly across this exact total duration so it reaches "
        "the target setpoint at the end of the set time (setting 0 hr 0 min commands the target setpoint immediately).",
    )
    app._tt_ramp_minutes = ToolTip(
        app.spn_ramp_minutes,
        "How to use: First check 'Custom Ramp Time', then enter the desired ramp duration in hours (hr) and minutes (min). "
        "What happens: The controller steps the chamber temperature smoothly across this exact total duration so it reaches "
        "the target setpoint at the end of the set time (setting 0 hr 0 min commands the target setpoint immediately).",
    )
    ToolTip(app.btn_start, "Start the automated 3mOhm Cell Short Circuit test sequence and begin real-time Excel/CSV logging.")
    ToolTip(app.btn_pause, "Pause or Resume the test. Safely turns MOSFET OFF while paused during Short Circuit and freezes the Soak Timer.")
    ToolTip(app.btn_stop, "EMERGENCY STOP: Immediately cuts MOSFET OFF, sets chamber to STANDBY, and saves all logged data to Excel.")
    ToolTip(app.btn_sim_overheat, "Simulation only: Injects a >130°C overheat fault to verify Auto Cut-Off and FAIL alert behavior.")
    ToolTip(app.btn_open_logs, "Open the test logs folder in File Explorer to view Excel reports and oscilloscope captures.")
    app._log_dir_tooltip = ToolTip(
        app.ent_log_dir,
        lambda: f"Save Folder path:\n{os.path.abspath(app.var_log_dir.get().strip() or config.DEFAULT_LOG_DIR)}",
    )
    app._admin_tooltip = ToolTip(
        app.btn_admin_auth,
        lambda: "Admin Bypass ON — click to log out" if app.is_admin_unlocked else "Click for Admin Login",
    )
    ToolTip(app.btn_test_chamber, "Admin-only isolated ESPEC temperature chamber diagnostic (no PSU, datalogger, or oscilloscope required).")

