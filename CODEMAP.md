# CODEMAP — 3mOhm Cell Short Circuit Test Automation

## Response Language Rule & Workspace Instructions
- **Always read `CODEMAP.md` first** before searching or editing Python files.
- **Keep all source code, GUI text, log messages, and code comments strictly in English.**
- **Final replies in Bahasa Melayu**: Every time you finish a task, bug fix, or code edit, ALWAYS write your final explanation and summary of changes to the user in clear, natural **Bahasa Melayu** (keep technical terms like GPIB, MOSFET, `main_gui.py`, or variable/function names in English).

---

This document is a fast-lookup technical map of the 5-file modular codebase for AI agents and developers.

---

## 1. Project Overview & 5-File Architecture

The application automates the **3mOhm External Cell Short Circuit Test (IEC 60079-11)** using a strict 5-file modular architecture that separates configuration, hardware drivers (simulated and real), test state machine, and Tkinter/Matplotlib GUI.

```text
+-----------------------------------------------------------------------+
|  main_gui.py  (Block 4: Tkinter + Matplotlib UI & Thread Controller)  |
|   - Collects user params, toggles optional Chamber/Scope, runs        |
|     Auto-Detect & Test threads, polls queue.Queue every 200ms         |
+---------------------------+-------------------------------------------+
                            | spawns worker thread + passes params dict
                            v
+-----------------------------------------------------------------------+
|  src/core/test_engine.py  (Block 3: AutomationEngine State Machine)   |
|   - Runs 5-step sequence, exports .xlsx, enforces safety      |
|   - Sends ("LOG" | "STATUS" | "DATA" | "DONE") to msg_queue           |
+--------------------+---------------------------------+----------------+
                     | Simulation mode                 | Real mode
                     v                                 v
+-----------------------------------+   +-------------------------------+
| src/drivers/hardware_sim.py (2A)  |   | src/drivers/hardware_real.py (2B) |
| - SimulatedHardware               |   | - RealHardware                |
| - auto_detect_simulated()         |   | - auto_detect_real_equipment()|
+--------------------+--------------+   +--------------+----------------+
                     |                                 |
                     +----------------+----------------+
                                      v
+-----------------------------------------------------------------------+
|  src/config.py  (Block 1: Constants, Default Addresses, Limits)       |
+-----------------------------------------------------------------------+
```

---

## 2. File-by-File Breakdown

