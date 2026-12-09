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

import config
import hardware_sim
import test_engine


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
        import config as _c
        import hardware_sim as _hs
        import hardware_real as _hr
        import test_engine as _te
        import main_gui as _mg
        import ui as _ui
        import drivers as _drv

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
        from drivers.oscilloscope import KeysightInfiniiVisionScope, _resolve_scope_params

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
        from drivers.datalogger import YokogawaGPDriver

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


class Test08PSUBeepNotification(unittest.TestCase):
    def test_mosfet_on_sends_syst_beep_and_ignores_visa_error(self):
        import hardware_real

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


if __name__ == "__main__":
    unittest.main(verbosity=2)
