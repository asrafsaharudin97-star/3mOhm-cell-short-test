import glob
import hashlib
import hmac
import os
import py_compile
import queue
import re
import shutil
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from src import config
from src.drivers import hardware_sim
from src.core import test_engine


def _all_production_py_files():
    py_files = []
    for root_dir, dirs, files in os.walk(BASE_DIR):
        dirs[:] = [d for d in dirs if d not in ("__pycache__", "tests", ".git")]
        for fn in files:
            if fn.endswith(".py"):
                py_files.append(os.path.join(root_dir, fn))
    return sorted(py_files)


class Test01SyntaxAndImports(unittest.TestCase):
    def test_py_compile_all_files(self):
        py_files = _all_production_py_files()
        self.assertGreater(len(py_files), 0)
        for path in py_files:
            py_compile.compile(path, doraise=True)

    def test_clean_imports(self):
        from src import config as _c
        from src.drivers import hardware_sim as _hs
        from src.drivers import hardware_real as _hr
        from src.core import test_engine as _te
        import main_gui as _mg
        from src import ui as _ui
        from src import drivers as _drv

        self.assertIsNotNone(_c)
        self.assertIsNotNone(_hs)
        self.assertIsNotNone(_hr)
        self.assertIsNotNone(_te)
        self.assertIsNotNone(_mg)
        self.assertIsNotNone(_ui)
        self.assertIsNotNone(_drv)


