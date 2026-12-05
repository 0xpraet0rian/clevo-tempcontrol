"""Dashboard: live CPU / GPU cards, profiles, last-15-minutes chart."""
import tkinter as tk
from collections import deque

import customtkinter as ctk

import zenstates_client as zs
from ui_theme import (BASE, BORDER, CARD, CPU, CRITICAL, FONT, FONT_LIGHT, FONT_SEMI, GLYPH, GOOD, GPU, GRID, MUTED, RAISED,
                      TEXT, WARNING, card, h1, icon_font, label, ring, segmented, status_for_temp)

PROFILES = [("manual", "Manual"), ("auto", "Clevo Default"), ("half", "50% Speed"), ("max", "Maximum")]
PROFILE_HINT = {"manual": "Your own fan curves (Fans page).",
                "auto": "Hands the fans back to the laptop's embedded controller.",
                "half": "Both fans fixed at 50%.",
                "max": "Both fans fixed at 100%."}


class DeviceCard(ctk.CTkFrame):
    def __init__(self, parent, name, color):
        super().__init__(parent, fg_color=CARD, corner_radius=14, border_width=1, border_color=BORDER)
        self.color, self.last = color, None
        head = ctk.CTkFrame(self, fg_color="transparent")
        head.pack(fill="x", padx=20, pady=(16, 0))
        ctk.CTkLabel(head, text="●", font=(FONT, 12), text_color=color).pack(side="left")
        label(head, name, 14, TEXT, bold=True).pack(side="left", padx=(6, 0))
        self.chip = ctk.CTkFrame(head, fg_color=RAISED, corner_radius=10)
        self.chip.pack(side="right")
        self.chip_icon = ctk.CTkLabel(self.chip, text="", font=icon_font(11), text_color=GOOD)
        self.chip_icon.pack(side="left", padx=(8, 3), pady=3)
        self.chip_txt = ctk.CTkLabel(self.chip, text="--", font=(FONT, 11), text_color=TEXT)
        self.chip_txt.pack(side="left", padx=(0, 9), pady=3)

        mid = ctk.CTkFrame(self, fg_color="transparent")
        mid.pack(fill="x", padx=20, pady=(6, 0))
        num = ctk.CTkFrame(mid, fg_color="transparent")
        num.pack(side="left", pady=(6, 0))
        self.temp = ctk.CTkLabel(num, text="--", font=(FONT_LIGHT, 68), text_color=TEXT)
        self.temp.pack(side="left")
        ctk.CTkLabel(num, text="°C", font=(FONT, 20), text_color=MUTED).pack(side="left", anchor="n", pady=(14, 0), padx=(2, 0))
        self.ring = ctk.CTkLabel(mid, text="", image=ring(0, color, 120, 10, "--", "fan"))
        self.ring.pack(side="right")

        sep = ctk.CTkFrame(self, fg_color=BORDER, height=1)
        sep.pack(fill="x", padx=20, pady=(10, 0))
        row = ctk.CTkFrame(self, fg_color="transparent")
        row.pack(fill="x", padx=20, pady=(10, 16))
        row.grid_columnconfigure((0, 1, 2), weight=1, uniform="s")
        self.vals = []
        for i, cap in enumerate(("Fan speed", "Clock", "Peak")):
            f = ctk.CTkFrame(row, fg_color="transparent")
            f.grid(row=0, column=i, sticky="w")
            label(f, cap, 11, MUTED).pack(anchor="w")
            v = label(f, "--", 14, TEXT, bold=True)
            v.pack(anchor="w")
            self.vals.append(v)

    def set(self, temp, duty, rpm, clock, peak, warn=75, crit=88):
        col, word, glyph = status_for_temp(temp, warn, crit)
        self.temp.configure(text=str(temp))
        self.chip_icon.configure(text=glyph, text_color=col)
        self.chip_txt.configure(text=word)
        key = (duty, col)
        if key != self.last:
            self.last = key
            self.ring.configure(image=ring(duty / 100, self.color, 120, 10, "%d%%" % duty, "fan"))
        self.vals[0].configure(text="%s RPM" % format(rpm, ","))
        self.vals[1].configure(text="%.2f GHz" % (clock / 1000) if clock else "--")
        self.vals[2].configure(text="%d °C" % peak)


