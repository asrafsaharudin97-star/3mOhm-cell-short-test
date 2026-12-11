# =====================================================================
# FILE: resistance_engine.py
# Real-Hardware-Only Zero-Arcing Loop Resistance Verification (< 3mOhm)
# =====================================================================
import os
import csv
import math
import time
from datetime import datetime
from src import config
from src.drivers.hardware_real import RealHardware

logger = config.get_logger(__name__)


def run_resistance_sequence(engine, p, real_hw_cls=RealHardware):
    """Automated Dual-PSU 4-Wire Loop Resistance Verification (< 3.0 mOhm)."""
    with engine._params_lock:
        engine.params = dict(p)
        engine.audit_notes = []

    admin_bypass = bool(p.get("admin_bypass", False))
    if admin_bypass:
        engine._log("[ADMIN BYPASS] Running resistance verification with pre-check bypass enabled (safety shutdown remains active).")

    core_channels = [dict(c) for c in (p.get("core_channels") or config.DEFAULT_GP10_CORE_CHANNELS)]
    orig_core_channels = [dict(c) for c in core_channels]
    extra_channels = [dict(c) for c in (p.get("extra_channels") or [])]

    base_log_dir = p.get("log_dir") or config.DEFAULT_LOG_DIR
    res_dir = config.get_log_output_dir(base_log_dir, config.MODE_VERIFY_RES_REAL, is_scope=False)

    ts_file = datetime.now().strftime("%Y%m%d_%H%M%S")
    is_txt = str(p.get("report_format") or "xlsx").strip().lower() == "txt"
    base_name = f"{p['sample_id']}_RESCHECK_{ts_file}"
    recovery_csv_path = os.path.join(res_dir, f"{base_name}_recovery.{'txt' if is_txt else 'csv'}")
    xlsx_path = os.path.join(res_dir, f"{base_name}.{'txt' if is_txt else 'xlsx'}")

    # Verify Resistance strictly targets real hardware only (never simulated hardware)
    engine.hw = real_hw_cls(shunt_ratio=p["shunt_ratio"])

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
        engine._status("RES CHECK 1/4: CONNECTING DUAL PSUs & DATALOGGER...", "#fff3bf", "#d9480f")
        engine._soak_timer(0.0, 0.0, "SKIPPED")
        conn_msg = engine.hw.connect_resistance_mode(p)
        engine._log(conn_msg)
        engine._log(f"Resistance Check Output Target: {xlsx_path}")
        engine._safe_injection_off("RESISTANCE STARTUP CHECK")
        engine._safe_mosfet_off("RESISTANCE STARTUP CHECK")

        # Temporarily set Channel 3 (cell_volt) to 200mV DCV for mV loop-drop resolution (skip Cell_Temp)
        if p.get("auto_config_gp10", False):
            engine._status(f"RES CHECK 1/4: CONFIGURING {dl_short.upper()} (CH3 -> 200mV)...", "#fff3bf", "#d9480f")
            temp_core = [dict(c) for c in core_channels if c.get("role") != "cell_temp"]
            for ch_cfg in temp_core:
                if ch_cfg.get("role") == "cell_volt":
                    ch_cfg["mode"] = "DCV"
                    ch_cfg["range"] = "200mV"
                    ch_cfg["span"] = config.get_default_gp10_span("DCV", "200mV")
            cfg_msg = engine.hw.configure_gp10(temp_core, [])
            engine.hw.set_gp10_channel_map(core_channels, extra_channels)
            ch3_range_modified = True
            engine._log(f"{cfg_msg} [Temp Ch3 = 200mV for 4-wire loop drop; Cell_Temp skipped]")
        else:
            engine.hw.set_gp10_channel_map(core_channels, extra_channels)

        if engine.stop_event.is_set():
            raise InterruptedError("Resistance verification stopped before energizing loop.")

        # 2. ZERO-ARCING ENERGIZE SEQUENCE: MOSFET ON FIRST -> 0.4s -> INJECTION PSU ON -> 1.5s
        mosfet_v = float(engine.get_param("mosfet_v", p.get("mosfet_v", config.MOSFET_DEFAULT_VOLT)))
        inj_v = float(engine.get_param("inj_volt_limit", p.get("inj_volt_limit", config.DEFAULT_INJ_VOLT_LIMIT_V)))
        inj_a = float(engine.get_param("inj_current_a", p.get("inj_current_a", config.DEFAULT_INJ_CURRENT_A)))

        engine._status("RES CHECK 2/4: CLOSING MOSFET SSR (ZERO-ARCING)...", "#d0ebff", "#1864ab")
        engine._log(f"MOSFET ON: Setting MOSFET PSU to {mosfet_v}V, {config.MOSFET_CURRENT_LIMIT}A (waiting 0.4s)...")
        engine.hw.set_mosfet_psu(mosfet_v, config.MOSFET_CURRENT_LIMIT, turn_on=True)
        engine.stop_event.wait(timeout=0.4)
        if engine.stop_event.is_set():
            raise InterruptedError("Resistance verification stopped after MOSFET ON.")

        engine._status(f"RES CHECK 3/4: INJECTING {inj_a:.1f}A (LIMIT {inj_v:.1f}V)...", "#e5dbff", "#5f3dc4")
        engine.hw.set_injection_psu(inj_v, inj_a, turn_on=True)

        # 5-Second Circuit Warmup Delay (no samples recorded during warmup)
        warmup_s = float(p.get("verify_warmup_s", config.VERIFY_RES_WARMUP_S))
        eff_warmup_s = warmup_s
        engine._log(f"PSUs ON — warming up circuit for {warmup_s:.1f}s...")
        warmup_t0 = time.monotonic()
        while not engine.stop_event.is_set():
            rem_w = eff_warmup_s - (time.monotonic() - warmup_t0)
            if rem_w <= 0.0:
                break
            engine._status(
                f"RES CHECK 3/4: WARMING UP CIRCUIT ({rem_w:.1f}s remaining)...",
                "#e5dbff", "#5f3dc4",
            )
            engine._soak_timer(rem_w, eff_warmup_s, "RES_WARMUP")
            engine.stop_event.wait(timeout=min(0.2, rem_w))
        if engine.stop_event.is_set():
            raise InterruptedError("Resistance verification stopped during warmup.")

        # 3. COLLECT CONSECUTIVE SAMPLES OVER CONFIGURED DURATION (DEFAULT 30.0s)
        duration_s = float(p.get("verify_duration_s", config.VERIFY_RES_DURATION_S))
        eff_duration_s = duration_s
        engine._log(f"Warmup complete — measuring internal resistance for {duration_s:.1f}s...")
        with open(recovery_csv_path, mode="w", newline="", encoding="utf-8") as f_csv:
            writer = csv.writer(f_csv, delimiter="\t", lineterminator="\r\n") if is_txt else csv.writer(f_csv)
            writer.writerow(headers)
            f_csv.flush()

            sample_idx = 0
            low_curr_streak = 0
            comm_err_streak = 0
            was_paused = False
            measure_t0 = time.monotonic()

            while not engine.stop_event.is_set() and (time.monotonic() - measure_t0) < eff_duration_s:
                if engine.pause_event is not None and engine.pause_event.is_set():
                    if not was_paused:
                        engine._safe_injection_off("RESISTANCE PAUSE")
                        engine.stop_event.wait(timeout=0.2)
                        engine._safe_mosfet_off("RESISTANCE PAUSE")
                        engine._log("RESISTANCE CHECK PAUSED: Injection PSU OFF -> MOSFET PSU OFF safely.")
                        was_paused = True
                    engine._status("RES CHECK PAUSED (BOTH PSUs OFF)", "#fff3bf", "#d9480f")
                    rem_m_p = max(0.0, eff_duration_s - (time.monotonic() - measure_t0))
                    engine._soak_timer(rem_m_p, eff_duration_s, "RES_PAUSED")
                    t_p = time.monotonic()
                    engine.stop_event.wait(timeout=0.25)
                    measure_t0 += (time.monotonic() - t_p)
                    continue
                elif was_paused:
                    t_r = time.monotonic()
                    mosfet_v = float(engine.get_param("mosfet_v", mosfet_v))
                    inj_v = float(engine.get_param("inj_volt_limit", inj_v))
                    inj_a = float(engine.get_param("inj_current_a", inj_a))
                    engine.hw.set_mosfet_psu(mosfet_v, config.MOSFET_CURRENT_LIMIT, turn_on=True)
                    engine.stop_event.wait(timeout=0.4)
                    if engine.stop_event.is_set():
                        break
                    engine.hw.set_injection_psu(inj_v, inj_a, turn_on=True)
                    engine.stop_event.wait(timeout=1.5)
                    measure_t0 += (time.monotonic() - t_r)
                    engine._log(f"RESISTANCE CHECK RESUMED: MOSFET ON ({mosfet_v}V) -> Inj PSU ON ({inj_a}A).")
                    low_curr_streak = 0
                    was_paused = False
                    continue

                loop_start = time.monotonic()
                engine._soak_timer(max(0.0, eff_duration_s - (loop_start - measure_t0)), eff_duration_s, "RES_MEASURE")
                try:
                    tc, ta, vc, smv, ia, extras = engine.hw.read_gp10_data(fast_forward=False, elec_only=True)
                    comm_err_streak = 0
                except Exception as read_exc:
                    comm_err_streak += 1
                    engine._log(
                        f"WARNING: Datalogger read failure during Resistance Check "
                        f"({comm_err_streak}/{config.MAX_CONSECUTIVE_COMM_ERRORS}): {read_exc}"
                    )
                    if comm_err_streak >= config.MAX_CONSECUTIVE_COMM_ERRORS:
                        engine._safe_injection_off("COMM-LOSS WATCHDOG")
                        engine.stop_event.wait(timeout=0.2)
                        engine._safe_mosfet_off("COMM-LOSS WATCHDOG")
                        verdict = f"ABORTED (CRITICAL: Datalogger Comm-Loss x{comm_err_streak})"
                        engine._log(
                            f"CRITICAL SAFETY ABORT (COMM-LOSS WATCHDOG): Datalogger failed {comm_err_streak} "
                            f"consecutive reads ({read_exc}). Injection & MOSFET PSUs forced OFF immediately."
                        )
                        break
                    engine.stop_event.wait(timeout=0.5)
                    continue
                el = round(max(0.0, loop_start - measure_t0), 1)
                amb_valid = (ta is not None and not math.isnan(ta) and abs(ta) <= 500.0)
                amb_cell = round(ta, 1) if amb_valid else "N/A"
                ta_plot = round(ta, 2) if amb_valid else 0.0

                if ia < config.MIN_DETECTED_INJ_CURRENT_A:
                    low_curr_streak += 1
                    engine._log(
                        f"WARNING: Low injected current (Shunt={smv:.3f} mV | I={ia:.2f} A < "
                        f"{config.MIN_DETECTED_INJ_CURRENT_A:.1f} A) [{low_curr_streak}/5]"
                    )
                    engine._data(
                        el, tc, ta_plot, vc, ia, extras,
                        f"RES CHECK WARNING: Low Current {ia:.2f}A (Shunt={smv:.3f}mV) ({low_curr_streak}/5)",
                        "#ffe3e3", "#c92a2a",
                    )
                    if low_curr_streak >= 5:
                        verdict = (
                            f"FAIL (No Current Detected: Shunt={smv:.3f} mV, I={ia:.2f} A "
                            f"- Check Loop / Injection PSU)"
                        )
                        engine._log(f"ABORTING RESISTANCE CHECK: {verdict}")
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
                    engine._log(
                        f"Sample {sample_idx:02d} ({elapsed_m:.1f}s/{eff_duration_s:.0f}s): "
                        f"Vdrop={vdrop_mv:.3f} mV | Shunt={smv:.3f} mV | I={ia:.2f} A | "
                        f"R={r_mohm:.3f} mOhm | Amb={amb_cell}°C"
                    )
                    engine._data(
                        el, tc, ta_plot, vc, ia, extras,
                        f"RES CHECK 4/4: {elapsed_m:.0f}s/{eff_duration_s:.0f}s (Sample {sample_idx}) | "
                        f"R={r_mohm:.3f} mOhm (I={ia:.2f}A, V={vdrop_mv:.2f}mV)",
                        "#d3f9d8" if r_mohm < config.MAX_LOOP_RESISTANCE_MOHM else "#ffe3e3",
                        "#2b8a3e" if r_mohm < config.MAX_LOOP_RESISTANCE_MOHM else "#c92a2a",
                    )

                if (time.monotonic() - measure_t0) < eff_duration_s:
                    sleep_s = max(0.3, 1.0 - (time.monotonic() - loop_start))
                    engine.stop_event.wait(timeout=sleep_s)

        # 4. EVALUATE PASS / FAIL VERDICT
        if engine.stop_event.is_set():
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
        engine._log(str(e))
    except Exception as e:
        logger.exception("Unhandled exception during resistance verification for '%s'", p.get("sample_id"))
        verdict = f"ERROR: {e}"
        engine._log(f"ERROR: {e}")
    finally:
        engine._soak_timer(0.0, 0.0, "RESET")
        # SAFE ZERO-ARCING SHUTDOWN: Injection PSU OFF FIRST -> 0.2s -> MOSFET PSU OFF SECOND
        if engine.hw:
            engine._safe_injection_off("RESISTANCE CHECK SHUTDOWN")
            time.sleep(0.2)
            engine._safe_mosfet_off("RESISTANCE CHECK SHUTDOWN")
            if ch3_range_modified:
                try:
                    restore_core = [dict(c) for c in orig_core_channels if c.get("role") != "cell_temp"]
                    restore_msg = engine.hw.configure_gp10(restore_core, [])
                    engine._log(f"Restored {dl_short} original channel ranges: {restore_msg}")
                except Exception as exc:
                    logger.warning("Failed to restore datalogger original channel ranges: %s", exc)
                    engine._log(f"WARNING: Could not restore {dl_short} original Ch3 range ({exc}).")
            engine.hw.close()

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
            "mosfet_v": engine.get_param("mosfet_v", p.get("mosfet_v", config.MOSFET_DEFAULT_VOLT)),
            "inj_psu_profile": p.get("inj_psu_profile") or config.DEFAULT_PSU_PROFILE,
            "inj_psu_channel": int(p.get("inj_psu_channel") or config.DEFAULT_PSU_CHANNEL),
            "inj_current_a": engine.get_param("inj_current_a", p.get("inj_current_a", config.DEFAULT_INJ_CURRENT_A)),
            "inj_volt_limit": engine.get_param("inj_volt_limit", p.get("inj_volt_limit", config.DEFAULT_INJ_VOLT_LIMIT_V)),
            "shunt_ratio": engine.get_param("shunt_ratio", p["shunt_ratio"]),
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
            engine._cleanup_recovery_csv(recovery_csv_path)
            saved_path = "None (No data recorded)"
            engine._log(
                f"Resistance check shutdown complete (Injection PSU OFF, MOSFET OFF). "
                f"Verdict: {verdict} | No data recorded — Excel export skipped."
            )
        else:
            saved_path = engine._export_resistance_excel_report(
                xlsx_path, recovery_csv_path, headers, rows_buffer, res_meta
            )
            engine._log(
                f"Resistance check shutdown complete (Injection PSU OFF, MOSFET OFF). "
                f"Verdict: {verdict} | Report saved: {saved_path}"
            )
        engine.msg_queue.put(("DONE", {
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

