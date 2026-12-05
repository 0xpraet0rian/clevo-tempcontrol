"""History window: temperatures and CPU clock from the daemon's black-box log."""
import csv
import datetime as dt
import os
import tkinter as tk

import customtkinter as ctk

BG, CARD, PLOT = "#16171b", "#23252b", "#101114"
GRID, MUTED, CPU_C, GPU_C, CLK_C, GAP_C = "#2e3038", "#9aa0aa", "#5ae16e", "#ff554b", "#4cc2ff", "#ff9f40"
FONT = "Segoe UI"
HERE = os.path.dirname(os.path.abspath(__file__))
RANGES = [("1 h", 3600), ("6 h", 6 * 3600), ("24 h", 24 * 3600), ("All", 0)]
W, H = 800, 340
L, R, T, B = 46, 56, 14, 28


def load_rows(since):
    rows = []
    for name in ("blackbox.csv.1", "blackbox.csv"):
        path = os.path.join(HERE, name)
        if not os.path.exists(path):
            continue
        with open(path, newline="") as f:
            for r in csv.DictReader(f):
                try:
                    t = dt.datetime.strptime(r["time"], "%Y-%m-%d %H:%M:%S").timestamp()
                    if t >= since:
                        rows.append((t, int(r["cpu_c"]), int(r["gpu_c"]), int(r["cpu_mhz"]), int(r["cpu_rpm"])))
                except (KeyError, ValueError):
                    continue
    rows.sort()
    last = 0
    for i, r in enumerate(rows):            # 0 MHz = sampler not ready yet
        if r[3] <= 0:
            rows[i] = (r[0], r[1], r[2], last, r[4])
        else:
            last = r[3]
    return rows


class HistoryWindow(ctk.CTkToplevel):
    def __init__(self, master):
        super().__init__(master)
        self.title("History")
        self.configure(fg_color=BG)
        self.resizable(False, False)
        top = ctk.CTkFrame(self, fg_color="transparent")
        top.pack(fill="x", padx=14, pady=(12, 4))
        self.seg = ctk.CTkSegmentedButton(top, values=[n for n, _ in RANGES], command=lambda _v: self.draw(), height=28)
        self.seg.pack(side="left")
        self.seg.set("6 h")
        self.info = ctk.CTkLabel(top, text="", font=(FONT, 11), text_color=MUTED)
        self.info.pack(side="right")
        self.cv = tk.Canvas(self, width=W, height=H, bg=PLOT, highlightthickness=0)
        self.cv.pack(padx=14, pady=(4, 4))
        leg = ctk.CTkFrame(self, fg_color="transparent")
        leg.pack(fill="x", padx=16, pady=(0, 12))
        for color, text in ((CPU_C, "CPU °C"), (GPU_C, "GPU °C"), (CLK_C, "CPU clock (GHz)"), (GAP_C, "gap in data (daemon off, sleep or power loss)")):
            ctk.CTkLabel(leg, text="■ " + text, text_color=color, font=(FONT, 11)).pack(side="left", padx=(0, 16))
        self.alive = True
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.draw()
        self.after(5000, self.tick)

    def tick(self):
        if self.alive:
            self.draw()
            self.after(5000, self.tick)

    def close(self):
        self.alive = False
        self.destroy()

    def draw(self):
        import time
        secs = dict(RANGES)[self.seg.get()]
        rows = load_rows(time.time() - secs if secs else 0)
        cv = self.cv
        cv.delete("all")
        if len(rows) < 2:
            cv.create_text(W / 2, H / 2, text="Not enough data yet (the daemon records every 5 seconds)", fill=MUTED, font=(FONT, 12))
            self.info.configure(text="")
            return
        t0, t1 = rows[0][0], rows[-1][0]
        span = max(1, t1 - t0)
        x = lambda t: L + (t - t0) / span * (W - L - R)
        ylo, yhi = 30, 100
        y = lambda v: T + (1 - (min(max(v, ylo), yhi) - ylo) / (yhi - ylo)) * (H - T - B)
        yc = lambda g: T + (1 - min(max(g, 0), 4.5) / 4.5) * (H - T - B)
        for v in range(30, 101, 10):
            cv.create_line(L, y(v), W - R, y(v), fill=GRID)
            cv.create_text(L - 6, y(v), text=str(v), fill=MUTED, font=(FONT, 9), anchor="e")
        for g in (0, 1, 2, 3, 4):
            cv.create_text(W - R + 6, yc(g), text="%d" % g, fill=CLK_C, font=(FONT, 9), anchor="w")
        for i in range(6):
            t = t0 + span * i / 5
            cv.create_text(x(t), H - B + 12, text=dt.datetime.fromtimestamp(t).strftime("%H:%M" if span < 86400 else "%d %H:%M"),
                           fill=MUTED, font=(FONT, 9))
        gaps = 0
        for a, b in zip(rows, rows[1:]):
            if b[0] - a[0] > 40:
                gaps += 1
                cv.create_rectangle(x(a[0]), T, max(x(b[0]), x(a[0]) + 2), H - B, fill=GAP_C, outline="", stipple="gray50")
        step = max(1, len(rows) // (W - L - R))
        pts = rows[::step]
        for col, idx, fy in ((CLK_C, 3, lambda v: yc(v / 1000)), (GPU_C, 2, y), (CPU_C, 1, y)):
            seg = []
            prev = None
            for r in pts:
                if prev is not None and r[0] - prev[0] > 40 * step:
                    if len(seg) >= 4:
                        cv.create_line(*seg, fill=col, width=1.5)
                    seg = []
                seg += [x(r[0]), fy(r[idx])]
                prev = r
            if len(seg) >= 4:
                cv.create_line(*seg, fill=col, width=1.5)
        cpu_max = max(r[1] for r in rows)
        self.info.configure(text="CPU max %d °C · GPU max %d °C · %d gap%s" % (cpu_max, max(r[2] for r in rows), gaps, "" if gaps == 1 else "s"))
