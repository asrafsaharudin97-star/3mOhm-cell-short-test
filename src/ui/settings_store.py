# =====================================================================
# FILE: ui/settings_store.py
# Local settings.json Persistence Helpers (Non-Sensitive Preferences)
# =====================================================================
from src import config
from src.drivers.visa_utils import sanitize_visa_address


def _persisted_visa(app, var):
    cur = sanitize_visa_address(var.get())
    last_map = getattr(app, "_last_valid_visa", None)
    if cur:
        if isinstance(last_map, dict):
            last_map[id(var)] = cur
        return cur
    if isinstance(last_map, dict):
        return last_map.get(id(var), "")
    return ""


def collect_persisted_settings(app):
    return {
        "use_chamber": bool(app.var_use_chamber.get()),
        "chamber_gpib": _persisted_visa(app, app.var_ch_gpib),
        "psu_profile": app.var_psu_profile.get(),
        "psu_channel": str(app.var_psu_ch.get()),
        "psu_gpib": _persisted_visa(app, app.var_psu_gpib),
        "inj_psu_profile": app.var_inj_psu_profile.get(),
        "inj_psu_channel": str(app.var_inj_psu_ch.get()),
        "inj_psu_gpib": _persisted_visa(app, app.var_inj_psu_gpib),
        "datalogger_profile": app.var_dl_profile.get(),
        "gp10_ip": app.var_gp10_ip.get().strip(),
        "gp10_port": app.var_gp10_port.get().strip(),
        "auto_config_dl": bool(app.var_auto_cfg_gp10.get()),
        "use_scope": bool(app.var_use_scope.get()),
        "scope_auto_capture": bool(getattr(app, "var_scope_auto_capture", None).get())
        if getattr(app, "var_scope_auto_capture", None) is not None else True,
        "scope_profile": app.var_scope_profile.get(),
        "scope_gpib": _persisted_visa(app, app.var_sc_gpib),
        "core_channels": [dict(c) for c in app.gp10_core_channels],
        "extra_channels": [dict(c) for c in app.gp10_extra_channels],
        "operator": app.var_operator.get().strip(),
        "return_chamber_ambient": bool(app.var_return_ambient.get()),
        "turn_off_chamber_after_test": (
            bool(app.var_turn_off_chamber.get())
            if hasattr(app, "var_turn_off_chamber")
            else False
        ),
        "log_dir": app.var_log_dir.get().strip(),
        "report_format": (
            app.var_report_format.get().strip().lower()
            if hasattr(app, "var_report_format")
            else "xlsx"
        ),
        "chamber_custom_ramp_enabled": (
            bool(app.var_custom_ramp_enabled.get())
            if hasattr(app, "var_custom_ramp_enabled")
            else False
        ),
        "chamber_ramp_hours": (
            int(app.var_ramp_hours.get())
            if hasattr(app, "var_ramp_hours")
            else 0
        ),
        "chamber_ramp_minutes": (
            int(app.var_ramp_minutes.get())
            if hasattr(app, "var_ramp_minutes")
            else 30
        ),
    }


def save_persisted_settings(app, path=None):
    return config.save_app_settings(collect_persisted_settings(app), path=path or app._settings_path)