class Test02OperatorStateAndAdminLogin(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import tkinter as tk
        import main_gui

        cls.root = tk.Tk()
        cls.root.withdraw()
        cls.app = main_gui.CellShortGUI(cls.root)
        cls.root.update_idletasks()

    @classmethod
    def tearDownClass(cls):
        try:
            cls.root.destroy()
        except Exception:
            pass

    def test_default_operator_state_and_hidden_sim_controls(self):
        app = self.app
        # Check default admin flag is False
        self.assertFalse(getattr(app, "is_admin_unlocked", True))
        # Mode defaults to CELL/BATTERY SHORT TEST
        self.assertEqual(app.var_mode.get(), config.MODE_REAL_TEST)
        # Only real hardware modes in dropdown; no simulation verify-resistance mode anywhere
        vals = list(app.cmb_mode.cget("values"))
        self.assertNotIn(config.MODE_SIMULATION, vals)
        self.assertFalse(hasattr(config, "MODE_VERIFY_RES_SIM"))
        self.assertFalse(
            any("SIMULATION" in m.upper() and "RESISTANCE" in m.upper() for m in config.OPERATION_MODES)
        )
        self.assertFalse(
            any("SIMULATION" in m.upper() and "RESISTANCE" in m.upper() for m in vals)
        )
        # Simulation controls (Fast-Forward & Simulate Overheat) should be hidden (not mapped/managed)
        self.assertFalse(
            bool(app.chk_ff.winfo_manager()),
            "Fast-Forward checkbox should be hidden (not managed by geometry manager) when not admin.",
        )
        self.assertFalse(
            bool(app.btn_sim_overheat.winfo_manager()),
            "Simulate Overheat button should be hidden (not managed by geometry manager) when not admin.",
        )

    def test_admin_hash_verification_and_toggle(self):
        # Verify wrong credentials rejected, valid ('admin' / '1234') accepted
        bad_id = hashlib.sha256(b"wrong").hexdigest()
        bad_pw = hashlib.sha256(b"0000").hexdigest()
        good_id = hashlib.sha256(b"admin").hexdigest()
        good_pw = hashlib.sha256(b"1234").hexdigest()

        self.assertFalse(
            hmac.compare_digest(bad_id, config.ADMIN_ID_HASH)
            and hmac.compare_digest(bad_pw, config.ADMIN_PASS_HASH)
        )
        self.assertTrue(
            hmac.compare_digest(good_id, config.ADMIN_ID_HASH)
            and hmac.compare_digest(good_pw, config.ADMIN_PASS_HASH)
        )

        # Verify top-bar yellow Hardware Dry-Run toggle is completely removed
        self.assertFalse(hasattr(self.app, "chk_hw_dry_run"))
        self.assertFalse(hasattr(self.app, "var_hw_dry_run"))
        self.assertFalse(hasattr(self.app, "_on_toggle_hw_dry_run"))

        # Verify Test Chamber Only & Hardware Dry-Run (PSU Dummy) are locked/hidden for non-Admin users
        self.assertEqual(str(self.app.btn_test_chamber.cget("state")), "disabled")
        self.assertFalse(bool(self.app.btn_test_chamber.winfo_manager()))
        self.assertNotIn(config.MODE_HW_DRY_RUN, list(self.app.cmb_mode.cget("values")))

        # Simulate Admin Login succeeding via on_toggle_admin_auth
        import main_gui

        with mock.patch.object(main_gui, "show_admin_login_dialog", return_value=True):
            self.app.on_toggle_admin_auth()
        self.assertTrue(self.app.is_admin_unlocked)
        admin_vals = list(self.app.cmb_mode.cget("values"))
        self.assertIn(config.MODE_SIMULATION, admin_vals)
        self.assertIn(config.MODE_HW_DRY_RUN, admin_vals)
        self.assertIn(config.MODE_VERIFY_RES_REAL, admin_vals)
        self.assertFalse(
            any("SIMULATION" in m.upper() and "RESISTANCE" in m.upper() for m in admin_vals)
        )
        self.assertEqual(str(self.app.btn_test_chamber.cget("state")), "normal")
        self.assertTrue(bool(self.app.btn_test_chamber.winfo_manager()))

        # Select Hardware Dry-Run via Mode dropdown as Admin
        self.app.var_mode.set(config.MODE_HW_DRY_RUN)
        self.app._on_mode_changed()
        self.assertEqual(self.app.var_mode.get(), config.MODE_HW_DRY_RUN)

        # Verify isolated Chamber Diagnostic dialog works cleanly in Simulation Mode & closes safely
        self.app.var_mode.set(config.MODE_SIMULATION)
        self.app.on_open_chamber_diagnostic()
        dlg = self.app._chamber_diag_win
        self.assertIsNotNone(dlg)
        info = dlg._diag_hw.connect_chamber_only(config.DEFAULT_CHAMBER_GPIB)
        self.assertEqual(info["status_resp"], "STANDBY")
        dlg._diag_hw.set_chamber_temp(35.0)
        st = dlg._diag_hw.read_chamber_status()
        self.assertEqual(st["status_resp"], "CONSTANT")
        dlg._diag_close()
        self.assertIsNone(self.app._chamber_diag_win)
        self.assertFalse(dlg._diag_hw.chamber_running)

        # Re-select Hardware Dry-Run right before logout to verify auto-reset to CELL/BATTERY SHORT TEST
        self.app.var_mode.set(config.MODE_HW_DRY_RUN)
        self.app._on_mode_changed()
        self.assertEqual(self.app.var_mode.get(), config.MODE_HW_DRY_RUN)

        # Simulate Admin Logout
        self.app.on_toggle_admin_auth()
        self.assertFalse(self.app.is_admin_unlocked)
        self.assertEqual(str(self.app.btn_test_chamber.cget("state")), "disabled")
        self.assertFalse(bool(self.app.btn_test_chamber.winfo_manager()))
        self.assertNotIn(config.MODE_SIMULATION, list(self.app.cmb_mode.cget("values")))
        self.assertNotIn(config.MODE_HW_DRY_RUN, list(self.app.cmb_mode.cget("values")))
        self.assertEqual(self.app.var_mode.get(), config.MODE_REAL_TEST)


class Test03UXAndHardwareToggleProtection(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import tkinter as tk
        import main_gui

        cls.root = tk.Tk()
        cls.root.withdraw()
        cls.app = main_gui.CellShortGUI(cls.root)
        cls.root.update_idletasks()

    @classmethod
    def tearDownClass(cls):
        try:
            cls.root.destroy()
        except Exception:
            pass

    def test_combobox_mousewheel_unbound(self):
        binding = self.root.bind_class("TCombobox", "<MouseWheel>")
        self.assertEqual(binding, "", "TCombobox <MouseWheel> should be unbound.")

    def test_verify_resistance_does_not_uncheck_or_disable_chamber_or_scope(self):
        app = self.app
        app.var_use_chamber.set(True)
        app.var_use_scope.set(True)
        app._on_toggle_chamber()
        app._on_toggle_scope()

        app.var_mode.set(config.MODE_VERIFY_RES_REAL)
        app._on_mode_changed()

        self.assertTrue(app.var_use_chamber.get(), "Use Chamber was unexpectedly unchecked.")
        self.assertTrue(app.var_use_scope.get(), "Use Oscilloscope was unexpectedly unchecked.")
        self.assertNotEqual(str(app.chk_use_chamber.cget("state")), "disabled")
        self.assertNotEqual(str(app.chk_use_scope.cget("state")), "disabled")

    def test_start_blocked_until_verify_equipment_succeeds(self):
        app = self.app
        app.var_mode.set(config.MODE_REAL_TEST)
        app._on_mode_changed()
        app.equipment_verified_ok = False

        # Simulate Auto-Detect completing: must NOT set equipment_verified_ok = True
        app.msg_queue.put((
            "DETECT_DONE",
            {
                "chamber": {"found": True, "address": "GPIB0::1::INSTR", "idn": "ESPEC"},
                "psu": {"found": True, "address": "GPIB0::5::INSTR", "idn": "E3633A"},
                "inj_psu": {"found": False, "address": "", "idn": ""},
                "gp10": {"found": True, "ip": "192.168.1.10", "port": 34318},
                "scope": {"found": False, "address": "", "idn": ""},
                "logs": ["Simulated detect"],
            },
        ))
        app._poll_queue()
        self.assertFalse(
            app.equipment_verified_ok,
            "Auto-Detect must not bypass Verify Equipment.",
        )

        # Calling on_start() must be blocked with a warning messagebox and not start worker
        with mock.patch("main_gui.messagebox.showwarning") as mock_warn:
            app.on_start()
            mock_warn.assert_called()
            self.assertFalse(app.is_running)


class Test04GraphAndPlottingInvariants(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import tkinter as tk
        import main_gui

        cls.root = tk.Tk()
        cls.root.withdraw()
        cls.app = main_gui.CellShortGUI(cls.root)
        cls.root.update_idletasks()

    @classmethod
    def tearDownClass(cls):
        try:
            cls.root.destroy()
        except Exception:
            pass

    def test_axes_formatting_limits_and_combined_legend(self):
        app = self.app
        # Push synthetic data spanning 14 seconds with 4.20V baseline noise & 0A -> 25A pulse
        app.hist_t = [0.0, 2.0, 5.0, 10.0, 14.0]
        app.hist_tcell = [23.0, 23.1, 23.2, 35.0, 42.0]
        app.hist_tamb = [23.0, 23.0, 23.0, 23.0, 23.0]
        app.hist_v = [4.201, 4.200, 4.202, 0.50, 0.08]
        app.hist_i = [0.0, 0.0, 0.0, 25.0, 5.0]
        app._plot_dirty = True
        app._last_plot_time = 0.0
        app._poll_queue()

        # X-axis must be in seconds (> 14.0, not squished to 0..0.23)
        x0_t, x1_t = app.ax_t.get_xlim()
        x0_v, x1_v = app.ax_v.get_xlim()
        self.assertEqual(x0_t, 0.0)
        self.assertGreaterEqual(x1_t, 14.0)
        self.assertEqual(x0_v, 0.0)
        self.assertGreaterEqual(x1_v, 14.0)

        # Voltage Y-axis: useOffset=False and floor at 0.0 V
        self.assertFalse(app.ax_v.yaxis.get_major_formatter().get_useOffset())
        v0, v1 = app.ax_v.get_ylim()
        self.assertEqual(v0, 0.0)
        self.assertGreaterEqual(v1, 4.5)

        # Current Y-axis: anchored at 0.0 A
        i0, i1 = app.ax_i.get_ylim()
        self.assertEqual(i0, 0.0)
        self.assertGreaterEqual(i1, 25.0)

        # Combined legend on bottom graph has both Voltage (V) and Current (A)
        leg = app.ax_v.get_legend()
        self.assertIsNotNone(leg)
        labels = [t.get_text() for t in leg.get_texts()]
        self.assertIn("Voltage (V)", labels)
        self.assertIn("Current (A)", labels)


class Test05SimulationEngineSafetyAndExport(unittest.TestCase):
    def _base_params(self, log_dir, **overrides):
        p = {
            "mode": config.MODE_SIMULATION,
            "sample_id": "SMOKE_TEST_CELL",
            "log_dir": log_dir,
            "use_chamber": False,
            "use_scope": False,
            "target_temp": 23.0,
            "soak_min": 0.0,
            "pre_short_delay_s": 0.0,
            "mosfet_v": 12.0,
            "shunt_ratio": 10.0,
            "auto_cutoff": True,
            "fast_forward": True,
            "chamber_gpib": config.DEFAULT_CHAMBER_GPIB,
            "psu_gpib": config.DEFAULT_PSU_GPIB,
            "psu_profile": config.DEFAULT_PSU_PROFILE,
            "psu_channel": 1,
            "gp10_ip": config.DEFAULT_GP10_IP,
            "gp10_port": config.DEFAULT_GP10_PORT,
            "datalogger_profile": config.DEFAULT_DATALOGGER_PROFILE,
            "scope_gpib": config.DEFAULT_SCOPE_GPIB,
            "scope_profile": config.DEFAULT_SCOPE_PROFILE,
            "gp10_core_channels": list(config.DEFAULT_GP10_CORE_CHANNELS),
            "gp10_extra_channels": [],
            "scope_cfg": dict(config.DEFAULT_SCOPE_CONFIG),
        }
        p.update(overrides)
        return p

    def test_fast_sim_pass_debounce_and_xlsx_export(self):
        tmp_dir = tempfile.mkdtemp(prefix="smoke_logs_", dir=os.path.join(BASE_DIR, "test_logs"))
        try:
            q = queue.Queue()
            stop_ev = threading.Event()
            eng = test_engine.AutomationEngine(q, stop_ev)
            p = self._base_params(tmp_dir)
            eng.run_sequence(p)

            done_info = None
            data_times = []
            while not q.empty():
                tag, payload = q.get_nowait()
                if tag == "DATA":
                    data_times.append(payload[0])
                elif tag == "DONE":
                    done_info = payload

            self.assertIsNotNone(done_info)
            self.assertIn("PASS", done_info.get("verdict", "").upper())
            # Elapsed times must be strictly in seconds and span the full 120s short-circuit logging window
            self.assertGreaterEqual(max(data_times), config.DEFAULT_SHORT_DURATION_S)
            # Valid .xlsx report generated inside simulation/ subfolder
            xlsx_path = done_info.get("file_path")
            self.assertTrue(xlsx_path and os.path.isfile(xlsx_path) and xlsx_path.endswith(".xlsx"))
            self.assertEqual(
                os.path.normpath(os.path.dirname(xlsx_path)),
                os.path.normpath(os.path.join(tmp_dir, config.LOG_SUBFOLDER_SIMULATION)),
            )
            # Verify all 4 subfolder routing rules
            self.assertTrue(
                config.get_log_output_dir(tmp_dir, config.MODE_REAL_TEST).endswith(config.LOG_SUBFOLDER_SHORT_TEST)
            )
            self.assertTrue(
                config.get_log_output_dir(tmp_dir, config.MODE_VERIFY_RES_REAL).endswith(config.LOG_SUBFOLDER_VERIFY_RES)
            )
            self.assertEqual(
                os.path.normpath(config.get_log_output_dir(tmp_dir, config.MODE_REAL_TEST, is_scope=True)),
                os.path.normpath(os.path.join(tmp_dir, config.LOG_SUBFOLDER_SCOPE)),
            )
            self.assertEqual(
                os.path.normpath(config.get_log_output_dir(tmp_dir, config.MODE_HW_DRY_RUN, is_scope=True)),
                os.path.normpath(os.path.join(tmp_dir, config.LOG_SUBFOLDER_SCOPE)),
            )
            self.assertTrue(
                config.get_log_output_dir(tmp_dir, config.MODE_SIMULATION, is_scope=True).endswith(
                    os.path.join(config.LOG_SUBFOLDER_SIMULATION, config.LOG_SUBFOLDER_SCOPE)
                )
            )
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    def test_real_verify_resistance_only_and_pass_fail_logic(self):
        # Confirm no simulation resistance verification path exists in SimulatedHardware or config
        self.assertFalse(hasattr(config, "MODE_VERIFY_RES_SIM"))
        self.assertFalse(hasattr(hardware_sim.SimulatedHardware, "connect_resistance_mode"))
        self.assertTrue(config.is_verify_resistance_mode(config.MODE_VERIFY_RES_REAL))
        self.assertFalse(config.is_verify_resistance_mode(config.MODE_SIMULATION))

        # Test real VERIFY RESISTANCE (< 3mOhm) calculation & PASS logic using a lightweight RealHardware mock
        tmp_dir = tempfile.mkdtemp(prefix="smoke_res_", dir=os.path.join(BASE_DIR, "test_logs"))
        try:
            class _MockRealResHW:
                def __init__(self, shunt_ratio=10.0):
                    self.shunt_ratio = shunt_ratio
                    self.mosfet_on = False
                    self.inj_on = False

                def connect_resistance_mode(self, _cfg):
                    return "MOCK REAL RES CONNECTED"

                def verify_psu_off(self, retries=3):
                    self.mosfet_on = False
                    return True

                def verify_injection_psu_off(self, retries=3):
                    self.inj_on = False
                    return True

                def set_gp10_channel_map(self, _core, _extra):
                    pass

                def set_mosfet_psu(self, _v, _i, turn_on, retries=3):
                    self.mosfet_on = bool(turn_on)
                    return True

                def set_injection_psu(self, _v, _i, turn_on, retries=3):
                    self.inj_on = bool(turn_on)
                    return True

                def read_gp10_data(self, fast_forward=False, elec_only=False):
                    # 10.0 A injected across 2.0 mOhm loop => 0.020 V drop, 1.0 mV shunt
                    return (25.0, 24.5, 0.020, 1.0, 10.0, {})

                def close(self):
                    self.inj_on = False
                    self.mosfet_on = False

            q = queue.Queue()
            stop_ev = threading.Event()
            eng = test_engine.AutomationEngine(q, stop_ev)
            p = self._base_params(tmp_dir)
            p.update({
                "mode": config.MODE_VERIFY_RES_REAL,
                "verify_warmup_s": 0.05,
                "verify_duration_s": 1.2,
                "auto_config_gp10": False,
            })

            with mock.patch.object(test_engine, "RealHardware", _MockRealResHW):
                eng.run_sequence(p)

            done_info = None
            while not q.empty():
                tag, payload = q.get_nowait()
                if tag == "DONE":
                    done_info = payload

            self.assertIsNotNone(done_info)
            self.assertIn("PASS", done_info.get("verdict", "").upper())
            xlsx_path = done_info.get("file_path")
            self.assertTrue(xlsx_path and os.path.isfile(xlsx_path) and xlsx_path.endswith(".xlsx"))
            self.assertEqual(
                os.path.normpath(os.path.dirname(xlsx_path)),
                os.path.normpath(os.path.join(tmp_dir, config.LOG_SUBFOLDER_VERIFY_RES)),
            )
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    def test_overheat_cutoff_and_emergency_stop_verify_psu_off(self):
        tmp_dir = tempfile.mkdtemp(prefix="smoke_safety_", dir=os.path.join(BASE_DIR, "test_logs"))
        try:
            # 1) Overheat (>130C) triggers verify_psu_off
            q = queue.Queue()
            stop_ev = threading.Event()
            eng = test_engine.AutomationEngine(q, stop_ev)
            p = self._base_params(tmp_dir)

            orig_sim_cls = hardware_sim.SimulatedHardware
            created_hws = []

            def _tracked_sim(*args, **kwargs):
                hw = orig_sim_cls(*args, **kwargs)
                hw.inject_overheat = True
                hw.verify_psu_off = mock.MagicMock(wraps=hw.verify_psu_off)
                created_hws.append(hw)
                return hw

            with mock.patch.object(test_engine, "SimulatedHardware", side_effect=_tracked_sim):
                eng.run_sequence(p)

            self.assertEqual(len(created_hws), 1)
            self.assertGreaterEqual(created_hws[0].verify_psu_off.call_count, 1)
            self.assertFalse(created_hws[0].mosfet_on)

            # 2) Emergency Stop triggers verify_psu_off
            q2 = queue.Queue()
            stop_ev2 = threading.Event()
            eng2 = test_engine.AutomationEngine(q2, stop_ev2)
            created_hws2 = []

            def _tracked_sim2(*args, **kwargs):
                hw = orig_sim_cls(*args, **kwargs)
                hw.verify_psu_off = mock.MagicMock(wraps=hw.verify_psu_off)
                created_hws2.append(hw)
                return hw

            def _trigger_stop():
                time.sleep(0.6)
                stop_ev2.set()

            t = threading.Thread(target=_trigger_stop, daemon=True)
            t.start()
            with mock.patch.object(test_engine, "SimulatedHardware", side_effect=_tracked_sim2):
                eng2.run_sequence(p)
            t.join(timeout=2.0)

            self.assertEqual(len(created_hws2), 1)
            self.assertGreaterEqual(created_hws2[0].verify_psu_off.call_count, 1)
            self.assertFalse(created_hws2[0].mosfet_on)
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    def test_simulated_post_test_oscilloscope_capture(self):
        tmp_dir = tempfile.mkdtemp(prefix="smoke_scope_", dir=os.path.join(BASE_DIR, "test_logs"))
        try:
            q = queue.Queue()
            stop_ev = threading.Event()
            eng = test_engine.AutomationEngine(q, stop_ev)
            p = self._base_params(tmp_dir, use_scope=True)
            eng.run_sequence(p)

            done_info = None
            while not q.empty():
                tag, payload = q.get_nowait()
                if tag == "DONE":
                    done_info = payload

            self.assertIsNotNone(done_info)
            xlsx_path = done_info.get("file_path")
            self.assertTrue(xlsx_path and os.path.isfile(xlsx_path))
            base_name = os.path.splitext(os.path.basename(xlsx_path))[0]

            sim_dir = os.path.dirname(xlsx_path)
            sim_scope_dir = os.path.join(sim_dir, config.LOG_SUBFOLDER_SCOPE)
            png_path = os.path.join(sim_scope_dir, f"{base_name}_scope.png")
            csv_path = os.path.join(sim_scope_dir, f"{base_name}_scope.csv")
            self.assertTrue(os.path.isfile(png_path), f"Missing scope PNG: {png_path}")
            self.assertGreater(os.path.getsize(png_path), 0)
            self.assertTrue(os.path.isfile(csv_path), f"Missing scope CSV: {csv_path}")
            self.assertGreater(os.path.getsize(csv_path), 0)
            with open(csv_path, "r", encoding="utf-8") as f_csv:
                header_line = f_csv.readline().strip()
                first_row = f_csv.readline().strip().split(",")
            self.assertEqual(header_line, "Time_s,Elapsed_s,CH1_Volt_V,CH2_Shunt_V,Current_A")
            self.assertAlmostEqual(float(first_row[1]), 0.0, places=5)

            # Real oscilloscope folder must NOT be contaminated by simulation
            real_scope_dir = os.path.join(tmp_dir, config.LOG_SUBFOLDER_SCOPE)
            self.assertFalse(os.path.exists(real_scope_dir))
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)


class Test06CodeHygiene(unittest.TestCase):
    def test_no_forbidden_terms_in_production_py(self):
        forbidden = [
            (re.compile(r"WI-0141", re.IGNORECASE), "WI-0141"),
            (re.compile(r"GPIB\s*\+\s*LAN", re.IGNORECASE), "GPIB + LAN"),
            (re.compile(r"GPIB\s*&\s*LAN", re.IGNORECASE), "GPIB & LAN"),
        ]
        # Check for UI/log string literals using "Core" for datalogger channels
        core_ui_re = re.compile(r'["\'][^"\']*\bCore\b[^"\']*["\']')
        hits = []
        for path in _all_production_py_files():
            rel = os.path.relpath(path, BASE_DIR)
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                for lineno, line in enumerate(f, 1):
                    for rx, label in forbidden:
                        if rx.search(line):
                            hits.append(f"{rel}:{lineno} contains forbidden '{label}': {line.strip()}")
                    if core_ui_re.search(line):
                        hits.append(f"{rel}:{lineno} contains 'Core' in string literal: {line.strip()}")

        self.assertEqual(hits, [], "Code hygiene violations found:\n" + "\n".join(hits))


class Test07ScopeCustomConfig(unittest.TestCase):
    def test_parse_timebase_and_vertical_scale(self):
        self.assertAlmostEqual(config.parse_timebase_s("15ms/div"), 0.015, places=9)
        self.assertAlmostEqual(config.parse_timebase_s("250us/div"), 0.00025, places=9)
        self.assertAlmostEqual(config.parse_timebase_s("0.005"), 0.005, places=9)
        with self.assertRaises(ValueError):
            config.parse_timebase_s("0ms/div")
        with self.assertRaises(ValueError):
            config.parse_timebase_s("bad_tb")

        self.assertAlmostEqual(config.parse_volts_per_div("15mV/div"), 0.015, places=9)
        self.assertAlmostEqual(config.parse_volts_per_div("1.5V/div"), 1.5, places=9)
        with self.assertRaises(ValueError):
            config.parse_volts_per_div("-5mV/div")
        with self.assertRaises(ValueError):
            config.parse_volts_per_div("abc")

    def test_active_only_channel_scpi_and_trigger_validation(self):
        from src.drivers.oscilloscope import KeysightInfiniiVisionScope, _resolve_scope_params

        cfg = config.normalize_scope_config({
            "timebase_s": 0.015,
            "channels": [
                {"ch": 1, "active": True, "probe": 1, "scale_v": 1.5},
                {"ch": 2, "active": True, "probe": 1, "scale_v": 0.02},
                {"ch": 3, "active": False, "probe": 10, "scale_v": 2.0},
                {"ch": 4, "active": False, "probe": 1, "scale_v": 1.0},
            ],
            "trigger_source": 1,
            "trigger_slope": "Rising",
            "trigger_level_v": 2.5,
        })
        self.assertEqual(config.validate_scope_config(cfg), [])
        self.assertEqual(config.get_active_scope_channels(cfg), [1, 2])

        # Out-of-range trigger level rejected
        bad_cfg = dict(cfg, trigger_level_v=99.0)
        self.assertTrue(len(config.validate_scope_config(bad_cfg)) > 0)

        # Mock VISA instrument to verify Active-only SCPI commands
        written = []

        class _FakeScope:
            def write(self, cmd):
                written.append(cmd)

            def query(self, cmd):
                if "ERR" in cmd.upper():
                    return '+0,"No error"'
                if "PROB" in cmd.upper():
                    return "1"
                return "0"

        drv = KeysightInfiniiVisionScope()
        p = _resolve_scope_params(cfg, initial_ocv=4.2, shunt_ratio=10.0)
        drv.configure_scope(_FakeScope(), p)

        self.assertIn(":CHANnel1:DISPlay ON", written)
        self.assertIn(":CHANnel1:SCALe 1.5", written)
        self.assertIn(":CHANnel2:DISPlay ON", written)
        self.assertIn(":CHANnel2:SCALe 0.02", written)
        self.assertIn(":CHANnel3:DISPlay OFF", written)
        self.assertIn(":CHANnel4:DISPlay OFF", written)
        self.assertFalse(any(c.startswith(":CHANnel3:SCALe") for c in written))
        self.assertFalse(any(c.startswith(":CHANnel4:SCALe") for c in written))
        self.assertIn(":TIMebase:SCALe 0.015", written)
        self.assertIn(":TRIGger:EDGE:SOURce CHANnel1", written)
        self.assertIn(":TRIGger:EDGE:SLOPe POSitive", written)
        self.assertIn(":TRIGger:EDGE:LEVel 2.5", written)

    def test_scope_config_json_persistence(self):
        tmp = tempfile.mkdtemp(prefix="smoke_scfg_", dir=os.path.join(BASE_DIR, "test_logs"))
        try:
            fp = os.path.join(tmp, "scope_settings.json")
            cfg = config.normalize_scope_config({"timebase_s": 0.002, "trigger_level_v": 2.8, "trigger_slope": "Rising"})
            self.assertTrue(config.save_scope_config(cfg, path=fp))
            loaded = config.load_scope_config(path=fp)
            self.assertAlmostEqual(loaded["timebase_s"], 0.002, places=9)
            self.assertAlmostEqual(loaded["trigger_level_v"], 2.8, places=6)
            self.assertEqual(loaded["trigger_slope"], "Rising")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_yokogawa_gp10_srange_command_order(self):
        from src.drivers.datalogger import YokogawaGPDriver

        cmd_1v = YokogawaGPDriver.format_range_cmd(
            {"ch": "0003", "mode": "VOLT", "range": "1V", "span": (0.0, 1.0)}
        )
        self.assertEqual(cmd_1v, "SRangeAI,0003,VOLT,1V,OFF,0.0000,1.0000")

        cmd_6v = YokogawaGPDriver.format_range_cmd(
            {"ch": "0003", "mode": "DCV", "range": "6V", "span": (-6.0, 6.0)}
        )
        self.assertEqual(cmd_6v, "SRangeAI,0003,VOLT,6V,OFF,-6.000,6.000")

        cmd_60mv = YokogawaGPDriver.format_range_cmd(
            {"ch": "0004", "mode": "VOLT", "range": "60mV", "span": (-60.0, 60.0)}
        )
        self.assertEqual(cmd_60mv, "SRangeAI,0004,VOLT,60mV,OFF,-60.00,60.00")

        cmd_tc_k = YokogawaGPDriver.format_range_cmd(
            {"ch": "0001", "mode": "TC", "range": "K", "span": (-200.0, 1370.0)}
        )
        self.assertEqual(cmd_tc_k, "SRangeAI,0001,TC,K,OFF,-200.0,1370.0")
        self.assertFalse(cmd_tc_k.startswith("SRangeTC"))

        # Unconfigured TC range falls back cleanly to Type J
        cmd_tc_default = YokogawaGPDriver.format_range_cmd({"ch": "0001", "mode": "TC"})
        self.assertEqual(cmd_tc_default, "SRangeAI,0001,TC,J,OFF,-50.0,300.0")
        self.assertEqual(config.DEFAULT_TC_TYPE, "J")

        # Verify default primary channels dynamically format to valid SRangeAI commands (Type J default)
        default_cmds = [YokogawaGPDriver.format_range_cmd(c) for c in config.DEFAULT_GP10_CORE_CHANNELS]
        self.assertEqual(
            default_cmds,
            [
                "SRangeAI,0001,TC,J,OFF,-50.0,300.0",
                "SRangeAI,0002,TC,J,OFF,-50.0,300.0",
                "SRangeAI,0003,VOLT,6V,OFF,-6.000,6.000",
                "SRangeAI,0004,VOLT,60mV,OFF,-60.00,60.00",
            ],
        )


    def test_scope_bw_limit_offset_trigger_pos_and_read_from_scope(self):
        # 1) Parse/format signed Trigger Position
        self.assertAlmostEqual(config.parse_time_offset_s("-150ms"), -0.15, places=6)
        self.assertAlmostEqual(config.parse_time_offset_s("0ms"), 0.0, places=6)
        self.assertAlmostEqual(config.parse_time_offset_s("50us"), 5e-5, places=9)
        self.assertEqual(config.format_time_offset(-0.15), "-150ms")
        self.assertEqual(config.format_time_offset(0.0), "0ms")

        # 2) KeysightInfiniiVisionScope sends BWLimit, OFFSet, COUPling DC, POSition, SWEep NORMal
        written = []
        responses = {
            ":SYSTem:ERRor?": '+0,"No error"',
            ":CHANnel1:PROBe?": "1.0",
            ":CHANnel2:PROBe?": "1.0",
            ":TIMebase:SCALe?": "0.02",
            ":TIMebase:POSition?": "-0.15",
            ":ACQuire:TYPE?": "HRES",
            ":CHANnel1:DISPlay?": "1",
            ":CHANnel1:SCALe?": "1.0",
            ":CHANnel1:BWLimit?": "1",
            ":CHANnel1:OFFSet?": "1.5",
            ":CHANnel2:DISPlay?": "1",
            ":CHANnel2:SCALe?": "0.02",
            ":CHANnel2:BWLimit?": "0",
            ":CHANnel2:OFFSet?": "-0.02",
            ":CHANnel3:DISPlay?": "0",
            ":CHANnel3:PROBe?": "1.0",
            ":CHANnel3:SCALe?": "1.0",
            ":CHANnel3:BWLimit?": "0",
            ":CHANnel3:OFFSet?": "0.0",
            ":CHANnel4:DISPlay?": "0",
            ":CHANnel4:PROBe?": "1.0",
            ":CHANnel4:SCALe?": "1.0",
            ":CHANnel4:BWLimit?": "0",
            ":CHANnel4:OFFSet?": "0.0",
            ":TRIGger:EDGE:SOURce?": "CHAN1",
            ":TRIGger:EDGE:SLOPe?": "NEG",
            ":TRIGger:EDGE:LEVel?": "2.8",
        }

        class _FakeScope:
            def write(self, cmd):
                written.append(cmd)

            def query(self, cmd):
                return responses[cmd]

        from src.drivers.oscilloscope import KeysightInfiniiVisionScope, _resolve_scope_params
        drv = KeysightInfiniiVisionScope()
        fake = _FakeScope()
        cfg = config.normalize_scope_config({
            "timebase_s": 0.02,
            "trigger_position_s": -0.15,
            "acquisition_mode": "High Res",
            "channels": [
                {"ch": 1, "active": True, "probe": 1, "scale_v": 1.0, "bw_limit": "20 MHz", "offset_v": 1.5},
                {"ch": 2, "active": True, "probe": 1, "scale_v": 0.02, "bw_limit": "Off", "offset_v": -0.02},
                {"ch": 3, "active": False, "probe": 1, "scale_v": 1.0, "bw_limit": "Off", "offset_v": 0.0},
                {"ch": 4, "active": False, "probe": 1, "scale_v": 1.0, "bw_limit": "Off", "offset_v": 0.0},
            ],
            "trigger_source": 1,
            "trigger_slope": "Falling",
            "trigger_level_v": 2.8,
        })
        drv.configure_scope(fake, _resolve_scope_params(cfg, 4.2, 10.0))
        self.assertIn(":CHANnel1:COUPling DC", written)
        self.assertIn(":CHANnel1:BWLimit ON", written)
        self.assertIn(":CHANnel2:BWLimit OFF", written)
        self.assertIn(":CHANnel1:OFFSet 1.5", written)
        self.assertIn(":TIMebase:POSition -0.15", written)
        self.assertIn(":ACQuire:TYPE HRES", written)
        self.assertIn(":TRIGger:SWEep NORMal", written)
        # SCPI ordering: :TRIGger:EDGE:LEVel must be sent last
        self.assertTrue(written[-1].startswith(":TRIGger:EDGE:LEVel "))

        # 3) Two-way sync: read_scope_settings() parses SCPI queries cleanly
        read_back = drv.read_scope_settings(fake)
        self.assertAlmostEqual(read_back["timebase_s"], 0.02, places=6)
        self.assertAlmostEqual(read_back["trigger_position_s"], -0.15, places=6)
        self.assertEqual(read_back["acquisition_mode"], "High Res")
        self.assertEqual(read_back["channels"][0]["bw_limit"], "20 MHz")
        self.assertAlmostEqual(read_back["channels"][0]["offset_v"], 1.5, places=6)
        self.assertEqual(read_back["channels"][1]["bw_limit"], "Off")
        self.assertAlmostEqual(read_back["channels"][1]["offset_v"], -0.02, places=6)
        self.assertEqual(read_back["trigger_source"], 1)
        self.assertEqual(read_back["trigger_slope"], "Falling")
        self.assertAlmostEqual(read_back["trigger_level_v"], 2.8, places=6)

        # 4) SimulatedHardware stub returns normalized config & legacy fallback works
        sim = hardware_sim.SimulatedHardware()
        sim_cfg = sim.read_scope_settings()
        self.assertIn("trigger_position_s", sim_cfg)
        self.assertEqual(sim_cfg["acquisition_mode"], "Normal")
        self.assertEqual(len(sim_cfg["channels"]), 4)
        legacy = config.normalize_scope_config({"preset_name": "Old Preset", "timebase_s": 0.05})
        self.assertEqual(legacy["acquisition_mode"], "Normal")
        self.assertEqual(legacy["trigger_position_s"], 0.0)
        self.assertEqual(legacy["channels"][0]["bw_limit"], "Off")
        self.assertEqual(legacy["channels"][0]["offset_v"], 0.0)


class Test08PSUBeepNotification(unittest.TestCase):
    def test_mosfet_on_sends_syst_beep_and_ignores_visa_error(self):
        from src.drivers import hardware_real

        written = []

        class _FakePSU:
            def __init__(self, fail_beep=False):
                self.fail_beep = fail_beep

            def write(self, cmd):
                written.append(cmd)
                if cmd == "SYST:BEEP" and self.fail_beep:
                    raise RuntimeError("VI_ERROR_INV_EXPR: Undefined header SYST:BEEP")

            def query(self, cmd):
                if "OUTP?" in cmd.upper():
                    return "0"
                return "0"

        # Case 1: Normal PSU supporting SYST:BEEP -> OUTP ON then SYST:BEEP
        hw = hardware_real.RealHardware()
        hw.psu = _FakePSU(fail_beep=False)
        ok = hw.set_mosfet_psu(12.0, 0.10, turn_on=True)
        self.assertTrue(ok)
        self.assertIn("OUTP ON", written)
        self.assertIn("SYST:BEEP", written)
        self.assertLess(written.index("OUTP ON"), written.index("SYST:BEEP"))

        # Case 2: PSU raises VISA error on SYST:BEEP -> OUTP ON still succeeds cleanly
        written.clear()
        hw.psu = _FakePSU(fail_beep=True)
        ok_err = hw.set_mosfet_psu(12.0, 0.10, turn_on=True)
        self.assertTrue(ok_err)
        self.assertIn("OUTP ON", written)
        self.assertIn("SYST:BEEP", written)

        # Case 3: OUTP OFF does NOT send SYST:BEEP
        written.clear()
        ok_off = hw.set_mosfet_psu(0.0, 0.0, turn_on=False)
        self.assertTrue(ok_off)
        self.assertNotIn("SYST:BEEP", written)

        # Case 4: Hardware Dry-Run (beep_enabled=False) stays completely silent (no SYST:BEEP)
        written.clear()
        hw.psu = _FakePSU(fail_beep=False)
        hw.beep_enabled = False
        ok_dry = hw.set_mosfet_psu(12.0, 0.10, turn_on=True)
        hw.beep()
        self.assertTrue(ok_dry)
        self.assertNotIn("SYST:BEEP", written)

        # Case 5: winsound is strictly restricted to hardware_sim.py (never in real/engine/gui)
        for py_path in _all_production_py_files():
            if os.path.basename(py_path) == "hardware_sim.py":
                continue
            with open(py_path, "r", encoding="utf-8") as fh:
                self.assertNotIn("winsound", fh.read(), f"Unexpected winsound in {py_path}")

    def test_periodic_beep_during_short_circuit_and_stops_on_off(self):
        # Verify SimulatedHardware has a safe no-op beep() and AutomationEngine invokes it periodically
        q = queue.Queue()
        stop_ev = threading.Event()
        eng = test_engine.AutomationEngine(q, stop_ev)
        sim_hw = hardware_sim.SimulatedHardware()
        eng.hw = sim_hw

        beep_states = []
        orig_beep = sim_hw.beep

        def _track_beep():
            beep_states.append(sim_hw.mosfet_on)
            return orig_beep()

        sim_hw.beep = _track_beep

        # Advance monotonic clock by 1.6s per call so periodic beep triggers quickly without sleeping
        fake_t = [100.0]

        def _fake_monotonic():
            fake_t[0] += 1.6
            return fake_t[0]

        params = {
            "mosfet_v": 12.0,
            "short_duration_s": 12.0,
            "fast_forward": True,
            "use_scope": False,
            "auto_cutoff": True,
        }
        eng.params = dict(params)

        def _dummy_record(*_args, **_kwargs):
            pass

        with mock.patch.object(test_engine.time, "monotonic", side_effect=_fake_monotonic):
            eng._run_short_circuit(params, 100.0, 25.0, "Scope", [], None, None, _dummy_record)

        # Periodic beep must have fired while MOSFET was ON
        self.assertGreaterEqual(len(beep_states), 2)
        self.assertTrue(all(beep_states))

        # After turning MOSFET OFF, no further beeps occur
        count_before_off = len(beep_states)
        sim_hw.set_mosfet_psu(0.0, 0.0, turn_on=False)
        self.assertFalse(sim_hw.mosfet_on)
        self.assertEqual(len(beep_states), count_before_off)

        # Verify winsound.Beep errors are handled gracefully in non-blocking daemon thread
        sim_hw_err = hardware_sim.SimulatedHardware()
        sim_hw_err._silent_in_tests = False
        fake_winsound = mock.MagicMock()
        fake_winsound.Beep.side_effect = RuntimeError("speaker unavailable")
        with mock.patch.object(hardware_sim, "winsound", fake_winsound):
            sim_hw_err.beep()
            time.sleep(0.05)
        fake_winsound.Beep.assert_called_once_with(1200, 150)

    def test_pre_short_live_countdown_and_clean_abort(self):
        # 1) Normal PRE_SHORT countdown emits decreasing remaining_s and transitions to SHORT_ACTIVE
        q = queue.Queue()
        stop_ev = threading.Event()
        eng = test_engine.AutomationEngine(q, stop_ev)
        eng.hw = hardware_sim.SimulatedHardware()
        params = {
            "pre_short_delay_s": 0.45,
            "fast_forward": False,
            "use_scope": False,
        }
        eng.params = dict(params)

        def _dummy_record(*_args, **_kwargs):
            pass

        eng._run_pre_short(params, time.monotonic(), 4.2, None, None, _dummy_record)

        pre_short_rems = []
        final_state = None
        while not q.empty():
            tag, payload = q.get_nowait()
            if tag == "SOAK_TIMER":
                rem_s, _tot_s, st = payload
                if st == "PRE_SHORT":
                    pre_short_rems.append(rem_s)
                final_state = st

        self.assertGreaterEqual(len(pre_short_rems), 2)
        self.assertGreater(pre_short_rems[0], pre_short_rems[-1])
        self.assertEqual(final_state, "SHORT_ACTIVE")

        # 2) Mid-countdown stop raises InterruptedError cleanly and emits RESET
        q2 = queue.Queue()
        stop_ev2 = threading.Event()
        eng2 = test_engine.AutomationEngine(q2, stop_ev2)
        eng2.hw = hardware_sim.SimulatedHardware()
        params2 = {
            "pre_short_delay_s": 5.0,
            "fast_forward": False,
            "use_scope": False,
        }
        eng2.params = dict(params2)

        def _trigger_stop():
            time.sleep(0.2)
            stop_ev2.set()

        t_stop = threading.Thread(target=_trigger_stop, daemon=True)
        t_stop.start()
        with self.assertRaises(InterruptedError):
            eng2._run_pre_short(params2, time.monotonic(), 4.2, None, None, _dummy_record)
        t_stop.join(timeout=1.0)

        states2 = []
        while not q2.empty():
            tag, payload = q2.get_nowait()
            if tag == "SOAK_TIMER":
                states2.append(payload[2])
        self.assertIn("RESET", states2)

    def test_unified_timer_card_and_all_phase_countdowns(self):
        # 1) Verify UI layout uses "TIMER" header and has no "SOAK TIMER" GUI card label
        with open(os.path.join(BASE_DIR, "src", "ui", "panel_builder.py"), "r", encoding="utf-8") as fh:
            gui_src = fh.read()
        self.assertIn('text="TIMER"', gui_src)
        self.assertNotIn('text="SOAK TIMER"', gui_src)

        # 2) Verify SOAKING, PRE_SHORT, and SHORT_CIRCUIT emit decreasing countdowns and RESET on completion
        q = queue.Queue()
        stop_ev = threading.Event()
        eng = test_engine.AutomationEngine(q, stop_ev)
        eng.hw = hardware_sim.SimulatedHardware()
        params = {
            "use_chamber": True,
            "target_temp": 25.0,
            "soak_min": 0.05,
            "pre_short_delay_s": 2.5,
            "short_duration_s": 12.0,
            "mosfet_v": 12.0,
            "auto_cutoff": True,
            "fast_forward": True,
            "use_scope": False,
        }
        eng.params = dict(params)

        def _dummy_record(*_args, **_kwargs):
            pass

        eng._run_soaking(params, time.monotonic(), 25.0, 25.0, None, None, _dummy_record)
        eng._run_pre_short(params, time.monotonic(), 4.2, None, None, _dummy_record)
        eng._run_short_circuit(params, time.monotonic(), 25.0, "Scope", [], None, None, _dummy_record)

        soak_rems = []
        pre_rems = []
        short_rems = []
        last_state = None
        while not q.empty():
            tag, payload = q.get_nowait()
            if tag == "SOAK_TIMER":
                rem_s, _tot_s, st = payload
                if st == "ACTIVE":
                    soak_rems.append(rem_s)
                elif st == "PRE_SHORT":
                    pre_rems.append(rem_s)
                elif st == "SHORT_ACTIVE":
                    short_rems.append(rem_s)
                last_state = st

        self.assertTrue(len(soak_rems) >= 1)
        self.assertTrue(len(pre_rems) >= 2 and pre_rems[0] > pre_rems[-1])
        self.assertTrue(len(short_rems) >= 2 and short_rems[0] > short_rems[-1])
        self.assertEqual(last_state, "RESET")


class Test09CustomTemperatureSafety(unittest.TestCase):
    def test_presets_valid_custom_and_out_of_range_guards(self):
        from src.drivers import hardware_real

        # 1) All 4 presets remain intact and valid
        self.assertEqual(set(config.TEMP_PRESETS.values()), {60.0, 23.0, -20.0, -17.0})
        for preset_val in config.TEMP_PRESETS.values():
            self.assertEqual(config.validate_test_temp(preset_val), preset_val)

        # 2) Valid custom temperatures including exact boundaries (-40, 0, 25.5, 80)
        sim_hw = hardware_sim.SimulatedHardware()
        real_hw = hardware_real.RealHardware()
        written_cmds = []

        class _FakeChamber:
            def write(self, cmd):
                written_cmds.append(cmd)

        real_hw.chamber = _FakeChamber()
        for raw, expected in [("-40", -40.0), ("0", 0.0), ("25.5", 25.5), ("80", 80.0)]:
            self.assertEqual(config.validate_test_temp(raw), expected)
            sim_hw.set_chamber_temp(raw)
            self.assertEqual(sim_hw.target_temp, expected)
            written_cmds.clear()
            real_hw.set_chamber_temp(raw)
            self.assertIn(f"TEMP,S{expected:.1f}", written_cmds)
            self.assertIn("MODE,CONSTANT", written_cmds)

        # Filename-safe tags
        self.assertEqual(config.format_temp_tag(60.0), "60C")
        self.assertEqual(config.format_temp_tag(-35.0), "-35C")
        self.assertEqual(config.format_temp_tag(25.5), "25p5C")

        # 3) Out-of-range and invalid strings rejected by validator, chamber drivers, and engine
        eng = test_engine.AutomationEngine(queue.Queue(), threading.Event())
        for bad in ("-40.1", "-50", "80.1", "100", "", "abc", "nan", "inf", -40.1, 80.1):
            with self.assertRaises(ValueError):
                config.validate_test_temp(bad)
            written_cmds.clear()
            with self.assertRaises(ValueError):
                real_hw.set_chamber_temp(bad)
            self.assertEqual(written_cmds, [])
            with self.assertRaises(ValueError):
                sim_hw.set_chamber_temp(bad)
            with self.assertRaises(ValueError):
                eng.update_params({"target_temp": bad})

    def test_gui_custom_temp_dropdown_visibility_locking_and_validation(self):
        import tkinter as tk
        import main_gui

        root = tk.Tk()
        root.withdraw()
        try:
            app = main_gui.CellShortGUI(root)
            app.var_use_chamber.set(True)
            app._on_toggle_chamber()
            app.var_temp_preset.set(next(iter(config.TEMP_PRESETS.keys())))
            app._on_temp_preset_changed()
            vals = list(app.cmb_temp_preset["values"])
            self.assertIn(config.TEMP_PRESET_CUSTOM, vals)
            for k in config.TEMP_PRESETS.keys():
                self.assertIn(k, vals)

            # Hidden & disabled when a preset is selected
            self.assertEqual(app.frm_custom_temp.winfo_manager(), "")
            self.assertEqual(str(app.ent_custom_temp.cget("state")), "disabled")

            # Selecting Custom shows and enables the entry
            app.var_temp_preset.set(config.TEMP_PRESET_CUSTOM)
            app._on_temp_preset_changed()
            self.assertEqual(app.frm_custom_temp.winfo_manager(), "grid")
            self.assertEqual(str(app.ent_custom_temp.cget("state")), "normal")

            # Locking during test (RUNNING -> PAUSED -> RESUMED -> IDLE) keeps Test Temp & Custom Temp disabled
            app.is_running = True
            app._set_test_params_state(False)
            self.assertEqual(str(app.cmb_temp_preset.cget("state")), "disabled")
            self.assertEqual(str(app.ent_custom_temp.cget("state")), "disabled")

            # PAUSED: other params unlock, but Test Temp & Custom Temp MUST remain disabled
            app.on_pause_resume()
            self.assertTrue(app.pause_event.is_set())
            self.assertEqual(str(app.cmb_temp_preset.cget("state")), "disabled")
            self.assertEqual(str(app.ent_custom_temp.cget("state")), "disabled")

            # RESUMED: still disabled
            app.on_pause_resume()
            self.assertFalse(app.pause_event.is_set())
            self.assertEqual(str(app.cmb_temp_preset.cget("state")), "disabled")
            self.assertEqual(str(app.ent_custom_temp.cget("state")), "disabled")

            # IDLE: re-enabled cleanly
            app.is_running = False
            app._set_test_params_state(True)
            self.assertEqual(str(app.cmb_temp_preset.cget("state")), "readonly")
            self.assertEqual(str(app.ent_custom_temp.cget("state")), "normal")

            # Valid custom temp resolves cleanly
            app.var_custom_temp.set("25.5")
            parsed = app._read_and_validate_test_params()
            self.assertIsNotNone(parsed)
            self.assertEqual(parsed["target_temp"], 25.5)

            # Out-of-range and invalid custom temps trigger showerror and return None
            with mock.patch.object(main_gui.messagebox, "showerror") as mock_err:
                for bad in ("-40.1", "80.1", "", "abc", "nan"):
                    app.var_custom_temp.set(bad)
                    self.assertIsNone(app._read_and_validate_test_params())
                self.assertEqual(mock_err.call_count, 5)
        finally:
            root.destroy()


class Test10ShortDurationConfig(unittest.TestCase):
    def test_default_valid_and_invalid_short_durations(self):
        # 1) Default is 2.0 min (120.0 s)
        self.assertEqual(config.DEFAULT_SHORT_DURATION_MIN, 2.0)
        self.assertEqual(config.DEFAULT_SHORT_DURATION_S, 120.0)
        self.assertEqual(config.MIN_SHORT_DURATION_MIN, 0.1)
        self.assertEqual(config.MAX_SHORT_DURATION_MIN, 120.0)

        # 2) Valid custom durations accepted
        for raw, expected_min in [("0.1", 0.1), ("0.5", 0.5), ("5", 5.0), ("120", 120.0)]:
            self.assertEqual(config.validate_short_duration_min(raw), expected_min)

        # 3) Invalid inputs rejected by validator and engine
        eng = test_engine.AutomationEngine(queue.Queue(), threading.Event())
        for bad in ("0", "-1", "120.1", "", "abc", "nan", "inf", 0.0, -0.5, 121.0):
            with self.assertRaises(ValueError):
                config.validate_short_duration_min(bad)
            with self.assertRaises(ValueError):
                eng.update_params({"short_duration_min": bad})

        # 4) Drives _run_short_circuit countdown accurately for custom duration (0.2 min = 12s)
        q = queue.Queue()
        eng2 = test_engine.AutomationEngine(q, threading.Event())
        eng2.hw = hardware_sim.SimulatedHardware()
        params = {
            "mosfet_v": 12.0,
            "short_duration_min": 0.2,
            "short_duration_s": 12.0,
            "fast_forward": True,
            "use_scope": False,
            "auto_cutoff": True,
        }
        eng2.params = dict(params)
        eng2._run_short_circuit(params, time.monotonic(), 23.0, "Scope", [], None, None, lambda *_a, **_k: None)
        short_totals = []
        short_rems = []
        while not q.empty():
            tag, payload = q.get_nowait()
            if tag == "SOAK_TIMER" and payload[2] == "SHORT_ACTIVE":
                short_rems.append(payload[0])
                short_totals.append(payload[1])
        self.assertTrue(len(short_rems) >= 2 and short_rems[0] > short_rems[-1])
        self.assertTrue(all(abs(t - 12.0) < 1e-6 for t in short_totals))

    def test_gui_short_duration_default_locking_validation_and_timer_format(self):
        import tkinter as tk
        import main_gui

        root = tk.Tk()
        root.withdraw()
        try:
            app = main_gui.CellShortGUI(root)
            self.assertEqual(app.var_short_dur.get(), "2")

            # Valid custom duration (0.5 min -> 30.0 s)
            app.var_short_dur.set("0.5")
            parsed = app._read_and_validate_test_params()
            self.assertIsNotNone(parsed)
            self.assertEqual(parsed["short_duration_min"], 0.5)
            self.assertEqual(parsed["short_duration_s"], 30.0)

            # Locked when running, disabled in VERIFY RESISTANCE mode
            app._set_test_params_state(False)
            self.assertEqual(str(app.ent_short_dur.cget("state")), "disabled")
            app._set_test_params_state(True)
            self.assertEqual(str(app.ent_short_dur.cget("state")), "normal")
            app.var_mode.set(config.MODE_VERIFY_RES_REAL)
            app._on_mode_changed()
            self.assertEqual(str(app.ent_short_dur.cget("state")), "disabled")
            app.var_mode.set(config.MODE_REAL_TEST)
            app._on_mode_changed()
            self.assertEqual(str(app.ent_short_dur.cget("state")), "normal")

            # Invalid inputs show error and block start
            with mock.patch.object(main_gui.messagebox, "showerror") as mock_err:
                for bad in ("0", "-1", "120.1", "", "abc"):
                    app.var_short_dur.set(bad)
                    self.assertIsNone(app._read_and_validate_test_params())
                self.assertEqual(mock_err.call_count, 5)

            # Unified TIMER formats >= 60 min as HH:MM:SS and < 60 min as MM:SS
            app.msg_queue.put(("SOAK_TIMER", (3665.0, 7200.0, "SHORT_ACTIVE")))
            app._poll_queue()
            self.assertEqual(app.lbl_soak_timer.cget("text"), "01:01:05")
            app.msg_queue.put(("SOAK_TIMER", (95.0, 120.0, "SHORT_ACTIVE")))
            app._poll_queue()
            self.assertEqual(app.lbl_soak_timer.cget("text"), "01:35")
        finally:
            root.destroy()


class Test11CommLossWatchdog(unittest.TestCase):
    def test_three_consecutive_read_failures_abort_and_turn_mosfet_off(self):
        self.assertEqual(config.MAX_CONSECUTIVE_COMM_ERRORS, 3)

        # 1) 3 consecutive datalogger read failures during SHORT_CIRCUIT -> MOSFET forced OFF & CRITICAL abort
        q = queue.Queue()
        eng = test_engine.AutomationEngine(q, threading.Event())
        sim_hw = hardware_sim.SimulatedHardware()
        eng.hw = sim_hw

        def _always_fail(*_args, **_kwargs):
            raise ConnectionError("Datalogger TCP socket disconnected")

        sim_hw.read_gp10_data = _always_fail
        params = {
            "mosfet_v": 12.0,
            "short_duration_min": 0.2,
            "short_duration_s": 12.0,
            "fast_forward": True,
            "use_scope": False,
            "auto_cutoff": True,
        }
        eng.params = dict(params)
        verdict, _vmin, _ipeak = eng._run_short_circuit(
            params, time.monotonic(), 23.0, "Scope", [], None, None, lambda *_a, **_k: None
        )

        self.assertFalse(sim_hw.mosfet_on)
        self.assertIn("COMM-LOSS", verdict.upper())
        logs = []
        timer_states = []
        while not q.empty():
            tag, payload = q.get_nowait()
            if tag == "LOG":
                logs.append(payload)
            elif tag == "SOAK_TIMER":
                timer_states.append(payload[2])
        self.assertTrue(any("CRITICAL SAFETY ABORT" in m for m in logs))
        self.assertEqual(timer_states[-1], "RESET")

        # 2) 2 transient failures followed by successful reads -> counter resets and test completes normally
        q2 = queue.Queue()
        eng2 = test_engine.AutomationEngine(q2, threading.Event())
        sim_hw2 = hardware_sim.SimulatedHardware()
        eng2.hw = sim_hw2
        orig_read = sim_hw2.read_gp10_data
        calls = [0]

        def _flaky_read(*args, **kwargs):
            calls[0] += 1
            if calls[0] in (1, 2):
                raise TimeoutError("Transient datalogger timeout")
            return orig_read(*args, **kwargs)

        sim_hw2.read_gp10_data = _flaky_read
        eng2.params = dict(params)
        verdict2, _v2, _i2 = eng2._run_short_circuit(
            params, time.monotonic(), 23.0, "Scope", [], None, None, lambda *_a, **_k: None
        )
        self.assertIn("PASS", verdict2.upper())


class Test12SafeWindowClose(unittest.TestCase):
    def test_on_close_blocks_accidental_exit_and_triggers_safe_stop_on_confirm(self):
        import tkinter as tk
        import main_gui

        root = tk.Tk()
        root.withdraw()
        try:
            app = main_gui.CellShortGUI(root)
            destroyed = []
            orig_destroy = root.destroy
            root.destroy = lambda: destroyed.append(True)

            # 1) Active test + user clicks No -> cancel close, keep running
            app.is_running = True
            app.stop_event.clear()
            with mock.patch.object(main_gui.messagebox, "askyesno", return_value=False) as mock_ask:
                app._on_close()
            mock_ask.assert_called_once()
            self.assertFalse(app.stop_event.is_set())
            self.assertEqual(destroyed, [])

            # 2) Active test + user clicks Yes -> trigger safe stop, join worker, destroy window
            worker_done = threading.Event()
            worker = threading.Thread(target=lambda: (app.stop_event.wait(timeout=2.0), worker_done.set()), daemon=True)
            worker.start()
            app.worker_thread = worker
            with mock.patch.object(main_gui.messagebox, "askyesno", return_value=True) as mock_ask2:
                app._on_close()
            mock_ask2.assert_called_once()
            self.assertTrue(app.stop_event.is_set())
            self.assertTrue(worker_done.is_set())
            self.assertEqual(destroyed, [True])

            # 3) Idle (not running) -> closes directly without prompt
            destroyed.clear()
            app.is_running = False
            with mock.patch.object(main_gui.messagebox, "askyesno") as mock_ask3:
                app._on_close()
            mock_ask3.assert_not_called()
            self.assertEqual(destroyed, [True])
        finally:
            orig_destroy()


class Test13ReturnChamberAmbient(unittest.TestCase):
    def test_post_test_return_chamber_to_23c_when_enabled_and_skipped_when_disabled(self):
        import tkinter as tk
        import main_gui

        # 1) GUI checkbox defaults to unchecked and disables when running or chamber disabled
        tmp_cfg_dir = tempfile.mkdtemp(prefix="cell_short_amb_cfg_")
        root = tk.Tk()
        root.withdraw()
        try:
            with mock.patch.object(config, "APP_SETTINGS_FILE", os.path.join(tmp_cfg_dir, "settings.json")):
                app = main_gui.CellShortGUI(root)
            self.assertFalse(app.var_return_ambient.get())
            self.assertEqual(str(app.chk_return_ambient.cget("state")), "normal")
            app._set_test_params_state(False)
            self.assertEqual(str(app.chk_return_ambient.cget("state")), "disabled")
            app._set_test_params_state(True)
            app.var_use_chamber.set(False)
            app._on_toggle_chamber()
            self.assertEqual(str(app.chk_return_ambient.cget("state")), "disabled")
        finally:
            root.destroy()
            shutil.rmtree(tmp_cfg_dir, ignore_errors=True)

        # 2) Engine commands 23.0°C after completion ONLY when return_chamber_ambient=True
        for enabled_flag in (True, False):
            tmp_dir = tempfile.mkdtemp(prefix="cell_short_amb_")
            try:
                q = queue.Queue()
                eng = test_engine.AutomationEngine(q, threading.Event())
                params = {
                    "mode": config.MODE_SIMULATION,
                    "sample_id": "AMB_TEST",
                    "log_dir": tmp_dir,
                    "target_temp": 60.0,
                    "soak_min": 0.0,
                    "mosfet_v": 12.0,
                    "shunt_ratio": 10.0,
                    "pre_short_delay_s": 0.0,
                    "short_duration_min": 0.2,
                    "short_duration_s": 12.0,
                    "use_chamber": True,
                    "use_scope": False,
                    "fast_forward": True,
                    "auto_cutoff": True,
                    "return_chamber_ambient": enabled_flag,
                    "chamber_gpib": config.DEFAULT_CHAMBER_GPIB,
                    "psu_gpib": config.DEFAULT_PSU_GPIB,
                    "gp10_ip": config.DEFAULT_GP10_IP,
                    "gp10_port": config.DEFAULT_GP10_PORT,
                    "scope_gpib": config.DEFAULT_SCOPE_GPIB,
                    "core_channels": [dict(c) for c in config.DEFAULT_GP10_CORE_CHANNELS],
                    "extra_channels": [],
                }
                eng.run_sequence(params)
                logs = []
                while not q.empty():
                    tag, payload = q.get_nowait()
                    if tag == "LOG":
                        logs.append(payload)
                if enabled_flag:
                    self.assertEqual(eng.hw.target_temp, 23.0)
                    self.assertTrue(any("Returning chamber to ambient (23.0°C)..." in m for m in logs))
                else:
                    self.assertEqual(eng.hw.target_temp, 60.0)
                    self.assertFalse(any("Returning chamber to ambient (23.0°C)..." in m for m in logs))
            finally:
                shutil.rmtree(tmp_dir, ignore_errors=True)


class Test14TraceabilityMetadata(unittest.TestCase):
    def test_traceability_fields_and_idns_written_to_excel_summary(self):
        import tkinter as tk
        import openpyxl
        import main_gui

        # 1) GUI fields exist and lock while running
        root = tk.Tk()
        root.withdraw()
        try:
            app = main_gui.CellShortGUI(root)
            for w in (app.ent_operator, app.ent_cell_model, app.ent_remarks):
                self.assertEqual(str(w.cget("state")), "normal")
            app._set_setup_sections_state(False)
            for w in (app.ent_operator, app.ent_cell_model, app.ent_remarks):
                self.assertEqual(str(w.cget("state")), "disabled")
            app._set_setup_sections_state(True)
            for w in (app.ent_operator, app.ent_cell_model, app.ent_remarks):
                self.assertEqual(str(w.cget("state")), "normal")
        finally:
            root.destroy()

        # 2) Traceability metadata & *IDN? written cleanly into Excel Summary sheet
        tmp_dir = tempfile.mkdtemp(prefix="cell_short_trace_")
        try:
            q = queue.Queue()
            eng = test_engine.AutomationEngine(q, threading.Event())
            params = {
                "mode": config.MODE_SIMULATION,
                "sample_id": "TRACE_01",
                "operator": "Ali",
                "cell_model": "INR18650-25R",
                "remarks": "Batch A verification",
                "log_dir": tmp_dir,
                "target_temp": 23.0,
                "soak_min": 0.0,
                "mosfet_v": 12.0,
                "shunt_ratio": 10.0,
                "pre_short_delay_s": 0.0,
                "short_duration_min": 0.2,
                "short_duration_s": 12.0,
                "use_chamber": True,
                "use_scope": False,
                "fast_forward": True,
                "auto_cutoff": True,
                "chamber_gpib": config.DEFAULT_CHAMBER_GPIB,
                "psu_gpib": config.DEFAULT_PSU_GPIB,
                "gp10_ip": config.DEFAULT_GP10_IP,
                "gp10_port": config.DEFAULT_GP10_PORT,
                "scope_gpib": config.DEFAULT_SCOPE_GPIB,
                "core_channels": [dict(c) for c in config.DEFAULT_GP10_CORE_CHANNELS],
                "extra_channels": [],
            }
            eng.run_sequence(params)
            done_info = None
            while not q.empty():
                tag, payload = q.get_nowait()
                if tag == "DONE":
                    done_info = payload
            self.assertIsNotNone(done_info)
            xlsx_path = done_info["file_path"]
            self.assertTrue(os.path.exists(xlsx_path))

            wb = openpyxl.load_workbook(xlsx_path, data_only=True)
            ws = wb["Summary"]
            kv = {ws.cell(r, 1).value: ws.cell(r, 2).value for r in range(1, ws.max_row + 1)}

            # Verify all Value cells in Summary have explicit horizontal="left" and wrap_text=True
            for r in range(4, ws.max_row + 1):
                val_cell = ws.cell(r, 2)
                if val_cell.value is not None:
                    self.assertEqual(val_cell.alignment.horizontal, "left", f"Row {r} not left-aligned")
                    self.assertTrue(val_cell.alignment.wrap_text, f"Row {r} wrap_text not enabled")
            wb.close()

            self.assertEqual(kv.get("Operator"), "Ali")
            self.assertEqual(kv.get("Battery/Cell Model"), "INR18650-25R")
            self.assertEqual(kv.get("Remarks"), "Batch A verification")
            self.assertEqual(kv.get("PSU *IDN?"), "Simulated MOSFET PSU")
            self.assertEqual(kv.get("Datalogger *IDN?"), "Simulated Datalogger")
            self.assertEqual(kv.get("Oscilloscope *IDN?"), "N/A")
            self.assertEqual(kv.get("Chamber *IDN?"), "Simulated Chamber PDL-3J")
            self.assertIn("Final Verdict", kv)
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)


class Test15SettingsPersistence(unittest.TestCase):
    def test_settings_roundtrip_corrupt_fallback_and_no_admin_persistence(self):
        import tkinter as tk
        import main_gui

        tmp_dir = tempfile.mkdtemp(prefix="cell_short_cfg_")
        cfg_path = os.path.join(tmp_dir, "settings.json")
        try:
            # 1) Save/load round-trip with Admin/Dry-Run keys stripped
            payload = {
                "chamber_gpib": "GPIB0::9::INSTR",
                "psu_gpib": "GPIB0::12::INSTR",
                "gp10_ip": "192.168.10.55",
                "use_chamber": False,
                "use_scope": True,
                "operator": "Siti",
                "return_chamber_ambient": True,
                "is_admin_unlocked": True,
                "admin_bypass": True,
                "mode": config.MODE_HW_DRY_RUN,
                "hardware_dry_run": True,
            }
            self.assertTrue(config.save_app_settings(payload, path=cfg_path))
            loaded = config.load_app_settings(path=cfg_path)
            self.assertEqual(loaded["chamber_gpib"], "GPIB0::9::INSTR")
            self.assertEqual(loaded["psu_gpib"], "GPIB0::12::INSTR")
            self.assertEqual(loaded["gp10_ip"], "192.168.10.55")
            self.assertFalse(loaded["use_chamber"])
            self.assertTrue(loaded["use_scope"])
            self.assertEqual(loaded["operator"], "Siti")
            self.assertTrue(loaded["return_chamber_ambient"])
            # Admin & Dry-Run state must NEVER be persisted
            for forbidden in ("is_admin_unlocked", "admin_bypass", "mode", "hardware_dry_run"):
                self.assertNotIn(forbidden, loaded)

            # 2) Corrupted JSON falls back cleanly to {} (Type J default preserved)
            with open(cfg_path, "w", encoding="utf-8") as fh:
                fh.write("{corrupted json!!!")
            self.assertEqual(config.load_app_settings(path=cfg_path), {})

            # 3) GUI save/load round-trip keeps Admin logged out and preserves Type J default
            root = tk.Tk()
            root.withdraw()
            try:
                app = main_gui.CellShortGUI(root)
                app._settings_path = cfg_path
                app.gp10_core_channels = [dict(c) for c in config.DEFAULT_GP10_CORE_CHANNELS]
                app.var_gp10_ip.set("10.0.0.42")
                app.var_operator.set("Farah")
                app.var_return_ambient.set(True)
                self.assertTrue(app._save_persisted_settings())

                app.var_gp10_ip.set("0.0.0.0")
                app.var_operator.set("")
                app.var_return_ambient.set(False)
                app._load_persisted_settings()
                self.assertEqual(app.var_gp10_ip.get(), "10.0.0.42")
                self.assertEqual(app.var_operator.get(), "Farah")
                self.assertTrue(app.var_return_ambient.get())
                self.assertFalse(app.is_admin_unlocked)
                self.assertEqual(app.gp10_core_channels[0]["range"], config.DEFAULT_TC_TYPE)
            finally:
                root.destroy()
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)


