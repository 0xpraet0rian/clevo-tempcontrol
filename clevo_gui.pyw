import copy
import ctypes
import os
import sys
import time
import tkinter as tk

import customtkinter as ctk
import pystray
from PIL import Image, ImageDraw

from clevo_thermald import (DEFAULT_CURVE, Controller, daemon_running, load_config,
                            save_config, setup_logging)
from clocks import ClockSampler
from page_cpu import CpuPage
from page_dashboard import PROFILES, DashboardPage
from page_history import HistoryPage
from page_keyboard import KeyboardPage
from ui_theme import (ACCENT, BG, BORDER, CARD, CPU, CRITICAL, FONT, FONT_SEMI, GLYPH, GOOD, GPU, GRID, HOVER, MUTED,
                      RAISED, SIDE, TEXT, WARNING, h1, icon_font, label, segmented, switch)

ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("blue")

T_MIN, T_MAX = 30, 100
SHOW_EVENT = "ClevoFanControlShow"
GUI_MUTEX = "ClevoFanControlWinPort"
HERE = os.path.dirname(os.path.abspath(__file__))


def blend(a, b, k):
    """Mix colour a into b by k (0..1); both '#rrggbb'."""
    pa = [int(a[i:i + 2], 16) for i in (1, 3, 5)]
    pb = [int(b[i:i + 2], 16) for i in (1, 3, 5)]
    return "#%02x%02x%02x" % tuple(round(y + (x - y) * k) for x, y in zip(pa, pb))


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
    W, H, L, R, T, B = 800, 316, 50, 784, 12, 282

    def __init__(self, parent, app, key, color):
        super().__init__(parent, width=self.W, height=self.H, bg=CARD, highlightthickness=0)
        self.app, self.key, self.col = app, key, color
        self.dim = blend(color, CARD, 0.18)
        self.soft = blend(color, CARD, 0.55)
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
            self.create_text(self.x(t), self.B + 14, text=f"{t}°", fill=MUTED, font=(FONT, 10))
        for p in (0, 25, 50, 75, 100):
            self.create_line(self.L, self.y(p), self.R, self.y(p), fill=GRID)
            self.create_text(self.L - 8, self.y(p), text=f"{p}%", fill=MUTED, font=(FONT, 10), anchor="e")
        pts = self.pts
        xs = [(self.x(t), self.y(p)) for t, p in pts]
        fill = [(self.L, self.B), (self.L, xs[0][1])] + xs + [(self.R, xs[-1][1]), (self.R, self.B)]
        self.create_polygon(*[c for pt in fill for c in pt], fill=self.dim, outline="")
        self.create_line(self.L, xs[0][1], *xs[0], fill=self.soft, width=2, dash=(4, 3))
        self.create_line(*xs[-1], self.R, xs[-1][1], fill=self.soft, width=2, dash=(4, 3))
        self.create_line(*[c for pt in xs for c in pt], fill=self.col, width=3, smooth=False)
        if self.temp is not None:
            tx = self.x(min(T_MAX, max(T_MIN, self.temp)))
            self.create_line(tx, self.T, tx, self.B, fill=CRITICAL, dash=(5, 4))
            self.create_oval(tx - 4, self.y(curve_pct(pts, self.temp)) - 4,
                             tx + 4, self.y(curve_pct(pts, self.temp)) + 4, fill=CRITICAL, outline="")
        for i, (t, p) in enumerate(pts):
            r = 8 if i in (self.drag, self.hover) else 6
            self.create_oval(self.x(t) - r, self.y(p) - r, self.x(t) + r, self.y(p) + r,
                             fill="white", outline=self.col, width=2)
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




NAV = [("dashboard", "Dashboard", "home"), ("fans", "Fans", "tune"), ("cpu", "CPU", "cpu"),
       ("keyboard", "Keyboard", "keyboard"), ("history", "History", "chart")]


