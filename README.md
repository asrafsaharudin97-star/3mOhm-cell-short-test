# 3mOhm External Cell Short Circuit Test Automation (`v1.0.0`)

Automated test, data-logging, and safety-monitoring software for the **3mOhm External Cell Short Circuit Test (IEC 60079-11)**.

---

## 1. Overview & Key Features (`v1.0.0`)

This desktop application automates temperature chamber conditioning, MOSFET Solid-State Relay (SSR) control, Yokogawa datalogger acquisition, 4-wire loop resistance verification, and optional Keysight oscilloscope capture in one unified Tkinter + Matplotlib interface.

- **Tabbed Workspace & Maximized Startup**: Launches maximized by default (with clean restore-down geometry `1260x820`) across three tabs — **Test Automation**, **About**, and **Help / Guide** — with hover tooltips and a scrollable left control panel.
- **Live Telemetry & Plotting**: Real-time metric cards (including a unified phase **TIMER** card) and throttled Matplotlib plots (X-axis in **seconds**, automatic downsampling beyond 2,000 points for smooth 120-minute runs).
- **Pre-Test Verification & Safety Gates**: Mandatory **✔ VERIFY EQUIPMENT** check (verifies all connected PSUs `OFF` and captures a live datalogger snapshot) and a 3-point Pre-Test Safety Verification modal before live hardware runs.
- **Persistent Operator Settings (`settings.json`)**: Automatically saves non-sensitive equipment addresses, profiles, and test preferences (default thermocouple **Type J**). **Admin Login** state and **Hardware Dry-Run (PSU Dummy Cell)** mode are intentionally never persisted across restarts.
- **Organized Output & Crash-Safe Reporting (`test_logs/`)**:
  - `test_logs/cell_short_test/` — Live cell/battery short-circuit `.xlsx` reports (`Summary` + `Raw_Data` + native Excel charts).
  - `test_logs/verify_internal_resistance/` — 4-wire loop resistance verification `.xlsx` reports.
  - `test_logs/oscilloscope/` — Post-test Keysight PNG screenshots and high-resolution waveform CSVs.
  - `test_logs/simulation/` — Dry-test simulation reports (and `simulation/oscilloscope/` captures).
  - Continuous crash-recovery CSV flushing during live runs, automatically cleaned up once `.xlsx` export succeeds.

---

## 2. Supported Hardware (`config.py`)

| Equipment | Supported Models | Interface | Default Address / Port | Role |
|---|---|---|---|---|
| **Temperature Chamber** | **Espec PDL-3J** | PyVISA (`GPIB` / `USB` / `TCPIP` / `ASRL`) | `GPIB0::1::INSTR` | Optional (checked by default) |
| **MOSFET Gate DC PSU** | Keysight/Agilent Single SCPI (`E3633A` / `E3632A` / `6652A` / `N5770A` / `N8759A`), Dual SCPI (`E3647A` / `E3648A`), HP Legacy Single (`6032A` / `6033A`), HP Legacy Multi-Ch (`6621A` / `6624A`) | PyVISA (`GPIB` / `USB` / `TCPIP` / `ASRL`) | `GPIB0::5::INSTR` (Ch `1`) | Required |
| **Injection / Dummy Cell PSU** | Same supported PSU profiles as above | PyVISA (`GPIB` / `USB` / `TCPIP` / `ASRL`) | `GPIB0::6::INSTR` (Ch `1`) | Required for `VERIFY RESISTANCE (< 3mOhm)` & Admin `HARDWARE DRY-RUN` |
| **Datalogger** | **Yokogawa GP10 / GP20 (SMARTDAC+)** (`0001`–`0004`, `0101`+), **Yokogawa DX / FX1000 Series** (`001`–`004`) | LAN (TCP/IP) | `192.168.1.10`, Port `34318` | Required |
| **Oscilloscope** | **Keysight InfiniiVision** (`MSO6104A` / `DSOX2024A`) | PyVISA (`GPIB` / `USB` / `TCPIP`) | `GPIB0::7::INSTR` | Optional |
| **MOSFET SSR** | **Celduc SCM0150100** | Driven by MOSFET Gate PSU | `4.5V–32.0V` (default `12.0V`, `0.10A` limit) | Required |

