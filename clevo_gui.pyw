import copy
import ctypes
import os
import sys
import time
import tkinter as tk

import customtkinter as ctk
import pystray
from PIL import Image, ImageDraw

from clocks import ClockSampler
from clevo_thermald import (DEFAULT_CURVE, Controller, daemon_running, load_config,
                            save_config, setup_logging)

ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("blue")

BG, CARD, PLOT = "#16171b", "#23252b", "#101114"
ACCENT, MUTED, GRID, WARN = "#4cc2ff", "#9aa0aa", "#2e3038", "#ff6b6b"
T_MIN, T_MAX = 30, 100
FONT = "Segoe UI"
PROFILES = [("manual", "Manual"), ("auto", "Clevo Default"), ("half", "50% Speed"), ("max", "Maximum")]
SHOW_EVENT = "ClevoFanControlShow"
GUI_MUTEX = "ClevoFanControlWinPort"


def curve_pct(pts, t):
    pts = sorted(pts)
    if t <= pts[0][0]:
        return pts[0][1]
    if t >= pts[-1][0]:
        return pts[-1][1]
    for (t0, p0), (t1, p1) in zip(pts, pts[1:]):
        if t0 <= t <= t1:
            return round(p0 + (p1 - p0) * (t - t0) / (t1 - t0))
    return pts[-1][1]


