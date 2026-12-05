"""History page: temperatures and CPU clock from the daemon's black-box log.

Two charts share the time axis (no dual-axis chart): temperatures on top,
CPU clock below. Hover shows a crosshair with all values.
"""
import csv
import datetime as dt
import os
import time
import tkinter as tk

import customtkinter as ctk

from ui_theme import (BASE, BORDER, CARD, CLOCK, CPU, FONT, FONT_SEMI, GPU, GRID, MUTED, RAISED, TEXT, card, h1,
                      label, segmented)

HERE = os.path.dirname(os.path.abspath(__file__))
RANGES = [("1 h", 3600), ("6 h", 6 * 3600), ("24 h", 24 * 3600), ("All", 0)]
GAP_C = "#3a2f1c"
L, R = 50, 16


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
                        rows.append([t, int(r["cpu_c"]), int(r["gpu_c"]), int(r["cpu_mhz"])])
                except (KeyError, ValueError):
                    continue
    rows.sort()
    last = next((r[3] for r in rows if r[3] > 0), 0)
    for r in rows:                          # 0 MHz = sampler not ready yet
        if r[3] <= 0:
            r[3] = last
        else:
            last = r[3]
    return rows


class HistoryPage(ctk.CTkFrame):
    def __init__(self, parent, app):
        super().__init__(parent, fg_color="transparent")
        self.rows, self.t0, self.t1, self.hx = [], 0, 1, None
        head = ctk.CTkFrame(self, fg_color="transparent")
        head.pack(fill="x", pady=(0, 12))
        h1(head, "History").pack(side="left")
        self.seg = segmented(head, [n for n, _ in RANGES], lambda _v: self.reload())
        self.seg.pack(side="right")
        self.seg.set("6 h")
        self.card = card(self)
        self.card.pack(fill="both", expand=True)
        legend = ctk.CTkFrame(self.card, fg_color="transparent")
        legend.pack(fill="x", padx=18, pady=(14, 0))
        for col, text in ((CPU, "CPU temperature"), (GPU, "GPU temperature"), (CLOCK, "CPU clock")):
            ctk.CTkLabel(legend, text="●", text_color=col, font=(FONT, 12)).pack(side="left")
            label(legend, text, 12, MUTED).pack(side="left", padx=(4, 16))
        ctk.CTkLabel(legend, text="▮", text_color="#6b4f1d", font=(FONT, 12)).pack(side="left")
        label(legend, "no data (daemon off, sleep or power loss)", 12, MUTED).pack(side="left", padx=4)
        self.info = label(legend, "", 12, MUTED)
        self.info.pack(side="right")
        self.cv = tk.Canvas(self.card, bg=CARD, highlightthickness=0)
        self.cv.pack(fill="both", expand=True, padx=12, pady=(6, 12))
        self.cv.bind("<Configure>", lambda e: self.draw())
        self.cv.bind("<Motion>", self.on_move)
        self.cv.bind("<Leave>", lambda e: (setattr(self, "hx", None), self.draw()))
        self.alive = True

    def on_show(self):
        self.reload()
        self._loop()

    def _loop(self):
        if self.alive and self.winfo_ismapped():
            self.reload()
            self.after(5000, self._loop)

    def reload(self):
        secs = dict(RANGES)[self.seg.get()]
        self.rows = load_rows(time.time() - secs if secs else 0)
        self.draw()

    # --- geometry
    def _panels(self):
        w, h = self.cv.winfo_width(), self.cv.winfo_height()
        gap, bottom = 30, 30
        top_h = (h - bottom - gap) * 0.64
        return w, h, (6, 6 + top_h), (6 + top_h + gap, h - bottom)

    def _x(self, t, w):
        return L + (t - self.t0) / max(1, self.t1 - self.t0) * (w - L - R)

    def on_move(self, e):
        self.hx = e.x
        self.draw()

    def draw(self):
        cv = self.cv
        cv.delete("all")
        w, h, (a0, a1), (b0, b1) = self._panels()
        rows = self.rows
        if w < 100:
            return
        if len(rows) < 2:
            cv.create_text(w / 2, h / 2, text="Not enough data yet (the daemon records every 5 seconds)", fill=MUTED, font=(FONT, 12))
            return
        self.t0, self.t1 = rows[0][0], rows[-1][0]
        span = self.t1 - self.t0
        X = lambda t: self._x(t, w)
        Yt = lambda v: a1 - (min(max(v, 30), 100) - 30) / 70 * (a1 - a0)
        Yc = lambda g: b1 - min(max(g, 0), 4.5) / 4.5 * (b1 - b0)
        for v in (30, 50, 70, 90):
            cv.create_line(L, Yt(v), w - R, Yt(v), fill=GRID)
            cv.create_text(L - 8, Yt(v), text="%d°" % v, fill=MUTED, font=(FONT, 9), anchor="e")
        for g in (0, 2, 4):
            cv.create_line(L, Yc(g), w - R, Yc(g), fill=GRID)
            cv.create_text(L - 8, Yc(g), text="%d GHz" % g, fill=MUTED, font=(FONT, 9), anchor="e")
        cv.create_line(L, a1, w - R, a1, fill=BASE)
        cv.create_line(L, b1, w - R, b1, fill=BASE)
        for i in range(6):
            t = self.t0 + span * i / 5
            cv.create_text(min(max(X(t), L + 18), w - R - 22), h - 8, text=dt.datetime.fromtimestamp(t).strftime("%H:%M" if span < 86400 else "%d %b %H:%M"),
                           fill=MUTED, font=(FONT, 9))
        gaps = 0
        for p, q in zip(rows, rows[1:]):
            if q[0] - p[0] > 40:
                gaps += 1
                for y0, y1 in ((a0, a1), (b0, b1)):
                    cv.create_rectangle(X(p[0]), y0, max(X(q[0]), X(p[0]) + 2), y1, fill="#6b4f1d", outline="", stipple="gray50")
        step = max(1, len(rows) // max(1, (w - L - R)))
        pts = rows[::step]
        if pts[-1] is not rows[-1]:
            pts.append(rows[-1])
        for col, idx, fy in ((GPU, 2, Yt), (CPU, 1, Yt), (CLOCK, 3, lambda v: Yc(v / 1000))):
            seg, prev = [], None
            for r in pts:
                if prev is not None and r[0] - prev[0] > 40 * step:
                    if len(seg) >= 4:
                        cv.create_line(*seg, fill=col, width=2)
                    seg = []
                seg += [X(r[0]), fy(r[idx])]
                prev = r
            if len(seg) >= 4:
                cv.create_line(*seg, fill=col, width=2)
        last = rows[-1]
        for col, v, fy in ((CPU, "%d°" % last[1], Yt(last[1])), (GPU, "%d°" % last[2], Yt(last[2]))):
            cv.create_oval(X(last[0]) - 4, fy - 4, X(last[0]) + 4, fy + 4, fill=col, outline=CARD, width=2)
        self.info.configure(text="max %d° CPU · %d° GPU · %d gap%s" % (max(r[1] for r in rows), max(r[2] for r in rows),
                                                                     gaps, "" if gaps == 1 else "s"))
        if self.hx is not None and L <= self.hx <= w - R:
            t = self.t0 + (self.hx - L) / (w - L - R) * span
            r = min(rows, key=lambda q: abs(q[0] - t))
            x = X(r[0])
            cv.create_line(x, a0, x, b1, fill=BASE)
            for col, fy in ((CPU, Yt(r[1])), (GPU, Yt(r[2])), (CLOCK, Yc(r[3] / 1000))):
                cv.create_oval(x - 4, fy - 4, x + 4, fy + 4, fill=col, outline=CARD, width=2)
            lines = [dt.datetime.fromtimestamp(r[0]).strftime("%d %b %H:%M:%S"), "CPU  %d °C" % r[1],
                     "GPU  %d °C" % r[2], "Clock  %.2f GHz" % (r[3] / 1000)]
            bx = x + 12 if x < w - 190 else x - 172
            cv.create_rectangle(bx, a0 + 6, bx + 160, a0 + 6 + 20 * len(lines) + 8, fill=RAISED, outline=BORDER)
            for i, tx in enumerate(lines):
                cv.create_text(bx + 10, a0 + 18 + i * 20, text=tx, anchor="w", fill=TEXT if i == 0 else MUTED,
                               font=(FONT_SEMI if i == 0 else FONT, 10))
