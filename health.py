"""Health checks run by the daemon; results go to health.json for the GUI."""
import ctypes
import json
import os
import time
from collections import deque

HERE = os.path.dirname(os.path.abspath(__file__))
PATH = os.path.join(HERE, "health.json")


class _FT(ctypes.Structure):
    _fields_ = [("lo", ctypes.c_ulong), ("hi", ctypes.c_ulong)]


def _cpu_times():
    i, k, u = _FT(), _FT(), _FT()
    ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(i), ctypes.byref(k), ctypes.byref(u))
    v = lambda f: (f.hi << 32) | f.lo
    idle, kern, user = v(i), v(k), v(u)
    return idle, kern + user            # kernel time includes idle


class Health:
    def __init__(self):
        self.stuck = {"cpu": 0, "gpu": 0}
        self.bad = 0
        self.load = deque(maxlen=180)
        self.idle_hot = 0
        self.emerg_for = 0
        self.prev = _cpu_times()
        self.last_write = 0
        self.warnings = []

    def update(self, st):
        idle, total = _cpu_times()
        di, dt_ = idle - self.prev[0], total - self.prev[1]
        self.prev = (idle, total)
        if dt_ > 0:
            self.load.append(100.0 * (1 - di / dt_))
        w = []
        if not st or not st.get("ok"):
            self.bad += 1
            if self.bad >= 10:
                w.append("No telemetry from the embedded controller (fans may not be controlled)")
        else:
            self.bad = 0
            for name, duty, rpm in (("CPU", st["cpu_duty"], st["cpu_rpm"]), ("GPU", st["gpu_duty"], st["gpu_rpm"])):
                k = name.lower()
                self.stuck[k] = self.stuck[k] + 1 if (duty >= 77 and rpm < 300) else 0
                if self.stuck[k] >= 15:
                    w.append("%s fan is commanded to %d%% but reads %d RPM (stuck or disconnected?)"
                             % (name, round(duty * 100 / 255), rpm))
            avg = sum(self.load) / len(self.load) if self.load else 100
            if len(self.load) >= 120 and avg < 20 and st["cpu_temp"] >= 75:
                self.idle_hot += 1
            else:
                self.idle_hot = 0
            if self.idle_hot >= 30:
                w.append("CPU at %d °C while mostly idle (%d%% load): check dust / thermal paste" % (st["cpu_temp"], avg))
            self.emerg_for = self.emerg_for + 1 if st.get("emergency") else 0
            if self.emerg_for >= 60:
                w.append("Overheating for over a minute with fans at full speed")
        self.warnings = w
        now = time.time()
        if now - self.last_write >= 5:
            self.last_write = now
            try:
                tmp = PATH + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump({"time": now, "warnings": w}, f)
                os.replace(tmp, PATH)
            except OSError:
                pass
        return w


def read():
    """Latest warnings (empty if the file is stale or missing)."""
    try:
        with open(PATH, encoding="utf-8") as f:
            d = json.load(f)
        if time.time() - d["time"] < 30:
            return d["warnings"]
    except (OSError, ValueError, KeyError):
        pass
    return []
