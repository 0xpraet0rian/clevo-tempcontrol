"""Client for the ZenStatesSrv service (Ryzen P-state / boost / C-state control).

We never touch the CPU or any kernel driver ourselves. The ZenStates service
(third_party/ZenStates, GPL-3.0, installed separately) owns the WinRing0 driver
and performs the MSR/SMU writes. This module only speaks its shared-memory
protocol (`Global\\ZenStates`, 64-bit registers + a NOTIFY handshake), the same
one the original ZenStates GUI uses.
"""
import ctypes
import ctypes.wintypes as wt
import time

K32 = ctypes.WinDLL("kernel32", use_last_error=True)
K32.OpenFileMappingW.restype = wt.HANDLE
K32.OpenFileMappingW.argtypes = [wt.DWORD, wt.BOOL, wt.LPCWSTR]
K32.MapViewOfFile.restype = ctypes.c_void_p
K32.MapViewOfFile.argtypes = [wt.HANDLE, wt.DWORD, wt.DWORD, wt.DWORD, ctypes.c_size_t]
K32.UnmapViewOfFile.argtypes = [ctypes.c_void_p]
K32.CloseHandle.argtypes = [wt.HANDLE]

FILE_MAP_RW = 0x0006                        # WRITE|READ (ALL_ACCESS is denied by the ACL)
MAP_NAME = "Global\\ZenStates"
VIEW_BYTES = 0x100                       # inside the page-rounded mapping

# registers
P0, P1, P2, PERF_BIAS, TEMP, PPT, TDC, EDC = 0, 1, 2, 3, 4, 5, 6, 7
SERVER_FLAGS, CLIENT_FLAGS, PING_PONG, NOTIFY, SERVER_VERSION = 8, 9, 10, 11, 12
SCALAR, SMU_VERSION, PSTATE_OC, CPU_TYPE, BOOST0, BOOST1 = 13, 14, 15, 16, 17, 18

# flags
F_AVAILABLE, F_SUPPORTED, F_RESET = 1 << 0, 1 << 1, 1 << 2
F_TRAY, F_APPLY_START, F_SAVED = 1 << 3, 1 << 4, 1 << 5
F_C6CORE, F_C6PKG, F_UNCLEAN, F_P80, F_CPB, F_OC = 1 << 6, 1 << 7, 1 << 8, 1 << 9, 1 << 10, 1 << 11

N_CLEAR, N_CLIENT_FLAGS, N_RESTORE, N_APPLY, N_SAVE, N_DONE = 0, 1, 2, 3, 4, 0x80
SERVICE_VERSION = 10                     # protocol version of ZenStates 0.8.0

CPU_NAMES = {0: "Unsupported", 1: "Debug", 2: "Summit Ridge", 3: "Threadripper",
             4: "Raven Ridge", 5: "Pinnacle Ridge", 6: "Picasso", 7: "Matisse",
             8: "Rome"}
MATISSE = 7
PERF_BIAS_NAMES = ["Auto", "None", "Cinebench R11.5", "Cinebench R15", "Geekbench 3"]

# Encoding limits (same as the upstream GUI)
FID_MIN, FID_MAX = 0x10, 0xFF
DIDS = [8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27, 28, 29, 30, 31, 32, 33, 34, 35, 36, 37, 38, 39, 40, 41, 42, 43, 44]
VID_MAX = 0xA9


class ZenError(Exception):
    pass


def ratio(fid, did):
    """Multiplier x100 MHz... returns frequency in MHz."""
    return 25.0 * fid / (did * 12.5) * 100.0 if did else 0.0


def pstate_fields(v):
    return v & 0xFF, (v >> 8) & 0x3F, (v >> 14) & 0xFF      # fid, did, vid


def vid_to_volt(vid):
    return 1.55 - vid * 0.00625


def volt_to_vid(v):
    return max(0, min(VID_MAX, round((1.55 - v) / 0.00625)))


