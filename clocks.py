"""Live CPU / GPU clock sampling (no admin, no extra drivers).

CPU: Windows performance counters (Processor Frequency x % Processor Utility).
GPU: nvidia-smi, if present.
"""
import ctypes
import subprocess
import threading
import time

pdh = ctypes.WinDLL("pdh")


class _Val(ctypes.Structure):
    _fields_ = [("status", ctypes.c_ulong), ("pad", ctypes.c_ulong), ("d", ctypes.c_double)]


class ClockSampler:
    def __init__(self):
        self.cpu = None          # MHz, effective: requested clock x utility (like HWiNFO "effective")
        self.cpu_req = None      # MHz, requested P-state clock as Windows reports it
        self.gpu = None
        self.stats = {"cpu": [None, None], "gpu": [None, None]}   # session min / max
        self._stop = False
        threading.Thread(target=self._run, daemon=True).start()

    def _open(self):
        q = ctypes.c_void_p()
        if pdh.PdhOpenQueryW(None, 0, ctypes.byref(q)):
            return None, None, None
        hs = []
        for path in (r"\Processor Information(_Total)\Processor Frequency",
                     r"\Processor Information(_Total)\% Processor Utility"):
            h = ctypes.c_void_p()
            if pdh.PdhAddEnglishCounterW(q, path, 0, ctypes.byref(h)):
                return None, None, None
            hs.append(h)
        pdh.PdhCollectQueryData(q)
        return q, hs[0], hs[1]

    def _val(self, h):
        v = _Val()
        if pdh.PdhGetFormattedCounterValue(h, 0x200, None, ctypes.byref(v)) or v.status:   # PDH_FMT_DOUBLE
            return None
        return v.d

    def _gpu(self):
        try:
            out = subprocess.run(["nvidia-smi", "--query-gpu=clocks.gr", "--format=csv,noheader,nounits"],
                                 capture_output=True, text=True, timeout=3,
                                 creationflags=0x08000000).stdout.strip().splitlines()
            return float(out[0])
        except Exception:  # noqa: BLE001
            return None

    def _note(self, key, v):
        lo, hi = self.stats[key]
        self.stats[key] = [v if lo is None else min(lo, v), v if hi is None else max(hi, v)]

    def _run(self):
        q, hf, hp = self._open()
        gpu_ok = True
        while not self._stop:
            if q is not None:
                pdh.PdhCollectQueryData(q)
                f, u = self._val(hf), self._val(hp)
                if f and u is not None:
                    self.cpu_req = f
                    self.cpu = f * min(max(u, 0.0), 100.0) / 100.0
                    self._note("cpu", self.cpu)
            if gpu_ok:
                g = self._gpu()
                if g is None:
                    gpu_ok = False
                else:
                    self.gpu = g
                    self._note("gpu", g)
            time.sleep(1)