### Default Datalogger Channel Mapping (`config.py`)
- **Channel 1 (`0001` — `Chamber_Amb_Temp`)**: Chamber / ambient temperature (°C), `TC` Type `J`
- **Channel 2 (`0002` — `Cell_Temp`)**: Cell body temperature (°C), `TC` Type `J` (130°C safety trip active)
- **Channel 3 (`0003` — `Cell_Volt`)**: Cell terminal voltage (V), `VOLT` `20V`
- **Channel 4 (`0004` — `Shunt_mV`)**: Shunt voltage drop (mV), `VOLT` `60mV` (`10.0 A/mV` for 500A / 50mV shunt)
- **Extra Channels (Optional)**: Configurable via **⚙ Configure GP10/DX Channels...** (`TC` or `VOLT`, optional 130°C safety trip for extra TC channels, live plotting, and automatic Excel `Raw_Data` logging).

---

## 3. Safety & Pass/Fail Criteria

| Safety / Evaluation Rule | Threshold / Condition | Enforced Action & Verdict |
|---|---|---|
| **Pre-Test Loop Resistance Verification** | Average 4-wire loop resistance `< 3.0 mOhm` (`MAX_LOOP_RESISTANCE_MOHM`) | Real-hardware-only zero-arcing dual-PSU check (`VERIFY RESISTANCE (< 3mOhm)`); reports `PASS` if `< 3.0 mOhm`, otherwise `FAIL`. |
| **MOSFET Control Voltage Guard** | `4.5V <= V_gate <= 32.0V` (`0.10A` fixed limit) | Validated before start; `OUTP OFF` forced and read-back verified on startup, stop, and shutdown (`finally:`). |
| **Overheat Auto Cut-Off** | `Cell Temp > 130.0 °C` (`MAX_SAFE_TEMP_C`) on Cell Temp or any extra safety TC | Immediately forces MOSFET PSU `OFF` (when Auto Cut-Off enabled), aborts loop, and marks **`FAIL (OVERHEAT > 130°C)`**. |
| **Datalogger Comm-Loss Watchdog** | `3` consecutive read failures (`MAX_CONSECUTIVE_COMM_ERRORS`) | Immediately forces MOSFET PSU `OFF` and aborts with **`ABORTED (CRITICAL: Datalogger Comm-Loss)`**. |
| **Manual `STOP` / `EMERGENCY STOP`** | Operator clicks **■ EMERGENCY STOP** or confirms safe window close | Immediately forces MOSFET PSU `OFF` and Chamber `STANDBY`, while still exporting collected data to `.xlsx`. |
| **Sudden Early Current Drop** | Within `< 3.0s` of MOSFET ON: `I < 5.0 A` **OR** `I <= 20%` of initial peak | Flags **`FAIL (SUDDEN CURRENT DROP < 3s)`** (exempt in `HARDWARE DRY-RUN`). Keeps logging/scope capture active by default (`ABORT_ON_EARLY_CURRENT_DROP = False`). |
| **Verdict Precedence** | Multiple conditions triggered in one run | Critical safety verdicts (**`OVERHEAT`**, **`EMERGENCY STOP`**, **`COMM-LOSS`**) strictly override **Early Current Drop** so root-cause safety events are never masked. |

---

## 4. Project Structure