class Test16OpenLogsFolder(unittest.TestCase):
    def test_open_logs_folder_resolves_base_and_recent_subfolder_and_stays_enabled(self):
        import tkinter as tk
        import main_gui

        tmp_dir = tempfile.mkdtemp(prefix="cell_short_logs_")
        sub_dir = os.path.join(tmp_dir, "simulation")
        os.makedirs(sub_dir, exist_ok=True)
        root = tk.Tk()
        root.withdraw()
        try:
            app = main_gui.CellShortGUI(root)
            app.var_log_dir.set(tmp_dir)
            app._last_log_dir = None

            # Stays enabled even when setup & test params are locked during active test
            app._set_setup_sections_state(False)
            app._set_test_params_state(False)
            self.assertEqual(str(app.btn_open_logs.cget("state")), "normal")

            # Verify compact Admin & Test Chamber labels and Help / Guide tab beside About
            self.assertIn(config.APP_VERSION, root.title())
            self.assertTrue(os.path.isfile(os.path.join(BASE_DIR, "app.ico")))
            self.assertEqual(app.btn_admin_auth.cget("text"), "🔒 Admin")
            self.assertEqual(app.btn_test_chamber.cget("text"), "🌡 Test Chamber")
            tab_texts = [app.notebook.tab(t, "text").strip() for t in app.notebook.tabs()]
            self.assertIn("About", tab_texts)
            self.assertIn("Help / Guide", tab_texts)
            self.assertEqual(tab_texts.index("Help / Guide"), tab_texts.index("About") + 1)

            # Selecting Help / Guide switches to the embedded tab with NO Toplevel popup
            toplevels_before = [w for w in root.winfo_children() if isinstance(w, tk.Toplevel)]
            app.notebook.select(app.tab_help)
            root.update()
            toplevels_after = [w for w in root.winfo_children() if isinstance(w, tk.Toplevel)]
            self.assertEqual(app.notebook.select(), str(app.tab_help))
            self.assertEqual(len(toplevels_after), len(toplevels_before))
            self.assertEqual(str(app.txt_help_guide.cget("state")), "disabled")
            guide_content = app.txt_help_guide.get("1.0", tk.END)
            self.assertIn("-40°C to 80°C", guide_content)
            self.assertIn("TIMER", guide_content)

            # Opens base test_logs directory when no recent run subfolder is set
            with mock.patch.object(main_gui.os, "startfile", create=True) as mock_open:
                app.on_open_logs_folder()
                mock_open.assert_called_once_with(tmp_dir)

            # Opens most recent run's subfolder when available
            app._last_log_dir = sub_dir
            with mock.patch.object(main_gui.os, "startfile", create=True) as mock_open2:
                app.on_open_logs_folder()
                mock_open2.assert_called_once_with(sub_dir)

            # No separate preview label; updating var_log_dir keeps entry scrolled to end and tooltip synced
            self.assertFalse(hasattr(app, "lbl_log_dir_preview"))
            long_path = os.path.join(tmp_dir, "very_long_nested_directory_name_for_traceability", "test_logs")
            app.var_log_dir.set(long_path)
            root.update()
            self.assertIn(os.path.abspath(long_path), app._log_dir_tooltip.text())
            self.assertGreater(app.ent_log_dir.xview()[0], 0.0)
            self.assertAlmostEqual(app.ent_log_dir.xview()[1], 1.0, places=3)
        finally:
            root.destroy()
            shutil.rmtree(tmp_dir, ignore_errors=True)