### `src/config.py` (Block 1 — Configuration & Safety Constants)
- **Responsibilities**: Single source of truth for default paths, instrument addresses, GP10 channel mapping, MOSFET limits, shunt ratio, temperature presets, and thresholds.
- **Key Constants**:
  - `MODE_SIMULATION = "SIMULATION (Dry Test)"`, `MODE_REAL_TEST = "CELL/BATTERY SHORT TEST"`, `MODE_HW_DRY_RUN = "HARDWARE DRY-RUN (PSU DUMMY CELL)"` (exclusively an Admin-gated `Mode:` dropdown option, with no top-bar toggle; hidden when logged out and auto-reset to `MODE_REAL_TEST` on Admin logout), `MODE_VERIFY_RES_REAL = "VERIFY RESISTANCE (< 3mOhm)"` (real hardware only), `OPERATION_MODES`, `is_verify_resistance_mode()`, `is_real_hardware_mode()`
  - `DEFAULT_LOG_DIR = os.path.join(BASE_DIR, "test_logs")` (`.exe`-friendly `BASE_DIR`), `LOG_SUBFOLDER_SHORT_TEST = "cell_short_test"`, `LOG_SUBFOLDER_VERIFY_RES = "verify_internal_resistance"` (aliased by `RESISTANCE_SUBFOLDER`), `LOG_SUBFOLDER_SCOPE = "oscilloscope"`, `LOG_SUBFOLDER_SIMULATION = "simulation"`, and `get_log_output_dir(base_log_dir, mode_str, is_scope=False)`
  - `DEFAULT_CHAMBER_GPIB = "GPIB0::1::INSTR"` (Espec PDL-3J)
  - `DEFAULT_PSU_GPIB = "GPIB0::5::INSTR"` (MOSFET Gate PSU), `DEFAULT_INJ_PSU_GPIB = "GPIB0::6::INSTR"` (Injection PSU)
  - `DEFAULT_INJ_CURRENT_A = 10.0` (`1.0`–`50.0`), `DEFAULT_INJ_VOLT_LIMIT_V = 2.0` (`0.5`–`5.0`), `MAX_LOOP_RESISTANCE_MOHM = 3.0`, `MIN_DETECTED_INJ_CURRENT_A = 1.0`, `VERIFY_RES_SAMPLES = 10`
  - `PSU_PROFILES`, `DEFAULT_PSU_PROFILE`, `DEFAULT_PSU_CHANNEL = 1` (supports Standard SCPI Single, Dual SCPI `E3647A`/`E3648A`, HP Legacy Single `6032A`/`6033A`, and HP Legacy Multi-Ch `6621A`/`6624A`)
  - `DEFAULT_SCOPE_GPIB = "GPIB0::7::INSTR"` (Keysight MSO6104A, optional)
  - `DATALOGGER_PROFILES` & `DEFAULT_DATALOGGER_PROFILE = "Yokogawa GP10 / GP20 (SMARTDAC+)"` (with `short_name` and `get_datalogger_short_name()`; supports Yokogawa GP10/GP20 `34318` 4-digit and Yokogawa DX/FX1000 `34318` 3-digit)
  - `SCOPE_PROFILES` & `DEFAULT_SCOPE_PROFILE` (with `short_name` and `get_scope_short_name()` for dynamic GUI/popup/log labels)
  - `GP10_CH_CHAMBER_TEMP = "0001"` (Channel 1), `GP10_CH_CELL_TEMP = "0002"` (Channel 2), `GP10_CH_CELL_VOLT = "0003"` (Channel 3), `GP10_CH_SHUNT_MV = "0004"` (Channel 4)
  - `GP10_MODES = ["TC", "VOLT"]`, `GP10_TC_TYPES = ["J", "K", "T", "E", "N"]`, `DEFAULT_TC_TYPE = "J"`, `GP10_VOLT_RANGES = ["20mV", "60mV", "200mV", "1V", "2V", "6V", "20V", "50V", "100V"]`
  - `DEFAULT_GP10_CORE_CHANNELS` (4 required primary channels in Channel 1 -> Channel 4 order) & `DEFAULT_GP10_EXTRA_CHANNELS = []`
  - `MOSFET_DEFAULT_VOLT = 12.0`, `MOSFET_MIN_VOLT = 4.5`, `MOSFET_MAX_VOLT = 32.0`, `MOSFET_CURRENT_LIMIT = 0.10`
  - `SHUNT_RATIO_A_PER_MV = 10.0` (500A / 50mV shunt)
  - `TEMP_PRESETS`: High (`60.0 °C`), Normal (`23.0 °C`), Cold (`-20.0 °C`), Cold (`-17.0 °C`), plus `TEMP_PRESET_CUSTOM = "Custom"` strictly bounded by `MIN_TEST_TEMP_C = -40.0` to `MAX_TEST_TEMP_C = 80.0` via `validate_test_temp()` (enforced in GUI, `test_engine.py`, `hardware_real.py`, and `hardware_sim.py`) and `format_temp_tag()` for filename-safe tags
  - `DEFAULT_SOAK_MIN = 35.0`, `DEFAULT_PRE_SHORT_DELAY_S = 5.0`, `DEFAULT_SHORT_DURATION_MIN = 2.0` (`DEFAULT_SHORT_DURATION_S = 120.0`), bounded by `MIN_SHORT_DURATION_MIN = 0.1` to `MAX_SHORT_DURATION_MIN = 120.0` (`MAX_SHORT_SEC = 7200.0`) via `validate_short_duration_min()`, `WARN_CELL_TEMP_C = 75.0`, `MAX_SAFE_TEMP_C = 130.0`, `MAX_CONSECUTIVE_COMM_ERRORS = 3` (Comm-Loss Watchdog), `APP_SETTINGS_FILE` (`settings.json` non-sensitive persistence via `load_app_settings()`/`save_app_settings()`), `STOP_VOLTAGE_V = 0.10`, `STOP_TEMP_OFFSET_C = 10.0`, `PASS_DEBOUNCE_SEC = 5.0`
- **Reads/Writes**: Pure constants; imported by all other 4 modules.