```text
cell_short_automation/
├── main_gui.py             # Tkinter + Matplotlib GUI controller & window lifecycle
├── test_engine.py          # AutomationEngine state machine (Ramping, Soaking, Pre-Short, Short)
├── resistance_engine.py    # 4-wire loop resistance verification engine (< 3mOhm)
├── excel_report.py         # Styled Excel workbook & native chart generator (Summary + Raw_Data)
├── hardware_real.py        # RealHardware facade & auto-detect re-export
├── hardware_sim.py         # SimulatedHardware physics & instrument simulator
├── config.py               # Single source of truth for constants, profiles, limits & settings I/O
├── drivers/                # Modular real-equipment adapters
│   ├── autodetect.py       # PyVISA & LAN /24 subnet scanner
│   ├── datalogger.py       # Yokogawa GP10/GP20 & DX/FX1000 TCP drivers
│   ├── oscilloscope.py     # Keysight InfiniiVision (MSO6104A / DSOX2024A) driver
│   ├── psu.py              # SCPI Single/Dual & HP Legacy Single/Multi-Ch PSU adapters
│   └── visa_utils.py       # PyVISA resource opener & interface helpers
├── ui/                     # Modular Tkinter UI components
│   ├── panel_builder.py    # Main Notebook, scrollable left panel & right monitor layout
│   ├── queue_handler.py    # Main-thread msg_queue poller & event dispatcher
│   ├── test_actions.py     # Equipment verification, parameter validation & test launch
│   ├── plotting.py         # Matplotlib subplot init, downsampling & throttled redraws
│   ├── settings_store.py   # Local settings.json load/save helpers
│   ├── tabs.py             # Embedded About & Help / Guide tabs
│   ├── widgets.py          # Hover ToolTip widget
│   ├── dialogs.py          # Compatibility facade for modal dialogs
│   ├── dialog_chamber.py   # Chamber diagnostic modal
│   ├── dialog_datalogger.py# Datalogger Channel configuration modal
│   ├── dialog_safety.py    # Pre-Test, Resistance & Admin Login safety modals
│   └── dialog_scope.py     # Oscilloscope configuration modal
├── tests/
│   └── test_smoke.py       # 33-test automated verification suite (UI, safety, drivers, export)
├── build_exe.bat           # PyInstaller --onedir Windows build script (local, git-ignored)
└── app.ico                 # Application window & taskbar icon
```

---

## 5. Development, Testing & Lab Deployment Guide

### Run from Source
1. Install Python **3.10+** (with Tkinter) and required dependencies:
   ```powershell
   pip install openpyxl matplotlib pyvisa
   ```
2. Launch without creating `__pycache__`:
   ```powershell
   python -B main_gui.py
   ```

### Full Automated Smoke Test Suite
Run all **33** unit/integration tests (syntax, Admin gating, UX locks, plotting, safety cutoffs, Excel export, settings persistence, and code hygiene):
```powershell
python -B tests\test_smoke.py
```
Expected result: `Ran 33 tests ... OK`.

### Building the Windows Executable (`build_exe.bat`)
Double-click `build_exe.bat` (or run it from Command Prompt). PyInstaller compiles a standalone `--onedir` bundle at:
```text
CellShortAutomation_App\CellShortAutomation\CellShortAutomation.exe
```

### Lab PC Deployment Checklist
1. **Copy the complete folder**: Transfer the entire `CellShortAutomation_App\CellShortAutomation\` directory (including the `_internal\` subfolder and `app.ico`) — do **not** copy only the `.exe` file.
2. **Clean dev artifacts before zipping**: Delete any development `settings.json`, `scope_settings.json`, or old `test_logs/` inside the release folder so the lab PC starts clean with factory defaults.
3. **Install VISA & Hardware Drivers on Lab PC**: Ensure **NI-VISA** (or **Keysight IO Libraries Suite**) and the required USB/GPIB interface drivers are installed, and verify the PC is on the same `/24` LAN subnet as the Yokogawa datalogger (TCP port `34318` allowed in Windows Firewall).
4. **First-Run Bench Check**: Launch `CellShortAutomation.exe`, click **Auto-Detect** followed by **✔ VERIFY EQUIPMENT**, and confirm all enabled instruments report **OK** with all PSUs verified **OFF** before testing a live cell.

### Connection Troubleshooting
- For quick connection triage (GPIB/VISA timeouts, Yokogawa TCP port `34318`, Keysight `*CLS` / `Read Scope`, Espec PDL-3J interlocks, and PSU recovery), see **[troubleshoot.md](troubleshoot.md)**.
