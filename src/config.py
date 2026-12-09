# =====================================================================
# FILE: config.py
# Block 1: Default Connection Settings, MOSFET Limits & Criteria
# =====================================================================
import os
import re
import sys
import json
import math
import logging
from logging.handlers import RotatingFileHandler

# Application Version & Resource Resolver
APP_VERSION = "v1.0.0"

# Canonical Operation Modes
MODE_SIMULATION      = "SIMULATION (Dry Test)"
MODE_REAL_TEST       = "CELL/BATTERY SHORT TEST"
MODE_HW_DRY_RUN      = "HARDWARE DRY-RUN (PSU DUMMY CELL)"
MODE_VERIFY_RES_REAL = "VERIFY RESISTANCE (< 3mOhm)"
OPERATION_MODES      = [
    MODE_SIMULATION,
    MODE_REAL_TEST,
    MODE_HW_DRY_RUN,
    MODE_VERIFY_RES_REAL,
]


def is_verify_resistance_mode(mode_str):
    return mode_str == MODE_VERIFY_RES_REAL


def is_hardware_dry_run_mode(mode_str):
    return mode_str == MODE_HW_DRY_RUN


def is_real_hardware_mode(mode_str):
    return mode_str in (MODE_REAL_TEST, MODE_VERIFY_RES_REAL, MODE_HW_DRY_RUN)

# Default Data Logging Directory anchored to app/executable base directory (not _MEIPASS)
BASE_DIR             = (
    os.path.dirname(os.path.abspath(sys.executable))
    if getattr(sys, "frozen", False)
    else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
)
DEFAULT_LOG_DIR      = os.path.join(BASE_DIR, "test_logs")
DEBUG_LOG_DIR        = os.path.join(BASE_DIR, "logs")
DEBUG_LOG_FILE       = os.path.join(DEBUG_LOG_DIR, "app_debug.log")

LOG_SUBFOLDER_SHORT_TEST = "cell_short_test"
LOG_SUBFOLDER_VERIFY_RES = "verify_internal_resistance"
LOG_SUBFOLDER_SCOPE      = "oscilloscope"
LOG_SUBFOLDER_SIMULATION = "simulation"

os.makedirs(DEFAULT_LOG_DIR, exist_ok=True)
for _log_sub in (
    LOG_SUBFOLDER_SHORT_TEST,
    LOG_SUBFOLDER_VERIFY_RES,
    LOG_SUBFOLDER_SCOPE,
    LOG_SUBFOLDER_SIMULATION,
):
    os.makedirs(os.path.join(DEFAULT_LOG_DIR, _log_sub), exist_ok=True)


def get_log_output_dir(base_log_dir, mode_str, is_scope=False):
    """Return and ensure the dedicated output subfolder under base_log_dir."""
    root = base_log_dir or DEFAULT_LOG_DIR
    if not is_real_hardware_mode(mode_str):
        sub = (
            os.path.join(LOG_SUBFOLDER_SIMULATION, LOG_SUBFOLDER_SCOPE)
            if is_scope
            else LOG_SUBFOLDER_SIMULATION
        )
    elif is_scope:
        sub = LOG_SUBFOLDER_SCOPE
    elif is_verify_resistance_mode(mode_str):
        sub = LOG_SUBFOLDER_VERIFY_RES
    else:
        sub = LOG_SUBFOLDER_SHORT_TEST
    out_dir = os.path.join(root, sub)
    os.makedirs(out_dir, exist_ok=True)
    return out_dir


def setup_logging(level=logging.DEBUG):
    """Configure rotating file debug logging to logs/app_debug.log (2 MB x 3 backups)."""
    os.makedirs(DEBUG_LOG_DIR, exist_ok=True)
    root_logger = logging.getLogger()
    root_logger.setLevel(level)
    if not any(isinstance(h, RotatingFileHandler) for h in root_logger.handlers):
        handler = RotatingFileHandler(
            DEBUG_LOG_FILE,
            maxBytes=2 * 1024 * 1024,
            backupCount=3,
            encoding="utf-8",
        )
        handler.setFormatter(
            logging.Formatter("%(asctime)s [%(levelname)s] %(name)s:%(lineno)d - %(message)s")
        )
        root_logger.addHandler(handler)
    return root_logger


def get_logger(name):
    return logging.getLogger(name)

