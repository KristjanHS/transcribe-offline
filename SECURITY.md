# Security

transcribe-offline turns audio files into `.txt` transcripts on the user's own CPU, or NVIDIA GPU
when setup finds one. The whole app is
1012 lines of Python in `app/transcribe_offline/` (`wc -l` of its `.py` files) plus the installer
(`installer/Setup.cs`, 204 lines, built into `Transcribe-Setup.exe`) and its fallback `install.bat`,
written to be read in full.

## What it does

- Reads the audio files the user picks. Each is decoded into memory whole (at least 230 MB per hour of
  audio); there is no size or duration limit.
- Writes `<name>.txt` beside each one (`<name> (2).txt` if that exists), via a transient
  `<name>.txt.partial` beside it that is renamed on success and deleted on cancel or failure.
  A hard kill (power loss, Task Manager, a native crash) can leave the `.partial` file behind.
- The `.txt` goes wherever the audio is, including cloud-synced folders (OneDrive) and network
  shares, and gets that folder's permissions.
- Writes `logs\app.log` inside the app folder, overwritten on each launch. It can
  contain audio file names.

## What it never does

Our code never opens a network connection or starts a child process at runtime, and writes nothing
outside its folder except the transcripts and, at Windows setup, one Start-menu shortcut.
No telemetry, no auto-update, no admin rights, no registry
writes by the app itself (the Windows file dialog records recent folders, as for any app), no services
or scheduled tasks. Native libraries (FFmpeg, CTranslate2, tokenizers; cuBLAS/cuDNN on a GPU), Tcl and Windows itself are
outside what our code controls; see the threat model below.

Windows Error Reporting may send a crash report, which can hold audio or transcript data, to
Microsoft. Admins can stop that with the WER group policy (`Disabled` or `DontSendAdditionalData`).

## Threat model

