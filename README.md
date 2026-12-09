# 3mOhm External Cell Short Circuit Test Automation

Automated test, data-logging, and safety-monitoring software for the **3mOhm External Cell Short Circuit Test** per **(IEC 60079-11)**.

---

## 1. System Overview

This application controls the temperature chamber, MOSFET Solid-State Relay (SSR) power supply, Yokogawa GP10 datalogger, and optional Keysight oscilloscope to execute repeatable, safe cell short-circuit tests with real-time plotting and continuous CSV logging.

Key capabilities:
- **Simulation (Dry Test)** mode with built-in thermal/electrical physics, live `MM:SS` **Soak Timer** countdown & progress bar, and overheat fault injection.
- **`CELL/BATTERY SHORT TEST`** (real equipment) mode over GPIB (PyVISA) and LAN (TCP/IP), with simulation-only controls automatically locked out.
- **Auto-Detect Equipment** with live color-coded status badges (`OK`, `Not Found`, `Scan...`, `Disabled`).
- **Remote GP10 Channel Configuration** directly from the GUI over LAN (TCP port `34318`) using Yokogawa GX/GP ASCII `SR` commands.
- **Optional Chamber (Espec PDL-3J)** and **Optional Oscilloscope (Keysight MSO6104A)** toggles.
- **Operator-Friendly GUI**: Plain-English hover tooltips on all controls plus a built-in **❓ Help / Guide** modal reference on the top status bar.

---

## 2. Supported Equipment

| Equipment | Interface | Default Address / Mapping | Required? |
|---|---|---|---|
| **Espec PDL-3J** Temperature Chamber | GPIB (PyVISA) | `GPIB0::1::INSTR` | Optional (checked by default) |
| **Keysight / Agilent SCPI PSU** (`E3633A` / `E3632A` / `6652A` / `N5770A` / `N8759A`) | GPIB / USB / TCPIP (PyVISA) | `GPIB0::5::INSTR` | Required (Primary Default) |
| **Keysight / Agilent Dual SCPI PSU** (`E3647A` / `E3648A`) | GPIB / USB / TCPIP (PyVISA) | Ch `1`–`2` (`INST:SEL OUTn`) | Alternative PSU |
| **HP Legacy Single / Multi-Ch PSU** (`6032A` / `6033A`, `6621A` / `6624A`) | GPIB (PyVISA, `ID?` fallback) | `VSET`/`ISET`/`OUT`, Ch `1`–`4` | Alternative Legacy PSU |
| **Yokogawa GP10 / GP20 (SMARTDAC+)** | LAN (TCP/IP) | `192.168.1.10`, Port `34318` (`0001`–`0004`, `0101`+) | Required (Primary Default) |
| **Yokogawa DX / FX1000 Series** (DX1012, DX2030, DX208, DX220, FX1006, FX1012) | LAN (TCP/IP) | Port `34318` (auto-normalized `001`–`004`) | Alternative Datalogger |
| **Graphtec GL820 / GL840** | LAN (TCP/IP) | Port `8023` (auto-normalized `CH1`–`CH4`) | Alternative Datalogger |
| **Keysight InfiniiVision** (`MSO6104A` / `DSOX2024A`) | GPIB (PyVISA) | `GPIB0::7::INSTR` | Optional (Primary Scope) |
| **Keysight Infiniium** (`MSO9104A`), **R&S** (`RTO1024`), **LeCroy** (`WP950`) | GPIB (PyVISA) | Auto-detected via `*IDN?` | Optional Alternative Scopes |
| **Celduc SCM0150100** MOSFET SSR | Driven by PSU | `4.5V–32.0V` control (default `4.5V`, `0.10A` limit) | Required |

