"""Tray icons (CPU, GPU) in their own process, so a fault there can never take the GUI down.

Started by clevo_gui.pyw with the GUI's pid. The GUI writes tray_state.json every second;
menu actions go back through tray_cmd.json (the GUI is the only writer of config.json).
The tray exits when the GUI process is gone.
"""
import ctypes
import json
import os
import sys
import threading
import time

import pystray
from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(HERE, "tray_state.json")
CMD = os.path.join(HERE, "tray_cmd.json")
SHOW_EVENT = "ClevoFanControlShow"
PROFILES = [("manual", "Manual"), ("auto", "Clevo Default"), ("half", "50% Speed"), ("max", "Maximum")]   # as in page_dashboard
FONT_PATHS = [r"C:\Windows\Fonts\arialbd.ttf", r"C:\Windows\Fonts\segoeuib.ttf"]
CPU_COL, GPU_COL, DUTY_COL = (90, 225, 110, 255), (255, 85, 75, 255), (76, 194, 255, 255)
OUTLINE = (24, 24, 28, 255)


def _font(size):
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
    d.text((32, 32), f"{duty}%", font=_font(11), fill=DUTY_COL, anchor="rb", stroke_width=2, stroke_fill=OUTLINE)
    return img


def read_state():
    try:
        with open(STATE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def send(cmd):
    tmp = CMD + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cmd, f)
    os.replace(tmp, CMD)


def gui_alive(pid):
    h = ctypes.windll.kernel32.OpenProcess(0x00100000, False, pid)      # SYNCHRONIZE
    if not h:
        return False
    alive = ctypes.windll.kernel32.WaitForSingleObject(h, 0) == 258      # WAIT_TIMEOUT
    ctypes.windll.kernel32.CloseHandle(h)
    return alive


def show(icon=None, item=None):
    h = ctypes.windll.kernel32.OpenEventW(0x2, False, SHOW_EVENT)
    if h:
        ctypes.windll.kernel32.SetEvent(h)
        ctypes.windll.kernel32.CloseHandle(h)


def menu():
    def checked(m):
        return lambda item: read_state().get("mode") == m

    def act(m):
        return lambda icon, item: send({"mode": m})

    sub = pystray.Menu(*[pystray.MenuItem(label, act(m), checked=checked(m), radio=True) for m, label in PROFILES])
    return pystray.Menu(pystray.MenuItem("Open Clevo Fan Control", show, default=True),
                        pystray.MenuItem("Profile", sub),
                        pystray.MenuItem("Quit GUI (fan daemon keeps running)", lambda i, it: send({"quit": True})))


def main():
    pid = int(sys.argv[1]) if len(sys.argv) > 1 else 0
    icons = {}
    for key, col in (("gpu", GPU_COL), ("cpu", CPU_COL)):      # newer icon lands on the left: GPU first -> "CPU GPU"
        icons[key] = pystray.Icon(f"clevo-{key}", stat_icon("--", "--", col), "Clevo Fan Control", menu())
        icons[key].run_detached()
        time.sleep(0.4)
    last = {}
    while pid and gui_alive(pid):
        st = read_state()
        for key, col in (("cpu", CPU_COL), ("gpu", GPU_COL)):
            v = st.get(key)
            if v and last.get(key) != v:
                last[key] = v
                icons[key].icon = stat_icon(v["temp"], v["duty"], col)
                icons[key].title = v["title"]
        if last.get("mode") != st.get("mode"):
            last["mode"] = st.get("mode")
            for ic in icons.values():
                ic.update_menu()
        time.sleep(1)
    for ic in icons.values():
        ic.stop()


if __name__ == "__main__":
    main()