# Default Instrument Addresses (editable directly in GUI)
DEFAULT_CHAMBER_GPIB = "GPIB0::1::INSTR"   # Espec PDL-3J Temperature Chamber (GPIB)
DEFAULT_PSU_GPIB     = "GPIB0::5::INSTR"   # MOSFET Gate DC PSU (GPIB/USB/LAN)
DEFAULT_INJ_PSU_GPIB = "GPIB0::6::INSTR"   # Injection Current DC PSU for Resistance Check
DEFAULT_SCOPE_GPIB   = "GPIB0::7::INSTR"   # Keysight/Agilent MSO6104A Scope (GPIB - Optional)
DEFAULT_GP10_IP      = "192.168.0.2"       # Default Datalogger IP Address (LAN)
DEFAULT_GP10_PORT    = 34318               # Official Yokogawa General Communication TCP/IP Port
GP10_DEFAULT_PORT    = DEFAULT_GP10_PORT

# Supported Lab Datalogger Families (Yokogawa GP10/GP20, DX/FX1000)
DATALOGGER_PROFILES = {
    "Yokogawa GP10 / GP20 (SMARTDAC+)": {
        "driver": "yokogawa_gp",
        "default_port": 34318,
        "ch_format": "4digit",
        "short_name": "GP10 / GP20",
    },
    "Yokogawa DX / FX1000 Series": {
        "driver": "yokogawa_dxfx",
        "default_port": 34318,
        "ch_format": "3digit",
        "short_name": "DX / FX1000",
    },
}
DEFAULT_DATALOGGER_PROFILE = "Yokogawa GP10 / GP20 (SMARTDAC+)"


def get_datalogger_short_name(profile_name):
    prof = DATALOGGER_PROFILES.get(
        profile_name, DATALOGGER_PROFILES[DEFAULT_DATALOGGER_PROFILE]
    )
    return prof.get("short_name", "Datalogger")

# Yokogawa GP10 Legacy Default Channel Mapping (Channel 1 -> Channel 4 order)
GP10_CH_CHAMBER_TEMP     = "0001"  # Channel 1: Chamber ambient temperature sensor (°C)
GP10_CH_CELL_TEMP        = "0002"  # Channel 2: Thermocouple at middle of cell (°C)
GP10_CH_CELL_VOLT        = "0003"  # Channel 3: Cell terminal voltage (V)
GP10_CH_SHUNT_MV         = "0004"  # Channel 4: Shunt resistor voltage drop (mV)

# Yokogawa GP10 Input Modes & Full Ranges (ASCII SR command)
GP10_MODES               = ["TC", "VOLT"]
GP10_MODE_DISPLAY        = {"TC": "TC (Temp)", "VOLT": "DCV (Volt)"}
GP10_DISPLAY_TO_MODE     = {"TC (Temp)": "TC", "DCV (Volt)": "VOLT"}
GP10_TC_TYPES            = ["J", "K", "T", "E", "N"]
DEFAULT_TC_TYPE          = "J"
GP10_VOLT_RANGES         = ["20mV", "60mV", "200mV", "1V", "2V", "6V", "20V", "50V", "100V"]

GP10_RANGE_DEFAULT_SPANS = {
    "20mV": (-20.0, 20.0),
    "60mV": (-60.0, 60.0),
    "200mV": (-200.0, 200.0),
    "1V": (-1.0, 1.0),
    "2V": (-2.0, 2.0),
    "6V": (-6.0, 6.0),
    "20V": (-20.0, 20.0),
    "50V": (-50.0, 50.0),
    "100V": (-100.0, 100.0),
}


def get_default_gp10_span(mode, rng):
    if mode == "TC":
        return (-50.0, 300.0)
    return GP10_RANGE_DEFAULT_SPANS.get(rng, (-6.0, 6.0))


# Default 4 Required Primary Channels (exact Channel 1 -> Channel 4 order)
DEFAULT_GP10_CORE_CHANNELS = [
    {
        "role": "chamber_temp",
        "label": "Chamber_Amb_Temp",
        "ch": GP10_CH_CHAMBER_TEMP,
        "mode": "TC",
        "range": DEFAULT_TC_TYPE,
        "span": (-50.0, 300.0),
        "safety_check": False,
    },
    {
        "role": "cell_temp",
        "label": "Cell_Temp",
        "ch": GP10_CH_CELL_TEMP,
        "mode": "TC",
        "range": DEFAULT_TC_TYPE,
        "span": (-50.0, 300.0),
        "safety_check": True,
    },
    {
        "role": "cell_volt",
        "label": "Cell_Volt",
        "ch": GP10_CH_CELL_VOLT,
        "mode": "VOLT",
        "range": "6V",
        "span": (-6.0, 6.0),
        "safety_check": False,
    },
    {
        "role": "shunt_mv",
        "label": "Shunt_mV",
        "ch": GP10_CH_SHUNT_MV,
        "mode": "VOLT",
        "range": "60mV",
        "span": (-60.0, 60.0),
        "safety_check": False,
    },
]

