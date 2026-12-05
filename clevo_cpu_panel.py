"""CPU / Ryzen window: ZenStates-style controls, executed by the ZenStates service."""
import threading
import tkinter as tk
from tkinter import messagebox

import customtkinter as ctk

import zenstates_client as zs

BG, CARD = "#16171b", "#23252b"
ACCENT, MUTED, WARN = "#4cc2ff", "#9aa0aa", "#ff6b6b"
FONT = "Segoe UI"
VOLT_MIN, VOLT_MAX = 0.80, 1.40          # our own cap for manual overclock voltage


class FreqRow:
    """FID / DID entry pair with a live MHz readout."""

    def __init__(self, parent, row, title, hint=""):
        ctk.CTkLabel(parent, text=title, font=(FONT, 12)).grid(row=row, column=0, sticky="w", padx=(16, 8), pady=4)
        self.fid = ctk.CTkEntry(parent, width=62, height=26, font=(FONT, 12), justify="center")
        self.did = ctk.CTkEntry(parent, width=52, height=26, font=(FONT, 12), justify="center")
        self.mhz = ctk.CTkLabel(parent, text="", font=(FONT, 12, "bold"), text_color=ACCENT, width=90, anchor="w")
        self.fid.grid(row=row, column=1, padx=4)
        self.did.grid(row=row, column=2, padx=4)
        self.mhz.grid(row=row, column=3, padx=(8, 4), sticky="w")
        if hint:
            ctk.CTkLabel(parent, text=hint, font=(FONT, 10), text_color=MUTED).grid(row=row, column=4, sticky="w", padx=6)
        for e in (self.fid, self.did):
            e.bind("<KeyRelease>", lambda _e: self.update_mhz())

    def set(self, value):
        fid, did, _ = zs.pstate_fields(value)
        for e, v in ((self.fid, fid), (self.did, did)):
            e.delete(0, "end")
            e.insert(0, str(v))
        self.update_mhz()

    def read(self):
        try:
            fid, did = int(self.fid.get()), int(self.did.get())
        except ValueError:
            raise zs.ZenError("FID and DID must be whole numbers")
        if not (zs.FID_MIN <= fid <= zs.FID_MAX):
            raise zs.ZenError("FID must be %d..%d" % (zs.FID_MIN, zs.FID_MAX))
        if did not in zs.DIDS:
            raise zs.ZenError("DID must be %d..%d" % (zs.DIDS[0], zs.DIDS[-1]))
        mult = 25.0 * fid / (did * 12.5)
        if not (5.5 <= mult <= 70):
            raise zs.ZenError("multiplier %.2f is outside 5.5..70" % mult)
        return fid, did

    def update_mhz(self):
        try:
            fid, did = int(self.fid.get()), int(self.did.get())
            self.mhz.configure(text="%d MHz" % round(200.0 * fid / did))
        except (ValueError, ZeroDivisionError):
            self.mhz.configure(text="-")