### `src/drivers/hardware_sim.py` (Block 2A — Physics & Instrument Simulator)
- **`SimulatedHardware`**:
  - `__init__(self, shunt_ratio=config.SHUNT_RATIO_A_PER_MV)`: Initializes simulated chamber, cell thermal/electrical state, MOSFET state, and `inject_overheat` flag.
  - `connect(self, cfg, use_chamber=True, use_scope=False)`: Returns simulated connection status string and binds `core_channels`/`extra_channels` if provided.
  - `configure_gp10(self, core_channels, extra_channels)`: Stores active Primary + Extra channel map and returns confirmation string.
  - `set_chamber_temp(self, target_c)` / `stop_chamber(self)`: Controls simulated chamber target and run state.
  - `set_mosfet_psu(self, voltage, current_limit, turn_on)`: Engages short circuit only when `turn_on` is True and `voltage >= config.MOSFET_MIN_VOLT`.
  - `arm_scope(self)` / `read_scope_peak(self)`: Simulates MSO6104A single-shot capture (`v_min`, `i_peak`).
  - `step_physics(self, fast_forward=False)`: Models chamber ramping, exponential inrush current decay, voltage drop, Joule heating, convective cooling, and optional `inject_overheat` fault.
  - `read_gp10_data(self, fast_forward=False)`: Steps physics and returns 6-tuple `(cell_temp, chamber_temp, cell_volt, shunt_mv, current_a, extra_data_dict)`.
  - `close(self)`: Turns off MOSFET and chamber.
- **`auto_detect_simulated(gp10_port=config.DEFAULT_GP10_PORT)`**: Returns simulated Equipment detection results dict (`chamber`, `psu`, `gp10`, `scope`, `logs`).

### `src/drivers/hardware_real.py` + `src/drivers/` (Block 2B — Real Equipment Facade & Modular Adapters)
- **`hardware_real.py` (Facade)**: Contains `RealHardware` and re-exports `auto_detect_real_equipment` so all existing imports remain 100% compatible.
- **`drivers/visa_utils.py`**: `PYVISA_AVAILABLE`, `_visa_interface_tag()`, `_open_visa_resource()` (USB/USBTMC, GPIB, TCPIP, ASRL).
- **`drivers/datalogger.py`**: `_BaseTCPDatalogger` (persistent TCP + 1x auto-reconnect), `_BaseYokogawaDriver` (shared Yokogawa SR/FD0 driver differing only by `CH_DIGITS = 4` vs `3` and `MODEL_TAG`), `YokogawaGPDriver`, `YokogawaDXFXDriver`, `_create_datalogger_driver()`.
- **`drivers/oscilloscope.py`**: `_resolve_scope_params()`, `KeysightInfiniiVisionScope`, `_create_scope_driver()`.
- **`drivers/psu.py`**: `_BasePSUAdapter`, `SCPISinglePSU`, `SCPIDualPSU`, `HPLegacySinglePSU`, `HPLegacyMultiPSU`, `_create_psu_driver()`, `_match_psu_profile()`.
- **`drivers/autodetect.py`**: `_get_local_subnets()`, `_probe_tcp_port()`, `_drain_yokogawa_banner()`, `_identify_lan_datalogger()`, `auto_detect_real_equipment()`.

