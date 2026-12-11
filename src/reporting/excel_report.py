# =====================================================================
# FILE: excel_report.py
# Excel Workbook Generation (Summary, Charts & Raw_Data)
# =====================================================================
import os
import math
from src import config

logger = config.get_logger(__name__)

try:
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    from openpyxl.chart import LineChart, Reference
    from openpyxl.utils import get_column_letter
    OPENPYXL_AVAILABLE = True
except ImportError:
    OPENPYXL_AVAILABLE = False


def export_short_circuit_report(xlsx_path, recovery_csv_path, headers, rows_buffer, meta, en_extras, log_fn=None):
    _log = log_fn if callable(log_fn) else (lambda _m: None)
    if not OPENPYXL_AVAILABLE:
        _log(
            f"WARNING: 'openpyxl' is not installed (pip install openpyxl). "
            f"Keeping crash-recovery CSV file: {recovery_csv_path}"
        )
        return recovery_csv_path

    try:
        wb = Workbook()

        # --- SHEET 1: SUMMARY ---
        ws_sum = wb.active
        ws_sum.title = "Summary"

        title_font = Font(name="Calibri", size=14, bold=True, color="FFFFFF")
        title_fill = PatternFill(start_color="1864AB", end_color="1864AB", fill_type="solid")
        hdr_font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
        hdr_fill = PatternFill(start_color="2B547E", end_color="2B547E", fill_type="solid")
        key_font = Font(name="Calibri", size=10, bold=True, color="212529")
        val_font = Font(name="Calibri", size=10, color="212529")
        thin_side = Side(style="thin", color="CCCCCC")
        cell_border = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)

        left_wrap = Alignment(horizontal="left", vertical="center", wrap_text=True)
        sec_fill = PatternFill(start_color="E7F1FF", end_color="E7F1FF", fill_type="solid")
        sec_font = Font(name="Calibri", size=10, bold=True, color="1B365D")
        alt_fill = PatternFill(start_color="F8F9FA", end_color="F8F9FA", fill_type="solid")
        white_fill = PatternFill(start_color="FFFFFF", end_color="FFFFFF", fill_type="solid")
        thin_grey = Side(style="thin", color="D0D7DE")
        sum_border = Border(left=thin_grey, right=thin_grey, top=thin_grey, bottom=thin_grey)

        ws_sum.merge_cells("A1:B1")
        ws_sum["A1"] = "3mOhm Cell Short Circuit Test Report"
        ws_sum["A1"].font = title_font
        ws_sum["A1"].fill = title_fill
        ws_sum["A1"].alignment = Alignment(horizontal="left", vertical="center")
        ws_sum.row_dimensions[1].height = 28

        ws_sum["A3"] = "Parameter"
        ws_sum["B3"] = "Value"
        ws_sum.row_dimensions[3].height = 22
        for col_l in ("A", "B"):
            ws_sum[f"{col_l}3"].font = hdr_font
            ws_sum[f"{col_l}3"].fill = hdr_fill
            ws_sum[f"{col_l}3"].alignment = left_wrap
            ws_sum[f"{col_l}3"].border = sum_border

        idns = meta.get("instrument_idns") or {}
        summary_sections = [
            ("1. Sample & Test Information", [
                ("Sample ID", meta["sample_id"], None),
                ("Operator", meta.get("operator", "N/A"), None),
                ("Battery/Cell Model", meta.get("cell_model", "N/A"), None),
                ("Remarks", meta.get("remarks", "N/A"), None),
                ("Start Time", meta["start_time"], None),
                ("End Time", meta["end_time"], None),
                ("Operation Mode", meta["mode"], None),
            ]),
            ("2. Test Configuration", [
                (meta["ref_temp_label"], meta["ref_temp"], "0.0"),
                ("MOSFET PSU Model", f"{meta.get('psu_profile', config.DEFAULT_PSU_PROFILE)} (Ch {meta.get('psu_channel', 1)})", None),
                ("MOSFET Control Voltage (V)", meta["mosfet_v"], "0.0"),
                ("Shunt Ratio (A/mV)", meta["shunt_ratio"], "0.0"),
                (
                    "Short-Circuit Duration (min)",
                    f"{meta.get('short_duration_min', config.DEFAULT_SHORT_DURATION_MIN):g} "
                    f"({meta.get('short_duration_s', config.DEFAULT_SHORT_DURATION_S):.0f}s)",
                    None,
                ),
            ]),
            ("3. Measurement Results", [
                ("Initial Cell OCV (V)", meta["initial_ocv"] if meta["initial_ocv"] is not None else "N/A", "0.0000"),
                ("Peak Short Current (A)", meta["peak_current_a"], "0.00"),
                (
                    f"Max Sensor Temp (°C) [{meta['max_temp_sensor']}]",
                    meta["max_temp_c"] if meta["max_temp_c"] is not None else "N/A",
                    "0.00",
                ),
                ("Final Cell Voltage (V)", meta["final_volt_v"] if meta["final_volt_v"] is not None else "N/A", "0.0000"),
            ]),
            ("4. Oscilloscope Capture", [
                ("Scope Triggered", meta.get("scope_triggered", "N/A") if meta["use_scope"] else "N/A", None),
                (
                    "Scope Peak Current (A)",
                    meta["scope_ipeak"] if (meta["use_scope"] and meta["scope_ipeak"] is not None) else "N/A",
                    "0.00",
                ),
                (
                    "Scope Min Voltage (V)",
                    meta["scope_vmin"] if (meta["use_scope"] and meta["scope_vmin"] is not None) else "N/A",
                    "0.0000",
                ),
                ("Scope Clipping Warning", meta.get("scope_clipped", "N/A") if meta["use_scope"] else "N/A", None),
                ("Oscilloscope File", meta.get("scope_file", "None (Not Triggered / Disabled)"), None),
                ("Oscilloscope PNG Path", meta.get("scope_png_path", "None (Not Captured / Disabled)"), None),
                ("Oscilloscope CSV Path", meta.get("scope_csv_path", "None (Not Captured / Disabled)"), None),
            ]),
            ("5. Instrument Traceability (*IDN?)", [
                ("PSU *IDN?", idns.get("psu", "N/A"), None),
                ("Datalogger *IDN?", idns.get("datalogger", "N/A"), None),
                ("Oscilloscope *IDN?", idns.get("oscilloscope", "N/A"), None),
                ("Chamber *IDN?", idns.get("chamber", "N/A"), None),
            ]),
            ("6. Audit & Verdict", [
                ("Admin Pre-Check Bypass", meta.get("admin_bypass", "NO"), None),
                ("Mid-Test Parameter Changes", meta.get("audit_notes", "None"), None),
                ("Final Verdict", meta["verdict"], None),
            ]),
        ]

        row_idx = 4
        for sec_title, rows in summary_sections:
            ws_sum.merge_cells(start_row=row_idx, start_column=1, end_row=row_idx, end_column=2)
            c_sec = ws_sum.cell(row=row_idx, column=1, value=sec_title)
            c_sec.font = sec_font
            c_sec.fill = sec_fill
            c_sec.alignment = left_wrap
            c_sec.border = sum_border
            ws_sum.cell(row=row_idx, column=2).border = sum_border
            ws_sum.cell(row=row_idx, column=2).fill = sec_fill
            ws_sum.row_dimensions[row_idx].height = 22
            row_idx += 1

            for r_i, (k, v, num_fmt) in enumerate(rows):
                c_k = ws_sum.cell(row=row_idx, column=1, value=k)
                c_v = ws_sum.cell(row=row_idx, column=2, value=v)
                row_fill = alt_fill if (r_i % 2 == 1) else white_fill
                c_k.font = key_font
                c_v.font = val_font
                c_k.fill = row_fill
                c_v.fill = row_fill
                c_k.alignment = left_wrap
                c_v.alignment = left_wrap
                c_k.border = sum_border
                c_v.border = sum_border
                if num_fmt and isinstance(v, (int, float)) and not isinstance(v, bool):
                    c_v.number_format = num_fmt
                if k == "Final Verdict":
                    is_pass = "PASS" in str(v).upper()
                    c_v.font = Font(name="Calibri", size=10, bold=True, color="2B8A3E" if is_pass else "C92A2A")
                    c_v.fill = PatternFill(
                        start_color="D3F9D8" if is_pass else "FFE3E3",
                        end_color="D3F9D8" if is_pass else "FFE3E3",
                        fill_type="solid",
                    )
                v_str = str(v) if v is not None else ""
                est_lines = max(1, sum(max(1, math.ceil(len(part) / 66)) for part in v_str.split("\n")))
                ws_sum.row_dimensions[row_idx].height = max(20, est_lines * 15 + 6)
                row_idx += 1

        ws_sum.column_dimensions["A"].width = 36
        ws_sum.column_dimensions["B"].width = 72
        ws_sum.sheet_properties.pageSetUpPr.fitToPage = True
        ws_sum.page_setup.fitToWidth = 1
        ws_sum.page_setup.fitToHeight = 0

        # --- SHEET 2: RAW_DATA ---
        ws_raw = wb.create_sheet(title="Raw_Data")
        ws_raw.append(headers)
        for col_idx in range(1, len(headers) + 1):
            cell = ws_raw.cell(row=1, column=col_idx)
            cell.font = hdr_font
            cell.fill = hdr_fill
            cell.alignment = Alignment(horizontal="center", vertical="center")
            cell.border = cell_border

        for row in rows_buffer:
            ws_raw.append(row)

        # Number formatting
        max_row = ws_raw.max_row
        max_col = ws_raw.max_column
        for r in range(2, max_row + 1):
            ws_raw.cell(row=r, column=2).number_format = "0.0"
            ws_raw.cell(row=r, column=4).number_format = "0.00"
            ws_raw.cell(row=r, column=5).number_format = "0.00"
            ws_raw.cell(row=r, column=6).number_format = "0.0000"
            ws_raw.cell(row=r, column=7).number_format = "0.000"
            ws_raw.cell(row=r, column=8).number_format = "0.00"
            for ex_i, ch_cfg in enumerate(en_extras, start=9):
                ws_raw.cell(row=r, column=ex_i).number_format = "0.00" if ch_cfg["mode"] == "TC" else "0.0000"

        ws_raw.freeze_panes = "A2"
        ws_raw.auto_filter.ref = f"A1:{get_column_letter(max_col)}{max_row}"

        for col_idx in range(1, max_col + 1):
            col_letter = get_column_letter(col_idx)
            max_len = len(str(headers[col_idx - 1]))
            for r in range(2, min(max_row + 1, 200)):
                val = ws_raw.cell(row=r, column=col_idx).value
                if val is not None:
                    max_len = max(max_len, len(str(val)))
            ws_raw.column_dimensions[col_letter].width = min(max(max_len + 4, 12), 28)

        # --- NATIVE CHARTS ON SUMMARY SHEET ---
        if max_row >= 3:
            cats = Reference(ws_raw, min_col=2, min_row=2, max_row=max_row)

            # Chart 1: Temperature Profile (Channel 1, Channel 2 + Extra TC channels)
            ch_temp = LineChart()
            ch_temp.title = "Temperature Profile (°C vs Elapsed Time)"
            ch_temp.style = 10
            ch_temp.y_axis.title = "Temperature (°C)"
            ch_temp.x_axis.title = "Elapsed Time (s)"
            ch_temp.width = 18
            ch_temp.height = 9.5

            temp_cols = [4, 5] + [
                9 + i for i, c in enumerate(en_extras) if c.get("mode") == "TC"
            ]
            for col_i in temp_cols:
                data_ref = Reference(ws_raw, min_col=col_i, min_row=1, max_row=max_row)
                ch_temp.add_data(data_ref, titles_from_data=True)
            ch_temp.set_categories(cats)
            ws_sum.add_chart(ch_temp, "D3")

            # Chart 2: Cell Voltage (V) & Short Current (A)
            ch_vi = LineChart()
            ch_vi.title = "Cell Voltage (V) & Short Current (A) vs Elapsed Time"
            ch_vi.style = 12
            ch_vi.y_axis.title = "Voltage (V) / Current (A)"
            ch_vi.x_axis.title = "Elapsed Time (s)"
            ch_vi.width = 18
            ch_vi.height = 9.5

            for col_i in (6, 8):
                data_ref = Reference(ws_raw, min_col=col_i, min_row=1, max_row=max_row)
                ch_vi.add_data(data_ref, titles_from_data=True)
            ch_vi.set_categories(cats)
            ws_sum.add_chart(ch_vi, "D22")

        wb.save(xlsx_path)

        # Remove crash-recovery CSV only after .xlsx save succeeds
        if os.path.exists(recovery_csv_path):
            try:
                os.remove(recovery_csv_path)
            except Exception as e:
                logger.warning("Failed to remove recovery CSV '%s': %s", recovery_csv_path, e)

        return xlsx_path
    except Exception as e:
        logger.exception("Excel export failed for '%s'", xlsx_path)
        _log(f"Excel export failed ({e}). Crash-recovery CSV preserved: {recovery_csv_path}")
        return recovery_csv_path


