# =====================================================================
# FILE: hardware_real.py
# Block 2B: Real Equipment Facade (delegates to drivers/ adapters)
# =====================================================================
import math
import time
from src import config
from src.drivers.visa_utils import PYVISA_AVAILABLE, pyvisa, _open_visa_resource, list_visa_resources  # noqa: F401
from src.drivers.datalogger import _create_datalogger_driver
from src.drivers.oscilloscope import _resolve_scope_params, _create_scope_driver, drain_scpi_errors, safe_visa_clear
from src.drivers.psu import _create_psu_driver
from src.drivers.autodetect import auto_detect_real_equipment  # noqa: F401 (re-exported)

logger = config.get_logger(__name__)


def _is_scpi_err_nonzero(resp: str) -> bool:
    """Return True if a SCPI SYST:ERR? response represents a non-zero error code."""
    s = (resp or "").strip()
    if not s:
        return False
    return not (s.startswith("+0") or s.startswith("0"))


class RealHardware:
    def __init__(self, shunt_ratio=config.SHUNT_RATIO_A_PER_MV):
        self.shunt_ratio = float(shunt_ratio)
        self.rm = None
        self.chamber = None
        self.psu = None
        self.psu_gpib = config.DEFAULT_PSU_GPIB
        self.psu_profile = config.DEFAULT_PSU_PROFILE
        self.psu_channel = config.DEFAULT_PSU_CHANNEL
        self.psu_driver = _create_psu_driver(self.psu_profile, None, self.psu_channel)
        self.inj_psu = None
        self.inj_psu_gpib = config.DEFAULT_INJ_PSU_GPIB
        self.inj_psu_profile = config.DEFAULT_PSU_PROFILE
        self.inj_psu_channel = config.DEFAULT_PSU_CHANNEL
        self.inj_psu_driver = _create_psu_driver(self.inj_psu_profile, None, self.inj_psu_channel)
        self._inj_psu_shared = False
        self.scope = None
        self.scope_profile = config.DEFAULT_SCOPE_PROFILE
        self.scope_driver = _create_scope_driver(self.scope_profile)
        self.scope_cfg = dict(config.DEFAULT_SCOPE_CONFIG)
        self.datalogger_profile = config.DEFAULT_DATALOGGER_PROFILE
        self.gp10_ip = config.DEFAULT_GP10_IP
        self.gp10_port = config.DEFAULT_GP10_PORT
        self.dl_driver = None
        self.core_channels = [dict(c) for c in config.DEFAULT_GP10_CORE_CHANNELS]
        self.extra_channels = [dict(c) for c in config.DEFAULT_GP10_EXTRA_CHANNELS]
        self.beep_enabled = True
        self.instrument_idns = {
            "psu": "N/A",
            "datalogger": "N/A",
            "oscilloscope": "N/A",
            "chamber": "N/A",
        }

    @staticmethod
    def _safe_query_idn(inst, cmd="*IDN?"):
        if inst is None:
            return "N/A"
        try:
            resp = str(inst.query(cmd)).strip()
            return resp if resp else "N/A"
        except Exception:
            return "N/A"

    def get_instrument_idns(self):
        return dict(self.instrument_idns)

    def set_gp10_channel_map(self, core_channels, extra_channels):
        self.core_channels = [dict(c) for c in core_channels]
        self.extra_channels = [dict(c) for c in extra_channels]

    def connect(self, cfg, use_chamber=True, use_scope=False, use_inj_psu=False):
        if not PYVISA_AVAILABLE:
            raise RuntimeError("Library 'pyvisa' not found. Please install it via: pip install pyvisa")

        self.rm = pyvisa.ResourceManager()
        self.beep_enabled = not bool(cfg.get("hardware_dry_run", False))

        # 1. Espec PDL-3J Temperature Chamber (GPIB / USB / LAN / Serial - Optional)
        if use_chamber:
            self.chamber = _open_visa_resource(self.rm, cfg["chamber_gpib"], timeout_ms=5000, crlf_term=True)
        else:
            self.chamber = None

        # 2. Programmable DC Power Supply (Adapter for SCPI Single/Dual)
        self.psu_gpib = cfg["psu_gpib"]
        self.psu_profile = cfg.get("psu_profile") or config.DEFAULT_PSU_PROFILE
        self.psu_channel = int(cfg.get("psu_channel") or config.DEFAULT_PSU_CHANNEL)
        self.psu = _open_visa_resource(self.rm, self.psu_gpib, timeout_ms=5000)
        self.psu_driver = _create_psu_driver(self.psu_profile, self.psu, self.psu_channel)
        self.verify_psu_off(retries=3)  # Force & verify MOSFET OFF on startup

        # 2b. Optional Injection / Dummy Cell PSU (Hardware Dry-Run mode)
        inj_label = ""
        if use_inj_psu:
            self.inj_psu_gpib = cfg.get("inj_psu_gpib") or config.DEFAULT_INJ_PSU_GPIB
            self.inj_psu_profile = cfg.get("inj_psu_profile") or config.DEFAULT_PSU_PROFILE
            self.inj_psu_channel = int(cfg.get("inj_psu_channel") or config.DEFAULT_PSU_CHANNEL)
            if self.inj_psu_gpib.strip().upper() == self.psu_gpib.strip().upper():
                if self.inj_psu_channel == self.psu_channel:
                    raise ValueError(
                        f"PSU Configuration Conflict: MOSFET PSU and Dummy Cell PSU cannot share "
                        f"the same address ({self.psu_gpib}) and channel (Ch{self.psu_channel})."
                    )
                self.inj_psu = self.psu
                self._inj_psu_shared = True
            else:
                self.inj_psu = _open_visa_resource(self.rm, self.inj_psu_gpib, timeout_ms=5000)
                self._inj_psu_shared = False
            self.inj_psu_driver = _create_psu_driver(self.inj_psu_profile, self.inj_psu, self.inj_psu_channel)
            self.verify_injection_psu_off(retries=3)
            inj_label = f", Dummy Cell PSU {self.inj_psu_profile} (Ch{self.inj_psu_channel})"
        else:
            self.inj_psu = None
            self.inj_psu_driver = None
            self._inj_psu_shared = False

        # 3. Lab Datalogger (LAN TCP/IP - Adapter for Yokogawa GP10/GP20 or DX/FX1000)
        self.datalogger_profile = cfg.get("datalogger_profile") or config.DEFAULT_DATALOGGER_PROFILE
        self.gp10_ip = cfg["gp10_ip"]
        self.gp10_port = int(cfg["gp10_port"])
        if "core_channels" in cfg and "extra_channels" in cfg:
            self.set_gp10_channel_map(cfg["core_channels"], cfg["extra_channels"])
        self._ensure_dl_driver().connect()

        # 4. Lab Oscilloscope (USB / GPIB / LAN - Optional)
        ch_label = "PDL-3J" if use_chamber else "Chamber Disabled"
        psu_label = f"{self.psu_profile} (Ch{self.psu_channel}){inj_label}"
        self.instrument_idns = {
            "psu": self._safe_query_idn(self.psu, "*IDN?"),
            "datalogger": f"{self.datalogger_profile} ({self.gp10_ip}:{self.gp10_port})",
            "oscilloscope": "N/A",
            "chamber": self._safe_query_idn(self.chamber, "ROM?") if use_chamber else "N/A",
        }
        if use_scope:
            self.scope_profile = cfg.get("scope_profile") or config.DEFAULT_SCOPE_PROFILE
            self.scope_driver = _create_scope_driver(self.scope_profile)
            self.scope = _open_visa_resource(self.rm, cfg["scope_gpib"], timeout_ms=5000)
            safe_visa_clear(self.scope)
            idn = self._safe_query_idn(self.scope, "*IDN?")
            self.instrument_idns["oscilloscope"] = idn
            return f"REAL EQUIPMENT CONNECTED | {ch_label}, {psu_label}, {self.datalogger_profile} | Scope: {idn}"

        return f"REAL EQUIPMENT CONNECTED | {ch_label}, {psu_label} & {self.datalogger_profile} ready."

    def connect_resistance_mode(self, cfg):
        """Connect MOSFET PSU, Injection PSU, and Datalogger for < 3mOhm loop verification."""
        if not PYVISA_AVAILABLE:
            raise RuntimeError("Library 'pyvisa' not found. Please install it via: pip install pyvisa")

        self.rm = pyvisa.ResourceManager()
        self.chamber = None
        self.scope = None

        # 1. MOSFET Gate Drive PSU (verify OFF on startup)
        self.psu_gpib = cfg["psu_gpib"]
        self.psu_profile = cfg.get("psu_profile") or config.DEFAULT_PSU_PROFILE
        self.psu_channel = int(cfg.get("psu_channel") or config.DEFAULT_PSU_CHANNEL)
        self.psu = _open_visa_resource(self.rm, self.psu_gpib, timeout_ms=5000)
        self.psu_driver = _create_psu_driver(self.psu_profile, self.psu, self.psu_channel)
        self.verify_psu_off(retries=3)

        # 2. Constant-Current Injection PSU (verify OFF on startup; share handle if Dual/Multi PSU on same address)
        self.inj_psu_gpib = cfg.get("inj_psu_gpib") or config.DEFAULT_INJ_PSU_GPIB
        self.inj_psu_profile = cfg.get("inj_psu_profile") or config.DEFAULT_PSU_PROFILE
        self.inj_psu_channel = int(cfg.get("inj_psu_channel") or config.DEFAULT_PSU_CHANNEL)
        if self.inj_psu_gpib.strip().upper() == self.psu_gpib.strip().upper():
            self.inj_psu = self.psu
            self._inj_psu_shared = True
        else:
            self.inj_psu = _open_visa_resource(self.rm, self.inj_psu_gpib, timeout_ms=5000)
            self._inj_psu_shared = False
        self.inj_psu_driver = _create_psu_driver(self.inj_psu_profile, self.inj_psu, self.inj_psu_channel)
        self.verify_injection_psu_off(retries=3)

        # 3. Lab Datalogger (LAN TCP/IP)
        self.datalogger_profile = cfg.get("datalogger_profile") or config.DEFAULT_DATALOGGER_PROFILE
        self.gp10_ip = cfg["gp10_ip"]
        self.gp10_port = int(cfg["gp10_port"])
        if "core_channels" in cfg and "extra_channels" in cfg:
            self.set_gp10_channel_map(cfg["core_channels"], cfg["extra_channels"])
        self._ensure_dl_driver().connect()

        return (
            f"RESISTANCE MODE CONNECTED | MOSFET PSU: {self.psu_profile} (Ch{self.psu_channel}), "
            f"Injection PSU: {self.inj_psu_profile} (Ch{self.inj_psu_channel}), "
            f"Datalogger: {self.datalogger_profile}"
        )

    def set_chamber_temp(self, target_c):
        validated_c = config.validate_test_temp(target_c)
        if not self.chamber:
            return
        self.chamber.write(f"TEMP,S{validated_c:.1f}")
        self.chamber.write("MODE,CONSTANT")

    def stop_chamber(self):
        if self.chamber:
            try:
                self.chamber.write("MODE,STANDBY")
            except Exception as exc:
                logger.debug("Chamber STANDBY suppressed exception: %s", exc)

    def _query_chamber_first(self, cmds):
        if not self.chamber:
            return None, ""
        for cmd in cmds:
            try:
                resp = self.chamber.query(cmd).strip()
                if resp:
                    return cmd, resp
            except Exception:
                continue
        return None, ""

    def connect_chamber_only(self, chamber_addr):
        """Connect ONLY to the ESPEC temperature chamber (no PSU, datalogger, or scope)."""
        if not PYVISA_AVAILABLE:
            raise RuntimeError("Library 'pyvisa' not found. Please install it via: pip install pyvisa")
        self.close_chamber_only()
        self.rm = pyvisa.ResourceManager()
        self.chamber = _open_visa_resource(self.rm, chamber_addr, timeout_ms=5000, crlf_term=True)
        safe_visa_clear(self.chamber)
        id_cmd, id_resp = self._query_chamber_first(("MON?", "ROM?", "*IDN?"))
        if not id_resp:
            raise RuntimeError(f"No response to MON?/ROM?/*IDN? on {chamber_addr}")
        st = self.read_chamber_status()
        return {
            "id_cmd": id_cmd,
            "id_resp": id_resp,
            "temp_c": st["temp_c"],
            "raw_temp": st["raw_temp"],
            "status_resp": st["status_resp"],
        }

    def read_chamber_status(self):
        """Read live temperature and operating status from the connected ESPEC chamber."""
        if not self.chamber:
            raise RuntimeError("Chamber is not connected.")
        _t_cmd, raw_temp = self._query_chamber_first(("TEMP?", "MON?"))
        temp_c = None
        if raw_temp:
            try:
                temp_c = float(raw_temp.split(",")[0].strip())
            except ValueError:
                temp_c = None
        _st_cmd, st_resp = self._query_chamber_first(("MODE?", "MON?"))
        return {"temp_c": temp_c, "raw_temp": raw_temp, "status_resp": st_resp}

    def close_chamber_only(self):
        """Send STANDBY, read back status, and close ONLY the chamber VISA session."""
        st_resp = ""
        if self.chamber is not None:
            try:
                self.stop_chamber()
                time.sleep(0.25)
                _, st_resp = self._query_chamber_first(("MODE?", "MON?"))
            except Exception as exc:
                logger.debug("close_chamber_only standby readback suppressed: %s", exc)
            try:
                self.chamber.close()
            except Exception as exc:
                logger.debug("close_chamber_only handle close suppressed: %s", exc)
            self.chamber = None
        if self.rm is not None:
            try:
                self.rm.close()
            except Exception as exc:
                logger.debug("close_chamber_only RM close suppressed: %s", exc)
            self.rm = None
        return st_resp

    def verify_psu_off(self, retries=3):
        """
        Send OFF command via active PSU adapter, wait 0.1s, and readback output state
        to confirm '0' or 'OFF'. Reconnects PSU session on VISA/comm error and retries.
        """
        for _attempt in range(max(1, int(retries))):
            try:
                if self.psu is None:
                    if not PYVISA_AVAILABLE:
                        return False
                    if self.rm is None:
                        self.rm = pyvisa.ResourceManager()
                    self.psu = _open_visa_resource(self.rm, self.psu_gpib, timeout_ms=5000)
                self.psu_driver = _create_psu_driver(self.psu_profile, self.psu, self.psu_channel)
                if self.psu_driver.verify_off():
                    return True
            except Exception as exc:
                logger.warning("PSU verify_off attempt failed (%s): %s", self.psu_gpib, exc)
                if self.psu is not None:
                    try:
                        self.psu.close()
                    except Exception as close_exc:
                        logger.debug("PSU close suppressed exception: %s", close_exc)
                    self.psu = None
        return False

    def set_mosfet(
        self,
        state: bool,
        volt: float = config.MOSFET_DEFAULT_VOLT,
        curr: float = config.MOSFET_CURRENT_LIMIT,
        retries: int = 3,
    ):
        """Backwards-compatible MOSFET control wrapper delegating to set_mosfet_psu()."""
        return self.set_mosfet_psu(volt, curr, turn_on=bool(state), retries=retries)

    def beep(self):
        """Send a best-effort SCPI SYST:BEEP to the MOSFET PSU; never raises."""
        if not self.beep_enabled or not self.psu:
            return
        try:
            self.psu.write("SYST:BEEP")
        except Exception as exc:
            logger.debug("PSU SYST:BEEP ignored (unsupported or comm error): %s", exc)

    def set_mosfet_psu(self, voltage, current_limit, turn_on, retries=3):
        if turn_on:
            if not self.psu:
                return False
            self.psu_driver.bind(self.psu)
            self.psu_driver.set_mosfet(True, volt=float(voltage), curr=float(current_limit))
            self.beep()
            return True
        return self.verify_psu_off(retries=retries)

    def verify_injection_psu_off(self, retries=3):
        """
        Send OFF command via active Injection PSU adapter, wait 0.1s, and readback output
        state to confirm '0' or 'OFF'. Reconnects VISA session on comm error and retries.
        """
        for _attempt in range(max(1, int(retries))):
            try:
                if self.inj_psu is None:
                    if not PYVISA_AVAILABLE:
                        return False
                    if self.rm is None:
                        self.rm = pyvisa.ResourceManager()
                    if self._inj_psu_shared and self.psu is not None:
                        self.inj_psu = self.psu
                    else:
                        self.inj_psu = _open_visa_resource(self.rm, self.inj_psu_gpib, timeout_ms=5000)
                        if self._inj_psu_shared:
                            self.psu = self.inj_psu
                self.inj_psu_driver = _create_psu_driver(self.inj_psu_profile, self.inj_psu, self.inj_psu_channel)
                if self.inj_psu_driver.verify_off():
                    return True
            except Exception as exc:
                logger.warning("Injection PSU verify_off attempt failed (%s): %s", self.inj_psu_gpib, exc)
                if self.inj_psu is not None:
                    try:
                        self.inj_psu.close()
                    except Exception as close_exc:
                        logger.debug("Injection PSU close suppressed exception: %s", close_exc)
                    if self._inj_psu_shared:
                        self.psu = None
                    self.inj_psu = None
        return False

    def set_injection_psu(self, volt_limit, current_a, turn_on, retries=3):
        if turn_on:
            if not self.inj_psu:
                return False
            self.inj_psu_driver.bind(self.inj_psu)
            self.inj_psu_driver.set_mosfet(True, volt=float(volt_limit), curr=float(current_a))
            return True
        return self.verify_injection_psu_off(retries=retries)

    def apply_scope_settings(self, scope_cfg, initial_ocv=4.2, shunt_ratio=None):
        """Single shared routine used by 'Test & Apply to Scope Now' and pre-test arming."""
        return self.configure_scope(scope_cfg, initial_ocv=initial_ocv, shunt_ratio=shunt_ratio)

    def configure_scope(self, scope_cfg, initial_ocv=4.2, shunt_ratio=None):
        """Push full oscilloscope SCPI setup via selected adapter without forcing Single trigger yet."""
        cfg = config.normalize_scope_config(scope_cfg)
        self.scope_cfg = cfg
        if cfg.get("scope_profile"):
            self.scope_profile = cfg["scope_profile"]
        self.scope_driver = _create_scope_driver(self.scope_profile)

        p = _resolve_scope_params(cfg, initial_ocv, shunt_ratio if shunt_ratio is not None else self.shunt_ratio)

        temp_rm = None
        temp_inst = None
        target = self.scope
        try:
            if target is None:
                if not PYVISA_AVAILABLE:
                    raise RuntimeError("Library 'pyvisa' not found. Please install it via: pip install pyvisa")
                scope_gpib = cfg.get("scope_gpib") or config.DEFAULT_SCOPE_GPIB
                temp_rm = pyvisa.ResourceManager()
                temp_inst = _open_visa_resource(temp_rm, scope_gpib, timeout_ms=5000)
                target = temp_inst

            self.scope_driver.configure_scope(target, p)
        finally:
            if temp_inst is not None:
                try:
                    temp_inst.close()
                except Exception as exc:
                    logger.debug("Temp scope close suppressed exception: %s", exc)
            if temp_rm is not None:
                try:
                    temp_rm.close()
                except Exception as exc:
                    logger.debug("Temp RM close suppressed exception: %s", exc)

        tb_txt = config.format_timebase(p["timebase_s"])
        ch_txt = ", ".join(
            f"CH{c['ch']}:{c['probe']}X ({config.format_volts_per_div(c['scale'])})"
            for c in p["channels"] if c["active"]
        ) or "No Active Channel"
        off_txt = ",".join(f"CH{c['ch']}" for c in p["channels"] if not c["active"]) or "None"
        return (
            f"SCOPE ({self.scope_profile}) CONFIGURED [{p['mode_tag']}] -> "
            f"{ch_txt} | Display OFF: {off_txt} | "
            f"Timebase:{tb_txt}, Trigger:CH{p['trig_source']} {p['trig_slope_label']} @ {p['trig_level']}V"
        )

    def clear_scope_errors(self, scope_gpib=None):
        """Connect to oscilloscope, send *CLS, and drain :SYSTem:ERRor? until +0,'No error'."""
        temp_rm = None
        temp_inst = None
        target = self.scope
        addr = scope_gpib or self.scope_cfg.get("scope_gpib") or config.DEFAULT_SCOPE_GPIB
        try:
            if target is None:
                if not PYVISA_AVAILABLE:
                    raise RuntimeError("Library 'pyvisa' not found. Please install it via: pip install pyvisa")
                temp_rm = pyvisa.ResourceManager()
                temp_inst = _open_visa_resource(temp_rm, addr, timeout_ms=5000)
                target = temp_inst
            drained = drain_scpi_errors(target)
            final_err = target.query(":SYSTem:ERRor?").strip()
            return f"Scope error queue cleared ({addr}): drained {len(drained)} error(s) -> {final_err}"
        finally:
            if temp_inst is not None:
                try:
                    temp_inst.close()
                except Exception:
                    pass
            if temp_rm is not None:
                try:
                    temp_rm.close()
                except Exception:
                    pass

    def read_scope_settings(self, scope_gpib=None):
        """Read current front-panel settings from the connected oscilloscope via SCPI."""
        addr = scope_gpib or self.scope_gpib or config.DEFAULT_SCOPE_GPIB
        temp_rm = None
        temp_inst = None
        try:
            target = self.scope
            if target is None:
                if not PYVISA_AVAILABLE:
                    raise RuntimeError("PyVISA is not installed.")
                temp_rm = pyvisa.ResourceManager()
                temp_inst = _open_visa_resource(temp_rm, addr, timeout_ms=5000)
                target = temp_inst
            cfg = self.scope_driver.read_scope_settings(target)
            self.scope_cfg = dict(cfg)
            return cfg
        finally:
            if temp_inst is not None:
                try:
                    temp_inst.close()
                except Exception:
                    pass
            if temp_rm is not None:
                try:
                    temp_rm.close()
                except Exception:
                    pass

    def arm_scope(self, initial_ocv=4.2, scope_cfg=None, shunt_ratio=None):
        if not self.scope:
            return
        safe_visa_clear(self.scope)
        self.apply_scope_settings(scope_cfg or self.scope_cfg, initial_ocv=initial_ocv, shunt_ratio=shunt_ratio)
        self.scope_driver.arm_scope(self.scope)

    def read_scope_peak(self):
        if not self.scope:
            return None, None
        try:
            return self.scope_driver.read_scope_peak(self.scope, self.shunt_ratio)
        except Exception as exc:
            logger.debug("Scope peak read suppressed exception: %s", exc)
            return None, None

    def verify_trigger_captured(self):
        if not self.scope:
            return False, "Oscilloscope not connected"
        return self.scope_driver.verify_trigger_captured(self.scope)

    def force_stop_scope(self):
        if not self.scope:
            return
        self.scope_driver.force_stop(self.scope)

    def capture_screenshot(self, save_path):
        if not self.scope:
            raise RuntimeError("Oscilloscope not connected — cannot capture PNG.")
        return self.scope_driver.capture_screenshot(self.scope, save_path)

    def capture_waveform(self, channels, save_csv_path):
        if not self.scope:
            raise RuntimeError("Oscilloscope not connected — cannot capture waveform CSV.")
        return self.scope_driver.capture_waveform(self.scope, channels, save_csv_path, self.shunt_ratio)

    def _ensure_dl_driver(self):
        if (
            self.dl_driver is None
            or self.dl_driver.ip != self.gp10_ip
            or self.dl_driver.port != int(self.gp10_port)
            or getattr(self.dl_driver, "PROFILE_NAME", None) != self.datalogger_profile
        ):
            if self.dl_driver is not None:
                self.dl_driver.close()
            self.dl_driver = _create_datalogger_driver(self.datalogger_profile, self.gp10_ip, self.gp10_port)
        return self.dl_driver

    def configure_gp10(self, core_channels, extra_channels):
        """Backwards-compatible wrapper delegating to the active datalogger adapter."""
        self.set_gp10_channel_map(core_channels, extra_channels)
        drv = self._ensure_dl_driver()
        return drv.configure_channels(self.core_channels, self.extra_channels)

    def read_gp10_data(self, fast_forward=False, elec_only=False):
        core_by_role = {c["role"]: c for c in self.core_channels}
        ch_tamb  = str(core_by_role["chamber_temp"]["ch"]).strip()
        ch_tcell = str(core_by_role["cell_temp"]["ch"]).strip()
        ch_volt  = str(core_by_role["cell_volt"]["ch"]).strip()
        volt_rng = str(core_by_role["cell_volt"].get("range", "6V")).strip()
        ch_shunt = str(core_by_role["shunt_mv"]["ch"]).strip()
        shunt_rng = str(core_by_role["shunt_mv"].get("range", "60mV")).strip()

        drv = self._ensure_dl_driver()
        if elec_only:
            res_cfgs = [core_by_role["chamber_temp"], core_by_role["cell_volt"], core_by_role["shunt_mv"]]
            values = drv.read_channels(res_cfgs, [])
            chamber_temp = values[ch_tamb]
            cell_temp = 0.0
            en_extras = []
        else:
            en_extras = [c for c in self.extra_channels if c.get("enabled", True)]
            values = drv.read_channels(self.core_channels, self.extra_channels)
            chamber_temp = values[ch_tamb]
            cell_temp = values[ch_tcell]

        dl_units = getattr(drv, "last_units", {}) or {}
        volt_val = values[ch_volt]
        v_unit = str(dl_units.get(ch_volt, "")).strip().upper()
        if v_unit == "MV":
            cell_volt = volt_val / 1000.0
        elif v_unit == "V":
            cell_volt = volt_val
        else:
            cell_volt = (volt_val / 1000.0) if volt_rng.endswith("mV") else volt_val

        shunt_val = values[ch_shunt]
        s_unit = str(dl_units.get(ch_shunt, "")).strip().upper()
        if s_unit == "V":
            shunt_mv = shunt_val * 1000.0
        elif s_unit == "MV":
            shunt_mv = shunt_val
        elif shunt_rng.endswith("V") and not shunt_rng.endswith("mV"):
            shunt_mv = shunt_val * 1000.0
        else:
            shunt_mv = shunt_val
        current_a = shunt_mv * self.shunt_ratio
        logger.debug(
            "GP10 Shunt ch=%s raw=%s unit=%s rng=%s -> shunt_mv=%.4f mV, current_a=%.2f A",
            ch_shunt, shunt_val, s_unit or "?", shunt_rng, shunt_mv, current_a,
        )

        extra_data = {}
        for ch_cfg in en_extras:
            ch = str(ch_cfg["ch"]).strip()
            lbl = ch_cfg["label"]
            val = values[ch]
            extra_data[lbl] = round(val, 2 if ch_cfg["mode"] == "TC" else 4)

        return (
            round(cell_temp, 2),
            round(chamber_temp, 2),
            round(cell_volt, 5 if (v_unit == "MV" or volt_rng.endswith("mV")) else 4),
            round(shunt_mv, 3),
            round(current_a, 2),
            extra_data,
        )

    def close(self, stop_chamber=True):
        # Safety: ALWAYS turn Injection PSU OFF first (zero-arcing), then MOSFET PSU OFF
        if self.inj_psu is not None:
            try:
                self.set_injection_psu(0, 0, turn_on=False)
            except Exception as exc:
                logger.debug("Close Injection PSU OFF suppressed exception: %s", exc)
        if self.psu is not None:
            try:
                self.set_mosfet_psu(0, 0, turn_on=False)
            except Exception as exc:
                logger.debug("Close MOSFET OFF suppressed exception: %s", exc)
        if stop_chamber:
            self.stop_chamber()
        if self.dl_driver is not None:
            self.dl_driver.close()
            self.dl_driver = None
        seen = set()
        for inst in (self.chamber, self.inj_psu, self.psu, self.scope, self.rm):
            if inst is not None and id(inst) not in seen:
                seen.add(id(inst))
                try:
                    inst.close()
                except Exception as exc:
                    logger.debug("VISA handle close suppressed exception: %s", exc)
        self.chamber = None
        self.inj_psu = None
        self.psu = None
        self.scope = None
        self.rm = None
        self._inj_psu_shared = False

    def _verify_psu_unit(self, role_label, gpib_addr, profile_name, channel, is_inj, logs):
        """Non-destructively verify a single PSU: connect, force OUTP OFF, query ID, check SCPI errors."""
        driver_id = getattr(self.psu_driver if not is_inj else self.inj_psu_driver, "DRIVER_ID", "scpi_single")
        if profile_name in config.PSU_PROFILES:
            driver_id = config.PSU_PROFILES[profile_name].get("driver", "scpi_single")

        try:
            if not is_inj:
                self.psu_gpib = gpib_addr
                self.psu_profile = profile_name
                self.psu_channel = int(channel)
                self.psu = _open_visa_resource(self.rm, gpib_addr, timeout_ms=3000)
                safe_visa_clear(self.psu)
                self.psu_driver = _create_psu_driver(self.psu_profile, self.psu, self.psu_channel)
                off_ok = self.verify_psu_off(retries=2)
                inst = self.psu
            else:
                self.inj_psu_gpib = gpib_addr
                self.inj_psu_profile = profile_name
                self.inj_psu_channel = int(channel)
                if gpib_addr.strip().upper() == self.psu_gpib.strip().upper() and self.psu is not None:
                    self.inj_psu = self.psu
                    self._inj_psu_shared = True
                else:
                    self.inj_psu = _open_visa_resource(self.rm, gpib_addr, timeout_ms=3000)
                    self._inj_psu_shared = False
                self.inj_psu_driver = _create_psu_driver(self.inj_psu_profile, self.inj_psu, self.inj_psu_channel)
                off_ok = self.verify_injection_psu_off(retries=2)
                inst = self.inj_psu

            if not off_ok or inst is None:
                raw_resp = getattr(self.inj_psu_driver if is_inj else self.psu_driver, "last_verify_raw", None)
                msg = f"{role_label}: Failed to verify OUTP OFF on {gpib_addr} (raw={raw_resp!r})"
                logs.append(f"  [ERROR] {msg}")
                return {"status": "ERROR", "detail": msg}

            idn = ""
            try:
                idn = inst.query("*IDN?").strip()
            except Exception as idn_exc:
                logger.debug("%s *IDN? fallback check (%s): %s", role_label, gpib_addr, idn_exc)
                idn = ""
            if not idn:
                msg = f"{role_label}: Empty identification response from {gpib_addr}"
                logs.append(f"  [ERROR] {msg}")
                return {"status": "ERROR", "detail": msg}

            if driver_id in ("scpi_single", "scpi_dual"):
                err_resp = inst.query("SYST:ERR?").strip()
                if _is_scpi_err_nonzero(err_resp):
                    msg = f"{role_label} ({idn}) SCPI Error: {err_resp}"
                    logs.append(f"  [ERROR] {msg}")
                    return {"status": "ERROR", "detail": msg}

            detail = f"{idn} @ {gpib_addr} (Ch{channel}, Verified OFF)"
            logs.append(f"  [OK   ] {role_label}: {detail}")
            return {"status": "OK", "detail": detail}
        except Exception as exc:
            msg = f"{role_label} ({gpib_addr}): {exc}"
            logs.append(f"  [ERROR] {msg}")
            logger.warning("verify_equipment %s failed: %s", role_label, exc)
            return {"status": "ERROR", "detail": msg}

    def verify_equipment(self, cfg, use_chamber=True, use_scope=False, check_inj_psu=False):
        """Non-destructive self-test of all enabled equipment without energizing PSUs or chamber."""
        items = {}
        snapshot = None
        logs = ["VERIFY EQUIPMENT (REAL): Starting non-destructive hardware health check..."]

        try:
            if not PYVISA_AVAILABLE:
                visa_err = "Library 'pyvisa' not found. Install via: pip install pyvisa"
                logs.append(f"  [ERROR] {visa_err}")
                items["psu"] = {"status": "ERROR", "detail": visa_err}
                if check_inj_psu:
                    items["inj_psu"] = {"status": "ERROR", "detail": visa_err}
                items["chamber"] = (
                    {"status": "DISABLED", "detail": "Chamber PDL-3J disabled"}
                    if not use_chamber
                    else {"status": "ERROR", "detail": visa_err}
                )
                items["scope"] = (
                    {"status": "DISABLED", "detail": "Oscilloscope disabled"}
                    if not use_scope
                    else {"status": "ERROR", "detail": visa_err}
                )
            else:
                self.rm = pyvisa.ResourceManager()

                # 1. MOSFET PSU (always required; force & verify OFF)
                items["psu"] = self._verify_psu_unit(
                    "MOSFET PSU",
                    cfg["psu_gpib"],
                    cfg.get("psu_profile") or config.DEFAULT_PSU_PROFILE,
                    int(cfg.get("psu_channel") or config.DEFAULT_PSU_CHANNEL),
                    is_inj=False,
                    logs=logs,
                )

                # 2. Injection PSU (optional — Resistance Verification mode)
                if check_inj_psu and "inj_psu_gpib" in cfg:
                    items["inj_psu"] = self._verify_psu_unit(
                        "Injection PSU",
                        cfg["inj_psu_gpib"],
                        cfg.get("inj_psu_profile") or config.DEFAULT_PSU_PROFILE,
                        int(cfg.get("inj_psu_channel") or config.DEFAULT_PSU_CHANNEL),
                        is_inj=True,
                        logs=logs,
                    )

                # 3. Chamber PDL-3J (query-only, never alter chamber mode)
                if not use_chamber:
                    items["chamber"] = {"status": "DISABLED", "detail": "Chamber PDL-3J disabled"}
                    logs.append("  [SKIP ] Chamber PDL-3J: Disabled")
                else:
                    ch_addr = cfg["chamber_gpib"]
                    try:
                        self.chamber = _open_visa_resource(self.rm, ch_addr, timeout_ms=3000, crlf_term=True)
                        ch_resp = ""
                        for cmd in ("MON?", "ROM?", "*IDN?"):
                            try:
                                ch_resp = self.chamber.query(cmd).strip()
                                if ch_resp:
                                    break
                            except Exception:
                                continue
                        if not ch_resp:
                            raise RuntimeError(f"No response to MON?/ROM?/*IDN? on {ch_addr}")
                        detail = f"Espec Chamber responsive @ {ch_addr} ({ch_resp})"
                        items["chamber"] = {"status": "OK", "detail": detail}
                        logs.append(f"  [OK   ] Chamber: {detail}")
                    except Exception as exc:
                        msg = f"Chamber ({ch_addr}): {exc}"
                        items["chamber"] = {"status": "ERROR", "detail": msg}
                        logs.append(f"  [ERROR] {msg}")
                        logger.warning("verify_equipment Chamber failed: %s", exc)

                # 4. Oscilloscope (optional)
                if not use_scope:
                    items["scope"] = {"status": "DISABLED", "detail": "Oscilloscope disabled"}
                    logs.append("  [SKIP ] Oscilloscope: Disabled")
                else:
                    sc_addr = cfg["scope_gpib"]
                    try:
                        self.scope = _open_visa_resource(self.rm, sc_addr, timeout_ms=3000)
                        safe_visa_clear(self.scope)
                        sc_idn = self.scope.query("*IDN?").strip()
                        if not sc_idn:
                            raise RuntimeError(f"Empty *IDN? response from {sc_addr}")
                        drain_scpi_errors(self.scope)
                        sc_err = self.scope.query(":SYSTem:ERRor?").strip()
                        if _is_scpi_err_nonzero(sc_err):
                            msg = f"Oscilloscope ({sc_idn}) SCPI Error: {sc_err}"
                            items["scope"] = {"status": "ERROR", "detail": msg}
                            logs.append(f"  [ERROR] {msg}")
                        else:
                            detail = f"{sc_idn} @ {sc_addr}"
                            items["scope"] = {"status": "OK", "detail": detail}
                            logs.append(f"  [OK   ] Scope: {detail}")
                    except Exception as exc:
                        msg = f"Oscilloscope ({sc_addr}): {exc}"
                        items["scope"] = {"status": "ERROR", "detail": msg}
                        logs.append(f"  [ERROR] {msg}")
                        logger.warning("verify_equipment Scope failed: %s", exc)

            # 5. Datalogger TCP + Live Sensor Sanity Check
            dl_ip = cfg["gp10_ip"]
            dl_port = int(cfg["gp10_port"])
            try:
                self.datalogger_profile = cfg.get("datalogger_profile") or config.DEFAULT_DATALOGGER_PROFILE
                self.gp10_ip = dl_ip
                self.gp10_port = dl_port
                if "core_channels" in cfg and "extra_channels" in cfg:
                    self.set_gp10_channel_map(cfg["core_channels"], cfg["extra_channels"])
                self._ensure_dl_driver().connect()
                tc, ta, vc, smv, ia, extras = self.read_gp10_data()

                bad_elec = []
                open_tc_chs = []
                ch_amb = str(self.core_channels[0].get("ch", config.GP10_CH_CHAMBER_TEMP)).strip() if len(self.core_channels) > 0 else config.GP10_CH_CHAMBER_TEMP
                ch_cell = str(self.core_channels[1].get("ch", config.GP10_CH_CELL_TEMP)).strip() if len(self.core_channels) > 1 else config.GP10_CH_CELL_TEMP
                tc_checks = [(ch_amb, "Chamber_Amb_Temp", ta), (ch_cell, "Cell_Temp", tc)]
                for ch_cfg in self.extra_channels:
                    if ch_cfg.get("enabled", True) and ch_cfg.get("mode") == "TC":
                        lbl = ch_cfg["label"]
                        tc_checks.append((str(ch_cfg.get("ch", lbl)).strip(), lbl, extras.get(lbl)))

                for ch_id, _lbl, val in tc_checks:
                    if val is None or math.isnan(val) or abs(val) > 500.0:
                        open_tc_chs.append(ch_id)
                for lbl, val in (("Cell_Volt", vc), ("Shunt_mV", smv), ("Current_A", ia)):
                    if val is None or math.isnan(val):
                        bad_elec.append(f"{lbl}={val}")

                if bad_elec:
                    msg = "Invalid voltage/shunt reading: " + ", ".join(bad_elec)
                    items["gp10"] = {"status": "ERROR", "detail": msg}
                    logs.append(f"  [ERROR] Datalogger ({dl_ip}:{dl_port}): {msg}")
                else:
                    snapshot = {
                        "cell_temp": tc,
                        "chamber_temp": ta,
                        "cell_volt": vc,
                        "shunt_mv": smv,
                        "current_a": ia,
                    }
                    if open_tc_chs:
                        tc_note = f"Note: TC open/not connected on {'/'.join(open_tc_chs)}"
                        detail = (
                            f"Connected OK ({tc_note}) | "
                            f"{self.datalogger_profile} @ {dl_ip}:{dl_port} | "
                            f"OCV={vc:.4f}V, Shunt={smv:.3f}mV"
                        )
                        items["gp10"] = {"status": "OK", "detail": detail}
                        logs.append(f"  [OK   ] Datalogger: {detail}")
                    else:
                        detail = (
                            f"{self.datalogger_profile} @ {dl_ip}:{dl_port} | "
                            f"Ta={ta:.2f}°C, Tc={tc:.2f}°C, OCV={vc:.4f}V, Shunt={smv:.3f}mV"
                        )
                        items["gp10"] = {"status": "OK", "detail": detail}
                        logs.append(f"  [OK   ] Datalogger: {detail}")
            except Exception as exc:
                msg = f"Datalogger ({dl_ip}:{dl_port}): {exc}"
                items["gp10"] = {"status": "ERROR", "detail": msg}
                logs.append(f"  [ERROR] {msg}")
                logger.warning("verify_equipment Datalogger failed: %s", exc)
        finally:
            # Close temporary datalogger TCP socket and VISA handles without altering chamber mode
            if self.dl_driver is not None:
                try:
                    self.dl_driver.close()
                except Exception as exc:
                    logger.debug("verify_equipment dl close suppressed exception: %s", exc)
                self.dl_driver = None
            seen = set()
            for inst in (self.chamber, self.inj_psu, self.psu, self.scope, self.rm):
                if inst is not None and id(inst) not in seen:
                    seen.add(id(inst))
                    try:
                        inst.close()
                    except Exception as exc:
                        logger.debug("verify_equipment VISA close suppressed exception: %s", exc)
            self.chamber = None
            self.inj_psu = None
            self.psu = None
            self.scope = None
            self.rm = None
            self._inj_psu_shared = False

        all_ok = all(info.get("status") in ("OK", "DISABLED") for info in items.values())
        logs.append(f"VERIFY EQUIPMENT (REAL): Completed -> {'ALL OK' if all_ok else 'ISSUE DETECTED'}.")
        return {"all_ok": all_ok, "items": items, "snapshot": snapshot, "logs": logs}


if __name__ == "__main__":
    print("--- STANDALONE HARDWARE CONNECTION TEST ---")
    hw = RealHardware(shunt_ratio=config.SHUNT_RATIO_A_PER_MV)
    test_cfg = {
        "chamber_gpib": config.DEFAULT_CHAMBER_GPIB,
        "psu_gpib": config.DEFAULT_PSU_GPIB,
        "gp10_ip": config.DEFAULT_GP10_IP,
        "gp10_port": config.DEFAULT_GP10_PORT,
        "scope_gpib": config.DEFAULT_SCOPE_GPIB,
    }
    try:
        print(hw.connect(test_cfg, use_scope=False))
        tc, ta, vc, smv, ia, extras = hw.read_gp10_data()
        print(f"GP10 OK -> Chamber: {ta}°C | Cell Temp: {tc}°C | Volt: {vc}V | Shunt: {smv}mV | Current: {ia}A | Extras: {extras}")
        hw.set_mosfet_psu(5.0, 0.1, turn_on=True)
        print("MOSFET ON (5.0V) for 1 second (verify green LED on SSR)...")
        time.sleep(1.0)
    finally:
        hw.close()
        print("MOSFET OFF & all connections closed safely.")