class Test17RemovedUnusedModels(unittest.TestCase):
    def test_removed_models_absent_and_settings_fallback_graceful(self):
        import tkinter as tk
        import main_gui

        removed_tokens = (
            "MSO9104A", "Infiniium", "Rohde", "RTO1024",
            "LeCroy", "WP950", "Graphtec", "GL820", "GL840", "8023",
        )
        for py_path in _all_production_py_files():
            with open(py_path, "r", encoding="utf-8") as fh:
                src = fh.read()
            for tok in removed_tokens:
                self.assertNotIn(tok, src, f"Removed model token '{tok}' still present in {py_path}")

        # Stale settings.json with removed model names falls back cleanly to defaults
        tmp_dir = tempfile.mkdtemp(prefix="cell_short_stale_")
        cfg_path = os.path.join(tmp_dir, "settings.json")
        root = tk.Tk()
        root.withdraw()
        try:
            config.save_app_settings(
                {
                    "datalogger_profile": "Graphtec GL820 / GL840",
                    "scope_profile": "Rohde & Schwarz (RTO1024)",
                },
                path=cfg_path,
            )
            app = main_gui.CellShortGUI(root)
            app._settings_path = cfg_path
            app._load_persisted_settings()
            from tkinter import ttk
            self.assertEqual(app.var_dl_profile.get(), config.DEFAULT_DATALOGGER_PROFILE)
            self.assertEqual(app.var_scope_profile.get(), config.DEFAULT_SCOPE_PROFILE)
            self.assertIsInstance(app.lbl_scope_profile, ttk.Label)
            self.assertNotIsInstance(app.lbl_scope_profile, ttk.Combobox)
        finally:
            root.destroy()
            shutil.rmtree(tmp_dir, ignore_errors=True)