def export_resistance_report(xlsx_path, recovery_csv_path, headers, rows_buffer, meta, log_fn=None):
    _log = log_fn if callable(log_fn) else (lambda _m: None)
    """Export dedicated Loop Resistance Verification report (Summary + LineChart + Raw_Data)."""
    if not OPENPYXL_AVAILABLE:
        _log(
            f"WARNING: 'openpyxl' is not installed (pip install openpyxl). "
            f"Keeping crash-recovery CSV file: {recovery_csv_path}"
        )
        return recovery_csv_path

    try:
        wb = Workbook()

        # --- SHEET 1: SUMMARY ---
        ws_sum = wb.active
        ws_sum.title = "Summary"

        title_font = Font(name="Calibri", size=14, bold=True, color="FFFFFF")
        title_fill = PatternFill(start_color="1864AB", end_color="1864AB", fill_type="solid")
        hdr_font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
        hdr_fill = PatternFill(start_color="2B547E", end_color="2B547E", fill_type="solid")
        key_font = Font(name="Calibri", size=10, bold=True, color="212529")
        val_font = Font(name="Calibri", size=10, color="212529")
        thin_side = Side(style="thin", color="CCCCCC")
        cell_border = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)

        ws_sum.merge_cells("A1:B1")
        ws_sum["A1"] = "3mOhm Loop Resistance Verification Report"
        ws_sum["A1"].font = title_font
        ws_sum["A1"].fill = title_fill
        ws_sum["A1"].alignment = Alignment(horizontal="left", vertical="center")
        ws_sum.row_dimensions[1].height = 26

        ws_sum["A3"] = "Parameter"
        ws_sum["B3"] = "Value"
        for col_l in ("A", "B"):
            ws_sum[f"{col_l}3"].font = hdr_font
            ws_sum[f"{col_l}3"].fill = hdr_fill
            ws_sum[f"{col_l}3"].border = cell_border

        summary_rows = [
            ("Sample / Fixture ID", meta["sample_id"]),
            ("Start Time", meta["start_time"]),
            ("End Time", meta["end_time"]),
            ("Operation Mode", meta["mode"]),
            ("MOSFET PSU Model", f"{meta['psu_profile']} (Ch {meta['psu_channel']})"),
            ("MOSFET Control Voltage (V)", meta["mosfet_v"]),
            ("Injection PSU Model", f"{meta['inj_psu_profile']} (Ch {meta['inj_psu_channel']})"),
            ("Injection Setpoint (A / V Limit)", f"{meta['inj_current_a']} A / {meta['inj_volt_limit']} V"),
            ("Shunt Ratio (A/mV)", meta["shunt_ratio"]),
            ("Valid Samples Collected", f"{meta['valid_samples']}"),
            (
                "Average Ambient Temp (°C)",
                meta["avg_amb_temp_c"] if meta.get("avg_amb_temp_c") is not None else "N/A",
            ),
            ("Average Loop Vdrop (mV)", meta["avg_vdrop_mv"] if meta["avg_vdrop_mv"] is not None else "N/A"),
            ("Average Injected Current (A)", meta["avg_curr_a"]),
            ("Average Loop Resistance (mOhm)", meta["avg_r_mohm"] if meta["avg_r_mohm"] is not None else "N/A"),
            ("Min Loop Resistance (mOhm)", meta["min_r_mohm"] if meta["min_r_mohm"] is not None else "N/A"),
            ("Max Loop Resistance (mOhm)", meta["max_r_mohm"] if meta["max_r_mohm"] is not None else "N/A"),
            ("IEC 60079-11 Spec Limit (mOhm)", f"< {meta['limit_mohm']:.2f} mOhm"),
            ("Admin Pre-Check Bypass", meta.get("admin_bypass", "NO")),
            ("Final Verdict", meta["verdict"]),
        ]

        for idx, (k, v) in enumerate(summary_rows, start=4):
            c_k = ws_sum.cell(row=idx, column=1, value=k)
            c_v = ws_sum.cell(row=idx, column=2, value=v)
            c_k.font = key_font
            c_v.font = val_font
            c_k.border = cell_border
            c_v.border = cell_border
            if k == "Final Verdict":
                is_pass = str(v).upper().startswith("PASS")
                c_v.font = Font(name="Calibri", size=10, bold=True, color="2B8A3E" if is_pass else "C92A2A")
                c_v.fill = PatternFill(
                    start_color="D3F9D8" if is_pass else "FFE3E3",
                    end_color="D3F9D8" if is_pass else "FFE3E3",
                    fill_type="solid",
                )

        ws_sum.column_dimensions["A"].width = 36
        ws_sum.column_dimensions["B"].width = 40

        # --- SHEET 2: RAW_DATA ---
        ws_raw = wb.create_sheet(title="Raw_Data")
        ws_raw.append(headers)
        for col_idx in range(1, len(headers) + 1):
            cell = ws_raw.cell(row=1, column=col_idx)
            cell.font = hdr_font
            cell.fill = hdr_fill
            cell.alignment = Alignment(horizontal="center", vertical="center")
            cell.border = cell_border

        for row in rows_buffer:
            ws_raw.append(row)

        max_row = ws_raw.max_row
        max_col = ws_raw.max_column
        for r in range(2, max_row + 1):
            ws_raw.cell(row=r, column=2).number_format = "0.0"
            ws_raw.cell(row=r, column=3).number_format = "0"
            ws_raw.cell(row=r, column=4).number_format = "0.0000"
            ws_raw.cell(row=r, column=5).number_format = "0.000"
            ws_raw.cell(row=r, column=6).number_format = "0.00"
            ws_raw.cell(row=r, column=7).number_format = "0.0000"

        ws_raw.freeze_panes = "A2"
        ws_raw.auto_filter.ref = f"A1:{get_column_letter(max_col)}{max_row}"

        for col_idx in range(1, max_col + 1):
            col_letter = get_column_letter(col_idx)
            max_len = len(str(headers[col_idx - 1]))
            for r in range(2, min(max_row + 1, 200)):
                val = ws_raw.cell(row=r, column=col_idx).value
                if val is not None:
                    max_len = max(max_len, len(str(val)))
            ws_raw.column_dimensions[col_letter].width = min(max(max_len + 4, 12), 26)

        # --- NATIVE LINE CHART ON SUMMARY SHEET ---
        if max_row >= 3:
            cats = Reference(ws_raw, min_col=3, min_row=2, max_row=max_row)
            ch_res = LineChart()
            ch_res.title = "Calculated Loop Resistance (mOhm vs Sample No)"
            ch_res.style = 10
            ch_res.y_axis.title = "Resistance (mOhm)"
            ch_res.x_axis.title = "Sample No"
            ch_res.width = 18
            ch_res.height = 10.0

            data_ref = Reference(ws_raw, min_col=7, min_row=1, max_row=max_row)
            ch_res.add_data(data_ref, titles_from_data=True)
            ch_res.set_categories(cats)
            ws_sum.add_chart(ch_res, "D3")

        wb.save(xlsx_path)

        if os.path.exists(recovery_csv_path):
            try:
                os.remove(recovery_csv_path)
            except Exception as e:
                logger.warning("Failed to remove resistance recovery CSV '%s': %s", recovery_csv_path, e)

        return xlsx_path
    except Exception as e:
        logger.exception("Resistance Excel export failed for '%s'", xlsx_path)
        _log(f"Resistance Excel export failed ({e}). Crash-recovery CSV preserved: {recovery_csv_path}")
        return recovery_csv_path