class DashboardPage(ctk.CTkFrame):
    def __init__(self, parent, app):
        super().__init__(parent, fg_color="transparent")
        self.app = app
        self.hist = deque(maxlen=900)           # (cpu, gpu), one per tick
        try:                                    # start with the last minutes from the black box (5 s per row)
            import time as _t
            from page_history import load_rows
            for r in load_rows(_t.time() - 900)[-180:]:
                self.hist.extend([(r[1], r[2])] * 5)
        except Exception:  # noqa: BLE001
            pass

        head = ctk.CTkFrame(self, fg_color="transparent")
        head.pack(fill="x", pady=(0, 12))
        h1(head, "Dashboard").pack(side="left")

        self.banner = ctk.CTkFrame(self, fg_color="#2b2417", corner_radius=12, border_width=1, border_color="#5a4716")
        self.banner_txt = ctk.CTkLabel(self.banner, text="", font=(FONT, 12), text_color=WARNING, anchor="w",
                                       justify="left", wraplength=780)
        ctk.CTkLabel(self.banner, text=GLYPH["warning"], font=icon_font(14), text_color=WARNING).pack(side="left", padx=(14, 8), pady=10)
        self.banner_txt.pack(side="left", fill="x", expand=True, pady=10, padx=(0, 14))

        cards = ctk.CTkFrame(self, fg_color="transparent")
        cards.pack(fill="x")
        cards.grid_columnconfigure((0, 1), weight=1, uniform="c")
        self.cpu = DeviceCard(cards, "CPU", CPU)
        self.gpu = DeviceCard(cards, "GPU", GPU)
        self.cpu.grid(row=0, column=0, sticky="nsew", padx=(0, 7))
        self.gpu.grid(row=0, column=1, sticky="nsew", padx=(7, 0))

        prof = ctk.CTkFrame(self, fg_color="transparent")
        prof.pack(fill="x", pady=(14, 0))
        prof.grid_columnconfigure((0, 1), weight=1, uniform="p")
        fan = card(prof)
        fan.grid(row=0, column=0, sticky="nsew", padx=(0, 7))
        label(fan, "Fan profile", 13, TEXT, bold=True).pack(anchor="w", padx=18, pady=(14, 8))
        self.fan_seg = segmented(fan, [l for _, l in PROFILES], app.on_profile)
        self.fan_seg.pack(fill="x", padx=18)
        self.fan_seg.set(dict(PROFILES)[app.cfg["mode"]])
        self.fan_hint = label(fan, "", 11, MUTED)
        self.fan_hint.pack(anchor="w", padx=18, pady=(8, 14))
        cpu = card(prof)
        cpu.grid(row=0, column=1, sticky="nsew", padx=(7, 0))
        label(cpu, "CPU profile", 13, TEXT, bold=True).pack(anchor="w", padx=18, pady=(14, 8))
        self.cpu_seg = segmented(cpu, [l for _, l, _, _ in zs.CPU_PROFILES], self.on_cpu_profile)
        self.cpu_seg.pack(fill="x", padx=18)
        self.cpu_hint = label(cpu, "", 11, MUTED)
        self.cpu_hint.pack(anchor="w", padx=18, pady=(8, 14))

        ch = card(self)
        ch.pack(fill="both", expand=True, pady=(14, 0))
        top = ctk.CTkFrame(ch, fg_color="transparent")
        top.pack(fill="x", padx=18, pady=(12, 0))
        label(top, "Last 15 minutes", 13, TEXT, bold=True).pack(side="left")
        for col, name in ((GPU, "GPU"), (CPU, "CPU")):
            label(top, name, 11, MUTED).pack(side="right", padx=(4, 0))
            ctk.CTkLabel(top, text="●", font=(FONT, 11), text_color=col).pack(side="right", padx=(10, 0))
        self.cv = tk.Canvas(ch, bg=CARD, highlightthickness=0, height=110)
        self.cv.pack(fill="both", expand=True, padx=12, pady=(2, 10))
        self.cv.bind("<Configure>", lambda e: self.draw())

    # ---- CPU profile (delegates to the CPU page, which owns the service connection)
    def on_cpu_profile(self, name):
        page = self.app.pages["cpu"]
        page.on_profile(name)
        self.app.after(300, self.sync_cpu_profile)

    def sync_cpu_profile(self):
        page = self.app.pages["cpu"]
        key = zs.current_profile(page.zc.snapshot()) if page.zc else None
        if key:
            self.cpu_seg.set(next(l for k, l, _, _ in zs.CPU_PROFILES if k == key))
            self.cpu_hint.configure(text="Limits the all-core boost clock; persists across reboots.")
        else:
            self.cpu_seg.set("")
            self.cpu_hint.configure(text="Custom limits (CPU page)." if page.zc else "ZenStates service not available.")

    def on_show(self):
        self.sync_cpu_profile()
        self.fan_hint.configure(text=PROFILE_HINT[self.app.cfg["mode"]])

    def set_mode(self, mode):
        self.fan_seg.set(dict(PROFILES)[mode])
        self.fan_hint.configure(text=PROFILE_HINT[mode])

    def update(self, s, cpu_clock, gpu_clock, warns, cfg):
        if warns:
            self.banner_txt.configure(text="  ·  ".join(warns))
            if not self.banner.winfo_ismapped():
                self.banner.pack(fill="x", pady=(0, 12), before=self.cpu.master)
        elif self.banner.winfo_ismapped():
            self.banner.pack_forget()
        if not s.get("ok"):
            return
        pct = lambda d: round(d * 100 / 255)
        self.cpu.set(s["cpu_temp"], pct(s["cpu_duty"]), s["cpu_rpm"], cpu_clock[0], s["max_cpu"], 75, cfg["cpu_emerg_temp"] - 2)
        self.gpu.set(s["gpu_temp"], pct(s["gpu_duty"]), s["gpu_rpm"], gpu_clock[0], s["max_gpu"], 70, cfg["gpu_emerg_temp"] - 2)
        self.hist.append((s["cpu_temp"], s["gpu_temp"]))
        if self.winfo_ismapped():
            self.draw()

    def draw(self):
        cv = self.cv
        cv.delete("all")
        w, h = cv.winfo_width(), cv.winfo_height()
        if w < 80 or len(self.hist) < 2:
            return
        L, R, T, B = 34, 36, 8, h - 8
        vals = [v for p in self.hist for v in p]
        lo, hi = max(20, min(vals) - 5), min(110, max(vals) + 5)
        hi = max(hi, lo + 20)
        Y = lambda v: B - (v - lo) / (hi - lo) * (B - T)
        step = 10 if hi - lo > 30 else 5
        v = (int(lo) // step + 1) * step
        while v < hi:
            cv.create_line(L, Y(v), w - R, Y(v), fill=GRID)
            cv.create_text(L - 8, Y(v), text="%d°" % v, fill=MUTED, font=(FONT, 9), anchor="e")
            v += step
        n = len(self.hist)
        scale = (w - L - R) / 899                      # 15 min window, newest at the right edge
        for idx, col in ((1, GPU), (0, CPU)):
            pts = []
            for i, p in enumerate(self.hist):
                pts += [w - R - (n - 1 - i) * scale, Y(p[idx])]
            cv.create_line(*pts, fill=col, width=2)
            cv.create_oval(pts[-2] - 4, pts[-1] - 4, pts[-2] + 4, pts[-1] + 4, fill=col, outline=CARD, width=2)
            cv.create_text(pts[-2] + 9, pts[-1], text="%d°" % self.hist[-1][idx], fill=TEXT, font=(FONT_SEMI, 10), anchor="w")