def freq_mhz(v):
    fid, did, _ = pstate_fields(v)
    return 200.0 * fid / did if did else 0.0              # 25MHz*FID/(DID/8)


def make_boost(prev, fid, did):
    return (prev & 0xFFFFFFFFFFFF0000) | (did << 8) | fid


def make_oc(prev, fid, did, vid):
    return (prev & 0xFFFFFFFFFFC00000) | (vid << 14) | (did << 8) | fid


class ZenClient:
    def __init__(self):
        self.h = K32.OpenFileMappingW(FILE_MAP_RW, False, MAP_NAME)
        if not self.h:
            raise ZenError("ZenStates service not found (is ZenStatesSrv running?)")
        self.p = K32.MapViewOfFile(self.h, FILE_MAP_RW, 0, 0, VIEW_BYTES)
        if not self.p:
            K32.CloseHandle(self.h)
            raise ZenError("cannot map ZenStates shared memory")
        self.regs = (ctypes.c_uint64 * (VIEW_BYTES // 8)).from_address(self.p)

    def close(self):
        if self.p:
            K32.UnmapViewOfFile(self.p)
            self.p = None
        if self.h:
            K32.CloseHandle(self.h)
            self.h = None

    def r(self, i):
        return int(self.regs[i])

    def w(self, i, v):
        self.regs[i] = v & 0xFFFFFFFFFFFFFFFF

    def snapshot(self):
        r = self.r
        fl = r(SERVER_FLAGS)
        smu = r(SMU_VERSION)
        return {
            "version": r(SERVER_VERSION),
            "available": bool(fl & F_AVAILABLE), "supported": bool(fl & F_SUPPORTED),
            "unclean": bool(fl & F_UNCLEAN), "saved": bool(fl & F_SAVED),
            "apply_start": bool(fl & F_APPLY_START),
            "c6core": bool(fl & F_C6CORE), "c6pkg": bool(fl & F_C6PKG),
            "cpb": bool(fl & F_CPB), "oc": bool(fl & F_OC),
            "cpu_type": r(CPU_TYPE),
            "smu": "%02d.%02d.%02d" % ((smu >> 16) & 255, (smu >> 8) & 255, smu & 255),
            "temp": r(TEMP), "scalar": r(SCALAR), "perf_bias": r(PERF_BIAS),
            "ppt": r(PPT), "tdc": r(TDC), "edc": r(EDC),
            "p": [r(P0), r(P1), r(P2)],
            "boost": [r(BOOST0), r(BOOST1)],
            "oc_state": r(PSTATE_OC),
            "ping": r(PING_PONG), "notify": r(NOTIFY),
        }

    def keepalive(self):
        """The service clears PING_PONG each second; clients answer with 1."""
        if self.r(PING_PONG) == 0:
            self.w(PING_PONG, 1)

    def _command(self, cmd, timeout=6.0):
        if self.r(NOTIFY) not in (N_CLEAR, N_DONE):
            raise ZenError("service busy")
        self.w(NOTIFY, cmd)
        t0 = time.time()
        while time.time() - t0 < timeout:
            self.keepalive()
            if self.r(NOTIFY) == N_DONE:
                self.w(NOTIFY, N_CLEAR)
                return
            time.sleep(0.1)
        raise ZenError("service did not answer (timeout)")

    def apply(self, *, c6core, c6pkg, cpb, oc, apply_start, scalar, perf_bias,
              p2=None, boost0=None, boost1=None, oc_state=None):
        """Write the requested state and ask the service to apply it."""
        s = self.snapshot()
        if s["version"] != SERVICE_VERSION or not s["available"] or not s["supported"]:
            raise ZenError("service version/CPU not supported")
        if not (1 <= scalar <= 10):
            raise ZenError("scalar must be 1..10")
        if not (0 <= perf_bias <= 4):
            raise ZenError("bad performance bias")
        flags = 0
        if apply_start: flags |= F_APPLY_START
        if c6core: flags |= F_C6CORE
        if c6pkg: flags |= F_C6PKG
        if cpb: flags |= F_CPB
        if oc: flags |= F_OC
        if p2 is not None: self.w(P2, p2)
        if boost0 is not None: self.w(BOOST0, boost0)
        if boost1 is not None: self.w(BOOST1, boost1)
        if oc_state is not None: self.w(PSTATE_OC, oc_state)
        self.w(SCALAR, scalar)
        self.w(PERF_BIAS, perf_bias)
        self.w(CLIENT_FLAGS, flags)
        self._command(N_CLIENT_FLAGS)

    def save(self):
        self._command(N_SAVE)

    def restore_defaults(self):
        self._command(N_RESTORE)


def apply_saved_at_start(log, wait_s=180):
    """Called by the daemon at logon. The service itself never applies settings
    at boot (the original ZenStates GUI does that); this takes over that job.

    Skipped when the service has no saved settings, the user did not enable
    'apply at start', or the last shutdown was unclean while a manual
    overclock is stored (same safety rule as upstream)."""
    t0 = time.time()
    zc = None
    while time.time() - t0 < wait_s:
        try:
            zc = ZenClient()
            break
        except ZenError:
            time.sleep(5)
    if zc is None:
        log.info("zenstates: service not found, nothing applied")
        return
    try:
        time.sleep(3)
        s = zc.snapshot()
        if s["version"] != SERVICE_VERSION or not s["available"] or not s["supported"]:
            log.info("zenstates: unsupported service/CPU, nothing applied")
        elif not s["apply_start"]:
            log.info("zenstates: 'apply at start' is off")
        elif s["notify"] not in (N_CLEAR, N_DONE):
            log.info("zenstates: service busy, nothing applied")
        elif s["unclean"] and s["oc"]:
            log.warning("zenstates: unclean shutdown with manual overclock stored, NOT applying")
        else:
            zc._command(N_APPLY)
            s = zc.snapshot()
            log.info("zenstates: applied saved settings (boost %d/%d MHz, CPB %s)",
                     freq_mhz(s["boost"][0]), freq_mhz(s["boost"][1]), s["cpb"])
    except Exception as e:  # noqa: BLE001
        log.warning("zenstates: apply failed: %s", e)
    finally:
        zc.close()


# CPU profiles: (key, label, single-core MHz limit, all-core MHz limit).
# From measurements on a 3900X in an NH57ADY: the all-core limit drives both
# heat and speed, 3800 single-core stays.
CPU_PROFILES = [("silent", "Silent", 3800, 3000),
                ("balanced", "Balanced", 3800, 3400),
                ("performance", "Performance", 3800, 3800)]


def mhz_to_fid_did(mhz):
    return int(round(mhz / 25.0)), 8          # DID 8 => 25 MHz per FID step


def current_profile(snap):
    single, allc = round(freq_mhz(snap["boost"][0])), round(freq_mhz(snap["boost"][1]))
    for key, _, s, a in CPU_PROFILES:
        if abs(single - s) <= 12 and abs(allc - a) <= 12:
            return key
    return None


def apply_profile(zc, key, persist=True):
    prof = next((p for p in CPU_PROFILES if p[0] == key), None)
    if prof is None:
        raise ZenError("unknown profile")
    _, _, single, allc = prof
    b = zc.snapshot()
    if b["oc"]:
        raise ZenError("manual overclock is on: profiles only work in the automatic mode")
    fs, ds = mhz_to_fid_did(single)
    fa, da = mhz_to_fid_did(allc)
    zc.apply(c6core=b["c6core"], c6pkg=b["c6pkg"], cpb=b["cpb"], oc=False,
             apply_start=True if persist else b["apply_start"], scalar=b["scalar"],
             perf_bias=b["perf_bias"], p2=b["p"][2],
             boost0=make_boost(b["boost"][0], fs, ds), boost1=make_boost(b["boost"][1], fa, da))
    if persist:
        zc.save()