class CurveEditor(tk.Canvas):
    W, H, L, R, T, B = 700, 230, 46, 684, 10, 196

    def __init__(self, parent, app, key):
        super().__init__(parent, width=self.W, height=self.H, bg=PLOT, highlightthickness=0)
        self.app, self.key = app, key
        self.drag, self.hover, self.temp = None, None, None
        self.bind("<Button-1>", self.on_down)
        self.bind("<B1-Motion>", self.on_move)
        self.bind("<ButtonRelease-1>", self.on_up)
        self.bind("<Double-Button-1>", self.on_add)
        self.bind("<Button-3>", self.on_remove)
        self.bind("<MouseWheel>", self.on_wheel)
        self.bind("<Motion>", self.on_hover)
        self.redraw()

    @property
    def pts(self):
        return self.app.cfg[self.key]

    def x(self, t):
        return self.L + (t - T_MIN) / (T_MAX - T_MIN) * (self.R - self.L)

    def y(self, p):
        return self.B - p / 100 * (self.B - self.T)

    def t_at(self, x):
        return round(min(T_MAX, max(T_MIN, T_MIN + (x - self.L) / (self.R - self.L) * (T_MAX - T_MIN))))

    def p_at(self, y):
        return round(min(100, max(0, (self.B - y) / (self.B - self.T) * 100)))

    def hit(self, e):
        best, bd = None, 15
        for i, (t, p) in enumerate(self.pts):
            d = ((self.x(t) - e.x) ** 2 + (self.y(p) - e.y) ** 2) ** 0.5
            if d <= bd:
                best, bd = i, d
        return best

    def redraw(self):
        self.delete("all")
        for t in range(T_MIN, T_MAX + 1, 10):
            self.create_line(self.x(t), self.T, self.x(t), self.B, fill=GRID)
            self.create_text(self.x(t), self.B + 14, text=f"{t}°", fill=MUTED, font=(FONT, 9))
        for p in (0, 25, 50, 75, 100):
            self.create_line(self.L, self.y(p), self.R, self.y(p), fill=GRID)
            self.create_text(self.L - 8, self.y(p), text=f"{p}%", fill=MUTED, font=(FONT, 9), anchor="e")
        pts = self.pts
        xs = [(self.x(t), self.y(p)) for t, p in pts]
        fill = [(self.L, self.B), (self.L, xs[0][1])] + xs + [(self.R, xs[-1][1]), (self.R, self.B)]
        self.create_polygon(*[c for pt in fill for c in pt], fill="#162a36", outline="")
        self.create_line(self.L, xs[0][1], *xs[0], fill="#2f6f93", width=2, dash=(4, 3))
        self.create_line(*xs[-1], self.R, xs[-1][1], fill="#2f6f93", width=2, dash=(4, 3))
        self.create_line(*[c for pt in xs for c in pt], fill=ACCENT, width=3, smooth=False)
        if self.temp is not None:
            tx = self.x(min(T_MAX, max(T_MIN, self.temp)))
            self.create_line(tx, self.T, tx, self.B, fill=WARN, dash=(5, 4))
            self.create_oval(tx - 4, self.y(curve_pct(pts, self.temp)) - 4,
                             tx + 4, self.y(curve_pct(pts, self.temp)) + 4, fill=WARN, outline="")
        for i, (t, p) in enumerate(pts):
            r = 8 if i in (self.drag, self.hover) else 6
            self.create_oval(self.x(t) - r, self.y(p) - r, self.x(t) + r, self.y(p) + r,
                             fill="white", outline=ACCENT, width=2)
        if self.drag is not None or self.hover is not None:
            i = self.drag if self.drag is not None else self.hover
            t, p = pts[i]
            lx = min(self.x(t) + 14, self.R - 70)
            self.create_text(lx, max(self.y(p) - 18, self.T + 8), text=f"{t}°C → {p}%",
                             fill="white", font=(FONT, 10, "bold"), anchor="w")

    def _bounds(self, i):
        pts = self.pts
        n = len(pts)
        t_lo = pts[i - 1][0] + 1 if i > 0 else T_MIN
        t_hi = pts[i + 1][0] - 1 if i < n - 1 else T_MAX
        p_lo = pts[i - 1][1] if i > 0 else 0
        p_hi = pts[i + 1][1] if i < n - 1 else 100
        return t_lo, t_hi, p_lo, p_hi

    def on_down(self, e):
        self.drag = self.hit(e)
        if self.drag is not None:
            self.on_move(e)

    def on_move(self, e):
        if self.drag is None:
            return
        t_lo, t_hi, p_lo, p_hi = self._bounds(self.drag)
        self.pts[self.drag] = [min(t_hi, max(t_lo, self.t_at(e.x))), min(p_hi, max(p_lo, self.p_at(e.y)))]
        self.redraw()

    def on_up(self, _):
        if self.drag is not None:
            self.drag = None
            self.app.save_soon()
            self.redraw()

    def on_hover(self, e):
        h = self.hit(e)
        if h != self.hover:
            self.hover = h
            self.config(cursor="hand2" if h is not None else "")
            if self.drag is None:
                self.redraw()

    def on_add(self, e):
        if self.hit(e) is not None:
            return
        t = self.t_at(e.x)
        if any(pt[0] == t for pt in self.pts):
            return
        self.pts.append([t, curve_pct(self.pts, t)])
        self.pts.sort()
        self.app.save_soon()
        self.redraw()

    def on_remove(self, e):
        i = self.hit(e)
        if i is not None and len(self.pts) > 2:
            del self.pts[i]
            self.hover = None
            self.app.save_soon()
            self.redraw()

    def on_wheel(self, e):
        i = self.hit(e)
        if i is None:
            return
        _, _, p_lo, p_hi = self._bounds(i)
        step = 1 if e.delta > 0 else -1
        self.pts[i][1] = min(p_hi, max(p_lo, self.pts[i][1] + step))
        self.app.save_soon()
        self.redraw()

    def reset(self):
        self.app.cfg[self.key] = copy.deepcopy(DEFAULT_CURVE)
        self.app.save_soon()
        self.redraw()


