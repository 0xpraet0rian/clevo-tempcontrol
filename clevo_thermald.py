"""Windows port of clevo-thermald: quiet, load-aware fan curves via InsydeDCHU.dll."""
import argparse
import copy
import ctypes
import json
import logging
import os
import signal
import subprocess
import sys
import time
from collections import deque

from clevo_hw import Dchu

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(HERE, "config.json")

DEFAULT_CURVE = [[40, 0], [45, 25], [50, 40], [55, 40], [60, 45], [65, 50],
                 [70, 60], [75, 70], [80, 80], [85, 90], [90, 100]]

DEFAULTS = {
    "mode": "half",
    "cpu_curve": DEFAULT_CURVE,
    "gpu_curve": DEFAULT_CURVE,
    "cpu_emerg_temp": 95, "gpu_emerg_temp": 85, "emerg_streak": 2,
    "cpu_fast_temp": 93, "cpu_fast_duty": 190,
    "gpu_fast_temp": 83, "gpu_fast_duty": 185,
    "min_duty_floor": 20,
    "min30_on_ac": False,
    "keyboard": {"enabled": False, "color": [255, 255, 255], "level": 10, "effect": "static"},
    "always_on_top": False,
    "duty_delta": 8, "slew_up": 20, "slew_down": 7,
    "smooth_samples": 10, "refresh_secs": 15, "bad_read_limit": 3,
    "boost_gating": False,
    "boost_on_busy": 50, "boost_on_secs": 3, "boost_off_busy": 26, "boost_off_secs": 8,
}

MODES = ("manual", "auto", "half", "max")
DAEMON_MUTEX = "ClevoThermaldDaemon"


def daemon_running():
    h = ctypes.windll.kernel32.OpenMutexW(0x100000, False, DAEMON_MUTEX)
    if h:
        ctypes.windll.kernel32.CloseHandle(h)
    return bool(h)
BOOST_SUB = "54533251-82be-4824-96c1-47b60b740d00"
BOOST_SET = "be337238-0d82-4146-a960-4f3749d470c7"


def load_config(path=CONFIG_PATH):
    cfg = copy.deepcopy(DEFAULTS)
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            cfg.update(json.load(f))
    for fan in ("cpu", "gpu"):
        old = cfg.pop(f"{fan}_curve_pct", None)
        if old and len(old) == 11:
            cfg[f"{fan}_curve"] = [[40 + 5 * i, p] for i, p in enumerate(old)]
    return cfg


def save_config(cfg, path=CONFIG_PATH):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2)
    os.replace(tmp, path)


def pct_to_curve(points):
    return [[t, round(p * 255 / 100)] for t, p in sorted(points)]


def interp(curve, t):
    if t <= curve[0][0]:
        return curve[0][1]
    if t >= curve[-1][0]:
        return curve[-1][1]
    for (t0, d0), (t1, d1) in zip(curve, curve[1:]):
        if t0 <= t <= t1:
            return d0 + (d1 - d0) * (t - t0) // (t1 - t0)
    return curve[-1][1]


def on_ac_power():
    class SPS(ctypes.Structure):
        _fields_ = [("ac", ctypes.c_ubyte), ("flag", ctypes.c_ubyte), ("pct", ctypes.c_ubyte),
                    ("sf", ctypes.c_ubyte), ("life", ctypes.c_ulong), ("full", ctypes.c_ulong)]
    s = SPS()
    ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(s))
    return s.ac == 1


class CpuBusy:
    def __init__(self):
        self.prev = self._times()

    @staticmethod
    def _times():
        i, k, u = (ctypes.c_ulonglong() for _ in range(3))
        ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(i), ctypes.byref(k), ctypes.byref(u))
        return i.value, k.value, u.value

    def sample(self):
        cur = self._times()
        di, dk, du = (c - p for c, p in zip(cur, self.prev))
        self.prev = cur
        total = dk + du
        return 0 if total <= 0 else int(100 * (total - di) / total)


def set_boost(enabled):
    val = "2" if enabled else "0"
    for flag in ("/setacvalueindex", "/setdcvalueindex"):
        subprocess.run(["powercfg", flag, "SCHEME_CURRENT", BOOST_SUB, BOOST_SET, val],
                       capture_output=True)
    subprocess.run(["powercfg", "/setactive", "SCHEME_CURRENT"], capture_output=True)


