# =====================================================================
# FILE: ui/queue_handler.py
# Main-Thread Queue Polling & Message Dispatch for CellShortGUI
# =====================================================================
import os
import tkinter as tk
from tkinter import messagebox

from src import config
from src.ui.plotting import redraw_plots_if_due


def poll_queue(app):
    """Drain msg_queue on the Tkinter main thread and schedule the next poll."""
    if not app.root.winfo_exists():
        return
    force_redraw = False
    while not app.msg_queue.empty():
        tag, payload = app.msg_queue.get_nowait()
        if tag == "LOG":
            app._append_log(payload)
        elif tag == "STATUS":
            txt, bg, fg = payload
            app.lbl_status.config(text=txt, bg=bg, fg=fg)
        elif tag == "SOAK_TIMER":
            rem_sec, total_sec, state_str = payload
            sec_i = max(0, int(round(rem_sec)))
            if sec_i >= 3600:
                time_str = f"{sec_i // 3600:02d}:{(sec_i % 3600) // 60:02d}:{sec_i % 60:02d}"
            else:
                time_str = f"{sec_i // 60:02d}:{sec_i % 60:02d}"
            pct = 100.0 * (1.0 - (rem_sec / total_sec)) if total_sec and total_sec > 0 else 0.0
            pct = max(0.0, min(100.0, pct))
            if state_str in ("SKIPPED", "WAITING", "RESET"):
                app.lbl_soak_timer.config(text="--:--", fg="#495057")
                app.pb_soak["value"] = 0.0
            elif state_str == "ACTIVE":
                app.lbl_soak_timer.config(text=time_str, fg="#5f3dc4")
                app.pb_soak["value"] = pct
            elif state_str == "PAUSED":
                app.lbl_soak_timer.config(text=f"{time_str} (PAUSED)", fg="#d9480f")
            elif state_str == "DONE":
                app.lbl_soak_timer.config(text="00:00", fg="#2b8a3e")
                app.pb_soak["value"] = 100.0
                app._soak_done_flag = True
            elif state_str == "PRE_SHORT":
                app.lbl_soak_timer.config(text=f"{max(0.0, float(rem_sec)):.1f}s", fg="#d9480f")
                app.pb_soak["value"] = pct
            elif state_str == "PRE_SHORT_PAUSED":
                app.lbl_soak_timer.config(text=f"{max(0.0, float(rem_sec)):.1f}s (PAUSED)", fg="#d9480f")
            elif state_str == "SHORT_ACTIVE":
                app.lbl_soak_timer.config(text=time_str, fg="#c92a2a")
                app.pb_soak["value"] = pct
            elif state_str == "SHORT_PAUSED":
                app.lbl_soak_timer.config(text=f"{time_str} (PAUSED)", fg="#d9480f")
            elif state_str == "RES_WARMUP":
                app.lbl_soak_timer.config(text=f"{max(0.0, float(rem_sec)):.1f}s", fg="#d9480f")
                app.pb_soak["value"] = pct
            elif state_str == "RES_MEASURE":
                app.lbl_soak_timer.config(text=time_str, fg="#5f3dc4")
                app.pb_soak["value"] = pct
            elif state_str == "RES_PAUSED":
                app.lbl_soak_timer.config(text=f"{time_str} (PAUSED)", fg="#d9480f")
        elif tag == "DATA":
            el, tc, ta, vc, ia, extras, txt, bg, fg = payload
            app.lbl_status.config(text=txt, bg=bg, fg=fg)
            app.lbl_tcell.config(text=f"{tc:.2f} °C")
            app.lbl_tamb.config(text=f"{ta:.2f} °C")
            app.lbl_volt.config(text=f"{vc:.4f} V")
            app.lbl_curr.config(text=f"{ia:.2f} A")

            app.hist_t.append(el)
            app.hist_tcell.append(tc)
            app.hist_tamb.append(ta)
            app.hist_v.append(vc)
            app.hist_i.append(ia)
            if isinstance(extras, dict):
                extra_palette = ["#2b8a3e", "#9c36b5", "#0b7285", "#e67700", "#c2255c", "#5c940d", "#364fc7"]
                legend_t_dirty = False
                legend_v_dirty = False
                for lbl, val in extras.items():
                    if not isinstance(val, (int, float)):
                        continue
                    series = app.extra_hist.setdefault(lbl, {"t": [], "v": []})
                    series["t"].append(el)
                    series["v"].append(val)
                    if lbl not in app.extra_lines:
                        mode = app._active_extra_modes.get(
                            lbl, "VOLT" if "volt" in lbl.lower() else "TC"
                        )
                        color = extra_palette[len(app.extra_lines) % len(extra_palette)]
                        if mode == "VOLT":
                            (ln,) = app.ax_v.plot([], [], color=color, lw=1.3, ls=":", label=f"{lbl} (V)")
                            app.extra_lines[lbl] = ("volt", ln)
                            legend_v_dirty = True
                        else:
                            (ln,) = app.ax_t.plot([], [], color=color, lw=1.4, ls="-.", label=f"{lbl} (°C)")
                            app.extra_lines[lbl] = ("temp", ln)
                            legend_t_dirty = True
                if legend_t_dirty:
                    app.ax_t.legend(loc="upper right", fontsize=8)
                if legend_v_dirty:
                    app._update_vi_legend()
            app._plot_dirty = True
        elif tag == "DETECT_DONE":
            res = payload
            app.is_detecting = False
            if not app.is_running:
                app.btn_detect.config(state=tk.NORMAL, text="Auto-Detect")
                app.btn_verify_hw.config(state=tk.NORMAL)

            for line in res.get("logs", []):
                app._append_log(line)

            all_visa = [
                item["address"]
                for item in res.get("all_visa_resources", [])
                if isinstance(item, dict) and item.get("address")
            ]

            from src.drivers.visa_utils import NO_VISA_PLACEHOLDER

            def _ordered_vals(primary_addr):
                vals = []
                for a in ([primary_addr] if primary_addr else []) + all_visa:
                    if a and a != NO_VISA_PLACEHOLDER and a not in vals:
                        vals.append(a)
                return vals if vals else [NO_VISA_PLACEHOLDER]

            if app.var_use_chamber.get():
                ch = res.get("chamber", {})
                ch_addr = ch.get("address", "") if ch.get("found") else ""
                app.ent_ch_gpib.config(values=_ordered_vals(ch_addr))
                if ch_addr:
                    app.var_ch_gpib.set(ch_addr)
                    app._set_badge(app.badge_chamber, "OK")
                else:
                    app._set_badge(app.badge_chamber, "Not Found")
            else:
                app._set_badge(app.badge_chamber, "Disabled")

            psu = res.get("psu", {})
            psu_addr = (psu.get("address") or psu.get("addr") or "") if psu.get("found") else ""
            app.ent_psu_gpib.config(values=_ordered_vals(psu_addr))
            if psu_addr:
                det_psu_prof = psu.get("psu_profile") or psu.get("profile")
                if det_psu_prof in config.PSU_PROFILES:
                    app.var_psu_profile.set(det_psu_prof)
                    app._on_change_psu_profile()
                app.var_psu_gpib.set(psu_addr)
                app._set_badge(app.badge_psu, "OK")
            else:
                app._set_badge(app.badge_psu, "Not Found")

            inj_psu = res.get("inj_psu", {})
            inj_addr = (inj_psu.get("address") or inj_psu.get("addr") or "") if inj_psu.get("found") else ""
            app.ent_inj_psu_gpib.config(values=_ordered_vals(inj_addr))
            if config.is_verify_resistance_mode(app.var_mode.get()):
                if inj_addr:
                    det_inj_prof = inj_psu.get("psu_profile") or inj_psu.get("profile")
                    if det_inj_prof in config.PSU_PROFILES:
                        app.var_inj_psu_profile.set(det_inj_prof)
                        app._on_change_inj_psu_profile()
                    app.var_inj_psu_gpib.set(inj_addr)
                    app._set_badge(app.badge_inj_psu, "OK")
                else:
                    app._set_badge(app.badge_inj_psu, "Not Found")
            else:
                app._set_badge(app.badge_inj_psu, "Disabled")

            gp10 = res.get("gp10", {})
            if gp10.get("found") and gp10.get("address"):
                if gp10.get("profile") in config.DATALOGGER_PROFILES:
                    app.var_dl_profile.set(gp10["profile"])
                app.var_gp10_ip.set(gp10["address"])
                if gp10.get("port"):
                    app.var_gp10_port.set(str(gp10["port"]))
                app._update_gp10_btn_label()
                app._set_badge(app.badge_gp10, "OK")
            else:
                app._set_badge(app.badge_gp10, "Not Found")

            if app.var_use_scope.get():
                sc = res.get("scope", {})
                sc_addr = sc.get("address", "") if sc.get("found") else ""
                app.ent_sc_gpib.config(values=_ordered_vals(sc_addr))
                if sc_addr:
                    if sc.get("profile") in config.SCOPE_PROFILES:
                        app.var_scope_profile.set(sc["profile"])
                    app.var_sc_gpib.set(sc_addr)
                    app._update_scope_btn_label()
                    app._set_badge(app.badge_scope, "OK")
                else:
                    app._set_badge(app.badge_scope, "Not Found")
            else:
                app._set_badge(app.badge_scope, "Disabled")
            app._invalidate_equipment_verification()
            app._append_log(
                "Auto-Detect complete. Review detected addresses and click '✔ VERIFY EQUIPMENT' "
                "before starting a live hardware test."
            )
        elif tag == "VERIFY_HW_DONE":
            report = payload if isinstance(payload, dict) else {}
            app.is_verifying_hw = False
            if not app.is_running:
                app.btn_verify_hw.config(state=tk.NORMAL, text="✔ VERIFY EQUIPMENT")
                app.btn_detect.config(state=tk.NORMAL)

            for line in report.get("logs", []):
                app._append_log(line)

            items = report.get("items", {})

            def _item_badge(item_dict):
                if not isinstance(item_dict, dict):
                    return "ERR"
                st = item_dict.get("status")
                if st == "OK":
                    return "OK"
                if st == "DISABLED":
                    return "Disabled"
                return "ERR"

            app._set_badge(app.badge_chamber, _item_badge(items.get("chamber")))
            app._set_badge(app.badge_psu, _item_badge(items.get("psu")))
            if "inj_psu" in items:
                app._set_badge(app.badge_inj_psu, _item_badge(items.get("inj_psu")))
            else:
                app._set_badge(app.badge_inj_psu, "Disabled")
            app._set_badge(app.badge_gp10, _item_badge(items.get("gp10")))
            app._set_badge(app.badge_scope, _item_badge(items.get("scope")))

            all_ok = bool(report.get("all_ok", False))
            rep_fp = report.get("fingerprint")
            if all_ok and rep_fp is not None and rep_fp == app._get_connection_fingerprint():
                app.equipment_verified_ok = True
                app._verified_fingerprint = rep_fp
            else:
                app._invalidate_equipment_verification()
            snap = report.get("snapshot")
            if all_ok:
                snap_txt = ""
                if isinstance(snap, dict):
                    snap_txt = (
                        "\n\nLive Datalogger Snapshot:\n"
                        f"  • Chamber Temp : {snap['chamber_temp']:.2f} °C\n"
                        f"  • Cell Temp    : {snap['cell_temp']:.2f} °C\n"
                        f"  • Cell OCV     : {snap['cell_volt']:.4f} V\n"
                        f"  • Shunt mV     : {snap['shunt_mv']:.3f} mV"
                    )
                ok_lines = [
                    f"  • {k.upper()}: {v.get('status')} — {v.get('detail', '')}"
                    for k, v in items.items()
                    if v.get("status") == "OK"
                ]
                msg = (
                    "All enabled equipment passed non-destructive communication and safety checks "
                    "(all connected PSUs verified OFF).\n\n"
                    + "\n".join(ok_lines)
                    + snap_txt
                )
                messagebox.showinfo("Equipment Verification — ALL OK", msg)
            else:
                friendly_names = {
                    "psu": f"MOSFET PSU ({app.var_psu_profile.get()})",
                    "inj_psu": f"Injection PSU ({app.var_inj_psu_profile.get()})",
                    "gp10": f"Datalogger ({app.var_dl_profile.get()})",
                    "chamber": "Chamber PDL-3J",
                    "scope": f"Oscilloscope ({app.var_scope_profile.get()})",
                }
                err_lines = [
                    f"  • MISSING / ERROR: {friendly_names.get(k, k.upper())} — {v.get('detail', 'Unknown error')}"
                    for k, v in items.items()
                    if v.get("status") not in ("OK", "DISABLED")
                ]
                msg = (
                    "One or more instruments failed verification:\n\n"
                    + ("\n".join(err_lines) if err_lines else "Unknown verification failure.")
                    + "\n\nCheck System Event Log, cables, addresses, or thermocouple wiring before starting."
                )
                messagebox.showerror("Equipment Verification — ISSUE DETECTED", msg)
        elif tag == "GP10_CFG_DONE":
            ok, msg = payload
            app.is_pushing_gp10 = False
            app._append_log(msg)
            dl_short = config.get_datalogger_short_name(app.var_dl_profile.get())
            if ok:
                messagebox.showinfo(f"{dl_short} Configuration", msg)
            else:
                messagebox.showerror(f"{dl_short} Configuration Error", msg)
        elif tag == "SCOPE_CFG_DONE":
            ok, msg = payload
            app.is_pushing_scope = False
            app._append_log(msg)
            sc_short = config.get_scope_short_name(app.var_scope_profile.get())
            if ok:
                messagebox.showinfo(f"{sc_short} Configuration", msg)
            else:
                messagebox.showerror(f"{sc_short} Configuration Error", msg)
        elif tag == "MANUAL_SCOPE_CAP_DONE":
            ok, _kind, _out_path, msg = payload
            app.is_capturing_scope = False
            enabled = bool(app.var_use_scope.get())
            for _btn in (getattr(app, "btn_cap_png", None), getattr(app, "btn_cap_csv", None)):
                if _btn is not None:
                    _btn.config(state=tk.NORMAL if enabled else tk.DISABLED)
            app._append_log(msg)
            if not ok:
                sc_short = config.get_scope_short_name(app.var_scope_profile.get())
                messagebox.showerror(f"{sc_short} Manual Capture Error", msg)
        elif tag == "CRITICAL_ALERT":
            app._append_log(payload)
            app.root.after(
                0,
                lambda m=payload: messagebox.showerror(
                    "CRITICAL SAFETY WARNING — MANUAL PSU CUTOFF REQUIRED", m
                ),
            )
        elif tag == "DONE":
            info = payload if isinstance(payload, dict) else {"verdict": str(payload)}
            verdict = info.get("verdict", "COMPLETED")
            fp_done = info.get("file_path")
            if fp_done and os.path.isdir(os.path.dirname(fp_done)):
                app._last_log_dir = os.path.dirname(fp_done)
            app.is_running = False
            app.active_sim_hw = None
            app.engine = None
            app.worker_thread = None
            app.pause_event.clear()
            app._set_setup_sections_state(True)
            app._set_test_params_state(True)
            app.btn_start.config(state=tk.NORMAL)
            app.btn_pause.config(state=tk.DISABLED, text="⏸ PAUSE", bg="#f08c00")
            app.btn_stop.config(state=tk.DISABLED)
            ok = "PASS" in verdict.upper()
            app.lbl_status.config(
                text=f"RESULT: {verdict}",
                bg="#d3f9d8" if ok else "#ffe3e3",
                fg="#2b8a3e" if ok else "#c92a2a",
            )
            app.lbl_soak_timer.config(text="--:--", fg="#495057")
            app.pb_soak["value"] = 0.0
            force_redraw = True
            app.root.after(100, lambda res=info: app._show_completion_popup(res))

    redraw_plots_if_due(app, force_redraw=force_redraw)

    if app.root.winfo_exists():
        app._poll_after_id = app.root.after(200, app._poll_queue)