### `src/core/test_engine.py` + `src/core/resistance_engine.py` + `src/reporting/excel_report.py` (Block 3 — Automation State Machine & Excel Reporting)
- **`excel_report.py`**: Standalone Excel workbook generators `export_short_circuit_report()` (6-section `Summary`, left-aligned wrapped cells, green/red `Final Verdict` highlight, charts, and `Raw_Data`) and `export_resistance_report()`.
- **`resistance_engine.py`**: Standalone real-hardware-only 4-wire loop resistance verification routine (`run_resistance_sequence(engine, p)`) for `MODE_VERIFY_RES_REAL`, exported into `verify_internal_resistance/`.
- **`AutomationEngine` (`test_engine.py`)**:
  - `__init__(self, msg_queue, stop_event)`: Stores queue and `threading.Event` for stop control.
  - `update_params(new_params)` & `get_param(key)`: Thread-safely (`self._params_lock`) updates live test parameters changed during `PAUSE` (`target_temp`, `soak_min`, `pre_short_delay_s`, `mosfet_v`, `shunt_ratio`, `auto_cutoff`) and appends audit entries to `self.audit_notes` (exported to Excel `Summary` sheet).
  - `_log(text)`, `_status(text, bg, fg)`, `_data(elapsed_s, cell_t, amb_t, volt, curr_a, status_text, bg, fg)`: Pushes structured tuples to `msg_queue`.
  - `run_sequence(self, p)`: Orchestrates Step 1 connect/config and delegates phases to `_run_ramping()`, `_run_soaking()`, `_run_pre_short()`, and `_run_short_circuit()`, storing buffered rows as compact tuples while flushing `_recovery.csv` and exporting `.xlsx` in `finally:` into `cell_short_test/` (real) or `simulation/` (sim). Dispatches Verify Resistance (`MODE_VERIFY_RES_REAL`) to `run_resistance_sequence(p)` (real-hardware-only zero-arcing dual-PSU 4-wire check saved in `verify_internal_resistance/`).

### `main_gui.py` + `src/ui/` (Block 4 — Tkinter + Matplotlib GUI)
- **`ui/widgets.py`**: `ToolTip` hover tooltip (`wm_overrideredirect(True)`, 400ms delay, dynamic callable text, screen-edge clamping).
- **`ui/dialogs.py`** (Compatibility Facade) + modular submodules: `ui/dialog_scope.py` (`open_scope_setup_dialog`), `ui/dialog_datalogger.py` (`open_datalogger_setup_dialog`), `ui/dialog_safety.py` (`show_pretest_verification_dialog`, `show_resistance_verification_dialog`, `show_admin_login_dialog`), and `ui/dialog_chamber.py` (`open_chamber_diagnostic_dialog`), plus `get_operator_guide_text()`.
- **`ui/tabs.py`**: Embedded `About` and `Help / Guide` Notebook tab builders (`build_about_tab`, `build_help_tab`).
- **`ui/panel_builder.py`**: Main GUI layout builder (`build_main_ui(app)`) for the Notebook, scrollable left control panel (Sections 1–3 + pinned Section 4), and right telemetry/log monitor.
- **`ui/queue_handler.py`**: Main-thread `msg_queue` poller and message dispatcher (`poll_queue(app)`) handling `LOG`, `STATUS`, `SOAK_TIMER`, `DATA`, `DETECT_DONE`, `VERIFY_HW_DONE`, `GP10_CFG_DONE`, `SCOPE_CFG_DONE`, `CRITICAL_ALERT`, and `DONE`.
- **`ui/test_actions.py`**: Equipment verification, Section 3 parameter validation, and test launch handlers (`on_verify_equipment(app)`, `read_and_validate_test_params(app)`, `on_start(app)`).
- **`ui/settings_store.py`**: Local `settings.json` persistence helpers (`collect_persisted_settings`, `save_persisted_settings`, `load_persisted_settings`).
- **`ui/plotting.py`**: Matplotlib live telemetry plot initialization, downsampling, V/I legend, and throttled redraws (`init_plots`, `downsample`, `update_vi_legend`, `redraw_plots_if_due`).
- **`CellShortGUI` (`main_gui.py`)**:
  - Uses `_read_and_validate_test_params()` as single shared Section 3 numeric validator for both `on_start()` and `on_pause_resume()`.
  - `_build_ui(self)`: Left panel pins Section 4 (`Test Controls`) at bottom and places Sections 1–3 in a scrollable `Canvas` + `Scrollbar` (`<MouseWheel>`); Right panel shows status banner + `❓ Help / Guide` button (`on_open_help()`), 5 metric cards (including unified `TIMER`), tightened Matplotlib subplots (`8.0x4.6`), and a wide `ScrolledText` `System Event Log` (`height=6`) reserved at `side=tk.BOTTOM`.
  - `_make_badge()` / `_set_badge()`: Renders color-coded badges (`OK` green, `Not Found` red, `Scan...` yellow, `Disabled` grey).
  - `_on_toggle_chamber()` / `_on_toggle_scope()`: Enables/disables Chamber GPIB, Test Temp, Soak time, and Scope GPIB entries and updates badges.
  - `on_browse_folder()` / `on_open_logs_folder()`: Opens `filedialog.askdirectory` to update `var_log_dir`, or opens the latest run's log subfolder / `test_logs/` in File Explorer via `os.startfile()` (stays enabled while tests run). Also supports Operator/Battery Model/Remarks traceability, `Return Chamber to 23°C After Test`, `settings.json` persistence, and `_on_close()` safe exit confirmation.
  - `on_open_gp10_setup()` / `on_push_gp10_config()` / `_get_gp10_cfg()`: Opens the GP10 Channel Configuration dialog (`CH` IDs, TC type, voltage/shunt ranges) and pushes settings to GP10 in a background daemon thread (`("GP10_CFG_DONE", (ok, msg))`).
  - `on_auto_detect()`: Runs `auto_detect_simulated` or `auto_detect_real_equipment` in a daemon thread and posts `("DETECT_DONE", res)`.
  - `_show_pretest_verification_modal()` / `on_start()` / `on_stop()` / `on_sim_overheat()` / `on_close()`: Validates inputs (MOSFET `4.5V–32.0V`), enforces the upfront Mandatory Pre-Test Safety Verification modal (3 checkboxes + `CONFIRM & START TEST`, logging confirmation timestamp), spawns `AutomationEngine.run_sequence(params)` in a daemon thread with uninterrupted automatic transitions (`RAMPING` -> `SOAKING` -> `PRE_SHORT` -> MOSFET ON), and handles Emergency Stop.
  - `_poll_queue()`: Drains `msg_queue` every `200ms` on the main Tkinter thread, updates metric cards immediately, dynamically creates/updates `self.extra_lines` (on `ax_t` for TC or `ax_v` for VOLT) from `self.extra_hist` (refreshing legend only when new channels appear), throttles Matplotlib redraws to `<= 1` per `1.5s`, and downsamples display series when `> 2000` points.