class FansPage(ctk.CTkFrame):
    def __init__(self, parent, app):
        super().__init__(parent, fg_color="transparent")
        head = ctk.CTkFrame(self, fg_color="transparent")
        head.pack(fill="x", pady=(0, 12))
        h1(head, "Fans").pack(side="left")
        self.which = segmented(head, ["CPU", "GPU"], self.pick)
        self.which.pack(side="right")
        self.which.set("CPU")

        box = ctk.CTkFrame(self, fg_color=CARD, corner_radius=14, border_width=1, border_color=BORDER)
        box.pack(fill="x")
        top = ctk.CTkFrame(box, fg_color="transparent")
        top.pack(fill="x", padx=20, pady=(16, 0))
        label(top, "Fan curve", 14, TEXT, bold=True).pack(side="left")
        from ui_theme import button
        button(top, "Reset curve", lambda: self.cur().reset(), width=110).pack(side="right")
        self.holder = ctk.CTkFrame(box, fg_color="transparent")
        self.holder.pack(padx=14, pady=(8, 4))
        self.editors = {"CPU": CurveEditor(self.holder, app, "cpu_curve", CPU), "GPU": CurveEditor(self.holder, app, "gpu_curve", GPU)}
        self.cur_name = "CPU"
        self.editors["CPU"].pack()
        label(box, "Drag points · double-click adds one · right-click removes · mouse wheel ±1%", 11, MUTED
              ).pack(anchor="w", padx=20, pady=(0, 14))

        safe = ctk.CTkFrame(self, fg_color=CARD, corner_radius=14, border_width=1, border_color=BORDER)
        safe.pack(fill="x", pady=(14, 0))
        safe.grid_columnconfigure((0, 1), weight=1, uniform="s")
        self.safe_lbl = {}
        for c, (name, key, col) in enumerate((("CPU", "cpu_emerg_temp", CPU), ("GPU", "gpu_emerg_temp", GPU))):
            f = ctk.CTkFrame(safe, fg_color="transparent")
            f.grid(row=0, column=c, sticky="ew", padx=20, pady=16)
            lbl = label(f, "", 13, TEXT)
            lbl.pack(anchor="w")
            sl = ctk.CTkSlider(f, from_=60, to=100, number_of_steps=40, progress_color=col, button_color="#e6e6e6",
                               fg_color="#3a3a3f", command=lambda v, k=key, l=lbl, n=name: app.on_safety(k, l, n, v))
            sl.set(app.cfg[key])
            sl.pack(fill="x", pady=(8, 0))
            app.on_safety(key, lbl, name, app.cfg[key], save=False)

    def cur(self):
        return self.editors[self.cur_name]

    def pick(self, name):
        self.cur().pack_forget()
        self.cur_name = name
        self.cur().pack()

    def on_show(self):
        self.cur().redraw()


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
        ico = os.path.join(HERE, "assets", "icon.ico")
        if os.path.exists(ico):
            self.after(400, lambda: self.iconbitmap(ico))
        self.attributes("-topmost", self.cfg["always_on_top"])
        self.geometry("1120x740")

        self.clocks = ClockSampler()
        self.tray_last, self.trays = {}, {}

        # ---- sidebar
        side = ctk.CTkFrame(self, fg_color=SIDE, corner_radius=0, width=208, border_width=0)
        side.pack(side="left", fill="y")
        side.pack_propagate(False)
        logo = os.path.join(HERE, "assets", "icon.png")
        brand = ctk.CTkFrame(side, fg_color="transparent")
        brand.pack(fill="x", padx=18, pady=(22, 20))
        if os.path.exists(logo):
            img = ctk.CTkImage(Image.open(logo), size=(34, 34))
            ctk.CTkLabel(brand, text="", image=img).pack(side="left")
        txt = ctk.CTkFrame(brand, fg_color="transparent")
        txt.pack(side="left", padx=(10, 0))
        ctk.CTkLabel(txt, text="Clevo", font=(FONT_SEMI, 15), text_color=TEXT, anchor="w").pack(anchor="w")
        ctk.CTkLabel(txt, text="Fan Control", font=(FONT, 11), text_color=MUTED, anchor="w").pack(anchor="w")

        self.nav = {}
        for key, name, glyph in NAV:
            b = ctk.CTkButton(side, text=f"  {GLYPH[glyph]}   {name}", anchor="w", height=40, corner_radius=10,
                              font=ctk.CTkFont(family="Segoe UI", size=13), fg_color="transparent", hover_color=RAISED,
                              text_color=MUTED, command=lambda k=key: self.go(k))
            b.pack(fill="x", padx=12, pady=2)
            self.nav[key] = b

        foot = ctk.CTkFrame(side, fg_color="transparent")
        foot.pack(side="bottom", fill="x", padx=18, pady=(0, 18))
        self.top_sw = switch(foot, "Always on top", self.toggle_top)
        self.top_sw.pack(anchor="w", pady=4)
        if self.cfg["always_on_top"]:
            self.top_sw.select()
        self.ac_sw = switch(foot, "Min 30% fan on AC", self.toggle_ac)
        self.ac_sw.pack(anchor="w", pady=4)
        if self.cfg["min30_on_ac"]:
            self.ac_sw.select()
        stat = ctk.CTkFrame(foot, fg_color=RAISED, corner_radius=10)
        stat.pack(fill="x", pady=(10, 0))
        self.dot = ctk.CTkLabel(stat, text="●", font=(FONT, 11), text_color=GOOD)
        self.dot.pack(side="left", padx=(12, 6), pady=9)
        self.status = ctk.CTkLabel(stat, text="", font=(FONT, 11), text_color=TEXT, anchor="w", justify="left", wraplength=130)
        self.status.pack(side="left", pady=9, padx=(0, 8))
        hide = ctk.CTkButton(foot, text="Hide to tray", height=32, corner_radius=8, font=(FONT, 12), fg_color="transparent",
                             border_width=1, border_color=BORDER, hover_color=RAISED, text_color=MUTED, command=self.hide)
        hide.pack(fill="x", pady=(10, 0))

        # ---- pages
        self.stage = ctk.CTkFrame(self, fg_color=BG, corner_radius=0)
        self.stage.pack(side="left", fill="both", expand=True, padx=28, pady=(24, 22))
        self.pages = {}
        self.dash = DashboardPage(self.stage, self)
        self.pages = {"dashboard": self.dash, "fans": FansPage(self.stage, self), "cpu": CpuPage(self.stage, self),
                      "keyboard": KeyboardPage(self.stage, self), "history": HistoryPage(self.stage, self)}
        self.editors = self.pages["fans"].editors
        self.current = None
        self.go("dashboard")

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

    def go(self, key):
        if self.current:
            self.pages[self.current].pack_forget()
        self.current = key
        self.pages[key].pack(fill="both", expand=True)
        for k, b in self.nav.items():
            b.configure(fg_color=RAISED if k == key else "transparent", text_color=TEXT if k == key else MUTED)
        if hasattr(self.pages[key], "on_show"):
            self.pages[key].on_show()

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
        self.geometry("+140+20")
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
        self.dash.set_mode(mode)
        self.save()
        for icon in self.trays.values():
            icon.update_menu()

    def on_profile(self, label):
        self.apply_mode({l: m for m, l in PROFILES}[label])

    def on_safety(self, key, lbl, name, v, save=True):
        v = int(round(float(v)))
        self.cfg[key] = v
        lbl.configure(text=f"{name} safety temperature: {v} °C  (fans go to 100% above this)")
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
            self.dot.configure(text_color=WARNING if warns else (GOOD if observe else "#f18a59"))
            self.status.configure(text="Fan daemon running" if observe else "Daemon off: GUI controls the fans")
            cc, gc = (self.clocks.cpu, *self.clocks.stats["cpu"]), (self.clocks.gpu, *self.clocks.stats["gpu"])
            self.dash.update(s, cc, gc, warns, self.cfg)
            if s.get("ok"):
                pct = lambda d: round(d * 100 / 255)
                c, g = pct(s["cpu_duty"]), pct(s["gpu_duty"])
                prof = dict(PROFILES)[s["mode"]]
                self.update_tray("cpu", s["cpu_temp"], c, CPU_COL,
                                 f"CPU {s['cpu_temp']}°C · fan {c}% · {s['cpu_rpm']:,} RPM ({prof})")
                self.update_tray("gpu", s["gpu_temp"], g, GPU_COL,
                                 f"GPU {s['gpu_temp']}°C · fan {g}% · {s['gpu_rpm']:,} RPM ({prof})")
                for name, t in (("CPU", s["cpu_temp"]), ("GPU", s["gpu_temp"])):
                    ed = self.editors[name]
                    ed.temp = t
                    if ed.drag is None and self.current == "fans" and self.state() == "normal":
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
