<p align="center"><img src="assets/icon.png" width="120" alt="Clevo Fan Control icon"></p>

<h1 align="center">Clevo Fan Control for Windows</h1>

<p align="center">Quiet, curve-based fan control for Clevo / Tongfang laptops on Windows, with a modern GUI and live temperature + fan icons in the system tray.</p>

![Dashboard](docs/ui-dashboard.png)

| Fans | CPU |
|---|---|
| ![Fans](docs/ui-fans.png) | ![CPU](docs/ui-cpu.png) |
| **Keyboard** | **History** |
| ![Keyboard](docs/ui-keyboard.png) | ![History](docs/ui-history.png) |

A Windows port of the ideas behind [clevo-thermald](https://github.com/samoylenkodmitry/clevo-thermald) (Linux). It talks to the embedded controller through the `InsydeDCHU.dll` from **Clevo Control Center 3.0** (a copy is included in `vendor/`), which in turn uses the AcpiBridge driver that Clevo's driver package installs, so no extra kernel driver of our own is needed.

> **Unofficial.** Not affiliated with or endorsed by Clevo, Tongfang or Insyde. **Tested only on the NH5xAxx series** (Clevo NH57ADY, Windows 11). Other models are untested and may behave differently. See [Safety](#safety).

## Features

- **One window, five pages:** Dashboard (live CPU/GPU cards, fan and CPU profiles, last 15 minutes), Fans (curve editor, safety temperatures), CPU, Keyboard, History.
- **Custom fan curves** for CPU and GPU. Drag points on both axes, double-click to add, right-click to remove, mouse wheel for ±1 %.
- **Profiles:** Manual (your curves), Clevo Default (hands control back to the EC), 50 % Speed, Maximum.
- **Safety temperatures** per chip: fans go to 100 % above them, regardless of profile.
- **Live stats:** temperature, fan duty and RPM for CPU and GPU.
- **CPU profiles** (Silent / Balanced / Performance) on the CPU page and the Dashboard, one click, persistent.
- **Keyboard backlight** window: colour, brightness and software effects (colour by CPU temperature, breathing, overheating alert, colour by fan profile).
- **History** window: temperatures and CPU clock from the daemon's black-box log, with gaps shown as dashed lines (sudden power-offs). The CPU clock shown is the *effective* clock (requested clock × utility), not the P-state Windows reports.
- **Health checks:** warns when a fan is commanded but reads ~0 RPM, when the CPU is hot while mostly idle (dust / paste), or when it keeps overheating at full fan speed.
- **Clocks** on the CPU and GPU cards: current / session min / session max.
- **Two tray icons** (CPU and GPU), each showing temperature (large) and fan duty (small, blue), with RPM in the tooltip.
- **Background daemon + GUI:** the daemon controls the fans from logon onward; the GUI edits settings live and never stops the daemon. Closing the window just hides it to the tray. A watchdog in the daemon puts the fans back on firmware auto and restarts it if its control loop ever stalls for 30 s; the tray icons live in their own small process.
- **CPU page** (Zen 2): ZenStates-style controls built into the GUI: max boost (single / all cores), idle frequency, manual all-core overclock, Core Performance Boost, C6 states, performance bias, Precision Boost scalar, Apply / Save / Defaults. See [CPU controls](#cpu-controls).
- Optional "Min 30 % on AC" floor and optional CPU boost gating (see [Configuration](#configuration)).

![Tray icons](docs/tray-icons.png)

*(Image rendered with the app's own icon code; the real tray shows them at 16-32 px.)*

## Requirements

- Windows 11 x64
- The Clevo **AcpiBridge** driver (installed by Clevo's driver package / Control Center 3.0; it is what `InsydeDCHU.dll` talks to). Check with `python probe.py`.
- *Optional, for the CPU page:* the [ZenStates](https://github.com/irusanov/ZenStates) service (`ZenStatesSrv`, v0.8.0-beta3) installed and running, on a Ryzen CPU
- Python 3.9+ (64-bit) with `pythonw.exe` on `PATH`
- `pip install customtkinter pystray pillow`

The DLL is looked up in this order: the `CC30_DCHU_PATH` environment variable, `vendor\InsydeDCHU.dll` (included), then `C:\Program Files (x86)\ControlCenter\DCHU\` and `C:\Program Files (x86)\ControlCenter\`.

> **About `vendor/InsydeDCHU.dll`:** this is a proprietary binary taken from the Clevo Control Center 3.0 package (version 1.0.0.1, SHA-256 prefix `32177B085549`). It is **not** covered by this project's license and remains the property of its rights holder. It is included only so the program keeps working if Control Center is uninstalled. If you are the rights holder and want it removed, please open an issue.

## CPU controls

The **CPU** page has the controls of [ZenStates](https://github.com/irusanov/ZenStates). This program does **not** touch the CPU itself: it talks to the ZenStates *service* (`ZenStatesSrv`, which owns the WinRing0 driver and does the MSR/SMU writes) through the same shared-memory protocol as the original ZenStates GUI (`zenstates_client.py`). So you need the ZenStates service installed and running (source in `third_party/ZenStates/`; the WinRing0 driver is not included).

- Boost / idle frequency are set as FID + DID (`MHz = 200 × FID / DID`) and validated before sending.
- Manual overclock is off by default, with a voltage cap of 1.40 V in this UI.
- **Apply** asks for confirmation and changes the live CPU. **Save** stores the values in the service; enable *Apply saved settings at start* to restore them at boot. **Defaults** reloads the service's stored defaults into the fields.
- The daemon re-applies the saved settings at logon when *Apply saved settings at start* is on (the service itself does not). It skips this after an unclean shutdown if a manual overclock is stored.
- Tested only on a Ryzen 9 3900X (Matisse, SMU 46.54). Wrong values can freeze or crash Windows or damage hardware. Use at your own risk.

## Install

```powershell
git clone https://github.com/0xpraet0rian/clevo-tempcontrol
cd clevo-tempcontrol
pip install customtkinter pystray pillow
powershell -ExecutionPolicy Bypass -File .\install.ps1
```

This registers two scheduled tasks that run at logon (`ClevoThermald`: the daemon, `ClevoThermaldGui`: the GUI, minimized to the tray) and creates a desktop shortcut. Run `python probe.py` first if you want to check that telemetry works on your machine without changing anything.

Uninstall: `powershell -ExecutionPolicy Bypass -File .\uninstall.ps1` (removes the tasks and returns the fans to the EC).

## How it works

Telemetry is read with `GetDCHU_Data_Buffer(12)`: RPM raw fields at bytes 2-7 (big-endian, `rpm = round(60 / (0.0000556521739 * raw) * 2)`), duty at `0x10 / 0x13 / 0x16`, temperature (°C) at `0x12 / 0x15 / 0x18` for CPU / GPU1 / GPU2. Fan duty is written with `SetDCHU_Data(0x68, <4 duty bytes>)` (one byte per channel), and `SetDCHU_Data(0x69, 0x0F)` returns all channels to EC control. The command set comes from the [reverse-engineering notes](https://github.com/samoylenkodmitry/clevo-thermald/blob/main/docs/REVERSE-ENGINEERING.md) of clevo-thermald.

Control loop (1 Hz): temperature smoothing over 10 samples, linear interpolation on your curve, duty slew limiting (up 20 / down 7 per second), writes only when the duty changed by 8 or more (or every 15 s as a refresh), and an immediate 100 % override when the raw temperature stays at or above the safety temperature for 2 samples.

## Safety

This software changes how your laptop cools itself. **Use at your own risk.**

- On exit, or after 3 consecutive bad telemetry reads, the daemon hands the fans back to the EC.
- If the daemon is killed hard (not exited), the fans keep the last duty until something writes again or you reboot. The scheduled task restarts it up to 3 times.
- Only CPU and GPU fan duty are controlled; one write sets all four channels (channels 2-4 receive the GPU duty).
- Close other fan-control tools (including Clevo Control Center's own fan UI) so they do not fight over the same registers.
- The default curve is a reasonable starting point, not a validated thermal design. Watch your temperatures after changing it.

## Configuration

Settings live in `config.json` next to the scripts (created on first change; ignored by git) and are reloaded by the daemon within a second. Useful keys: `mode`, `cpu_curve` / `gpu_curve` (`[[temp_C, duty_percent], ...]`), `cpu_emerg_temp` / `gpu_emerg_temp`, `min30_on_ac`, `min_duty_floor`, and `boost_gating` (off by default; when on, toggles the *Processor performance boost mode* of the active power plan based on CPU load).

## Keyboard backlight

The backlight is driven through the same `InsydeDCHU.dll` (`SetDCHU_Data(0x67, ...)`, whole keyboard one colour, brightness 0-10), with the command encodings from [clevo-xsm-wmi](https://github.com/cnlohr/clevo_xsm_wmi) and [TUXEDO](https://github.com/tuxedocomputers/tuxedo-keyboard). Tested only on an NH57ADY, whose keyboard takes colours and brightness but ignores the firmware effect commands; so the effects here are done in software (one command burst per second at most).

## Not included

Battery charge limits, Clevo performance profiles, GPU mode switching and the "GPU battery monitor" of other tools.

## Included third-party material

- `vendor/InsydeDCHU.dll`: proprietary binary, see the note under [Requirements](#requirements).
- `third_party/ZenStates/`: unmodified source of [ZenStates](https://github.com/irusanov/ZenStates) v0.8.0-beta3 (a Ryzen P-state / overclocking tool by Jon Sandström and irusanov), licensed **GPL-3.0**. The CPU page talks to its service; the original program is otherwise separate. See its [SOURCE.md](third_party/ZenStates/SOURCE.md). The WinRing0 kernel driver it needs is not included.

## License

[PolyForm Noncommercial 1.0.0](LICENSE): free for personal, hobby and other noncommercial use. This applies to the project's own code only; `vendor/` and `third_party/` keep their own terms. Portions derived from [clevo-thermald](https://github.com/samoylenkodmitry/clevo-thermald) remain under the MIT License; see [NOTICE](NOTICE).
