"""Keyboard backlight window: one colour for the whole keyboard + brightness."""
from tkinter import colorchooser

import customtkinter as ctk

from kb_effects import EFFECTS

BG, CARD, ACCENT, MUTED = "#16171b", "#23252b", "#4cc2ff", "#9aa0aa"
FONT = "Segoe UI"
PRESETS = [("White", (255, 255, 255)), ("Warm", (255, 190, 120)), ("Red", (255, 0, 0)),
           ("Orange", (255, 100, 0)), ("Yellow", (255, 220, 0)), ("Green", (0, 255, 0)),
           ("Cyan", (0, 255, 255)), ("Blue", (0, 0, 255)), ("Purple", (150, 0, 255)),
           ("Pink", (255, 60, 160))]


def hexcol(c):
    return "#%02x%02x%02x" % tuple(c)


class KbPanel(ctk.CTkToplevel):
    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.title("Keyboard backlight")
        self.configure(fg_color=BG)
        self.resizable(False, False)
        self.kb = app.cfg.setdefault("keyboard", {"enabled": False, "color": [255, 255, 255], "level": 10})
        self.job = None

        top = ctk.CTkFrame(self, fg_color=CARD, corner_radius=14)
        top.pack(fill="x", padx=14, pady=(14, 6))
        self.sw = ctk.CTkSwitch(top, text="Keyboard backlight (managed by this program)", font=(FONT, 13, "bold"),
                                command=self.changed)
        self.sw.pack(anchor="w", padx=16, pady=(12, 4))
        ctk.CTkLabel(top, text="When on, the daemon restores it at every logon.",
                     font=(FONT, 11), text_color=MUTED).pack(anchor="w", padx=16, pady=(0, 10))
        if self.kb["enabled"]:
            self.sw.select()

        ef = ctk.CTkFrame(self, fg_color=CARD, corner_radius=14)
        ef.pack(fill="x", padx=14, pady=6)
        ctk.CTkLabel(ef, text="Effect", font=(FONT, 13, "bold")).pack(side="left", padx=(16, 12), pady=12)
        self.names = dict(EFFECTS)
        self.eff = ctk.CTkOptionMenu(ef, values=[n for _, n in EFFECTS], width=250, command=self.on_effect)
        self.eff.set(self.names.get(self.kb.get("effect", "static"), "Static colour"))
        self.eff.pack(side="left", pady=12)

        col = ctk.CTkFrame(self, fg_color=CARD, corner_radius=14)
        col.pack(fill="x", padx=14, pady=6)
        ctk.CTkLabel(col, text="Colour", font=(FONT, 13, "bold")).grid(row=0, column=0, columnspan=5, sticky="w", padx=16, pady=(12, 6))
        for i, (name, rgb) in enumerate(PRESETS):
            b = ctk.CTkButton(col, text=name, width=88, height=34, fg_color=hexcol(rgb), hover_color=hexcol(rgb),
                              text_color="black" if sum(rgb) > 380 else "white", font=(FONT, 12),
                              command=lambda c=rgb: self.pick(c))
            b.grid(row=1 + i // 5, column=i % 5, padx=6, pady=4)
        row = ctk.CTkFrame(col, fg_color="transparent")
        row.grid(row=3, column=0, columnspan=5, sticky="ew", padx=10, pady=(6, 12))
        ctk.CTkButton(row, text="Custom colour...", width=140, fg_color="#33363f", hover_color="#454955",
                      command=self.custom).pack(side="left", padx=6)
        self.cur = ctk.CTkLabel(row, text="", width=60, height=28, corner_radius=8)
        self.cur.pack(side="left", padx=10)
        self.cur_txt = ctk.CTkLabel(row, text="", font=(FONT, 11), text_color=MUTED)
        self.cur_txt.pack(side="left")

        br = ctk.CTkFrame(self, fg_color=CARD, corner_radius=14)
        br.pack(fill="x", padx=14, pady=(6, 14))
        self.br_lbl = ctk.CTkLabel(br, text="", font=(FONT, 13, "bold"))
        self.br_lbl.pack(anchor="w", padx=16, pady=(12, 2))
        self.br = ctk.CTkSlider(br, from_=1, to=10, number_of_steps=9, command=self.on_level)
        self.br.set(max(1, self.kb["level"]))
        self.br.pack(fill="x", padx=16, pady=(4, 14))
        self.show()

    def show(self):
        c = self.kb["color"]
        self.cur.configure(fg_color=hexcol(c))
        self.cur_txt.configure(text="RGB %d, %d, %d" % tuple(c))
        self.br_lbl.configure(text="Brightness: %d / 10" % self.kb["level"])

    def pick(self, rgb):
        self.kb["color"] = list(rgb)
        self.sw.select()
        self.changed()

    def custom(self):
        res = colorchooser.askcolor(color=hexcol(self.kb["color"]), parent=self, title="Keyboard colour")
        if res and res[0]:
            self.pick([int(v) for v in res[0]])

    def on_effect(self, name):
        key = next(k for k, n in EFFECTS if n == name)
        self.kb["effect"] = key
        self.kb["enabled"] = True
        self.sw.select()
        self.changed()

    def on_level(self, v):
        self.kb["level"] = int(round(v))
        self.show()
        self.changed(delay=150)

    def changed(self, delay=0):
        self.kb["enabled"] = bool(self.sw.get())
        self.show()
        if self.job:
            self.after_cancel(self.job)
        self.job = self.after(delay, self.apply)

    def apply(self):
        self.job = None
        try:
            if self.kb["enabled"] and self.kb.get("effect", "static") != "static":
                pass                      # the daemon runs the effect
            elif self.kb["enabled"]:
                self.app.ctl.hw.kb_set(*self.kb["color"], self.kb["level"])
            else:
                self.app.ctl.hw.kb_off()
        except Exception:  # noqa: BLE001
            self.app.ctl.log.exception("keyboard apply failed")
        self.app.save()
