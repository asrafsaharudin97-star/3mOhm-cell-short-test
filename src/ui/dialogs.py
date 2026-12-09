# =====================================================================
# FILE: ui/dialogs.py
# Compatibility facade re-exporting modular UI dialogs & Operator Guide
# =====================================================================
from src.ui.dialog_scope import open_scope_setup_dialog
from src.ui.dialog_datalogger import open_datalogger_setup_dialog
from src.ui.dialog_safety import (
    show_pretest_verification_dialog,
    show_resistance_verification_dialog,
    show_admin_login_dialog,
)
from src.ui.dialog_chamber import open_chamber_diagnostic_dialog

OPERATOR_GUIDE_TEXT = (
    "1. OPERATION MODES\n"
    "------------------------------------------------------------------------\n"
    "  • CELL/BATTERY SHORT TEST (Live Hardware):\n"
    "      Runs the IEC 60079-11 cell/battery short-circuit test with optional\n"
    "      chamber ramping/soaking and oscilloscope capture. Auto cut-off\n"
    "      triggers immediately if Cell Temp exceeds 130°C. Reports are saved\n"
    "      under 'test_logs/cell_short_test/'.\n\n"
    "  • VERIFY RESISTANCE (< 3mOhm) (Live Hardware — No Battery Installed):\n"
    "      Injects test current (default 10 A) through the empty cell holder\n"
    "      (zero-arcing order: MOSFET ON -> Injection PSU ON) to verify total\n"
    "      loop resistance is < 3.0 mOhm. Reports are saved under\n"
    "      'test_logs/verify_internal_resistance/'.\n\n"
    "  • SIMULATION (Dry Test) & HARDWARE DRY-RUN (Admin Login Only):\n"
    "      Unlock via '🔒 Admin' to practice offline in Simulation Mode (with\n"
    "      audible PC speaker beep during active short) or run a Hardware\n"
    "      Dry-Run with a Dummy Cell PSU.\n\n"
    "2. QUICK 4-STEP OPERATOR WORKFLOW\n"
    "------------------------------------------------------------------------\n"
    "  Step 1 — Mode, Sample ID & Traceability:\n"
    "    • Select Operation Mode, enter Sample ID, and optionally fill in\n"
    "      Operator, Battery/Cell Model, and Remarks (recorded in Excel).\n"
    "    • Verify the Save Folder path (hover to view full path; use\n"
    "      '📂 Open Logs Folder' anytime to open reports in File Explorer).\n\n"
    "  Step 2 — Equipment Connections & Verification:\n"
    "    • Use 'Auto-Detect' for initial setup or when addresses/IPs change.\n"
    "    • Click '✔ VERIFY EQUIPMENT' before any live hardware test and\n"
    "      confirm green 'OK' badges (hardware addresses & channel mappings\n"
    "      are saved automatically in settings.json).\n"
    "    • Click '⚙ Configure Datalogger Channels...' to check Channel 1–4\n"
    "      (Type J TC default) or add Extra Channels.\n\n"
    "  Step 3 — Test Parameters:\n"
    "    • Select a Test Temp preset (60, 23, -20, -17 °C) or 'Custom'\n"
    "      (strictly enforced within -40°C to 80°C).\n"
    "    • Set Soak Time (min), MOSFET Volt (4.5V–32.0V, default 12.0V),\n"
    "      Shunt Ratio (10.0 A/mV), Pre-Short Delay (5.0s), and Short\n"
    "      Duration (0.1 to 120 min, default 2 min).\n"
    "    • Optionally enable 'Return Chamber to 23°C After Test' for\n"
    "      post-test chamber safety.\n\n"
    "  Step 4 — Start & Monitor:\n"
    "    • Click '▶ START TEST' and confirm the Pre-Test Safety Gate.\n"
    "    • Monitor the status banner, live plots, System Event Log, and the\n"
    "      unified TIMER card (live countdown for Soaking, Pre-Short, Short\n"
    "      Circuit, and Resistance Check; resets to --:-- when idle/stopped).\n\n"
    "3. SAFETY PROTECTIONS\n"
    "------------------------------------------------------------------------\n"
    "  • >130°C Auto Cut-Off    : Immediately forces MOSFET PSU OFF.\n"
    "  • Comm-Loss Watchdog     : Aborts & forces MOSFET OFF after 3\n"
    "                             consecutive datalogger read failures.\n"
    "  • ■ EMERGENCY STOP       : Immediate hardware cut-off (PSUs OFF,\n"
    "                             Chamber STANDBY) and saves partial data.\n"
    "  • Safe Window Close (X)  : Prompts before closing an active test and\n"
    "                             forces PSU OFF if confirmed.\n\n"
    "4. RECOMMENDED & SUPPORTED EQUIPMENT\n"
    "------------------------------------------------------------------------\n"
    "  • Temperature Chamber (Optional): ESPEC PDL-3J (Default GPIB0::1::INSTR)\n"
    "  • DC Power Supply: Keysight E3633A/E3632A/E3647A/E3648A, HP 6032A/6621A\n"
    "  • Datalogger (TCP/IP): Yokogawa GP10/GP20 (Port 34318, Type J default),\n"
    "    Yokogawa DX/FX1000 (Port 34318)\n"
    "  • Oscilloscope (Optional): Keysight InfiniiVision MSO6104A / DSOX2024A\n"
    "  • Short-Circuit Hardware: Celduc SCM0150100 SSR (12V gate), 500A/50mV Shunt\n\n"
    "5. QUICK CONNECTION TROUBLESHOOTING\n"
    "------------------------------------------------------------------------\n"
    "  • VISA / GPIB (Chamber, PSU, Scope): Confirm power ON, cables seated,\n"
    "    NI-VISA / Keysight IO installed, and no other app locking the port.\n"
    "  • Datalogger (Yokogawa TCP/IP): Verify PC and logger are on the same\n"
    "    /24 LAN subnet and TCP port 34318 is open in Windows Firewall.\n"
    "  • Scope Sync / Errors: Click 'Clear (*CLS)' in Configure Oscilloscope,\n"
    "    then retry 'Read Scope' or 'Apply'.\n"
    "  • Full Guide: See troubleshoot.md in the application folder (or click\n"
    "    'Open troubleshoot.md' above).\n"
)


def get_operator_guide_text() -> str:
    """Return the read-only Operator Guide & Safety Reference text."""
    return OPERATOR_GUIDE_TEXT

