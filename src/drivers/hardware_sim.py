# =====================================================================
# FILE: hardware_sim.py
# Block 2A: Physics & Instrument Simulator for Dry Test (No Equipment)
# =====================================================================
import os
import sys
import threading
import time
import math
import random
from src import config

try:
    import winsound
except Exception:
    winsound = None


class SimulatedHardware:
    def __init__(self, shunt_ratio=config.SHUNT_RATIO_A_PER_MV):
        self.shunt_ratio = float(shunt_ratio)
        self.chamber_temp = 24.0
        self.target_temp = 23.0
        self.chamber_running = False
        self.use_chamber = True
        self.use_scope = False

        self.cell_temp = 24.0
        self.cell_ocv = 4.20
        self.cell_volt = 4.20
        self.shunt_mv = 0.0

        self.mosfet_on = False
        self.mosfet_v_applied = 0.0
        self.audible_beep = True
        self._silent_in_tests = True
        self.inj_psu_on = False
        self.inj_current_a = 0.0
        self.inj_volt_limit = 0.0
        self.short_start_time = None
        self.scope_armed = False
        self.psu_profile = config.DEFAULT_PSU_PROFILE
        self.psu_channel = config.DEFAULT_PSU_CHANNEL
        self.inj_psu_profile = config.DEFAULT_PSU_PROFILE
        self.inj_psu_channel = config.DEFAULT_PSU_CHANNEL
        self.scope_profile = config.DEFAULT_SCOPE_PROFILE
        self.scope_cfg = dict(config.DEFAULT_SCOPE_CONFIG)
        self.datalogger_profile = config.DEFAULT_DATALOGGER_PROFILE
        self.inject_overheat = False
        self.core_channels = [dict(c) for c in config.DEFAULT_GP10_CORE_CHANNELS]
        self.extra_channels = [dict(c) for c in config.DEFAULT_GP10_EXTRA_CHANNELS]
        self._extra_sim_state = {}

    def set_gp10_channel_map(self, core_channels, extra_channels):
        self.core_channels = [dict(c) for c in core_channels]
        self.extra_channels = [dict(c) for c in extra_channels]
        for ch_cfg in self.extra_channels:
            lbl = ch_cfg["label"]
            if lbl not in self._extra_sim_state:
                self._extra_sim_state[lbl] = self.chamber_temp if ch_cfg["mode"] == "TC" else 3.30

    def connect(self, cfg, use_chamber=True, use_scope=False, use_inj_psu=False):
        self.use_chamber = bool(use_chamber)
        self.use_scope = bool(use_scope)
        time.sleep(0.3)
        if cfg:
            self.psu_profile = cfg.get("psu_profile") or config.DEFAULT_PSU_PROFILE
            self.psu_channel = int(cfg.get("psu_channel") or config.DEFAULT_PSU_CHANNEL)
            self.datalogger_profile = cfg.get("datalogger_profile") or config.DEFAULT_DATALOGGER_PROFILE
            self.scope_profile = cfg.get("scope_profile") or config.DEFAULT_SCOPE_PROFILE
            if "core_channels" in cfg and "extra_channels" in cfg:
                self.set_gp10_channel_map(cfg["core_channels"], cfg["extra_channels"])
        ch_note = "PDL-3J" if use_chamber else "Chamber: Disabled"
        psu_note = f"{self.psu_profile} (Ch{self.psu_channel})"
        scope_note = f" | Scope ({self.scope_profile} Sim): Enabled" if use_scope else " | Scope: Disabled"
        return f"SIMULATION READY -> {ch_note}, {psu_note}, {self.datalogger_profile}{scope_note}"

    def configure_gp10(self, core_channels, extra_channels):
        time.sleep(0.2)
        self.set_gp10_channel_map(core_channels, extra_channels)
        en_extra = [c for c in self.extra_channels if c.get("enabled", True)]
        summary = ", ".join(f"{c['label']}(CH{c['ch']}:{c['mode']}-{c['range']})" for c in self.core_channels)
        return f"DATALOGGER (SIM - {self.datalogger_profile}) CONFIGURED -> 4 Primary + {len(en_extra)} Extra [{summary}]"

    def get_instrument_idns(self):
        return {
            "psu": "Simulated MOSFET PSU",
            "datalogger": "Simulated Datalogger",
            "oscilloscope": "Simulated Oscilloscope" if self.use_scope else "N/A",
            "chamber": "Simulated Chamber PDL-3J" if self.use_chamber else "N/A",
        }

    def set_chamber_temp(self, target_c):
        self.target_temp = config.validate_test_temp(target_c)
        self.chamber_running = True

    def stop_chamber(self):
        self.chamber_running = False
        self.use_chamber = True
        self.use_scope = False

    def connect_chamber_only(self, chamber_addr):
        """Connect ONLY to the simulated ESPEC chamber (no PSU, datalogger, or scope)."""
        self.chamber_running = False
        self.use_chamber = True
        self.use_scope = False
        return {
            "id_cmd": "SIM",
            "id_resp": f"ESPEC PDL-3J Simulator @ {chamber_addr}",
            "temp_c": round(self.chamber_temp, 2),
            "raw_temp": f"{self.chamber_temp:.2f}",
            "status_resp": "STANDBY",
        }

    def read_chamber_status(self):
        """Read simulated live chamber temperature and operating mode."""
        if self.chamber_running:
            diff = self.target_temp - self.chamber_temp
            step = max(-1.5, min(1.5, diff * 0.25))
            self.chamber_temp += step
        else:
            self.chamber_temp += (24.0 - self.chamber_temp) * 0.1
        t_val = round(self.chamber_temp, 2)
        st = "CONSTANT" if self.chamber_running else "STANDBY"
        return {"temp_c": t_val, "raw_temp": f"{t_val:.2f}", "status_resp": st}

    def close_chamber_only(self):
        """Stop simulated chamber and return STANDBY confirmation."""
        self.stop_chamber()
        return "STANDBY"

    def verify_psu_off(self, retries=3):
        self.mosfet_on = False
        self.mosfet_v_applied = 0.0
        self.audible_beep = True
        self._silent_in_tests = True
        return True

    def set_mosfet(self, state: bool, volt: float = config.MOSFET_DEFAULT_VOLT, curr: float = config.MOSFET_CURRENT_LIMIT, retries: int = 3):
        return self.set_mosfet_psu(volt, curr, turn_on=bool(state), retries=retries)

    def beep(self):
        """Trigger a short, non-blocking Windows PC speaker beep in Simulation Mode."""
        if not self.audible_beep or winsound is None:
            return None
        if self._silent_in_tests and (
            "unittest" in sys.modules
            or os.environ.get("PYTEST_CURRENT_TEST")
            or os.environ.get("UNITTEST_RUNNING")
        ):
            return None

        def _play_tone():
            try:
                winsound.Beep(1200, 150)
            except Exception:
                try:
                    winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
                except Exception:
                    pass

        threading.Thread(target=_play_tone, daemon=True).start()
        return None

    def set_mosfet_psu(self, voltage, current_limit, turn_on, retries=3):
        # Celduc SCM0150100 requires >= 4.5V to turn ON
        if turn_on and float(voltage) >= config.MOSFET_MIN_VOLT:
            if not self.mosfet_on:
                self.short_start_time = time.time()
            self.mosfet_on = True
            self.mosfet_v_applied = float(voltage)
            self.beep()
            return True
        return self.verify_psu_off(retries=retries)

    def verify_injection_psu_off(self, retries=3):
        self.inj_psu_on = False
        self.inj_current_a = 0.0
        self.inj_volt_limit = 0.0
        return True

    def set_injection_psu(self, volt_limit, current_a, turn_on, retries=3):
        if turn_on and float(current_a) > 0.0 and float(volt_limit) > 0.0:
            self.inj_psu_on = True
            self.inj_current_a = float(current_a)
            self.inj_volt_limit = float(volt_limit)
            return True
        return self.verify_injection_psu_off(retries=retries)

    def apply_scope_settings(self, scope_cfg, initial_ocv=4.2, shunt_ratio=None):
        """Single shared routine used by 'Test & Apply to Scope Now' and pre-test arming."""
        return self.configure_scope(scope_cfg, initial_ocv=initial_ocv, shunt_ratio=shunt_ratio)

    def configure_scope(self, scope_cfg, initial_ocv=4.2, shunt_ratio=None):
        from src.drivers.oscilloscope import _resolve_scope_params

        time.sleep(0.2)
        cfg = config.normalize_scope_config(scope_cfg)
        self.scope_cfg = cfg
        if cfg.get("scope_profile"):
            self.scope_profile = cfg["scope_profile"]

        ratio = float(shunt_ratio if shunt_ratio is not None else self.shunt_ratio)
        p = _resolve_scope_params(cfg, initial_ocv, ratio)
        tb_txt = config.format_timebase(p["timebase_s"])
        ch_txt = ", ".join(
            f"CH{c['ch']}:{c['probe']}X ({config.format_volts_per_div(c['scale'])})"
            for c in p["channels"] if c["active"]
        ) or "No Active Channel"
        off_txt = ",".join(f"CH{c['ch']}" for c in p["channels"] if not c["active"]) or "None"
        return (
            f"SCOPE ({self.scope_profile} SIM) CONFIGURED [{p['mode_tag']}] -> "
            f"{ch_txt} | Display OFF: {off_txt} | "
            f"Timebase:{tb_txt}, Trigger:CH{p['trig_source']} {p['trig_slope_label']} @ {p['trig_level']}V"
        )

    def clear_scope_errors(self, scope_gpib=None):
        return f"Scope error queue cleared (SIM {scope_gpib or 'GPIB0::7::INSTR'}) -> +0,\"No error\""

    def read_scope_settings(self, scope_gpib=None):
        """Return simulated front-panel oscilloscope settings."""
        return config.normalize_scope_config(self.scope_cfg)

    def arm_scope(self, initial_ocv=4.2, scope_cfg=None, shunt_ratio=None):
        self.apply_scope_settings(scope_cfg or self.scope_cfg, initial_ocv=initial_ocv, shunt_ratio=shunt_ratio)
        self.scope_armed = True

    def read_scope_peak(self):
        if not self.scope_armed:
            return None, None
        # Simulated MSO6104A transient capture at short-circuit instant
        v_min = round(random.uniform(0.35, 0.55), 4)
        i_peak = round(random.uniform(210.0, 280.0), 2)
        return v_min, i_peak

    def _sim_scope_series(self, n_pts=1000):
        t_arr, v_arr, i_arr = [], [], []
        i_peak = 245.0
        for idx in range(n_pts):
            t_s = -0.010 + (0.100 * idx / max(1, n_pts - 1))
            if t_s < 0.0:
                v_val = 4.20 + random.uniform(-0.005, 0.005)
                i_val = random.uniform(0.0, 0.2)
            else:
                decay = math.exp(-t_s / 0.025)
                v_val = max(0.05, 0.42 + 0.35 * (1.0 - decay) + random.uniform(-0.008, 0.008))
                i_val = max(0.0, i_peak * decay + random.uniform(-1.5, 1.5))
            t_arr.append(t_s)
            v_arr.append(v_val)
            i_arr.append(i_val)
        return t_arr, v_arr, i_arr

    def verify_trigger_captured(self):
        if self.scope_armed:
            return True, "Simulated oscilloscope trigger verified (:OPERegister:CONDition?=0, RUN bit 3=0)."
        return False, "Oscilloscope did NOT trigger — check trigger level/probe"

    def force_stop_scope(self):
        self.scope_armed = True

    def capture_screenshot(self, save_path):
        if not self.scope_armed:
            return False
        from matplotlib.backends.backend_agg import FigureCanvasAgg
        from matplotlib.figure import Figure

        t_arr, v_arr, i_arr = self._sim_scope_series(400)
        t_ms = [t * 1000.0 for t in t_arr]
        fig = Figure(figsize=(8.0, 4.2), dpi=100)
        FigureCanvasAgg(fig)
        ax_v = fig.add_subplot(111)
        ax_i = ax_v.twinx()
        ax_v.plot(t_ms, v_arr, color="#2b8a3e", lw=1.6, label="Voltage (V)")
        ax_i.plot(t_ms, i_arr, color="#e67700", lw=1.6, label="Current (A)")
        ax_v.set_title("Simulated Oscilloscope Transient Capture")
        ax_v.set_xlabel("Time (ms)")
        ax_v.set_ylabel("Voltage (V)", color="#2b8a3e")
        ax_i.set_ylabel("Current (A)", color="#e67700")
        ax_v.set_ylim(0.0, 4.8)
        ax_i.set_ylim(0.0, max(10.0, max(i_arr) * 1.15))
        ax_v.grid(True, linestyle="--", alpha=0.5)
        hv, lv = ax_v.get_legend_handles_labels()
        hi, li = ax_i.get_legend_handles_labels()
        ax_v.legend(hv + hi, lv + li, loc="upper right", fontsize=8)
        fig.tight_layout()
        fig.savefig(save_path, format="png")
        return os.path.exists(save_path) and os.path.getsize(save_path) > 0

    def capture_waveform(self, channels, save_csv_path):
        from src.drivers.oscilloscope import write_scope_csv

        if not self.scope_armed:
            return {"triggered": False, "peak_current_a": None, "min_voltage_v": None, "points": 0, "clipped": False}
        t_arr, v_arr, i_arr = self._sim_scope_series(5000)
        scale = 1000.0 * float(self.shunt_ratio) if self.shunt_ratio else 10000.0
        ch_data = {}
        for ch in channels:
            if int(ch) == 1:
                ch_data[1] = v_arr
            elif int(ch) == 2:
                ch_data[2] = [i_a / scale for i_a in i_arr]
            else:
                ch_data[int(ch)] = [random.uniform(-0.002, 0.002) for _ in t_arr]
        if not ch_data:
            raise RuntimeError("No Active Channel selected for simulated waveform capture.")
        return write_scope_csv(save_csv_path, t_arr, ch_data, self.shunt_ratio)

    def step_physics(self, fast_forward=False):
        # 1. Ramp chamber temperature toward target_temp
        if self.chamber_running:
            rate = 5.0 if fast_forward else 0.45
            diff = self.target_temp - self.chamber_temp
            if abs(diff) <= rate:
                self.chamber_temp = self.target_temp + random.uniform(-0.15, 0.15)
            else:
                self.chamber_temp += math.copysign(rate, diff)

        # 2. Update cell voltage, shunt mV, and cell temperature
        if not self.mosfet_on:
            t_rate = 0.35 if fast_forward else 0.08
            self.cell_temp += (self.chamber_temp - self.cell_temp) * t_rate
            self.cell_volt = self.cell_ocv + random.uniform(-0.004, 0.004)
            self.shunt_mv = 0.0
        else:
            elapsed = time.time() - (self.short_start_time or time.time())
            sim_t = elapsed * (4.5 if fast_forward else 1.0)

            # High initial inrush current decaying exponentially
            current_a = 135.0 * math.exp(-sim_t / 16.0) + 1.5 * math.exp(-sim_t / 50.0)
            if sim_t > 70.0:
                current_a = max(0.0, current_a - 0.6)

            self.shunt_mv = current_a / self.shunt_ratio

            # Cell terminal voltage drop during short circuit
            if sim_t < 60.0:
                self.cell_volt = max(0.03, 0.80 * math.exp(-sim_t / 20.0) + random.uniform(-0.004, 0.004))
            else:
                self.cell_volt = random.uniform(0.02, 0.07)

            # Joule heating (I^2 * R) vs convective cooling to chamber
            heating = (current_a ** 2) * 0.00042
            cooling_coeff = 0.25 if fast_forward else 0.06
            cooling = (self.cell_temp - self.chamber_temp) * cooling_coeff
            self.cell_temp += heating - cooling

            if self.inject_overheat:
                if self.cell_volt >= config.STOP_VOLTAGE_V:
                    # Spike above 130°C (peaking around 150-165°C) while cell energy remains
                    if self.cell_temp < 155.0:
                        self.cell_temp = min(162.0, self.cell_temp + 28.0)
                    else:
                        self.cell_temp = min(165.0, self.cell_temp + random.uniform(-1.5, 1.5))
                else:
                    # Cell energy depleted (V < 0.10V): stop heat injection and allow natural cooling
                    self.inject_overheat = False

    def read_gp10_data(self, fast_forward=False, elec_only=False):
        self.step_physics(fast_forward=fast_forward)
        current_a = self.shunt_mv * self.shunt_ratio

        extra_data = {}
        en_extras = [c for c in self.extra_channels if c.get("enabled", True)]
        for idx, ch_cfg in enumerate(en_extras):
            lbl = ch_cfg["label"]
            mode = ch_cfg["mode"]
            if mode == "TC":
                # Lagging thermal curve following cell_temp with per-channel thermal coupling
                prev_t = self._extra_sim_state.get(lbl, self.chamber_temp)
                coupling = max(0.35, 0.85 - 0.12 * idx)
                target_t = self.chamber_temp + (self.cell_temp - self.chamber_temp) * coupling
                alpha = 0.35 if fast_forward else 0.12
                new_t = prev_t + (target_t - prev_t) * alpha + random.uniform(-0.12, 0.12)
                self._extra_sim_state[lbl] = new_t
                extra_data[lbl] = round(new_t, 2)
            else:
                # Simulated auxiliary voltage channel
                base_v = 3.30 if "aux" in lbl.lower() else max(0.0, self.cell_volt * 0.5)
                extra_data[lbl] = round(base_v + random.uniform(-0.005, 0.005), 4)

        return (
            round(self.cell_temp, 2),
            round(self.chamber_temp, 2),
            round(self.cell_volt, 4),
            round(self.shunt_mv, 3),
            round(current_a, 2),
            extra_data,
        )

    def close(self, stop_chamber=True):
        # Safety: ALWAYS turn Injection PSU OFF first, then MOSFET PSU OFF
        self.verify_injection_psu_off()
        self.verify_psu_off()
        if stop_chamber:
            self.chamber_running = False
        self.use_chamber = True
        self.use_scope = False

    def verify_equipment(self, cfg, use_chamber=True, use_scope=False, check_inj_psu=False):
        """Simulated non-destructive equipment health & sensor self-test."""
        time.sleep(0.4)
        self.verify_injection_psu_off()
        self.verify_psu_off()
        self.chamber_running = False
        self.use_chamber = True
        self.use_scope = False

        if cfg:
            self.psu_profile = cfg.get("psu_profile") or config.DEFAULT_PSU_PROFILE
            self.psu_channel = int(cfg.get("psu_channel") or config.DEFAULT_PSU_CHANNEL)
            self.inj_psu_profile = cfg.get("inj_psu_profile") or config.DEFAULT_PSU_PROFILE
            self.inj_psu_channel = int(cfg.get("inj_psu_channel") or config.DEFAULT_PSU_CHANNEL)
            self.datalogger_profile = cfg.get("datalogger_profile") or config.DEFAULT_DATALOGGER_PROFILE
            self.scope_profile = cfg.get("scope_profile") or config.DEFAULT_SCOPE_PROFILE
            if "core_channels" in cfg and "extra_channels" in cfg:
                self.set_gp10_channel_map(cfg["core_channels"], cfg["extra_channels"])

        tc, ta, vc, smv, ia, _extras = self.read_gp10_data(fast_forward=False)
        snapshot = {
            "cell_temp": tc,
            "chamber_temp": ta,
            "cell_volt": vc,
            "shunt_mv": smv,
            "current_a": ia,
        }

        psu_addr = (cfg or {}).get("psu_gpib", config.DEFAULT_PSU_GPIB)
        ch_addr = (cfg or {}).get("chamber_gpib", config.DEFAULT_CHAMBER_GPIB)
        dl_ip = (cfg or {}).get("gp10_ip", config.DEFAULT_GP10_IP)
        dl_port = (cfg or {}).get("gp10_port", config.DEFAULT_GP10_PORT)
        sc_addr = (cfg or {}).get("scope_gpib", config.DEFAULT_SCOPE_GPIB)

        items = {
            "psu": {
                "status": "OK",
                "detail": f"{self.psu_profile} (Simulator) @ {psu_addr} (Ch{self.psu_channel}, Verified OFF)",
            },
            "gp10": {
                "status": "OK",
                "detail": f"{self.datalogger_profile} (Simulator) @ {dl_ip}:{dl_port} | Ta={ta:.2f}°C, Tc={tc:.2f}°C, OCV={vc:.4f}V",
            },
            "chamber": (
                {"status": "OK", "detail": f"Espec PDL-3J (Simulator) @ {ch_addr}"}
                if use_chamber
                else {"status": "DISABLED", "detail": "Chamber PDL-3J disabled"}
            ),
            "scope": (
                {"status": "OK", "detail": f"{self.scope_profile} (Simulator) @ {sc_addr}"}
                if use_scope
                else {"status": "DISABLED", "detail": "Oscilloscope disabled"}
            ),
        }
        if check_inj_psu:
            inj_addr = (cfg or {}).get("inj_psu_gpib", config.DEFAULT_INJ_PSU_GPIB)
            items["inj_psu"] = {
                "status": "OK",
                "detail": f"{self.inj_psu_profile} (Simulator) @ {inj_addr} (Ch{self.inj_psu_channel}, Verified OFF)",
            }

        logs = [
            "VERIFY EQUIPMENT (SIMULATION): Starting non-destructive hardware health check...",
            f"  [OK   ] MOSFET PSU: {items['psu']['detail']}",
        ]
        if check_inj_psu:
            logs.append(f"  [OK   ] Injection PSU: {items['inj_psu']['detail']}")
        logs.append(f"  [{'OK   ' if use_chamber else 'SKIP '}] Chamber: {items['chamber']['detail']}")
        logs.append(f"  [OK   ] Datalogger: {items['gp10']['detail']}")
        logs.append(f"  [{'OK   ' if use_scope else 'SKIP '}] Scope: {items['scope']['detail']}")
        logs.append("VERIFY EQUIPMENT (SIMULATION): Completed -> ALL OK.")

        return {"all_ok": True, "items": items, "snapshot": snapshot, "logs": logs}