### Yokogawa GP10 Primary & Extra Channel Mapping (`config.py`)
- **Channel 1 — `0001` (`Chamber_Amb_Temp`)**: Chamber / ambient temperature sensor (°C) — default `TC` Type `J` (`-50` to `300 °C`)
- **Channel 2 — `0002` (`Cell_Temp`)**: Thermocouple at middle of cell (°C) — default `TC` Type `J` (`-50` to `300 °C`, 130°C safety check ON)
- **Channel 3 — `0003` (`Cell_Volt`)**: Cell terminal voltage (V) — default `VOLT` `20V` (`0` to `20 V`)
- **Channel 4 — `0004` (`Shunt_mV`)**: Shunt resistor voltage drop (mV) — default `VOLT` `60mV` (`0` to `60 mV`, ratio `10.0 A/mV` for 500A / 50mV shunt)
- **Extra Channels (Optional, Unlimited)**: Click **⚙ Configure GP10 Channels...** in Section 2 to add custom channels (`0005`, `0006`, ...) with `TC (Temp)` (`J/K/T/E/N`) or `DCV (Volt)` (`20mV`–`100V`), optional **130°C Safety** trip for extra TC sensors, live plotting on the Temperature chart, and automatic CSV column logging. Click **Apply to GP10 Now** to push settings immediately or keep **Auto-configure GP10 on Start** checked.

---

## 3. Prerequisites

1. **Python 3.10+** with Tkinter (included with standard Windows Python).
2. Install required Python packages:
   ```bash
   pip install openpyxl matplotlib pyvisa
   ```
3. **VISA Backend** (required for Real Equipment GPIB mode):
   - Install **Keysight IO Libraries Suite** or **NI-VISA**.

---

## 4. Operating Guide

### A. Launch the Application
```bash
python main_gui.py
```

### B. Simulation (Dry Test)
1. Under **1. Operation Mode & Data Storage**, select **`SIMULATION (Dry Test)`**.
2. Enter a **Sample ID** (e.g., `CELL_01`) and optionally click **Browse...** to choose a **Save Folder**.
3. Keep **Fast-Forward (Dry Test only)** checked for quick verification.
4. Click **AUTO-DETECT EQUIPMENT** to verify simulated detection and badges.
5. Click **▶ START TEST**. You can also click **Simulate Overheat (>130°C)** during short circuit to test the auto cut-off safety logic.

### C. Standalone Hardware Check
Before running a live cell test, verify GPIB/LAN wiring and the SSR green LED:
```bash
python hardware_real.py
```
This connects to the default addresses in `config.py`, reads GP10 channels `0001`–`0004`, briefly pulses the MOSFET PSU at `5.0V / 0.1A` for 1 second, and safely shuts down (`OUTP OFF`, Chamber `STANDBY`).

### D. Auto-Detect Equipment
1. Select **`CELL/BATTERY SHORT TEST`** in Section 1 (simulation-only controls are automatically disabled).
2. Click **AUTO-DETECT EQUIPMENT** at the top of Section 2.
3. The tool scans ALL PyVISA resources (`USB`/USBTMC printer-style USB-B cables, `GPIB`, `TCPIP`/LAN, and `ASRL`/Serial — `*IDN?` with legacy HP `ID?` and Espec `ROM?`/`MON?` fallbacks) and scans the local `/24` LAN subnet(s) on TCP ports `34318` (Yokogawa) and `8023` (Graphtec). Detected VISA addresses populate the editable address dropdowns automatically.
4. Detected addresses are automatically filled into the input fields, status badges update (`OK` green / `Not Found` red / `Disabled` grey), and full details are printed in the **System Event Log**.

### E. Real Equipment Run
- **With Chamber (Espec PDL-3J)**:
  1. Keep **Use Chamber PDL-3J** checked.
  2. Select the **Test Temp** preset (`High 60.0 °C`, `Normal 23.0 °C`, `Cold -20.0 °C`, or `Cold -17.0 °C`) and **Soak** duration (default `35.0` min, window `30–45` min).
  3. Verify **MOSFET Volt** (`4.5V–32.0V`, default `4.5V`), **Shunt Ratio** (`10.0 A/mV`), and **Pre-Short Delay (s)** (default `5.0s` baseline countdown before firing MOSFET).
  4. Optionally check **Enable MSO6104A (Optional)** and click **⚙ Configure Scope...** to choose a friendly **Battery / Peak Current Profile** (`< 100A`, `100A-300A`, `> 300A`) and cable/probe type (`1X Direct BNC`, `10X`, `100X`) — CH1/CH2 scales and trigger are calculated automatically, with an optional **Show Advanced Manual Settings** section for manual overrides.
  5. Click **▶ START TEST**.