class Test18EarlyCurrentDropFailCriterion(unittest.TestCase):
    def test_early_current_drop_pass_fail_excel_and_dry_run_exemption(self):
        import openpyxl

        # 1) Normal sustained current past 3.0s -> PASS
        q_ok = queue.Queue()
        eng_ok = test_engine.AutomationEngine(q_ok, threading.Event())
        eng_ok.hw = hardware_sim.SimulatedHardware()
        t_seq = [100.0, 100.5, 101.5, 103.5, 106.5]
        t_iter = iter(t_seq)
        t_last = [100.0]

        def _clk_ok():
            try:
                t_last[0] = next(t_iter)
            except StopIteration:
                t_last[0] += 1.0
            return t_last[0]

        eng_ok.hw.read_gp10_data = lambda *_a, **_k: (30.0, 23.0, 2.5, 10.0, 100.0, {})
        params_base = {
            "mode": config.MODE_SIMULATION,
            "mosfet_v": 12.0,
            "short_duration_min": 0.1,
            "short_duration_s": 6.0,
            "fast_forward": False,
            "use_scope": False,
            "auto_cutoff": True,
        }
        eng_ok.params = dict(params_base)
        with mock.patch.object(test_engine.time, "monotonic", side_effect=_clk_ok), \
             mock.patch.object(eng_ok.stop_event, "wait", return_value=False):
            verdict_ok, _, _ = eng_ok._run_short_circuit(
                params_base, 100.0, 23.0, "Scope", [], None, None, lambda *_a, **_k: None
            )
        self.assertIn("PASS", verdict_ok.upper())

        # 2) Sudden current collapse (120A -> 0.5A at 1.5s) -> FAIL (SUDDEN CURRENT DROP < 3s) + Excel Summary
        tmp_dir = tempfile.mkdtemp(prefix="cell_short_drop_")
        try:
            q_fail = queue.Queue()
            eng_fail = test_engine.AutomationEngine(q_fail, threading.Event())
            samples = iter([
                (25.0, 23.0, 4.1, 0.0, 0.0, {}),     # initial OCV
                (30.0, 23.0, 2.0, 12.0, 120.0, {}),  # t=0.5s: 120A peak
                (30.0, 23.0, 4.0, 0.05, 0.5, {}),    # t=1.5s: sudden drop to 0.5A (< 3.0s)
                (30.0, 23.0, 4.0, 0.05, 0.5, {}),    # t=6.5s: end
            ])
            last_s = [(30.0, 23.0, 4.0, 0.05, 0.5, {})]

            def _read_collapse(*_a, **_k):
                try:
                    last_s[0] = next(samples)
                except StopIteration:
                    pass
                return last_s[0]

            # Controlled monotonic clock for run_sequence: t0=100, short_t0=100, reads at +0.5, +1.5, +6.5
            clk_vals = iter([100.0, 100.0, 100.0, 100.0, 100.5, 100.5, 100.5, 101.5, 101.5, 101.5, 106.5, 106.5, 106.5])
            clk_last = [100.0]

            def _clk_fail():
                try:
                    clk_last[0] = next(clk_vals)
                except StopIteration:
                    clk_last[0] += 1.0
                return clk_last[0]

            full_params = {
                "mode": config.MODE_SIMULATION,
                "sample_id": "DROP_01",
                "log_dir": tmp_dir,
                "target_temp": 23.0,
                "soak_min": 0.0,
                "mosfet_v": 12.0,
                "shunt_ratio": 10.0,
                "pre_short_delay_s": 0.0,
                "short_duration_min": 0.1,
                "short_duration_s": 6.0,
                "use_chamber": False,
                "use_scope": False,
                "fast_forward": False,
                "auto_cutoff": True,
                "chamber_gpib": config.DEFAULT_CHAMBER_GPIB,
                "psu_gpib": config.DEFAULT_PSU_GPIB,
                "gp10_ip": config.DEFAULT_GP10_IP,
                "gp10_port": config.DEFAULT_GP10_PORT,
                "scope_gpib": config.DEFAULT_SCOPE_GPIB,
                "core_channels": [dict(c) for c in config.DEFAULT_GP10_CORE_CHANNELS],
                "extra_channels": [],
            }
            with mock.patch.object(hardware_sim.SimulatedHardware, "read_gp10_data", side_effect=_read_collapse), \
                 mock.patch.object(test_engine.time, "monotonic", side_effect=_clk_fail), \
                 mock.patch.object(eng_fail.stop_event, "wait", return_value=False):
                eng_fail.run_sequence(full_params)

            done_info = None
            while not q_fail.empty():
                tag, payload = q_fail.get_nowait()
                if tag == "DONE":
                    done_info = payload
            self.assertIsNotNone(done_info)
            self.assertEqual(done_info["verdict"], "FAIL (SUDDEN CURRENT DROP < 3s)")

            wb = openpyxl.load_workbook(done_info["file_path"], data_only=True)
            ws = wb["Summary"]
            verdict_val = None
            verdict_fill = None
            for r in range(1, ws.max_row + 1):
                if ws.cell(r, 1).value == "Final Verdict":
                    verdict_val = ws.cell(r, 2).value
                    verdict_fill = ws.cell(r, 2).fill.start_color.rgb
            wb.close()
            self.assertEqual(verdict_val, "FAIL (SUDDEN CURRENT DROP < 3s)")
            self.assertTrue(str(verdict_fill).endswith("FFE3E3"))
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

        # 3) HARDWARE DRY-RUN (PSU DUMMY) with 0A current is exempt -> PASS
        q_dry = queue.Queue()
        eng_dry = test_engine.AutomationEngine(q_dry, threading.Event())
        eng_dry.hw = hardware_sim.SimulatedHardware()
        eng_dry.hw.read_gp10_data = lambda *_a, **_k: (25.0, 23.0, 4.0, 0.0, 0.0, {})
        dry_params = dict(params_base, mode=config.MODE_HW_DRY_RUN, hardware_dry_run=True)
        eng_dry.params = dict(dry_params)
        t_dry = iter([100.0, 101.0, 102.0, 107.0])
        t_dry_last = [100.0]

        def _clk_dry():
            try:
                t_dry_last[0] = next(t_dry)
            except StopIteration:
                t_dry_last[0] += 1.0
            return t_dry_last[0]

        with mock.patch.object(test_engine.time, "monotonic", side_effect=_clk_dry), \
             mock.patch.object(eng_dry.stop_event, "wait", return_value=False):
            verdict_dry, _, _ = eng_dry._run_short_circuit(
                dry_params, 100.0, 23.0, "Scope", [], None, None, lambda *_a, **_k: None
            )
        self.assertIn("PASS", verdict_dry.upper())