def auto_detect_simulated(
    gp10_port=config.DEFAULT_GP10_PORT,
    datalogger_profile=config.DEFAULT_DATALOGGER_PROFILE,
    scope_profile=config.DEFAULT_SCOPE_PROFILE,
    psu_profile=config.DEFAULT_PSU_PROFILE,
):
    """Simulated Equipment equipment auto-detection for Dry Test mode."""
    time.sleep(0.5)
    prof_info = config.DATALOGGER_PROFILES.get(
        datalogger_profile, config.DATALOGGER_PROFILES[config.DEFAULT_DATALOGGER_PROFILE]
    )
    sim_port = prof_info["default_port"]
    logs = [
        "AUTO-DETECT (SIMULATION): Scanning virtual GPIB bus & LAN subnet...",
        f"  [GPIB] Found Chamber PDL-3J -> {config.DEFAULT_CHAMBER_GPIB} (Espec PDL-3J Simulator)",
        f"  [GPIB] Found MOSFET PSU     -> {config.DEFAULT_PSU_GPIB} ({psu_profile} Simulator)",
        f"  [GPIB] Found Injection PSU  -> {config.DEFAULT_INJ_PSU_GPIB} ({psu_profile} Simulator)",
        f"  [GPIB] Found {scope_profile} -> {config.DEFAULT_SCOPE_GPIB} (Simulator)",
        f"  [LAN ] Found {datalogger_profile} -> {config.DEFAULT_GP10_IP}:{sim_port} (Simulator)",
        "AUTO-DETECT (SIMULATION): Completed.",
    ]
    return {
        "chamber": {"found": True, "address": config.DEFAULT_CHAMBER_GPIB, "info": "Espec PDL-3J (Simulated)"},
        "psu": {
            "found": True,
            "address": config.DEFAULT_PSU_GPIB,
            "addr": config.DEFAULT_PSU_GPIB,
            "psu_profile": psu_profile,
            "profile": psu_profile,
            "idn": f"{psu_profile} (Simulated)",
            "info": f"{psu_profile} (Simulated)",
        },
        "inj_psu": {
            "found": True,
            "address": config.DEFAULT_INJ_PSU_GPIB,
            "addr": config.DEFAULT_INJ_PSU_GPIB,
            "psu_profile": psu_profile,
            "profile": psu_profile,
            "idn": f"{psu_profile} Injection (Simulated)",
            "info": f"{psu_profile} Injection (Simulated)",
        },
        "gp10": {
            "found": True,
            "address": config.DEFAULT_GP10_IP,
            "port": sim_port,
            "profile": datalogger_profile,
            "info": f"{datalogger_profile} Port {sim_port} (Simulated)",
        },
        "scope": {
            "found": True,
            "address": config.DEFAULT_SCOPE_GPIB,
            "profile": scope_profile,
            "info": f"{scope_profile} (Simulated)",
        },
        "all_visa_resources": [
            {"address": config.DEFAULT_CHAMBER_GPIB, "tag": "[GPIB]", "idn": "Espec PDL-3J (Simulated)"},
            {"address": config.DEFAULT_PSU_GPIB, "tag": "[GPIB]", "idn": f"{psu_profile} (Simulated)"},
            {"address": config.DEFAULT_INJ_PSU_GPIB, "tag": "[GPIB]", "idn": f"{psu_profile} Injection (Simulated)"},
            {"address": config.DEFAULT_SCOPE_GPIB, "tag": "[GPIB]", "idn": f"{scope_profile} (Simulated)"},
        ],
        "logs": logs,
    }


if __name__ == "__main__":
    print("--- QUICK SIMULATOR TEST (DRY TEST) ---")
    sim = SimulatedHardware(shunt_ratio=10.0)
    print(sim.connect({}, use_scope=True))
    sim.set_chamber_temp(60.0)
    for i in range(5):
        print(f"Pre-short #{i+1}:", sim.read_gp10_data(fast_forward=True))
    sim.set_mosfet_psu(config.MOSFET_DEFAULT_VOLT, 0.1, turn_on=True)
    for i in range(5):
        print(f"Short ON #{i+1}:", sim.read_gp10_data(fast_forward=True))
    sim.close()
