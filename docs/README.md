# 3mOhm Cell Short Circuit Test Automation

Desktop automation suite for the **3mOhm External Cell Short Circuit Test (IEC 60079-11)** with real hardware control (PyVISA / TCP), physics simulation, safety cutoffs, live Matplotlib telemetry, and automated Excel reporting.

## Supported Hardware

- **DC Power Supply (MOSFET Gate & Injection PSU):**
  - Keysight / Agilent SCPI Single (`E3633A`, `E3632A`, `6652A`, `N5770A`, `N8759A`)
  - Keysight / Agilent Dual SCPI (`E3647A`, `E3648A`)
- **Datalogger (LAN TCP/IP):**
  - **Yokogawa GP10 / GP20 (SMARTDAC+)** — TCP Port `34318`, 4-digit channels (`FData` / `SRangeAI`)
  - **Yokogawa DX / FX1000 Series** (e.g., DX220-3-2) — TCP Port `34260`, 3-digit channels (`FD0` / `SR<ch>` integer spans, automatic `admin`/`user` ASCII login and clean `quit` logout)
- **Oscilloscope (Optional):**
  - **Keysight InfiniiVision (`MSO6104A` / `DSOX2024A`)** — supported over **USB (USBTMC)** (`USB0::...::INSTR`) and **GPIB** (`GPIB0::...::INSTR`) with live VISA discovery, full-address hover tooltip, waveform CSV, and PNG screenshot capture
- **Temperature Chamber (Optional):**
  - **Espec PDL-3J** (VISA / GPIB)

## Key Features

- **Live-Only VISA Discovery:** VISA address dropdowns (`Chamber PDL-3J`, `DC Power Supply`, `Injection PSU`, `Oscilloscope`) dynamically list only connected `USB` and `GPIB` VISA resources (displaying `(No VISA device detected)` when offline while preserving your last valid addresses in `settings.json`).
- **Pre-Test Safety & Verification Gate:** Requires `✔ VERIFY EQUIPMENT` before live hardware runs, forces PSU `OUTP OFF` on startup/shutdown, enforces overheat auto cut-off (`> 130°C`), and includes a communication-loss watchdog.
- **Automated & Plain-Text Reporting:** Generates structured `.xlsx` reports with charts and raw data under `test_logs/` (`cell_short_test/`, `verify_internal_resistance/`, `oscilloscope/`, and `simulation/`), or switches globally to Notepad-friendly UTF-8 CRLF tab-separated **`.txt`** reports via the **`Report: .xlsx` / `Report: .txt`** button in `1. Test Setup`.
- **Oscilloscope Auto-Capture Toggle & Manual Capture:** Toggle automatic scope arming/saving (`Auto: ON` / `Auto: OFF`) or trigger immediate manual captures (`cap.png` / `cap.csv`) directly from the Equipment Connections panel.

## Test Phases & Timers

| Phase | Duration / Timer | Condition / Notes |
|---|---|---|
| **Chamber Ramping** | No fixed timer (hardware-dependent, typically a few min to ~15–30 min) | Runs until Chamber Temp (Channel 1) reaches target within **±5.0 °C** (for `23 °C`) or **±2.0 °C** (for all other targets). |
| **Soaking** | Default **35.0 min** (configurable) | Live countdown starts automatically once Chamber Temp enters tolerance. |
| **Pre-Short Delay** | Default **5.0 s** (configurable) | Records baseline data and arms oscilloscope (when `Auto: ON`) before firing MOSFET SSR. |
| **Active Short Circuit** | Default **2.0 min** (`0.1`–`120.0 min`) | Runs for the configured duration or stops earlier on `PASS` debounce (`5.0 s`), `> 130 °C` auto cut-off, or Emergency Stop. |
| **Verify Resistance (`< 3mOhm`)** | Brief warmup + measurement window (~10 samples) | Zero-arcing dual-PSU 4-wire loop resistance check (`< 3.0 mOhm`). |

## Project Structure

```text
cell_short_automation/
├── main_gui.py                  # GUI application entry point
├── app.ico                      # Application icon
├── settings.json                # Local runtime settings (git-ignored)
├── scope_settings.json          # Oscilloscope configuration
├── src/
│   ├── config.py                # Constants, default addresses, channel maps & safety limits
│   ├── core/
│   │   ├── test_engine.py       # AutomationEngine state machine
│   │   └── resistance_engine.py # 4-wire loop resistance verification (< 3mOhm)
│   ├── drivers/
│   │   ├── hardware_real.py     # RealHardware facade
│   │   ├── hardware_sim.py      # SimulatedHardware physics/instrument simulator
│   │   ├── autodetect.py        # Universal VISA (USB/GPIB) & LAN auto-detection
│   │   ├── datalogger.py        # Yokogawa GP10/GP20 (34318) & DX/FX1000 (34260) drivers
│   │   ├── oscilloscope.py      # Keysight InfiniiVision oscilloscope driver
│   │   ├── psu.py               # Keysight / Agilent SCPI PSU adapters
│   │   └── visa_utils.py        # PyVISA resource discovery & termination helpers
│   ├── reporting/
│   │   └── excel_report.py      # Excel (.xlsx) report & chart generator
│   └── ui/
│       ├── dialogs.py           # Dialog facade & operator guide text
│       ├── dialog_*.py          # Scope, Datalogger, Chamber & Safety modals
│       ├── panel_builder.py     # Main GUI layout & live VISA dropdown builder
│       ├── plotting.py          # Live Matplotlib plotting & downsampling
│       ├── queue_handler.py     # Worker-to-GUI queue dispatcher
│       ├── settings_store.py    # settings.json persistence & safe fallback helpers
│       ├── tabs.py              # About & Help / Guide tabs
│       ├── test_actions.py      # Equipment verification & test launch handlers
│       └── widgets.py           # Custom Tkinter widgets (ToolTip)
├── docs/
│   ├── README.md                # Project overview & usage guide
│   ├── CODEMAP.md               # Architecture & quick-debug reference
│   ├── AGENTS.md                # Workspace rules & conventions
│   └── troubleshoot.md          # Full hardware & connection troubleshooting guide
├── tests/
│   └── test_smoke.py            # Automated logic & safety smoke test suite (38 tests)
├── test_logs/                   # Generated Excel reports & oscilloscope captures (git-ignored)
└── logs/                        # Application debug logs (git-ignored)
```

## How to Run

### Run the GUI from source
```powershell
python main_gui.py
```

### Run the automated smoke test suite
```powershell
python -B tests\test_smoke.py
```

### Build standalone Windows executable
Run `build_exe.bat` (local build script) to generate `CellShortAutomation_App\CellShortAutomation\CellShortAutomation.exe` (with `troubleshoot.md` bundled automatically).
