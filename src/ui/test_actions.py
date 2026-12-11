# =====================================================================
# FILE: ui/test_actions.py
# Equipment Verification, Parameter Validation & Test Launch Handlers
# =====================================================================
import re
import threading
from datetime import datetime
import tkinter as tk
from tkinter import messagebox

from src import config
from src.drivers.visa_utils import sanitize_visa_address
from src.drivers.hardware_sim import SimulatedHardware
from src.drivers.hardware_real import RealHardware
from src.core.test_engine import AutomationEngine
from src.ui.dialogs import show_resistance_verification_dialog


def on_verify_equipment(app):
    """Run non-destructive equipment verification on a background daemon thread."""
    if app.is_verifying_hw or app.is_detecting or app.is_running:
        return
    try:
        gp10_port = int(app.var_gp10_port.get().strip())
    except ValueError:
        messagebox.showerror("Input Error", "Datalogger Port must be a valid integer.")
        return

    mode_str = app.var_mode.get()
    is_real = config.is_real_hardware_mode(mode_str)
    is_res = config.is_verify_resistance_mode(mode_str)
    is_dry = config.is_hardware_dry_run_mode(mode_str)
    if is_dry and not app.is_admin_unlocked:
        app.var_mode.set(config.MODE_REAL_TEST)
        app._on_mode_changed()
        app._append_log("Blocked Hardware Dry-Run (PSU Dummy): Admin Login required.")
        messagebox.showwarning("Admin Required", "Hardware Dry-Run (PSU Dummy) is restricted to Admin Login.")
        return
    needs_inj_psu = is_res or is_dry
    use_chamber = app.var_use_chamber.get()
    use_scope = app.var_use_scope.get()

    try:
        shunt_ratio = float(app.var_shunt.get().strip())
    except ValueError:
        shunt_ratio = config.SHUNT_RATIO_A_PER_MV

    cfg = {
        "chamber_gpib": sanitize_visa_address(app.var_ch_gpib.get()),
        "psu_profile": app.var_psu_profile.get(),
        "psu_channel": int(app.var_psu_ch.get() or 1),
        "psu_gpib": sanitize_visa_address(app.var_psu_gpib.get()),
        "inj_psu_profile": app.var_inj_psu_profile.get(),
        "inj_psu_channel": int(app.var_inj_psu_ch.get() or 1),
        "inj_psu_gpib": sanitize_visa_address(app.var_inj_psu_gpib.get()),
        "datalogger_profile": app.var_dl_profile.get(),
        "gp10_ip": app.var_gp10_ip.get().strip(),
        "gp10_port": gp10_port,
        "core_channels": [dict(c) for c in app.gp10_core_channels],
        "extra_channels": [dict(c) for c in app.gp10_extra_channels],
        "scope_profile": app.var_scope_profile.get(),
        "scope_gpib": sanitize_visa_address(app.var_sc_gpib.get()),
    }

    app.is_verifying_hw = True
    verify_fp = app._get_connection_fingerprint()
    app.btn_verify_hw.config(state=tk.DISABLED, text="Verifying...")
    app.btn_detect.config(state=tk.DISABLED)

    app._set_badge(app.badge_chamber, "Check..." if use_chamber else "Disabled")
    app._set_badge(app.badge_psu, "Check...")
    app._set_badge(app.badge_inj_psu, "Check..." if needs_inj_psu else "Disabled")
    app._set_badge(app.badge_gp10, "Check...")
    app._set_badge(app.badge_scope, "Check..." if use_scope else "Disabled")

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
        app.msg_queue.put(("VERIFY_HW_DONE", report))

    threading.Thread(target=_verify_worker, daemon=True).start()


