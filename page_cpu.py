"""CPU page: ZenStates-style controls, executed by the ZenStatesSrv service."""
import threading
from tkinter import messagebox

import customtkinter as ctk

import zenstates_client as zs
from ui_theme import (ACCENT, CRITICAL, FONT, MUTED, RAISED, TEXT, WARNING, BORDER, button, card, h1, label,
                      segmented, switch)

VOLT_MIN, VOLT_MAX = 0.80, 1.40          # our own cap for manual overclock voltage


def entry(parent, width=62):
    return ctk.CTkEntry(parent, width=width, height=30, font=(FONT, 12), justify="center",
                        fg_color=RAISED, border_color=BORDER, text_color=TEXT, corner_radius=8)


class FreqRow:
    """FID / DID entry pair with a live MHz readout."""

    def __init__(self, parent, row, title):
        label(parent, title, 13, TEXT).grid(row=row, column=0, sticky="w", padx=(20, 12), pady=6)
        self.fid, self.did = entry(parent), entry(parent, 54)
        self.mhz = label(parent, "", 13, ACCENT, bold=True, width=92)
        self.fid.grid(row=row, column=1, padx=4)
        self.did.grid(row=row, column=2, padx=4)
        self.mhz.grid(row=row, column=3, padx=(10, 4), sticky="w")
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