class Fan:
    def __init__(self, curve_key, fast_t, fast_d, emerg_t):
        self.curve_key, self.fast_t, self.fast_d, self.emerg_t = curve_key, fast_t, fast_d, emerg_t
        self.hist = deque()
        self.duty = None
        self.written = None
        self.streak = 0
        self.emergency = False

    def reset(self):
        self.duty = None
        self.written = None
        self.streak = 0
        self.emergency = False

    def step(self, cfg, raw_temp):
        if self.hist.maxlen != cfg["smooth_samples"]:
            self.hist = deque(self.hist, maxlen=cfg["smooth_samples"])
        self.hist.append(raw_temp)
        smooth = sum(self.hist) // len(self.hist)
        self.streak = self.streak + 1 if raw_temp >= cfg[self.emerg_t] else 0
        was = self.emergency
        self.emergency = self.streak >= cfg["emerg_streak"]
        if self.emergency:
            self.duty = 255
            return self.duty, self.emergency != was
        target = interp(pct_to_curve(cfg[self.curve_key]), smooth)
        if raw_temp >= cfg[self.fast_t]:
            target = max(target, cfg[self.fast_d])
        target = max(target, cfg["min_duty_floor"])
        if self.duty is None:
            self.duty = target
        elif target > self.duty:
            self.duty = min(target, self.duty + cfg["slew_up"])
        else:
            self.duty = max(target, self.duty - cfg["slew_down"])
        return self.duty, self.emergency != was


class Controller:
    def __init__(self, cfg, hw=None, dry_run=False):
        self.cfg, self.dry_run = cfg, dry_run
        self.hw = hw or Dchu()
        self.log = logging.getLogger("thermald")
        self.cpu = Fan("cpu_curve", "cpu_fast_temp", "cpu_fast_duty", "cpu_emerg_temp")
        self.gpu = Fan("gpu_curve", "gpu_fast_temp", "gpu_fast_duty", "gpu_emerg_temp")
        self.busy_meter, self.busy_hist = CpuBusy(), deque(maxlen=3)
        self.boost, self.on_n, self.off_n = None, 0, 0
        self.manual_active = False
        self.bad, self.last_write, self.last_mode = 0, 0.0, None
        self.max_cpu, self.max_gpu = 0, 0
        self.state = {}

    def revert(self):
        if self.manual_active and not self.dry_run:
            self.hw.set_auto(0x0F)
            self.log.info("fans returned to EC automatic control")
        self.manual_active = False

    def _write(self, cduty, gduty):
        if not self.dry_run:
            self.hw.set_duty(cduty, gduty, gduty, gduty)
        self.manual_active = True
        self.last_write = time.time()

    def tick(self, observe=False):
        cfg = self.cfg
        tel, _ = self.hw.telemetry()
        ct, gt = tel["cpu"]["temp"], tel["gpu1"]["temp"]
        if tel["rc"] != 12 or ct == 0 or ct > 125:
            self.bad += 1
            if self.bad >= cfg["bad_read_limit"]:
                self.revert()
            self.state = {"ok": False}
            return self.state
        self.bad = 0
        self.max_cpu, self.max_gpu = max(self.max_cpu, ct), max(self.max_gpu, gt)

        mode = cfg["mode"]
        if observe:
            self.state = self._state(tel, mode, None, None)
            return self.state
        if mode != self.last_mode:
            self.cpu.reset()
            self.gpu.reset()
            self.last_write = 0.0
            self.last_mode = mode
            self.log.info("mode -> %s", mode)
        force = time.time() - self.last_write >= cfg["refresh_secs"]
        target_c = target_g = None

        if mode == "auto":
            self.revert()
        elif mode in ("half", "max"):
            target_c = target_g = 128 if mode == "half" else 255
            if mode == "half" and (ct >= cfg["cpu_emerg_temp"] or gt >= cfg["gpu_emerg_temp"]):
                target_c = target_g = 255
                force = True
            if force or target_c != self.cpu.written:
                self.cpu.written = target_c
                self._write(target_c, target_g)
        else:
            cduty, cchg = self.cpu.step(cfg, ct)
            gduty, gchg = self.gpu.step(cfg, gt)
            if cfg["min30_on_ac"] and on_ac_power():
                cduty, gduty = max(cduty, 77), max(gduty, 77)
            target_c, target_g = cduty, gduty
            delta = cfg["duty_delta"]
            if (self.cpu.written is None or force or cchg or gchg
                    or abs(cduty - self.cpu.written) >= delta
                    or abs(gduty - self.gpu.written) >= delta):
                self._write(cduty, gduty)
                self.cpu.written, self.gpu.written = cduty, gduty
                if cchg or gchg:
                    self.log.info("EMERGENCY state change cpu=%s gpu=%s",
                                  self.cpu.emergency, self.gpu.emergency)

        if cfg["boost_gating"]:
            self.busy_hist.append(self.busy_meter.sample())
            b = sum(self.busy_hist) // len(self.busy_hist)
            self.on_n = self.on_n + 1 if b > cfg["boost_on_busy"] else 0
            self.off_n = self.off_n + 1 if b < cfg["boost_off_busy"] else 0
            want = self.boost
            if self.on_n >= cfg["boost_on_secs"]:
                want = True
            elif self.off_n >= cfg["boost_off_secs"]:
                want = False
            if want is not None and want != self.boost:
                self.boost = want
                if not self.dry_run:
                    set_boost(want)
                self.log.info("cpu boost -> %s (busy %d%%)", "on" if want else "off", b)

        self.state = self._state(tel, mode, target_c, target_g)
        return self.state

    def _state(self, tel, mode, target_c, target_g):
        return {
            "ok": True, "mode": mode,
            "cpu_temp": tel["cpu"]["temp"], "gpu_temp": tel["gpu1"]["temp"],
            "max_cpu": self.max_cpu, "max_gpu": self.max_gpu,
            "cpu_duty": tel["cpu"]["duty"], "gpu_duty": tel["gpu1"]["duty"],
            "cpu_rpm": tel["cpu"]["rpm"], "gpu_rpm": tel["gpu1"]["rpm"],
            "cpu_target": target_c, "gpu_target": target_g,
            "emergency": self.cpu.emergency or self.gpu.emergency,
        }

    def shutdown(self):
        self.revert()
        if self.cfg["boost_gating"] and not self.dry_run:
            set_boost(True)


