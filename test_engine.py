# =====================================================================
# FILE: test_engine.py
# Block 3: Automation Engine (State Machine) Automated Test Procedure
# =====================================================================
import os
import sys
import csv
import math
import time
import threading
from datetime import datetime
import config
from hardware_sim import SimulatedHardware
from hardware_real import RealHardware

logger = config.get_logger(__name__)

try:
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    from openpyxl.chart import LineChart, Reference
    from openpyxl.utils import get_column_letter
    OPENPYXL_AVAILABLE = True
except ImportError:
    OPENPYXL_AVAILABLE = False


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
        scope_dir = (
            config.get_log_output_dir(base_log_dir, p["mode"], is_scope=True)
            if p.get("use_scope")
            else os.path.join(base_log_dir, config.LOG_SUBFOLDER_SCOPE)
        )
        is_dry = config.is_hardware_dry_run_mode(p["mode"])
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
        base_name = f"{p['sample_id']}_DRYRUN_{temp_tag}_{ts_file}" if is_dry else f"{p['sample_id']}_{temp_tag}_{ts_file}"
        recovery_csv_path = os.path.join(log_dir, f"{base_name}_recovery.csv")
        xlsx_path = os.path.join(log_dir, f"{base_name}.xlsx")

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
            conn_msg = self.hw.connect(p, use_chamber=use_chamber, use_scope=p["use_scope"], use_inj_psu=is_dry)
            instrument_idns = self.hw.get_instrument_idns() if hasattr(self.hw, "get_instrument_idns") else {}
            self._log(conn_msg)
            if admin_bypass:
                self._log("[ADMIN BYPASS] Running test with pre-check bypass enabled (safety shutdown remains active).")
            self._log(f"Excel Output Target: {xlsx_path}")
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
                writer = csv.writer(f_csv)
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
                            csv_path = os.path.join(scope_dir, f"{base_name}_scope_UNTRIGGERED.csv")
                    else:
                        scope_triggered = "YES"
                        self._log(f"[SCOPE] {trig_msg}")
                        png_path = os.path.join(scope_dir, f"{base_name}_scope.png")
                        csv_path = os.path.join(scope_dir, f"{base_name}_scope.csv")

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
                if use_chamber and bool(
                    self.get_param("return_chamber_ambient", p.get("return_chamber_ambient", False))
                ):
                    try:
                        self._log("Returning chamber to ambient (23.0°C)...")
                        self.hw.set_chamber_temp(23.0)
                    except Exception as amb_exc:
                        logger.warning("Post-test return chamber to 23.0°C failed: %s", amb_exc)
                        self._log(f"WARNING: Could not return chamber to ambient (23.0°C): {amb_exc}")
                self.hw.close()

            end_time_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            summary_meta = {
                "sample_id": p["sample_id"],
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
        """Step 2: Ramp chamber PDL-3J toward target temperature with pause & live-update support."""
        last_chamber_setpoint = config.validate_test_temp(self.get_param("target_temp", p["target_temp"]))
        tol = 5.0 if abs(last_chamber_setpoint - 23.0) < 1.0 else 2.0
        self.hw.set_chamber_temp(last_chamber_setpoint)
        self._log(f"Chamber PDL-3J set to {last_chamber_setpoint} °C (Tolerance ±{tol}°C).")

        while not self.stop_event.is_set():
            cur_target = config.validate_test_temp(self.get_param("target_temp", last_chamber_setpoint))
            if self.pause_event is not None and self.pause_event.is_set():
                self._status(f"STEP 2/5: RAMPING PAUSED (Target: {cur_target}°C)", "#fff3bf", "#d9480f")
                self.stop_event.wait(timeout=0.25)
                continue

            if abs(cur_target - last_chamber_setpoint) > 1e-6:
                self.hw.set_chamber_temp(cur_target)
                last_chamber_setpoint = cur_target
                ref_temp = cur_target
                tol = 5.0 if abs(cur_target - 23.0) < 1.0 else 2.0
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
                    f"Invalid NaN sensor reading during RAMPING (Ta={ta}, Tc={tc}, Vc={vc}, I={ia})"
                )
            el = round(time.monotonic() - t0, 1)
            record_row(writer, f_csv, "RAMPING", el, ta, tc, vc, smv, ia, extras)
            self._data(
                el, tc, ta, vc, ia, extras,
                f"STEP 2/5: RAMPING CHAMBER TO {cur_target}°C (Current: {ta:.1f}°C)",
                "#d0ebff", "#1864ab"
            )

            if abs(ta - cur_target) <= tol:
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
        if p["use_scope"]:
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

            if p["use_scope"] and not scope_read_done and short_dur >= 2.0:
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
        if not OPENPYXL_AVAILABLE:
            self._log(
                f"WARNING: 'openpyxl' is not installed (pip install openpyxl). "
                f"Keeping crash-recovery CSV file: {recovery_csv_path}"
            )
            return recovery_csv_path

        try:
            wb = Workbook()

            # --- SHEET 1: SUMMARY ---
            ws_sum = wb.active
            ws_sum.title = "Summary"

            title_font = Font(name="Calibri", size=14, bold=True, color="FFFFFF")
            title_fill = PatternFill(start_color="1864AB", end_color="1864AB", fill_type="solid")
            hdr_font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
            hdr_fill = PatternFill(start_color="2B547E", end_color="2B547E", fill_type="solid")
            key_font = Font(name="Calibri", size=10, bold=True, color="212529")
            val_font = Font(name="Calibri", size=10, color="212529")
            thin_side = Side(style="thin", color="CCCCCC")
            cell_border = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)

            left_wrap = Alignment(horizontal="left", vertical="center", wrap_text=True)
            sec_fill = PatternFill(start_color="E7F1FF", end_color="E7F1FF", fill_type="solid")
            sec_font = Font(name="Calibri", size=10, bold=True, color="1B365D")
            alt_fill = PatternFill(start_color="F8F9FA", end_color="F8F9FA", fill_type="solid")
            white_fill = PatternFill(start_color="FFFFFF", end_color="FFFFFF", fill_type="solid")
            thin_grey = Side(style="thin", color="D0D7DE")
            sum_border = Border(left=thin_grey, right=thin_grey, top=thin_grey, bottom=thin_grey)

            ws_sum.merge_cells("A1:B1")
            ws_sum["A1"] = "3mOhm Cell Short Circuit Test Report"
            ws_sum["A1"].font = title_font
            ws_sum["A1"].fill = title_fill
            ws_sum["A1"].alignment = Alignment(horizontal="left", vertical="center")
            ws_sum.row_dimensions[1].height = 28

            ws_sum["A3"] = "Parameter"
            ws_sum["B3"] = "Value"
            ws_sum.row_dimensions[3].height = 22
            for col_l in ("A", "B"):
                ws_sum[f"{col_l}3"].font = hdr_font
                ws_sum[f"{col_l}3"].fill = hdr_fill
                ws_sum[f"{col_l}3"].alignment = left_wrap
                ws_sum[f"{col_l}3"].border = sum_border

            idns = meta.get("instrument_idns") or {}
            summary_sections = [
                ("1. Sample & Test Information", [
                    ("Sample ID", meta["sample_id"], None),
                    ("Operator", meta.get("operator", "N/A"), None),
                    ("Battery/Cell Model", meta.get("cell_model", "N/A"), None),
                    ("Remarks", meta.get("remarks", "N/A"), None),
                    ("Start Time", meta["start_time"], None),
                    ("End Time", meta["end_time"], None),
                    ("Operation Mode", meta["mode"], None),
                ]),
                ("2. Test Configuration", [
                    (meta["ref_temp_label"], meta["ref_temp"], "0.0"),
                    ("MOSFET PSU Model", f"{meta.get('psu_profile', config.DEFAULT_PSU_PROFILE)} (Ch {meta.get('psu_channel', 1)})", None),
                    ("MOSFET Control Voltage (V)", meta["mosfet_v"], "0.0"),
                    ("Shunt Ratio (A/mV)", meta["shunt_ratio"], "0.0"),
                    (
                        "Short-Circuit Duration (min)",
                        f"{meta.get('short_duration_min', config.DEFAULT_SHORT_DURATION_MIN):g} "
                        f"({meta.get('short_duration_s', config.DEFAULT_SHORT_DURATION_S):.0f}s)",
                        None,
                    ),
                ]),
                ("3. Measurement Results", [
                    ("Initial Cell OCV (V)", meta["initial_ocv"] if meta["initial_ocv"] is not None else "N/A", "0.0000"),
                    ("Peak Short Current (A)", meta["peak_current_a"], "0.00"),
                    (
                        f"Max Sensor Temp (°C) [{meta['max_temp_sensor']}]",
                        meta["max_temp_c"] if meta["max_temp_c"] is not None else "N/A",
                        "0.00",
                    ),
                    ("Final Cell Voltage (V)", meta["final_volt_v"] if meta["final_volt_v"] is not None else "N/A", "0.0000"),
                ]),
                ("4. Oscilloscope Capture", [
                    ("Scope Triggered", meta.get("scope_triggered", "N/A") if meta["use_scope"] else "N/A", None),
                    (
                        "Scope Peak Current (A)",
                        meta["scope_ipeak"] if (meta["use_scope"] and meta["scope_ipeak"] is not None) else "N/A",
                        "0.00",
                    ),
                    (
                        "Scope Min Voltage (V)",
                        meta["scope_vmin"] if (meta["use_scope"] and meta["scope_vmin"] is not None) else "N/A",
                        "0.0000",
                    ),
                    ("Scope Clipping Warning", meta.get("scope_clipped", "N/A") if meta["use_scope"] else "N/A", None),
                    ("Oscilloscope File", meta.get("scope_file", "None (Not Triggered / Disabled)"), None),
                    ("Oscilloscope PNG Path", meta.get("scope_png_path", "None (Not Captured / Disabled)"), None),
                    ("Oscilloscope CSV Path", meta.get("scope_csv_path", "None (Not Captured / Disabled)"), None),
                ]),
                ("5. Instrument Traceability (*IDN?)", [
                    ("PSU *IDN?", idns.get("psu", "N/A"), None),
                    ("Datalogger *IDN?", idns.get("datalogger", "N/A"), None),
                    ("Oscilloscope *IDN?", idns.get("oscilloscope", "N/A"), None),
                    ("Chamber *IDN?", idns.get("chamber", "N/A"), None),
                ]),
                ("6. Audit & Verdict", [
                    ("Admin Pre-Check Bypass", meta.get("admin_bypass", "NO"), None),
                    ("Mid-Test Parameter Changes", meta.get("audit_notes", "None"), None),
                    ("Final Verdict", meta["verdict"], None),
                ]),
            ]

            row_idx = 4
            for sec_title, rows in summary_sections:
                ws_sum.merge_cells(start_row=row_idx, start_column=1, end_row=row_idx, end_column=2)
                c_sec = ws_sum.cell(row=row_idx, column=1, value=sec_title)
                c_sec.font = sec_font
                c_sec.fill = sec_fill
                c_sec.alignment = left_wrap
                c_sec.border = sum_border
                ws_sum.cell(row=row_idx, column=2).border = sum_border
                ws_sum.cell(row=row_idx, column=2).fill = sec_fill
                ws_sum.row_dimensions[row_idx].height = 22
                row_idx += 1

                for r_i, (k, v, num_fmt) in enumerate(rows):
                    c_k = ws_sum.cell(row=row_idx, column=1, value=k)
                    c_v = ws_sum.cell(row=row_idx, column=2, value=v)
                    row_fill = alt_fill if (r_i % 2 == 1) else white_fill
                    c_k.font = key_font
                    c_v.font = val_font
                    c_k.fill = row_fill
                    c_v.fill = row_fill
                    c_k.alignment = left_wrap
                    c_v.alignment = left_wrap
                    c_k.border = sum_border
                    c_v.border = sum_border
                    if num_fmt and isinstance(v, (int, float)) and not isinstance(v, bool):
                        c_v.number_format = num_fmt
                    if k == "Final Verdict":
                        is_pass = "PASS" in str(v).upper()
                        c_v.font = Font(name="Calibri", size=10, bold=True, color="2B8A3E" if is_pass else "C92A2A")
                        c_v.fill = PatternFill(
                            start_color="D3F9D8" if is_pass else "FFE3E3",
                            end_color="D3F9D8" if is_pass else "FFE3E3",
                            fill_type="solid",
                        )
                    v_str = str(v) if v is not None else ""
                    est_lines = max(1, sum(max(1, math.ceil(len(part) / 66)) for part in v_str.split("\n")))
                    ws_sum.row_dimensions[row_idx].height = max(20, est_lines * 15 + 6)
                    row_idx += 1

            ws_sum.column_dimensions["A"].width = 36
            ws_sum.column_dimensions["B"].width = 72
            ws_sum.sheet_properties.pageSetUpPr.fitToPage = True
            ws_sum.page_setup.fitToWidth = 1
            ws_sum.page_setup.fitToHeight = 0

            # --- SHEET 2: RAW_DATA ---
            ws_raw = wb.create_sheet(title="Raw_Data")
            ws_raw.append(headers)
            for col_idx in range(1, len(headers) + 1):
                cell = ws_raw.cell(row=1, column=col_idx)
                cell.font = hdr_font
                cell.fill = hdr_fill
                cell.alignment = Alignment(horizontal="center", vertical="center")
                cell.border = cell_border

            for row in rows_buffer:
                ws_raw.append(row)

            # Number formatting
            max_row = ws_raw.max_row
            max_col = ws_raw.max_column
            for r in range(2, max_row + 1):
                ws_raw.cell(row=r, column=2).number_format = "0.0"
                ws_raw.cell(row=r, column=4).number_format = "0.00"
                ws_raw.cell(row=r, column=5).number_format = "0.00"
                ws_raw.cell(row=r, column=6).number_format = "0.0000"
                ws_raw.cell(row=r, column=7).number_format = "0.000"
                ws_raw.cell(row=r, column=8).number_format = "0.00"
                for ex_i, ch_cfg in enumerate(en_extras, start=9):
                    ws_raw.cell(row=r, column=ex_i).number_format = "0.00" if ch_cfg["mode"] == "TC" else "0.0000"

            ws_raw.freeze_panes = "A2"
            ws_raw.auto_filter.ref = f"A1:{get_column_letter(max_col)}{max_row}"

            for col_idx in range(1, max_col + 1):
                col_letter = get_column_letter(col_idx)
                max_len = len(str(headers[col_idx - 1]))
                for r in range(2, min(max_row + 1, 200)):
                    val = ws_raw.cell(row=r, column=col_idx).value
                    if val is not None:
                        max_len = max(max_len, len(str(val)))
                ws_raw.column_dimensions[col_letter].width = min(max(max_len + 4, 12), 28)

            # --- NATIVE CHARTS ON SUMMARY SHEET ---
            if max_row >= 3:
                cats = Reference(ws_raw, min_col=2, min_row=2, max_row=max_row)

                # Chart 1: Temperature Profile (Channel 1, Channel 2 + Extra TC channels)
                ch_temp = LineChart()
                ch_temp.title = "Temperature Profile (°C vs Elapsed Time)"
                ch_temp.style = 10
                ch_temp.y_axis.title = "Temperature (°C)"
                ch_temp.x_axis.title = "Elapsed Time (s)"
                ch_temp.width = 18
                ch_temp.height = 9.5

                temp_cols = [4, 5] + [
                    9 + i for i, c in enumerate(en_extras) if c.get("mode") == "TC"
                ]
                for col_i in temp_cols:
                    data_ref = Reference(ws_raw, min_col=col_i, min_row=1, max_row=max_row)
                    ch_temp.add_data(data_ref, titles_from_data=True)
                ch_temp.set_categories(cats)
                ws_sum.add_chart(ch_temp, "D3")

                # Chart 2: Cell Voltage (V) & Short Current (A)
                ch_vi = LineChart()
                ch_vi.title = "Cell Voltage (V) & Short Current (A) vs Elapsed Time"
                ch_vi.style = 12
                ch_vi.y_axis.title = "Voltage (V) / Current (A)"
                ch_vi.x_axis.title = "Elapsed Time (s)"
                ch_vi.width = 18
                ch_vi.height = 9.5

                for col_i in (6, 8):
                    data_ref = Reference(ws_raw, min_col=col_i, min_row=1, max_row=max_row)
                    ch_vi.add_data(data_ref, titles_from_data=True)
                ch_vi.set_categories(cats)
                ws_sum.add_chart(ch_vi, "D22")

            wb.save(xlsx_path)

            # Remove crash-recovery CSV only after .xlsx save succeeds
            if os.path.exists(recovery_csv_path):
                try:
                    os.remove(recovery_csv_path)
                except Exception as e:
                    logger.warning("Failed to remove recovery CSV '%s': %s", recovery_csv_path, e)

            return xlsx_path
        except Exception as e:
            logger.exception("Excel export failed for '%s'", xlsx_path)
            self._log(f"Excel export failed ({e}). Crash-recovery CSV preserved: {recovery_csv_path}")
            return recovery_csv_path

    def run_resistance_sequence(self, p):
        """Automated Dual-PSU 4-Wire Loop Resistance Verification (< 3.0 mOhm)."""
        with self._params_lock:
            self.params = dict(p)
            self.audit_notes = []

        admin_bypass = bool(p.get("admin_bypass", False))
        if admin_bypass:
            self._log("[ADMIN BYPASS] Running resistance verification with pre-check bypass enabled (safety shutdown remains active).")

        core_channels = [dict(c) for c in (p.get("core_channels") or config.DEFAULT_GP10_CORE_CHANNELS)]
        orig_core_channels = [dict(c) for c in core_channels]
        extra_channels = [dict(c) for c in (p.get("extra_channels") or [])]

        base_log_dir = p.get("log_dir") or config.DEFAULT_LOG_DIR
        res_dir = config.get_log_output_dir(base_log_dir, config.MODE_VERIFY_RES_REAL, is_scope=False)

        ts_file = datetime.now().strftime("%Y%m%d_%H%M%S")
        base_name = f"{p['sample_id']}_RESCHECK_{ts_file}"
        recovery_csv_path = os.path.join(res_dir, f"{base_name}_recovery.csv")
        xlsx_path = os.path.join(res_dir, f"{base_name}.xlsx")

        # Verify Resistance strictly targets real hardware only (never simulated hardware)
        self.hw = RealHardware(shunt_ratio=p["shunt_ratio"])

        dl_short = config.get_datalogger_short_name(p.get("datalogger_profile"))
        target_samples = int(config.VERIFY_RES_SAMPLES)
        headers = [
            "Timestamp", "Elapsed_s", "Sample_No",
            "Loop_Vdrop_mV", "Shunt_mV", "Injected_Current_A", "Calc_Resistance_mOhm",
            "Ambient_Temp_C",
        ]

        verdict = "ABORTED"
        instrument_idns = {}
        t0 = time.monotonic()
        start_time_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        rows_buffer = []
        has_recorded_data = False
        valid_r_list = []
        valid_i_list = []
        valid_v_list = []
        valid_amb_list = []
        ch3_range_modified = False

        try:
            # 1. CONNECT & INITIAL SAFETY CHECK (BOTH PSUs OFF)
            self._status("RES CHECK 1/4: CONNECTING DUAL PSUs & DATALOGGER...", "#fff3bf", "#d9480f")
            self._soak_timer(0.0, 0.0, "SKIPPED")
            conn_msg = self.hw.connect_resistance_mode(p)
            self._log(conn_msg)
            self._log(f"Resistance Check Excel Output Target: {xlsx_path}")
            self._safe_injection_off("RESISTANCE STARTUP CHECK")
            self._safe_mosfet_off("RESISTANCE STARTUP CHECK")

            # Temporarily set Channel 3 (cell_volt) to 200mV DCV for mV loop-drop resolution (skip Cell_Temp)
            if p.get("auto_config_gp10", False):
                self._status(f"RES CHECK 1/4: CONFIGURING {dl_short.upper()} (CH3 -> 200mV)...", "#fff3bf", "#d9480f")
                temp_core = [dict(c) for c in core_channels if c.get("role") != "cell_temp"]
                for ch_cfg in temp_core:
                    if ch_cfg.get("role") == "cell_volt":
                        ch_cfg["mode"] = "DCV"
                        ch_cfg["range"] = "200mV"
                        ch_cfg["span"] = config.get_default_gp10_span("DCV", "200mV")
                cfg_msg = self.hw.configure_gp10(temp_core, [])
                self.hw.set_gp10_channel_map(core_channels, extra_channels)
                ch3_range_modified = True
                self._log(f"{cfg_msg} [Temp Ch3 = 200mV for 4-wire loop drop; Cell_Temp skipped]")
            else:
                self.hw.set_gp10_channel_map(core_channels, extra_channels)

            if self.stop_event.is_set():
                raise InterruptedError("Resistance verification stopped before energizing loop.")

            # 2. ZERO-ARCING ENERGIZE SEQUENCE: MOSFET ON FIRST -> 0.4s -> INJECTION PSU ON -> 1.5s
            mosfet_v = float(self.get_param("mosfet_v", p.get("mosfet_v", config.MOSFET_DEFAULT_VOLT)))
            inj_v = float(self.get_param("inj_volt_limit", p.get("inj_volt_limit", config.DEFAULT_INJ_VOLT_LIMIT_V)))
            inj_a = float(self.get_param("inj_current_a", p.get("inj_current_a", config.DEFAULT_INJ_CURRENT_A)))

            self._status("RES CHECK 2/4: CLOSING MOSFET SSR (ZERO-ARCING)...", "#d0ebff", "#1864ab")
            self._log(f"MOSFET ON: Setting MOSFET PSU to {mosfet_v}V, {config.MOSFET_CURRENT_LIMIT}A (waiting 0.4s)...")
            self.hw.set_mosfet_psu(mosfet_v, config.MOSFET_CURRENT_LIMIT, turn_on=True)
            self.stop_event.wait(timeout=0.4)
            if self.stop_event.is_set():
                raise InterruptedError("Resistance verification stopped after MOSFET ON.")

            self._status(f"RES CHECK 3/4: INJECTING {inj_a:.1f}A (LIMIT {inj_v:.1f}V)...", "#e5dbff", "#5f3dc4")
            self.hw.set_injection_psu(inj_v, inj_a, turn_on=True)

            # 5-Second Circuit Warmup Delay (no samples recorded during warmup)
            warmup_s = float(p.get("verify_warmup_s", config.VERIFY_RES_WARMUP_S))
            eff_warmup_s = warmup_s
            self._log(f"PSUs ON — warming up circuit for {warmup_s:.1f}s...")
            warmup_t0 = time.monotonic()
            while not self.stop_event.is_set():
                rem_w = eff_warmup_s - (time.monotonic() - warmup_t0)
                if rem_w <= 0.0:
                    break
                self._status(
                    f"RES CHECK 3/4: WARMING UP CIRCUIT ({rem_w:.1f}s remaining)...",
                    "#e5dbff", "#5f3dc4",
                )
                self._soak_timer(rem_w, eff_warmup_s, "RES_WARMUP")
                self.stop_event.wait(timeout=min(0.2, rem_w))
            if self.stop_event.is_set():
                raise InterruptedError("Resistance verification stopped during warmup.")

            # 3. COLLECT CONSECUTIVE SAMPLES OVER CONFIGURED DURATION (DEFAULT 30.0s)
            duration_s = float(p.get("verify_duration_s", config.VERIFY_RES_DURATION_S))
            eff_duration_s = duration_s
            self._log(f"Warmup complete — measuring internal resistance for {duration_s:.1f}s...")
            with open(recovery_csv_path, mode="w", newline="", encoding="utf-8") as f_csv:
                writer = csv.writer(f_csv)
                writer.writerow(headers)
                f_csv.flush()

                sample_idx = 0
                low_curr_streak = 0
                comm_err_streak = 0
                was_paused = False
                measure_t0 = time.monotonic()

                while not self.stop_event.is_set() and (time.monotonic() - measure_t0) < eff_duration_s:
                    if self.pause_event is not None and self.pause_event.is_set():
                        if not was_paused:
                            self._safe_injection_off("RESISTANCE PAUSE")
                            self.stop_event.wait(timeout=0.2)
                            self._safe_mosfet_off("RESISTANCE PAUSE")
                            self._log("RESISTANCE CHECK PAUSED: Injection PSU OFF -> MOSFET PSU OFF safely.")
                            was_paused = True
                        self._status("RES CHECK PAUSED (BOTH PSUs OFF)", "#fff3bf", "#d9480f")
                        rem_m_p = max(0.0, eff_duration_s - (time.monotonic() - measure_t0))
                        self._soak_timer(rem_m_p, eff_duration_s, "RES_PAUSED")
                        t_p = time.monotonic()
                        self.stop_event.wait(timeout=0.25)
                        measure_t0 += (time.monotonic() - t_p)
                        continue
                    elif was_paused:
                        t_r = time.monotonic()
                        mosfet_v = float(self.get_param("mosfet_v", mosfet_v))
                        inj_v = float(self.get_param("inj_volt_limit", inj_v))
                        inj_a = float(self.get_param("inj_current_a", inj_a))
                        self.hw.set_mosfet_psu(mosfet_v, config.MOSFET_CURRENT_LIMIT, turn_on=True)
                        self.stop_event.wait(timeout=0.4)
                        if self.stop_event.is_set():
                            break
                        self.hw.set_injection_psu(inj_v, inj_a, turn_on=True)
                        self.stop_event.wait(timeout=1.5)
                        measure_t0 += (time.monotonic() - t_r)
                        self._log(f"RESISTANCE CHECK RESUMED: MOSFET ON ({mosfet_v}V) -> Inj PSU ON ({inj_a}A).")
                        low_curr_streak = 0
                        was_paused = False
                        continue

                    loop_start = time.monotonic()
                    self._soak_timer(max(0.0, eff_duration_s - (loop_start - measure_t0)), eff_duration_s, "RES_MEASURE")
                    try:
                        tc, ta, vc, smv, ia, extras = self.hw.read_gp10_data(fast_forward=False, elec_only=True)
                        comm_err_streak = 0
                    except Exception as read_exc:
                        comm_err_streak += 1
                        self._log(
                            f"WARNING: Datalogger read failure during Resistance Check "
                            f"({comm_err_streak}/{config.MAX_CONSECUTIVE_COMM_ERRORS}): {read_exc}"
                        )
                        if comm_err_streak >= config.MAX_CONSECUTIVE_COMM_ERRORS:
                            self._safe_injection_off("COMM-LOSS WATCHDOG")
                            self.stop_event.wait(timeout=0.2)
                            self._safe_mosfet_off("COMM-LOSS WATCHDOG")
                            verdict = f"ABORTED (CRITICAL: Datalogger Comm-Loss x{comm_err_streak})"
                            self._log(
                                f"CRITICAL SAFETY ABORT (COMM-LOSS WATCHDOG): Datalogger failed {comm_err_streak} "
                                f"consecutive reads ({read_exc}). Injection & MOSFET PSUs forced OFF immediately."
                            )
                            break
                        self.stop_event.wait(timeout=0.5)
                        continue
                    el = round(max(0.0, loop_start - measure_t0), 1)
                    amb_valid = (ta is not None and not math.isnan(ta) and abs(ta) <= 500.0)
                    amb_cell = round(ta, 1) if amb_valid else "N/A"
                    ta_plot = round(ta, 2) if amb_valid else 0.0

                    if ia < config.MIN_DETECTED_INJ_CURRENT_A:
                        low_curr_streak += 1
                        self._log(
                            f"WARNING: Low injected current (Shunt={smv:.3f} mV | I={ia:.2f} A < "
                            f"{config.MIN_DETECTED_INJ_CURRENT_A:.1f} A) [{low_curr_streak}/5]"
                        )
                        self._data(
                            el, tc, ta_plot, vc, ia, extras,
                            f"RES CHECK WARNING: Low Current {ia:.2f}A (Shunt={smv:.3f}mV) ({low_curr_streak}/5)",
                            "#ffe3e3", "#c92a2a",
                        )
                        if low_curr_streak >= 5:
                            verdict = (
                                f"FAIL (No Current Detected: Shunt={smv:.3f} mV, I={ia:.2f} A "
                                f"- Check Loop / Injection PSU)"
                            )
                            self._log(f"ABORTING RESISTANCE CHECK: {verdict}")
                            break
                    else:
                        low_curr_streak = 0
                        sample_idx += 1
                        vdrop_mv = round(abs(vc) * 1000.0, 4)
                        r_mohm = round(vdrop_mv / ia, 4)
                        row = (datetime.now().strftime("%H:%M:%S"), el, sample_idx, vdrop_mv, smv, ia, r_mohm, amb_cell)
                        writer.writerow(row)
                        f_csv.flush()
                        rows_buffer.append(row)
                        has_recorded_data = True
                        valid_r_list.append(r_mohm)
                        valid_i_list.append(ia)
                        valid_v_list.append(vdrop_mv)
                        if amb_valid:
                            valid_amb_list.append(ta)

                        elapsed_m = min(eff_duration_s, time.monotonic() - measure_t0)
                        self._log(
                            f"Sample {sample_idx:02d} ({elapsed_m:.1f}s/{eff_duration_s:.0f}s): "
                            f"Vdrop={vdrop_mv:.3f} mV | Shunt={smv:.3f} mV | I={ia:.2f} A | "
                            f"R={r_mohm:.3f} mOhm | Amb={amb_cell}°C"
                        )
                        self._data(
                            el, tc, ta_plot, vc, ia, extras,
                            f"RES CHECK 4/4: {elapsed_m:.0f}s/{eff_duration_s:.0f}s (Sample {sample_idx}) | "
                            f"R={r_mohm:.3f} mOhm (I={ia:.2f}A, V={vdrop_mv:.2f}mV)",
                            "#d3f9d8" if r_mohm < config.MAX_LOOP_RESISTANCE_MOHM else "#ffe3e3",
                            "#2b8a3e" if r_mohm < config.MAX_LOOP_RESISTANCE_MOHM else "#c92a2a",
                        )

                    if (time.monotonic() - measure_t0) < eff_duration_s:
                        sleep_s = max(0.3, 1.0 - (time.monotonic() - loop_start))
                        self.stop_event.wait(timeout=sleep_s)

            # 4. EVALUATE PASS / FAIL VERDICT
            if self.stop_event.is_set():
                verdict = "STOPPED MANUALLY (EMERGENCY STOP)"
            elif verdict == "ABORTED":
                if len(valid_r_list) > 0:
                    avg_r = sum(valid_r_list) / len(valid_r_list)
                    if avg_r < config.MAX_LOOP_RESISTANCE_MOHM:
                        verdict = f"PASS (< {config.MAX_LOOP_RESISTANCE_MOHM:.2f} mOhm | Avg = {avg_r:.3f} mOhm)"
                    else:
                        verdict = f"FAIL (>= {config.MAX_LOOP_RESISTANCE_MOHM:.2f} mOhm | Avg = {avg_r:.3f} mOhm)"
                else:
                    verdict = "FAIL (No Valid Samples Collected - Check Loop / Injection PSU)"

        except InterruptedError as e:
            verdict = "STOPPED MANUALLY (EMERGENCY STOP)"
            self._log(str(e))
        except Exception as e:
            logger.exception("Unhandled exception during resistance verification for '%s'", p.get("sample_id"))
            verdict = f"ERROR: {e}"
            self._log(f"ERROR: {e}")
        finally:
            self._soak_timer(0.0, 0.0, "RESET")
            # SAFE ZERO-ARCING SHUTDOWN: Injection PSU OFF FIRST -> 0.2s -> MOSFET PSU OFF SECOND
            if self.hw:
                self._safe_injection_off("RESISTANCE CHECK SHUTDOWN")
                time.sleep(0.2)
                self._safe_mosfet_off("RESISTANCE CHECK SHUTDOWN")
                if ch3_range_modified:
                    try:
                        restore_core = [dict(c) for c in orig_core_channels if c.get("role") != "cell_temp"]
                        restore_msg = self.hw.configure_gp10(restore_core, [])
                        self._log(f"Restored {dl_short} original channel ranges: {restore_msg}")
                    except Exception as exc:
                        logger.warning("Failed to restore datalogger original channel ranges: %s", exc)
                        self._log(f"WARNING: Could not restore {dl_short} original Ch3 range ({exc}).")
                self.hw.close()

            end_time_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            avg_r_mohm = round(sum(valid_r_list) / len(valid_r_list), 4) if valid_r_list else None
            min_r_mohm = round(min(valid_r_list), 4) if valid_r_list else None
            max_r_mohm = round(max(valid_r_list), 4) if valid_r_list else None
            avg_curr_a = round(sum(valid_i_list) / len(valid_i_list), 2) if valid_i_list else 0.0
            avg_vdrop_mv = round(sum(valid_v_list) / len(valid_v_list), 3) if valid_v_list else None
            avg_amb_temp_c = round(sum(valid_amb_list) / len(valid_amb_list), 1) if valid_amb_list else None

            res_meta = {
                "sample_id": p["sample_id"],
                "start_time": start_time_str,
                "end_time": end_time_str,
                "mode": p["mode"],
                "psu_profile": p.get("psu_profile") or config.DEFAULT_PSU_PROFILE,
                "psu_channel": int(p.get("psu_channel") or config.DEFAULT_PSU_CHANNEL),
                "mosfet_v": self.get_param("mosfet_v", p.get("mosfet_v", config.MOSFET_DEFAULT_VOLT)),
                "inj_psu_profile": p.get("inj_psu_profile") or config.DEFAULT_PSU_PROFILE,
                "inj_psu_channel": int(p.get("inj_psu_channel") or config.DEFAULT_PSU_CHANNEL),
                "inj_current_a": self.get_param("inj_current_a", p.get("inj_current_a", config.DEFAULT_INJ_CURRENT_A)),
                "inj_volt_limit": self.get_param("inj_volt_limit", p.get("inj_volt_limit", config.DEFAULT_INJ_VOLT_LIMIT_V)),
                "shunt_ratio": self.get_param("shunt_ratio", p["shunt_ratio"]),
                "valid_samples": len(valid_r_list),
                "target_samples": target_samples,
                "avg_vdrop_mv": avg_vdrop_mv,
                "avg_amb_temp_c": avg_amb_temp_c,
                "avg_curr_a": avg_curr_a,
                "avg_r_mohm": avg_r_mohm,
                "min_r_mohm": min_r_mohm,
                "max_r_mohm": max_r_mohm,
                "limit_mohm": config.MAX_LOOP_RESISTANCE_MOHM,
                "admin_bypass": "YES" if admin_bypass else "NO",
                "verdict": verdict,
            }
            if not has_recorded_data:
                self._cleanup_recovery_csv(recovery_csv_path)
                saved_path = "None (No data recorded)"
                self._log(
                    f"Resistance check shutdown complete (Injection PSU OFF, MOSFET OFF). "
                    f"Verdict: {verdict} | No data recorded — Excel export skipped."
                )
            else:
                saved_path = self._export_resistance_excel_report(
                    xlsx_path, recovery_csv_path, headers, rows_buffer, res_meta
                )
                self._log(
                    f"Resistance check shutdown complete (Injection PSU OFF, MOSFET OFF). "
                    f"Verdict: {verdict} | Report saved: {saved_path}"
                )
            self.msg_queue.put(("DONE", {
                "is_resistance_check": True,
                "verdict": verdict,
                "sample_id": p["sample_id"],
                "avg_r_mohm": avg_r_mohm,
                "min_r_mohm": min_r_mohm,
                "max_r_mohm": max_r_mohm,
                "avg_curr_a": avg_curr_a,
                "max_temp": None,
                "peak_curr": avg_curr_a,
                "final_volt": None,
                "file_path": saved_path,
            }))

    def _export_resistance_excel_report(self, xlsx_path, recovery_csv_path, headers, rows_buffer, meta):
        """Export dedicated Loop Resistance Verification report (Summary + LineChart + Raw_Data)."""
        if not OPENPYXL_AVAILABLE:
            self._log(
                f"WARNING: 'openpyxl' is not installed (pip install openpyxl). "
                f"Keeping crash-recovery CSV file: {recovery_csv_path}"
            )
            return recovery_csv_path

        try:
            wb = Workbook()

            # --- SHEET 1: SUMMARY ---
            ws_sum = wb.active
            ws_sum.title = "Summary"

            title_font = Font(name="Calibri", size=14, bold=True, color="FFFFFF")
            title_fill = PatternFill(start_color="1864AB", end_color="1864AB", fill_type="solid")
            hdr_font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
            hdr_fill = PatternFill(start_color="2B547E", end_color="2B547E", fill_type="solid")
            key_font = Font(name="Calibri", size=10, bold=True, color="212529")
            val_font = Font(name="Calibri", size=10, color="212529")
            thin_side = Side(style="thin", color="CCCCCC")
            cell_border = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)

            ws_sum.merge_cells("A1:B1")
            ws_sum["A1"] = "3mOhm Loop Resistance Verification Report"
            ws_sum["A1"].font = title_font
            ws_sum["A1"].fill = title_fill
            ws_sum["A1"].alignment = Alignment(horizontal="left", vertical="center")
            ws_sum.row_dimensions[1].height = 26

            ws_sum["A3"] = "Parameter"
            ws_sum["B3"] = "Value"
            for col_l in ("A", "B"):
                ws_sum[f"{col_l}3"].font = hdr_font
                ws_sum[f"{col_l}3"].fill = hdr_fill
                ws_sum[f"{col_l}3"].border = cell_border

            summary_rows = [
                ("Sample / Fixture ID", meta["sample_id"]),
                ("Start Time", meta["start_time"]),
                ("End Time", meta["end_time"]),
                ("Operation Mode", meta["mode"]),
                ("MOSFET PSU Model", f"{meta['psu_profile']} (Ch {meta['psu_channel']})"),
                ("MOSFET Control Voltage (V)", meta["mosfet_v"]),
                ("Injection PSU Model", f"{meta['inj_psu_profile']} (Ch {meta['inj_psu_channel']})"),
                ("Injection Setpoint (A / V Limit)", f"{meta['inj_current_a']} A / {meta['inj_volt_limit']} V"),
                ("Shunt Ratio (A/mV)", meta["shunt_ratio"]),
                ("Valid Samples Collected", f"{meta['valid_samples']}"),
                (
                    "Average Ambient Temp (°C)",
                    meta["avg_amb_temp_c"] if meta.get("avg_amb_temp_c") is not None else "N/A",
                ),
                ("Average Loop Vdrop (mV)", meta["avg_vdrop_mv"] if meta["avg_vdrop_mv"] is not None else "N/A"),
                ("Average Injected Current (A)", meta["avg_curr_a"]),
                ("Average Loop Resistance (mOhm)", meta["avg_r_mohm"] if meta["avg_r_mohm"] is not None else "N/A"),
                ("Min Loop Resistance (mOhm)", meta["min_r_mohm"] if meta["min_r_mohm"] is not None else "N/A"),
                ("Max Loop Resistance (mOhm)", meta["max_r_mohm"] if meta["max_r_mohm"] is not None else "N/A"),
                ("IEC 60079-11 Spec Limit (mOhm)", f"< {meta['limit_mohm']:.2f} mOhm"),
                ("Admin Pre-Check Bypass", meta.get("admin_bypass", "NO")),
                ("Final Verdict", meta["verdict"]),
            ]

            for idx, (k, v) in enumerate(summary_rows, start=4):
                c_k = ws_sum.cell(row=idx, column=1, value=k)
                c_v = ws_sum.cell(row=idx, column=2, value=v)
                c_k.font = key_font
                c_v.font = val_font
                c_k.border = cell_border
                c_v.border = cell_border
                if k == "Final Verdict":
                    is_pass = str(v).upper().startswith("PASS")
                    c_v.font = Font(name="Calibri", size=10, bold=True, color="2B8A3E" if is_pass else "C92A2A")
                    c_v.fill = PatternFill(
                        start_color="D3F9D8" if is_pass else "FFE3E3",
                        end_color="D3F9D8" if is_pass else "FFE3E3",
                        fill_type="solid",
                    )

            ws_sum.column_dimensions["A"].width = 36
            ws_sum.column_dimensions["B"].width = 40

            # --- SHEET 2: RAW_DATA ---
            ws_raw = wb.create_sheet(title="Raw_Data")
            ws_raw.append(headers)
            for col_idx in range(1, len(headers) + 1):
                cell = ws_raw.cell(row=1, column=col_idx)
                cell.font = hdr_font
                cell.fill = hdr_fill
                cell.alignment = Alignment(horizontal="center", vertical="center")
                cell.border = cell_border

            for row in rows_buffer:
                ws_raw.append(row)

            max_row = ws_raw.max_row
            max_col = ws_raw.max_column
            for r in range(2, max_row + 1):
                ws_raw.cell(row=r, column=2).number_format = "0.0"
                ws_raw.cell(row=r, column=3).number_format = "0"
                ws_raw.cell(row=r, column=4).number_format = "0.0000"
                ws_raw.cell(row=r, column=5).number_format = "0.000"
                ws_raw.cell(row=r, column=6).number_format = "0.00"
                ws_raw.cell(row=r, column=7).number_format = "0.0000"

            ws_raw.freeze_panes = "A2"
            ws_raw.auto_filter.ref = f"A1:{get_column_letter(max_col)}{max_row}"

            for col_idx in range(1, max_col + 1):
                col_letter = get_column_letter(col_idx)
                max_len = len(str(headers[col_idx - 1]))
                for r in range(2, min(max_row + 1, 200)):
                    val = ws_raw.cell(row=r, column=col_idx).value
                    if val is not None:
                        max_len = max(max_len, len(str(val)))
                ws_raw.column_dimensions[col_letter].width = min(max(max_len + 4, 12), 26)

            # --- NATIVE LINE CHART ON SUMMARY SHEET ---
            if max_row >= 3:
                cats = Reference(ws_raw, min_col=3, min_row=2, max_row=max_row)
                ch_res = LineChart()
                ch_res.title = "Calculated Loop Resistance (mOhm vs Sample No)"
                ch_res.style = 10
                ch_res.y_axis.title = "Resistance (mOhm)"
                ch_res.x_axis.title = "Sample No"
                ch_res.width = 18
                ch_res.height = 10.0

                data_ref = Reference(ws_raw, min_col=7, min_row=1, max_row=max_row)
                ch_res.add_data(data_ref, titles_from_data=True)
                ch_res.set_categories(cats)
                ws_sum.add_chart(ch_res, "D3")

            wb.save(xlsx_path)

            if os.path.exists(recovery_csv_path):
                try:
                    os.remove(recovery_csv_path)
                except Exception as e:
                    logger.warning("Failed to remove resistance recovery CSV '%s': %s", recovery_csv_path, e)

            return xlsx_path
        except Exception as e:
            logger.exception("Resistance Excel export failed for '%s'", xlsx_path)
            self._log(f"Resistance Excel export failed ({e}). Crash-recovery CSV preserved: {recovery_csv_path}")
            return recovery_csv_path
