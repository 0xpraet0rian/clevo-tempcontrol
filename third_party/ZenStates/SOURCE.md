# ZenStates (third-party source, unmodified)

- Upstream: https://github.com/irusanov/ZenStates
- Version: tag `v0.8.0-beta3`, commit `86b78c7`
- Original author: Jon Sandstrom (elmor); maintained since the Zen 2 release by irusanov
- License: GNU GPL v3 (see `LICENSE`). The tag itself predates upstream's `LICENSE`
  file, so the license text was copied from upstream's `master` branch, where the
  repository is declared GPL-3.0.
- `ZenStatesSrv/OpenLibSys.cs` keeps its own "modified BSD" header from OpenLibSys.org.

Files here are exactly the upstream tag. No binaries are included; in particular the
WinRing0 kernel driver that ZenStates needs at runtime is **not** shipped (upstream
points to a separate download). This folder is a separate program from the fan
controller in the repository root and is **not** covered by the PolyForm
Noncommercial license of the rest of the repository.