# Default Extra Measurement Channels (each item: enabled, label, ch, mode, range, span, safety_check)
DEFAULT_GP10_EXTRA_CHANNELS = []

# Supported Lab Programmable DC PSU Families (MasterList)
PSU_PROFILES = {
    "Keysight / Agilent SCPI (E3633A / E3632A / 6652A / N5770A / N8759A)": {
        "driver": "scpi_single",
        "multi_channel": False,
        "max_ch": 1,
    },
    "Keysight / Agilent Dual SCPI (E3647A / E3648A)": {
        "driver": "scpi_dual",
        "multi_channel": True,
        "max_ch": 2,
    },
    "HP Legacy Single (6032A / 6033A)": {
        "driver": "hp_legacy_single",
        "multi_channel": False,
        "max_ch": 1,
    },
    "HP Legacy Multi-Ch (6621A / 6624A)": {
        "driver": "hp_legacy_multi",
        "multi_channel": True,
        "max_ch": 4,
    },
}
DEFAULT_PSU_PROFILE = "Keysight / Agilent SCPI (E3633A / E3632A / 6652A / N5770A / N8759A)"
DEFAULT_PSU_CHANNEL = 1

# MOSFET SSR Specifications (Celduc SCM0150100)
MOSFET_DEFAULT_VOLT  = 12.0    # Default MOSFET gate drive voltage (VDC)
MOSFET_MIN_VOLT      = 4.5     # Minimum control voltage (4.5 - 32 VDC)
MOSFET_MAX_VOLT      = 32.0    # Maximum control voltage
MOSFET_CURRENT_LIMIT = 0.10    # PSU current limit (SCM0150100 draws ~25-42mA)
PSU_BEEP_INTERVAL_S  = 1.5     # Periodic PSU warning beep interval while MOSFET is ON (seconds)

# Shunt Resistor Conversion Ratio (500A / 50mV => 10.0 A per 1 mV)
SHUNT_RATIO_A_PER_MV = 10.0

# Supported Lab Oscilloscope Families (Keysight InfiniiVision MSO6104A / DSOX2024A)
SCOPE_PROFILES = {
    "Keysight InfiniiVision (MSO6104A / DSOX2024A)": {
        "driver": "keysight_inv",
        "short_name": "MSO6104A / DSOX2024A",
    },
}
DEFAULT_SCOPE_PROFILE = "Keysight InfiniiVision (MSO6104A / DSOX2024A)"


def get_scope_short_name(profile_name):
    prof = SCOPE_PROFILES.get(
        profile_name, SCOPE_PROFILES[DEFAULT_SCOPE_PROFILE]
    )
    return prof.get("short_name", "Oscilloscope")

# Keysight MSO6104A & Lab Oscilloscope Presets & Default GUI Config
SCOPE_CH1_PROBE      = 1
SCOPE_CH2_PROBE      = 1

SCOPE_CURRENT_PRESETS = {
    "Low Power Cell (< 100A)": 100.0,
    "Standard Li-Ion Cell (100A-300A)": 300.0,
    "High Power / Pack (> 300A)": 600.0,
}

SCOPE_PROBE_OPTIONS = [
    ("1X (Direct BNC Cable)", 1),
    ("10X (Standard Scope Probe)", 10),
    ("100X (High-Voltage Probe)", 100),
]

SCOPE_CH2_SCALE_OPTIONS = [
    ("5mV/div", 0.005),
    ("10mV/div", 0.01),
    ("20mV/div", 0.02),
    ("50mV/div", 0.05),
    ("100mV/div", 0.1),
]

SCOPE_TIMEBASE_OPTIONS = [
    ("10ms/div", 0.01),
    ("20ms/div", 0.02),
    ("50ms/div", 0.05),
    ("100ms/div", 0.1),
    ("200ms/div", 0.2),
]