def _write_txt_report_file(txt_path, title, summary_pairs, headers, rows_buffer, recovery_path, log_fn=None):
    """Write a Notepad-friendly UTF-8 CRLF plain-text report (summary header + tab-separated table)."""
    _log = log_fn if callable(log_fn) else (lambda _m: None)
    try:
        lines = [
            "======================================================================",
            title,
            "======================================================================",
        ]
        for k, v in summary_pairs:
            lines.append(f"{k}: {v}")
        lines.append("")
        lines.append("----------------------------------------------------------------------")
        lines.append("RAW DATA (TAB-SEPARATED)")
        lines.append("----------------------------------------------------------------------")
        lines.append("\t".join(str(h) for h in headers))
        for row in rows_buffer:
            lines.append("\t".join("" if cell is None else str(cell) for cell in row))
        content = "\r\n".join(lines) + "\r\n"
        with open(txt_path, "w", encoding="utf-8", newline="") as f:
            f.write(content)
        _log(f"Text report saved: {txt_path}")
        if recovery_path and os.path.exists(recovery_path):
            try:
                os.remove(recovery_path)
            except Exception as rm_exc:
                _log(f"Notice: Could not delete temporary recovery file: {rm_exc}")
        return txt_path
    except Exception as e:
        _log(f"ERROR saving plain-text report: {e}")
        return recovery_path