| Threat | Control | Verified by |
|--------|---------|-------------|
| Crafted audio file attacks FFmpeg | `engine.decode_audio`: `file` protocol only, 8 demuxers, audio-codec allow-list (FFmpeg's decoder whitelist, applied before any decoder runs) | unit tests |
| A memory-corruption bug in FFmpeg or CTranslate2 (or cuBLAS/cuDNN on a GPU) | none: no sandbox, the app runs with the user's rights (accepted risk) | not verified |
| CUDA or cuDNN aborts the process (a native crash Python cannot catch) | none. Python-visible GPU errors at model load or on the first file switch the rest of the run to the CPU (`job.run_job`). To stop using the GPU, delete `app\.venv\Lib\site-packages\nvidia` (on Linux, run `uv sync --frozen --no-dev` in `app/`) | fallback: unit tests; abort: not verified |
| Our code opens a socket, starts a process or writes outside its folder | import ban (`TID251`, `test_imports.py`); runtime audit hook `guard.py` | static checks, unit tests, release smoke test |
| Native code (FFmpeg, CTranslate2, Tcl) opens a socket | FFmpeg `file` protocol only; our code never passes Tcl text (no `.call`/`.eval`). The audit hook cannot see native code | Tcl: `test_imports.py`; FFmpeg, CTranslate2: not verified |
| Install or app writes outside the folder | `Transcribe-Setup.exe` / `install.bat` point uv's cache, Python and temp files at `app\`; our code's only outside write at setup is the Start-menu shortcut `Transcribe Offline.lnk`, which uninstalling leaves behind (powershell.exe may cache its own startup data under `%LOCALAPPDATA%\Microsoft\Windows\PowerShell`); `guard.py` at runtime. Linux CLI: the user's own uv keeps its cache and Python in the home folder | release CI: install, then smoke test, then a check of the user profile, `%TEMP%` and uv's HKCU key (`CI` skips the shortcut; a later step creates it and checks its target) |
| Tampered download at install time | SHA-256 pins (table below) | `test_setup.py`; release CI runs `Transcribe-Setup.exe`, then `install.bat` |
| Tampered release zip | provenance attestation | the user ([docs/install.md](docs/install.md), Windows step 1) |
| Transcript leaves the machine (OneDrive, share, WER) | none in the app; user's folder choice, admin WER policy | not verified |
| Known vulnerability in a pinned dependency | weekly `pip-audit` in CI; new release (see Updates) | CI; native parts manual |

## Scope of the import ban

Ruff rule `TID251` (config in `app/pyproject.toml`) forbids our code from importing `socket`, `urllib`,
`http`, `subprocess`, `huggingface_hub`, `ctypes` or calling `os.system`/`popen`/`startfile`/`spawn*`/
`exec*`, everywhere except `app/transcribe_offline/setup.py` (install time). `app/tests/test_imports.py` parses
the runtime modules (`__init__`, `__main__`, `app`, `cli`, `engine`, `guard`, `job`, `models`; not `setup.py`) and fails if any
static import is outside an explicit allow-list, if anything but `WhisperModel` is imported from
`faster_whisper`, or if `__import__`, `importlib`, `eval`, `exec` or `call` (Tcl) appear by name. Both are static
checks of our source only: they don't cover indirect access (e.g. `getattr`) or what imported libraries
do. Importing `faster_whisper` itself still loads `socket`, `ssl`, `subprocess` and `huggingface_hub`
into the process. The runtime guarantee therefore rests on:

- huggingface_hub's HTTP client (`httpx`) and Xet downloader not being installed
  (`[tool.uv] exclude-dependencies`, checked by `app/tests/test_imports.py`), so it cannot download even
  if asked;
- `HF_HUB_OFFLINE=1` being set when the package is imported (`transcribe_offline/__init__.py`), before
  anything imports `faster_whisper`;
- every model loading from a local folder path;
- `engine.load_model` refusing to start if any of the five required model files is missing, so
  faster-whisper never falls back to downloading a tokenizer;
- FFmpeg opening only local files, with the demuxer and codec allow-lists in `engine.py`;
- `guard.py`, a Python audit hook that `__main__` installs first: it refuses socket creation, DNS lookups,
  child processes, and writes, renames and removes outside the app folder or the chosen audio's
  folder. It sees Python calls only, not native code (FFmpeg, CTranslate2, Tcl);
- the "disconnect the network" check below.

## Network egress (install time only)

| Host | What | Pin |
|------|------|-----|
| github.com → release-assets.githubusercontent.com | uv 0.12.19 zip | SHA-256 in `pins.txt` (Linux: the user installs uv) |
| releases.astral.sh (Astral's python-build-standalone mirror, via uv) | Python 3.12.14 | version in `pins.txt`; uv's embedded hash table |
| pypi.org / files.pythonhosted.org | wheels | `app/uv.lock` hashes (`uv sync --frozen`) |
| huggingface.co → us.aws.cdn.hf.co (`model.bin`) | models | commit + SHA-256 per file in `app/transcribe_offline/models.py` |

Redirect hosts as observed with `curl -sI`; the hashes, not the hosts, are the integrity anchor.
The model download trusts the system's root certificates plus `certifi`'s (a fresh Windows has
huggingface.co's root only after Windows itself first checks a chain that needs it; Python never asks).
The Python host is the one uv 0.12.19 lists in `uv python list --show-urls`. `Transcribe-Setup.exe` and `install.bat` clear inherited `UV_*` and `SSL_CERT_*`
variables that could redirect a download. Setup also runs `%SystemRoot%\System32\nvidia-smi.exe` (Linux: `/usr/bin/nvidia-smi`, on WSL
`/usr/lib/wsl/lib/nvidia-smi`; a read-only GPU query) and, when it reports driver 528.33+, 4000 MiB+ of memory and compute capability 7.0+, `uv sync --frozen --no-dev --group
gpu`: about 1.3 GB of NVIDIA wheels from PyPI, pinned by `app/uv.lock` like the rest. On Windows it then
runs `%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe -NoProfile -NonInteractive -Command` with
`WScript.Shell` to write the Start-menu shortcut (`add_start_menu_shortcut`), and starts the app (`.venv\Scripts\pythonw.exe -m
transcribe_offline`, as `Transcribe.bat` does), except when `CI` is set. On Linux you can
do the same steps yourself with `nvidia-smi`, `uv` and `curl` + `sha256sum` ([docs/install.md](docs/install.md), "Without the setup script").

Trust chain: release zip (provenance attestation; the exe inside also carries the attestation of the
run that compiled it) → uv zip hash → uv's Python hashes → lock wheel
hashes → model hashes. `SHA256SUMS` sits in the same release as the zip, so it catches corruption, not
tampering. The project itself is never built (`[tool.uv] package = false`), so no unpinned build
backend is fetched. Each setup run re-hashes `uv.exe` and every model file and downloads
again any that do not match; it does not re-check the installed Python or wheels.

Releases also ship `sbom.cdx.json` (CycloneDX list of the locked Python packages), covered by
`SHA256SUMS` and the attestation.

`Transcribe-Setup.exe`, `install.bat` and the Python executables are unsigned. Windows may warn before
running them, and AppLocker/WDAC default rules may block programs in a user folder. The exe is rebuilt
only when `installer/` changes, so its hash (and Windows reputation) stays the same across releases;
`gh attestation verify Transcribe-Setup.exe -R KristjanHS/transcribe-offline` names the run that compiled
it. `av`, `ctranslate2`, `numpy` and `tokenizers` are held at versions Windows App Control already
trusts (`constraint-dependencies` in `app/pyproject.toml`). The NVIDIA wheels' DLLs are NVIDIA-signed;
whether App Control allows them is not yet verified. For an allow-list: `uv.exe`'s SHA-256 is
`UV_EXE_SHA256` in `pins.txt`; hash the Python executables under `app\.uv\python\` and
`app\.venv\Scripts\` after install. Windows itself logs .NET and PowerShell runs under
`%LOCALAPPDATA%\Microsoft\` (`CLR_v4.0\UsageLogs`, `Windows\PowerShell`). The release CI
allows the .NET log, the registry hives, the certificate-revocation cache and an empty `Windows\Caches`
folder, nothing else.

## Updates

Installs never update themselves: Python, FFmpeg and every other pinned part stay as they are until
you install a new release. Security updates are a new release. A high-severity issue in a runtime
dependency gets a new release within 14 days.

`pip-audit` sees PyPI advisories only. Before each release the maintainer checks the upstream
advisories of the native parts: uv and CPython (pins in `pins.txt`), FFmpeg 8.0 (bundled in `av` 16.0.1), CTranslate2,
tokenizers, cuBLAS and cuDNN (versions in `app/uv.lock`).

## Verify it yourself (~15 min)

1. Read `installer/Setup.cs` (`install.bat` does the same steps).
2. In `app/` of a git clone, run `uv lock --check`.
3. Run `uv run ruff check .` and `uv run pytest tests/test_imports.py` — they pass only if the runtime
   modules' static imports stay inside the ban and the allow-list. To see them bite, add
   `import subprocess` to `engine.py` and run both again.
4. Install, disconnect the network, transcribe a file — it works.
5. Check the model hashes:
   - `model.bin`: compare with the LFS SHA-256 Hugging Face shows for the pinned commit.
   - The small files: `sha256sum` them after downloading from `resolve/<pinned commit>/…`.

Secret scanners such as gitleaks, run with their default config, flag the SHA-256 pins in `models.py`
as API keys; they are hashes. The repo's `.gitleaks.toml` (used by CI) allowlists them as 64-hex pins
in that one file.

## Reporting a vulnerability

Use GitHub private vulnerability reporting on this repository (Security → Report a vulnerability).