# Editable presets for the Configure Oscilloscope dialog (custom text entry also allowed)
SCOPE_TIMEBASE_PRESETS = [
    "100us/div", "500us/div", "1ms/div", "2ms/div", "5ms/div",
    "10ms/div", "20ms/div", "50ms/div", "100ms/div",
]
SCOPE_VSCALE_PRESETS = [
    "5mV/div", "10mV/div", "20mV/div", "50mV/div", "100mV/div",
    "500mV/div", "1V/div", "2V/div", "5V/div",
]
SCOPE_TRIGGER_SLOPES = {"Falling": "NEGative", "Rising": "POSitive"}
SCOPE_TIMEBASE_LIMITS_S = (5e-9, 50.0)
SCOPE_CHANNEL_COUNT = 4
SCOPE_CHANNEL_ROLES = {1: "Cell Voltage", 2: "Shunt Current", 3: "Auxiliary", 4: "Auxiliary"}
# Vertical offset (in divisions) applied per Channel so the expected signal sits inside the 8-div screen
SCOPE_CHANNEL_OFFSET_DIV = {1: 2.0, 2: 2.5, 3: 0.0, 4: 0.0}
SCOPE_SETTINGS_FILE = os.path.join(BASE_DIR, "scope_settings.json")

_TIME_UNITS = {"ns": 1e-9, "us": 1e-6, "µs": 1e-6, "ms": 1e-3, "s": 1.0}
_VOLT_UNITS = {"uv": 1e-6, "µv": 1e-6, "mv": 1e-3, "v": 1.0}
_SCALE_RE = re.compile(
    r"^\s*([0-9]*\.?[0-9]+(?:[eE][-+]?\d+)?)\s*([a-zA-Zµ]*)\s*(?:/\s*div)?\s*$"
)


_SIGNED_TIME_RE = re.compile(
    r"^\s*([-+]?[0-9]*\.?[0-9]+(?:[eE][-+]?\d+)?)\s*([a-zA-Zµ]*)\s*$"
)
SCOPE_BW_LIMIT_OPTIONS = ["Off", "20 MHz"]
SCOPE_ACQUIRE_MODES = {"Normal": "NORM", "High Res": "HRES"}


def parse_time_offset_s(text):
    """Parse signed Trigger Position ('-150ms', '0ms', '50ms', '250us', '-0.05') into seconds."""
    m = _SIGNED_TIME_RE.match(str(text or ""))
    if not m:
        raise ValueError(f"Invalid Trigger Position '{text}'. Use e.g. -150ms, 0ms, 50ms or 0.")
    unit = m.group(2).strip()
    if unit and unit not in _TIME_UNITS:
        raise ValueError(f"Unknown time unit '{unit}' in '{text}'. Use ns, us, ms or s.")
    return float(m.group(1)) * _TIME_UNITS.get(unit, 1.0)


def format_time_offset(sec):
    """Format Trigger Position seconds into a compact string like '0ms', '-150ms', '50us'."""
    sec = float(sec)
    if abs(sec) < 1e-12:
        return "0ms"
    sign = "-" if sec < 0 else ""
    a = abs(sec)
    for unit, mult in (("s", 1.0), ("ms", 1e-3), ("us", 1e-6), ("ns", 1e-9)):
        if a >= mult * 0.9999:
            return f"{sign}{round(a / mult, 6):g}{unit}"
    return f"{sec:g}s"


def parse_timebase_s(text):
    """Parse '15ms/div', '250us/div', '1s/div' or plain seconds ('0.005') into seconds/div."""
    m = _SCALE_RE.match(str(text or ""))
    if not m:
        raise ValueError(f"Invalid Horizontal Scale '{text}'. Use e.g. 15ms/div, 250us/div or 0.005.")
    unit = m.group(2).strip()
    if unit and unit not in _TIME_UNITS:
        raise ValueError(f"Unknown time unit '{unit}' in '{text}'. Use ns, us, ms or s.")
    val = float(m.group(1)) * _TIME_UNITS.get(unit, 1.0)
    if val <= 0.0:
        raise ValueError(f"Horizontal Scale must be greater than zero (got '{text}').")
    return val


def parse_volts_per_div(text):
    """Parse '15mV/div', '1.5V/div' or plain volts ('0.01') into V/div."""
    m = _SCALE_RE.match(str(text or ""))
    if not m:
        raise ValueError(f"Invalid Vertical Scale '{text}'. Use e.g. 15mV/div, 1.5V/div or 0.01.")
    unit = m.group(2).strip().lower()
    if unit and unit not in _VOLT_UNITS:
        raise ValueError(f"Unknown voltage unit '{unit}' in '{text}'. Use mV or V.")
    val = float(m.group(1)) * _VOLT_UNITS.get(unit, 1.0)
    if val <= 0.0:
        raise ValueError(f"Vertical Scale must be greater than zero (got '{text}').")
    return val