def read_and_validate_test_params(app):
    """Parse and validate Section 3 test parameters; returns dict or None on validation error."""
    preset_key = app.var_temp_preset.get()
    try:
        if preset_key == config.TEMP_PRESET_CUSTOM:
            target_temp = config.validate_test_temp(app.var_custom_temp.get())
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
        soak_min = float(app.var_soak.get()) if app.var_use_chamber.get() else 0.0
        mosfet_v = float(app.var_mv.get())
        shunt_ratio = float(app.var_shunt.get())
        pre_short_delay_s = float(app.var_pre_short.get())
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
    if config.is_verify_resistance_mode(app.var_mode.get()):
        try:
            inj_current_a = float(app.var_inj_curr.get())
            inj_volt_limit = float(app.var_inj_vlim.get())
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
    if config.is_hardware_dry_run_mode(app.var_mode.get()):
        try:
            dummy_ocv_v = float(app.var_dummy_ocv.get())
            dummy_curr_a = float(app.var_dummy_curr.get())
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
    if not config.is_verify_resistance_mode(app.var_mode.get()):
        try:
            short_duration_min = config.validate_short_duration_min(app.var_short_dur.get())
        except ValueError as exc:
            messagebox.showerror("Short Duration Out of Range", str(exc))
            return None

    return {
        "target_temp": target_temp,
        "chamber_custom_ramp_enabled": (
            bool(app.var_custom_ramp_enabled.get())
            if hasattr(app, "var_custom_ramp_enabled")
            else False
        ),
        "chamber_ramp_hours": (
            max(0, min(48, int(app.var_ramp_hours.get())))
            if hasattr(app, "var_ramp_hours")
            else 0
        ),
        "chamber_ramp_minutes": (
            max(0, min(59, int(app.var_ramp_minutes.get())))
            if hasattr(app, "var_ramp_minutes")
            else 30
        ),
        "soak_min": soak_min,
        "mosfet_v": mosfet_v,
        "shunt_ratio": shunt_ratio,
        "pre_short_delay_s": pre_short_delay_s,
        "short_duration_min": short_duration_min,
        "short_duration_s": short_duration_min * 60.0,
        "auto_cutoff": app.var_cutoff.get(),
        "return_chamber_ambient": bool(app.var_return_ambient.get()),
        "turn_off_chamber_after_test": (
            bool(app.var_turn_off_chamber.get())
            if hasattr(app, "var_turn_off_chamber")
            else False
        ),
        "inj_current_a": inj_current_a,
        "inj_volt_limit": inj_volt_limit,
        "dummy_ocv_v": dummy_ocv_v,
        "dummy_curr_a": dummy_curr_a,
        "verify_warmup_s": config.VERIFY_RES_WARMUP_S,
        "verify_duration_s": config.VERIFY_RES_DURATION_S,
    }