class CpuPage(ctk.CTkFrame):
    def __init__(self, parent, app):
        super().__init__(parent, fg_color="transparent")
        self.zc = None
        self.supported = False
        self._alive = True

        head = ctk.CTkFrame(self, fg_color="transparent")
        head.pack(fill="x", pady=(0, 4))
        h1(head, "CPU").pack(side="left")
        self.head = label(head, "", 13, MUTED)
        self.head.pack(side="right")
        self.sub = label(self, "", 12, MUTED, wraplength=760, justify="left")
        self.sub.pack(fill="x", pady=(0, 10))

        body = ctk.CTkScrollableFrame(self, fg_color="transparent", scrollbar_button_color=RAISED,
                                      scrollbar_button_hover_color=BORDER)
        body.pack(fill="both", expand=True)
        body._parent_canvas.configure(highlightthickness=0)

        pf = card(body)
        pf.pack(fill="x", pady=(0, 12))
        label(pf, "Profile", 14, TEXT, bold=True).pack(anchor="w", padx=20, pady=(16, 8))
        self.prof_seg = segmented(pf, [l for _, l, _, _ in zs.CPU_PROFILES], self.on_profile)
        self.prof_seg.pack(fill="x", padx=20)
        self.prof_hint = label(pf, "", 12, MUTED, wraplength=720, justify="left")
        self.prof_hint.pack(anchor="w", padx=20, pady=(8, 16))

        freq = card(body)
        freq.pack(fill="x", pady=(0, 12))
        label(freq, "Frequency limits", 14, TEXT, bold=True).grid(row=0, column=0, columnspan=4, sticky="w", padx=20, pady=(16, 4))
        label(freq, "FID", 11, MUTED).grid(row=1, column=1)
        label(freq, "DID", 11, MUTED).grid(row=1, column=2)
        self.r_single = FreqRow(freq, 2, "Max boost, single core")
        self.r_all = FreqRow(freq, 3, "Max boost, all cores")
        self.r_idle = FreqRow(freq, 4, "Idle frequency (P2)")
        label(freq, "MHz = 200 × FID / DID. The CPU still obeys its own temperature and power limits.", 11, MUTED
              ).grid(row=5, column=0, columnspan=4, sticky="w", padx=20, pady=(4, 16))

        misc = card(body)
        misc.pack(fill="x", pady=(0, 12))
        misc.grid_columnconfigure((0, 1), weight=1, uniform="m")
        label(misc, "Power & states", 14, TEXT, bold=True).grid(row=0, column=0, columnspan=2, sticky="w", padx=20, pady=(16, 8))
        self.cpb = switch(misc, "Core Performance Boost")
        self.c6c = switch(misc, "C6 state (core)")
        self.c6p = switch(misc, "C6 state (package)")
        self.aps = switch(misc, "Apply saved settings at logon")
        for sw, (r, c) in ((self.cpb, (1, 0)), (self.c6c, (1, 1)), (self.c6p, (2, 0)), (self.aps, (2, 1))):
            sw.grid(row=r, column=c, sticky="w", padx=20, pady=6)
        label(misc, "Performance bias", 13, TEXT).grid(row=3, column=0, sticky="w", padx=20, pady=(10, 6))
        self.bias = ctk.CTkOptionMenu(misc, values=zs.PERF_BIAS_NAMES, width=190, height=30, font=(FONT, 12),
                                      fg_color=RAISED, button_color=RAISED, button_hover_color=BORDER, corner_radius=8)
        self.bias.grid(row=3, column=1, sticky="w", padx=20, pady=(10, 6))
        self.sc_lbl = label(misc, "", 13, TEXT)
        self.sc_lbl.grid(row=4, column=0, sticky="w", padx=20, pady=(6, 16))
        self.scalar = ctk.CTkSlider(misc, from_=1, to=10, number_of_steps=9, command=self._scalar_changed,
                                    progress_color=ACCENT, button_color="#e6e6e6", fg_color="#3a3a3f")
        self.scalar.grid(row=4, column=1, sticky="ew", padx=20, pady=(6, 16))

        adv = card(body)
        adv.pack(fill="x", pady=(0, 12))
        top = ctk.CTkFrame(adv, fg_color="transparent")
        top.pack(fill="x", padx=20, pady=(16, 8))
        label(top, "Manual overclock", 14, TEXT, bold=True).pack(side="left")
        self.oc_sw = switch(top, "")
        self.oc_sw.pack(side="right")
        self.oc_grid = ctk.CTkFrame(adv, fg_color="transparent")
        self.oc_grid.pack(fill="x")
        label(self.oc_grid, "FID", 11, MUTED).grid(row=0, column=1)
        label(self.oc_grid, "DID", 11, MUTED).grid(row=0, column=2)
        label(self.oc_grid, "Volts", 11, MUTED).grid(row=0, column=4)
        self.r_oc = FreqRow(self.oc_grid, 1, "All-core fixed P-state")
        self.oc_volt = entry(self.oc_grid)
        self.oc_volt.grid(row=1, column=4, padx=4)
        ctk.CTkLabel(adv, text="⚠  Fixed frequency and voltage on all cores, boost control off. A bad value can crash "
                               "Windows or damage the CPU (voltage capped at %.2f V here)." % VOLT_MAX,
                     font=(FONT, 11), text_color=WARNING, wraplength=720, justify="left", anchor="w"
                     ).pack(anchor="w", padx=20, pady=(6, 16))

        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.pack(fill="x", pady=(10, 0))
        self.btn_apply = button(bar, "Apply", self.on_apply, primary=True, width=110)
        self.btn_save = button(bar, "Save", self.on_save, width=90)
        self.btn_def = button(bar, "Defaults", self.on_defaults, width=90)
        self.btn_rel = button(bar, "Reload", self.load, width=90)
        for b in (self.btn_apply, self.btn_save, self.btn_def, self.btn_rel):
            b.pack(side="left", padx=(0, 8))
        self.msg = label(bar, "", 12, MUTED)
        self.msg.pack(side="left", padx=8)

        self.connect()
        self.load()
        self.poll()

    # ---- service connection
    def on_show(self):
        self.load()

    def connect(self):
        try:
            self.zc = zs.ZenClient()
        except zs.ZenError as e:
            self.zc = None
            self.head.configure(text="Service not available", text_color=CRITICAL)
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
        self.head.configure(text="Ryzen %s  ·  SMU %s" % (zs.CPU_NAMES.get(s["cpu_type"], "?"), s["smu"]), text_color=MUTED)
        zen2 = s["cpu_type"] >= zs.MATISSE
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
        if not self.supported:
            self.sub.configure(text="Service version mismatch or unsupported CPU: controls disabled.")
        elif not zen2:
            self.sub.configure(text="Boost-frequency controls need a Zen 2 CPU; they are ignored on this one.")
        else:
            self.sub.configure(text="Changes are executed by the ZenStates service. Apply = now, Save = keep across reboots.")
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

    # ---- profiles
    def _sync_profile(self):
        key = zs.current_profile(self.zc.snapshot()) if self.zc else None
        if key:
            self.prof_seg.set(next(l for k, l, _, _ in zs.CPU_PROFILES if k == key))
            self.prof_hint.configure(text="Silent: all-core 3.0 GHz, coolest. Balanced: 3.4 GHz, our default. "
                                          "Performance: 3.8 GHz, about 20% faster and ~10 °C hotter under full load "
                                          "(measured on a 3900X in an NH57ADY).")
        else:
            self.prof_seg.set("")
            self.prof_hint.configure(text="Custom values are set below (no profile matches).")

    def on_profile(self, name):
        key = next(k for k, l, _, _ in zs.CPU_PROFILES if l == name)
        _, _, single, allc = next(p for p in zs.CPU_PROFILES if p[0] == key)
        if not messagebox.askokcancel(
                "CPU profile", "Apply '%s' (single core %d MHz, all cores %d MHz) now and keep it across reboots?"
                % (name, single, allc), parent=self):
            self._sync_profile()
            return
        self._run(lambda: zs.apply_profile(self.zc, key), "Profile '%s' applied and saved" % name, reload=True)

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
            self.msg.configure(text=str(e), text_color=CRITICAL)
            return
        warn = "\n\nManual overclock is ON: fixed frequency and voltage on all cores." if kw["oc"] else ""
        if not messagebox.askokcancel(
                "Apply CPU settings", "This changes live CPU behaviour (frequencies, boost, C-states)." + warn +
                "\n\nUnstable values can freeze or crash Windows. Continue?", parent=self):
            return
        self._run(lambda: self.zc.apply(**kw), "Applied")

    def on_save(self):
        self._run(self.zc.save, "Saved (restored at logon if 'apply saved settings' is on)")

    def on_defaults(self):
        if not messagebox.askokcancel("Defaults", "Load the service's stored values into the fields "
                                                  "(nothing is applied until you press Apply)?", parent=self):
            return
        self._run(self.zc.restore_defaults, "Defaults loaded", reload=True)

    def _run(self, fn, ok, reload=False):
        self.msg.configure(text="Working…", text_color=MUTED)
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
            self.msg.configure(text=err, text_color=CRITICAL)
        else:
            if reload:
                self.load()
            self.msg.configure(text=ok, text_color=ACCENT)