---

## 3. Hardware Interface Contract

Both `SimulatedHardware` (`hardware_sim.py`) and `RealHardware` (`hardware_real.py`) must implement the exact same interface:

| Method | Signature | Behavior |
|---|---|---|
| `__init__` | `(self, shunt_ratio=config.SHUNT_RATIO_A_PER_MV)` | Stores shunt conversion ratio (`A/mV`). |
| `connect` | `(self, cfg, use_chamber=True, use_scope=False) -> str` | Connects enabled instruments; forces PSU `OUTP OFF`; returns status string. |
| `connect_resistance_mode` | `(self, cfg) -> str` | (`RealHardware` only) Connects MOSFET PSU, Injection PSU, and Datalogger; verifies both PSUs OFF; returns status string. |
| `configure_gp10` | `(self, core_channels, extra_channels) -> str` | Pushes/stores GP10 Primary + Extra channel & range settings (`SR` commands + `E0` ACK in real mode); returns confirmation string. |
| `set_chamber_temp` | `(self, target_c) -> None` | Sets chamber setpoint and starts constant mode (no-op if chamber disabled). |
| `stop_chamber` | `(self) -> None` | Puts chamber into standby / stops chamber. |
| `verify_psu_off` | `(self, retries=3) -> bool` | Sends `OUTP OFF`, waits `0.1s`, reads back `OUTP?` (`0`/`OFF`) with 3x reconnect-and-retry; returns `True` if verified OFF. |
| `set_mosfet_psu` | `(self, voltage, current_limit, turn_on, retries=3) -> bool` | Turns MOSFET SSR ON (`True`) or delegates to verified `verify_psu_off(retries)`. |
| `verify_injection_psu_off` | `(self, retries=3) -> bool` | Sends `OUTP OFF` to Injection PSU with 3x readback/reconnect retries; returns `True` if verified OFF. |
| `set_injection_psu` | `(self, volt_limit, current_a, turn_on, retries=3) -> bool` | Sets Injection PSU constant-current output ON (`True`) or delegates to verified `verify_injection_psu_off(retries)`. |
| `apply_scope_settings` / `configure_scope` | `(self, scope_cfg, initial_ocv=4.2, shunt_ratio=None) -> str` | Shared setup routine (used by `Test & Apply to Scope Now` and pre-test arming): applies custom Horizontal Scale, per-Channel Vertical Scale & probe to Active Channels only (`DISPlay OFF` for inactive), and Trigger Source/Slope/Level without `:SINGle` (persisted in `scope_settings.json`). |
| `arm_scope` | `(self, initial_ocv=4.2, scope_cfg=None, shunt_ratio=None) -> None` | Calls `configure_scope(...)`, sends `:CDIS` (Clear Display), and sends `:SINGle` right before MOSFET ON (no-op if scope disabled). |
| `read_scope_peak` | `(self) -> tuple[float \| str \| None, float \| str \| None]` | Returns `(v_min, i_peak)`, `("OVERFLOW", "OVERFLOW")` on Keysight clipping (`>1e30`), or `(None, None)`. |
| `verify_trigger_captured` | `(self) -> tuple[bool, str]` | Post-test verification (`*CLS` + `:OPER:COND?` RUN bit 3 == `0` with `3000ms` timeout & `inst.clear()` on `VI_ERROR_TMO`) executed only after PSU `OUTP OFF` is confirmed; fail-fast skips PNG/CSV if unresponsive. |
| `capture_screenshot` | `(self, save_path: str) -> bool` | Downloads `:DISPlay:DATA? PNG, SCReen, COLor` (or simulated Matplotlib PNG) to `test_logs/oscilloscope/` (real, direct sibling under `test_logs/`) or `test_logs/simulation/oscilloscope/` (sim) and verifies non-zero size (`> 1000` bytes). |
| `capture_waveform` | `(self, channels: list[int], save_csv_path: str) -> dict` | Downloads high-resolution (`RAW`/`MAX`) scaled `Time_s,Elapsed_s,CH1_Volt_V,CH2_Shunt_V,Current_A` CSV with clipping check (`0`/`255` rail) and returns `{"triggered", "peak_current_a", "min_voltage_v", "points", "clipped"}`. |
| `read_gp10_data` | `(self, fast_forward=False) -> tuple[float, float, float, float, float, dict]` | Returns `(cell_temp, chamber_temp, cell_volt, shunt_mv, current_a, extra_data_dict)`. |
| `verify_equipment` | `(self, cfg, use_chamber=True, use_scope=False, check_inj_psu=False) -> dict` | Non-destructive self-test (forces PSUs `OFF`, checks `*IDN?`/`SYST:ERR?`, reads 1 live Datalogger snapshot, validates TC sanity). |
| `close` | `(self) -> None` | Safe shutdown: forces MOSFET OFF, chamber standby, closes handles. |

