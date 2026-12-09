# =====================================================================
# FILE: drivers/oscilloscope.py
# Modular Oscilloscope Adapters:
#   - Keysight InfiniiVision (MSO6104A / DSOX2024A)
#   - Keysight Infiniium (MSO9104A)
#   - Rohde & Schwarz (RTO1024)
#   - Teledyne LeCroy (WP950)
# =====================================================================
import csv
import os
import re
import time
import config

logger = config.get_logger(__name__)


def _resolve_scope_params(scope_cfg, initial_ocv, shunt_ratio):
    """Resolve the user scope config into concrete per-Channel SCPI parameters (Active Channels only)."""
    cfg = config.normalize_scope_config(scope_cfg)
    ocv = max(0.5, float(initial_ocv if initial_ocv is not None else 4.2))

    channels = []
    for c in cfg["channels"]:
        scale = float(c["scale_v"])
        channels.append({
            "ch": int(c["ch"]),
            "active": bool(c["active"]),
            "probe": int(c["probe"]),
            "scale": scale,
            "offset": round(scale * config.SCOPE_CHANNEL_OFFSET_DIV.get(int(c["ch"]), 0.0), 6),
        })
    by_ch = {c["ch"]: c for c in channels}
    active = [c["ch"] for c in channels if c["active"]]

    trig_src = int(cfg.get("trigger_source", 1))
    if trig_src not in active and active:
        trig_src = active[0]
    trig_level = round(ocv * 0.75, 2) if cfg.get("trigger_auto", False) else float(cfg["trigger_level_v"])
    slope_label = cfg.get("trigger_slope", "Falling")

    ch1, ch2 = by_ch[1], by_ch[2]
    return {
        "channels": channels,
        "active_channels": active,
        "ch1_probe": ch1["probe"], "ch2_probe": ch2["probe"],
        "ch1_scale": ch1["scale"], "ch1_offset": ch1["offset"],
        "ch2_scale": ch2["scale"], "ch2_offset": ch2["offset"],
        "timebase_s": float(cfg["timebase_s"]),
        "trig_level": trig_level,
        "trig_source": trig_src,
        "trig_slope": config.SCOPE_TRIGGER_SLOPES.get(slope_label, "NEGative"),
        "trig_slope_label": slope_label,
        "mode_tag": f"Custom ({', '.join(f'CH{n}' for n in active) or 'No Active Channel'})",
    }


def scope_csv_column_name(ch):
    """CSV column name per Channel (CH1 = cell voltage, CH2 = shunt voltage, others generic)."""
    return {1: "CH1_Volt_V", 2: "CH2_Shunt_V"}.get(int(ch), f"CH{int(ch)}_V")