def export_short_circuit_txt_report(txt_path, recovery_path, headers, rows_buffer, meta, en_extras, log_fn=None):
    """Export 3mOhm Cell Short Circuit Test report as plain-text (.txt) for PCs without Excel."""
    idns = meta.get("instrument_idns") or {}
    summary_pairs = [
        ("Sample ID", meta.get("sample_id", "")),
        ("Mode", meta.get("mode", "")),
        ("Operator", meta.get("operator", "") or "N/A"),
        ("Battery/Cell Model", meta.get("cell_model", "") or "N/A"),
        ("Remarks", meta.get("remarks", "") or "N/A"),
        ("Start Time", meta.get("start_str", "")),
        ("End Time", meta.get("end_str", "")),
        ("Target Temp (C)", meta.get("target_temp_c", "")),
        ("Chamber Ramp Mode", meta.get("chamber_ramp_mode", "Default rule")),
        ("Soak Time (min)", meta.get("soak_min", "")),
        ("MOSFET Gate Voltage (V)", meta.get("mosfet_v", "")),
        ("Shunt Ratio (A/mV)", meta.get("shunt_ratio", "")),
        ("PSU IDN", idns.get("psu", "N/A")),
        ("Datalogger", idns.get("datalogger", "N/A")),
        ("Chamber IDN", idns.get("chamber", "N/A")),
        ("Oscilloscope IDN", idns.get("oscilloscope", "N/A")),
        ("Final Verdict", meta.get("verdict", "")),
        ("Max Cell Temp (C)", meta.get("max_temp_c", "")),
        ("Peak Current (A)", meta.get("peak_curr_a", "")),
        ("Final Voltage (V)", meta.get("final_volt_v", "")),
        ("Scope Triggered", meta.get("scope_triggered", "N/A")),
        ("Scope Peak Current (A)", meta.get("scope_ipeak", "N/A")),
        ("Scope Min Voltage (V)", meta.get("scope_vmin", "N/A")),
        ("Extra Channels", len(en_extras or [])),
    ]
    if meta.get("audit_notes"):
        summary_pairs.append(("Audit Notes", " | ".join(str(x) for x in meta["audit_notes"])))
    return _write_txt_report_file(
        txt_path,
        "3mOhm CELL SHORT CIRCUIT TEST REPORT (IEC 60079-11)",
        summary_pairs,
        headers,
        rows_buffer,
        recovery_path,
        log_fn=log_fn,
    )


def export_resistance_txt_report(txt_path, recovery_path, headers, rows_buffer, meta, log_fn=None):
    """Export 3mOhm Loop Resistance Verification report as plain-text (.txt) for PCs without Excel."""
    summary_pairs = [
        ("Sample ID", meta.get("sample_id", "")),
        ("Mode", meta.get("mode", "")),
        ("Timestamp", meta.get("timestamp", "")),
        ("Injected Current (A)", meta.get("inj_current_a", "")),
        ("Voltage Limit (V)", meta.get("inj_vlim_v", "")),
        ("Average Loop Resistance (mOhm)", meta.get("avg_mohm", "")),
        ("Max Loop Resistance (mOhm)", meta.get("max_mohm", "")),
        ("Pass Criterion", f"< {config.MAX_LOOP_RESISTANCE_MOHM} mOhm"),
        ("Final Verdict", meta.get("verdict", "")),
    ]
    return _write_txt_report_file(
        txt_path,
        "3mOhm LOOP RESISTANCE VERIFICATION REPORT",
        summary_pairs,
        headers,
        rows_buffer,
        recovery_path,
        log_fn=log_fn,
    )