def setup_logging():
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(message)s",
        handlers=[logging.FileHandler(os.path.join(HERE, "clevo-thermald.log"), encoding="utf-8"),
                  logging.StreamHandler()])


class BlackBox:
    """Tiny flight recorder: one line every few seconds, flushed at once, so that
    after a sudden power-off the last minutes before it are still on disk."""

    def __init__(self, every=5, max_bytes=2_000_000):
        self.path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "blackbox.csv")
        self.every, self.max_bytes, self.last = every, max_bytes, 0
        try:
            from clocks import ClockSampler
            self.clk = ClockSampler()
        except Exception:  # noqa: BLE001
            self.clk = None

    @staticmethod
    def _ac():
        class PS(ctypes.Structure):
            _fields_ = [("ac", ctypes.c_ubyte), ("flag", ctypes.c_ubyte), ("pct", ctypes.c_ubyte),
                        ("saver", ctypes.c_ubyte), ("life", ctypes.c_ulong), ("full", ctypes.c_ulong)]
        ps = PS()
        ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(ps))
        return ps.ac, ps.pct

    def record(self, st):
        now = time.time()
        if now - self.last < self.every or not st or not st.get("ok"):
            return
        self.last = now
        try:
            if os.path.exists(self.path) and os.path.getsize(self.path) > self.max_bytes:
                os.replace(self.path, self.path + ".1")
            new = not os.path.exists(self.path)
            ac, pct = self._ac()
            cpu_mhz = round(self.clk.cpu or 0) if self.clk else 0
            gpu_mhz = round(self.clk.gpu or 0) if self.clk else 0
            with open(self.path, "a") as f:
                if new:
                    f.write("time,cpu_c,gpu_c,cpu_duty,gpu_duty,cpu_rpm,gpu_rpm,cpu_mhz,gpu_mhz,ac,battery_pct,mode\n")
                f.write("%s,%s,%s,%s,%s,%s,%s,%d,%d,%d,%d,%s\n" % (
                    time.strftime("%Y-%m-%d %H:%M:%S"), st["cpu_temp"], st["gpu_temp"], st["cpu_duty"],
                    st["gpu_duty"], st["cpu_rpm"], st["gpu_rpm"], cpu_mhz, gpu_mhz, ac, pct, st["mode"]))
                f.flush()
                os.fsync(f.fileno())
        except Exception:  # noqa: BLE001
            pass


