# =====================================================================
# FILE: main_gui.py
# Block 4: User Interface (Tkinter + Matplotlib) & Thread Controller
# =====================================================================
import os
import re
import ctypes
import sys
import json
import queue
import threading
from datetime import datetime
import tkinter as tk
from tkinter import messagebox, filedialog, font as tkfont

import matplotlib
matplotlib.use("TkAgg")

from src import config
from src.drivers.hardware_sim import SimulatedHardware, auto_detect_simulated
from src.drivers.hardware_real import RealHardware, auto_detect_real_equipment
from src.ui.tabs import build_about_tab, build_help_tab
from src.ui.panel_builder import build_main_ui
from src.ui.queue_handler import poll_queue
from src.ui.test_actions import (
    on_verify_equipment as _run_verify_equipment,
    read_and_validate_test_params as _run_read_and_validate_test_params,
    on_start as _run_on_start,
)
from src.ui.settings_store import collect_persisted_settings, save_persisted_settings, load_persisted_settings
from src.ui.plotting import downsample, update_vi_legend
from src.ui.dialogs import (
    open_scope_setup_dialog,
    open_datalogger_setup_dialog,
    show_pretest_verification_dialog,
    show_admin_login_dialog,
    open_chamber_diagnostic_dialog,
)




class CellShortGUI:
    def __init__(self, root):
        self.root = root
        if sys.platform == "win32":
            try:
                ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("CST.CellShortAutomation.1.0")
            except Exception:
                pass
        self.root.title(f"Cell Short Automation {config.APP_VERSION}")
        self.root.geometry("1260x820")
        self.root.minsize(1024, 680)
        try:
            if self.root.state() != "withdrawn":
                self.root.state("zoomed")
        except tk.TclError:
            pass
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
        self._refresh_visa_dropdowns(reconcile_startup=True)
        self._poll_after_id = self.root.after(200, self._poll_queue)
        self.root.bind("<Destroy>", self._on_root_destroy, add="+")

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
                    self.root.iconbitmap(default=icon_path)
                    return
                except Exception:
                    pass

    def _build_about_tab(self, parent):
        return build_about_tab(self, parent)

    def _build_help_tab(self, parent):
        return build_help_tab(self, parent)

    def _build_ui(self):
        return build_main_ui(self)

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
            self._sync_custom_ramp_widgets(params_enabled=not self.is_running)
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
            if hasattr(self, "chk_turn_off_chamber"):
                self.chk_turn_off_chamber.config(state=tk.NORMAL if (ch_on and not is_res) else tk.DISABLED)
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
            if hasattr(self, "chk_turn_off_chamber"):
                self.chk_turn_off_chamber.config(state=tk.DISABLED)
            self._sync_custom_ramp_widgets(params_enabled=False)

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

        if is_real or not self.is_admin_unlocked:
            self.var_ff.set(False)
            self.chk_ff.config(state=tk.DISABLED)
            self.chk_ff.grid_remove()
            self.btn_sim_overheat.config(state=tk.DISABLED)
            self.btn_sim_overheat.grid_remove()
        else:
            self.chk_ff.grid()
            self.chk_ff.config(state=tk.DISABLED if self.is_running else tk.NORMAL)
            self.btn_sim_overheat.grid()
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
            if hasattr(self, "btn_report_fmt"):
                self.btn_report_fmt.config(state=tk.NORMAL)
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
                self.ent_log_dir, self.btn_browse, self.btn_report_fmt, self.chk_ff,
                self.btn_detect, self.btn_verify_hw, self.btn_admin_auth, self.btn_test_chamber, self.chk_use_chamber, self.ent_ch_gpib,
                self.cmb_psu_profile, self.ent_psu_gpib, self.cmb_psu_ch,
                self.cmb_inj_psu_profile, self.ent_inj_psu_gpib, self.cmb_inj_psu_ch,
                self.cmb_dl_profile, self.ent_gp10_ip, self.ent_gp10_port,
                self.btn_cfg_gp10, self.chk_auto_cfg_dl,
                self.chk_use_scope, self.lbl_scope_profile, self.ent_sc_gpib, self.btn_cfg_scope,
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

    def _sync_custom_ramp_widgets(self, params_enabled=None):
        """Enable Custom Ramp Time checkbox when chamber is active; enable hr/min only when checked."""
        if not hasattr(self, "chk_custom_ramp"):
            return
        if params_enabled is None:
            params_enabled = not self.is_running
        is_res = config.is_verify_resistance_mode(self.var_mode.get())
        allow_chk = bool(params_enabled) and (not self.is_running) and self.var_use_chamber.get() and (not is_res)
        self.chk_custom_ramp.config(state=tk.NORMAL if allow_chk else tk.DISABLED)
        allow_spn = allow_chk and bool(self.var_custom_ramp_enabled.get())
        self.spn_ramp_hours.config(state=tk.NORMAL if allow_spn else tk.DISABLED)
        self.spn_ramp_minutes.config(state=tk.NORMAL if allow_spn else tk.DISABLED)

    def _on_toggle_custom_ramp(self):
        self._sync_custom_ramp_widgets()
        self._save_persisted_settings()

    def _on_toggle_return_ambient(self):
        if getattr(self, "_syncing_post_test_chk", False):
            return
        self._syncing_post_test_chk = True
        try:
            if self.var_return_ambient.get() and hasattr(self, "var_turn_off_chamber"):
                self.var_turn_off_chamber.set(False)
            self._save_persisted_settings()
        finally:
            self._syncing_post_test_chk = False

    def _on_toggle_turn_off_chamber(self):
        if getattr(self, "_syncing_post_test_chk", False):
            return
        self._syncing_post_test_chk = True
        try:
            if self.var_turn_off_chamber.get() and hasattr(self, "var_return_ambient"):
                self.var_return_ambient.set(False)
            self._save_persisted_settings()
        finally:
            self._syncing_post_test_chk = False

    def _on_toggle_chamber(self):
        if self.is_running:
            return
        enabled = self.var_use_chamber.get()
        self.ent_ch_gpib.config(state=tk.NORMAL if enabled else tk.DISABLED)
        self.cmb_temp_preset.config(state="readonly" if enabled else tk.DISABLED)
        self._sync_custom_temp_widget(params_enabled=True)
        self._sync_custom_ramp_widgets(params_enabled=True)
        self.ent_soak.config(state=tk.NORMAL if enabled else tk.DISABLED)
        is_res = config.is_verify_resistance_mode(self.var_mode.get())
        self.chk_return_ambient.config(state=tk.NORMAL if (enabled and not is_res) else tk.DISABLED)
        if hasattr(self, "chk_turn_off_chamber"):
            self.chk_turn_off_chamber.config(state=tk.NORMAL if (enabled and not is_res) else tk.DISABLED)
        if not enabled:
            self._set_badge(self.badge_chamber, "Disabled")
        elif self.badge_chamber.cget("text") == "Disabled":
            self._set_badge(self.badge_chamber, "--")

    def _on_toggle_scope(self):
        if self.is_running:
            return
        enabled = self.var_use_scope.get()
        self.lbl_scope_profile.config(
            state=tk.NORMAL if enabled else tk.DISABLED,
            foreground="#212529" if enabled else "#6c757d",
        )
        self.ent_sc_gpib.config(state=tk.NORMAL if enabled else tk.DISABLED)
        self.btn_cfg_scope.config(state=tk.NORMAL if enabled else tk.DISABLED)
        if hasattr(self, "btn_scope_auto"):
            self.btn_scope_auto.config(state=tk.NORMAL if enabled else tk.DISABLED)
        cap_state = tk.NORMAL if (enabled and not getattr(self, "is_capturing_scope", False)) else tk.DISABLED
        for _btn in (getattr(self, "btn_cap_png", None), getattr(self, "btn_cap_csv", None)):
            if _btn is not None:
                _btn.config(state=cap_state)
        if not enabled:
            self._set_badge(self.badge_scope, "Disabled")
        elif self.badge_scope.cget("text") == "Disabled":
            self._set_badge(self.badge_scope, "--")

    def _update_scope_auto_btn_style(self):
        if not hasattr(self, "btn_scope_auto"):
            return
        is_on = bool(self.var_scope_auto_capture.get())
        if is_on:
            self.btn_scope_auto.config(
                text="Auto: ON",
                bg="#d3f9d8",
                fg="#2b8a3e",
                activebackground="#b2f2bb",
                activeforeground="#2b8a3e",
            )
        else:
            self.btn_scope_auto.config(
                text="Auto: OFF",
                bg="#fff3bf",
                fg="#d9480f",
                activebackground="#ffec99",
                activeforeground="#d9480f",
            )

    def _update_report_format_btn_style(self):
        if not hasattr(self, "btn_report_fmt"):
            return
        is_txt = self.var_report_format.get().strip().lower() == "txt"
        if is_txt:
            self.btn_report_fmt.config(
                text="Report: .txt",
                bg="#d0ebff",
                fg="#1864ab",
                activebackground="#a5d8ff",
                activeforeground="#1864ab",
            )
        else:
            self.btn_report_fmt.config(
                text="Report: .xlsx",
                bg="#e9ecef",
                fg="#212529",
                activebackground="#dee2e6",
                activeforeground="#212529",
            )

    def on_toggle_report_format(self):
        if self.is_running:
            return
        nxt = "txt" if self.var_report_format.get().strip().lower() != "txt" else "xlsx"
        self.var_report_format.set(nxt)
        self._update_report_format_btn_style()
        self._save_persisted_settings()
        self._append_log(f"Global report output format set to .{nxt}.")

    def on_toggle_scope_auto_capture(self):
        self.var_scope_auto_capture.set(not bool(self.var_scope_auto_capture.get()))
        self._update_scope_auto_btn_style()
        self._save_persisted_settings()
        state_lbl = "ON" if self.var_scope_auto_capture.get() else "OFF"
        self._append_log(f"Oscilloscope auto-capture set to {state_lbl}.")

    def on_manual_scope_capture(self, kind="png"):
        kind = str(kind or "png").strip().lower()
        if kind not in ("png", "csv"):
            return
        if getattr(self, "is_capturing_scope", False):
            self._append_log("Manual oscilloscope capture already in progress; please wait.")
            return
        mode = self.var_mode.get()
        is_sim = (mode == config.MODE_SIMULATION)
        from src.drivers.visa_utils import sanitize_visa_address, _open_visa_resource, PYVISA_AVAILABLE, pyvisa
        sc_addr = sanitize_visa_address(self.var_sc_gpib.get())
        if not is_sim and not sc_addr:
            warn_msg = (
                "No valid Oscilloscope VISA address selected. "
                "Connect the oscilloscope and select its address before capturing."
            )
            self._append_log(f"Manual scope capture blocked: {warn_msg}")
            messagebox.showwarning("Oscilloscope Not Connected", warn_msg)
            return

        base_log_dir = self.var_log_dir.get().strip() or config.DEFAULT_LOG_DIR
        scope_dir = config.get_log_output_dir(base_log_dir, mode, is_scope=True)
        os.makedirs(scope_dir, exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        is_txt_fmt = (
            hasattr(self, "var_report_format")
            and self.var_report_format.get().strip().lower() == "txt"
        )
        ext = "png" if kind == "png" else ("txt" if is_txt_fmt else "csv")
        out_path = os.path.join(scope_dir, f"manual_scope_{ts}.{ext}")
        suffix = 1
        while os.path.exists(out_path):
            out_path = os.path.join(scope_dir, f"manual_scope_{ts}_{suffix}.{ext}")
            suffix += 1

        try:
            shunt_ratio = float(self.var_shunt.get().strip())
        except ValueError:
            shunt_ratio = config.SHUNT_RATIO_A_PER_MV
        sc_profile = self.var_scope_profile.get()
        active_chs = config.get_active_scope_channels(self.scope_cfg) or [1, 2]

        self.is_capturing_scope = True
        for _btn in (getattr(self, "btn_cap_png", None), getattr(self, "btn_cap_csv", None)):
            if _btn is not None:
                _btn.config(state=tk.DISABLED)
        self._append_log(f"Starting manual oscilloscope {ext.upper()} capture...")

        def _cap_worker():
            hw = None
            try:
                if is_sim:
                    hw = SimulatedHardware(shunt_ratio=shunt_ratio)
                    hw.scope_enabled = True
                    hw.scope_armed = True
                else:
                    if not PYVISA_AVAILABLE:
                        raise RuntimeError("Library 'pyvisa' not found. Install via: pip install pyvisa")
                    hw = RealHardware(shunt_ratio=shunt_ratio)
                    hw.scope_profile = sc_profile
                    from src.drivers.oscilloscope import _create_scope_driver, safe_visa_clear
                    hw.scope_driver = _create_scope_driver(sc_profile)
                    hw.rm = pyvisa.ResourceManager()
                    hw.scope = _open_visa_resource(hw.rm, sc_addr, timeout_ms=8000)
                    safe_visa_clear(hw.scope)

                if kind == "png":
                    ok = bool(hw.capture_screenshot(out_path))
                    if not ok:
                        raise RuntimeError("Oscilloscope screenshot capture returned empty or failed.")
                    msg = f"Manual oscilloscope PNG saved: {out_path}"
                else:
                    wf = hw.capture_waveform(active_chs, out_path)
                    pts = wf.get("points", 0) if isinstance(wf, dict) else 0
                    msg = f"Manual oscilloscope CSV saved ({pts} pts): {out_path}"
                self.msg_queue.put(("MANUAL_SCOPE_CAP_DONE", (True, kind, out_path, msg)))
            except Exception as exc:
                self.msg_queue.put(
                    ("MANUAL_SCOPE_CAP_DONE", (False, kind, out_path, f"Manual oscilloscope {ext.upper()} capture failed: {exc}"))
                )
            finally:
                if hw is not None:
                    try:
                        hw.close()
                    except Exception:
                        pass

        threading.Thread(target=_cap_worker, daemon=True).start()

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
        return _run_verify_equipment(self)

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
        return _run_read_and_validate_test_params(self)

    def on_start(self):
        return _run_on_start(self)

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
        return downsample(arr, step)

    def _update_vi_legend(self):
        return update_vi_legend(self)

    def _on_root_destroy(self, event=None):
        if event is not None and event.widget is not self.root:
            return
        aid = getattr(self, "_poll_after_id", None)
        if aid is not None:
            try:
                self.root.after_cancel(aid)
            except Exception:
                pass
            self._poll_after_id = None

    def _poll_queue(self):
        return poll_queue(self)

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
        return collect_persisted_settings(self)

    def _save_persisted_settings(self, path=None):
        return save_persisted_settings(self, path=path)

    def _load_persisted_settings(self, path=None):
        return load_persisted_settings(self, path=path)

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
    if sys.platform == "win32":
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("CST.CellShortAutomation.1.0")
        except Exception:
            pass
    root = tk.Tk()
    app = CellShortGUI(root)
    root.mainloop()
