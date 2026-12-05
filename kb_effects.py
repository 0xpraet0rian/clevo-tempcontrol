"""Software keyboard-backlight effects, driven once per second by the daemon.

The keyboard's firmware effects do not work on NH5xAxx, so these are done by
sending colour / brightness commands ourselves (few commands, slow changes).
"""
import math
import time

EFFECTS = [("static", "Static colour"), ("temp", "Colour by CPU temperature"),
           ("breathe", "Breathing"), ("alert", "Alert on overheating"),
           ("profile", "Colour by fan profile")]
PROFILE_COLORS = {"manual": None, "auto": (0, 255, 0), "half": (255, 220, 0), "max": (255, 0, 0)}


def temp_color(t, lo=50, mid=70, hi=90):
    """green -> yellow -> red."""
    if t <= lo:
        return (0, 255, 0)
    if t >= hi:
        return (255, 0, 0)
    if t <= mid:
        k = (t - lo) / (mid - lo)
        return (int(255 * k), 255, 0)
    k = (t - mid) / (hi - mid)
    return (255, int(255 * (1 - k)), 0)


class KbEffects:
    def __init__(self, hw, log):
        self.hw, self.log = hw, log
        self.sent = None            # (r, g, b, level)
        self.last_effect = None

    def _send(self, rgb, level):
        level = max(1, min(10, int(level)))
        key = (*rgb, level)
        if key == self.sent:
            return
        prev = self.sent
        try:
            if prev is None or prev[:3] != rgb:
                self.hw.kb_set(*rgb, level)
            else:
                self.hw.kb_level(level)
            self.sent = key
        except Exception as e:  # noqa: BLE001
            self.log.warning("keyboard effect: %s", e)

    def update(self, cfg, st):
        kb = cfg.get("keyboard") or {}
        eff = kb.get("effect", "static")
        if eff != self.last_effect:
            self.last_effect = eff
            self.sent = None
        if not kb.get("enabled") or eff == "static" or not st or not st.get("ok"):
            return
        base, level = tuple(kb.get("color", (255, 255, 255))), kb.get("level", 10)
        if eff == "temp":
            c = temp_color(st["cpu_temp"])
            if self.sent and max(abs(a - b) for a, b in zip(c, self.sent[:3])) < 12:
                c = self.sent[:3]            # avoid chatter
            self._send(c, level)
        elif eff == "breathe":
            phase = (time.time() % 8) / 8
            k = (1 - math.cos(2 * math.pi * phase)) / 2
            self._send(base, 1 + round(k * (level - 1)))
        elif eff == "alert":
            if st.get("emergency"):
                on = int(time.time()) % 2 == 0
                self._send((255, 0, 0), 10 if on else 1)
            else:
                self._send(base, level)
        elif eff == "profile":
            self._send(PROFILE_COLORS.get(st["mode"]) or base, level)