def write_scope_csv(save_csv_path, t_arr, ch_data, shunt_ratio):
    """
    Write 'Time_s,Elapsed_s,<Active Channel columns>[,Current_A]' CSV.
    Current_A is derived from CH2 (shunt) using the active shunt ratio (A/mV) when CH2 is Active.
    """
    chans = sorted(ch_data.keys())
    n_pts = min([len(t_arr)] + [len(ch_data[c]) for c in chans])
    if n_pts <= 0:
        raise RuntimeError("No waveform points captured from oscilloscope.")
    shunt = ch_data.get(2)
    curr_arr = [shunt[i] * 1000.0 * float(shunt_ratio) for i in range(n_pts)] if shunt else None
    t0_s = t_arr[0]
    header = ["Time_s", "Elapsed_s"] + [scope_csv_column_name(c) for c in chans]
    if curr_arr is not None:
        header.append("Current_A")
    with open(save_csv_path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(header)
        for i in range(n_pts):
            row = [f"{t_arr[i]:.9g}", f"{t_arr[i] - t0_s:.9g}"]
            row += [f"{ch_data[c][i]:.6g}" for c in chans]
            if curr_arr is not None:
                row.append(f"{curr_arr[i]:.6g}")
            w.writerow(row)
    if not (os.path.exists(save_csv_path) and os.path.getsize(save_csv_path) > 0):
        raise RuntimeError("Waveform CSV file was empty after write.")
    v_arr = ch_data.get(1)
    return {
        "triggered": True,
        "peak_current_a": round(max(curr_arr), 2) if curr_arr else None,
        "min_voltage_v": round(min(v_arr[:n_pts]), 4) if v_arr else None,
        "points": n_pts,
        "clipped": False,
        "columns": header,
    }


def safe_visa_clear(inst):
    """Clear VISA device I/O buffers (viClear) safely without raising."""
    if inst is None:
        return
    try:
        clear_fn = getattr(inst, "clear", None)
        if callable(clear_fn):
            clear_fn()
    except Exception as exc:
        logger.debug("VISA inst.clear() suppressed exception: %s", exc)


def _is_visa_timeout(exc):
    msg = str(exc).upper()
    return "VI_ERROR_TMO" in msg or "TIMEOUT" in msg


def _is_scpi_err(err_str):
    if not err_str:
        return False
    s = err_str.strip()
    return not (s.startswith("+0") or s.startswith("0,") or "NO ERROR" in s.upper())


def drain_scpi_errors(inst):
    """Send *CLS and drain any stale :SYSTem:ERRor? entries until +0,'No error'."""
    old_to = getattr(inst, "timeout", None)
    try:
        if old_to is not None:
            inst.timeout = 2000
        try:
            inst.write("*CLS")
        except Exception:
            pass
        drained = []
        for _ in range(16):
            try:
                err = inst.query(":SYSTem:ERRor?").strip()
            except Exception as exc:
                if _is_visa_timeout(exc):
                    safe_visa_clear(inst)
                break
            if not _is_scpi_err(err):
                break
            drained.append(err)
        return drained
    finally:
        if old_to is not None:
            try:
                inst.timeout = old_to
            except Exception:
                pass


def _query_scope_error(inst):
    """Query :SYSTem:ERRor? with a short 2000ms timeout so diagnostics never freeze."""
    old_to = getattr(inst, "timeout", None)
    try:
        if old_to is not None:
            inst.timeout = 2000
        return inst.query(":SYSTem:ERRor?").strip()
    except Exception as err_exc:
        if _is_visa_timeout(err_exc):
            safe_visa_clear(inst)
        return f"<unable to query :SYSTem:ERRor?: {err_exc}>"
    finally:
        if old_to is not None:
            try:
                inst.timeout = old_to
            except Exception:
                pass


def _write_checked(inst, cmd, hint=""):
    inst.write(cmd)
    try:
        err = inst.query(":SYSTem:ERRor?").strip()
    except Exception:
        return
    if _is_scpi_err(err):
        suffix = f" ({hint})" if hint else ""
        raise RuntimeError(f"Rejected '{cmd}' -> {err}{suffix}")


def _set_probe_safe(inst, ch_num, requested_ratio):
    """Query hardware probe ratio first; skip or gracefully handle -222 AutoProbe lock."""
    req = float(requested_ratio)
    hw_ratio = None
    try:
        hw_ratio = float(inst.query(f":CHANnel{ch_num}:PROBe?").strip())
    except Exception:
        hw_ratio = None

    if hw_ratio is not None and abs(hw_ratio - req) <= 0.01:
        return hw_ratio

    cmd = f":CHANnel{ch_num}:PROBe {requested_ratio}"
    inst.write(cmd)
    try:
        err = inst.query(":SYSTem:ERRor?").strip()
    except Exception:
        return hw_ratio if hw_ratio is not None else req

    if _is_scpi_err(err):
        if "-222" in err:
            drain_scpi_errors(inst)
            try:
                actual_ratio = float(inst.query(f":CHANnel{ch_num}:PROBe?").strip())
            except Exception:
                actual_ratio = hw_ratio if hw_ratio is not None else 10.0
            logger.warning(
                "CH%d AutoProbe locked by hardware at %g:1 — using hardware probe ratio.",
                ch_num, actual_ratio,
            )
            return actual_ratio
        raise RuntimeError(f"Rejected '{cmd}' -> {err}")
    return req


class KeysightInfiniiVisionScope:
    """Primary adapter: Keysight InfiniiVision (MSO6104A / DSOX2024A)."""
    PROFILE_NAME = "Keysight InfiniiVision (MSO6104A / DSOX2024A)"

    def configure_scope(self, inst, p):
        """Apply timebase, Active-Channel vertical settings and trigger (inactive Channels -> DISPlay OFF)."""
        drain_scpi_errors(inst)

        windows = {}
        for c in p["channels"]:
            n = c["ch"]
            if not c["active"]:
                _write_checked(inst, f":CHANnel{n}:DISPlay OFF")
                continue
            _write_checked(inst, f":CHANnel{n}:DISPlay ON")
            _write_checked(inst, f":CHANnel{n}:COUPling DC")
            actual_p = _set_probe_safe(inst, n, c["probe"])
            lo, hi = config.get_scope_probe_limits(actual_p)
            scale = max(lo, min(hi, float(c["scale"])))
            offset = round(scale * config.SCOPE_CHANNEL_OFFSET_DIV.get(n, 0.0), 6)
            hint = "Check 10:1 probe min 0.02 V/div" if actual_p >= 10 else "Check 1:1 probe min 0.002 V/div"
            _write_checked(inst, f":CHANnel{n}:SCALe {scale}", hint)
            _write_checked(inst, f":CHANnel{n}:OFFSet {offset}")
            windows[n] = (offset - 3.8 * scale, offset + 3.8 * scale)

        _write_checked(inst, f":TIMebase:SCALe {p['timebase_s']}", "Allowed 5e-9 to 50.0 s/div")
        trig_src = p.get("trig_source", 1)
        lo_w, hi_w = windows.get(trig_src, (float("-inf"), float("inf")))
        trig_level = max(lo_w, min(hi_w, float(p["trig_level"])))
        _write_checked(inst, ":TRIGger:MODE EDGE")
        _write_checked(inst, f":TRIGger:EDGE:SOURce CHANnel{trig_src}")
        _write_checked(inst, f":TRIGger:EDGE:SLOPe {p.get('trig_slope', 'NEGative')}")
        _write_checked(inst, f":TRIGger:EDGE:LEVel {trig_level}", "Must lie within trigger Channel visible window")

    def arm_scope(self, inst):
        safe_visa_clear(inst)
        inst.write("*CLS")
        inst.write(":CDIS")
        inst.write(":SINGle")
        err = _query_scope_error(inst)
        if _is_scpi_err(err):
            logger.debug("MSO6104A arm_scope :SYSTem:ERRor? -> %s", err)

    def read_scope_peak(self, inst, shunt_ratio):
        try:
            v_min = float(inst.query(":MEASure:VMIN? CHAN1"))
            v_max_ch2 = float(inst.query(":MEASure:VMAX? CHAN2"))
        except Exception as exc:
            if _is_visa_timeout(exc):
                safe_visa_clear(inst)
            raise
        if abs(v_min) > 1e30 or abs(v_max_ch2) > 1e30:
            return "OVERFLOW", "OVERFLOW"
        return round(v_min, 4), round(v_max_ch2 * 1000.0 * shunt_ratio, 2)

    def verify_trigger_captured(self, inst):
        old_to = getattr(inst, "timeout", None)
        try:
            if old_to is not None:
                inst.timeout = 3000
            safe_visa_clear(inst)
            inst.write("*CLS")
            oper_cond = None
            for _ in range(3):
                oper_cond = int(float(inst.query(":OPER:COND?").strip()))
                if (oper_cond & 8) == 0:
                    return (
                        True,
                        f"Oscilloscope trigger verified (:OPER:COND?={oper_cond}, RUN bit 3=0).",
                    )
                time.sleep(0.1)
            return (
                False,
                f"Oscilloscope did NOT trigger (:OPER:COND?={oper_cond}, RUN bit 3=1).",
            )
        except Exception as exc:
            if _is_visa_timeout(exc):
                safe_visa_clear(inst)
            raise
        finally:
            if old_to is not None:
                try:
                    inst.timeout = old_to
                except Exception:
                    pass

    def force_stop(self, inst):
        old_to = getattr(inst, "timeout", None)
        try:
            if old_to is not None:
                inst.timeout = 3000
            inst.write(":STOP")
            inst.query("*OPC?")
        except Exception as exc:
            if _is_visa_timeout(exc):
                safe_visa_clear(inst)
            raise
        finally:
            if old_to is not None:
                try:
                    inst.timeout = old_to
                except Exception:
                    pass

    def capture_screenshot(self, inst, save_path):
        old_to = getattr(inst, "timeout", 5000)
        try:
            os.makedirs(os.path.dirname(os.path.abspath(save_path)), exist_ok=True)
            inst.timeout = max(int(old_to or 5000), 30000)
            safe_visa_clear(inst)
            inst.write("*CLS")
            raw = inst.query_binary_values(
                ":DISPlay:DATA? PNG, SCReen, COLor",
                datatype="B",
                container=bytes,
                chunk_size=1024 * 1024,
            )
            if b"IEND" not in raw:
                # Retry once with a clean GPIB buffer if transfer was truncated
                safe_visa_clear(inst)
                raw = inst.query_binary_values(
                    ":DISPlay:DATA? PNG, SCReen, COLor",
                    datatype="B",
                    container=bytes,
                    chunk_size=1024 * 1024,
                )
            with open(save_path, "wb") as f:
                f.write(raw)
            size_bytes = os.path.getsize(save_path) if os.path.exists(save_path) else 0
            if size_bytes <= 1000:
                scpi_err = _query_scope_error(inst)
                raise RuntimeError(
                    f"Saved PNG file too small ({size_bytes} bytes <= 1000) | :SYSTem:ERRor? -> {scpi_err}"
                )
            err = _query_scope_error(inst)
            if _is_scpi_err(err):
                logger.debug("MSO6104A capture_screenshot :SYSTem:ERRor? -> %s", err)
            return True
        except Exception as exc:
            if _is_visa_timeout(exc):
                safe_visa_clear(inst)
                logger.error("MSO6104A PNG capture timed out (%s): %s", save_path, exc)
                raise RuntimeError(f"PNG capture failed (VI_ERROR_TMO): {exc}") from exc
            scpi_err = _query_scope_error(inst)
            logger.error("MSO6104A PNG capture failed (%s): %s | SYST:ERR=%s", save_path, exc, scpi_err)
            if ":SYSTem:ERRor?" in str(exc):
                raise
            raise RuntimeError(f"PNG capture failed: {exc} | :SYSTem:ERRor? -> {scpi_err}") from exc
        finally:
            inst.timeout = old_to

    def capture_waveform(self, inst, channels, save_csv_path, shunt_ratio):
        old_to = getattr(inst, "timeout", 5000)
        try:
            os.makedirs(os.path.dirname(os.path.abspath(save_csv_path)), exist_ok=True)
            inst.timeout = max(int(old_to or 5000), 30000)
            # Scope is already STOPped post-test: use RAW (fallback to MAX) for high-resolution memory capture
            inst.write(":WAVeform:POINts:MODE RAW")
            raw_err = _query_scope_error(inst)
            if _is_scpi_err(raw_err):
                logger.debug("MSO6104A :WAVeform:POINts:MODE RAW -> %s; falling back to MAX", raw_err)
                inst.write(":WAVeform:POINts:MODE MAX")
                max_err = _query_scope_error(inst)
                if _is_scpi_err(max_err):
                    logger.debug("MSO6104A :WAVeform:POINts:MODE MAX -> %s", max_err)
            inst.write(":WAVeform:POINts 20000")
            inst.write(":WAVeform:FORMat BYTE")
            inst.write(":WAVeform:UNSigned ON")

            ch_data = {}
            xinc = xorg = xref = 0.0
            clipped = False
            for ch in channels:
                inst.write(f":WAVeform:SOURce CHANnel{ch}")
                pre = [float(x) for x in inst.query(":WAVeform:PREamble?").strip().split(",")]
                fmt = int(pre[0])
                xinc, xorg, xref = pre[4], pre[5], pre[6]
                yinc, yorg, yref = pre[7], pre[8], pre[9]
                raw = inst.query_binary_values(":WAVeform:DATA?", datatype="B")
                if not raw:
                    raise RuntimeError(f"Empty waveform returned for CHANnel{ch}")
                rail_hi = 65535 if fmt == 1 else 255
                if min(raw) <= 0 or max(raw) >= rail_hi:
                    clipped = True
                ch_data[ch] = [(b - yref) * yinc + yorg for b in raw]

            n_pts = min((len(v) for v in ch_data.values()), default=0)
            if n_pts <= 0:
                raise RuntimeError("No waveform points captured from oscilloscope.")
            t_arr = [(idx - xref) * xinc + xorg for idx in range(n_pts)]
            result = write_scope_csv(save_csv_path, t_arr, ch_data, shunt_ratio)

            err = _query_scope_error(inst)
            if _is_scpi_err(err):
                logger.debug("MSO6104A capture_waveform :SYSTem:ERRor? -> %s", err)
            result["clipped"] = clipped
            return result
        except Exception as exc:
            if _is_visa_timeout(exc):
                safe_visa_clear(inst)
                logger.error("MSO6104A waveform CSV capture timed out (%s): %s", save_csv_path, exc)
                raise RuntimeError(f"Waveform CSV capture failed (VI_ERROR_TMO): {exc}") from exc
            scpi_err = _query_scope_error(inst)
            logger.error("MSO6104A waveform CSV capture failed (%s): %s | SYST:ERR=%s", save_csv_path, exc, scpi_err)
            if ":SYSTem:ERRor?" in str(exc):
                raise
            raise RuntimeError(f"Waveform CSV capture failed: {exc} | :SYSTem:ERRor? -> {scpi_err}") from exc
        finally:
            inst.timeout = old_to


class KeysightInfiniiumScope:
    """Adapter: Keysight Infiniium (MSO9104A)."""
    PROFILE_NAME = "Keysight Infiniium (MSO9104A)"

    def configure_scope(self, inst, p):
        inst.write(":CHANnel1:DISPlay ON")
        inst.write(":CHANnel1:INPut DC")
        inst.write(f":CHANnel1:PROBe {p['ch1_probe']},RATio")
        inst.write(f":CHANnel1:SCALe {p['ch1_scale']}")
        inst.write(f":CHANnel1:OFFSet {p['ch1_offset']}")

        inst.write(":CHANnel2:DISPlay ON")
        inst.write(":CHANnel2:INPut DC")
        inst.write(f":CHANnel2:PROBe {p['ch2_probe']},RATio")
        inst.write(f":CHANnel2:SCALe {p['ch2_scale']}")
        inst.write(f":CHANnel2:OFFSet {p['ch2_offset']}")

        inst.write(f":TIMebase:SCALe {p['timebase_s']}")
        inst.write(":TRIGger:MODE EDGE")
        inst.write(":TRIGger:EDGE:SOURce CHAN1")
        inst.write(":TRIGger:EDGE:SLOPe NEGative")
        inst.write(f":TRIGger:LEVel CHAN1,{p['trig_level']}")

    def arm_scope(self, inst):
        inst.write("*CLS")
        inst.write(":CDIS")
        inst.write(":SINGle")
        err = _query_scope_error(inst)
        if _is_scpi_err(err):
            logger.debug("MSO6104A arm_scope :SYSTem:ERRor? -> %s", err)

    def read_scope_peak(self, inst, shunt_ratio):
        v_min = float(inst.query(":MEASure:VMIN? CHAN1"))
        v_max_ch2 = float(inst.query(":MEASure:VMAX? CHAN2"))
        if abs(v_min) > 1e30 or abs(v_max_ch2) > 1e30:
            return "OVERFLOW", "OVERFLOW"
        return round(v_min, 4), round(v_max_ch2 * 1000.0 * shunt_ratio, 2)

    verify_trigger_captured = KeysightInfiniiVisionScope.verify_trigger_captured
    force_stop = KeysightInfiniiVisionScope.force_stop
    capture_screenshot = KeysightInfiniiVisionScope.capture_screenshot
    capture_waveform = KeysightInfiniiVisionScope.capture_waveform


class RohdeSchwarzRTOScope:
    """Adapter: Rohde & Schwarz (RTO1024)."""
    PROFILE_NAME = "Rohde & Schwarz (RTO1024)"

    def configure_scope(self, inst, p):
        inst.write("CHAN1:STAT ON")
        inst.write(f"CHAN1:SCAL {p['ch1_scale']}")
        inst.write(f"CHAN1:OFFS {p['ch1_offset']}")
        inst.write("CHAN2:STAT ON")
        inst.write(f"CHAN2:SCAL {p['ch2_scale']}")
        inst.write(f"CHAN2:OFFS {p['ch2_offset']}")
        inst.write(f"TIM:SCAL {p['timebase_s']}")
        inst.write("TRIG1:MODE EDGE")
        inst.write("TRIG1:SOUR CHAN1")
        inst.write("TRIG1:EDGE:SLOP NEG")
        inst.write(f"TRIG1:LEV1 {p['trig_level']}")

    def arm_scope(self, inst):
        try:
            inst.write("DISP:CLE")
        except Exception:
            pass
        inst.write("SING")

    def verify_trigger_captured(self, inst):
        try:
            st = inst.query("ACQ:STAT?").strip().upper()
            if "COMP" in st or "STOP" in st or st == "0":
                return True, f"R&S oscilloscope trigger verified ({st})."
        except Exception:
            pass
        return False, "Oscilloscope did NOT trigger — check trigger level/probe"

    def force_stop(self, inst):
        inst.write("STOP")

    def capture_screenshot(self, inst, save_path):
        return False

    def capture_waveform(self, inst, channels, save_csv_path, shunt_ratio):
        return {"triggered": False, "peak_current_a": None, "min_voltage_v": None, "points": 0, "clipped": False}

    def read_scope_peak(self, inst, shunt_ratio):
        try:
            inst.write("MEAS1:SOUR C1W1")
            inst.write("MEAS1:MAIN LOW")
            inst.write("MEAS1:ENAB ON")
            inst.write("MEAS2:SOUR C2W1")
            inst.write("MEAS2:MAIN HIGH")
            inst.write("MEAS2:ENAB ON")
            v_min = float(inst.query("MEAS1:RES:ACT?"))
            v_max_ch2 = float(inst.query("MEAS2:RES:ACT?"))
            if abs(v_min) > 1e30 or abs(v_max_ch2) > 1e30:
                return "OVERFLOW", "OVERFLOW"
            return round(v_min, 4), round(v_max_ch2 * 1000.0 * shunt_ratio, 2)
        except Exception:
            return None, None


class LeCroyWaveScope:
    """Adapter: Teledyne LeCroy (WP950)."""
    PROFILE_NAME = "Teledyne LeCroy (WP950)"

    def configure_scope(self, inst, p):
        inst.write("C1:TRA ON")
        inst.write(f"C1:VDIV {p['ch1_scale']}")
        inst.write(f"C1:OFST {-p['ch1_offset']}")
        inst.write("C2:TRA ON")
        inst.write(f"C2:VDIV {p['ch2_scale']}")
        inst.write(f"C2:OFST {-p['ch2_offset']}")
        inst.write(f"TDIV {p['timebase_s']}")
        inst.write("TRSE EDGE,SR,C1")
        inst.write("C1:TRSL NEG")
        inst.write(f"C1:TRLV {p['trig_level']}")

    def arm_scope(self, inst):
        try:
            inst.write("CLSW")
        except Exception:
            pass
        inst.write("TRMD SINGLE")

    def verify_trigger_captured(self, inst):
        try:
            st = inst.query("TRMD?").strip().upper()
            if "STOP" in st:
                return True, f"LeCroy oscilloscope trigger verified ({st})."
        except Exception:
            pass
        return False, "Oscilloscope did NOT trigger — check trigger level/probe"

    def force_stop(self, inst):
        inst.write("STOP")

    def capture_screenshot(self, inst, save_path):
        return False

    def capture_waveform(self, inst, channels, save_csv_path, shunt_ratio):
        return {"triggered": False, "peak_current_a": None, "min_voltage_v": None, "points": 0, "clipped": False}

    def read_scope_peak(self, inst, shunt_ratio):
        try:
            r1 = inst.query("C1:PAVA? MIN")
            r2 = inst.query("C2:PAVA? MAX")
            n1 = re.findall(r"[-+]?\d*\.\d+(?:[eE][-+]?\d+)?|[-+]?\d+", r1)
            n2 = re.findall(r"[-+]?\d*\.\d+(?:[eE][-+]?\d+)?|[-+]?\d+", r2)
            if not n1 or not n2:
                return None, None
            v_min, v_max_ch2 = float(n1[0]), float(n2[0])
            if abs(v_min) > 1e30 or abs(v_max_ch2) > 1e30:
                return "OVERFLOW", "OVERFLOW"
            return round(v_min, 4), round(v_max_ch2 * 1000.0 * shunt_ratio, 2)
        except Exception:
            return None, None


def _create_scope_driver(scope_profile):
    prof = config.SCOPE_PROFILES.get(
        scope_profile, config.SCOPE_PROFILES[config.DEFAULT_SCOPE_PROFILE]
    )
    key = prof["driver"]
    if key == "keysight_inf":
        return KeysightInfiniiumScope()
    if key == "rs_rto":
        return RohdeSchwarzRTOScope()
    if key == "lecroy_wp":
        return LeCroyWaveScope()
    return KeysightInfiniiVisionScope()
