# =====================================================================
# FILE: ui/plotting.py
# Matplotlib Live Telemetry Plots (Temperature, Voltage & Current)
# =====================================================================
import time
import tkinter as tk
from matplotlib.figure import Figure
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from src import config


def downsample(arr, step):
    if step <= 1 or len(arr) <= 2:
        return arr
    sliced = arr[::step]
    if (len(arr) - 1) % step != 0:
        sliced = sliced + [arr[-1]]
    return sliced


def update_vi_legend(app):
    """Combine primary Voltage, extra Voltage, and twin-axis Current handles into one legend."""
    h_v, l_v = app.ax_v.get_legend_handles_labels()
    h_i, l_i = app.ax_i.get_legend_handles_labels()
    app.ax_v.legend(h_v + h_i, l_v + l_i, loc="upper left", fontsize=8)


def init_plots(app, parent):
    """Initialize Temperature and Voltage/Current Matplotlib subplots on the right panel."""
    app.fig = Figure(figsize=(8.0, 4.6), dpi=100)
    app.fig.subplots_adjust(hspace=0.48, right=0.89, left=0.09, top=0.92, bottom=0.11)

    app.ax_t = app.fig.add_subplot(211)
    app.ax_t.set_title("Cell/Battery & Environment Temperature Profile (°C)", fontsize=10, fontweight="bold")
    app.ax_t.set_xlabel("Elapsed Time (s)")
    app.ax_t.set_ylabel("Temperature (°C)")
    app.ax_t.grid(True, linestyle="--", alpha=0.5)
    (app.ln_tc,) = app.ax_t.plot([], [], color="#d9480f", lw=1.8, label="Cell Temp (°C)")
    (app.ln_ta,) = app.ax_t.plot([], [], color="#1971c2", ls="--", lw=1.3, label="Chamber Temp (°C)")
    app.ax_t.axhline(config.MAX_SAFE_TEMP_C, color="red", ls=":", lw=1.2, label="Fail Limit (130°C)")
    app.ax_t.set_xlim(0, 10)
    app.ax_t.legend(loc="upper right", fontsize=8)

    app.ax_v = app.fig.add_subplot(212)
    app.ax_i = app.ax_v.twinx()
    app.ax_v.set_title("Cell Voltage (V) & Short Circuit Current (A)", fontsize=10, fontweight="bold")
    app.ax_v.set_xlabel("Elapsed Time (s)")
    app.ax_v.set_ylabel("Voltage (V)", color="#2b8a3e")
    app.ax_v.ticklabel_format(useOffset=False, style="plain", axis="y")
    app.ax_v.set_xlim(0, 10)
    app.ax_v.set_ylim(0.0, 4.5)
    app.ax_i.set_ylabel("Current (A)", color="#e67700")
    app.ax_i.ticklabel_format(useOffset=False, style="plain", axis="y")
    app.ax_i.set_ylim(0.0, 10.0)
    app.ax_v.grid(True, linestyle="--", alpha=0.5)
    (app.ln_v,) = app.ax_v.plot([], [], color="#2b8a3e", lw=1.8, label="Voltage (V)")
    (app.ln_i,) = app.ax_i.plot([], [], color="#e67700", lw=1.8, label="Current (A)")
    update_vi_legend(app)

    app.canvas = FigureCanvasTkAgg(app.fig, master=parent)
    app.canvas.get_tk_widget().pack(fill=tk.BOTH, expand=True)


def redraw_plots_if_due(app, force_redraw=False):
    """Throttle Matplotlib redraws to <= 1 per 1.5s and downsample series when > 2000 points."""
    now_mono = time.monotonic()
    if app._plot_dirty and len(app.hist_t) > 1 and (force_redraw or (now_mono - app._last_plot_time) >= 1.5):
        n_pts = len(app.hist_t)
        step = max(1, n_pts // 1500) if n_pts > 2000 else 1
        t_view = downsample(app.hist_t, step)
        app.ln_tc.set_data(t_view, downsample(app.hist_tcell, step))
        app.ln_ta.set_data(t_view, downsample(app.hist_tamb, step))
        for lbl, (_ax_tag, ln) in app.extra_lines.items():
            s = app.extra_hist.get(lbl)
            if s and len(s["t"]) > 0:
                e_step = max(1, len(s["t"]) // 1500) if len(s["t"]) > 2000 else 1
                ln.set_data(downsample(s["t"], e_step), downsample(s["v"], e_step))
        x_max = max(10.0, max(t_view) * 1.05)
        app.ax_t.relim()
        app.ax_t.autoscale_view(scalex=False, scaley=True)
        app.ax_t.set_xlim(0.0, x_max)

        v_view = downsample(app.hist_v, step)
        i_view = downsample(app.hist_i, step)
        app.ln_v.set_data(t_view, v_view)
        app.ln_i.set_data(t_view, i_view)
        app.ax_v.set_xlim(0.0, x_max)
        max_v = max(v_view) if v_view else 0.0
        for lbl, (ax_tag, _ln) in app.extra_lines.items():
            if ax_tag == "volt":
                s = app.extra_hist.get(lbl)
                if s and s["v"]:
                    max_v = max(max_v, max(s["v"]))
        app.ax_v.set_ylim(0.0, max(4.5, max_v * 1.1))
        max_i = max(i_view) if i_view else 0.0
        app.ax_i.set_ylim(0.0, max(10.0, max_i * 1.15))
        app.canvas.draw_idle()
        app._last_plot_time = now_mono
        app._plot_dirty = False