def on_start(app):
    """Validate safety gates and test parameters, reset live telemetry, and launch AutomationEngine."""
    if app.is_running:
        return

    mode_str = app.var_mode.get()
    is_real = config.is_real_hardware_mode(mode_str)
    needs_verify = is_real and (
        not app.equipment_verified_ok
        or app._get_connection_fingerprint() != app._verified_fingerprint
    )
    if needs_verify:
        if app.admin_bypass:
            app._append_log("[ADMIN BYPASS] Skipping mandatory VERIFY EQUIPMENT gate.")
        else:
            messagebox.showwarning(
                "Equipment Verification Required",
                "Please click '✔ VERIFY EQUIPMENT' and confirm all connected instruments pass before starting a live hardware test."
            )
            return

    validated = app._read_and_validate_test_params()
    if validated is None:
        return
    target_temp = validated["target_temp"]
    soak_min = validated["soak_min"]
    mosfet_v = validated["mosfet_v"]
    shunt_ratio = validated["shunt_ratio"]
    pre_short_delay_s = validated["pre_short_delay_s"]
    inj_current_a = validated["inj_current_a"]
    inj_volt_limit = validated["inj_volt_limit"]

    sample_id = app.var_sample.get().strip() or "SAMPLE"
    use_chamber = app.var_use_chamber.get()
    is_res = config.is_verify_resistance_mode(mode_str)
    is_dry = config.is_hardware_dry_run_mode(mode_str)
    if is_dry and not app.is_admin_unlocked:
        app.var_mode.set(config.MODE_REAL_TEST)
        app._on_mode_changed()
        app._append_log("Blocked Hardware Dry-Run (PSU Dummy): Admin Login required.")
        messagebox.showwarning("Admin Required", "Hardware Dry-Run (PSU Dummy) is restricted to Admin Login.")
        return

    if is_res or is_dry:
        psu_addr = app.var_psu_gpib.get().strip()
        inj_addr = app.var_inj_psu_gpib.get().strip()
        psu_ch = int(app.var_psu_ch.get() or 1)
        inj_ch = int(app.var_inj_psu_ch.get() or 1)
        if psu_addr.upper() == inj_addr.upper() and psu_ch == inj_ch:
            other_name = "Dummy Cell PSU" if is_dry else "Injection PSU"
            if app.admin_bypass:
                app._append_log(
                    f"[ADMIN BYPASS] MOSFET PSU and {other_name} share {psu_addr} Ch{psu_ch} — continuing."
                )
            else:
                messagebox.showerror(
                    "PSU Configuration Conflict",
                    f"MOSFET PSU and {other_name} cannot use the same address/channel.\n\n"
                    "Please assign a different VISA address (e.g., GPIB0::6::INSTR) or a different channel on a multi-channel PSU."
                )
                return

    if app.admin_bypass:
        app._append_log("[ADMIN BYPASS] Skipped Mandatory Pre-Test Safety Verification dialog.")
    elif is_res:
        if not show_resistance_verification_dialog(
            app, sample_id, mode_str, mosfet_v, inj_current_a, inj_volt_limit
        ):
            app._append_log("Resistance verification cancelled at Mandatory Safety Verification.")
            return
        confirm_ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        app._append_log(
            f"RESISTANCE CHECK VERIFICATION CONFIRMED ({confirm_ts}): "
            "All 3 safety checks acknowledged. Launching dual-PSU verification."
        )
    else:
        # Mandatory upfront pre-test verification gate (strictly before test_engine starts)
        if not app._show_pretest_verification_modal(
            sample_id, mode_str, use_chamber, target_temp, soak_min, pre_short_delay_s, mosfet_v
        ):
            app._append_log("Test start cancelled at Mandatory Pre-Test Safety Verification.")
            return

        confirm_ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        app._append_log(
            f"PRE-TEST VERIFICATION CONFIRMED ({confirm_ts}): "
            "All 3 safety checks acknowledged. Launching automated test sequence."
        )

    log_dir = app.var_log_dir.get().strip() or config.DEFAULT_LOG_DIR

    app.hist_t.clear()
    app.hist_tcell.clear()
    app.hist_tamb.clear()
    app.hist_v.clear()
    app.hist_i.clear()
    app.extra_hist.clear()
    app._last_plot_time = 0.0
    app._plot_dirty = False

    # Reset dynamic extra channel plot lines on both Temperature & Voltage subplots
    for _ax_tag, ln in app.extra_lines.values():
        try:
            ln.remove()
        except Exception:
            pass
    app.extra_lines.clear()
    app._active_extra_modes = {
        c["label"]: c.get("mode", "TC")
        for c in app.gp10_extra_channels
        if c.get("enabled", True)
    }
    app.ax_t.set_xlim(0, 10)
    app.ax_v.set_xlim(0, 10)
    app.ax_v.set_ylim(0.0, 4.5)
    app.ax_i.set_ylim(0.0, 10.0)
    app.ax_t.legend(loc="upper right", fontsize=8)
    app._update_vi_legend()
    app.canvas.draw_idle()

    app.is_running = True
    app._soak_done_flag = False
    app.lbl_soak_timer.config(text="--:--", fg="#495057")
    app.pb_soak["value"] = 0
    app.stop_event.clear()
    app.pause_event.clear()
    app._set_setup_sections_state(False)
    app._set_test_params_state(False)
    if is_real or is_res:
        app.btn_sim_overheat.config(state=tk.DISABLED)
    app.btn_start.config(state=tk.DISABLED)
    app.btn_pause.config(state=tk.NORMAL, text="⏸ PAUSE", bg="#f08c00")
    app.btn_stop.config(state=tk.NORMAL)

    params = {
        "mode": mode_str,
        "sample_id": sample_id,
        "operator": app.var_operator.get().strip(),
        "cell_model": app.var_cell_model.get().strip(),
        "remarks": app.var_remarks.get().strip(),
        "log_dir": log_dir,
        "report_format": (
            app.var_report_format.get().strip().lower()
            if hasattr(app, "var_report_format")
            else "xlsx"
        ),
        "target_temp": target_temp,
        "chamber_custom_ramp_enabled": (
            bool(app.var_custom_ramp_enabled.get())
            if hasattr(app, "var_custom_ramp_enabled")
            else False
        ),
        "chamber_ramp_hours": (
            max(0, min(48, int(app.var_ramp_hours.get())))
            if hasattr(app, "var_ramp_hours")
            else 0
        ),
        "chamber_ramp_minutes": (
            max(0, min(59, int(app.var_ramp_minutes.get())))
            if hasattr(app, "var_ramp_minutes")
            else 30
        ),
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
        "use_chamber": app.var_use_chamber.get(),
        "use_scope": app.var_use_scope.get(),
        "scope_auto_capture": bool(app.var_scope_auto_capture.get()) if hasattr(app, "var_scope_auto_capture") else True,
        "fast_forward": app.var_ff.get() and (not is_real),
        "auto_cutoff": app.var_cutoff.get(),
        "return_chamber_ambient": bool(app.var_return_ambient.get()),
        "turn_off_chamber_after_test": (
            bool(app.var_turn_off_chamber.get())
            if hasattr(app, "var_turn_off_chamber")
            else False
        ),
        "chamber_gpib": app.var_ch_gpib.get().strip(),
        "psu_profile": app.var_psu_profile.get(),
        "psu_channel": int(app.var_psu_ch.get() or 1),
        "psu_gpib": sanitize_visa_address(app.var_psu_gpib.get()),
        "inj_psu_profile": app.var_inj_psu_profile.get(),
        "inj_psu_channel": int(app.var_inj_psu_ch.get() or 1),
        "inj_psu_gpib": sanitize_visa_address(app.var_inj_psu_gpib.get()),
        "datalogger_profile": app.var_dl_profile.get(),
        "gp10_ip": app.var_gp10_ip.get().strip(),
        "gp10_port": app.var_gp10_port.get().strip(),
        "core_channels": [dict(c) for c in app.gp10_core_channels],
        "extra_channels": [dict(c) for c in app.gp10_extra_channels],
        "auto_config_gp10": app.var_auto_cfg_gp10.get(),
        "scope_profile": app.var_scope_profile.get(),
        "scope_gpib": sanitize_visa_address(app.var_sc_gpib.get()),
        "scope_cfg": dict(app.scope_cfg),
        "admin_bypass": app.admin_bypass,
        "is_admin_unlocked": bool(app.is_admin_unlocked),
        "hardware_dry_run": bool(is_dry and app.is_admin_unlocked),
    }

    app.current_params = dict(params)
    app._save_persisted_settings()
    engine = AutomationEngine(app.msg_queue, app.stop_event, app.pause_event)
    app.engine = engine

    def _runner():
        engine.run_sequence(params)

    th = threading.Thread(target=_runner, daemon=True)
    app.worker_thread = th
    th.start()

    # Bind simulator reference for overheat fault testing
    if not is_real:
        app.root.after(450, lambda: app._bind_sim_ref(engine))
