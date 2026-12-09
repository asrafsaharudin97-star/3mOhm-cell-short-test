# 3mOhm Cell Short Circuit Test Automation

Desktop automation suite for the **3mOhm External Cell Short Circuit Test (IEC 60079-11)** with real hardware control (PyVISA / TCP), physics simulation, safety cutoffs, live Matplotlib telemetry, and automated Excel reporting.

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
│   │   ├── autodetect.py        # GPIB / LAN auto-detection
│   │   ├── datalogger.py        # Yokogawa GP10/GP20 & DX/FX drivers
│   │   ├── oscilloscope.py      # Keysight InfiniiVision oscilloscope driver
│   │   ├── psu.py               # SCPI & HP Legacy PSU adapters
│   │   └── visa_utils.py        # PyVISA connection utilities
│   ├── reporting/
│   │   └── excel_report.py      # Excel (.xlsx) report & chart generator
│   └── ui/
│       ├── dialogs.py           # Dialog facade & operator guide text
│       ├── dialog_*.py          # Scope, Datalogger, Chamber & Safety modals
│       ├── panel_builder.py     # Main GUI layout builder
│       ├── plotting.py          # Live Matplotlib plotting & downsampling
│       ├── queue_handler.py     # Worker-to-GUI queue dispatcher
│       ├── settings_store.py    # settings.json persistence helpers
│       ├── tabs.py              # About & Help / Guide tabs
│       ├── test_actions.py      # Equipment verification & test launch handlers
│       └── widgets.py           # Custom Tkinter widgets (ToolTip)
├── docs/
│   └── troubleshoot.md          # Full hardware & connection troubleshooting guide
├── tests/
│   └── test_smoke.py            # Automated logic & safety smoke test suite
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
Run `build_exe.bat` (local build script) to generate `CellShortAutomation_App\CellShortAutomation\CellShortAutomation.exe`.
