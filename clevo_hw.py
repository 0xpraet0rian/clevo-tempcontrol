import ctypes
import os

DLL_CANDIDATES = [
    os.environ.get("CC30_DCHU_PATH", ""),
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor", "InsydeDCHU.dll"),
    r"C:\Program Files (x86)\ControlCenter\DCHU\InsydeDCHU.dll",
    r"C:\Program Files (x86)\ControlCenter\InsydeDCHU.dll",
]

OFF_RPM = {"cpu": 2, "gpu1": 4, "gpu2": 6}
OFF_DUTY = {"cpu": 0x10, "gpu1": 0x13, "gpu2": 0x16}
OFF_TEMP = {"cpu": 0x12, "gpu1": 0x15, "gpu2": 0x18}


def rpm_from_raw(raw):
    if raw <= 0:
        return 0
    return int(((60 / (0.00005565217391304348 * raw)) * 2) + 0.5)


class Dchu:
    def __init__(self, path=None):
        path = path or next((p for p in DLL_CANDIDATES if p and os.path.exists(p)), None)
        if not path:
            raise FileNotFoundError("InsydeDCHU.dll not found")
        self.path = path
        self.lib = ctypes.WinDLL(path)
        self.lib.GetDCHU_Data_Buffer.argtypes = [ctypes.c_int, ctypes.c_char_p]
        self.lib.GetDCHU_Data_Buffer.restype = ctypes.c_int
        self.lib.GetDCHU_Data_Integer.argtypes = [ctypes.c_int, ctypes.POINTER(ctypes.c_int)]
        self.lib.GetDCHU_Data_Integer.restype = ctypes.c_int
        self.lib.SetDCHU_Data.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int]
        self.lib.SetDCHU_Data.restype = ctypes.c_int

    def get_buffer(self, command, size=0x100):
        # The vendor DLL writes one byte past the 0x100 bytes it reports (a NUL terminator), which
        # corrupted the Python heap and crashed the process at random. Over-allocate; return `size` bytes.
        buf = ctypes.create_string_buffer(size + 0x1000)
        rc = self.lib.GetDCHU_Data_Buffer(command, buf)
        return rc, bytes(buf.raw[:size])

    def _set(self, command, dword):
        payload = int(dword & 0xFFFFFFFF).to_bytes(4, "little")
        return self.lib.SetDCHU_Data(command, payload, 4)

    def set_duty(self, cpu, gpu1, gpu2=None, ch4=None):
        gpu2 = gpu1 if gpu2 is None else gpu2
        ch4 = gpu2 if ch4 is None else ch4
        vals = [max(0, min(255, int(v))) for v in (cpu, gpu1, gpu2, ch4)]
        return self._set(0x68, int.from_bytes(bytes(vals), "little"))

    def set_auto(self, mask=0x0F):
        return self._set(0x69, mask)

    # --- keyboard backlight (WMBB command 0x67; encodings as in clevo-xsm-wmi / TUXEDO)
    KB_CMD = 0x67

    def kb_off(self):
        return self._set(self.KB_CMD, 0xE003F001)

    def kb_set(self, r, g, b, level):
        """Whole keyboard one colour; level 0..10 (0 = off)."""
        if level <= 0:
            return self.kb_off()
        clamp = lambda v: max(0, min(255, int(v)))
        r, g, b = clamp(r), clamp(g), clamp(b)
        raw = max(1, min(255, round(255 * min(level, 10) / 10)))
        self._set(self.KB_CMD, 0xE007F001)          # on
        self._set(self.KB_CMD, 0x10000000)          # full-colour mode
        v = (b << 16) | (r << 8) | g
        for zone in (0xF0000000, 0xF1000000, 0xF2000000):
            self._set(self.KB_CMD, zone | v)
        return self._set(self.KB_CMD, 0xF4000000 | raw)

    def kb_level(self, level):
        raw = max(1, min(255, round(255 * max(1, min(level, 10)) / 10)))
        return self._set(self.KB_CMD, 0xF4000000 | raw)

    def telemetry(self):
        rc, d = self.get_buffer(12)
        out = {"rc": rc}
        for k in OFF_RPM:
            raw = (d[OFF_RPM[k]] << 8) | d[OFF_RPM[k] + 1]
            out[k] = {
                "rpm": rpm_from_raw(raw),
                "duty": d[OFF_DUTY[k]],
                "temp": d[OFF_TEMP[k]],
            }
        return out, d