class Test19USBTMCScopeSupport(unittest.TestCase):
    def test_usbtmc_scope_detection_and_clean_terminations(self):
        from src.drivers import autodetect, visa_utils
        from src.drivers.visa_utils import _open_visa_resource, _visa_interface_tag, list_visa_resources

        usb_addr = "USB0::0x0957::0x1796::MY52160693::INSTR"
        self.assertEqual(_visa_interface_tag(usb_addr), "[USB]")

        class _FakeUSBInst:
            def __init__(self):
                self.timeout = None
                self.read_termination = None
                self.write_termination = None
                self.closed = False

            def query(self, cmd):
                if cmd == "*IDN?":
                    return "AGILENT TECHNOLOGIES,DSO-X 2024A,MY52160693,02.35.2013061800"
                return ""

            def close(self):
                self.closed = True

        class _FakeRM:
            def __init__(self):
                self.opened = {}

            def list_resources(self, query="?*::INSTR"):
                if str(query).upper().startswith("GPIB"):
                    raise RuntimeError("GPIB0 interface not present")
                return (usb_addr,)

            def open_resource(self, addr):
                inst = _FakeUSBInst()
                self.opened[addr] = inst
                return inst

            def close(self):
                pass

        rm = _FakeRM()
        inst = _open_visa_resource(rm, usb_addr, timeout_ms=5000)
        self.assertEqual(inst.timeout, 5000)
        self.assertEqual(inst.read_termination, "\n")
        self.assertEqual(inst.write_termination, "\n")

        # Missing GPIB0 must never block USBTMC discovery in list_visa_resources()
        with mock.patch.object(visa_utils, "PYVISA_AVAILABLE", True):
            discovered = list_visa_resources(rm=rm, patterns=("USB?*::INSTR", "GPIB?*::INSTR"))
        self.assertEqual(discovered, [usb_addr])

        fake_pyvisa = mock.MagicMock()
        fake_pyvisa.ResourceManager.return_value = _FakeRM()
        with mock.patch.object(autodetect, "PYVISA_AVAILABLE", True), \
             mock.patch.object(autodetect, "pyvisa", fake_pyvisa), \
             mock.patch.object(visa_utils, "PYVISA_AVAILABLE", True), \
             mock.patch.object(autodetect, "_get_local_subnets", return_value=[]):
            res = autodetect.auto_detect_real_equipment()

        self.assertTrue(res["scope"]["found"])
        self.assertEqual(res["scope"]["address"], usb_addr)
        self.assertEqual(res["scope"]["tag"], "[USB]")
        self.assertIn("DSO-X 2024A", res["scope"]["info"])
        self.assertEqual(res["scope"]["profile"], config.DEFAULT_SCOPE_PROFILE)

        # Settings save/load round-trip preserves full USBTMC address cleanly
        tmp_dir = tempfile.mkdtemp(prefix="smoke_usb_cfg_")
        try:
            cfg_path = os.path.join(tmp_dir, "settings.json")
            self.assertTrue(config.save_app_settings({"scope_gpib": usb_addr}, path=cfg_path))
            loaded = config.load_app_settings(path=cfg_path)
            self.assertEqual(loaded.get("scope_gpib"), usb_addr)
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    def test_live_only_visa_dropdowns_and_placeholder_guard(self):
        import tkinter as tk
        import main_gui
        from src.drivers import visa_utils
        from src.ui.settings_store import collect_persisted_settings

        usb_addr = "USB0::0x0957::0x1796::MY52160693::INSTR"
        root = tk.Tk()
        root.withdraw()
        try:
            app = main_gui.CellShortGUI(root)
            app.var_mode.set(config.MODE_REAL_TEST)
            app.var_sc_gpib.set(usb_addr)
            app._last_valid_visa[id(app.var_sc_gpib)] = usb_addr

            # 1) Offline startup reconciliation: box displays placeholder, dropdown has no ghost GPIB entries,
            #    and settings.json preserves the previous valid saved address
            with mock.patch.object(visa_utils, "list_visa_resources", return_value=[]):
                vals = app._refresh_visa_dropdowns(reconcile_startup=True)
            self.assertEqual(vals, [visa_utils.NO_VISA_PLACEHOLDER])
            self.assertEqual(app.var_sc_gpib.get(), visa_utils.NO_VISA_PLACEHOLDER)
            for cb in (app.ent_ch_gpib, app.ent_psu_gpib, app.ent_inj_psu_gpib, app.ent_sc_gpib):
                self.assertEqual(list(cb.cget("values")), [visa_utils.NO_VISA_PLACEHOLDER])

            collected = collect_persisted_settings(app)
            self.assertEqual(collected["scope_gpib"], usb_addr)
            self.assertNotEqual(collected["psu_gpib"], visa_utils.NO_VISA_PLACEHOLDER)

            # 2) Online startup reconciliation: when saved address IS live, it is automatically displayed
            with mock.patch.object(visa_utils, "list_visa_resources", return_value=[usb_addr]):
                app._refresh_visa_dropdowns(reconcile_startup=True)
            self.assertEqual(app.var_sc_gpib.get(), usb_addr)

            # 3) _open_visa_resource rejects placeholder before calling rm.open_resource()
            fake_rm = mock.MagicMock()
            with self.assertRaises(ValueError) as ctx:
                visa_utils._open_visa_resource(fake_rm, visa_utils.NO_VISA_PLACEHOLDER)
            self.assertIn("MISSING / NOT DETECTED", str(ctx.exception))
            fake_rm.open_resource.assert_not_called()
        finally:
            try:
                root.destroy()
            except Exception:
                pass