class TempCard(ctk.CTkFrame):
    def __init__(self, parent, title):
        super().__init__(parent, fg_color=CARD, corner_radius=16)
        self.grid_columnconfigure((0, 1), weight=1)
        ctk.CTkLabel(self, text=title, font=(FONT, 14, "bold")).grid(row=0, column=0, columnspan=2, sticky="w", padx=16, pady=(12, 0))
        self.temp = ctk.CTkLabel(self, text="--°", font=(FONT, 38, "bold"))
        self.temp.grid(row=1, column=0, columnspan=2)
        self.max = ctk.CTkLabel(self, text="Max --°", font=(FONT, 11), text_color=MUTED)
        self.max.grid(row=2, column=0, columnspan=2, pady=(0, 4))
        self.clock = ctk.CTkLabel(self, text="", font=(FONT, 11), text_color=MUTED)
        self.clock.grid(row=5, column=0, columnspan=2, pady=(0, 10))
        ctk.CTkLabel(self, text="Fan Duty", font=(FONT, 12), text_color=MUTED).grid(row=3, column=0, sticky="w", padx=16)
        self.duty = ctk.CTkLabel(self, text="--%", font=(FONT, 14, "bold"))
        self.duty.grid(row=3, column=1, sticky="e", padx=16)
        self.rpm = ctk.CTkLabel(self, text="-- RPM", font=(FONT, 12), text_color=ACCENT)
        self.rpm.grid(row=4, column=0, columnspan=2, sticky="e", padx=16, pady=(0, 4))

    def set_clock(self, cur, lo, hi):
        if cur is None:
            self.clock.configure(text="")
            return
        g = lambda v: f"{v / 1000:.2f}"
        self.clock.configure(text=f"{g(cur)} GHz  ·  min {g(lo)}  ·  max {g(hi)}")

    def set(self, temp, mx, duty, rpm, hot):
        self.temp.configure(text=f"{temp}°", text_color=WARN if hot else "white")
        self.max.configure(text=f"Max {mx}°")
        self.duty.configure(text=f"{duty}%")
        self.rpm.configure(text=f"{rpm:,} RPM")


FONT_PATHS = [r"C:\Windows\Fonts\arialbd.ttf", r"C:\Windows\Fonts\segoeuib.ttf"]
CPU_COL, GPU_COL, DUTY_COL = (90, 225, 110, 255), (255, 85, 75, 255), (76, 194, 255, 255)
OUTLINE = (24, 24, 28, 255)


def _font(size):
    from PIL import ImageFont
    for p in FONT_PATHS:
        try:
            return ImageFont.truetype(p, size)
        except OSError:
            continue
    return ImageFont.load_default()