def format_timebase(sec):
    sec = float(sec)
    for unit, mult in (("s", 1.0), ("ms", 1e-3), ("us", 1e-6), ("ns", 1e-9)):
        if sec >= mult * 0.9999:
            return f"{round(sec / mult, 6):g}{unit}/div"
    return f"{sec:g}"


def format_volts_per_div(volts):
    volts = float(volts)
    if volts >= 0.9999:
        return f"{round(volts, 6):g}V/div"
    return f"{round(volts * 1000.0, 6):g}mV/div"


def get_scope_probe_limits(probe):
    """Allowed Keysight InfiniiVision V/div range for a given probe attenuation."""
    return (0.02, 50.0) if float(probe) >= 10 else (0.002, 5.0)


def get_channel_visible_window(ch_num, scale_v, offset_v=None):
    """Return (low_v, high_v) visible on screen (offset +/- 4 div) for a Channel."""
    if offset_v is not None:
        offset = float(offset_v)
    else:
        offset = float(scale_v) * SCOPE_CHANNEL_OFFSET_DIV.get(int(ch_num), 0.0)
    return offset - 4.0 * float(scale_v), offset + 4.0 * float(scale_v)


def validate_trigger_level(level_v, ch_num, scale_v, offset_v=None):
    """Return (ok, message) checking the trigger level lies inside the trigger Channel's visible span."""
    try:
        lvl = float(level_v)
    except (TypeError, ValueError):
        return False, f"Trigger Level '{level_v}' is not numeric."
    lo, hi = get_channel_visible_window(ch_num, scale_v, offset_v=offset_v)
    if not (lo <= lvl <= hi):
        return False, (
            f"Trigger Level {lvl:g} V is outside CH{ch_num} visible span "
            f"({lo:.3g} V to {hi:.3g} V at {format_volts_per_div(scale_v)}). The trigger would be missed."
        )
    return True, "OK"


def compute_auto_ch2_scale_v(max_expected_a, shunt_ratio=SHUNT_RATIO_A_PER_MV):
    """Auto-calculate CH2 V/div from expected peak current and shunt ratio (~3.5 div headroom)."""
    ratio = max(0.001, float(shunt_ratio))
    peak_v = (float(max_expected_a) / ratio) / 1000.0
    raw_scale = peak_v / 3.5
    steps = [val for _, val in SCOPE_CH2_SCALE_OPTIONS]
    for s in steps:
        if s >= raw_scale:
            return s
    return steps[-1]


DEFAULT_SCOPE_CONFIG = {
    "preset_name": "Standard Li-Ion Cell (100A-300A)",
    "ch1_probe": 1,
    "ch2_probe": 1,
    "advanced_manual": False,
    "ch2_scale_v": 0.01,
    "timebase_s": 0.05,
    "trigger_position_s": 0.0,
    "acquisition_mode": "Normal",
    "trigger_auto": False,
    "trigger_manual_v": 3.0,
    # User-customizable Channel table (applied to Active Channels only)
    "channels": [
        {"ch": 1, "active": True, "probe": 1, "scale_v": 1.0, "bw_limit": "Off", "offset_v": 0.0},
        {"ch": 2, "active": True, "probe": 1, "scale_v": 0.01, "bw_limit": "Off", "offset_v": 0.0},
        {"ch": 3, "active": False, "probe": 1, "scale_v": 1.0, "bw_limit": "Off", "offset_v": 0.0},
        {"ch": 4, "active": False, "probe": 1, "scale_v": 1.0, "bw_limit": "Off", "offset_v": 0.0},
    ],
    "trigger_source": 1,
    "trigger_slope": "Falling",
    "trigger_level_v": 3.15,
}


