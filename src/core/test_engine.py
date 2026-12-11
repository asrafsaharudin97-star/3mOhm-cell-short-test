# =====================================================================
# FILE: test_engine.py
# Block 3: Automation Engine (State Machine) Automated Test Procedure
# =====================================================================
import os
import csv
import math
import time
import threading
from datetime import datetime
from src import config
from src.drivers.hardware_sim import SimulatedHardware
from src.drivers.hardware_real import RealHardware
from src.reporting import excel_report
from src.core import resistance_engine

logger = config.get_logger(__name__)
OPENPYXL_AVAILABLE = excel_report.OPENPYXL_AVAILABLE


class AutomationEngine:
    def __init__(self, msg_queue, stop_event, pause_event=None):
        self.msg_queue = msg_queue
        self.stop_event = stop_event
        self.pause_event = pause_event
        self.hw = None
        self._params_lock = threading.Lock()
        self.params = {}
        self.audit_notes = []

    def get_param(self, key, default=None):
        with self._params_lock:
            return self.params.get(key, default)

    def update_params(self, new_params):
        """Thread-safely update active test parameters during PAUSE and record audit trail."""
        new_params = dict(new_params)
        if "target_temp" in new_params:
            new_params["target_temp"] = config.validate_test_temp(new_params["target_temp"])
        if "short_duration_min" in new_params:
            dur_min = config.validate_short_duration_min(new_params["short_duration_min"])
            new_params["short_duration_min"] = dur_min
            new_params["short_duration_s"] = dur_min * 60.0
        elif "short_duration_s" in new_params:
            dur_min = config.validate_short_duration_min(float(new_params["short_duration_s"]) / 60.0)
            new_params["short_duration_min"] = dur_min
            new_params["short_duration_s"] = dur_min * 60.0
        changes = []
        with self._params_lock:
            for k, new_val in new_params.items():
                old_val = self.params.get(k)
                if old_val != new_val:
                    self.params[k] = new_val
                    entry = f"{k}: {old_val} -> {new_val}"
                    changes.append(entry)
                    self.audit_notes.append(entry)
            if "shunt_ratio" in new_params and self.hw is not None:
                self.hw.shunt_ratio = float(new_params["shunt_ratio"])
        return changes

    def _log(self, text):
        self.msg_queue.put(("LOG", text))

    def _status(self, text, bg, fg):
        self.msg_queue.put(("STATUS", (text, bg, fg)))

    def _soak_timer(self, remaining_sec, total_sec, state_str):
        self.msg_queue.put(("SOAK_TIMER", (remaining_sec, total_sec, state_str)))

    def _critical_alert(self, msg):
        self.msg_queue.put(("CRITICAL_ALERT", msg))

    def _safe_mosfet_off(self, context_label):
        """Force PSU OUTP OFF with readback verification; emit CRITICAL alert if unverified."""
        if self.hw is None:
            return True
        ok = self.hw.set_mosfet_psu(0.0, 0.0, turn_on=False)
        if not ok:
            psu_name = self.get_param("psu_profile", config.DEFAULT_PSU_PROFILE)
            msg = (
                f"CRITICAL: Failed to verify {psu_name} OUTP OFF during {context_label} "
                f"after 3 retries! Manually turn OFF the physical {psu_name} output/power switch IMMEDIATELY!"
            )
            self._critical_alert(msg)
        return ok

    def _safe_injection_off(self, context_label):
        """Force Injection PSU OUTP OFF with readback verification; emit CRITICAL alert if unverified."""
        if self.hw is None:
            return True
        ok = self.hw.set_injection_psu(0.0, 0.0, turn_on=False, retries=3)
        if not ok:
            inj_name = self.get_param("inj_psu_profile", config.DEFAULT_PSU_PROFILE)
            msg = (
                f"CRITICAL: Failed to verify Injection PSU ({inj_name}) OUTP OFF during {context_label} "
                f"after 3 retries! Manually turn OFF the physical {inj_name} output/power switch IMMEDIATELY!"
            )
            self._critical_alert(msg)
        return ok

    @staticmethod
    def _cleanup_recovery_csv(recovery_csv_path):
        if recovery_csv_path and os.path.exists(recovery_csv_path):
            try:
                os.remove(recovery_csv_path)
            except Exception as exc:
                logger.warning("Failed to remove recovery CSV '%s': %s", recovery_csv_path, exc)

    @staticmethod
    def _fmt_mmss(sec):
        sec_i = max(0, int(round(sec)))
        return f"{sec_i // 60:02d}:{sec_i % 60:02d}"

    def _data(self, elapsed_s, cell_t, amb_t, volt, curr_a, extra_data, status_text, bg, fg):
        self.msg_queue.put(("DATA", (elapsed_s, cell_t, amb_t, volt, curr_a, extra_data, status_text, bg, fg)))

    def run_sequence(self, p):
        if config.is_verify_resistance_mode(p.get("mode", "")):
            return self.run_resistance_sequence(p)

        with self._params_lock:
            self.params = dict(p)
            self.audit_notes = []

        admin_bypass = bool(p.get("admin_bypass", False))
        if admin_bypass:
            self._log("[ADMIN BYPASS] Running resistance verification with pre-check bypass enabled (safety shutdown remains active).")

        use_chamber = p.get("use_chamber", True)
        core_channels = p.get("core_channels") or [dict(c) for c in config.DEFAULT_GP10_CORE_CHANNELS]
        extra_channels = p.get("extra_channels") or []
        en_extras = [c for c in extra_channels if c.get("enabled", True)]
        safety_extra_tcs = [
            c["label"] for c in en_extras
            if c.get("mode") == "TC" and c.get("safety_check", False)
        ]

        base_log_dir = p.get("log_dir") or config.DEFAULT_LOG_DIR
        log_dir = config.get_log_output_dir(base_log_dir, p["mode"], is_scope=False)
        auto_scope = bool(p.get("use_scope")) and bool(p.get("scope_auto_capture", True))
        scope_dir = (
            config.get_log_output_dir(base_log_dir, p["mode"], is_scope=True)
            if auto_scope
            else os.path.join(base_log_dir, config.LOG_SUBFOLDER_SCOPE)
        )
        is_dry = config.is_hardware_dry_run_mode(p["mode"])
        custom_ramp_en = bool(p.get("chamber_custom_ramp_enabled", False))
        ramp_hr = max(0, int(p.get("chamber_ramp_hours", 0) or 0))
        ramp_min = max(0, int(p.get("chamber_ramp_minutes", 30) or 0))
        ramp_mode_str = f"Custom ({ramp_hr}h {ramp_min}m)" if custom_ramp_en else "Default rule"
        if is_dry and p.get("is_admin_unlocked") is False:
            raise PermissionError("Hardware Dry-Run (PSU Dummy) requires Admin Login.")
        admin_bypass = bool(p.get("admin_bypass", False))
        ts_file = datetime.now().strftime("%Y%m%d_%H%M%S")
        if use_chamber or "target_temp" in p:
            p["target_temp"] = config.validate_test_temp(p["target_temp"])
        if "short_duration_min" in p:
            short_dur_min = config.validate_short_duration_min(p["short_duration_min"])
        elif "short_duration_s" in p:
            short_dur_min = config.validate_short_duration_min(float(p["short_duration_s"]) / 60.0)
        else:
            short_dur_min = config.DEFAULT_SHORT_DURATION_MIN
        p["short_duration_min"] = short_dur_min
        p["short_duration_s"] = short_dur_min * 60.0
        temp_tag = config.format_temp_tag(p["target_temp"]) if use_chamber else "AMB"
        is_txt = str(p.get("report_format") or "xlsx").strip().lower() == "txt"
        base_name = f"{p['sample_id']}_DRYRUN_{temp_tag}_{ts_file}" if is_dry else f"{p['sample_id']}_{temp_tag}_{ts_file}"
        recovery_csv_path = os.path.join(log_dir, f"{base_name}_recovery.{'txt' if is_txt else 'csv'}")
        xlsx_path = os.path.join(log_dir, f"{base_name}.{'txt' if is_txt else 'xlsx'}")

        is_real = config.is_real_hardware_mode(p["mode"])
        if is_real:
            p["fast_forward"] = False
            self.hw = RealHardware(shunt_ratio=p["shunt_ratio"])
        else:
            self.hw = SimulatedHardware(shunt_ratio=p["shunt_ratio"])

        verdict = "ABORTED"
        instrument_idns = {}
        t0 = time.monotonic()
        start_time_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        extra_headers = [
            f"{c['label']}_{'C' if c['mode'] == 'TC' else 'V'}"
            for c in en_extras
        ]
        headers = [
            "Timestamp", "Elapsed_s", "Phase",
            "Chamber_Amb_Temp_C", "Cell_Temp_C", "Cell_Volt_V", "Shunt_mV", "Current_A"
        ] + extra_headers

        rows_buffer = []
        has_recorded_data = False
        initial_ocv = None
        ref_temp = p["target_temp"]
        peak_current_a = 0.0
        max_temp_c = -999.0
        max_temp_sensor = "Cell_Temp"
        final_volt_v = None
        scope_ipeak = None
        scope_vmin = None
        dl_short = config.get_datalogger_short_name(p.get("datalogger_profile"))
        sc_short = config.get_scope_short_name(p.get("scope_profile"))

        def _record_row(writer, f_csv, phase, el, ta, tc, vc, smv, ia, extras):
            nonlocal has_recorded_data, peak_current_a, max_temp_c, max_temp_sensor, final_volt_v
            ex_vals = tuple(extras.get(c["label"], "") for c in en_extras)
            row = (datetime.now().strftime("%H:%M:%S"), el, phase, ta, tc, vc, smv, ia) + ex_vals
            writer.writerow(row)
            f_csv.flush()
            rows_buffer.append(row)
            has_recorded_data = True
            if ia > peak_current_a:
                peak_current_a = ia
            if tc > max_temp_c:
                max_temp_c = tc
                max_temp_sensor = "Cell_Temp"
            for c in en_extras:
                if c.get("mode") == "TC":
                    val = extras.get(c["label"])
                    if val is not None and val > max_temp_c:
                        max_temp_c = val
                        max_temp_sensor = c["label"]
            final_volt_v = vc

        try:
            # 1. CONNECT & INITIAL SAFETY CHECK
            self._status("STEP 1/5: CONNECTING TO EQUIPMENT...", "#fff3bf", "#d9480f")
            conn_msg = self.hw.connect(p, use_chamber=use_chamber, use_scope=auto_scope, use_inj_psu=is_dry)
            if p.get("use_scope") and not auto_scope:
                self._log("Oscilloscope auto-capture is OFF — skipping automatic scope capture.")
            instrument_idns = self.hw.get_instrument_idns() if hasattr(self.hw, "get_instrument_idns") else {}
            self._log(conn_msg)
            if admin_bypass:
                self._log("[ADMIN BYPASS] Running test with pre-check bypass enabled (safety shutdown remains active).")
            self._log(f"Report Output Target: {xlsx_path}")
            self._log(
                f"Configured Short-Circuit Duration: {p['short_duration_min']:g} min "
                f"({p['short_duration_s']:.1f}s)"
            )
            self._safe_mosfet_off("STARTUP SAFETY CHECK")
            if is_dry:
                self._safe_injection_off("DRY-RUN STARTUP SAFETY CHECK")

            if p.get("auto_config_gp10", False):
                self._status(f"STEP 1/5: CONFIGURING {dl_short.upper()} CHANNELS...", "#fff3bf", "#d9480f")
                cfg_msg = self.hw.configure_gp10(core_channels, extra_channels)
                self._log(cfg_msg)
            else:
                self.hw.set_gp10_channel_map(core_channels, extra_channels)

            with open(recovery_csv_path, mode="w", newline="", encoding="utf-8") as f_csv:
                writer = csv.writer(f_csv, delimiter="\t", lineterminator="\r\n") if is_txt else csv.writer(f_csv)
                writer.writerow(headers)
                f_csv.flush()

                tc, ta, vc, smv, ia, extras = self.hw.read_gp10_data(p["fast_forward"])
                initial_ocv = vc
                initial_ta = ta
                ref_temp = p["target_temp"] if use_chamber else initial_ta
                _record_row(writer, f_csv, "PRE_SHORT", round(time.monotonic() - t0, 1), ta, tc, vc, smv, ia, extras)
                self._log(f"Initial Reading -> Chamber/Amb: {ta:.2f} °C | Cell Temp: {tc:.2f} °C | Cell OCV: {vc:.4f} V")

                if use_chamber:
                    soak_total_sec = max(0.0, float(self.get_param("soak_min", p["soak_min"])) * 60.0)
                    self._soak_timer(soak_total_sec, soak_total_sec, "WAITING")

                    last_chamber_setpoint, ref_temp = self._run_ramping(
                        p, t0, ref_temp, writer, f_csv, _record_row
                    )
                    last_chamber_setpoint, ref_temp = self._run_soaking(
                        p, t0, last_chamber_setpoint, ref_temp, writer, f_csv, _record_row
                    )
                else:
                    self._soak_timer(0.0, 0.0, "SKIPPED")
                    self._log(
                        f"Chamber PDL-3J disabled: Skipping Ramping & Soaking. "
                        f"Using initial {dl_short} ambient ({initial_ta:.2f} °C) as end-condition reference "
                        f"(Cell Temp <= {ref_temp + config.STOP_TEMP_OFFSET_C:.2f} °C)."
                    )

                if self.stop_event.is_set():
                    raise InterruptedError("Test stopped by user before Short Circuit.")

                if is_dry:
                    dummy_ocv = float(p.get("dummy_ocv_v", config.DEFAULT_DUMMY_CELL_OCV_V))
                    dummy_curr = float(p.get("dummy_curr_a", config.DEFAULT_DUMMY_CELL_CURR_A))
                    self._log(
                        f"DRY-RUN: Enabling Injection PSU as Dummy Cell "
                        f"({dummy_ocv:.2f} V, {dummy_curr:.2f} A limit)."
                    )
                    self.hw.set_injection_psu(dummy_ocv, dummy_curr, turn_on=True)
                    self.stop_event.wait(timeout=1.0)
                    if self.stop_event.is_set():
                        raise InterruptedError("Dry-run test stopped during Dummy Cell PSU startup.")
                    self._log("[DRY-RUN] Soaking complete — Dummy Cell PSU turned ON before Pre-Short Delay.")
                    initial_ocv = dummy_ocv

                # 4. ARM OSCILLOSCOPE (OPTIONAL) & PRE-SHORT BASELINE COUNTDOWN
                self._run_pre_short(p, t0, initial_ocv, writer, f_csv, _record_row)

                # 5. TRIGGER MOSFET SHORT CIRCUIT & CONTINUOUS LOGGING
                verdict, scope_vmin, scope_ipeak = self._run_short_circuit(
                    p, t0, ref_temp, sc_short, safety_extra_tcs, writer, f_csv, _record_row
                )

        except InterruptedError as e:
            verdict = "STOPPED MANUALLY (EMERGENCY STOP)"
            self._log(str(e))
        except Exception as e:
            logger.exception("Unhandled exception during test sequence for sample '%s'", p.get("sample_id"))
            verdict = f"ERROR: {e}"
            self._log(f"ERROR: {e}")
        finally:
            scope_triggered = "N/A"
            scope_clipped = "N/A"
            scope_file_str = "None (Not Triggered / Disabled)"
            scope_file_path = "None (Not Triggered / Disabled)"
            scope_png_path = "None (Not Captured / Disabled)"
            scope_csv_path = "None (Not Captured / Disabled)"
            if self.hw:
                self._safe_mosfet_off("TEST SHUTDOWN / EMERGENCY STOP")
                if is_dry:
                    self._safe_injection_off("DRY-RUN SHUTDOWN / EMERGENCY STOP")
                # Post-test verified oscilloscope capture ONLY after PSU OUTP OFF is confirmed
                if not p.get("use_scope"):
                    self._log("Scope capture skipped: Oscilloscope disabled.")
                elif not auto_scope:
                    self._log("Oscilloscope auto-capture is OFF — skipping automatic scope capture.")
                elif has_recorded_data:
                    os.makedirs(scope_dir, exist_ok=True)
                    trig_ok = False
                    trig_msg = ""
                    trig_err = False
                    scope_unresponsive = False
                    try:
                        self._log(f"Verifying oscilloscope ({sc_short}) trigger status...")
                        trig_ok, trig_msg = self.hw.verify_trigger_captured()
                    except Exception as trig_exc:
                        trig_ok = False
                        trig_err = True
                        trig_msg = str(trig_exc)
                        logger.warning("Oscilloscope trigger status query failed: %s", trig_exc)

                    if not trig_ok:
                        if not trig_err:
                            self._log(
                                "[SCOPE] Trigger not detected — forcing :STOP and capturing "
                                "fallback PNG/CSV for diagnostics."
                            )
                        try:
                            self.hw.force_stop_scope()
                        except Exception as stop_exc:
                            logger.warning("Oscilloscope :STOP command failed: %s", stop_exc)
                            if trig_err:
                                scope_unresponsive = True
                                scope_triggered = "ERROR (Unresponsive)"
                                self._log(
                                    "Oscilloscope unresponsive (VI_ERROR_TMO) — skipping PNG/CSV capture"
                                )
                            else:
                                self._log(f"[SCOPE] Warning: :STOP command failed: {stop_exc}")
                        if not scope_unresponsive:
                            scope_triggered = "NO (Fallback Captured)"
                            png_path = os.path.join(scope_dir, f"{base_name}_scope_UNTRIGGERED.png")
                            csv_path = os.path.join(scope_dir, f"{base_name}_scope_UNTRIGGERED.{'txt' if is_txt else 'csv'}")
                    else:
                        scope_triggered = "YES"
                        self._log(f"[SCOPE] {trig_msg}")
                        png_path = os.path.join(scope_dir, f"{base_name}_scope.png")
                        csv_path = os.path.join(scope_dir, f"{base_name}_scope.{'txt' if is_txt else 'csv'}")

                    saved_scope_files = []
                    saved_scope_paths = []

                    if not scope_unresponsive:
                        try:
                            if self.hw.capture_screenshot(png_path):
                                self._log(f"Oscilloscope screenshot saved: {png_path}")
                                saved_scope_files.append(os.path.basename(png_path))
                                saved_scope_paths.append(png_path)
                                scope_png_path = png_path
                            else:
                                self._log("[SCOPE] ERROR: Oscilloscope screenshot capture returned False.")
                        except Exception as png_exc:
                            logger.error("Post-test oscilloscope PNG capture error: %s", png_exc)
                            if "VI_ERROR_TMO" in str(png_exc).upper() or "TIMEOUT" in str(png_exc).upper():
                                scope_unresponsive = True
                                self._log(
                                    "Oscilloscope unresponsive (VI_ERROR_TMO) — skipping PNG/CSV capture"
                                )
                            else:
                                self._log(f"[SCOPE] ERROR capturing PNG ({png_path}): {png_exc}")

                    if not scope_unresponsive:
                        try:
                            wf = self.hw.capture_waveform(
                                config.get_active_scope_channels(p.get("scope_cfg")) or [1, 2], csv_path
                            )
                            if wf.get("triggered") and wf.get("points", 0) > 0:
                                scope_ipeak = wf.get("peak_current_a", scope_ipeak)
                                scope_vmin = wf.get("min_voltage_v", scope_vmin)
                                saved_scope_files.append(os.path.basename(csv_path))
                                saved_scope_paths.append(csv_path)
                                scope_csv_path = csv_path
                                if wf.get("clipped"):
                                    scope_clipped = "YES (Adjust V/div)"
                                    self._log("Warning: Waveform clipped (adjust V/div)")
                                else:
                                    scope_clipped = "NO"
                                self._log(
                                    f"Oscilloscope waveform saved ({wf['points']} pts): {csv_path} "
                                    f"| Peak I={scope_ipeak} A, Min V={scope_vmin} V"
                                )
                            else:
                                self._log("[SCOPE] ERROR: Oscilloscope waveform capture returned 0 points.")
                        except Exception as csv_exc:
                            logger.error("Post-test oscilloscope CSV capture error: %s", csv_exc)
                            self._log(f"[SCOPE] ERROR capturing CSV ({csv_path}): {csv_exc}")

                    if saved_scope_files:
                        scope_file_str = ", ".join(saved_scope_files)
                        scope_file_path = "\n".join(saved_scope_paths)
                turn_off_ch = bool(
                    self.get_param("turn_off_chamber_after_test", p.get("turn_off_chamber_after_test", False))
                )
                ret_amb = bool(
                    self.get_param("return_chamber_ambient", p.get("return_chamber_ambient", False))
                )
                if ret_amb and turn_off_ch:
                    turn_off_ch = False
                is_safety_abort = (
                    self.stop_event.is_set()
                    or "ABORTED" in str(verdict).upper()
                    or "STOPPED" in str(verdict).upper()
                    or "ERROR" in str(verdict).upper()
                )
                if use_chamber and ret_amb and not turn_off_ch and not is_safety_abort:
                    try:
                        self._log("Returning chamber to ambient (23.0°C)...")
                        self.hw.set_chamber_temp(23.0)
                    except Exception as amb_exc:
                        logger.warning("Post-test return chamber to 23.0°C failed: %s", amb_exc)
                        self._log(f"WARNING: Could not return chamber to ambient (23.0°C): {amb_exc}")
                should_stop_chamber = (not use_chamber) or is_safety_abort or turn_off_ch
                if use_chamber and not should_stop_chamber:
                    if ret_amb:
                        self._log("Chamber left running in CONSTANT mode (returning to 23.0°C).")
                    else:
                        self._log("Chamber left running in CONSTANT mode at current setpoint.")
                self.hw.close(stop_chamber=should_stop_chamber)

            end_time_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            summary_meta = {
                "sample_id": p["sample_id"],
                "chamber_ramp_mode": ramp_mode_str if use_chamber else "N/A (Chamber Disabled)",
                "operator": p.get("operator", "") or "N/A",
                "cell_model": p.get("cell_model", "") or "N/A",
                "remarks": p.get("remarks", "") or "N/A",
                "instrument_idns": instrument_idns,
                "start_time": start_time_str,
                "end_time": end_time_str,
                "mode": p["mode"],
                "ref_temp_label": "Target Chamber Temp (°C)" if use_chamber else "Initial Ambient Ref Temp (°C)",
                "ref_temp": round(ref_temp, 2),
                "psu_profile": p.get("psu_profile") or config.DEFAULT_PSU_PROFILE,
                "psu_channel": int(p.get("psu_channel") or config.DEFAULT_PSU_CHANNEL),
                "mosfet_v": self.get_param("mosfet_v", p["mosfet_v"]),
                "shunt_ratio": self.get_param("shunt_ratio", p["shunt_ratio"]),
                "short_duration_min": self.get_param("short_duration_min", p["short_duration_min"]),
                "short_duration_s": self.get_param("short_duration_s", p["short_duration_s"]),
                "initial_ocv": initial_ocv,
                "peak_current_a": round(peak_current_a, 2),
                "max_temp_c": round(max_temp_c, 2) if max_temp_c > -900 else None,
                "max_temp_sensor": max_temp_sensor,
                "final_volt_v": final_volt_v,
                "use_scope": p["use_scope"],
                "scope_short": sc_short,
                "scope_triggered": scope_triggered,
                "scope_ipeak": scope_ipeak,
                "scope_vmin": scope_vmin,
                "scope_clipped": scope_clipped,
                "scope_file": scope_file_str,
                "scope_png_path": scope_png_path,
                "scope_csv_path": scope_csv_path,
                "admin_bypass": "YES" if admin_bypass else "NO",
                "audit_notes": "; ".join(self.audit_notes) if self.audit_notes else "None",
                "verdict": verdict,
            }
            if not has_recorded_data:
                self._cleanup_recovery_csv(recovery_csv_path)
                saved_path = "None (No data recorded)"
                self._log("Safe shutdown complete (MOSFET OFF, Chamber STANDBY). No data recorded — Excel export skipped.")
            else:
                saved_path = self._export_excel_report(
                    xlsx_path, recovery_csv_path, headers, rows_buffer, summary_meta, en_extras
                )
                self._log(f"Safe shutdown complete (MOSFET OFF, Chamber STANDBY). Report saved: {saved_path}")
            self.msg_queue.put(("DONE", {
                "verdict": verdict,
                "sample_id": p["sample_id"],
                "max_temp": round(max_temp_c, 2) if max_temp_c > -900 else None,
                "peak_curr": round(peak_current_a, 2),
                "final_volt": final_volt_v,
                "file_path": saved_path,
                "scope_file_path": scope_file_path,
                "scope_png_path": scope_png_path,
                "scope_csv_path": scope_csv_path,
            }))

    def _run_ramping(self, p, t0, ref_temp, writer, f_csv, record_row):
        """Step 2: Ramp chamber PDL-3J toward target temperature (default rule or custom ramp duration)."""
        last_chamber_setpoint = config.validate_test_temp(self.get_param("target_temp", p["target_temp"]))
        tol = 5.0 if abs(last_chamber_setpoint - 23.0) < 1.0 else 2.0
        custom_ramp_en = bool(p.get("chamber_custom_ramp_enabled", False))
        ramp_hr = max(0, int(p.get("chamber_ramp_hours", 0) or 0))
        ramp_min = max(0, int(p.get("chamber_ramp_minutes", 30) or 0))
        total_ramp_s = (ramp_hr * 3600) + (ramp_min * 60)

        use_controlled_ramp = custom_ramp_en and total_ramp_s > 0
        if custom_ramp_en and total_ramp_s <= 0:
            self._log("Chamber Ramp: Custom (0h 0m) — commanding target setpoint directly at full speed.")
        elif use_controlled_ramp:
            self._log(
                f"Chamber Ramp: Custom ({ramp_hr}h {ramp_min}m, {total_ramp_s}s) toward {last_chamber_setpoint} °C "
                f"(Tolerance ±{tol}°C)."
            )
        else:
            self._log(f"Chamber Ramp: Default rule -> {last_chamber_setpoint} °C (Tolerance ±{tol}°C).")

        if not use_controlled_ramp:
            self.hw.set_chamber_temp(last_chamber_setpoint)

        comm_err_streak = 0
        start_ta = None
        last_sent_sp = None
        ramp_elapsed_s = 0.0
        last_step_t = time.monotonic()

        while not self.stop_event.is_set():
            cur_target = config.validate_test_temp(self.get_param("target_temp", last_chamber_setpoint))
            if self.pause_event is not None and self.pause_event.is_set():
                self._status(f"STEP 2/5: RAMPING PAUSED (Target: {cur_target}°C)", "#fff3bf", "#d9480f")
                last_step_t = time.monotonic()
                self.stop_event.wait(timeout=0.25)
                continue

            if abs(cur_target - last_chamber_setpoint) > 1e-6:
                last_chamber_setpoint = cur_target
                ref_temp = cur_target
                tol = 5.0 if abs(cur_target - 23.0) < 1.0 else 2.0
                if not use_controlled_ramp:
                    self.hw.set_chamber_temp(cur_target)
                self._log(f"Chamber PDL-3J target updated to {cur_target} °C (Tolerance ±{tol}°C).")

            loop_start = time.monotonic()
            try:
                tc, ta, vc, smv, ia, extras = self.hw.read_gp10_data(p["fast_forward"])
                comm_err_streak = 0
            except Exception as read_exc:
                comm_err_streak += 1
                self._log(
                    f"WARNING: Datalogger read failure ({comm_err_streak}/{config.MAX_CONSECUTIVE_COMM_ERRORS}): "
                    f"{read_exc}"
                )
                if comm_err_streak >= config.MAX_CONSECUTIVE_COMM_ERRORS:
                    self._safe_mosfet_off("COMM-LOSS WATCHDOG")
                    self._log(
                        f"CRITICAL SAFETY ABORT (COMM-LOSS WATCHDOG): Datalogger failed {comm_err_streak} "
                        f"consecutive reads ({read_exc}). MOSFET PSU forced OFF immediately."
                    )
                    break
                self.stop_event.wait(timeout=0.05 if p["fast_forward"] else 0.5)
                continue
            if math.isnan(tc) or math.isnan(ta) or math.isnan(vc) or math.isnan(ia):
                raise RuntimeError(
                    f"Invalid NaN sensor reading during RAMPING (Ta={ta}, Tc={tc}, Vc={vc}, I={ia})"
                )

            if use_controlled_ramp:
                if start_ta is None:
                    start_ta = ta
                now_t = time.monotonic()
                ramp_elapsed_s += max(0.0, now_t - last_step_t)
                last_step_t = now_t
                frac = min(1.0, ramp_elapsed_s / float(total_ramp_s))
                step_sp = round(start_ta + (cur_target - start_ta) * frac, 2)
                if last_sent_sp is None or abs(step_sp - last_sent_sp) >= 0.2 or frac >= 1.0:
                    self.hw.set_chamber_temp(step_sp)
                    last_sent_sp = step_sp

            el = round(time.monotonic() - t0, 1)
            record_row(writer, f_csv, "RAMPING", el, ta, tc, vc, smv, ia, extras)
            status_lbl = (
                f"STEP 2/5: CUSTOM RAMP TO {cur_target}°C (SP: {last_sent_sp:.1f}°C, Cur: {ta:.1f}°C)"
                if (use_controlled_ramp and last_sent_sp is not None)
                else f"STEP 2/5: RAMPING CHAMBER TO {cur_target}°C (Current: {ta:.1f}°C)"
            )
            self._data(el, tc, ta, vc, ia, extras, status_lbl, "#d0ebff", "#1864ab")

            if (not use_controlled_ramp or ramp_elapsed_s >= total_ramp_s) and abs(ta - cur_target) <= tol:
                self._log(f"Chamber temperature reached target ({ta:.2f} °C). Starting Soaking phase.")
                break

            target_interval = 0.4 if p["fast_forward"] else 1.0
            sleep_s = max(0.0, target_interval - (time.monotonic() - loop_start))
            self.stop_event.wait(timeout=sleep_s)

        return last_chamber_setpoint, ref_temp

    def _run_soaking(self, p, t0, last_chamber_setpoint, ref_temp, writer, f_csv, record_row):
        """Step 3: Thermal soaking countdown with live pause, soak_min, and target_temp updates."""
        soak_elapsed = 0.0

        while not self.stop_event.is_set():
            cur_soak_min = float(self.get_param("soak_min", p["soak_min"]))
            target_soak_s = max(0.0, cur_soak_min * 60.0)
            if soak_elapsed >= target_soak_s:
                break
            rem_sec = max(0.0, target_soak_s - soak_elapsed)
            mmss = self._fmt_mmss(rem_sec)

            if self.pause_event is not None and self.pause_event.is_set():
                self._soak_timer(rem_sec, target_soak_s, "PAUSED")
                self._status(f"STEP 3/5: THERMAL SOAKING PAUSED ({mmss})", "#fff3bf", "#d9480f")
                self.stop_event.wait(timeout=0.25)
                continue

            cur_target = config.validate_test_temp(self.get_param("target_temp", last_chamber_setpoint))
            if abs(cur_target - last_chamber_setpoint) > 1e-6:
                self.hw.set_chamber_temp(cur_target)
                last_chamber_setpoint = cur_target
                ref_temp = cur_target
                self._log(f"Chamber PDL-3J target updated during SOAKING to {cur_target} °C.")

            loop_start = time.monotonic()
            try:
                tc, ta, vc, smv, ia, extras = self.hw.read_gp10_data(p["fast_forward"])
                comm_err_streak = 0
            except Exception as read_exc:
                comm_err_streak += 1
                self._log(
                    f"WARNING: Datalogger read failure ({comm_err_streak}/{config.MAX_CONSECUTIVE_COMM_ERRORS}): "
                    f"{read_exc}"
                )
                if comm_err_streak >= config.MAX_CONSECUTIVE_COMM_ERRORS:
                    self._safe_mosfet_off("COMM-LOSS WATCHDOG")
                    mosfet_active = False
                    verdict = f"ABORTED (CRITICAL: Datalogger Comm-Loss x{comm_err_streak})"
                    self._log(
                        f"CRITICAL SAFETY ABORT (COMM-LOSS WATCHDOG): Datalogger failed {comm_err_streak} "
                        f"consecutive reads ({read_exc}). MOSFET PSU forced OFF immediately."
                    )
                    break
                self.stop_event.wait(timeout=0.05 if p["fast_forward"] else 0.5)
                continue
            if math.isnan(tc) or math.isnan(ta) or math.isnan(vc) or math.isnan(ia):
                raise RuntimeError(
                    f"Invalid NaN sensor reading during SOAKING (Ta={ta}, Tc={tc}, Vc={vc}, I={ia})"
                )
            el = round(time.monotonic() - t0, 1)
            record_row(writer, f_csv, "SOAKING", el, ta, tc, vc, smv, ia, extras)
            self._soak_timer(rem_sec, target_soak_s, "ACTIVE")
            self._data(
                el, tc, ta, vc, ia, extras,
                f"STEP 3/5: THERMAL SOAKING (Remaining: {mmss})",
                "#e5dbff", "#5f3dc4"
            )

            target_interval = 0.25 if p["fast_forward"] else 1.0
            sleep_s = max(0.0, target_interval - (time.monotonic() - loop_start))
            self.stop_event.wait(timeout=sleep_s)
            if p["fast_forward"]:
                sim_step = max(1.0, target_soak_s / 45.0) if target_soak_s > 0 else 1.0
                soak_elapsed += sim_step
            else:
                soak_elapsed += (time.monotonic() - loop_start)

        if not self.stop_event.is_set():
            final_soak_s = max(0.0, float(self.get_param("soak_min", p["soak_min"])) * 60.0)
            self._soak_timer(0.0, final_soak_s, "DONE")
            self._log("Soaking countdown complete (00:00). Proceeding to Short Circuit.")

        return last_chamber_setpoint, ref_temp

    def _run_pre_short(self, p, t0, initial_ocv, writer, f_csv, record_row):
        """Step 4: Optional oscilloscope arming & configurable PRE_SHORT baseline countdown."""
        if p["use_scope"] and p.get("scope_auto_capture", True):
            sc_cfg = config.normalize_scope_config(p.get("scope_cfg"))
            sc_cfg["scope_profile"] = p.get("scope_profile") or config.DEFAULT_SCOPE_PROFILE
            self.hw.arm_scope(initial_ocv=initial_ocv, scope_cfg=sc_cfg, shunt_ratio=p["shunt_ratio"])
            ocv_val = max(0.5, float(initial_ocv if initial_ocv is not None else 4.2))
            trig_lvl = (
                round(ocv_val * 0.75, 2)
                if sc_cfg.get("trigger_auto", False)
                else float(sc_cfg["trigger_level_v"])
            )
            active_txt = ", ".join(f"CH{n}" for n in config.get_active_scope_channels(sc_cfg))
            self._log(
                f"Oscilloscope configured & armed in SINGLE mode "
                f"(OCV={ocv_val:.2f}V, Active: {active_txt}, Timebase={config.format_timebase(sc_cfg['timebase_s'])}, "
                f"Trigger=CH{sc_cfg['trigger_source']} {sc_cfg['trigger_slope']} @ {trig_lvl}V)."
            )
            self.stop_event.wait(timeout=0.25)

        pre_short_s = max(0.0, float(self.get_param("pre_short_delay_s", 0.0)))
        if pre_short_s > 0.0 and not self.stop_event.is_set():
            self._log(f"Starting PRE_SHORT baseline countdown ({pre_short_s:.1f}s) before firing MOSFET.")
            pre_elapsed = 0.0
            while not self.stop_event.is_set():
                cur_pre_s = max(0.0, float(self.get_param("pre_short_delay_s", pre_short_s)))
                rem_s = max(0.0, cur_pre_s - pre_elapsed)
                if rem_s <= 0.0:
                    break
                if self.pause_event is not None and self.pause_event.is_set():
                    self._soak_timer(rem_s, cur_pre_s, "PRE_SHORT_PAUSED")
                    self._status(
                        f"PRE-SHORT PAUSED: {rem_s:.1f}s (Firing MOSFET)",
                        "#fff3bf", "#d9480f"
                    )
                    self.stop_event.wait(timeout=0.15)
                    continue

                loop_start = time.monotonic()
                tc, ta, vc, smv, ia, extras = self.hw.read_gp10_data(p["fast_forward"])
                el = round(time.monotonic() - t0, 1)
                record_row(writer, f_csv, "PRE_SHORT", el, ta, tc, vc, smv, ia, extras)
                self._soak_timer(rem_s, cur_pre_s, "PRE_SHORT")
                self._data(
                    el, tc, ta, vc, ia, extras,
                    f"PRE-SHORT: {rem_s:.1f}s (Firing MOSFET...)",
                    "#fff3bf", "#d9480f"
                )

                target_interval = 0.25 if p["fast_forward"] else 1.0
                if p["fast_forward"]:
                    sleep_s = max(0.0, target_interval - (time.monotonic() - loop_start))
                    self.stop_event.wait(timeout=sleep_s)
                    pre_elapsed += 1.0
                else:
                    # Emit smooth 0.15s UI countdown updates between 1.0s baseline instrument polls
                    poll_deadline = loop_start + target_interval
                    prev_t = time.monotonic()
                    while not self.stop_event.is_set():
                        now_t = time.monotonic()
                        pre_elapsed += (now_t - prev_t)
                        prev_t = now_t
                        cur_pre_s = max(0.0, float(self.get_param("pre_short_delay_s", pre_short_s)))
                        rem_s = max(0.0, cur_pre_s - pre_elapsed)
                        if rem_s <= 0.0 or now_t >= poll_deadline:
                            break
                        if self.pause_event is not None and self.pause_event.is_set():
                            break
                        self._soak_timer(rem_s, cur_pre_s, "PRE_SHORT")
                        self._status(
                            f"PRE-SHORT: {rem_s:.1f}s (Firing MOSFET...)",
                            "#fff3bf", "#d9480f"
                        )
                        self.stop_event.wait(timeout=min(0.15, poll_deadline - now_t, rem_s))

            if self.stop_event.is_set():
                self._soak_timer(0.0, 0.0, "RESET")
                raise InterruptedError("Test stopped by user during Pre-Short Delay.")
            next_short_s = max(
                1.0,
                float(self.get_param("short_duration_s", p.get("short_duration_s", config.DEFAULT_SHORT_DURATION_S))),
            )
            self._soak_timer(next_short_s, next_short_s, "SHORT_ACTIVE")

    def _run_short_circuit(self, p, t0, ref_temp, sc_short, safety_extra_tcs, writer, f_csv, record_row):
        """Step 5: Fire MOSFET, log continuously, enforce >130°C cut-off & debounced PASS/Timeout."""
        cur_mv = float(self.get_param("mosfet_v", p["mosfet_v"]))
        self._log(f"MOSFET ON: Setting PSU to {cur_mv}V, current limit {config.MOSFET_CURRENT_LIMIT}A.")
        mosfet_active = bool(self.hw.set_mosfet_psu(cur_mv, config.MOSFET_CURRENT_LIMIT, turn_on=True))

        short_t0 = time.monotonic()
        last_beep_t = short_t0
        short_el_offset = round(short_t0 - t0, 1)
        sim_short_dur = 0.0
        target_short_s = max(
            1.0,
            float(self.get_param("short_duration_s", p.get("short_duration_s", config.DEFAULT_SHORT_DURATION_S))),
        )
        scope_read_done = False
        was_paused_in_short = False
        overheat_detected = False
        overheat_warned_no_cutoff = False
        scope_vmin = None
        scope_ipeak = None
        verdict = "ABORTED"
        comm_err_streak = 0
        short_peak_a = 0.0
        early_drop_detected = False
        is_dry_run = bool(p.get("hardware_dry_run", False)) or config.is_hardware_dry_run_mode(p.get("mode", ""))

        while not self.stop_event.is_set():
            if self.pause_event is not None and self.pause_event.is_set():
                if not was_paused_in_short:
                    self._safe_mosfet_off("PAUSE")
                    mosfet_active = False
                    self._log("SHORT CIRCUIT PAUSED: MOSFET PSU turned OFF safely.")
                    was_paused_in_short = True
                self._status("STEP 5/5: SHORT CIRCUIT PAUSED (MOSFET OFF)", "#fff3bf", "#d9480f")
                cur_dur_p = sim_short_dur if p["fast_forward"] else (time.monotonic() - short_t0)
                self._soak_timer(max(0.0, target_short_s - cur_dur_p), target_short_s, "SHORT_PAUSED")
                t_p = time.monotonic()
                self.stop_event.wait(timeout=0.25)
                short_t0 += (time.monotonic() - t_p)
                continue
            elif was_paused_in_short:
                cur_mv = float(self.get_param("mosfet_v", p["mosfet_v"]))
                mosfet_active = bool(self.hw.set_mosfet_psu(cur_mv, config.MOSFET_CURRENT_LIMIT, turn_on=True))
                last_beep_t = time.monotonic()
                self._log(f"SHORT CIRCUIT RESUMED: MOSFET PSU turned ON ({cur_mv}V).")
                was_paused_in_short = False

            loop_start = time.monotonic()
            try:
                tc, ta, vc, smv, ia, extras = self.hw.read_gp10_data(p["fast_forward"])
                comm_err_streak = 0
            except Exception as read_exc:
                comm_err_streak += 1
                self._log(
                    f"WARNING: Datalogger read failure ({comm_err_streak}/{config.MAX_CONSECUTIVE_COMM_ERRORS}): "
                    f"{read_exc}"
                )
                if comm_err_streak >= config.MAX_CONSECUTIVE_COMM_ERRORS:
                    self._safe_mosfet_off("COMM-LOSS WATCHDOG")
                    mosfet_active = False
                    verdict = f"ABORTED (CRITICAL: Datalogger Comm-Loss x{comm_err_streak})"
                    self._log(
                        f"CRITICAL SAFETY ABORT (COMM-LOSS WATCHDOG): Datalogger failed {comm_err_streak} "
                        f"consecutive reads ({read_exc}). MOSFET PSU forced OFF immediately."
                    )
                    break
                self.stop_event.wait(timeout=0.05 if p["fast_forward"] else 0.5)
                continue
            if math.isnan(tc) or math.isnan(vc) or math.isnan(ia):
                verdict = "ERROR: Invalid NaN sensor reading detected (Check Datalogger / Thermocouple)"
                self._log(f"CRITICAL SENSOR FAULT: {verdict} (Tc={tc}, Vc={vc}, I={ia})")
                self._safe_mosfet_off("SENSOR FAULT (NaN)")
                break
            if p["fast_forward"]:
                short_dur = sim_short_dur
                el = round(short_el_offset + short_dur, 1)
            else:
                short_dur = time.monotonic() - short_t0
                el = round(time.monotonic() - t0, 1)

            record_row(writer, f_csv, "SHORT_CIRCUIT", el, ta, tc, vc, smv, ia, extras)
            self._soak_timer(max(0.0, target_short_s - short_dur), target_short_s, "SHORT_ACTIVE")

            if ia > short_peak_a:
                short_peak_a = ia
            if (
                not is_dry_run
                and not early_drop_detected
                and 0.0 < short_dur < config.EARLY_CURRENT_DROP_WINDOW_S
            ):
                if (
                    ia < config.EARLY_CURRENT_DROP_MIN_A
                    or (
                        short_peak_a >= config.EARLY_CURRENT_DROP_MIN_A
                        and ia <= short_peak_a * config.EARLY_CURRENT_DROP_RATIO
                    )
                ):
                    early_drop_detected = True
                    self._log(
                        f"FAIL CRITERION TRIGGERED: Sudden current drop detected at {short_dur:.2f}s "
                        f"(I={ia:.2f}A, Peak={short_peak_a:.2f}A) < {config.EARLY_CURRENT_DROP_WINDOW_S:.1f}s."
                    )
                    if config.ABORT_ON_EARLY_CURRENT_DROP:
                        self._safe_mosfet_off("EARLY CURRENT DROP < 3s")
                        mosfet_active = False
                        verdict = "FAIL (SUDDEN CURRENT DROP < 3s)"
                        break

            if p["use_scope"] and p.get("scope_auto_capture", True) and not scope_read_done and short_dur >= 2.0:
                vmin_sc, ipeak_sc = self.hw.read_scope_peak()
                if ipeak_sc == "OVERFLOW" or vmin_sc == "OVERFLOW":
                    self._log(
                        "Scope warning: Peak current exceeded screen range. "
                        "Try selecting a higher Current Profile preset next time."
                    )
                elif ipeak_sc is not None:
                    scope_vmin, scope_ipeak = vmin_sc, ipeak_sc
                    self._log(f"Oscilloscope ({sc_short}) -> Peak Current: {ipeak_sc} A | Min Voltage: {vmin_sc} V")
                scope_read_done = True

            trip_label = None
            trip_temp = None
            if tc > config.MAX_SAFE_TEMP_C:
                trip_label, trip_temp = "Cell_Temp", tc
            else:
                for lbl in safety_extra_tcs:
                    val = extras.get(lbl)
                    if val is not None and val > config.MAX_SAFE_TEMP_C:
                        trip_label, trip_temp = lbl, val
                        break

            if trip_label is not None:
                overheat_detected = True
                st_txt = f"FAIL >130°C ({trip_label}={trip_temp:.1f}°C)! V={vc:.3f}V, I={ia:.1f}A"
                bg_c, fg_c = "#ffc9c9", "#a61e4d"
                if bool(self.get_param("auto_cutoff", p["auto_cutoff"])):
                    self._log(
                        f"FAIL: Over-temperature on '{trip_label}' ({trip_temp:.2f}°C) "
                        f"exceeded {config.MAX_SAFE_TEMP_C}°C!"
                    )
                    verdict = f"FAIL (Overheat > {config.MAX_SAFE_TEMP_C:.0f}°C - Auto Cut-Off)"
                    self._safe_mosfet_off("OVERHEAT >130°C AUTO CUT-OFF")
                    self._log(f"AUTO CUT-OFF ({trip_label}): MOSFET power supply turned OFF immediately.")
                    self._data(el, tc, ta, vc, ia, extras, st_txt, bg_c, fg_c)
                    break
                elif not overheat_warned_no_cutoff:
                    overheat_warned_no_cutoff = True
                    self._log(
                        f"WARNING: Cell Temp exceeded {config.MAX_SAFE_TEMP_C:.0f}°C "
                        f"(Auto Cut-Off is OFF — continuing test)"
                    )
            elif tc >= config.WARN_CELL_TEMP_C:
                st_txt = f"CAUTION >75°C: DO NOT APPROACH CELL! (V={vc:.3f}V, I={ia:.1f}A, T={tc:.1f}°C)"
                bg_c, fg_c = "#ffe3e3", "#c92a2a"
            else:
                st_txt = f"STEP 5/5: SHORT CIRCUIT ACTIVE ({int(short_dur)}/{int(round(target_short_s))}s | I={ia:.1f}A)"
                bg_c, fg_c = "#fff9db", "#e67700"

            self._data(el, tc, ta, vc, ia, extras, st_txt, bg_c, fg_c)

            temp_limit_end = ref_temp + config.STOP_TEMP_OFFSET_C
            if short_dur >= target_short_s:
                if overheat_detected:
                    verdict = f"FAIL (Overheat > {config.MAX_SAFE_TEMP_C:.0f}°C)"
                elif early_drop_detected:
                    verdict = "FAIL (SUDDEN CURRENT DROP < 3s)"
                elif vc < config.STOP_VOLTAGE_V and tc <= temp_limit_end:
                    verdict = f"PASS ({int(round(target_short_s))}s COMPLETE — VOLTAGE < 0.1V & TEMP STABILIZED)"
                else:
                    verdict = f"PASS ({int(round(target_short_s))}s LOGGING COMPLETE)"
                self._log(
                    f"Short-circuit logging duration ({target_short_s:.0f}s) completed "
                    f"(V={vc:.4f}V, T={tc:.2f}°C). Test completed [{verdict}]."
                )
                break

            if mosfet_active and not self.stop_event.is_set() and not p.get("hardware_dry_run", False):
                now_beep = time.monotonic()
                if (now_beep - last_beep_t) >= max(1.0, float(config.PSU_BEEP_INTERVAL_S)):
                    self.hw.beep()
                    last_beep_t = now_beep

            if p["fast_forward"]:
                self.stop_event.wait(timeout=0.05)
                sim_short_dur += 4.0
            else:
                sleep_s = max(0.0, 1.0 - (time.monotonic() - loop_start))
                self.stop_event.wait(timeout=sleep_s)

        if self.stop_event.is_set():
            verdict = "STOPPED MANUALLY (EMERGENCY STOP)"
        self._soak_timer(0.0, 0.0, "RESET")

        return verdict, scope_vmin, scope_ipeak

    def _export_excel_report(self, xlsx_path, recovery_csv_path, headers, rows_buffer, meta, en_extras):
        if str(xlsx_path).lower().endswith(".txt"):
            return excel_report.export_short_circuit_txt_report(
                xlsx_path, recovery_csv_path, headers, rows_buffer, meta, en_extras, log_fn=self._log
            )
        return excel_report.export_short_circuit_report(
            xlsx_path, recovery_csv_path, headers, rows_buffer, meta, en_extras, log_fn=self._log
        )

    def run_resistance_sequence(self, p):
        return resistance_engine.run_resistance_sequence(self, p, real_hw_cls=RealHardware)

    def _export_resistance_excel_report(self, xlsx_path, recovery_csv_path, headers, rows_buffer, meta):
        if str(xlsx_path).lower().endswith(".txt"):
            return excel_report.export_resistance_txt_report(
                xlsx_path, recovery_csv_path, headers, rows_buffer, meta, log_fn=self._log
            )
        return excel_report.export_resistance_report(
            xlsx_path, recovery_csv_path, headers, rows_buffer, meta, log_fn=self._log
        )
