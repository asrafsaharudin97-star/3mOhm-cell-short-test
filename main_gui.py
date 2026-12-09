# =====================================================================
# FILE: main_gui.py
# Block 4: User Interface (Tkinter + Matplotlib) & Thread Controller
# =====================================================================
import os
import re
import ctypes
import sys
import json
import time
import queue
import threading
from datetime import datetime
import tkinter as tk
from tkinter import ttk, messagebox, filedialog, scrolledtext, font as tkfont

import matplotlib
matplotlib.use("TkAgg")
from matplotlib.figure import Figure
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg

import config
from hardware_sim import SimulatedHardware, auto_detect_simulated
from hardware_real import RealHardware, auto_detect_real_equipment
from test_engine import AutomationEngine
from ui.widgets import ToolTip
from ui.dialogs import (
    get_operator_guide_text,
    open_scope_setup_dialog,
    open_datalogger_setup_dialog,
    show_pretest_verification_dialog,
    show_resistance_verification_dialog,
    show_admin_login_dialog,
    open_chamber_diagnostic_dialog,
)




class CellShortGUI:
    def __init__(self, root):
        self.root = root
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("CellShortAutomation.App.1")
        except Exception:
            pass
        self.root.title(f"Cell Short Automation {config.APP_VERSION}")
        self.root.geometry("1260x820")
        self.root.minsize(1024, 680)
        self._apply_window_icon()
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

        self.msg_queue = queue.Queue()
        self.stop_event = threading.Event()
        self.pause_event = threading.Event()
        self.is_running = False
        self.is_detecting = False
        self.is_verifying_hw = False
        self.equipment_verified_ok = False
        self._verified_fingerprint = None
        self.is_admin_unlocked = False
        self.admin_bypass = False
        self.is_pushing_gp10 = False
        self.is_pushing_scope = False
        self._soak_done_flag = False
        self.active_sim_hw = None
        self.engine = None
        self.worker_thread = None
        self.current_params = {}
        self._gp10_win = None
        self._scope_win = None
        self._chamber_diag_win = None

        # GP10 Primary (4 required) & Extra (dynamic) Channel Configuration
        self.gp10_core_channels = [dict(c) for c in config.DEFAULT_GP10_CORE_CHANNELS]
        self.gp10_extra_channels = [dict(c) for c in config.DEFAULT_GP10_EXTRA_CHANNELS]
        self._gp10_channels_manually_edited = False
        self.var_auto_cfg_gp10 = tk.BooleanVar(value=True)

        # Keysight MSO6104A Oscilloscope Configuration & App Settings path
        self.scope_cfg = config.load_scope_config()
        self._settings_path = None
        self._last_log_dir = None

        self.hist_t = []
        self.hist_tcell = []
        self.hist_tamb = []
        self.hist_v = []
        self.hist_i = []
        self.extra_hist = {}
        self.extra_lines = {}
        self._active_extra_modes = {}
        self._last_plot_time = 0.0
        self._plot_dirty = False

        # Disable accidental mouse-wheel value changes on all dropdowns & spinboxes globally
        # (preserves smooth parent-canvas scrolling in Sections 1-3 and covers all modal dialogs)
        for _cls in ("TCombobox", "TSpinbox", "Spinbox", "OptionMenu"):
            for _seq in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
                self.root.unbind_class(_cls, _seq)

        self._build_ui()
        self._load_persisted_settings()
        self.root.after(200, self._poll_queue)

    def _apply_window_icon(self):
        """Load custom app.ico for window titlebar and taskbar (PyInstaller --onedir compatible)."""
        candidates = []
        if getattr(sys, "frozen", False):
            meipass = getattr(sys, "_MEIPASS", None)
            if meipass:
                candidates.append(os.path.join(meipass, "app.ico"))
            candidates.append(os.path.join(os.path.dirname(sys.executable), "app.ico"))
        candidates.append(os.path.join(config.BASE_DIR, "app.ico"))
        candidates.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), "app.ico"))
        for icon_path in candidates:
            if os.path.isfile(icon_path):
                try:
                    self.root.iconbitmap(icon_path)
                    return
                except Exception:
                    pass

    def _build_about_tab(self, parent):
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

    def _build_help_tab(self, parent):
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

        self.txt_help_guide = tk.Text(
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
        self.txt_help_guide.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        vbar.config(command=self.txt_help_guide.yview)
        self.txt_help_guide.insert(tk.END, get_operator_guide_text())
        self.txt_help_guide.config(state=tk.DISABLED)

        def _on_help_wheel(event):
            self.txt_help_guide.yview_scroll(int(-1 * (event.delta / 120)), "units")
            return "break"

        self.txt_help_guide.bind("<MouseWheel>", _on_help_wheel)

    def _build_ui(self):
        self.notebook = ttk.Notebook(self.root)
        self.notebook.pack(fill=tk.BOTH, expand=True)

        tab_main = ttk.Frame(self.notebook)
        self.notebook.add(tab_main, text="  Test Automation  ")

        tab_about = ttk.Frame(self.notebook)
        self.notebook.add(tab_about, text="  About  ")
        self._build_about_tab(tab_about)

        self.tab_help = ttk.Frame(self.notebook)
        self.notebook.add(self.tab_help, text="  Help / Guide  ")
        self._build_help_tab(self.tab_help)

        left = ttk.Frame(tab_main, padding=(8, 8, 4, 8))
        left.pack(side=tk.LEFT, fill=tk.Y)

        right = ttk.Frame(tab_main, padding=(4, 8, 8, 8))
        right.pack(side=tk.RIGHT, fill=tk.BOTH, expand=True)

        # --- PINNED TEST CONTROLS (ALWAYS VISIBLE AT BOTTOM OF LEFT PANEL) ---
        f4 = ttk.Frame(left, padding=6)
        f4.pack(side=tk.BOTTOM, fill=tk.X, pady=(4, 0))
        f4.columnconfigure(0, weight=1)
        f4.columnconfigure(1, weight=1)

        self.btn_start = tk.Button(
            f4, text="▶ START TEST", bg="#1b7f37", fg="#FFFFFF",
            activebackground="#15672c", activeforeground="#FFFFFF", disabledforeground="#DEE2E6",
            font=("Segoe UI", 9, "bold"), height=1, cursor="hand2", command=self.on_start
        )
        self.btn_start.grid(row=0, column=0, sticky="ew", padx=(0, 3), pady=2)

        self.btn_pause = tk.Button(
            f4, text="⏸ PAUSE", bg="#f08c00", fg="#FFFFFF",
            activebackground="#d97706", activeforeground="#FFFFFF", disabledforeground="#DEE2E6",
            font=("Segoe UI", 9, "bold"), height=1, state=tk.DISABLED, command=self.on_pause_resume
        )
        self.btn_pause.grid(row=0, column=1, sticky="ew", padx=(3, 0), pady=2)

        self.btn_stop = tk.Button(
            f4, text="■ EMERGENCY STOP", bg="#c92a2a", fg="#FFFFFF",
            activebackground="#a61e1e", activeforeground="#FFFFFF", disabledforeground="#DEE2E6",
            font=("Segoe UI", 9, "bold"), height=1, state=tk.DISABLED, command=self.on_stop
        )
        self.btn_stop.grid(row=1, column=0, columnspan=2, sticky="ew", pady=2)

        self.btn_sim_overheat = ttk.Button(f4, text="Simulate Overheat (>130°C)", command=self.on_sim_overheat)
        self.btn_sim_overheat.grid(row=2, column=0, columnspan=2, sticky="ew", pady=2)

        # --- SCROLLABLE CONTAINER FOR SECTIONS 1, 2, AND 3 ---
        left_scroll_wrap = ttk.Frame(left)
        left_scroll_wrap.pack(side=tk.TOP, fill=tk.BOTH, expand=True)

        left_canvas = tk.Canvas(left_scroll_wrap, highlightthickness=0, width=355)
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
        f1 = ttk.LabelFrame(left_inner, text="1. Operation Mode & Data Storage", padding=6)
        f1.pack(fill=tk.X, pady=4)
        f1.columnconfigure(0, minsize=128)

        ttk.Label(f1, text="Mode:").grid(row=0, column=0, sticky="w")
        self.var_mode = tk.StringVar(value=config.MODE_REAL_TEST)
        self.cmb_mode = ttk.Combobox(
            f1, textvariable=self.var_mode,
            values=[
                m for m in config.OPERATION_MODES
                if config.is_real_hardware_mode(m) and not config.is_hardware_dry_run_mode(m)
            ],
            state="readonly", width=23
        )
        self.cmb_mode.grid(row=0, column=1, columnspan=2, padx=4, pady=2, sticky="ew")
        self.cmb_mode.bind("<<ComboboxSelected>>", self._on_mode_changed)

        ttk.Label(f1, text="Sample ID:").grid(row=1, column=0, sticky="w")
        self.var_sample = tk.StringVar(value="CELL_01")
        self.ent_sample = ttk.Entry(f1, textvariable=self.var_sample, width=25)
        self.ent_sample.grid(row=1, column=1, columnspan=2, padx=4, pady=2, sticky="ew")

        ttk.Label(f1, text="Operator:").grid(row=2, column=0, sticky="w")
        self.var_operator = tk.StringVar(value="")
        self.ent_operator = ttk.Entry(f1, textvariable=self.var_operator, width=25)
        self.ent_operator.grid(row=2, column=1, columnspan=2, padx=4, pady=2, sticky="ew")

        ttk.Label(f1, text="Battery/Cell Model:").grid(row=3, column=0, sticky="w")
        self.var_cell_model = tk.StringVar(value="")
        self.ent_cell_model = ttk.Entry(f1, textvariable=self.var_cell_model, width=25)
        self.ent_cell_model.grid(row=3, column=1, columnspan=2, padx=4, pady=2, sticky="ew")

        ttk.Label(f1, text="Remarks:").grid(row=4, column=0, sticky="w")
        self.var_remarks = tk.StringVar(value="")
        self.ent_remarks = ttk.Entry(f1, textvariable=self.var_remarks, width=25)
        self.ent_remarks.grid(row=4, column=1, columnspan=2, padx=4, pady=2, sticky="ew")

        ttk.Label(f1, text="Save Folder:").grid(row=5, column=0, sticky="w")
        f1.columnconfigure(1, weight=1)
        self.var_log_dir = tk.StringVar(value=config.DEFAULT_LOG_DIR)
        self.ent_log_dir = ttk.Entry(f1, textvariable=self.var_log_dir, width=20)
        self.ent_log_dir.grid(row=5, column=1, padx=(4, 2), pady=2, sticky="ew")
        self.btn_browse = ttk.Button(f1, text="Browse...", width=9, command=self.on_browse_folder)
        self.btn_browse.grid(row=5, column=2, padx=(2, 4), pady=2)
        self.var_log_dir.trace_add("write", self._on_log_dir_changed)
        self.ent_log_dir.bind("<Configure>", self._on_log_dir_changed, add="+")
        self.ent_log_dir.bind("<FocusOut>", self._on_log_dir_changed, add="+")
        self._on_log_dir_changed()

        self.var_ff = tk.BooleanVar(value=True)
        self.chk_ff = ttk.Checkbutton(f1, text="Fast-Forward (Dry Test only)", variable=self.var_ff)
        self.chk_ff.grid(row=6, column=0, columnspan=3, sticky="w", pady=2)

        # --- 2. Equipment Connections ---
        f2 = ttk.LabelFrame(left_inner, text="2. Equipment Connections", padding=6)
        f2.pack(fill=tk.X, pady=4)

        f2_btn_bar = ttk.Frame(f2)
        f2_btn_bar.grid(row=0, column=0, columnspan=3, sticky="ew", pady=(0, 6))
        f2_btn_bar.columnconfigure(0, weight=3)
        f2_btn_bar.columnconfigure(1, weight=1)

        self.btn_verify_hw = tk.Button(
            f2_btn_bar, text="✔ VERIFY EQUIPMENT", bg="#0ca678", fg="#FFFFFF",
            activebackground="#099268", activeforeground="#FFFFFF", disabledforeground="#DEE2E6",
            font=("Segoe UI", 8, "bold"), cursor="hand2", command=self.on_verify_equipment
        )
        self.btn_verify_hw.grid(row=0, column=0, sticky="ew", padx=(0, 3))

        self.btn_detect = tk.Button(
            f2_btn_bar, text="Auto-Detect", bg="#495057", fg="#FFFFFF",
            activebackground="#343a40", activeforeground="#FFFFFF", disabledforeground="#DEE2E6",
            font=("Segoe UI", 8, "bold"), cursor="hand2", command=self.on_auto_detect
        )
        self.btn_detect.grid(row=0, column=1, sticky="ew", padx=(3, 0))

        self.var_use_chamber = tk.BooleanVar(value=True)
        self.var_ch_gpib = tk.StringVar(value=config.DEFAULT_CHAMBER_GPIB)
        self.var_psu_profile = tk.StringVar(value=config.DEFAULT_PSU_PROFILE)
        self.var_psu_ch = tk.StringVar(value=str(config.DEFAULT_PSU_CHANNEL))
        self.var_psu_gpib = tk.StringVar(value=config.DEFAULT_PSU_GPIB)
        self.var_inj_psu_profile = tk.StringVar(value=config.DEFAULT_PSU_PROFILE)
        self.var_inj_psu_ch = tk.StringVar(value=str(config.DEFAULT_PSU_CHANNEL))
        self.var_inj_psu_gpib = tk.StringVar(value=config.DEFAULT_INJ_PSU_GPIB)
        self.var_dl_profile = tk.StringVar(value=config.DEFAULT_DATALOGGER_PROFILE)
        self.var_gp10_ip = tk.StringVar(value=config.DEFAULT_GP10_IP)
        self.var_gp10_port = tk.StringVar(value=str(config.DEFAULT_GP10_PORT))
        self.var_use_scope = tk.BooleanVar(value=False)
        self.var_scope_profile = tk.StringVar(value=config.DEFAULT_SCOPE_PROFILE)
        self.var_sc_gpib = tk.StringVar(value=config.DEFAULT_SCOPE_GPIB)

        self.chk_use_chamber = ttk.Checkbutton(
            f2, text="Use Chamber PDL-3J", variable=self.var_use_chamber,
            command=self._on_toggle_chamber
        )
        self.chk_use_chamber.grid(row=1, column=0, columnspan=3, sticky="w", pady=(0, 2))

        ttk.Label(f2, text="Chamber PDL-3J:").grid(row=2, column=0, sticky="w", pady=1)
        self.ent_ch_gpib = ttk.Combobox(
            f2, textvariable=self.var_ch_gpib,
            values=[config.DEFAULT_CHAMBER_GPIB], state="normal", width=17
        )
        self.ent_ch_gpib.grid(row=2, column=1, padx=4, pady=1, sticky="ew")
        self.badge_chamber = self._make_badge(f2, 2, 2)

        ttk.Label(f2, text="PSU Type:").grid(row=3, column=0, sticky="w", pady=1)
        self.cmb_psu_profile = ttk.Combobox(
            f2, textvariable=self.var_psu_profile,
            values=list(config.PSU_PROFILES.keys()),
            state="readonly", width=27
        )
        self.cmb_psu_profile.grid(row=3, column=1, columnspan=2, padx=(4, 0), pady=1, sticky="ew")
        self.cmb_psu_profile.bind("<<ComboboxSelected>>", self._on_change_psu_profile)

        ttk.Label(f2, text="DC Power Supply:").grid(row=4, column=0, sticky="w", pady=1)
        psu_addr_frm = ttk.Frame(f2)
        psu_addr_frm.grid(row=4, column=1, padx=4, pady=1, sticky="ew")
        self.ent_psu_gpib = ttk.Combobox(
            psu_addr_frm, textvariable=self.var_psu_gpib,
            values=[config.DEFAULT_PSU_GPIB], state="normal", width=11
        )
        self.ent_psu_gpib.pack(side=tk.LEFT, fill=tk.X, expand=True)
        ttk.Label(psu_addr_frm, text="Ch:").pack(side=tk.LEFT, padx=(4, 1))
        self.cmb_psu_ch = ttk.Combobox(
            psu_addr_frm, textvariable=self.var_psu_ch,
            values=["1", "2", "3", "4"], state="disabled", width=2
        )
        self.cmb_psu_ch.pack(side=tk.LEFT)
        self.badge_psu = self._make_badge(f2, 4, 2)

        ttk.Label(f2, text="Inj. PSU Type:").grid(row=5, column=0, sticky="w", pady=1)
        self.cmb_inj_psu_profile = ttk.Combobox(
            f2, textvariable=self.var_inj_psu_profile,
            values=list(config.PSU_PROFILES.keys()),
            state="disabled", width=27
        )
        self.cmb_inj_psu_profile.grid(row=5, column=1, columnspan=2, padx=(4, 0), pady=1, sticky="ew")
        self.cmb_inj_psu_profile.bind("<<ComboboxSelected>>", self._on_change_inj_psu_profile)

        ttk.Label(f2, text="Injection PSU:").grid(row=6, column=0, sticky="w", pady=1)
        inj_addr_frm = ttk.Frame(f2)
        inj_addr_frm.grid(row=6, column=1, padx=4, pady=1, sticky="ew")
        self.ent_inj_psu_gpib = ttk.Combobox(
            inj_addr_frm, textvariable=self.var_inj_psu_gpib,
            values=[config.DEFAULT_INJ_PSU_GPIB], state="disabled", width=11
        )
        self.ent_inj_psu_gpib.pack(side=tk.LEFT, fill=tk.X, expand=True)
        ttk.Label(inj_addr_frm, text="Ch:").pack(side=tk.LEFT, padx=(4, 1))
        self.cmb_inj_psu_ch = ttk.Combobox(
            inj_addr_frm, textvariable=self.var_inj_psu_ch,
            values=["1", "2", "3", "4"], state="disabled", width=2
        )
        self.cmb_inj_psu_ch.pack(side=tk.LEFT)
        self.badge_inj_psu = self._make_badge(f2, 6, 2)
        self._set_badge(self.badge_inj_psu, "Disabled")

        ttk.Label(f2, text="Datalogger:").grid(row=7, column=0, sticky="w", pady=1)
        self.cmb_dl_profile = ttk.Combobox(
            f2, textvariable=self.var_dl_profile,
            values=list(config.DATALOGGER_PROFILES.keys()),
            state="readonly", width=27
        )
        self.cmb_dl_profile.grid(row=7, column=1, columnspan=2, padx=(4, 0), pady=1, sticky="ew")
        self.cmb_dl_profile.bind("<<ComboboxSelected>>", self._on_change_dl_profile)

        ttk.Label(f2, text="Datalogger IP:").grid(row=8, column=0, sticky="w", pady=1)
        self.ent_gp10_ip = ttk.Entry(f2, textvariable=self.var_gp10_ip, width=19)
        self.ent_gp10_ip.grid(row=8, column=1, padx=4, pady=1)
        self.badge_gp10 = self._make_badge(f2, 8, 2)

        ttk.Label(f2, text="Port:").grid(row=9, column=0, sticky="w", pady=1)
        self.ent_gp10_port = ttk.Entry(f2, textvariable=self.var_gp10_port, width=19)
        self.ent_gp10_port.grid(row=9, column=1, padx=4, pady=1)

        self.btn_cfg_gp10 = ttk.Button(
            f2, text=f"⚙ Configure {config.get_datalogger_short_name(self.var_dl_profile.get())} Channels... (4 Primary + 0 Extra)",
            command=self.on_open_gp10_setup
        )
        self.btn_cfg_gp10.grid(row=10, column=0, columnspan=3, sticky="ew", pady=(3, 1))

        self.chk_auto_cfg_dl = ttk.Checkbutton(
            f2, text="Auto-configure Datalogger on Start", variable=self.var_auto_cfg_gp10
        )
        self.chk_auto_cfg_dl.grid(row=11, column=0, columnspan=3, sticky="w", pady=(1, 2))

        self.chk_use_scope = ttk.Checkbutton(
            f2, text="Enable Oscilloscope (Optional)", variable=self.var_use_scope,
            command=self._on_toggle_scope
        )
        self.chk_use_scope.grid(row=12, column=0, columnspan=3, sticky="w", pady=(4, 1))

        ttk.Label(f2, text="Scope Type:").grid(row=13, column=0, sticky="w", pady=1)
        self.cmb_scope_profile = ttk.Combobox(
            f2, textvariable=self.var_scope_profile,
            values=list(config.SCOPE_PROFILES.keys()),
            state="disabled", width=27
        )
        self.cmb_scope_profile.grid(row=13, column=1, columnspan=2, padx=(4, 0), pady=1, sticky="ew")
        self.cmb_scope_profile.bind("<<ComboboxSelected>>", self._on_change_scope_profile)

        ttk.Label(f2, text="Oscilloscope:").grid(row=14, column=0, sticky="w", pady=1)
        self.ent_sc_gpib = ttk.Combobox(
            f2, textvariable=self.var_sc_gpib,
            values=[config.DEFAULT_SCOPE_GPIB], state="normal", width=17
        )
        self.ent_sc_gpib.grid(row=14, column=1, padx=4, pady=1, sticky="ew")
        self.badge_scope = self._make_badge(f2, 14, 2)

        self.btn_cfg_scope = ttk.Button(
            f2, text=f"⚙ Configure {config.get_scope_short_name(self.var_scope_profile.get())}...",
            command=self.on_open_scope_setup, state=tk.DISABLED
        )
        self.btn_cfg_scope.grid(row=15, column=0, columnspan=3, sticky="ew", pady=(2, 1))

        # --- 3. TEST PARAMETERS ---
        f3 = ttk.LabelFrame(left_inner, text="3. Test Parameters", padding=6)
        f3.pack(fill=tk.X, pady=4)
        f3.columnconfigure(0, minsize=128)
        f3.columnconfigure(1, weight=1)

        ttk.Label(f3, text="Test Temp:").grid(row=0, column=0, sticky="w")
        self.var_temp_preset = tk.StringVar(value="Normal (23.0 °C)")
        self.cmb_temp_preset = ttk.Combobox(
            f3, textvariable=self.var_temp_preset,
            values=list(config.TEMP_PRESETS.keys()) + [config.TEMP_PRESET_CUSTOM],
            state="readonly", width=22
        )
        self.cmb_temp_preset.grid(row=0, column=1, padx=4, pady=2)
        self.cmb_temp_preset.bind("<<ComboboxSelected>>", self._on_temp_preset_changed)

        self.frm_custom_temp = ttk.Frame(f3)
        self.frm_custom_temp.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(0, 2))
        ttk.Label(self.frm_custom_temp, text="Custom Temp:").pack(side=tk.LEFT)
        self.var_custom_temp = tk.StringVar(value="23.0")
        self.ent_custom_temp = ttk.Entry(
            self.frm_custom_temp, textvariable=self.var_custom_temp, width=10, state=tk.DISABLED
        )
        self.ent_custom_temp.pack(side=tk.LEFT, padx=(6, 4))
        ttk.Label(self.frm_custom_temp, text="°C (-40 to 80)").pack(side=tk.LEFT)
        self.frm_custom_temp.grid_remove()

        ttk.Label(f3, text="Soak (30-45 min):").grid(row=2, column=0, sticky="w")
        self.var_soak = tk.StringVar(value=str(config.DEFAULT_SOAK_MIN))
        self.ent_soak = ttk.Entry(f3, textvariable=self.var_soak, width=24)
        self.ent_soak.grid(row=2, column=1, padx=4, pady=2)

        ttk.Label(f3, text="MOSFET Volt (V):").grid(row=3, column=0, sticky="w")
        self.var_mv = tk.StringVar(value=str(config.MOSFET_DEFAULT_VOLT))
        self.ent_mv = ttk.Entry(f3, textvariable=self.var_mv, width=24)
        self.ent_mv.grid(row=3, column=1, padx=4, pady=2)

        ttk.Label(f3, text="Shunt Ratio (A/mV):").grid(row=4, column=0, sticky="w")
        self.var_shunt = tk.StringVar(value=str(config.SHUNT_RATIO_A_PER_MV))
        self.ent_shunt = ttk.Entry(f3, textvariable=self.var_shunt, width=24)
        self.ent_shunt.grid(row=4, column=1, padx=4, pady=2)

        ttk.Label(f3, text="Pre-Short Delay (s):").grid(row=5, column=0, sticky="w")
        self.var_pre_short = tk.StringVar(value=str(config.DEFAULT_PRE_SHORT_DELAY_S))
        self.ent_pre_short = ttk.Entry(f3, textvariable=self.var_pre_short, width=24)
        self.ent_pre_short.grid(row=5, column=1, padx=4, pady=2)

        ttk.Label(f3, text="Short Duration (min):").grid(row=6, column=0, sticky="w")
        self.var_short_dur = tk.StringVar(value=f"{config.DEFAULT_SHORT_DURATION_MIN:g}")
        self.ent_short_dur = ttk.Entry(f3, textvariable=self.var_short_dur, width=24)
        self.ent_short_dur.grid(row=6, column=1, padx=4, pady=2)

        ttk.Label(f3, text="Inject Current (A):").grid(row=7, column=0, sticky="w")
        self.var_inj_curr = tk.StringVar(value=str(config.DEFAULT_INJ_CURRENT_A))
        self.ent_inj_curr = ttk.Entry(f3, textvariable=self.var_inj_curr, width=24, state=tk.DISABLED)
        self.ent_inj_curr.grid(row=7, column=1, padx=4, pady=2)

        ttk.Label(f3, text="Inj. Volt Limit (V):").grid(row=8, column=0, sticky="w")
        self.var_inj_vlim = tk.StringVar(value=str(config.DEFAULT_INJ_VOLT_LIMIT_V))
        self.ent_inj_vlim = ttk.Entry(f3, textvariable=self.var_inj_vlim, width=24, state=tk.DISABLED)
        self.ent_inj_vlim.grid(row=8, column=1, padx=4, pady=2)

        ttk.Label(f3, text="Dummy Cell OCV (V):").grid(row=9, column=0, sticky="w")
        self.var_dummy_ocv = tk.StringVar(value=str(config.DEFAULT_DUMMY_CELL_OCV_V))
        self.ent_dummy_ocv = ttk.Entry(f3, textvariable=self.var_dummy_ocv, width=24, state=tk.DISABLED)
        self.ent_dummy_ocv.grid(row=9, column=1, padx=4, pady=2)

        ttk.Label(f3, text="Dummy Cell Current Limit (A):").grid(row=10, column=0, sticky="w")
        self.var_dummy_curr = tk.StringVar(value=str(config.DEFAULT_DUMMY_CELL_CURR_A))
        self.ent_dummy_curr = ttk.Entry(f3, textvariable=self.var_dummy_curr, width=24, state=tk.DISABLED)
        self.ent_dummy_curr.grid(row=10, column=1, padx=4, pady=2)

        self.var_cutoff = tk.BooleanVar(value=True)
        self.chk_cutoff = ttk.Checkbutton(f3, text="Auto Cut-Off if Cell Temp > 130°C", variable=self.var_cutoff)
        self.chk_cutoff.grid(row=11, column=0, columnspan=2, sticky="w", pady=2)

        self.var_return_ambient = tk.BooleanVar(value=False)
        self.chk_return_ambient = ttk.Checkbutton(
            f3, text="Return Chamber to 23°C After Test", variable=self.var_return_ambient
        )
        self.chk_return_ambient.grid(row=12, column=0, columnspan=2, sticky="w", pady=2)

        # --- RIGHT PANEL: STATUS, METRIC CARDS, SYSTEM EVENT LOG (BOTTOM) & LIVE PLOTS ---
        top_r = ttk.Frame(right)
        top_r.pack(side=tk.TOP, fill=tk.X, pady=(0, 6))

        status_bar = ttk.Frame(top_r)
        status_bar.pack(fill=tk.X, pady=(0, 6))
        status_bar.columnconfigure(0, weight=1)
        status_bar.columnconfigure(1, weight=0)
        status_bar.columnconfigure(2, weight=0)
        status_bar.columnconfigure(3, weight=0)

        self.lbl_status = tk.Label(
            status_bar, text="STATUS: IDLE", bg="#e9ecef", fg="#212529",
            font=("Segoe UI", 11, "bold"), padx=10, pady=8, relief=tk.GROOVE,
            width=1, anchor="w",
        )
        self.lbl_status.grid(row=0, column=0, sticky="nsew")

        self.btn_test_chamber = tk.Button(
            status_bar, text="🌡 Test Chamber", bg="#e7f5ff", fg="#1864ab",
            activebackground="#d0ebff", activeforeground="#1864ab", disabledforeground="#868E96",
            font=("Segoe UI", 8, "bold"), relief=tk.RAISED, bd=1, padx=8,
            command=self.on_open_chamber_diagnostic, state=tk.DISABLED,
        )
        self.btn_test_chamber.grid(row=0, column=1, padx=(6, 0), sticky="ns")
        self.btn_test_chamber.grid_remove()

        self.btn_admin_auth = tk.Button(
            status_bar, text="🔒 Admin", bg="#e9ecef", fg="#212529",
            activebackground="#dee2e6", activeforeground="#212529", disabledforeground="#868E96",
            font=("Segoe UI", 8, "bold"), relief=tk.RAISED, bd=1, padx=8, cursor="hand2",
            command=self.on_toggle_admin_auth,
        )
        self.btn_admin_auth.grid(row=0, column=2, padx=(6, 0), sticky="ns")

        self.btn_open_logs = ttk.Button(
            status_bar, text="📂 Open Logs Folder", cursor="hand2", command=self.on_open_logs_folder
        )
        self.btn_open_logs.grid(row=0, column=3, padx=(6, 0), sticky="ns")

        cards = ttk.Frame(top_r)
        cards.pack(fill=tk.X)
        for c in range(5):
            cards.columnconfigure(c, weight=1)

        self.lbl_tcell = self._make_card(cards, 0, "CELL TEMP", "-- °C", "#d9480f")
        self.lbl_tamb  = self._make_card(cards, 1, "CHAMBER TEMP", "-- °C", "#1971c2")
        self.lbl_volt  = self._make_card(cards, 2, "CELL VOLTAGE", "-- V", "#2b8a3e")
        self.lbl_curr  = self._make_card(cards, 3, "SHORT CURRENT", "-- A", "#e67700")

        # 5th card: unified TIMER + horizontal progress bar
        soak_box = tk.Frame(cards, bd=1, relief=tk.SOLID, bg="white", padx=10, pady=6)
        soak_box.grid(row=0, column=4, padx=4, sticky="nsew")
        tk.Label(soak_box, text="TIMER", font=("Segoe UI", 8, "bold"), fg="#495057", bg="white").pack(anchor="w")
        self.lbl_soak_timer = tk.Label(
            soak_box, text="--:--", font=(self._mono_family(), 13, "bold"), fg="#495057", bg="white"
        )
        self.lbl_soak_timer.pack(anchor="e")
        self.pb_soak = ttk.Progressbar(soak_box, orient=tk.HORIZONTAL, mode="determinate", maximum=100.0)
        self.pb_soak.pack(fill=tk.X, pady=(2, 0))

        # Reserve System Event Log at bottom of Right Panel BEFORE packing Matplotlib canvas
        f5 = ttk.LabelFrame(right, text="System Event Log", padding=6)
        f5.pack(side=tk.BOTTOM, fill=tk.X, pady=(6, 0))
        self.txt_log = scrolledtext.ScrolledText(
            f5, height=6, font=("Consolas", 9), bg="#f8f9fa", fg="#212529", state=tk.DISABLED
        )
        self.txt_log.pack(fill=tk.BOTH, expand=True)

        self.fig = Figure(figsize=(8.0, 4.6), dpi=100)
        self.fig.subplots_adjust(hspace=0.48, right=0.89, left=0.09, top=0.92, bottom=0.11)

        self.ax_t = self.fig.add_subplot(211)
        self.ax_t.set_title("Cell/Battery & Environment Temperature Profile (°C)", fontsize=10, fontweight="bold")
        self.ax_t.set_xlabel("Elapsed Time (s)")
        self.ax_t.set_ylabel("Temperature (°C)")
        self.ax_t.grid(True, linestyle="--", alpha=0.5)
        (self.ln_tc,) = self.ax_t.plot([], [], color="#d9480f", lw=1.8, label="Cell Temp (°C)")
        (self.ln_ta,) = self.ax_t.plot([], [], color="#1971c2", ls="--", lw=1.3, label="Chamber Temp (°C)")
        self.ax_t.axhline(config.MAX_SAFE_TEMP_C, color="red", ls=":", lw=1.2, label="Fail Limit (130°C)")
        self.ax_t.set_xlim(0, 10)
        self.ax_t.legend(loc="upper right", fontsize=8)

        self.ax_v = self.fig.add_subplot(212)
        self.ax_i = self.ax_v.twinx()
        self.ax_v.set_title("Cell Voltage (V) & Short Circuit Current (A)", fontsize=10, fontweight="bold")
        self.ax_v.set_xlabel("Elapsed Time (s)")
        self.ax_v.set_ylabel("Voltage (V)", color="#2b8a3e")
        self.ax_v.ticklabel_format(useOffset=False, style="plain", axis="y")
        self.ax_v.set_xlim(0, 10)
        self.ax_v.set_ylim(0.0, 4.5)
        self.ax_i.set_ylabel("Current (A)", color="#e67700")
        self.ax_i.ticklabel_format(useOffset=False, style="plain", axis="y")
        self.ax_i.set_ylim(0.0, 10.0)
        self.ax_v.grid(True, linestyle="--", alpha=0.5)
        (self.ln_v,) = self.ax_v.plot([], [], color="#2b8a3e", lw=1.8, label="Voltage (V)")
        (self.ln_i,) = self.ax_i.plot([], [], color="#e67700", lw=1.8, label="Current (A)")
        self._update_vi_legend()

        self.canvas = FigureCanvasTkAgg(self.fig, master=right)
        self.canvas.get_tk_widget().pack(fill=tk.BOTH, expand=True)

        # Apply initial enabled/disabled states for optional hardware & mode
        self._on_toggle_chamber()
        self._on_change_psu_profile()
        self._on_toggle_scope()
        self._on_mode_changed()

        # Invalidate prior equipment verification whenever Mode or any Section 2 setting changes
        for _v in (
            self.var_mode,
            self.var_use_chamber, self.var_ch_gpib,
            self.var_psu_profile, self.var_psu_ch, self.var_psu_gpib,
            self.var_inj_psu_profile, self.var_inj_psu_ch, self.var_inj_psu_gpib,
            self.var_dl_profile, self.var_gp10_ip, self.var_gp10_port, self.var_auto_cfg_gp10,
            self.var_use_scope, self.var_scope_profile, self.var_sc_gpib,
        ):
            _v.trace_add("write", self._invalidate_equipment_verification)

        # Attach plain-English hover tooltips to all key interactive controls
        ToolTip(self.cmb_mode, "Choose SIMULATION (Dry Test) to practice safely without hardware, or CELL/BATTERY SHORT TEST for live lab equipment.")
        ToolTip(self.btn_verify_hw, "Verify that all currently configured instruments respond and are ready before starting a test (does not change addresses).")
        ToolTip(self.btn_detect, "Scan LAN/VISA to discover and auto-fill instrument addresses (use for initial setup or when IPs change).")
        ToolTip(self.ent_ch_gpib, "Chamber VISA address (USB0::..., GPIB0::..., TCPIP0::..., or ASRL...). Pick from dropdown after Auto-Detect or type manually.")
        ToolTip(self.ent_psu_gpib, "DC Power Supply VISA address (USB0::..., GPIB0::..., TCPIP0::..., or ASRL...). Pick from dropdown after Auto-Detect or type manually.")
        ToolTip(self.ent_sc_gpib, "Oscilloscope VISA address (USB0::..., GPIB0::..., or TCPIP0::...). Supports USB-B (USBTMC), GPIB, and LAN automatically.")
        ToolTip(self.chk_use_chamber, "Enables Espec PDL-3J thermal ramping and soaking. Uncheck to run a room-temperature bench test using ambient reference.")
        ToolTip(self.cmb_psu_profile, "Select the programmable DC Power Supply family driving the MOSFET SSR (Standard SCPI, Dual SCPI, or HP Legacy Single/Multi-Channel).")
        ToolTip(self.cmb_psu_ch, "Output channel (1-4) for multi-channel PSUs (e.g., E3647A/E3648A, HP 6621A/6624A). Locked to 1 for single-output PSUs.")
        ToolTip(self.cmb_inj_psu_profile, "Constant-current Injection PSU model used ONLY in Verify Resistance (< 3mOhm) modes.")
        ToolTip(self.ent_inj_psu_gpib, "Injection PSU VISA address (USB/GPIB/LAN/COM) used ONLY in Verify Resistance (< 3mOhm) modes.")
        ToolTip(self.cmb_inj_psu_ch, "Output channel (1-4) for multi-channel Injection PSUs (active only in Verify Resistance modes).")
        ToolTip(self.ent_inj_curr, "Constant-current setpoint (1.0–50.0 A, default 10.0 A) injected through the empty 3mOhm loop during resistance verification.")
        ToolTip(self.ent_inj_vlim, "Voltage compliance limit (0.5–5.0 V, default 2.0 V) on the Injection PSU during resistance verification.")
        ToolTip(self.btn_cfg_gp10, "Configure the 4 required Primary Channels (Chamber Temp, Cell Temp, Cell Volt, Shunt mV) and add unlimited Extra Channels.")
        ToolTip(self.chk_auto_cfg_dl, "Automatically pushes your configured channel ranges to the datalogger over LAN right before starting the test.")
        ToolTip(self.chk_use_scope, "Enable an optional GPIB oscilloscope to capture millisecond-scale initial peak short-circuit current and minimum voltage.")
        ToolTip(self.btn_cfg_scope, "Customize Horizontal Scale, per-Channel Vertical Scale (Active Channels only), probe ratio and Trigger Source/Slope/Level.")
        ToolTip(self.ent_pre_short, "Safe baseline logging countdown (seconds) before firing the MOSFET. Allows clean pre-short baseline recording.")
        ToolTip(self.ent_short_dur, f"Active MOSFET short-circuit duration in minutes ({config.MIN_SHORT_DURATION_MIN:g} to {config.MAX_SHORT_DURATION_MIN:g} min; decimals allowed, e.g., 0.5 = 30s).")
        ToolTip(self.ent_custom_temp, f"Custom chamber target temperature in °C (allowed safety range: {config.MIN_TEST_TEMP_C:.0f} to {config.MAX_TEST_TEMP_C:.0f} °C).")
        ToolTip(self.chk_cutoff, "Safety: Immediately turns MOSFET PSU OFF and marks FAIL if Cell Temp (or any safety-checked TC) exceeds 130°C.")
        ToolTip(self.chk_return_ambient, "Optional post-test chamber safety: commands the chamber setpoint back to 23.0°C after the test finishes.")
        ToolTip(self.btn_start, "Start the automated 3mOhm Cell Short Circuit test sequence and begin real-time Excel/CSV logging.")
        ToolTip(self.btn_pause, "Pause or Resume the test. Safely turns MOSFET OFF while paused during Short Circuit and freezes the Soak Timer.")
        ToolTip(self.btn_stop, "EMERGENCY STOP: Immediately cuts MOSFET OFF, sets chamber to STANDBY, and saves all logged data to Excel.")
        ToolTip(self.btn_sim_overheat, "Simulation only: Injects a >130°C overheat fault to verify Auto Cut-Off and FAIL alert behavior.")
        ToolTip(self.btn_open_logs, "Open the test logs folder in File Explorer to view Excel reports and oscilloscope captures.")
        self._log_dir_tooltip = ToolTip(
            self.ent_log_dir,
            lambda: f"Save Folder path:\n{os.path.abspath(self.var_log_dir.get().strip() or config.DEFAULT_LOG_DIR)}",
        )
        self._admin_tooltip = ToolTip(
            self.btn_admin_auth,
            lambda: "Admin Bypass ON — click to log out" if self.is_admin_unlocked else "Click for Admin Login",
        )
        ToolTip(self.btn_test_chamber, "Admin-only isolated ESPEC temperature chamber diagnostic (no PSU, datalogger, or oscilloscope required).")

    def _get_connection_fingerprint(self):
        """Return a hashable snapshot of Mode & Section 2 equipment/channel configuration."""
        def _freeze_ch_list(ch_list):
            return tuple(
                tuple(sorted((k, tuple(v) if isinstance(v, (list, tuple)) else v) for k, v in ch.items()))
                for ch in ch_list
            )

        return (
            self.var_mode.get(),
            bool(self.var_use_chamber.get()),
            self.var_ch_gpib.get().strip(),
            self.var_psu_profile.get(),
            self.var_psu_ch.get(),
            self.var_psu_gpib.get().strip(),
            self.var_inj_psu_profile.get(),
            self.var_inj_psu_ch.get(),
            self.var_inj_psu_gpib.get().strip(),
            self.var_dl_profile.get(),
            self.var_gp10_ip.get().strip(),
            self.var_gp10_port.get().strip(),
            bool(self.var_auto_cfg_gp10.get()),
            bool(self.var_use_scope.get()),
            self.var_scope_profile.get(),
            self.var_sc_gpib.get().strip(),
            _freeze_ch_list(self.gp10_core_channels),
            _freeze_ch_list(self.gp10_extra_channels),
            json.dumps(self.scope_cfg, sort_keys=True, default=str),
        )

    def _invalidate_equipment_verification(self, *_args):
        self.equipment_verified_ok = False
        self._verified_fingerprint = None

    def on_open_help(self):
        self.notebook.select(self.tab_help)

    def on_open_chamber_diagnostic(self):
        if not self.is_admin_unlocked or self.is_running:
            return
        open_chamber_diagnostic_dialog(self)

    def on_toggle_admin_auth(self):
        if self.is_running:
            return
        if not self.is_admin_unlocked:
            if show_admin_login_dialog(self):
                self.is_admin_unlocked = True
                self.admin_bypass = True
                self.btn_admin_auth.config(
                    text="🔓 Admin ON", bg="#d9480f", fg="#FFFFFF",
                    activebackground="#b83b0b", activeforeground="#FFFFFF", cursor="hand2",
                )
                self.btn_test_chamber.config(state=tk.NORMAL, cursor="hand2")
                self.btn_test_chamber.grid()
                self.cmb_mode.config(values=config.OPERATION_MODES)
                self._append_log("Admin Login succeeded. Simulation Mode & Hardware Dry-Run unlocked; Pre-check bypass enabled.")
        else:
            was_dry = config.is_hardware_dry_run_mode(self.var_mode.get())
            self.is_admin_unlocked = False
            self.admin_bypass = False
            if self._chamber_diag_win is not None and self._chamber_diag_win.winfo_exists():
                self._chamber_diag_win._diag_close()
            self.btn_test_chamber.config(state=tk.DISABLED, cursor="")
            self.btn_test_chamber.grid_remove()
            self.btn_admin_auth.config(
                text="🔒 Admin", bg="#e9ecef", fg="#212529",
                activebackground="#dee2e6", activeforeground="#212529", cursor="hand2",
            )
            operator_modes = [
                m for m in config.OPERATION_MODES
                if config.is_real_hardware_mode(m) and not config.is_hardware_dry_run_mode(m)
            ]
            self.cmb_mode.config(values=operator_modes)
            if self.var_mode.get() not in operator_modes:
                self.var_mode.set(config.MODE_REAL_TEST)
            self._on_mode_changed()
            if was_dry:
                self._append_log("Admin Logout: Hardware Dry-Run (PSU Dummy) automatically reset to CELL/BATTERY SHORT TEST.")
            self._append_log("Admin Logout complete. Simulation Mode locked & Pre-check bypass disabled.")

    def _set_test_params_state(self, enabled: bool):
        mode_str = self.var_mode.get()
        is_res = config.is_verify_resistance_mode(mode_str)
        is_dry = config.is_hardware_dry_run_mode(mode_str)
        if is_dry and not self.is_admin_unlocked:
            self.var_mode.set(config.MODE_REAL_TEST)
            self._on_mode_changed()
            self._append_log("Blocked Hardware Dry-Run (PSU Dummy): Admin Login required.")
            messagebox.showwarning("Admin Required", "Hardware Dry-Run (PSU Dummy) is restricted to Admin Login.")
            return
        if enabled:
            ch_on = self.var_use_chamber.get()
            allow_temp = ch_on and (not self.is_running)
            self.cmb_temp_preset.config(state="readonly" if allow_temp else tk.DISABLED)
            self._sync_custom_temp_widget(params_enabled=not self.is_running)
            self.ent_soak.config(state=tk.NORMAL if ch_on else tk.DISABLED)
            self.ent_mv.config(state=tk.NORMAL)
            self.ent_shunt.config(state=tk.NORMAL)
            self.ent_pre_short.config(state=tk.DISABLED if is_res else tk.NORMAL)
            self.ent_short_dur.config(state=tk.DISABLED if is_res else tk.NORMAL)
            self.ent_inj_curr.config(state=tk.NORMAL if is_res else tk.DISABLED)
            self.ent_inj_vlim.config(state=tk.NORMAL if is_res else tk.DISABLED)
            self.ent_dummy_ocv.config(state=tk.NORMAL if is_dry else tk.DISABLED)
            self.ent_dummy_curr.config(state=tk.NORMAL if is_dry else tk.DISABLED)
            self.chk_cutoff.config(state=tk.DISABLED if is_res else tk.NORMAL)
            self.chk_return_ambient.config(state=tk.NORMAL if (ch_on and not is_res) else tk.DISABLED)
        else:
            self.cmb_temp_preset.config(state=tk.DISABLED)
            self._sync_custom_temp_widget(params_enabled=False)
            self.ent_soak.config(state=tk.DISABLED)
            self.ent_mv.config(state=tk.DISABLED)
            self.ent_shunt.config(state=tk.DISABLED)
            self.ent_pre_short.config(state=tk.DISABLED)
            self.ent_short_dur.config(state=tk.DISABLED)
            self.ent_inj_curr.config(state=tk.DISABLED)
            self.ent_inj_vlim.config(state=tk.DISABLED)
            self.ent_dummy_ocv.config(state=tk.DISABLED)
            self.ent_dummy_curr.config(state=tk.DISABLED)
            self.chk_cutoff.config(state=tk.DISABLED)
            self.chk_return_ambient.config(state=tk.DISABLED)

    def _on_mode_changed(self, _evt=None):
        mode = self.var_mode.get()
        is_real = config.is_real_hardware_mode(mode)
        is_res = config.is_verify_resistance_mode(mode)
        is_dry = config.is_hardware_dry_run_mode(mode)
        if not self.is_admin_unlocked and is_dry:
            self.var_mode.set(config.MODE_REAL_TEST)
            mode = config.MODE_REAL_TEST
            is_dry = False
        needs_inj_psu = is_res or is_dry

        if is_real:
            self.var_ff.set(False)
            self.chk_ff.config(state=tk.DISABLED)
            self.btn_sim_overheat.config(state=tk.DISABLED)
        else:
            self.chk_ff.config(state=tk.DISABLED if self.is_running else tk.NORMAL)
            self.btn_sim_overheat.config(state=tk.DISABLED if is_res else tk.NORMAL)

        if not self.is_running:
            if needs_inj_psu:
                self.cmb_inj_psu_profile.config(state="readonly")
                self.ent_inj_psu_gpib.config(state="normal")
                self._on_change_inj_psu_profile()
                if self.badge_inj_psu.cget("text") == "Disabled":
                    self._set_badge(self.badge_inj_psu, "--")
            else:
                self.cmb_inj_psu_profile.config(state=tk.DISABLED)
                self.ent_inj_psu_gpib.config(state=tk.DISABLED)
                self.cmb_inj_psu_ch.config(state=tk.DISABLED)
                self._set_badge(self.badge_inj_psu, "Disabled")
            self._set_test_params_state(True)

    def _make_badge(self, parent, row, col):
        lbl = tk.Label(
            parent, text="--", width=9, font=("Segoe UI", 8, "bold"),
            bg="#e9ecef", fg="#495057", relief=tk.SOLID, bd=1, padx=3, pady=1
        )
        lbl.grid(row=row, column=col, padx=(2, 0), pady=1)
        return lbl

    def _set_badge(self, badge, state):
        styles = {
            "OK": ("OK", "#d3f9d8", "#2b8a3e"),
            "ERR": ("ERR", "#ffe3e3", "#c92a2a"),
            "Not Found": ("Not Found", "#ffe3e3", "#c92a2a"),
            "Scan...": ("Scan...", "#fff3bf", "#d9480f"),
            "Check...": ("Check...", "#fff3bf", "#d9480f"),
            "Disabled": ("Disabled", "#e9ecef", "#495057"),
            "--": ("--", "#e9ecef", "#495057"),
        }
        txt, bg, fg = styles.get(state, styles["--"])
        badge.config(text=txt, bg=bg, fg=fg)

    def _set_setup_sections_state(self, enabled: bool):
        if enabled:
            self.cmb_mode.config(state="readonly")
            self.ent_sample.config(state=tk.NORMAL)
            self.ent_operator.config(state=tk.NORMAL)
            self.ent_cell_model.config(state=tk.NORMAL)
            self.ent_remarks.config(state=tk.NORMAL)
            self.ent_log_dir.config(state=tk.NORMAL)
            self.btn_browse.config(state=tk.NORMAL)
            self.btn_detect.config(state=tk.NORMAL)
            self.btn_verify_hw.config(state=tk.NORMAL)
            self.btn_admin_auth.config(state=tk.NORMAL)
            self.btn_test_chamber.config(state=tk.NORMAL if self.is_admin_unlocked else tk.DISABLED)
            self.chk_use_chamber.config(state=tk.NORMAL)
            self.cmb_psu_profile.config(state="readonly")
            self.ent_psu_gpib.config(state="normal")
            self.cmb_dl_profile.config(state="readonly")
            self.ent_gp10_ip.config(state=tk.NORMAL)
            self.ent_gp10_port.config(state=tk.NORMAL)
            self.btn_cfg_gp10.config(state=tk.NORMAL)
            self.chk_auto_cfg_dl.config(state=tk.NORMAL)
            self.chk_use_scope.config(state=tk.NORMAL)
            self._on_toggle_chamber()
            self._on_toggle_scope()
            self._on_change_psu_profile()
            self._on_mode_changed()
        else:
            for w in (
                self.cmb_mode, self.ent_sample, self.ent_operator, self.ent_cell_model, self.ent_remarks,
                self.ent_log_dir, self.btn_browse, self.chk_ff,
                self.btn_detect, self.btn_verify_hw, self.btn_admin_auth, self.btn_test_chamber, self.chk_use_chamber, self.ent_ch_gpib,
                self.cmb_psu_profile, self.ent_psu_gpib, self.cmb_psu_ch,
                self.cmb_inj_psu_profile, self.ent_inj_psu_gpib, self.cmb_inj_psu_ch,
                self.cmb_dl_profile, self.ent_gp10_ip, self.ent_gp10_port,
                self.btn_cfg_gp10, self.chk_auto_cfg_dl,
                self.chk_use_scope, self.cmb_scope_profile, self.ent_sc_gpib, self.btn_cfg_scope,
            ):
                w.config(state=tk.DISABLED)

    def _sync_custom_temp_widget(self, params_enabled=None):
        """Show and enable Custom Temp entry only when 'Custom' is selected and controls are unlocked."""
        is_custom = self.var_temp_preset.get() == config.TEMP_PRESET_CUSTOM
        if is_custom:
            self.frm_custom_temp.grid()
        else:
            self.frm_custom_temp.grid_remove()
        if params_enabled is None:
            params_enabled = not self.is_running
        allow_entry = is_custom and bool(params_enabled) and (not self.is_running) and self.var_use_chamber.get()
        self.ent_custom_temp.config(state=tk.NORMAL if allow_entry else tk.DISABLED)

    def _on_temp_preset_changed(self, _evt=None):
        self._sync_custom_temp_widget()

    def _on_toggle_chamber(self):
        if self.is_running:
            return
        enabled = self.var_use_chamber.get()
        self.ent_ch_gpib.config(state=tk.NORMAL if enabled else tk.DISABLED)
        self.cmb_temp_preset.config(state="readonly" if enabled else tk.DISABLED)
        self._sync_custom_temp_widget(params_enabled=True)
        self.ent_soak.config(state=tk.NORMAL if enabled else tk.DISABLED)
        is_res = config.is_verify_resistance_mode(self.var_mode.get())
        self.chk_return_ambient.config(state=tk.NORMAL if (enabled and not is_res) else tk.DISABLED)
        if not enabled:
            self._set_badge(self.badge_chamber, "Disabled")
        elif self.badge_chamber.cget("text") == "Disabled":
            self._set_badge(self.badge_chamber, "--")

    def _on_toggle_scope(self):
        if self.is_running:
            return
        enabled = self.var_use_scope.get()
        self.cmb_scope_profile.config(state="readonly" if enabled else tk.DISABLED)
        self.ent_sc_gpib.config(state=tk.NORMAL if enabled else tk.DISABLED)
        self.btn_cfg_scope.config(state=tk.NORMAL if enabled else tk.DISABLED)
        if not enabled:
            self._set_badge(self.badge_scope, "Disabled")
        elif self.badge_scope.cget("text") == "Disabled":
            self._set_badge(self.badge_scope, "--")

    def on_open_scope_setup(self):
        open_scope_setup_dialog(self)

    def on_push_scope_config(self):
        if self.is_pushing_scope or self.is_running:
            return
        try:
            shunt_ratio = float(self.var_shunt.get().strip())
        except ValueError:
            shunt_ratio = config.SHUNT_RATIO_A_PER_MV

        cfg = dict(self.scope_cfg)
        cfg["scope_gpib"] = self.var_sc_gpib.get().strip()
        cfg["scope_profile"] = self.var_scope_profile.get()
        is_real = config.is_real_hardware_mode(self.var_mode.get())

        self.is_pushing_scope = True
        self._append_log(f"Syncing configuration to Scope ({cfg['scope_profile']})...")

        def _push_scope_worker():
            try:
                hw = RealHardware(shunt_ratio=shunt_ratio) if is_real else SimulatedHardware(shunt_ratio=shunt_ratio)
                msg = hw.apply_scope_settings(cfg, initial_ocv=4.2, shunt_ratio=shunt_ratio)
                self.msg_queue.put(("SCOPE_CFG_DONE", (True, msg)))
            except Exception as e:
                self.msg_queue.put(("SCOPE_CFG_DONE", (False, f"SCOPE CONFIG ERROR: {e}")))

        threading.Thread(target=_push_scope_worker, daemon=True).start()

    def on_clear_scope_errors(self):
        if self.is_pushing_scope or self.is_running:
            return
        sc_addr = self.var_sc_gpib.get().strip()
        is_real = config.is_real_hardware_mode(self.var_mode.get())
        self.is_pushing_scope = True
        self._append_log(f"Clearing Scope error queue (*CLS) on {sc_addr}...")

        def _clear_worker():
            try:
                hw = RealHardware() if is_real else SimulatedHardware()
                msg = hw.clear_scope_errors(scope_gpib=sc_addr)
                self.msg_queue.put(("SCOPE_CFG_DONE", (True, msg)))
            except Exception as e:
                self.msg_queue.put(("SCOPE_CFG_DONE", (False, f"SCOPE CLEAR ERROR: {e}")))

        threading.Thread(target=_clear_worker, daemon=True).start()

    def _on_change_psu_profile(self, _evt=None):
        prof = config.PSU_PROFILES.get(
            self.var_psu_profile.get(),
            config.PSU_PROFILES[config.DEFAULT_PSU_PROFILE],
        )
        if prof.get("multi_channel", False):
            max_ch = int(prof.get("max_ch", 2))
            vals = [str(i) for i in range(1, max_ch + 1)]
            self.cmb_psu_ch.config(values=vals, state="readonly")
            if self.var_psu_ch.get() not in vals:
                self.var_psu_ch.set("1")
        else:
            self.var_psu_ch.set("1")
            self.cmb_psu_ch.config(values=["1"], state="disabled")

    def _on_change_inj_psu_profile(self, _evt=None):
        is_res = config.is_verify_resistance_mode(self.var_mode.get())
        prof = config.PSU_PROFILES.get(
            self.var_inj_psu_profile.get(),
            config.PSU_PROFILES[config.DEFAULT_PSU_PROFILE],
        )
        if prof.get("multi_channel", False):
            max_ch = int(prof.get("max_ch", 2))
            vals = [str(i) for i in range(1, max_ch + 1)]
            self.cmb_inj_psu_ch.config(
                values=vals,
                state="readonly" if (is_res and not self.is_running) else "disabled",
            )
            if self.var_inj_psu_ch.get() not in vals:
                self.var_inj_psu_ch.set("1")
        else:
            self.var_inj_psu_ch.set("1")
            self.cmb_inj_psu_ch.config(values=["1"], state="disabled")

    def _on_change_dl_profile(self, _evt=None):
        prof = config.DATALOGGER_PROFILES.get(self.var_dl_profile.get())
        if prof:
            self.var_gp10_port.set(str(prof["default_port"]))
        self._update_gp10_btn_label()

    def _on_change_scope_profile(self, _evt=None):
        self._update_scope_btn_label()

    def _update_gp10_btn_label(self):
        en_extra = sum(1 for c in self.gp10_extra_channels if c.get("enabled", True))
        dl_short = config.get_datalogger_short_name(self.var_dl_profile.get())
        self.btn_cfg_gp10.config(text=f"⚙ Configure {dl_short} Channels... (4 Primary + {en_extra} Extra)")

    def _update_scope_btn_label(self):
        sc_short = config.get_scope_short_name(self.var_scope_profile.get())
        self.btn_cfg_scope.config(text=f"⚙ Configure {sc_short}...")

    @staticmethod
    def _sanitize_label(raw):
        cleaned = re.sub(r"[^A-Za-z0-9_]+", "_", raw.strip()).strip("_")
        return cleaned

    def on_open_gp10_setup(self):
        open_datalogger_setup_dialog(self)

    def on_push_gp10_config(self):
        if self.is_pushing_gp10 or self.is_running:
            return
        try:
            gp10_port = int(self.var_gp10_port.get().strip())
        except ValueError:
            messagebox.showerror("Input Error", "Datalogger Port must be a valid integer.")
            return

        gp10_ip = self.var_gp10_ip.get().strip()
        dl_profile = self.var_dl_profile.get()
        core_copy = [dict(c) for c in self.gp10_core_channels]
        extra_copy = [dict(c) for c in self.gp10_extra_channels]
        is_real = config.is_real_hardware_mode(self.var_mode.get())

        self.is_pushing_gp10 = True
        self._append_log(f"Pushing channel configuration to {dl_profile}...")

        def _push_worker():
            try:
                hw = RealHardware() if is_real else SimulatedHardware()
                hw.datalogger_profile = dl_profile
                if is_real:
                    hw.gp10_ip = gp10_ip
                    hw.gp10_port = gp10_port
                msg = hw.configure_gp10(core_copy, extra_copy)
                self.msg_queue.put(("GP10_CFG_DONE", (True, msg)))
            except Exception as e:
                self.msg_queue.put(("GP10_CFG_DONE", (False, f"DATALOGGER CONFIG ERROR: {e}")))

        threading.Thread(target=_push_worker, daemon=True).start()

    def on_auto_detect(self):
        if self.is_detecting or self.is_verifying_hw or self.is_running:
            return
        try:
            gp10_port = int(self.var_gp10_port.get().strip())
        except ValueError:
            messagebox.showerror("Input Error", "Datalogger Port must be a valid integer.")
            return

        self.is_detecting = True
        self.btn_detect.config(state=tk.DISABLED, text="Scanning...")
        self.btn_verify_hw.config(state=tk.DISABLED)

        self._set_badge(self.badge_chamber, "Scan..." if self.var_use_chamber.get() else "Disabled")
        self._set_badge(self.badge_psu, "Scan...")
        is_res = config.is_verify_resistance_mode(self.var_mode.get())
        self._set_badge(self.badge_inj_psu, "Scan..." if is_res else "Disabled")
        self._set_badge(self.badge_gp10, "Scan...")
        self._set_badge(self.badge_scope, "Scan..." if self.var_use_scope.get() else "Disabled")

        is_real = config.is_real_hardware_mode(self.var_mode.get())
        psu_profile = self.var_psu_profile.get()
        dl_profile = self.var_dl_profile.get()
        sc_profile = self.var_scope_profile.get()

        def _scan_worker():
            try:
                if not is_real:
                    res = auto_detect_simulated(
                        gp10_port=gp10_port,
                        datalogger_profile=dl_profile,
                        scope_profile=sc_profile,
                        psu_profile=psu_profile,
                    )
                else:
                    res = auto_detect_real_equipment(gp10_port=gp10_port)
            except Exception as e:
                res = {
                    "chamber": {"found": False, "address": "", "info": str(e)},
                    "psu": {"found": False, "address": "", "info": str(e)},
                    "gp10": {"found": False, "address": "", "info": str(e)},
                    "scope": {"found": False, "address": "", "info": str(e)},
                    "logs": [f"AUTO-DETECT ERROR: {e}"],
                }
            self.msg_queue.put(("DETECT_DONE", res))

        threading.Thread(target=_scan_worker, daemon=True).start()

    def on_verify_equipment(self):
        if self.is_verifying_hw or self.is_detecting or self.is_running:
            return
        try:
            gp10_port = int(self.var_gp10_port.get().strip())
        except ValueError:
            messagebox.showerror("Input Error", "Datalogger Port must be a valid integer.")
            return

        mode_str = self.var_mode.get()
        is_real = config.is_real_hardware_mode(mode_str)
        is_res = config.is_verify_resistance_mode(mode_str)
        is_dry = config.is_hardware_dry_run_mode(mode_str)
        if is_dry and not self.is_admin_unlocked:
            self.var_mode.set(config.MODE_REAL_TEST)
            self._on_mode_changed()
            self._append_log("Blocked Hardware Dry-Run (PSU Dummy): Admin Login required.")
            messagebox.showwarning("Admin Required", "Hardware Dry-Run (PSU Dummy) is restricted to Admin Login.")
            return
        needs_inj_psu = is_res or is_dry
        use_chamber = self.var_use_chamber.get()
        use_scope = self.var_use_scope.get()

        try:
            shunt_ratio = float(self.var_shunt.get().strip())
        except ValueError:
            shunt_ratio = config.SHUNT_RATIO_A_PER_MV

        cfg = {
            "chamber_gpib": self.var_ch_gpib.get().strip(),
            "psu_profile": self.var_psu_profile.get(),
            "psu_channel": int(self.var_psu_ch.get() or 1),
            "psu_gpib": self.var_psu_gpib.get().strip(),
            "inj_psu_profile": self.var_inj_psu_profile.get(),
            "inj_psu_channel": int(self.var_inj_psu_ch.get() or 1),
            "inj_psu_gpib": self.var_inj_psu_gpib.get().strip(),
            "datalogger_profile": self.var_dl_profile.get(),
            "gp10_ip": self.var_gp10_ip.get().strip(),
            "gp10_port": gp10_port,
            "core_channels": [dict(c) for c in self.gp10_core_channels],
            "extra_channels": [dict(c) for c in self.gp10_extra_channels],
            "scope_profile": self.var_scope_profile.get(),
            "scope_gpib": self.var_sc_gpib.get().strip(),
        }

        self.is_verifying_hw = True
        verify_fp = self._get_connection_fingerprint()
        self.btn_verify_hw.config(state=tk.DISABLED, text="Verifying...")
        self.btn_detect.config(state=tk.DISABLED)

        self._set_badge(self.badge_chamber, "Check..." if use_chamber else "Disabled")
        self._set_badge(self.badge_psu, "Check...")
        self._set_badge(self.badge_inj_psu, "Check..." if needs_inj_psu else "Disabled")
        self._set_badge(self.badge_gp10, "Check...")
        self._set_badge(self.badge_scope, "Check..." if use_scope else "Disabled")

        def _verify_worker():
            try:
                hw = RealHardware(shunt_ratio=shunt_ratio) if is_real else SimulatedHardware(shunt_ratio=shunt_ratio)
                report = hw.verify_equipment(
                    cfg,
                    use_chamber=use_chamber,
                    use_scope=use_scope,
                    check_inj_psu=needs_inj_psu,
                )
            except Exception as e:
                report = {
                    "all_ok": False,
                    "items": {
                        "psu": {"status": "ERROR", "detail": str(e)},
                        "gp10": {"status": "ERROR", "detail": str(e)},
                        "chamber": {"status": "ERROR" if use_chamber else "DISABLED", "detail": str(e)},
                        "scope": {"status": "ERROR" if use_scope else "DISABLED", "detail": str(e)},
                    },
                    "snapshot": None,
                    "logs": [f"VERIFY EQUIPMENT ERROR: {e}"],
                }
                if needs_inj_psu:
                    report["items"]["inj_psu"] = {"status": "ERROR", "detail": str(e)}
            report["fingerprint"] = verify_fp
            self.msg_queue.put(("VERIFY_HW_DONE", report))

        threading.Thread(target=_verify_worker, daemon=True).start()

    def _mono_family(self):
        if not hasattr(self, "_cached_mono_family"):
            try:
                fams = set(tkfont.families(self.root))
                self._cached_mono_family = "Consolas" if "Consolas" in fams else "Courier New"
            except Exception:
                self._cached_mono_family = "Courier New"
        return self._cached_mono_family

    def _make_card(self, parent, col, title, init_text, color):
        box = tk.Frame(parent, bd=1, relief=tk.SOLID, bg="white", padx=10, pady=6)
        box.grid(row=0, column=col, padx=4, sticky="nsew")
        tk.Label(box, text=title, font=("Segoe UI", 8, "bold"), fg="#495057", bg="white").pack(anchor="w")
        lbl = tk.Label(box, text=init_text, font=(self._mono_family(), 15, "bold"), fg=color, bg="white")
        lbl.pack(anchor="e")
        return lbl

    def _append_log(self, text):
        ts = datetime.now().strftime("%H:%M:%S")
        self.txt_log.config(state=tk.NORMAL)
        self.txt_log.insert(tk.END, f"[{ts}] {text}\n")
        line_count = int(self.txt_log.index("end-1c").split(".")[0])
        if line_count > 1500:
            excess = line_count - 1500
            self.txt_log.delete("1.0", f"{excess + 1}.0")
        self.txt_log.see(tk.END)
        self.txt_log.config(state=tk.DISABLED)

    def _on_log_dir_changed(self, *_args):
        """Auto-scroll Save Folder entry to the end so the target folder name is always visible."""
        if hasattr(self, "ent_log_dir"):
            def _scroll_end():
                try:
                    self.ent_log_dir.icursor(tk.END)
                    self.ent_log_dir.xview_moveto(1.0)
                except Exception:
                    pass
            _scroll_end()
            try:
                self.ent_log_dir.after_idle(_scroll_end)
            except Exception:
                pass

    def on_open_logs_folder(self):
        """Open the most recent run's log subfolder (or base test_logs folder) in File Explorer."""
        if self._last_log_dir and os.path.isdir(self._last_log_dir):
            target_dir = self._last_log_dir
        else:
            target_dir = self.var_log_dir.get().strip() or config.DEFAULT_LOG_DIR
            try:
                os.makedirs(target_dir, exist_ok=True)
            except Exception as exc:
                messagebox.showerror(
                    "Open Logs Folder Failed",
                    f"Could not create or access logs folder '{target_dir}':\n{exc}",
                )
                return
        try:
            os.startfile(target_dir)
        except Exception as exc:
            messagebox.showerror(
                "Open Logs Folder Failed",
                f"Could not open logs folder '{target_dir}':\n{exc}",
            )

    def on_browse_folder(self):
        current_dir = self.var_log_dir.get().strip()
        os.makedirs(config.DEFAULT_LOG_DIR, exist_ok=True)
        init_dir = current_dir if os.path.isdir(current_dir) else config.BASE_DIR
        selected = filedialog.askdirectory(title="Select Excel Report Save Folder", initialdir=init_dir)
        if selected:
            self.var_log_dir.set(os.path.normpath(selected))
            self._append_log(f"Excel report save folder updated: {self.var_log_dir.get()}")

    def on_sim_overheat(self):
        if isinstance(self.active_sim_hw, SimulatedHardware) and self.is_running:
            self.active_sim_hw.inject_overheat = True
            self._append_log("SIMULATION: Overheat fault (>130°C) injected.")
        else:
            messagebox.showinfo("Info", "Only active while SIMULATION mode is running.")

    def _show_pretest_verification_modal(
        self, sample_id, mode_str, use_chamber, target_temp, soak_min, pre_short_delay_s, mosfet_v
    ):
        return show_pretest_verification_dialog(
            self, sample_id, mode_str, use_chamber, target_temp, soak_min, pre_short_delay_s, mosfet_v
        )

    def _read_and_validate_test_params(self):
        """Parse and validate Section 3 test parameters; returns dict or None on validation error."""
        preset_key = self.var_temp_preset.get()
        try:
            if preset_key == config.TEMP_PRESET_CUSTOM:
                target_temp = config.validate_test_temp(self.var_custom_temp.get())
            else:
                target_temp = config.TEMP_PRESETS.get(preset_key)
                if target_temp is None:
                    nums = re.findall(r"[-+]?\d*\.\d+|[-+]?\d+", preset_key)
                    target_temp = float(nums[0]) if nums else 23.0
                target_temp = config.validate_test_temp(target_temp)
        except ValueError as exc:
            messagebox.showerror("Test Temperature Out of Range", str(exc))
            return None

        try:
            soak_min = float(self.var_soak.get()) if self.var_use_chamber.get() else 0.0
            mosfet_v = float(self.var_mv.get())
            shunt_ratio = float(self.var_shunt.get())
            pre_short_delay_s = float(self.var_pre_short.get())
        except ValueError:
            messagebox.showerror(
                "Input Error",
                "Soak time, MOSFET Voltage, Shunt Ratio, and Pre-Short Delay must be numeric."
            )
            return None

        if soak_min < 0 or pre_short_delay_s < 0 or shunt_ratio <= 0:
            messagebox.showerror(
                "Input Error",
                "Soak time and Pre-Short Delay must be >= 0, and Shunt Ratio must be > 0."
            )
            return None

        if not (config.MOSFET_MIN_VOLT <= mosfet_v <= config.MOSFET_MAX_VOLT):
            messagebox.showerror(
                "MOSFET Voltage Out of Range",
                f"MOSFET control voltage must be between {config.MOSFET_MIN_VOLT}V and {config.MOSFET_MAX_VOLT}V."
            )
            return None

        inj_current_a = config.DEFAULT_INJ_CURRENT_A
        inj_volt_limit = config.DEFAULT_INJ_VOLT_LIMIT_V
        if config.is_verify_resistance_mode(self.var_mode.get()):
            try:
                inj_current_a = float(self.var_inj_curr.get())
                inj_volt_limit = float(self.var_inj_vlim.get())
            except ValueError:
                messagebox.showerror(
                    "Input Error",
                    "Inject Current (A) and Inj. Volt Limit (V) must be numeric."
                )
                return None
            if not (config.MIN_INJ_CURRENT_A <= inj_current_a <= config.MAX_INJ_CURRENT_A):
                messagebox.showerror(
                    "Inject Current Out of Range",
                    f"Inject Current must be between {config.MIN_INJ_CURRENT_A}A and {config.MAX_INJ_CURRENT_A}A."
                )
                return None
            if not (config.MIN_INJ_VOLT_LIMIT_V <= inj_volt_limit <= config.MAX_INJ_VOLT_LIMIT_V):
                messagebox.showerror(
                    "Injection Voltage Limit Out of Range",
                    f"Injection Voltage Limit must be between {config.MIN_INJ_VOLT_LIMIT_V}V and {config.MAX_INJ_VOLT_LIMIT_V}V."
                )
                return None

        dummy_ocv_v = config.DEFAULT_DUMMY_CELL_OCV_V
        dummy_curr_a = config.DEFAULT_DUMMY_CELL_CURR_A
        if config.is_hardware_dry_run_mode(self.var_mode.get()):
            try:
                dummy_ocv_v = float(self.var_dummy_ocv.get())
                dummy_curr_a = float(self.var_dummy_curr.get())
            except ValueError:
                messagebox.showerror(
                    "Input Error",
                    "Dummy Cell OCV (V) and Dummy Cell Current Limit (A) must be numeric."
                )
                return None
            if not (0.0 < dummy_ocv_v <= 60.0) or not (0.0 < dummy_curr_a <= 50.0):
                messagebox.showerror(
                    "Dummy Cell Input Out of Range",
                    "Dummy Cell OCV must be in (0, 60.0] V and Current Limit must be in (0, 50.0] A."
                )
                return None

        short_duration_min = config.DEFAULT_SHORT_DURATION_MIN
        if not config.is_verify_resistance_mode(self.var_mode.get()):
            try:
                short_duration_min = config.validate_short_duration_min(self.var_short_dur.get())
            except ValueError as exc:
                messagebox.showerror("Short Duration Out of Range", str(exc))
                return None

        return {
            "target_temp": target_temp,
            "soak_min": soak_min,
            "mosfet_v": mosfet_v,
            "shunt_ratio": shunt_ratio,
            "pre_short_delay_s": pre_short_delay_s,
            "short_duration_min": short_duration_min,
            "short_duration_s": short_duration_min * 60.0,
            "auto_cutoff": self.var_cutoff.get(),
            "return_chamber_ambient": bool(self.var_return_ambient.get()),
            "inj_current_a": inj_current_a,
            "inj_volt_limit": inj_volt_limit,
            "dummy_ocv_v": dummy_ocv_v,
            "dummy_curr_a": dummy_curr_a,
            "verify_warmup_s": config.VERIFY_RES_WARMUP_S,
            "verify_duration_s": config.VERIFY_RES_DURATION_S,
        }

    def on_start(self):
        if self.is_running:
            return

        mode_str = self.var_mode.get()
        is_real = config.is_real_hardware_mode(mode_str)
        needs_verify = is_real and (
            not self.equipment_verified_ok
            or self._get_connection_fingerprint() != self._verified_fingerprint
        )
        if needs_verify:
            if self.admin_bypass:
                self._append_log("[ADMIN BYPASS] Skipping mandatory VERIFY EQUIPMENT gate.")
            else:
                messagebox.showwarning(
                    "Equipment Verification Required",
                    "Please click '✔ VERIFY EQUIPMENT' and confirm all connected instruments pass before starting a live hardware test."
                )
                return

        validated = self._read_and_validate_test_params()
        if validated is None:
            return
        target_temp = validated["target_temp"]
        soak_min = validated["soak_min"]
        mosfet_v = validated["mosfet_v"]
        shunt_ratio = validated["shunt_ratio"]
        pre_short_delay_s = validated["pre_short_delay_s"]
        inj_current_a = validated["inj_current_a"]
        inj_volt_limit = validated["inj_volt_limit"]

        sample_id = self.var_sample.get().strip() or "SAMPLE"
        use_chamber = self.var_use_chamber.get()
        is_res = config.is_verify_resistance_mode(mode_str)
        is_dry = config.is_hardware_dry_run_mode(mode_str)
        if is_dry and not self.is_admin_unlocked:
            self.var_mode.set(config.MODE_REAL_TEST)
            self._on_mode_changed()
            self._append_log("Blocked Hardware Dry-Run (PSU Dummy): Admin Login required.")
            messagebox.showwarning("Admin Required", "Hardware Dry-Run (PSU Dummy) is restricted to Admin Login.")
            return

        if is_res or is_dry:
            psu_addr = self.var_psu_gpib.get().strip()
            inj_addr = self.var_inj_psu_gpib.get().strip()
            psu_ch = int(self.var_psu_ch.get() or 1)
            inj_ch = int(self.var_inj_psu_ch.get() or 1)
            if psu_addr.upper() == inj_addr.upper() and psu_ch == inj_ch:
                other_name = "Dummy Cell PSU" if is_dry else "Injection PSU"
                if self.admin_bypass:
                    self._append_log(
                        f"[ADMIN BYPASS] MOSFET PSU and {other_name} share {psu_addr} Ch{psu_ch} — continuing."
                    )
                else:
                    messagebox.showerror(
                        "PSU Configuration Conflict",
                        f"MOSFET PSU and {other_name} cannot use the same address/channel.\n\n"
                        "Please assign a different VISA address (e.g., GPIB0::6::INSTR) or a different channel on a multi-channel PSU."
                    )
                    return

        if self.admin_bypass:
            self._append_log("[ADMIN BYPASS] Skipped Mandatory Pre-Test Safety Verification dialog.")
        elif is_res:
            if not show_resistance_verification_dialog(
                self, sample_id, mode_str, mosfet_v, inj_current_a, inj_volt_limit
            ):
                self._append_log("Resistance verification cancelled at Mandatory Safety Verification.")
                return
            confirm_ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            self._append_log(
                f"RESISTANCE CHECK VERIFICATION CONFIRMED ({confirm_ts}): "
                "All 3 safety checks acknowledged. Launching dual-PSU verification."
            )
        else:
            # Mandatory upfront pre-test verification gate (strictly before test_engine starts)
            if not self._show_pretest_verification_modal(
                sample_id, mode_str, use_chamber, target_temp, soak_min, pre_short_delay_s, mosfet_v
            ):
                self._append_log("Test start cancelled at Mandatory Pre-Test Safety Verification.")
                return

            confirm_ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            self._append_log(
                f"PRE-TEST VERIFICATION CONFIRMED ({confirm_ts}): "
                "All 3 safety checks acknowledged. Launching automated test sequence."
            )

        log_dir = self.var_log_dir.get().strip() or config.DEFAULT_LOG_DIR

        self.hist_t.clear()
        self.hist_tcell.clear()
        self.hist_tamb.clear()
        self.hist_v.clear()
        self.hist_i.clear()
        self.extra_hist.clear()
        self._last_plot_time = 0.0
        self._plot_dirty = False

        # Reset dynamic extra channel plot lines on both Temperature & Voltage subplots
        for _ax_tag, ln in self.extra_lines.values():
            try:
                ln.remove()
            except Exception:
                pass
        self.extra_lines.clear()
        self._active_extra_modes = {
            c["label"]: c.get("mode", "TC")
            for c in self.gp10_extra_channels
            if c.get("enabled", True)
        }
        self.ax_t.set_xlim(0, 10)
        self.ax_v.set_xlim(0, 10)
        self.ax_v.set_ylim(0.0, 4.5)
        self.ax_i.set_ylim(0.0, 10.0)
        self.ax_t.legend(loc="upper right", fontsize=8)
        self._update_vi_legend()
        self.canvas.draw_idle()

        self.is_running = True
        self._soak_done_flag = False
        self.lbl_soak_timer.config(text="--:--", fg="#495057")
        self.pb_soak["value"] = 0
        self.stop_event.clear()
        self.pause_event.clear()
        self._set_setup_sections_state(False)
        self._set_test_params_state(False)
        if is_real or is_res:
            self.btn_sim_overheat.config(state=tk.DISABLED)
        self.btn_start.config(state=tk.DISABLED)
        self.btn_pause.config(state=tk.NORMAL, text="⏸ PAUSE", bg="#f08c00")
        self.btn_stop.config(state=tk.NORMAL)

        params = {
            "mode": mode_str,
            "sample_id": sample_id,
            "operator": self.var_operator.get().strip(),
            "cell_model": self.var_cell_model.get().strip(),
            "remarks": self.var_remarks.get().strip(),
            "log_dir": log_dir,
            "target_temp": target_temp,
            "soak_min": soak_min,
            "mosfet_v": mosfet_v,
            "shunt_ratio": shunt_ratio,
            "pre_short_delay_s": pre_short_delay_s,
            "short_duration_min": validated["short_duration_min"],
            "short_duration_s": validated["short_duration_s"],
            "inj_current_a": inj_current_a,
            "inj_volt_limit": inj_volt_limit,
            "dummy_ocv_v": validated["dummy_ocv_v"],
            "dummy_curr_a": validated["dummy_curr_a"],
            "verify_warmup_s": config.VERIFY_RES_WARMUP_S,
            "verify_duration_s": config.VERIFY_RES_DURATION_S,
            "use_chamber": self.var_use_chamber.get(),
            "use_scope": self.var_use_scope.get(),
            "fast_forward": self.var_ff.get() and (not is_real),
            "auto_cutoff": self.var_cutoff.get(),
            "return_chamber_ambient": bool(self.var_return_ambient.get()),
            "chamber_gpib": self.var_ch_gpib.get().strip(),
            "psu_profile": self.var_psu_profile.get(),
            "psu_channel": int(self.var_psu_ch.get() or 1),
            "psu_gpib": self.var_psu_gpib.get().strip(),
            "inj_psu_profile": self.var_inj_psu_profile.get(),
            "inj_psu_channel": int(self.var_inj_psu_ch.get() or 1),
            "inj_psu_gpib": self.var_inj_psu_gpib.get().strip(),
            "datalogger_profile": self.var_dl_profile.get(),
            "gp10_ip": self.var_gp10_ip.get().strip(),
            "gp10_port": self.var_gp10_port.get().strip(),
            "core_channels": [dict(c) for c in self.gp10_core_channels],
            "extra_channels": [dict(c) for c in self.gp10_extra_channels],
            "auto_config_gp10": self.var_auto_cfg_gp10.get(),
            "scope_profile": self.var_scope_profile.get(),
            "scope_gpib": self.var_sc_gpib.get().strip(),
            "scope_cfg": dict(self.scope_cfg),
            "admin_bypass": self.admin_bypass,
            "is_admin_unlocked": bool(self.is_admin_unlocked),
            "hardware_dry_run": bool(is_dry and self.is_admin_unlocked),
        }

        self.current_params = dict(params)
        self._save_persisted_settings()
        engine = AutomationEngine(self.msg_queue, self.stop_event, self.pause_event)
        self.engine = engine

        def _runner():
            engine.run_sequence(params)

        th = threading.Thread(target=_runner, daemon=True)
        self.worker_thread = th
        th.start()

        # Bind simulator reference for overheat fault testing
        if not is_real:
            self.root.after(450, lambda: self._bind_sim_ref(engine))

    def _bind_sim_ref(self, engine):
        if isinstance(engine.hw, SimulatedHardware) and self.is_running:
            self.active_sim_hw = engine.hw

    def on_pause_resume(self):
        if not self.is_running:
            return
        if not self.pause_event.is_set():
            self.pause_event.set()
            self.btn_pause.config(text="▶ RESUME", bg="#1971c2")
            self._set_test_params_state(True)
            self._append_log("TEST PAUSED by user. Section 3 (Test Parameters) unlocked for adjustment.")
        else:
            updated = self._read_and_validate_test_params()
            if updated is None:
                return
            updated.pop("target_temp", None)
            if self.engine is not None:
                changes = self.engine.update_params(updated)
                if changes:
                    self._append_log(f"Parameters updated during PAUSE: {', '.join(changes)}")
            self.current_params.update(updated)
            self._set_test_params_state(False)
            self.pause_event.clear()
            self.btn_pause.config(text="⏸ PAUSE", bg="#f08c00")
            self._append_log("TEST RESUMED by user.")

    def on_stop(self):
        if self.is_running:
            self.pause_event.clear()
            self.stop_event.set()
            self.lbl_soak_timer.config(text="--:--", fg="#495057")
            self.pb_soak["value"] = 0.0
            self._append_log("EMERGENCY STOP pressed!")

    @staticmethod
    def _downsample(arr, step):
        if step <= 1 or len(arr) <= 2:
            return arr
        sliced = arr[::step]
        if (len(arr) - 1) % step != 0:
            sliced = sliced + [arr[-1]]
        return sliced

    def _update_vi_legend(self):
        h_v, l_v = self.ax_v.get_legend_handles_labels()
        h_i, l_i = self.ax_i.get_legend_handles_labels()
        self.ax_v.legend(h_v + h_i, l_v + l_i, loc="upper left", fontsize=8)

    def _poll_queue(self):
        force_redraw = False
        while not self.msg_queue.empty():
            tag, payload = self.msg_queue.get_nowait()
            if tag == "LOG":
                self._append_log(payload)
            elif tag == "STATUS":
                txt, bg, fg = payload
                self.lbl_status.config(text=txt, bg=bg, fg=fg)
            elif tag == "SOAK_TIMER":
                rem_sec, total_sec, state_str = payload
                sec_i = max(0, int(round(rem_sec)))
                if sec_i >= 3600:
                    time_str = f"{sec_i // 3600:02d}:{(sec_i % 3600) // 60:02d}:{sec_i % 60:02d}"
                else:
                    time_str = f"{sec_i // 60:02d}:{sec_i % 60:02d}"
                pct = 100.0 * (1.0 - (rem_sec / total_sec)) if total_sec and total_sec > 0 else 0.0
                pct = max(0.0, min(100.0, pct))
                if state_str in ("SKIPPED", "WAITING", "RESET"):
                    self.lbl_soak_timer.config(text="--:--", fg="#495057")
                    self.pb_soak["value"] = 0.0
                elif state_str == "ACTIVE":
                    self.lbl_soak_timer.config(text=time_str, fg="#5f3dc4")
                    self.pb_soak["value"] = pct
                elif state_str == "PAUSED":
                    self.lbl_soak_timer.config(text=f"{time_str} (PAUSED)", fg="#d9480f")
                elif state_str == "DONE":
                    self.lbl_soak_timer.config(text="00:00", fg="#2b8a3e")
                    self.pb_soak["value"] = 100.0
                    self._soak_done_flag = True
                elif state_str == "PRE_SHORT":
                    self.lbl_soak_timer.config(text=f"{max(0.0, float(rem_sec)):.1f}s", fg="#d9480f")
                    self.pb_soak["value"] = pct
                elif state_str == "PRE_SHORT_PAUSED":
                    self.lbl_soak_timer.config(text=f"{max(0.0, float(rem_sec)):.1f}s (PAUSED)", fg="#d9480f")
                elif state_str == "SHORT_ACTIVE":
                    self.lbl_soak_timer.config(text=time_str, fg="#c92a2a")
                    self.pb_soak["value"] = pct
                elif state_str == "SHORT_PAUSED":
                    self.lbl_soak_timer.config(text=f"{time_str} (PAUSED)", fg="#d9480f")
                elif state_str == "RES_WARMUP":
                    self.lbl_soak_timer.config(text=f"{max(0.0, float(rem_sec)):.1f}s", fg="#d9480f")
                    self.pb_soak["value"] = pct
                elif state_str == "RES_MEASURE":
                    self.lbl_soak_timer.config(text=time_str, fg="#5f3dc4")
                    self.pb_soak["value"] = pct
                elif state_str == "RES_PAUSED":
                    self.lbl_soak_timer.config(text=f"{time_str} (PAUSED)", fg="#d9480f")
            elif tag == "DATA":
                el, tc, ta, vc, ia, extras, txt, bg, fg = payload
                self.lbl_status.config(text=txt, bg=bg, fg=fg)
                self.lbl_tcell.config(text=f"{tc:.2f} °C")
                self.lbl_tamb.config(text=f"{ta:.2f} °C")
                self.lbl_volt.config(text=f"{vc:.4f} V")
                self.lbl_curr.config(text=f"{ia:.2f} A")

                self.hist_t.append(el)
                self.hist_tcell.append(tc)
                self.hist_tamb.append(ta)
                self.hist_v.append(vc)
                self.hist_i.append(ia)
                if isinstance(extras, dict):
                    extra_palette = ["#2b8a3e", "#9c36b5", "#0b7285", "#e67700", "#c2255c", "#5c940d", "#364fc7"]
                    legend_t_dirty = False
                    legend_v_dirty = False
                    for lbl, val in extras.items():
                        if not isinstance(val, (int, float)):
                            continue
                        series = self.extra_hist.setdefault(lbl, {"t": [], "v": []})
                        series["t"].append(el)
                        series["v"].append(val)
                        if lbl not in self.extra_lines:
                            mode = self._active_extra_modes.get(
                                lbl, "VOLT" if "volt" in lbl.lower() else "TC"
                            )
                            color = extra_palette[len(self.extra_lines) % len(extra_palette)]
                            if mode == "VOLT":
                                (ln,) = self.ax_v.plot([], [], color=color, lw=1.3, ls=":", label=f"{lbl} (V)")
                                self.extra_lines[lbl] = ("volt", ln)
                                legend_v_dirty = True
                            else:
                                (ln,) = self.ax_t.plot([], [], color=color, lw=1.4, ls="-.", label=f"{lbl} (°C)")
                                self.extra_lines[lbl] = ("temp", ln)
                                legend_t_dirty = True
                    if legend_t_dirty:
                        self.ax_t.legend(loc="upper right", fontsize=8)
                    if legend_v_dirty:
                        self._update_vi_legend()
                self._plot_dirty = True
            elif tag == "DETECT_DONE":
                res = payload
                self.is_detecting = False
                if not self.is_running:
                    self.btn_detect.config(state=tk.NORMAL, text="Auto-Detect")
                    self.btn_verify_hw.config(state=tk.NORMAL)

                for line in res.get("logs", []):
                    self._append_log(line)

                all_visa = [
                    item["address"]
                    for item in res.get("all_visa_resources", [])
                    if isinstance(item, dict) and item.get("address")
                ]

                def _ordered_vals(primary_addr, fallback_default):
                    vals = []
                    for a in ([primary_addr] if primary_addr else []) + all_visa + [fallback_default]:
                        if a and a not in vals:
                            vals.append(a)
                    return vals

                if self.var_use_chamber.get():
                    ch = res.get("chamber", {})
                    ch_addr = ch.get("address", "") if ch.get("found") else ""
                    self.ent_ch_gpib.config(values=_ordered_vals(ch_addr, config.DEFAULT_CHAMBER_GPIB))
                    if ch_addr:
                        self.var_ch_gpib.set(ch_addr)
                        self._set_badge(self.badge_chamber, "OK")
                    else:
                        self._set_badge(self.badge_chamber, "Not Found")
                else:
                    self._set_badge(self.badge_chamber, "Disabled")

                psu = res.get("psu", {})
                psu_addr = (psu.get("address") or psu.get("addr") or "") if psu.get("found") else ""
                self.ent_psu_gpib.config(values=_ordered_vals(psu_addr, config.DEFAULT_PSU_GPIB))
                if psu_addr:
                    det_psu_prof = psu.get("psu_profile") or psu.get("profile")
                    if det_psu_prof in config.PSU_PROFILES:
                        self.var_psu_profile.set(det_psu_prof)
                        self._on_change_psu_profile()
                    self.var_psu_gpib.set(psu_addr)
                    self._set_badge(self.badge_psu, "OK")
                else:
                    self._set_badge(self.badge_psu, "Not Found")

                inj_psu = res.get("inj_psu", {})
                inj_addr = (inj_psu.get("address") or inj_psu.get("addr") or "") if inj_psu.get("found") else ""
                self.ent_inj_psu_gpib.config(values=_ordered_vals(inj_addr, config.DEFAULT_INJ_PSU_GPIB))
                if config.is_verify_resistance_mode(self.var_mode.get()):
                    if inj_addr:
                        det_inj_prof = inj_psu.get("psu_profile") or inj_psu.get("profile")
                        if det_inj_prof in config.PSU_PROFILES:
                            self.var_inj_psu_profile.set(det_inj_prof)
                            self._on_change_inj_psu_profile()
                        self.var_inj_psu_gpib.set(inj_addr)
                        self._set_badge(self.badge_inj_psu, "OK")
                    else:
                        self._set_badge(self.badge_inj_psu, "Not Found")
                else:
                    self._set_badge(self.badge_inj_psu, "Disabled")

                gp10 = res.get("gp10", {})
                if gp10.get("found") and gp10.get("address"):
                    if gp10.get("profile") in config.DATALOGGER_PROFILES:
                        self.var_dl_profile.set(gp10["profile"])
                    self.var_gp10_ip.set(gp10["address"])
                    if gp10.get("port"):
                        self.var_gp10_port.set(str(gp10["port"]))
                    self._update_gp10_btn_label()
                    self._set_badge(self.badge_gp10, "OK")
                else:
                    self._set_badge(self.badge_gp10, "Not Found")

                if self.var_use_scope.get():
                    sc = res.get("scope", {})
                    sc_addr = sc.get("address", "") if sc.get("found") else ""
                    self.ent_sc_gpib.config(values=_ordered_vals(sc_addr, config.DEFAULT_SCOPE_GPIB))
                    if sc_addr:
                        if sc.get("profile") in config.SCOPE_PROFILES:
                            self.var_scope_profile.set(sc["profile"])
                        self.var_sc_gpib.set(sc_addr)
                        self._update_scope_btn_label()
                        self._set_badge(self.badge_scope, "OK")
                    else:
                        self._set_badge(self.badge_scope, "Not Found")
                else:
                    self._set_badge(self.badge_scope, "Disabled")
                self._invalidate_equipment_verification()
                self._append_log(
                    "Auto-Detect complete. Review detected addresses and click '✔ VERIFY EQUIPMENT' "
                    "before starting a live hardware test."
                )
            elif tag == "VERIFY_HW_DONE":
                report = payload if isinstance(payload, dict) else {}
                self.is_verifying_hw = False
                if not self.is_running:
                    self.btn_verify_hw.config(state=tk.NORMAL, text="✔ VERIFY EQUIPMENT")
                    self.btn_detect.config(state=tk.NORMAL)

                for line in report.get("logs", []):
                    self._append_log(line)

                items = report.get("items", {})

                def _item_badge(item_dict):
                    if not isinstance(item_dict, dict):
                        return "ERR"
                    st = item_dict.get("status")
                    if st == "OK":
                        return "OK"
                    if st == "DISABLED":
                        return "Disabled"
                    return "ERR"

                self._set_badge(self.badge_chamber, _item_badge(items.get("chamber")))
                self._set_badge(self.badge_psu, _item_badge(items.get("psu")))
                if "inj_psu" in items:
                    self._set_badge(self.badge_inj_psu, _item_badge(items.get("inj_psu")))
                else:
                    self._set_badge(self.badge_inj_psu, "Disabled")
                self._set_badge(self.badge_gp10, _item_badge(items.get("gp10")))
                self._set_badge(self.badge_scope, _item_badge(items.get("scope")))

                all_ok = bool(report.get("all_ok", False))
                rep_fp = report.get("fingerprint")
                if all_ok and rep_fp is not None and rep_fp == self._get_connection_fingerprint():
                    self.equipment_verified_ok = True
                    self._verified_fingerprint = rep_fp
                else:
                    self._invalidate_equipment_verification()
                snap = report.get("snapshot")
                if all_ok:
                    snap_txt = ""
                    if isinstance(snap, dict):
                        snap_txt = (
                            "\n\nLive Datalogger Snapshot:\n"
                            f"  • Chamber Temp : {snap['chamber_temp']:.2f} °C\n"
                            f"  • Cell Temp    : {snap['cell_temp']:.2f} °C\n"
                            f"  • Cell OCV     : {snap['cell_volt']:.4f} V\n"
                            f"  • Shunt mV     : {snap['shunt_mv']:.3f} mV"
                        )
                    ok_lines = [
                        f"  • {k.upper()}: {v.get('status')} — {v.get('detail', '')}"
                        for k, v in items.items()
                        if v.get("status") == "OK"
                    ]
                    msg = (
                        "All enabled equipment passed non-destructive communication and safety checks "
                        "(all connected PSUs verified OFF).\n\n"
                        + "\n".join(ok_lines)
                        + snap_txt
                    )
                    messagebox.showinfo("Equipment Verification — ALL OK", msg)
                else:
                    friendly_names = {
                        "psu": f"MOSFET PSU ({self.var_psu_profile.get()})",
                        "inj_psu": f"Injection PSU ({self.var_inj_psu_profile.get()})",
                        "gp10": f"Datalogger ({self.var_dl_profile.get()})",
                        "chamber": "Chamber PDL-3J",
                        "scope": f"Oscilloscope ({self.var_scope_profile.get()})",
                    }
                    err_lines = [
                        f"  • MISSING / ERROR: {friendly_names.get(k, k.upper())} — {v.get('detail', 'Unknown error')}"
                        for k, v in items.items()
                        if v.get("status") not in ("OK", "DISABLED")
                    ]
                    msg = (
                        "One or more instruments failed verification:\n\n"
                        + ("\n".join(err_lines) if err_lines else "Unknown verification failure.")
                        + "\n\nCheck System Event Log, cables, addresses, or thermocouple wiring before starting."
                    )
                    messagebox.showerror("Equipment Verification — ISSUE DETECTED", msg)
            elif tag == "GP10_CFG_DONE":
                ok, msg = payload
                self.is_pushing_gp10 = False
                self._append_log(msg)
                dl_short = config.get_datalogger_short_name(self.var_dl_profile.get())
                if ok:
                    messagebox.showinfo(f"{dl_short} Configuration", msg)
                else:
                    messagebox.showerror(f"{dl_short} Configuration Error", msg)
            elif tag == "SCOPE_CFG_DONE":
                ok, msg = payload
                self.is_pushing_scope = False
                self._append_log(msg)
                sc_short = config.get_scope_short_name(self.var_scope_profile.get())
                if ok:
                    messagebox.showinfo(f"{sc_short} Configuration", msg)
                else:
                    messagebox.showerror(f"{sc_short} Configuration Error", msg)
            elif tag == "CRITICAL_ALERT":
                self._append_log(payload)
                self.root.after(
                    0,
                    lambda m=payload: messagebox.showerror(
                        "CRITICAL SAFETY WARNING — MANUAL PSU CUTOFF REQUIRED", m
                    ),
                )
            elif tag == "DONE":
                info = payload if isinstance(payload, dict) else {"verdict": str(payload)}
                verdict = info.get("verdict", "COMPLETED")
                fp_done = info.get("file_path")
                if fp_done and os.path.isdir(os.path.dirname(fp_done)):
                    self._last_log_dir = os.path.dirname(fp_done)
                self.is_running = False
                self.active_sim_hw = None
                self.engine = None
                self.worker_thread = None
                self.pause_event.clear()
                self._set_setup_sections_state(True)
                self._set_test_params_state(True)
                self.btn_start.config(state=tk.NORMAL)
                self.btn_pause.config(state=tk.DISABLED, text="⏸ PAUSE", bg="#f08c00")
                self.btn_stop.config(state=tk.DISABLED)
                ok = "PASS" in verdict.upper()
                self.lbl_status.config(
                    text=f"RESULT: {verdict}",
                    bg="#d3f9d8" if ok else "#ffe3e3",
                    fg="#2b8a3e" if ok else "#c92a2a",
                )
                self.lbl_soak_timer.config(text="--:--", fg="#495057")
                self.pb_soak["value"] = 0.0
                force_redraw = True
                self.root.after(100, lambda res=info: self._show_completion_popup(res))

        now_mono = time.monotonic()
        if self._plot_dirty and len(self.hist_t) > 1 and (force_redraw or (now_mono - self._last_plot_time) >= 1.5):
            n_pts = len(self.hist_t)
            step = max(1, n_pts // 1500) if n_pts > 2000 else 1
            t_view = self._downsample(self.hist_t, step)
            self.ln_tc.set_data(t_view, self._downsample(self.hist_tcell, step))
            self.ln_ta.set_data(t_view, self._downsample(self.hist_tamb, step))
            for lbl, (_ax_tag, ln) in self.extra_lines.items():
                s = self.extra_hist.get(lbl)
                if s and len(s["t"]) > 0:
                    e_step = max(1, len(s["t"]) // 1500) if len(s["t"]) > 2000 else 1
                    ln.set_data(self._downsample(s["t"], e_step), self._downsample(s["v"], e_step))
            x_max = max(10.0, max(t_view) * 1.05)
            self.ax_t.relim()
            self.ax_t.autoscale_view(scalex=False, scaley=True)
            self.ax_t.set_xlim(0.0, x_max)

            v_view = self._downsample(self.hist_v, step)
            i_view = self._downsample(self.hist_i, step)
            self.ln_v.set_data(t_view, v_view)
            self.ln_i.set_data(t_view, i_view)
            self.ax_v.set_xlim(0.0, x_max)
            max_v = max(v_view) if v_view else 0.0
            for lbl, (ax_tag, _ln) in self.extra_lines.items():
                if ax_tag == "volt":
                    s = self.extra_hist.get(lbl)
                    if s and s["v"]:
                        max_v = max(max_v, max(s["v"]))
            self.ax_v.set_ylim(0.0, max(4.5, max_v * 1.1))
            max_i = max(i_view) if i_view else 0.0
            self.ax_i.set_ylim(0.0, max(10.0, max_i * 1.15))
            self.canvas.draw_idle()
            self._last_plot_time = now_mono
            self._plot_dirty = False

        self.root.after(200, self._poll_queue)

    def _show_completion_popup(self, info):
        verdict = str(info.get("verdict", "COMPLETED"))
        verdict_up = verdict.upper()
        sample_id = info.get("sample_id", "N/A")
        file_path = info.get("file_path", "N/A")

        if info.get("is_resistance_check"):
            avg_r = info.get("avg_r_mohm")
            min_r = info.get("min_r_mohm")
            max_r = info.get("max_r_mohm")
            avg_i = info.get("avg_curr_a")
            avg_r_str = f"{avg_r:.4f} mOhm" if isinstance(avg_r, (int, float)) else "N/A"
            rng_r_str = (
                f"{min_r:.4f} – {max_r:.4f} mOhm"
                if isinstance(min_r, (int, float)) and isinstance(max_r, (int, float))
                else "N/A"
            )
            avg_i_str = f"{avg_i:.2f} A" if isinstance(avg_i, (int, float)) else "N/A"
            msg = (
                f"Fixture / Sample ID: {sample_id}\n"
                f"Result: {verdict}\n\n"
                f"Average Loop Resistance: {avg_r_str}\n"
                f"Min – Max Resistance: {rng_r_str}\n"
                f"Average Injected Current: {avg_i_str}\n\n"
                f"Saved File:\n{file_path}"
            )
        else:
            max_temp = info.get("max_temp")
            peak_curr = info.get("peak_curr")
            final_volt = info.get("final_volt")

            max_t_str = f"{max_temp:.2f} °C" if isinstance(max_temp, (int, float)) else "N/A"
            peak_i_str = f"{peak_curr:.2f} A" if isinstance(peak_curr, (int, float)) else "N/A"
            final_v_str = f"{final_volt:.4f} V" if isinstance(final_volt, (int, float)) else "N/A"

            scope_png_path = info.get("scope_png_path")
            scope_csv_path = info.get("scope_csv_path")
            if scope_png_path or scope_csv_path:
                scope_section = (
                    f"Oscilloscope PNG:\n{scope_png_path or 'None (Not Captured / Disabled)'}\n\n"
                    f"Oscilloscope CSV:\n{scope_csv_path or 'None (Not Captured / Disabled)'}"
                )
            else:
                scope_file_path = info.get("scope_file_path", "None (Not Triggered / Disabled)")
                scope_section = f"Oscilloscope File:\n{scope_file_path}"
            msg = (
                f"Sample ID: {sample_id}\n"
                f"Result: {verdict}\n\n"
                f"Max Temp: {max_t_str}\n"
                f"Peak Current: {peak_i_str}\n"
                f"Final Voltage: {final_v_str}\n\n"
                f"Saved File:\n{file_path}\n\n"
                f"{scope_section}"
            )

        if "PASS" in verdict_up:
            messagebox.showinfo("Test Completed - PASS", msg)
        elif "STOPPED" in verdict_up or "ABORTED" in verdict_up:
            messagebox.showwarning("Test Stopped", msg)
        else:
            messagebox.showerror("Test Completed - FAIL", msg)

    def _collect_persisted_settings(self):
        return {
            "use_chamber": bool(self.var_use_chamber.get()),
            "chamber_gpib": self.var_ch_gpib.get().strip(),
            "psu_profile": self.var_psu_profile.get(),
            "psu_channel": str(self.var_psu_ch.get()),
            "psu_gpib": self.var_psu_gpib.get().strip(),
            "inj_psu_profile": self.var_inj_psu_profile.get(),
            "inj_psu_channel": str(self.var_inj_psu_ch.get()),
            "inj_psu_gpib": self.var_inj_psu_gpib.get().strip(),
            "datalogger_profile": self.var_dl_profile.get(),
            "gp10_ip": self.var_gp10_ip.get().strip(),
            "gp10_port": self.var_gp10_port.get().strip(),
            "auto_config_dl": bool(self.var_auto_cfg_gp10.get()),
            "use_scope": bool(self.var_use_scope.get()),
            "scope_profile": self.var_scope_profile.get(),
            "scope_gpib": self.var_sc_gpib.get().strip(),
            "core_channels": [dict(c) for c in self.gp10_core_channels],
            "extra_channels": [dict(c) for c in self.gp10_extra_channels],
            "operator": self.var_operator.get().strip(),
            "return_chamber_ambient": bool(self.var_return_ambient.get()),
            "log_dir": self.var_log_dir.get().strip(),
        }

    def _save_persisted_settings(self, path=None):
        return config.save_app_settings(self._collect_persisted_settings(), path=path or self._settings_path)

    def _load_persisted_settings(self, path=None):
        data = config.load_app_settings(path=path or self._settings_path)
        if not data:
            return
        str_map = [
            ("chamber_gpib", self.var_ch_gpib),
            ("psu_gpib", self.var_psu_gpib),
            ("psu_channel", self.var_psu_ch),
            ("inj_psu_gpib", self.var_inj_psu_gpib),
            ("inj_psu_channel", self.var_inj_psu_ch),
            ("gp10_ip", self.var_gp10_ip),
            ("gp10_port", self.var_gp10_port),
            ("scope_gpib", self.var_sc_gpib),
            ("operator", self.var_operator),
            ("log_dir", self.var_log_dir),
        ]
        for key, var in str_map:
            if key in data and isinstance(data[key], str):
                var.set(data[key])
        if data.get("psu_profile") in config.PSU_PROFILES:
            self.var_psu_profile.set(data["psu_profile"])
        if data.get("inj_psu_profile") in config.PSU_PROFILES:
            self.var_inj_psu_profile.set(data["inj_psu_profile"])
        if "datalogger_profile" in data:
            dl_p = data["datalogger_profile"]
            self.var_dl_profile.set(dl_p if dl_p in config.DATALOGGER_PROFILES else config.DEFAULT_DATALOGGER_PROFILE)
        if "scope_profile" in data:
            sc_p = data["scope_profile"]
            self.var_scope_profile.set(sc_p if sc_p in config.SCOPE_PROFILES else config.DEFAULT_SCOPE_PROFILE)
        if isinstance(data.get("use_chamber"), bool):
            self.var_use_chamber.set(data["use_chamber"])
        if isinstance(data.get("auto_config_dl"), bool):
            self.var_auto_cfg_gp10.set(data["auto_config_dl"])
        if isinstance(data.get("use_scope"), bool):
            self.var_use_scope.set(data["use_scope"])
        if isinstance(data.get("return_chamber_ambient"), bool):
            self.var_return_ambient.set(data["return_chamber_ambient"])
        if isinstance(data.get("core_channels"), list) and len(data["core_channels"]) == len(config.DEFAULT_GP10_CORE_CHANNELS):
            self.gp10_core_channels = [dict(c) for c in data["core_channels"] if isinstance(c, dict)]
        if isinstance(data.get("extra_channels"), list):
            self.gp10_extra_channels = [dict(c) for c in data["extra_channels"] if isinstance(c, dict)]
        self._on_toggle_chamber()
        self._on_toggle_scope()

    def _on_close(self):
        if self.is_running:
            if not messagebox.askyesno(
                "Abort Active Test and Exit?",
                "A test is currently running. Closing will immediately turn OFF the PSU and abort the test. Abort and exit?",
            ):
                return
            self.on_stop()
            self.lbl_status.config(
                text="SHUTTING DOWN SAFELY (MOSFET OFF & SAVING REPORT)...",
                bg="#fff3bf", fg="#d9480f",
            )
            self.root.update_idletasks()
            if self.worker_thread is not None and self.worker_thread.is_alive():
                self.worker_thread.join(timeout=16.0)

            # Drain any pending CRITICAL_ALERT before destroying the Tk event loop
            critical_alerts = []
            while not self.msg_queue.empty():
                try:
                    tag, payload = self.msg_queue.get_nowait()
                    if tag == "CRITICAL_ALERT":
                        critical_alerts.append(str(payload))
                except queue.Empty:
                    break
            if self.worker_thread is not None and self.worker_thread.is_alive():
                critical_alerts.append(
                    "Shutdown thread did not finish within 16 seconds. "
                    "Manually verify all DC Power Supply outputs are OFF before leaving the bench!"
                )
            if critical_alerts:
                messagebox.showerror(
                    "CRITICAL SAFETY WARNING — MANUAL PSU CUTOFF REQUIRED",
                    "\n\n".join(critical_alerts),
                )
        self._save_persisted_settings()
        self.root.destroy()

    def on_close(self):
        """Backwards-compatible alias for _on_close()."""
        return self._on_close()


if __name__ == "__main__":
    config.setup_logging()
    root = tk.Tk()
    app = CellShortGUI(root)
    root.mainloop()
