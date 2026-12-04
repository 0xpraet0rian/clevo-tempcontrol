<p align="center"><img src="assets/icon.png" width="120" alt="Clevo Fan Control icon"></p>

<h1 align="center">Clevo Fan Control for Windows</h1>

<p align="center">Quiet, curve-based fan control for Clevo / Tongfang laptops on Windows, with a modern GUI and live temperature + fan icons in the system tray.</p>

![Main window](docs/screenshot.png)

A Windows port of the ideas behind [clevo-thermald](https://github.com/samoylenkodmitry/clevo-thermald) (Linux). It talks to the embedded controller through the `InsydeDCHU.dll` that ships with **Clevo Control Center 3.0**, so no extra kernel driver is needed.

> **Unofficial.** Not affiliated with or endorsed by Clevo, Tongfang or Insyde. **Tested only on the NH5xAxx series** (Clevo NH57ADY, Windows 11). Other models are untested and may behave differently. See [Safety](#safety).

## Features

- **Custom fan curves** for CPU and GPU. Drag points on both axes, double-click to add, right-click to remove, mouse wheel for ±1 %.
- **Profiles:** Manual (your curves), Clevo Default (hands control back to the EC), 50 % Speed, Maximum.
- **Safety temperatures** per chip: fans go to 100 % above them, regardless of profile.
- **Live stats:** temperature, fan duty and RPM for CPU and GPU.
- **Two tray icons** (CPU and GPU), each showing temperature (large) and fan duty (small, blue), with RPM in the tooltip.
- **Background daemon + GUI:** the daemon controls the fans from logon onward; the GUI edits settings live and never stops the daemon. Closing the window just hides it to the tray.
- Optional "Min 30 % on AC" floor and optional CPU boost gating (see [Configuration](#configuration)).

![Tray icons](docs/tray-icons.png)

*(Image rendered with the app's own icon code; the real tray shows them at 16-32 px.)*

## Requirements

- Windows 11 x64
- [Clevo Control Center 3.0](https://www.clevo.com.tw/) installed (provides `InsydeDCHU.dll`; this repo does **not** redistribute it)
- Python 3.9+ (64-bit) with `pythonw.exe` on `PATH`
- `pip install customtkinter pystray pillow`

If the DLL is not in `C:\Program Files (x86)\ControlCenter\DCHU\`, set the `CC30_DCHU_PATH` environment variable to its full path.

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

## Not included

Keyboard backlight / RGB, charge limits, GPU mode switching and the "GPU battery monitor" of other tools.

## License

[PolyForm Noncommercial 1.0.0](LICENSE): free for personal, hobby and other noncommercial use. Portions derived from [clevo-thermald](https://github.com/samoylenkodmitry/clevo-thermald) remain under the MIT License; see [NOTICE](NOTICE).