def start_watchdog(ctl, beat, limit=30):
    """If the control loop stops advancing, put the fans on firmware auto and relaunch."""
    import subprocess
    import sys
    import threading

    def run():
        while True:
            time.sleep(5)
            if time.time() - beat["t"] < limit:
                continue
            ctl.log.error("watchdog: control loop stalled for %ds, fans -> auto, restarting", limit)
            threading.Timer(10, lambda: os._exit(1)).start()      # never hang in here
            try:
                ctl.hw.set_auto()
            except Exception:  # noqa: BLE001
                pass
            exe = sys.executable
            script = os.path.join(HERE, "clevo_thermald.py")
            code = ("import time,subprocess;time.sleep(3);"
                    "subprocess.Popen([%r,%r],cwd=%r,creationflags=0x08000008)" % (exe, script, HERE))
            subprocess.Popen([exe, "-c", code], creationflags=0x08000008)
            os._exit(1)

    threading.Thread(target=run, daemon=True, name="watchdog").start()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="read and log only, never write")
    ap.add_argument("--seconds", type=int, default=0, help="stop after N seconds (0 = forever)")
    args = ap.parse_args()
    setup_logging()
    if not args.dry_run:
        _mutex = ctypes.windll.kernel32.CreateMutexW(None, False, DAEMON_MUTEX)
        if ctypes.windll.kernel32.GetLastError() == 183:
            return
    ctl = Controller(load_config(), dry_run=args.dry_run)
    cfg_mtime = os.path.getmtime(CONFIG_PATH) if os.path.exists(CONFIG_PATH) else 0
    stop = {"flag": False}

    def on_signal(*_):
        stop["flag"] = True

    for s in (signal.SIGINT, signal.SIGTERM, getattr(signal, "SIGBREAK", signal.SIGINT)):
        signal.signal(s, on_signal)
    ctl.log.info("started (dry_run=%s)", args.dry_run)
    if not args.dry_run:
        import threading
        kbc = ctl.cfg.get("keyboard") or {}
        if kbc.get("enabled"):
            try:
                ctl.hw.kb_set(*kbc["color"], kbc["level"])
                ctl.log.info("keyboard backlight restored")
            except Exception as e:  # noqa: BLE001
                ctl.log.warning("keyboard: %s", e)
        try:
            import zenstates_client
            threading.Thread(target=zenstates_client.apply_saved_at_start, args=(ctl.log,), daemon=True).start()
        except Exception as e:  # noqa: BLE001
            ctl.log.warning("zenstates: %s", e)
    t_end = time.time() + args.seconds if args.seconds else None
    beat = {"t": time.time()}
    if not args.dry_run:
        start_watchdog(ctl, beat)
    box = None if args.dry_run else BlackBox()
    kbfx = hl = None
    if not args.dry_run:
        from health import Health
        hl = Health()
        from kb_effects import KbEffects
        kbfx = KbEffects(ctl.hw, ctl.log)
    try:
        while not stop["flag"] and (t_end is None or time.time() < t_end):
            try:
                m = os.path.getmtime(CONFIG_PATH)
                if m != cfg_mtime:
                    new = load_config()
                    ctl.cfg.clear()
                    ctl.cfg.update(new)
                    cfg_mtime = m
                    ctl.log.info("config reloaded")
            except (OSError, ValueError):
                pass
            st = ctl.tick()
            beat["t"] = time.time()
            if box:
                box.record(st)
            if kbfx:
                kbfx.update(ctl.cfg, st)
            if hl:
                new = hl.update(st)
                if new and new != getattr(ctl, "_last_warn", None):
                    ctl.log.warning("health: %s", "; ".join(new))
                ctl._last_warn = new
            time.sleep(1)
    finally:
        ctl.shutdown()
        ctl.log.info("stopped")


if __name__ == "__main__":
    sys.exit(main())