- **Without Chamber (Ambient Bench Test)**:
  1. Uncheck **Use Chamber PDL-3J** (Chamber GPIB, Test Temp, and Soak fields are automatically disabled).
  2. Click **▶ START TEST**. The software skips Ramping and Soaking and uses the initial GP10 ambient temperature as the end-condition reference (`Cell Temp <= Ambient + 10°C`).

---

## 5. Excel (`.xlsx`) Report & Crash-Safe Logging

- Default folder: `test_logs/` (`DEFAULT_LOG_DIR` in `config.py`). Use **Browse...** in Section 1 to change it at any time.
- Filename format:
  - With Chamber: `<SampleID>_<TargetTemp>C_<YYYYMMDD_HHMMSS>.xlsx`
  - Without Chamber: `<SampleID>_AMB_<YYYYMMDD_HHMMSS>.xlsx`
- **Workbook Sheets**:
  - **`Summary`**: Styled header, test metadata & key metrics (Sample ID, Start/End Time, Mode, Ref Temp, MOSFET Voltage, Shunt Ratio, Initial OCV, Peak Current, Max Sensor Temp, Final Voltage, Scope Peak/Min if enabled, Mid-Test Parameter Changes audit trail, color-coded `PASS`/`FAIL` Verdict), plus two native Excel `LineChart` graphs (Temperature Profile and Voltage/Current Profile).
  - **`Raw_Data`**: Frozen header row, auto-filter, formatted numbers, and columns `Timestamp, Elapsed_s, Phase, Chamber_Amb_Temp_C, Cell_Temp_C, Cell_Volt_V, Shunt_mV, Current_A` followed by any enabled Extra Channels (`<Label>_C` or `<Label>_V`).
- **Crash-Safe Recovery**: During the live test, every reading is flushed immediately to `<base>_recovery.csv`. Once the `.xlsx` workbook is saved cleanly at test completion (or Emergency Stop/Error), the temporary recovery CSV is automatically removed. If `openpyxl` is not installed, the recovery CSV is preserved so no data is ever lost.

---

## 6. Safety Limits

| Condition | Threshold | Action |
|---|---|---|
| **MOSFET Control Voltage** | `4.5V – 32.0V` (`0.10A` limit) | Validated before start; `OUTP OFF` forced on startup & shutdown |
| **Caution Warning** | `Cell Temp >= 75.0 °C` | Red warning banner: *"CAUTION >75°C: DO NOT APPROACH CELL!"* |
| **Fail & Auto Cut-Off** | `Cell Temp > 130.0 °C` | Marks test `FAIL`; immediately turns MOSFET PSU `OFF` (if Auto Cut-Off enabled) |
| **Normal End Criteria** | `Cell Volt < 0.10 V` **AND** `Cell Temp <= Ref Temp + 10.0 °C` | Marks test `PASS` and shuts down safely |
| **Max Duration** | `7200 s` (2 hours) | Automatically completes test and shuts down safely |

---

## 7. Troubleshooting

| Problem | Cause / Fix |
|---|---|
| `Library 'pyvisa' not found` | Run `pip install pyvisa` and install Keysight IO Libraries or NI-VISA. |
| Auto-Detect shows `Not Found` for PDL-3J / PSU / Scope | Check GPIB cable, power, and VISA resource list in Keysight Connection Expert / NI MAX. |
| Auto-Detect shows `Not Found` for GP10 | Confirm PC and GP10 are on the same `/24` LAN subnet and TCP port `34318` is open in Windows Firewall. |
| `Incomplete GP10 reading (X/4 channels)` | Verify GP10 channels `0001`–`0004` are active and match `config.py` (`GP10_CH_*`). |
| MOSFET SSR does not close | Verify PSU output wiring, ensure MOSFET Volt is `>= 4.5V`, and check the green LED on the Celduc SCM0150100. |
| Emergency Stop needed | Click **■ EMERGENCY STOP** (forces `OUTP OFF` and Chamber `STANDBY` safely). |