class CpuPanel(ctk.CTkToplevel):
    def __init__(self, master):
        super().__init__(master)
        self.title("CPU / Ryzen (ZenStates)")
        self.configure(fg_color=BG)
        self.resizable(False, False)
        self.zc = None
        self.supported = False
        self._alive = True
        self.protocol("WM_DELETE_WINDOW", self.close)

        self.head = ctk.CTkLabel(self, text="", font=(FONT, 13, "bold"), anchor="w", justify="left")
        self.head.pack(fill="x", padx=18, pady=(12, 2))
        self.sub = ctk.CTkLabel(self, text="", font=(FONT, 11), text_color=MUTED, anchor="w", wraplength=560, justify="left")
        self.sub.pack(fill="x", padx=18, pady=(0, 6))

        pf = ctk.CTkFrame(self, fg_color=CARD, corner_radius=14)
        pf.pack(fill="x", padx=14, pady=5)
        ctk.CTkLabel(pf, text="CPU profile", font=(FONT, 13, "bold")).pack(side="left", padx=(16, 12), pady=12)
        self.prof_seg = ctk.CTkSegmentedButton(pf, values=[l for _, l, _, _ in zs.CPU_PROFILES],
                                               command=self.on_profile, font=(FONT, 12), height=30)
        self.prof_seg.pack(side="left", fill="x", expand=True, padx=(0, 16), pady=12)
        self.prof_hint = ctk.CTkLabel(self, text="", font=(FONT, 11), text_color=MUTED, anchor="w", wraplength=560, justify="left")
        self.prof_hint.pack(fill="x", padx=20)

        freq = ctk.CTkFrame(self, fg_color=CARD, corner_radius=14)
        freq.pack(fill="x", padx=14, pady=5)
        ctk.CTkLabel(freq, text="Frequency (Zen 2)", font=(FONT, 13, "bold")).grid(row=0, column=0, columnspan=5, sticky="w", padx=16, pady=(10, 4))
        for c, t in ((1, "FID"), (2, "DID")):
            ctk.CTkLabel(freq, text=t, font=(FONT, 10), text_color=MUTED).grid(row=1, column=c)
        self.r_single = FreqRow(freq, 2, "Max boost, single core", "")
        self.r_all = FreqRow(freq, 3, "Max boost, all cores", "")
        self.r_idle = FreqRow(freq, 4, "Idle frequency (P2)", "")
        ctk.CTkLabel(freq, text="MHz = 200 × FID / DID. Boost values are capped by the CPU's own limits (temperature, PPT/TDC/EDC).",
                     font=(FONT, 10), text_color=MUTED).grid(row=5, column=0, columnspan=5, sticky="w", padx=16, pady=(2, 10))

        oc = ctk.CTkFrame(self, fg_color=CARD, corner_radius=14)
        oc.pack(fill="x", padx=14, pady=5)
        top = ctk.CTkFrame(oc, fg_color="transparent")
        top.grid(row=0, column=0, columnspan=5, sticky="ew", padx=16, pady=(10, 2))
        self.oc_sw = ctk.CTkSwitch(top, text="Manual overclock (all cores, fixed)", font=(FONT, 13, "bold"))
        self.oc_sw.pack(side="left")
        ctk.CTkLabel(oc, text="Voltage (V)", font=(FONT, 10), text_color=MUTED).grid(row=1, column=4)
        self.r_oc = FreqRow(oc, 2, "All-core P-state", "")
        self.oc_volt = ctk.CTkEntry(oc, width=62, height=26, font=(FONT, 12), justify="center")
        self.oc_volt.grid(row=2, column=4, padx=4)
        ctk.CTkLabel(oc, text="Disables boost control. A bad frequency/voltage can crash the system or damage the CPU "
                              "(voltage capped at %.2f V here)." % VOLT_MAX,
                     font=(FONT, 10), text_color=WARN, wraplength=540, justify="left").grid(row=3, column=0, columnspan=5, sticky="w", padx=16, pady=(2, 10))

        misc = ctk.CTkFrame(self, fg_color=CARD, corner_radius=14)
        misc.pack(fill="x", padx=14, pady=5)
        misc.grid_columnconfigure((0, 1), weight=1, uniform="m")
        self.cpb = ctk.CTkSwitch(misc, text="Core Performance Boost", font=(FONT, 12))
        self.c6c = ctk.CTkSwitch(misc, text="C6 state (core)", font=(FONT, 12))
        self.c6p = ctk.CTkSwitch(misc, text="C6 state (package)", font=(FONT, 12))
        self.aps = ctk.CTkSwitch(misc, text="Apply saved settings at start", font=(FONT, 12))
        self.cpb.grid(row=0, column=0, sticky="w", padx=16, pady=(10, 4))
        self.c6c.grid(row=0, column=1, sticky="w", padx=16, pady=(10, 4))
        self.c6p.grid(row=1, column=0, sticky="w", padx=16, pady=4)
        self.aps.grid(row=1, column=1, sticky="w", padx=16, pady=4)
        ctk.CTkLabel(misc, text="Performance bias", font=(FONT, 12)).grid(row=2, column=0, sticky="w", padx=16, pady=(6, 4))
        self.bias = ctk.CTkOptionMenu(misc, values=zs.PERF_BIAS_NAMES, width=170, height=26, font=(FONT, 12))
        self.bias.grid(row=2, column=1, sticky="w", padx=16, pady=(6, 4))
        self.sc_lbl = ctk.CTkLabel(misc, text="", font=(FONT, 12))
        self.sc_lbl.grid(row=3, column=0, sticky="w", padx=16, pady=(4, 10))
        self.scalar = ctk.CTkSlider(misc, from_=1, to=10, number_of_steps=9, command=self._scalar_changed)
        self.scalar.grid(row=3, column=1, sticky="ew", padx=16, pady=(4, 10))

        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.pack(fill="x", padx=14, pady=(6, 12))
        self.btn_apply = ctk.CTkButton(bar, text="Apply", width=110, command=self.on_apply)
        self.btn_save = ctk.CTkButton(bar, text="Save", width=90, fg_color="#33363f", hover_color="#454955", command=self.on_save)
        self.btn_def = ctk.CTkButton(bar, text="Defaults", width=90, fg_color="#33363f", hover_color="#454955", command=self.on_defaults)
        self.btn_rel = ctk.CTkButton(bar, text="Reload", width=90, fg_color="#33363f", hover_color="#454955", command=self.load)
        for b in (self.btn_apply, self.btn_save, self.btn_def, self.btn_rel):
            b.pack(side="left", padx=(0, 8))
        self.msg = ctk.CTkLabel(bar, text="", font=(FONT, 11), text_color=MUTED)
        self.msg.pack(side="left", padx=8)

        self.connect()
        self.load()
        self.poll()

    # ---- service connection
    def connect(self):
        try:
            self.zc = zs.ZenClient()
        except zs.ZenError as e:
            self.zc = None
            self.head.configure(text="ZenStates service not available")
            self.sub.configure(text=str(e) + ". Install the ZenStates service from third_party/ZenStates "
                                              "(needs the WinRing0 driver) and start 'ZenStatesSrv'.")
            self._enable(False)

    def _enable(self, on):
        for b in (self.btn_apply, self.btn_save, self.btn_def, self.btn_rel):
            b.configure(state="normal" if on else "disabled")

    def load(self):
        if not self.zc:
            self.connect()
            if not self.zc:
                return
        s = self.zc.snapshot()
        self.supported = s["version"] == zs.SERVICE_VERSION and s["available"] and s["supported"]
        name = zs.CPU_NAMES.get(s["cpu_type"], "?")
        self.head.configure(text="Ryzen %s  ·  SMU %s" % (name, s["smu"]))
        zen2 = s["cpu_type"] >= zs.MATISSE
        if not self.supported:
            self.sub.configure(text="Service version mismatch or unsupported CPU: controls disabled.")
        self._enable(self.supported)
        self.r_single.set(s["boost"][0])
        self.r_all.set(s["boost"][1])
        self.r_idle.set(s["p"][2])
        self.r_oc.set(s["oc_state"])
        self.oc_volt.delete(0, "end")
        self.oc_volt.insert(0, "%.3f" % zs.vid_to_volt(zs.pstate_fields(s["oc_state"])[2]))
        for sw, on in ((self.oc_sw, s["oc"]), (self.cpb, s["cpb"]), (self.c6c, s["c6core"]),
                       (self.c6p, s["c6pkg"]), (self.aps, s["apply_start"])):
            sw.select() if on else sw.deselect()
        self.bias.set(zs.PERF_BIAS_NAMES[min(s["perf_bias"], 4)])
        self.scalar.set(max(1, min(10, s["scalar"])))
        self._scalar_changed(self.scalar.get())
        if not zen2:
            self.sub.configure(text="Boost-frequency controls need a Zen 2 CPU; they are ignored on this one.")
        elif self.supported:
            self.sub.configure(text="Changes are executed by the ZenStates service (kernel driver). "
                                    "Apply = now, Save = keep across reboots (with 'apply at start').")
        self.msg.configure(text="")
        self._sync_profile()

    def _scalar_changed(self, v):
        self.sc_lbl.configure(text="Precision Boost scalar: %dx" % round(v))

    def poll(self):
        if not self._alive:
            return
        if self.zc:
            try:
                self.zc.keepalive()
            except Exception:
                pass
        self.after(1000, self.poll)

    # ---- actions
    def _collect(self):
        s = self.zc.snapshot()
        oc = bool(self.oc_sw.get())
        kw = dict(c6core=bool(self.c6c.get()), c6pkg=bool(self.c6p.get()), cpb=bool(self.cpb.get()),
                  oc=oc, apply_start=bool(self.aps.get()), scalar=round(self.scalar.get()),
                  perf_bias=zs.PERF_BIAS_NAMES.index(self.bias.get()))
        if s["cpu_type"] >= zs.MATISSE:
            f, d = self.r_single.read()
            kw["boost0"] = zs.make_boost(s["boost"][0], f, d)
            f, d = self.r_all.read()
            kw["boost1"] = zs.make_boost(s["boost"][1], f, d)
            f, d = self.r_idle.read()
            kw["p2"] = zs.make_boost(s["p"][2], f, d)
        if oc:
            f, d = self.r_oc.read()
            try:
                volt = float(self.oc_volt.get().replace(",", "."))
            except ValueError:
                raise zs.ZenError("voltage must be a number")
            if not (VOLT_MIN <= volt <= VOLT_MAX):
                raise zs.ZenError("voltage must be %.2f..%.2f V" % (VOLT_MIN, VOLT_MAX))
            kw["oc_state"] = zs.make_oc(s["oc_state"], f, d, zs.volt_to_vid(volt))
        return kw

    def on_apply(self):
        try:
            kw = self._collect()
        except zs.ZenError as e:
            self.msg.configure(text=str(e), text_color=WARN)
            return
        warn = ""
        if kw["oc"]:
            warn = "\n\nManual overclock is ON: fixed frequency and voltage on all cores."
        if not messagebox.askokcancel(
                "Apply CPU settings",
                "This changes live CPU behaviour (frequencies, boost, C-states)." + warn +
                "\n\nUnstable values can freeze or crash Windows. Continue?", parent=self):
            return
        self._run(lambda: self.zc.apply(**kw), "Applied")

    def on_profile(self, label):
        key = next(k for k, l, _, _ in zs.CPU_PROFILES if l == label)
        _, _, single, allc = next(p for p in zs.CPU_PROFILES if p[0] == key)
        if not messagebox.askokcancel(
                "CPU profile", "Apply '%s' (single core %d MHz, all cores %d MHz) now and keep it across reboots?"
                % (label, single, allc), parent=self):
            self._sync_profile()
            return
        self._run(lambda: zs.apply_profile(self.zc, key), "Profile '%s' applied and saved" % label, reload=True)

    def _sync_profile(self):
        key = zs.current_profile(self.zc.snapshot()) if self.zc else None
        if key:
            self.prof_seg.set(next(l for k, l, _, _ in zs.CPU_PROFILES if k == key))
            self.prof_hint.configure(text="Silent 3.0 GHz all-core is the coolest, Performance 3.8 GHz the fastest "
                                          "(in our tests about 20% faster and ~10 °C hotter under full load).")
        else:
            self.prof_seg.set("")
            self.prof_hint.configure(text="Custom values are set below (no profile matches).")

    def on_save(self):
        self._run(self.zc.save, "Saved (use 'apply at start' to restore at boot)")

    def on_defaults(self):
        if not messagebox.askokcancel("Defaults", "Reload the service's stored default values into the fields "
                                                  "(nothing is applied until you press Apply)?", parent=self):
            return
        self._run(self.zc.restore_defaults, "Defaults restored", reload=True)

    def _run(self, fn, ok, reload=False):
        self.msg.configure(text="Working...", text_color=MUTED)
        self._enable(False)

        def work():
            try:
                fn()
                err = None
            except Exception as e:  # noqa: BLE001
                err = str(e)
            self.after(0, lambda: self._done(err, ok, reload))
        threading.Thread(target=work, daemon=True).start()

    def _done(self, err, ok, reload):
        if not self._alive:
            return
        self._enable(self.supported)
        if err:
            self.msg.configure(text=err, text_color=WARN)
        else:
            if reload:
                self.load()
            self.msg.configure(text=ok, text_color=ACCENT)

    def close(self):
        self._alive = False
        if self.zc:
            self.zc.close()
            self.zc = None
        self.destroy()