def load_persisted_settings(app, path=None):
    data = config.load_app_settings(path=path or app._settings_path)
    if not data:
        return
    str_map = [
        ("chamber_gpib", app.var_ch_gpib),
        ("psu_gpib", app.var_psu_gpib),
        ("psu_channel", app.var_psu_ch),
        ("inj_psu_gpib", app.var_inj_psu_gpib),
        ("inj_psu_channel", app.var_inj_psu_ch),
        ("gp10_ip", app.var_gp10_ip),
        ("gp10_port", app.var_gp10_port),
        ("scope_gpib", app.var_sc_gpib),
        ("operator", app.var_operator),
        ("log_dir", app.var_log_dir),
    ]
    visa_keys = {"chamber_gpib", "psu_gpib", "inj_psu_gpib", "scope_gpib"}
    for key, var in str_map:
        if key in data and isinstance(data[key], str):
            val = sanitize_visa_address(data[key]) if key in visa_keys else data[key]
            if key not in visa_keys or val:
                var.set(val)
                if key in visa_keys and hasattr(app, "_last_valid_visa"):
                    app._last_valid_visa[id(var)] = val
    if "psu_profile" in data:
        psu_p = data["psu_profile"]
        app.var_psu_profile.set(psu_p if psu_p in config.PSU_PROFILES else config.DEFAULT_PSU_PROFILE)
    if "inj_psu_profile" in data:
        inj_p = data["inj_psu_profile"]
        app.var_inj_psu_profile.set(inj_p if inj_p in config.PSU_PROFILES else config.DEFAULT_PSU_PROFILE)
    if "datalogger_profile" in data:
        dl_p = data["datalogger_profile"]
        app.var_dl_profile.set(dl_p if dl_p in config.DATALOGGER_PROFILES else config.DEFAULT_DATALOGGER_PROFILE)
    if "scope_profile" in data:
        sc_p = data["scope_profile"]
        app.var_scope_profile.set(sc_p if sc_p in config.SCOPE_PROFILES else config.DEFAULT_SCOPE_PROFILE)
    if isinstance(data.get("use_chamber"), bool):
        app.var_use_chamber.set(data["use_chamber"])
    if isinstance(data.get("auto_config_dl"), bool):
        app.var_auto_cfg_gp10.set(data["auto_config_dl"])
    if isinstance(data.get("use_scope"), bool):
        app.var_use_scope.set(data["use_scope"])
    if isinstance(data.get("scope_auto_capture"), bool) and hasattr(app, "var_scope_auto_capture"):
        app.var_scope_auto_capture.set(data["scope_auto_capture"])
        if hasattr(app, "_update_scope_auto_btn_style"):
            app._update_scope_auto_btn_style()
    if isinstance(data.get("return_chamber_ambient"), bool):
        app.var_return_ambient.set(data["return_chamber_ambient"])
    if isinstance(data.get("turn_off_chamber_after_test"), bool) and hasattr(app, "var_turn_off_chamber"):
        app.var_turn_off_chamber.set(data["turn_off_chamber_after_test"])
    # Enforce mutual exclusivity on load: if both are True in an old config, prefer Return to 23C
    if app.var_return_ambient.get() and hasattr(app, "var_turn_off_chamber") and app.var_turn_off_chamber.get():
        app.var_turn_off_chamber.set(False)
    if isinstance(data.get("core_channels"), list) and len(data["core_channels"]) == len(config.DEFAULT_GP10_CORE_CHANNELS):
        app.gp10_core_channels = [dict(c) for c in data["core_channels"] if isinstance(c, dict)]
    if isinstance(data.get("extra_channels"), list):
        app.gp10_extra_channels = [dict(c) for c in data["extra_channels"] if isinstance(c, dict)]
    if isinstance(data.get("report_format"), str) and hasattr(app, "var_report_format"):
        rf = data["report_format"].strip().lower()
        app.var_report_format.set("txt" if rf == "txt" else "xlsx")
        if hasattr(app, "_update_report_format_btn_style"):
            app._update_report_format_btn_style()
    if isinstance(data.get("chamber_custom_ramp_enabled"), bool) and hasattr(app, "var_custom_ramp_enabled"):
        app.var_custom_ramp_enabled.set(data["chamber_custom_ramp_enabled"])
    if isinstance(data.get("chamber_ramp_hours"), (int, float)) and hasattr(app, "var_ramp_hours"):
        app.var_ramp_hours.set(max(0, min(48, int(data["chamber_ramp_hours"]))))
    if isinstance(data.get("chamber_ramp_minutes"), (int, float)) and hasattr(app, "var_ramp_minutes"):
        app.var_ramp_minutes.set(max(0, min(59, int(data["chamber_ramp_minutes"]))))
    app._on_toggle_chamber()
    app._on_toggle_scope()