def normalize_scope_config(cfg=None):
    """Merge a (possibly legacy) scope config with defaults and guarantee a 4-Channel table."""
    out = dict(DEFAULT_SCOPE_CONFIG)
    if cfg:
        out.update(cfg)
    by_ch = {int(c.get("ch", 0)): dict(c) for c in (out.get("channels") or []) if isinstance(c, dict)}
    chans = []
    for d in DEFAULT_SCOPE_CONFIG["channels"]:
        n = d["ch"]
        c = dict(d)
        c.update(by_ch.get(n, {}))
        if n not in by_ch and n in (1, 2):
            # Legacy config without Channel table: carry over probe values
            c["probe"] = int(out.get(f"ch{n}_probe", c["probe"]))
            if n == 2:
                c["scale_v"] = float(out.get("ch2_scale_v", c["scale_v"]))
        c["ch"] = n
        c["active"] = bool(c.get("active", False))
        c["probe"] = int(c.get("probe", 1))
        c["scale_v"] = float(c.get("scale_v", 1.0))
        raw_bw = c.get("bw_limit", "Off")
        c["bw_limit"] = "20 MHz" if (raw_bw is True or str(raw_bw).strip().upper() in ("1", "ON", "20 MHZ", "20MHZ")) else "Off"
        c["offset_v"] = float(c.get("offset_v", 0.0))
        chans.append(c)
    out["channels"] = chans
    out["ch1_probe"] = chans[0]["probe"]
    out["ch2_probe"] = chans[1]["probe"]
    out["ch2_scale_v"] = chans[1]["scale_v"]
    out["timebase_s"] = float(out.get("timebase_s", 0.05))
    out["trigger_position_s"] = float(out.get("trigger_position_s", 0.0))
    raw_acq = str(out.get("acquisition_mode", "Normal")).strip().upper()
    out["acquisition_mode"] = "High Res" if raw_acq in ("HRES", "HIGH RES", "HIGHRES", "HRESOLUTION") else "Normal"
    out["trigger_source"] = int(out.get("trigger_source", 1))
    if out.get("trigger_slope") not in SCOPE_TRIGGER_SLOPES:
        out["trigger_slope"] = "Falling"
    out["trigger_level_v"] = float(out.get("trigger_level_v", out.get("trigger_manual_v", 3.0)))
    return out


def get_active_scope_channels(cfg):
    """Return the sorted list of Active Channel numbers in a scope config."""
    return [c["ch"] for c in normalize_scope_config(cfg)["channels"] if c["active"]]


def validate_scope_config(cfg):
    """Return a list of human-readable validation errors (empty list means the config is valid)."""
    c = normalize_scope_config(cfg)
    errs = []
    lo_t, hi_t = SCOPE_TIMEBASE_LIMITS_S
    if not (lo_t <= c["timebase_s"] <= hi_t):
        errs.append(
            f"Horizontal Scale {format_timebase(c['timebase_s'])} is outside the allowed range "
            f"({lo_t:g} to {hi_t:g} s/div)."
        )
    active = [ch for ch in c["channels"] if ch["active"]]
    if not active:
        errs.append("At least one Channel must be marked Active.")
    for ch in active:
        lo, hi = get_scope_probe_limits(ch["probe"])
        if not (lo <= ch["scale_v"] <= hi):
            errs.append(
                f"CH{ch['ch']} Vertical Scale {format_volts_per_div(ch['scale_v'])} is outside the allowed range "
                f"for a {ch['probe']}X probe ({format_volts_per_div(lo)} to {format_volts_per_div(hi)})."
            )
    src = next((ch for ch in active if ch["ch"] == c["trigger_source"]), None)
    if src is None:
        errs.append(f"Trigger Source CH{c['trigger_source']} is not an Active Channel.")
    elif not c.get("trigger_auto", False):
        ok, msg = validate_trigger_level(
            c["trigger_level_v"], src["ch"], src["scale_v"], offset_v=src.get("offset_v", 0.0)
        )
        if not ok:
            errs.append(msg)
    return errs