class Test20YokogawaDXFXLoginHandshake(unittest.TestCase):
    def test_dxfx_login_handshake_direct_e0_and_password_prompt_and_default_port(self):
        from src.drivers.datalogger import YokogawaDXFXDriver

        # Default port for DX / FX1000 Series is 34260, GP10/GP20 stays 34318
        self.assertEqual(config.DATALOGGER_PROFILES["Yokogawa DX / FX1000 Series"]["default_port"], 34260)
        self.assertEqual(config.DATALOGGER_PROFILES["Yokogawa GP10 / GP20 (SMARTDAC+)"]["default_port"], 34318)

        fd0_payload = (
            b"EA\r\n"
            b"N 001 C   +0025.0\r\n"
            b"N 002 C   +0026.0\r\n"
            b"N 003 V   +0004.1\r\n"
            b"N 004 mV  +0001.5\r\n"
            b"EN\r\n"
        )

        class _MockDXSocket:
            def __init__(self, reply_seq):
                self.sent = []
                self._replies = list(reply_seq)
                self.closed = False

            def setsockopt(self, *_a, **_k):
                pass

            def settimeout(self, _t):
                pass

            def sendall(self, data):
                self.sent.append(data)

            def recv(self, _n):
                if not self._replies:
                    return b""
                nxt = self._replies.pop(0)
                if isinstance(nxt, BaseException):
                    raise nxt
                return nxt

            def close(self):
                self.closed = True

        # Case 1: Verified DX220 wire transcript:
        #   E1 402 -> admin -> E0 -> SR1/SR3/SR4 config -> E0 -> FD0,001,004 -> EN -> quit
        e1_402 = b'E1 402 "Select username from \'admin\' or \'user\'."\r\n'
        cfg_channels = [
            {"ch": "0001", "mode": "TC (Temp)", "range": "J", "span": (-50.0, 300.0)},
            {"ch": "0003", "mode": "DCV (Volt)", "range": "6V", "span": (0.0, 6.0)},
            {"ch": "0004", "mode": "DCV (Volt)", "range": "200mV", "span": (-200.0, 200.0)},
        ]
        sock1 = _MockDXSocket([e1_402, b"E0\r\n", b"E0\r\n", b"E0\r\n", b"E0\r\n", fd0_payload])
        drv1 = YokogawaDXFXDriver("192.168.0.2", 34260)
        with mock.patch("src.drivers.datalogger.socket.create_connection", return_value=sock1):
            drv1.configure_channels(cfg_channels, [])
            vals1 = drv1.read_channels(config.DEFAULT_GP10_CORE_CHANNELS, [])
            drv1.close()
        self.assertEqual(
            sock1.sent,
            [
                b"admin\r\n",
                b"SR1,TC,J,-500,3000\r\n",
                b"SR3,VOLT,6V,0,6000\r\n",
                b"SR4,VOLT,200mV,-20000,20000\r\n",
                b"FD0,001,004\r\n",
                b"quit\r\n",
            ],
        )
        self.assertTrue(sock1.closed)
        self.assertAlmostEqual(vals1["0001"], 25.0)
        self.assertAlmostEqual(vals1["0004"], 1.5)

        # Case 2: Fallback to user\r\n if admin returns E1 404 (session limit)
        sock2 = _MockDXSocket([
            e1_402,
            b'E1 404 "No more logins at the specified level is acceptable."\r\n',
            b"E0\r\n",
            fd0_payload,
        ])
        drv2 = YokogawaDXFXDriver("192.168.0.2", 34260)
        with mock.patch("src.drivers.datalogger.socket.create_connection", return_value=sock2):
            vals2 = drv2.read_channels(config.DEFAULT_GP10_CORE_CHANNELS, [])
            drv2.close()
        self.assertEqual(sock2.sent, [b"admin\r\n", b"user\r\n", b"FD0,001,004\r\n", b"quit\r\n"])
        self.assertAlmostEqual(vals2["0003"], 4.1)


class Test21NoLegacyPSUSupport(unittest.TestCase):
    def test_no_legacy_psu_profiles_and_stale_settings_fallback(self):
        import tkinter as tk
        import main_gui

        for name in config.PSU_PROFILES:
            self.assertNotIn("LEGACY", name.upper())

        tmp_dir = tempfile.mkdtemp(prefix="smoke_psu_fb_")
        try:
            cfg_path = os.path.join(tmp_dir, "settings.json")
            config.save_app_settings(
                {
                    "psu_profile": "Removed Legacy PSU Profile",
                    "inj_psu_profile": "Removed Legacy Multi PSU Profile",
                },
                path=cfg_path,
            )
            root = tk.Tk()
            root.withdraw()
            try:
                app = main_gui.CellShortGUI(root)
                app._settings_path = cfg_path
                app._load_persisted_settings()
                self.assertEqual(app.var_psu_profile.get(), config.DEFAULT_PSU_PROFILE)
                self.assertEqual(app.var_inj_psu_profile.get(), config.DEFAULT_PSU_PROFILE)
                for val in list(app.cmb_psu_profile.cget("values")) + list(app.cmb_inj_psu_profile.cget("values")):
                    self.assertNotIn("LEGACY", str(val).upper())
            finally:
                root.destroy()
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)


class Test22ScopeManualCaptureAndAutoToggle(unittest.TestCase):
    def test_scope_buttons_tooltips_auto_toggle_and_manual_capture(self):
        import tkinter as tk
        import main_gui

        tmp_dir = tempfile.mkdtemp(prefix="smoke_scope_man_")
        try:
            cfg_path = os.path.join(tmp_dir, "settings.json")
            root = tk.Tk()
            root.withdraw()
            try:
                app = main_gui.CellShortGUI(root)
                app._settings_path = cfg_path
                app.var_log_dir.set(tmp_dir)
                app.var_scope_auto_capture.set(True)
                app._update_scope_auto_btn_style()
                app.var_use_scope.set(True)
                app._on_toggle_scope()

                # 1) All 3 buttons exist with non-empty tooltips
                self.assertEqual(app.btn_scope_auto.cget("text"), "Auto: ON")
                self.assertEqual(app.btn_cap_png.cget("text"), "cap.png")
                self.assertEqual(app.btn_cap_csv.cget("text"), "cap.csv")
                self.assertTrue(bool(app._tt_scope_auto.text))
                self.assertTrue(bool(app._tt_cap_png.text))
                self.assertTrue(bool(app._tt_cap_csv.text))

                # 2) Toggle Auto: ON -> Auto: OFF updates text/state and persists to settings.json
                app.on_toggle_scope_auto_capture()
                self.assertFalse(app.var_scope_auto_capture.get())
                self.assertEqual(app.btn_scope_auto.cget("text"), "Auto: OFF")
                loaded = config.load_app_settings(path=cfg_path)
                self.assertIs(loaded.get("scope_auto_capture"), False)

                # 3) Manual PNG & CSV capture in Simulation mode writes timestamped files to oscilloscope folder
                app.var_mode.set(config.MODE_SIMULATION)
                app.on_manual_scope_capture("png")
                deadline = time.time() + 5.0
                while app.is_capturing_scope and time.time() < deadline:
                    app._poll_queue()
                    time.sleep(0.05)
                self.assertFalse(app.is_capturing_scope)

                app.on_manual_scope_capture("csv")
                deadline = time.time() + 5.0
                while app.is_capturing_scope and time.time() < deadline:
                    app._poll_queue()
                    time.sleep(0.05)
                self.assertFalse(app.is_capturing_scope)

                sim_scope_dir = os.path.join(tmp_dir, config.LOG_SUBFOLDER_SIMULATION, config.LOG_SUBFOLDER_SCOPE)
                pngs = glob.glob(os.path.join(sim_scope_dir, "manual_scope_*.png"))
                csvs = glob.glob(os.path.join(sim_scope_dir, "manual_scope_*.csv"))
                self.assertGreaterEqual(len(pngs), 1)
                self.assertGreaterEqual(len(csvs), 1)
            finally:
                root.destroy()

            # 4) Automated test skips automatic scope arming/capture when scope_auto_capture=False
            q = queue.Queue()
            eng = test_engine.AutomationEngine(q, threading.Event())
            p = {
                "mode": config.MODE_SIMULATION,
                "sample_id": "AUTO_OFF_TEST",
                "log_dir": tmp_dir,
                "use_chamber": False,
                "use_scope": True,
                "scope_auto_capture": False,
                "target_temp": 23.0,
                "soak_min": 0.0,
                "pre_short_delay_s": 0.0,
                "mosfet_v": 12.0,
                "shunt_ratio": 10.0,
                "auto_cutoff": True,
                "fast_forward": True,
                "chamber_gpib": config.DEFAULT_CHAMBER_GPIB,
                "psu_gpib": config.DEFAULT_PSU_GPIB,
                "psu_profile": config.DEFAULT_PSU_PROFILE,
                "psu_channel": 1,
                "gp10_ip": config.DEFAULT_GP10_IP,
                "gp10_port": config.DEFAULT_GP10_PORT,
                "datalogger_profile": config.DEFAULT_DATALOGGER_PROFILE,
                "scope_gpib": config.DEFAULT_SCOPE_GPIB,
                "scope_profile": config.DEFAULT_SCOPE_PROFILE,
                "gp10_core_channels": list(config.DEFAULT_GP10_CORE_CHANNELS),
                "gp10_extra_channels": [],
                "scope_cfg": dict(config.DEFAULT_SCOPE_CONFIG),
            }
            eng.run_sequence(p)
            logs = []
            while not q.empty():
                tag, payload = q.get_nowait()
                if tag == "LOG":
                    logs.append(payload)
            self.assertTrue(
                any("auto-capture is OFF" in line for line in logs),
                f"Expected Auto-Capture OFF log message, got: {logs}",
            )
            auto_pngs = glob.glob(os.path.join(tmp_dir, config.LOG_SUBFOLDER_SIMULATION, config.LOG_SUBFOLDER_SCOPE, "AUTO_OFF_TEST*_scope.png"))
            self.assertEqual(auto_pngs, [])
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)