def stat_icon(temp, duty, color):
    temp, duty = str(temp), str(duty)
    img = Image.new("RGBA", (32, 32), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.text((15, 13), temp, font=_font(26 if len(temp) <= 2 else 19), fill=color, anchor="mm")
    d.text((32, 32), f"{duty}%", font=_font(11), fill=DUTY_COL, anchor="rb",
           stroke_width=2, stroke_fill=OUTLINE)
    return img


class App(ctk.CTk):
    def __init__(self, minimized):
        super().__init__()
        self.cfg = load_config()
        self.ctl = Controller(self.cfg)
        self.save_job = None
        self.title("Clevo Fan Control")
        self.resizable(False, False)
        self.configure(fg_color=BG)
        self.protocol("WM_DELETE_WINDOW", self.hide)
        ico = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "icon.ico")
        if os.path.exists(ico):
            self.after(400, lambda: self.iconbitmap(ico))
        self.attributes("-topmost", self.cfg["always_on_top"])

        top = ctk.CTkFrame(self, fg_color="transparent")
        top.pack(fill="x", padx=16, pady=(12, 6))
        top.grid_columnconfigure((0, 1), weight=1, uniform="c")
        top.grid_columnconfigure(2, weight=2, uniform="c")
        self.cpu_card, self.gpu_card = TempCard(top, "CPU"), TempCard(top, "GPU")
        self.cpu_card.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
        self.gpu_card.grid(row=0, column=1, sticky="nsew", padx=(0, 10))
        duties = ctk.CTkFrame(top, fg_color=CARD, corner_radius=16)
        duties.grid(row=0, column=2, sticky="nsew")
        duties.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(duties, text="Fan Duties", font=(FONT, 14, "bold")).grid(row=0, column=0, columnspan=3, sticky="w", padx=16, pady=(12, 8))
        self.bars, self.bar_txt = {}, {}
        for r, name in ((1, "CPU"), (2, "GPU")):
            ctk.CTkLabel(duties, text=name, font=(FONT, 12), text_color=MUTED).grid(row=r, column=0, padx=(16, 8), pady=10, sticky="w")
            bar = ctk.CTkProgressBar(duties, height=12, progress_color=ACCENT, fg_color="#33363f")
            bar.set(0)
            bar.grid(row=r, column=1, sticky="ew", pady=10)
            txt = ctk.CTkLabel(duties, text="--% · -- RPM", font=(FONT, 12), width=120, anchor="e")
            txt.grid(row=r, column=2, padx=(8, 16))
            self.bars[name], self.bar_txt[name] = bar, txt
        self.status = ctk.CTkLabel(duties, text="", font=(FONT, 11), text_color=MUTED, wraplength=300, justify="left")
        self.status.grid(row=3, column=0, columnspan=3, sticky="w", padx=16, pady=(8, 12))

        prof = ctk.CTkFrame(self, fg_color=CARD, corner_radius=16)
        prof.pack(fill="x", padx=16, pady=5)
        ctk.CTkLabel(prof, text="Profile", font=(FONT, 14, "bold")).pack(side="left", padx=(16, 14), pady=14)
        self.seg = ctk.CTkSegmentedButton(prof, values=[l for _, l in PROFILES], command=self.on_profile,
                                          font=(FONT, 13), height=34)
        self.seg.pack(side="left", fill="x", expand=True, padx=(0, 16), pady=14)
        self.seg.set(dict(PROFILES)[self.cfg["mode"]])

        curves = ctk.CTkFrame(self, fg_color=CARD, corner_radius=16)
        curves.pack(fill="x", padx=16, pady=5)
        ctk.CTkLabel(curves, text="Fan Curves", font=(FONT, 14, "bold")).pack(anchor="w", padx=16, pady=(12, 0))
        tv = ctk.CTkTabview(curves, fg_color=CARD, height=250, width=730)
        tv.pack(padx=8, pady=(0, 8))
        self.editors = {}
        for name, key in (("CPU", "cpu_curve"), ("GPU", "gpu_curve")):
            tab = tv.add(name)
            ed = CurveEditor(tab, self, key)
            ed.pack(pady=(4, 2))
            foot = ctk.CTkFrame(tab, fg_color="transparent")
            foot.pack(fill="x", padx=10)
            ctk.CTkLabel(foot, text="Drag points · double-click to add · right-click to remove · wheel = ±1%",
                         font=(FONT, 11), text_color=MUTED).pack(side="left")
            ctk.CTkButton(foot, text="Reset curve", width=100, height=26, fg_color="#33363f",
                          hover_color="#454955", command=ed.reset).pack(side="right")
            self.editors[name] = ed

        safe = ctk.CTkFrame(self, fg_color=CARD, corner_radius=16)
        safe.pack(fill="x", padx=16, pady=5)
        safe.grid_columnconfigure((0, 1), weight=1, uniform="s")
        self.safe_lbl = {}
        for c, (name, key) in enumerate((("CPU", "cpu_emerg_temp"), ("GPU", "gpu_emerg_temp"))):
            f = ctk.CTkFrame(safe, fg_color="transparent")
            f.grid(row=0, column=c, sticky="ew", padx=16, pady=12)
            lbl = ctk.CTkLabel(f, text="", font=(FONT, 12))
            lbl.pack(anchor="w")
            sl = ctk.CTkSlider(f, from_=60, to=100, number_of_steps=40,
                               command=lambda v, k=key, l=lbl, n=name: self.on_safety(k, l, n, v))
            sl.set(self.cfg[key])
            sl.pack(fill="x", pady=(4, 0))
            self.on_safety(key, lbl, name, self.cfg[key], save=False)

        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.pack(fill="x", padx=16, pady=(6, 12))
        self.top_sw = ctk.CTkSwitch(bar, text="Always on top", command=self.toggle_top)
        self.top_sw.pack(side="left", padx=(4, 18))
        if self.cfg["always_on_top"]:
            self.top_sw.select()
        self.ac_sw = ctk.CTkSwitch(bar, text="Min 30% on AC", command=self.toggle_ac)
        self.ac_sw.pack(side="left")
        if self.cfg["min30_on_ac"]:
            self.ac_sw.select()
        ctk.CTkButton(bar, text="Hide to tray", width=120, command=self.hide).pack(side="right")
        ctk.CTkButton(bar, text="CPU / Ryzen", width=110, fg_color="#33363f", hover_color="#454955",
                      command=self.open_cpu).pack(side="right", padx=(0, 8))
        ctk.CTkButton(bar, text="Keyboard", width=100, fg_color="#33363f", hover_color="#454955",
                      command=self.open_kb).pack(side="right", padx=(0, 8))
        ctk.CTkButton(bar, text="History", width=90, fg_color="#33363f", hover_color="#454955",
                      command=self.open_hist).pack(side="right", padx=(0, 8))
        self.cpu_win = None
        self.kb_win = None
        self.hist_win = None

        self.clocks = ClockSampler()
        self.tray_last = {}
        self.trays = {}
        for key, img in (("gpu", stat_icon("--", "--", GPU_COL)), ("cpu", stat_icon("--", "--", CPU_COL))):
            icon = pystray.Icon(f"clevo-{key}", img, "Clevo Fan Control", self.tray_menu())
            icon.run_detached()
            self.trays[key] = icon
            time.sleep(0.4)      # Windows places the newer icon to the left: GPU first -> "CPU GPU"

        self.show_evt = ctypes.windll.kernel32.CreateEventW(None, False, False, SHOW_EVENT)
        if minimized:
            self.attributes("-alpha", 0.0)
            self.after(700, self._start_hidden)
        self.tick()
        self.poll_show()

    def open_hist(self):
        if self.hist_win is not None and self.hist_win.winfo_exists():
            self.hist_win.deiconify()
            self.hist_win.lift()
            return
        from clevo_history import HistoryWindow
        self.hist_win = HistoryWindow(self)
        self.hist_win.after(300, self.hist_win.lift)

    def open_kb(self):
        if self.kb_win is not None and self.kb_win.winfo_exists():
            self.kb_win.deiconify()
            self.kb_win.lift()
            return
        from clevo_kb_panel import KbPanel
        self.kb_win = KbPanel(self)
        self.kb_win.after(300, self.kb_win.lift)

    def open_cpu(self):
        if self.cpu_win is not None and self.cpu_win.winfo_exists():
            self.cpu_win.deiconify()
            self.cpu_win.lift()
            return
        from clevo_cpu_panel import CpuPanel
        self.cpu_win = CpuPanel(self)
        self.cpu_win.after(300, self.cpu_win.lift)

    def _start_hidden(self):
        self.withdraw()
        self.attributes("-alpha", 1.0)

    def tray_menu(self):
        def checked(m):
            def f(item):
                return self.cfg["mode"] == m
            return f

        def act(m):
            def f(icon, item):
                self.after(0, lambda: self.apply_mode(m))
            return f

        def show(icon, item):
            self.after(0, self.show)

        def quit_(icon, item):
            self.after(0, self.real_quit)

        sub = pystray.Menu(*[pystray.MenuItem(label, act(m), checked=checked(m), radio=True)
                             for m, label in PROFILES])
        return pystray.Menu(pystray.MenuItem("Open Clevo Fan Control", show, default=True),
                            pystray.MenuItem("Profile", sub),
                            pystray.MenuItem("Quit GUI (fan daemon keeps running)", quit_))

    def poll_show(self):
        if ctypes.windll.kernel32.WaitForSingleObject(self.show_evt, 0) == 0:
            self.show()
        self.after(500, self.poll_show)

    def show(self):
        self.geometry("+240+0")
        self.deiconify()
        self.lift()
        self.focus_force()

    def hide(self):
        self.withdraw()

    def real_quit(self):
        if not daemon_running():
            self.ctl.shutdown()
        for icon in self.trays.values():
            icon.stop()
        self.destroy()

    def save(self):
        save_config(self.cfg)

    def save_soon(self):
        if self.save_job:
            self.after_cancel(self.save_job)
        self.save_job = self.after(400, self.save)

    def apply_mode(self, mode):
        self.cfg["mode"] = mode
        self.seg.set(dict(PROFILES)[mode])
        self.save()
        for icon in self.trays.values():
            icon.update_menu()

    def on_profile(self, label):
        self.apply_mode({l: m for m, l in PROFILES}[label])

    def on_safety(self, key, lbl, name, v, save=True):
        v = int(round(float(v)))
        self.cfg[key] = v
        lbl.configure(text=f"{name} safety temp: {v}°C  (100% fan above this)")
        if save:
            self.save_soon()

    def toggle_top(self):
        self.cfg["always_on_top"] = bool(self.top_sw.get())
        self.attributes("-topmost", self.cfg["always_on_top"])
        self.save()

    def toggle_ac(self):
        self.cfg["min30_on_ac"] = bool(self.ac_sw.get())
        self.save()

    def update_tray(self, key, temp, duty, color, title):
        if self.tray_last.get(key) != (temp, duty, title):
            self.tray_last[key] = (temp, duty, title)
            icon = self.trays[key]
            icon.icon = stat_icon(temp, duty, color)
            icon.title = title

    def tick(self):
        try:
            observe = daemon_running()
            s = self.ctl.tick(observe=observe)
            import health
            warns = health.read() if observe else []
            base = ("Fan daemon running — GUI edits settings live." if observe
                    else "Daemon not running — GUI is controlling the fans.")
            self.status.configure(text=("⚠ " + " · ".join(warns)) if warns else base,
                                  text_color=WARN if warns else MUTED)
            for card, key in ((self.cpu_card, "cpu"), (self.gpu_card, "gpu")):
                lo, hi = self.clocks.stats[key]
                card.set_clock(getattr(self.clocks, key), lo, hi)
            if s.get("ok"):
                pct = lambda d: round(d * 100 / 255)
                c, g = pct(s["cpu_duty"]), pct(s["gpu_duty"])
                self.cpu_card.set(s["cpu_temp"], s["max_cpu"], c, s["cpu_rpm"],
                                  s["cpu_temp"] >= self.cfg["cpu_emerg_temp"])
                self.gpu_card.set(s["gpu_temp"], s["max_gpu"], g, s["gpu_rpm"],
                                  s["gpu_temp"] >= self.cfg["gpu_emerg_temp"])
                for name, d, rpm in (("CPU", c, s["cpu_rpm"]), ("GPU", g, s["gpu_rpm"])):
                    self.bars[name].set(d / 100)
                    self.bar_txt[name].configure(text=f"{d}% · {rpm:,} RPM")
                prof = dict(PROFILES)[s["mode"]]
                self.update_tray("cpu", s["cpu_temp"], c, CPU_COL,
                                 f"CPU {s['cpu_temp']}°C · fan {c}% · {s['cpu_rpm']:,} RPM ({prof})")
                self.update_tray("gpu", s["gpu_temp"], g, GPU_COL,
                                 f"GPU {s['gpu_temp']}°C · fan {g}% · {s['gpu_rpm']:,} RPM ({prof})")
                for name, t in (("CPU", s["cpu_temp"]), ("GPU", s["gpu_temp"])):
                    ed = self.editors[name]
                    ed.temp = t
                    if ed.drag is None and self.state() == "normal":
                        ed.redraw()
        except Exception:
            self.ctl.log.exception("tick failed")
        self.after(1000, self.tick)


def single_instance():
    ctypes.windll.kernel32.CreateMutexW(None, False, GUI_MUTEX)
    if ctypes.windll.kernel32.GetLastError() == 183:
        h = ctypes.windll.kernel32.OpenEventW(0x2, False, SHOW_EVENT)
        if h:
            ctypes.windll.kernel32.SetEvent(h)
        return False
    return True


def main():
    if not single_instance():
        return
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("mark0.ClevoFanControl")
    setup_logging()
    import faulthandler
    faulthandler.enable(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "gui-crash.log"), "a"))
    App("--minimized" in sys.argv).mainloop()


if __name__ == "__main__":
    main()
