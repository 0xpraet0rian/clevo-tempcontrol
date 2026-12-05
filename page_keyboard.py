"""Keyboard backlight page: one colour for the whole keyboard, brightness, software effects."""
from tkinter import colorchooser

import customtkinter as ctk

from kb_effects import EFFECTS
from ui_theme import ACCENT, FONT, FONT_SEMI, MUTED, RAISED, TEXT, button, card, h1, label, segmented, switch

PRESETS = [("White", (255, 255, 255)), ("Warm", (255, 190, 120)), ("Red", (255, 0, 0)),
           ("Orange", (255, 100, 0)), ("Yellow", (255, 220, 0)), ("Green", (0, 255, 0)),
           ("Cyan", (0, 255, 255)), ("Blue", (0, 0, 255)), ("Purple", (150, 0, 255)),
           ("Pink", (255, 60, 160))]
EFFECT_HINT = {
    "static": "One colour, always.",
    "temp": "Green when cool, yellow around 70 °C, red from 90 °C (CPU).",
    "breathe": "Brightness swells and fades slowly in your colour.",
    "alert": "Your colour; flashes red when the fans can no longer keep up.",
    "profile": "Green = Clevo Default, yellow = 50% Speed, red = Maximum; Manual keeps your colour.",
}


def hexcol(c):
    return "#%02x%02x%02x" % tuple(c)


class KeyboardPage(ctk.CTkFrame):
    def __init__(self, parent, app):
        super().__init__(parent, fg_color="transparent")
        self.app = app
        self.kb = app.cfg.setdefault("keyboard", {"enabled": False, "color": [255, 255, 255], "level": 10, "effect": "static"})
        self.kb.setdefault("effect", "static")
        self.job = None
        self.tiles = {}

        head = ctk.CTkFrame(self, fg_color="transparent")
        head.pack(fill="x", pady=(0, 12))
        h1(head, "Keyboard").pack(side="left")
        self.sw = switch(head, "Backlight managed by this program", self.changed)
        self.sw.pack(side="right")
        if self.kb["enabled"]:
            self.sw.select()

        ef = card(self)
        ef.pack(fill="x", pady=(0, 12))
        label(ef, "Effect", 14, TEXT, bold=True).pack(anchor="w", padx=20, pady=(16, 8))
        self.names = dict(EFFECTS)
        self.eff = segmented(ef, [n for _, n in EFFECTS], self.on_effect)
        self.eff.pack(fill="x", padx=20)
        self.eff.set(self.names.get(self.kb["effect"], "Static colour"))
        self.hint = label(ef, "", 12, MUTED)
        self.hint.pack(anchor="w", padx=20, pady=(8, 16))

        col = card(self)
        col.pack(fill="x", pady=(0, 12))
        label(col, "Colour", 14, TEXT, bold=True).pack(anchor="w", padx=20, pady=(16, 8))
        row = ctk.CTkFrame(col, fg_color="transparent")
        row.pack(fill="x", padx=14)
        for name, rgb in PRESETS:
            cell = ctk.CTkFrame(row, fg_color="transparent")
            cell.pack(side="left", padx=6)
            b = ctk.CTkButton(cell, text="", width=48, height=48, corner_radius=24, fg_color=hexcol(rgb),
                              hover_color=hexcol(rgb), border_width=3, border_color=RAISED,
                              command=lambda c=rgb: self.pick(c))
            b.pack()
            label(cell, name, 10, MUTED).pack()
            self.tiles[tuple(rgb)] = b
        bot = ctk.CTkFrame(col, fg_color="transparent")
        bot.pack(fill="x", padx=20, pady=(12, 16))
        button(bot, "Custom colour…", self.custom, width=150).pack(side="left")
        self.cur = ctk.CTkLabel(bot, text="", width=44, height=28, corner_radius=8)
        self.cur.pack(side="left", padx=12)
        self.cur_txt = label(bot, "", 12, MUTED)
        self.cur_txt.pack(side="left")

        br = card(self)
        br.pack(fill="x")
        top = ctk.CTkFrame(br, fg_color="transparent")
        top.pack(fill="x", padx=20, pady=(16, 0))
        label(top, "Brightness", 14, TEXT, bold=True).pack(side="left")
        self.br_lbl = label(top, "", 14, TEXT, bold=True)
        self.br_lbl.pack(side="right")
        self.br = ctk.CTkSlider(br, from_=1, to=10, number_of_steps=9, command=self.on_level,
                                progress_color=ACCENT, button_color="#e6e6e6", button_hover_color="#ffffff", fg_color="#3a3a3f")
        self.br.set(max(1, self.kb["level"]))
        self.br.pack(fill="x", padx=20, pady=(10, 20))
        self.show()

    def on_show(self):
        pass

    def show(self):
        c = tuple(self.kb["color"])
        self.cur.configure(fg_color=hexcol(c))
        self.cur_txt.configure(text="RGB %d, %d, %d" % c)
        self.br_lbl.configure(text="%d / 10" % self.kb["level"])
        self.hint.configure(text=EFFECT_HINT.get(self.kb["effect"], ""))
        for rgb, b in self.tiles.items():
            b.configure(border_color=TEXT if rgb == c else RAISED)

    def on_effect(self, name):
        self.kb["effect"] = next(k for k, n in EFFECTS if n == name)
        self.kb["enabled"] = True
        self.sw.select()
        self.changed()

    def pick(self, rgb):
        self.kb["color"] = list(rgb)
        self.kb["enabled"] = True
        self.sw.select()
        self.changed()

    def custom(self):
        res = colorchooser.askcolor(color=hexcol(self.kb["color"]), parent=self, title="Keyboard colour")
        if res and res[0]:
            self.pick([int(v) for v in res[0]])

    def on_level(self, v):
        self.kb["level"] = int(round(v))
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
            if self.kb["enabled"] and self.kb["effect"] != "static":
                pass                      # the daemon runs the effect
            elif self.kb["enabled"]:
                self.app.ctl.hw.kb_set(*self.kb["color"], self.kb["level"])
            else:
                self.app.ctl.hw.kb_off()
        except Exception:  # noqa: BLE001
            self.app.ctl.log.exception("keyboard apply failed")
        self.app.save()