def load_scope_config(path=None):
    """Load persisted scope settings JSON (falls back to defaults on missing/corrupt file)."""
    fp = path or SCOPE_SETTINGS_FILE
    try:
        with open(fp, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            return normalize_scope_config(data)
    except FileNotFoundError:
        pass
    except Exception as exc:
        logging.getLogger(__name__).warning("Failed to load scope settings '%s': %s", fp, exc)
    return normalize_scope_config()


def save_scope_config(cfg, path=None):
    """Persist scope settings JSON; returns True on success."""
    fp = path or SCOPE_SETTINGS_FILE
    try:
        data = normalize_scope_config(cfg)
        data.pop("scope_gpib", None)
        with open(fp, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
        return True
    except Exception as exc:
        logging.getLogger(__name__).warning("Failed to save scope settings '%s': %s", fp, exc)
        return False


# Local User Settings Persistence (non-sensitive hardware & UI preferences only)
APP_SETTINGS_FILE = os.path.join(BASE_DIR, "settings.json")
APP_SETTINGS_ALLOWED_KEYS = frozenset({
    "use_chamber",
    "chamber_gpib",
    "psu_profile",
    "psu_channel",
    "psu_gpib",
    "inj_psu_profile",
    "inj_psu_channel",
    "inj_psu_gpib",
    "datalogger_profile",
    "gp10_ip",
    "gp10_port",
    "auto_config_dl",
    "use_scope",
    "scope_profile",
    "scope_gpib",
    "core_channels",
    "extra_channels",
    "operator",
    "return_chamber_ambient",
    "log_dir",
})


def load_app_settings(path=None) -> dict:
    """Load non-sensitive user preferences from settings.json; falls back to {} on missing/corrupt file."""
    fp = path or APP_SETTINGS_FILE
    try:
        with open(fp, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            return {k: v for k, v in data.items() if k in APP_SETTINGS_ALLOWED_KEYS}
    except FileNotFoundError:
        pass
    except Exception as exc:
        logging.getLogger(__name__).warning("Failed to load app settings '%s': %s", fp, exc)
    return {}


def save_app_settings(settings_dict, path=None) -> bool:
    """Persist non-sensitive user preferences to settings.json (never stores Admin or Dry-Run state)."""
    fp = path or APP_SETTINGS_FILE
    try:
        clean = {k: v for k, v in dict(settings_dict).items() if k in APP_SETTINGS_ALLOWED_KEYS}
        with open(fp, "w", encoding="utf-8") as f:
            json.dump(clean, f, indent=2)
        return True
    except Exception as exc:
        logging.getLogger(__name__).warning("Failed to save app settings '%s': %s", fp, exc)
        return False


# Temperature Profiles & Safety Thresholds per IEC 60079-11
MIN_TEST_TEMP_C      = -40.0   # Minimum allowed chamber/test temperature (°C)
MAX_TEST_TEMP_C      = 80.0    # Maximum allowed chamber/test temperature (°C)
TEMP_PRESET_CUSTOM   = "Custom"

TEMP_PRESETS = {
    "High (60.0 °C)": 60.0,
    "Normal (23.0 °C)": 23.0,
    "Cold (-20.0 °C)": -20.0,
    "Cold (-17.0 °C)": -17.0,
}


def validate_test_temp(value) -> float:
    """Parse and enforce the -40.0°C to 80.0°C chamber/test temperature safety range."""
    if value is None or isinstance(value, bool):
        raise ValueError(
            f"Test temperature must be a number between {MIN_TEST_TEMP_C:.1f}°C and {MAX_TEST_TEMP_C:.1f}°C."
        )
    if isinstance(value, str):
        raw = value.strip()
        if not raw:
            raise ValueError(
                f"Custom test temperature cannot be empty. Allowed range: {MIN_TEST_TEMP_C:.1f}°C to {MAX_TEST_TEMP_C:.1f}°C."
            )
        value = raw
    try:
        temp_c = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(
            f"Test temperature must be numeric ({MIN_TEST_TEMP_C:.1f}°C to {MAX_TEST_TEMP_C:.1f}°C)."
        ) from exc
    if not math.isfinite(temp_c):
        raise ValueError(
            f"Test temperature must be a finite number ({MIN_TEST_TEMP_C:.1f}°C to {MAX_TEST_TEMP_C:.1f}°C)."
        )
    if not (MIN_TEST_TEMP_C <= temp_c <= MAX_TEST_TEMP_C):
        raise ValueError(
            f"Test temperature {temp_c:g}°C is outside the allowed safety range "
            f"({MIN_TEST_TEMP_C:.1f}°C to {MAX_TEST_TEMP_C:.1f}°C)."
        )
    return temp_c


def format_temp_tag(temp_c: float) -> str:
    """Format a validated temperature into a filename-safe tag (e.g. 60C, -35C, 25p5C)."""
    val = float(temp_c)
    if val.is_integer():
        return f"{int(val)}C"
    return f"{val:g}C".replace(".", "p")

DEFAULT_SOAK_MIN          = 35.0    # soaking window: 30 to 45 minutes
DEFAULT_PRE_SHORT_DELAY_S = 5.0     # Safe baseline logging buffer (seconds) before firing MOSFET
DEFAULT_SHORT_DURATION_MIN = 2.0    # Default SHORT_CIRCUIT active duration (minutes)
MIN_SHORT_DURATION_MIN     = 0.1    # Minimum allowed SHORT_CIRCUIT active duration (6 seconds)
MAX_SHORT_DURATION_MIN     = 120.0  # Maximum allowed SHORT_CIRCUIT active duration (2 hours)
DEFAULT_SHORT_DURATION_S   = DEFAULT_SHORT_DURATION_MIN * 60.0  # 120.0 seconds
WARN_CELL_TEMP_C     = 75.0    # Caution: do not approach cell when > 75°C
MAX_SAFE_TEMP_C      = 130.0   # Fail criterion: cell temperature > 130°C
STOP_VOLTAGE_V       = 0.10    # End condition: cell voltage falls < 0.1V
STOP_TEMP_OFFSET_C   = 10.0    # End condition: cell temp <= (target temp + 10°C)
PASS_DEBOUNCE_SEC      = 5.0     # Continuous compliance duration required before declaring PASS
MAX_SHORT_SEC          = MAX_SHORT_DURATION_MIN * 60.0  # Maximum test duration (2 hours)
MAX_CONSECUTIVE_COMM_ERRORS = 3  # Watchdog: abort & force MOSFET OFF after N consecutive datalogger read failures
EARLY_CURRENT_DROP_WINDOW_S = 3.0   # Fail window: sudden current collapse within < 3.0s of MOSFET ON
EARLY_CURRENT_DROP_MIN_A    = 5.0   # Current below this threshold within < 3.0s counts as collapse/open-circuit
EARLY_CURRENT_DROP_RATIO    = 0.20  # Dropping to <= 20% of initial peak (>= 80% drop) within < 3.0s triggers FAIL
ABORT_ON_EARLY_CURRENT_DROP = False # Keep logging/scope capture active while flagging FAIL (set True for instant PSU OFF)


def validate_short_duration_min(value) -> float:
    """Parse and enforce the 0.1 to 120.0 min active short-circuit duration range."""
    if value is None or isinstance(value, bool):
        raise ValueError(
            f"Short Duration must be a number between {MIN_SHORT_DURATION_MIN:g} and {MAX_SHORT_DURATION_MIN:g} min."
        )
    if isinstance(value, str):
        raw = value.strip()
        if not raw:
            raise ValueError(
                f"Short Duration cannot be empty. Allowed range: {MIN_SHORT_DURATION_MIN:g} to {MAX_SHORT_DURATION_MIN:g} min."
            )
        value = raw
    try:
        dur_min = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(
            f"Short Duration must be numeric ({MIN_SHORT_DURATION_MIN:g} to {MAX_SHORT_DURATION_MIN:g} min)."
        ) from exc
    if not math.isfinite(dur_min):
        raise ValueError(
            f"Short Duration must be a finite number ({MIN_SHORT_DURATION_MIN:g} to {MAX_SHORT_DURATION_MIN:g} min)."
        )
    if not (MIN_SHORT_DURATION_MIN <= dur_min <= MAX_SHORT_DURATION_MIN):
        raise ValueError(
            f"Short Duration {dur_min:g} min is outside the allowed range "
            f"({MIN_SHORT_DURATION_MIN:g} to {MAX_SHORT_DURATION_MIN:g} min)."
        )
    return dur_min

# Automated Loop Resistance Verification (< 3.0 mOhm) Settings
RESISTANCE_SUBFOLDER        = LOG_SUBFOLDER_VERIFY_RES
DEFAULT_INJ_CURRENT_A       = 10.0
MIN_INJ_CURRENT_A           = 1.0
MAX_INJ_CURRENT_A           = 50.0
DEFAULT_INJ_VOLT_LIMIT_V    = 2.0
MIN_INJ_VOLT_LIMIT_V        = 0.5
MAX_INJ_VOLT_LIMIT_V        = 5.0
MAX_LOOP_RESISTANCE_MOHM    = 3.0
MIN_DETECTED_INJ_CURRENT_A  = 1.0
VERIFY_RES_SAMPLES          = 30
VERIFY_RES_WARMUP_S         = 5.0
VERIFY_RES_DURATION_S       = 30.0
DEFAULT_DUMMY_CELL_OCV_V    = 4.2
DEFAULT_DUMMY_CELL_CURR_A   = 15.0

# Admin Authentication SHA-256 Digests (Simulation Mode Gate)
ADMIN_ID_HASH               = "8c6976e5b5410415bde908bd4dee15dfb167a9c873fc4bb8a81f6f2ab448a918"
ADMIN_PASS_HASH             = "03ac674216f3e15c761ee1a5e255f067953623c8b388b4459e13f978d7c846f4"