---

## 4. Threading & GUI Queue Contract

All worker threads (`AutomationEngine.run_sequence` and `on_auto_detect`'s `_scan_worker`) communicate with `CellShortGUI._poll_queue()` exclusively via `self.msg_queue` (`queue.Queue`):

| Tag | Payload | Handled In |
|---|---|---|
| `"LOG"` | `str` (message text) | Appends timestamped line to `self.txt_log`. |
| `"STATUS"` | `(text: str, bg: str, fg: str)` | Updates `self.lbl_status` banner. |
| `"SOAK_TIMER"` | `(remaining_sec: float, total_sec: float, state_str: str)` | Updates unified `TIMER` card (`lbl_soak_timer` & `pb_soak` 0–100%): `ACTIVE`/`PAUSED`/`DONE` (Soaking `MM:SS`/`HH:MM:SS`), `PRE_SHORT`/`PRE_SHORT_PAUSED` (`X.Xs` amber), `SHORT_ACTIVE`/`SHORT_PAUSED` (`MM:SS`/`HH:MM:SS` red), `RES_WARMUP`/`RES_MEASURE`/`RES_PAUSED` (Resistance Check), and resets to `--:--` on `WAITING`/`SKIPPED`/`RESET`/`DONE` or Stop. |
| `"DATA"` | `(el, tc, ta, vc, ia, extras, txt, bg, fg)` | Updates status banner, 4 metric cards, history lists (including extra TC curves), and triggers Matplotlib redraw. |
| `"DETECT_DONE"` | `dict` (`chamber`, `psu`, `inj_psu`, `gp10`, `scope`, `logs`) | Re-enables Auto-Detect button, logs scan details, auto-fills found addresses, updates status badges. |
| `"VERIFY_HW_DONE"` | `dict` (`all_ok`, `items`, `snapshot`, `logs`) | Re-enables Verify/Detect buttons, updates `OK`/`ERR`/`Disabled` badges, logs checks, and shows summary/issue dialog. |
| `"GP10_CFG_DONE"` | `(ok: bool, msg: str)` | Logs GP10 remote configuration result and shows info/error dialog. |
| `"SCOPE_CFG_DONE"` | `(ok: bool, msg: str)` | Logs MSO6104A remote configuration result and shows info/error dialog. |
| `"CRITICAL_ALERT"` | `str` (safety warning message) | Logs CRITICAL event and displays high-priority `messagebox.showerror` instructing manual Keysight E3633A cutoff. |
| `"DONE"` | `dict` (`verdict`, `sample_id`, `max_temp`, `peak_curr`, `final_volt`, `file_path`) | Resets `is_running`, re-enables Start button, disables Emergency Stop, updates final PASS/FAIL banner, and schedules completion popup (`showinfo` / `showwarning` / `showerror`). |

---

## 5. Quick-Debug Lookup Table

| Symptom / Issue | Exact File & Function to Inspect |
|---|---|
| GPIB timeout or VISA error | `hardware_real.py` -> `RealHardware.connect()`, `set_chamber_temp()`, `arm_scope()` |
| GP10 incomplete reading / channel mismatch | `config.py` (`GP10_CH_*`) & `hardware_real.py` -> `RealHardware.read_gp10_data()` |
| MOSFET voltage rejected or SSR not switching | `config.py` (`MOSFET_*`), `main_gui.py` -> `on_start()`, `hardware_real.py` -> `set_mosfet_psu()` |
| Excel `.xlsx` export / recovery CSV | `config.py` (`DEFAULT_LOG_DIR`), `main_gui.py` -> `on_browse_folder()`, `test_engine.py` -> `run_sequence()`, `_export_excel_report()` |
| Auto-Detect fails to find GPIB or GP10 | `hardware_real.py` -> `auto_detect_real_equipment()`, `_get_local_subnets()`, `_probe_tcp_port()` |
| Chamber skipped / ambient end-condition wrong | `test_engine.py` -> `run_sequence()` (`use_chamber`, `initial_ta`, `ref_temp`) |
| GUI freeze or unresponsive window | `main_gui.py` -> `on_start()`, `on_auto_detect()`, `_poll_queue()` (ensure no blocking I/O on main thread) |

---

## 6. Strict Safety Invariants (Never Break)

1. **MOSFET `OUTP OFF` on Startup & Shutdown**: `RealHardware.connect()` and `test_engine.py` must force `OUTP OFF` immediately on startup, and `RealHardware.close()` (called inside `finally:`) must always force `OUTP OFF` and chamber `STANDBY`.
2. **MOSFET Control Voltage Validation**: `main_gui.py` (`on_start`) must validate `4.5V <= mosfet_v <= 32.0V` (`MOSFET_MIN_VOLT` to `MOSFET_MAX_VOLT`) with current limit fixed at `0.10A` (`MOSFET_CURRENT_LIMIT`).
3. **Overheat Auto Cut-Off (`> 130°C`)**: In `test_engine.py`, when `tc > config.MAX_SAFE_TEMP_C` and `auto_cutoff` is enabled, the PSU must be turned OFF immediately (`set_mosfet_psu(0.0, 0.0, turn_on=False)`) and the loop aborted.
4. **Strict UI/Engine Separation**: Never import `tkinter` inside `test_engine.py`, `hardware_real.py`, `hardware_sim.py`, or `config.py`. All GUI updates must pass through `msg_queue`.
5. **Pre-Test Equipment Verification Gate (Real Modes)**: `main_gui.py` (`on_start`) requires `equipment_verified_ok == True` with a matching Section 2 connection fingerprint (`_verified_fingerprint`) from `✔ VERIFY EQUIPMENT` before starting `MODE_REAL_TEST` or `MODE_VERIFY_RES_REAL`; any Mode or Section 2 connection/channel edit automatically invalidates stale verification.
6. **No Empty Reports on Startup Failure**: `test_engine.py` (`run_sequence` & `run_resistance_sequence`) skips Excel export and removes any empty `_recovery.csv` in `finally:` if `has_recorded_data` is `False`, still emitting `("DONE", ...)` so the UI resets cleanly.
