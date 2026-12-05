"""Design tokens and small widgets shared by all pages.

Colours follow a validated dark data-viz palette: two categorical series
(CPU = blue, GPU = orange) and four reserved status colours that always come
with an icon and a label.
"""
import os

import customtkinter as ctk
from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))

# surfaces
BG, SIDE, CARD, RAISED, HOVER = "#111113", "#151517", "#1b1b1d", "#242427", "#2c2c30"
BORDER, GRID, BASE = "#2a2a2e", "#303030", "#474747"
# ink
TEXT, MUTED, DIM = "#efefef", "#9c9c9c", "#6b6b70"
# series (identity)
CPU, GPU, CLOCK = "#338ced", "#e76624", "#9887ef"
ACCENT = CPU
# status (reserved)
GOOD, WARNING, SERIOUS, CRITICAL = "#0aac23", "#fbb315", "#f18a59", "#dc3c3d"

FONT = "Segoe UI"
FONT_SEMI = "Segoe UI Semibold"
FONT_LIGHT = "Segoe UI Light"
ICONS = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts", "SegoeIcons.ttf")
GLYPH = dict(home="\uE80F", tune="\uE9E9", cpu="\uE950", keyboard="\uE765", chart="\uE9D2",
             warning="\uE7BA", check="\uE73E", info="\uE946", pin="\uE840", power="\uE7E8")


def icon_font(size):
    """CTkFont for Segoe Fluent glyphs (falls back to the text font)."""
    return ctk.CTkFont(family="Segoe Fluent Icons", size=size)


def status_for_temp(t, warn=75, crit=88):
    if t >= crit:
        return CRITICAL, "Hot", GLYPH["warning"]
    if t >= warn:
        return WARNING, "Warm", GLYPH["warning"]
    return GOOD, "Cool", GLYPH["check"]


def card(parent, **kw):
    return ctk.CTkFrame(parent, fg_color=CARD, corner_radius=14, border_width=1, border_color=BORDER, **kw)


def h1(parent, text):
    return ctk.CTkLabel(parent, text=text, font=(FONT_SEMI, 22), text_color=TEXT, anchor="w")


def label(parent, text, size=12, color=MUTED, bold=False, **kw):
    return ctk.CTkLabel(parent, text=text, font=(FONT_SEMI if bold else FONT, size), text_color=color, anchor="w", **kw)


def segmented(parent, values, command, **kw):
    return ctk.CTkSegmentedButton(
        parent, values=values, command=command, font=(FONT, 12), height=32,
        fg_color=RAISED, unselected_color=RAISED, unselected_hover_color=HOVER,
        selected_color=ACCENT, selected_hover_color="#2a78cc", text_color=TEXT, **kw)


def button(parent, text, command, primary=False, width=110, **kw):
    return ctk.CTkButton(parent, text=text, command=command, width=width, height=32, corner_radius=8,
                         font=(FONT, 12), fg_color=ACCENT if primary else RAISED,
                         hover_color="#2a78cc" if primary else HOVER, text_color=TEXT, **kw)


def switch(parent, text, command=None):
    return ctk.CTkSwitch(parent, text=text, command=command, font=(FONT, 12), text_color=TEXT,
                         progress_color=ACCENT, button_color="#e6e6e6", button_hover_color="#ffffff",
                         fg_color="#3a3a3f")


def _font(size, name="seguisb.ttf"):
    try:
        return ImageFont.truetype(os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts", name), size)
    except OSError:
        return ImageFont.load_default()


def ring(value, color, size=132, thickness=11, center=None, sub=None):
    """Antialiased progress ring as a CTkImage (drawn 4x and downsampled)."""
    k = 4
    s = size * k
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    pad = thickness * k // 2 + 2 * k
    box = (pad, pad, s - pad, s - pad)
    import math
    # PIL draws a wide arc inward from the bbox, so the stroke's centre line
    # sits half a thickness inside it: round caps must be placed there.
    r = (s - 2 * pad) / 2 - thickness * k / 2
    cx = cy = s / 2
    rr = thickness * k / 2

    def cap(ang, fill):
        x, y = cx + r * math.cos(math.radians(ang)), cy + r * math.sin(math.radians(ang))
        d.ellipse((x - rr, y - rr, x + rr, y + rr), fill=fill)

    d.arc(box, 135, 405, fill=GRID, width=thickness * k)
    cap(135, GRID)
    cap(405, GRID)
    v = max(0.0, min(1.0, value))
    if v > 0.005:
        d.arc(box, 135, 135 + 270 * v, fill=color, width=thickness * k)
        cap(135, color)
        cap(135 + 270 * v, color)
    img = img.resize((size, size), Image.LANCZOS)
    if center:
        d = ImageDraw.Draw(img)
        d.text((size / 2, size / 2 - (6 if sub else 0)), center, font=_font(int(size * 0.24)), fill=TEXT, anchor="mm")
        if sub:
            d.text((size / 2, size / 2 + size * 0.17), sub, font=_font(int(size * 0.095), "segoeui.ttf"), fill=MUTED, anchor="mm")
    return ctk.CTkImage(light_image=img, dark_image=img, size=(size, size))