class Test23GlobalTxtReportFormat(unittest.TestCase):
    def test_report_format_toggle_persistence_and_txt_exports(self):
        import tkinter as tk
        import main_gui
        from src.reporting import excel_report
        from src.drivers.oscilloscope import write_scope_csv

        tmp_dir = tempfile.mkdtemp(prefix="smoke_txt_rpt_")
        try:
            cfg_path = os.path.join(tmp_dir, "settings.json")
            root = tk.Tk()
            root.withdraw()
            try:
                app = main_gui.CellShortGUI(root)
                app._settings_path = cfg_path
                app.var_report_format.set("xlsx")
                app._update_report_format_btn_style()

                # 1) Toggle button exists with non-empty tooltip, switches cleanly, persists to settings.json
                self.assertEqual(app.btn_report_fmt.cget("text"), "Report: .xlsx")
                self.assertTrue(bool(app._tt_report_fmt.text))

                app.on_toggle_report_format()
                self.assertEqual(app.var_report_format.get(), "txt")
                self.assertEqual(app.btn_report_fmt.cget("text"), "Report: .txt")
                loaded = config.load_app_settings(path=cfg_path)
                self.assertEqual(loaded.get("report_format"), "txt")

                # Locked while test is running
                app.is_running = True
                app.on_toggle_report_format()
                self.assertEqual(app.var_report_format.get(), "txt")
                app.is_running = False
            finally:
                root.destroy()

            # 2) Main simulation test + scope waveform with report_format="txt" writes .txt (zero .xlsx)
            q = queue.Queue()
            eng = test_engine.AutomationEngine(q, threading.Event())
            p = {
                "mode": config.MODE_SIMULATION,
                "sample_id": "TXT_FMT_CELL",
                "log_dir": tmp_dir,
                "report_format": "txt",
                "use_chamber": False,
                "use_scope": True,
                "scope_auto_capture": True,
                "target_temp": 23.0,
                "soak_min": 0.0,
                "pre_short_delay_s": 0.0,
                "mosfet_v": 12.0,
                "shunt_ratio": 10.0,
                "auto_cutoff": True,
                "fast_forward": True,
                "chamber_gpib": config.DEFAULT_CHAMBER_GPIB,
                "psu_gpib": config.DEFAULT_PSU_GPIB,
                "psu_profile": config.DEFAULT_PSU_PROFILE,
                "psu_channel": 1,
                "gp10_ip": config.DEFAULT_GP10_IP,
                "gp10_port": config.DEFAULT_GP10_PORT,
                "datalogger_profile": config.DEFAULT_DATALOGGER_PROFILE,
                "scope_gpib": config.DEFAULT_SCOPE_GPIB,
                "scope_profile": config.DEFAULT_SCOPE_PROFILE,
                "gp10_core_channels": list(config.DEFAULT_GP10_CORE_CHANNELS),
                "gp10_extra_channels": [],
                "scope_cfg": dict(config.DEFAULT_SCOPE_CONFIG),
            }
            eng.run_sequence(p)
            done_info = None
            while not q.empty():
                tag, payload = q.get_nowait()
                if tag == "DONE":
                    done_info = payload
            self.assertIsNotNone(done_info)
            rpt_path = done_info.get("file_path", "")
            self.assertTrue(rpt_path.endswith(".txt") and os.path.isfile(rpt_path))
            with open(rpt_path, "rb") as fh:
                raw_bytes = fh.read()
            self.assertIn(b"\r\n", raw_bytes)
            txt_body = raw_bytes.decode("utf-8")
            self.assertIn("Sample ID: TXT_FMT_CELL", txt_body)
            self.assertIn("\t", txt_body)

            sim_dir = os.path.join(tmp_dir, config.LOG_SUBFOLDER_SIMULATION)
            self.assertEqual(glob.glob(os.path.join(sim_dir, "*.xlsx")), [])
            scope_txts = glob.glob(os.path.join(sim_dir, config.LOG_SUBFOLDER_SCOPE, "TXT_FMT_CELL*_scope.txt"))
            self.assertGreaterEqual(len(scope_txts), 1)
            scope_pngs = glob.glob(os.path.join(sim_dir, config.LOG_SUBFOLDER_SCOPE, "TXT_FMT_CELL*_scope.png"))
            self.assertGreaterEqual(len(scope_pngs), 1)

            # 3) Resistance .txt export + direct scope .txt tabular export
            res_txt = os.path.join(tmp_dir, "res_check.txt")
            out_res = excel_report.export_resistance_txt_report(
                res_txt,
                "",
                ["Sample_No", "Resistance_mOhm"],
                [[1, 1.85], [2, 1.90]],
                {"sample_id": "LOOP_01", "mode": config.MODE_VERIFY_RES_REAL, "avg_mohm": 1.875, "verdict": "PASS"},
            )
            self.assertEqual(out_res, res_txt)
            with open(res_txt, "r", encoding="utf-8") as fh:
                res_body = fh.read()
            self.assertIn("Sample ID: LOOP_01", res_body)
            self.assertIn("Sample_No\tResistance_mOhm", res_body)

            wf_txt = os.path.join(tmp_dir, "wf_out.txt")
            write_scope_csv(wf_txt, [0.0, 0.001], {1: [4.2, 0.5], 2: [0.0, 0.01]}, 10.0)
            with open(wf_txt, "rb") as fh:
                wf_bytes = fh.read()
            self.assertIn(b"\r\n", wf_bytes)
            self.assertIn(b"Time_s\tElapsed_s\tCH1_Volt_V\tCH2_Shunt_V\tCurrent_A", wf_bytes)
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)


class Test24ChamberCustomRampTime(unittest.TestCase):
    def test_custom_ramp_gui_persistence_and_engine_trajectory(self):
        import tkinter as tk
        import main_gui

        tmp_dir = tempfile.mkdtemp(prefix="smoke_ramp_")
        try:
            cfg_path = os.path.join(tmp_dir, "settings.json")
            root = tk.Tk()
            root.withdraw()
            try:
                app = main_gui.CellShortGUI(root)
                app._settings_path = cfg_path
                app.var_use_chamber.set(True)
                app.var_custom_ramp_enabled.set(False)
                app._on_toggle_chamber()

                # 1) Custom Ramp Time resides in its own dedicated '4. Chamber Ramp Time' section
                self.assertEqual(app.frm_chamber_ramp_section.cget("text"), "4. Chamber Ramp Time")
                self.assertNotEqual(
                    app.chk_custom_ramp.winfo_parent(),
                    app.chk_return_ambient.winfo_parent(),
                )
                self.assertFalse(app.var_custom_ramp_enabled.get())
                self.assertEqual(str(app.spn_ramp_hours.cget("state")), "disabled")
                self.assertEqual(str(app.spn_ramp_minutes.cget("state")), "disabled")

                # All 4 controls have non-empty tooltips explaining both usage and resulting behavior
                for tt in (
                    app._tt_custom_ramp,
                    app._tt_ramp_hours,
                    app._tt_ramp_minutes,
                    app._tt_return_ambient,
                    app._tt_turn_off_chamber,
                ):
                    self.assertIn("How to use:", str(tt.text))
                    self.assertIn("What happens:", str(tt.text))

                # 2) Mutual exclusivity between Return Chamber to 23C and Turn Off Chamber After Test
                app.var_return_ambient.set(True)
                app._on_toggle_return_ambient()
                self.assertTrue(app.var_return_ambient.get())
                self.assertFalse(app.var_turn_off_chamber.get())

                app.var_turn_off_chamber.set(True)
                app._on_toggle_turn_off_chamber()
                self.assertTrue(app.var_turn_off_chamber.get())
                self.assertFalse(app.var_return_ambient.get())

                app.var_turn_off_chamber.set(False)
                app._on_toggle_turn_off_chamber()
                self.assertFalse(app.var_return_ambient.get())
                self.assertFalse(app.var_turn_off_chamber.get())

                # Conflicting saved settings (True for both) resolve safely to Return 23C only
                config.save_app_settings(
                    {"return_chamber_ambient": True, "turn_off_chamber_after_test": True},
                    path=cfg_path,
                )
                app._load_persisted_settings()
                self.assertTrue(app.var_return_ambient.get())
                self.assertFalse(app.var_turn_off_chamber.get())

                # 2) Checking enables hr/min and persists to settings.json
                app.var_custom_ramp_enabled.set(True)
                app.var_ramp_hours.set(1)
                app.var_ramp_minutes.set(30)
                app._on_toggle_custom_ramp()
                self.assertEqual(str(app.spn_ramp_hours.cget("state")), "normal")
                self.assertEqual(str(app.spn_ramp_minutes.cget("state")), "normal")
                loaded = config.load_app_settings(path=cfg_path)
                self.assertIs(loaded.get("chamber_custom_ramp_enabled"), True)
                self.assertEqual(loaded.get("chamber_ramp_hours"), 1)
                self.assertEqual(loaded.get("chamber_ramp_minutes"), 30)
            finally:
                root.destroy()

            # 3) Engine default mode (unchecked) commands target directly
            q1 = queue.Queue()
            eng1 = test_engine.AutomationEngine(q1, threading.Event())
            sent_sp1 = []
            eng1.hw = mock.MagicMock()
            eng1.hw.set_chamber_temp.side_effect = lambda sp: sent_sp1.append(sp)
            eng1.hw.read_gp10_data.return_value = (25.0, 60.0, 4.1, 0.0, 0.0, {})
            p_def = {
                "target_temp": 60.0,
                "fast_forward": True,
                "chamber_custom_ramp_enabled": False,
                "chamber_ramp_hours": 1,
                "chamber_ramp_minutes": 30,
            }
            eng1.params = dict(p_def)
            eng1._run_ramping(p_def, 0.0, 60.0, None, None, lambda *_a, **_k: None)
            self.assertEqual(sent_sp1, [60.0])

            # 4) Engine custom 0h 0m edge case (no ZeroDivisionError, commands target directly)
            q2 = queue.Queue()
            eng2 = test_engine.AutomationEngine(q2, threading.Event())
            sent_sp2 = []
            eng2.hw = mock.MagicMock()
            eng2.hw.set_chamber_temp.side_effect = lambda sp: sent_sp2.append(sp)
            eng2.hw.read_gp10_data.return_value = (25.0, 60.0, 4.1, 0.0, 0.0, {})
            p_zero = {
                "target_temp": 60.0,
                "fast_forward": True,
                "chamber_custom_ramp_enabled": True,
                "chamber_ramp_hours": 0,
                "chamber_ramp_minutes": 0,
            }
            eng2.params = dict(p_zero)
            eng2._run_ramping(p_zero, 0.0, 60.0, None, None, lambda *_a, **_k: None)
            self.assertEqual(sent_sp2, [60.0])

            # 5) Engine custom controlled ramp (0h 1m = 60s) linearly steps setpoint 20C -> 40C -> 60C
            q3 = queue.Queue()
            eng3 = test_engine.AutomationEngine(q3, threading.Event())
            sent_sp3 = []
            eng3.hw = mock.MagicMock()
            eng3.hw.set_chamber_temp.side_effect = lambda sp: sent_sp3.append(sp)
            reads = iter([
                (20.0, 20.0, 4.1, 0.0, 0.0, {}),
                (40.0, 40.0, 4.1, 0.0, 0.0, {}),
                (60.0, 60.0, 4.1, 0.0, 0.0, {}),
            ])
            eng3.hw.read_gp10_data.side_effect = lambda *_a, **_k: next(reads)
            p_cust = {
                "target_temp": 60.0,
                "fast_forward": True,
                "chamber_custom_ramp_enabled": True,
                "chamber_ramp_hours": 0,
                "chamber_ramp_minutes": 1,
            }
            eng3.params = dict(p_cust)
            # Monotonic clock: init=0, step1(loop_start=0, now=0, sleep_check=0), step2(loop_start=30, now=30, sleep=30), step3(loop_start=60, now=60)
            clk = iter([0.0, 0.0, 0.0, 0.0, 30.0, 30.0, 30.0, 60.0, 60.0, 60.0])
            with mock.patch.object(test_engine.time, "monotonic", side_effect=lambda: next(clk, 60.0)), \
                 mock.patch.object(eng3.stop_event, "wait", return_value=False):
                eng3._run_ramping(p_cust, 0.0, 60.0, None, None, lambda *_a, **_k: None)
            self.assertEqual(sent_sp3, [20.0, 40.0, 60.0])
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
