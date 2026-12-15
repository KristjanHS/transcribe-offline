# Debug: `winget uninstall KristjanHS.TranscribeOffline` fails with "directory is not empty"

Start the session with the `systematic-debugging` skill. Goal: find the root cause, reproduce it, fix it,
and add a check that fails before the fix and passes after it.

## Symptom (v0.2.8, installed via winget, setup completed, app used)

```
C:\offline demo>winget uninstall KristjanHS.TranscribeOffline
Found Transcribe Offline [KristjanHS.TranscribeOffline]
Starting package uninstall...
An unexpected error occurred while executing the command:
remove_all: The directory is not empty.: "C:\Users\PC\AppData\Local\Microsoft\WinGet\Packages\KristjanHS.TranscribeOffline_Microsoft.Winget.Source_8wekyb3d8bbwe\transcribe-offline-v0.2.8"
Uninstall failed with exit code: 0x8a150003 : Executing command failed
```

## Ruled out

- The app still running: `tasklist /fi "imagename eq pythonw.exe"` → no tasks (2026-12-15).
- `--purge` as a fix (step 3, 2026-12-15): winget-cli `PortableInstaller::RemoveExpectedState` runs `remove_all` on the
  zip folder (an indexed Directory entry) before `RemoveInstallDirectory` reads `Purge`; H1–H4 decide.

## Evidence

- Step 1 (2026-12-15 18:56:58): `Removing directory at …\transcribe-offline-v0.2.8` (.852), `remove_all: The directory is not empty` (.856), 4 ms later.
  Too fast to delete thousands of files, unless an earlier attempt already did: step 2a's count decides.
- Step 2 (partial): every top-level zip file is still there, and `app` sorts first on NTFS, so `remove_all` fails inside `app\`. H4 refuted: 0 read-only files.
- Step 2a–c: 8288 items left; the only reparse point is `app\.uv\python\cpython-3.12-windows-x86_64-none` (H1 lives; it sorts before `cpython-3.12.14-…`).
- H2 open: LongPathsEnabled = 1, but paths reach 294 characters, and it only applies if winget.exe is longPathAware (unchecked). Step 2f decides.

## Next step on the owner's PC

2f. **[USER]** `cmd /c rmdir "$d\transcribe-offline-v0.2.8\app\.uv\python\cpython-3.12-windows-x86_64-none"` (removes the junction only), then `winget uninstall --verbose-logs KristjanHS.TranscribeOffline`.
   Result (2026-12-15): the junction removed, the same error. H1 alone does not explain it.
- Retry deleted nothing (8287 left); 471 paths > 259 chars; H3 refuted (no handles). First entry in walk order, 261 chars:
  `app\.uv\cache\archive-v0\CL1EvFKl49QMZ5XI\huggingface_hub\inference\_generated\types\automatic_speech_recognition.py`.
- **Root cause, H2 confirmed (step 2g):** winget's `remove_all` can't delete paths > 259 chars despite LongPathsEnabled = 1. Prediction held (`types`: 261, 260, 263);
  deleting the 471 long paths (466 `app\.uv\python`, 5 `app\.uv\cache`; 0 in `.venv`) → `Successfully uninstalled`.

## Constraints on the fix

- `installer/` and `Transcribe-Setup.exe` are frozen: winget has reviewed the exe, and its reused hash
  keeps its reputation. Stop and ask before any fix that needs `installer/Setup.cs`.
- The 0.2.8 files in `.github/winget/` stay as they are. A manifest change goes into the next
  version's files.
- Can change: `app/` (`transcribe_offline/setup.py` runs last during install), `install.bat`, `scoop/`, docs,
  and the next version's winget manifests. CLAUDE.md invariants still hold. Invariant 3 rules out moving
  uv's cache or Python outside the install folder.

## Hypotheses: falsify each one before fixing

The folder holds uv's cache (`app\.uv\cache`), uv's managed Python (`app\.uv\python`), `app\.venv`, the
models (`app\models`, about 3 GB) and `Transcribe.bat`. Only the zip's own files are known to winget.

| # | Hypothesis | Evidence that refutes it |
|---|---|---|
| H1 | Reparse points: uv's managed Python install contains a directory junction (minor-version link), and winget's `std::filesystem::remove_all` fails on it | No reparse points under the folder (step 2c) |
| H2 | A path longer than 260 characters (the WinGet package folder is already about 120), with `LongPathsEnabled` = 0 | Longest path ≤ 260 characters, or LongPathsEnabled = 1, and it still fails |
| H3 | Another process has a file open in the folder (Defender, the search indexer, a terminal or Explorer window, a leftover `python.exe`/`uv.exe`), leaving a delete pending | Resource Monitor shows no handles, and the step 1 retry fails again in the same way |
| H4 | Read-only files that `remove_all` cannot delete | No read-only files (step 2d) |
| H5 | winget's uninstall for a portable app from a zip calls `remove_all` on the zip's top folder only with or without `--purge`, and fails on files it never installed | The winget-cli source (step 3) shows otherwise, or `--purge` gives the same error |

## Steps

1. **[USER, Windows]** Retry with logs:
   `winget uninstall --purge --verbose-logs KristjanHS.TranscribeOffline`
   Then open the newest `WinGet-*.log` in
   `%LOCALAPPDATA%\Packages\Microsoft.DesktopAppInstaller_8wekyb3d8bbwe\LocalState\DiagOutputDir` and paste
   the lines around `remove_all`.
2. **[USER, Windows PowerShell]** `$d = "$env:LOCALAPPDATA\Microsoft\WinGet\Packages\KristjanHS.TranscribeOffline_Microsoft.Winget.Source_8wekyb3d8bbwe"`, then:
   a. What's left: `Get-ChildItem -LiteralPath $d -Recurse -Force | Measure-Object | % Count`
   b. Longest paths: `Get-ChildItem -LiteralPath $d -Recurse -Force | Sort-Object { $_.FullName.Length } -Descending | Select-Object -First 3 @{n='Len';e={$_.FullName.Length}}, FullName`
      and `(Get-ItemProperty HKLM:\SYSTEM\CurrentControlSet\Control\FileSystem).LongPathsEnabled`
   c. Reparse points: `Get-ChildItem -LiteralPath $d -Recurse -Force -Attributes ReparsePoint | Select-Object FullName, LinkType, Target`
   d. Read-only files: `Get-ChildItem -LiteralPath $d -Recurse -Force -File -Attributes ReadOnly | Measure-Object | % Count`
   e. Handles: Resource Monitor → CPU → Associated Handles → search `TranscribeOffline`.
3. **[agent]** Read winget-cli's portable uninstall code on GitHub (`microsoft/winget-cli`, look for
   `PortableInstaller` and `remove_all`): when does it call `remove_all`, and on which paths, with and without
   `--purge`? Check whether it is a known issue there.
4. **[agent]** Reproduce in a clean machine: add an uninstall step to `.github/scripts/winget-sandbox-test.ps1`
   (after setup, run `winget uninstall` and fail if it fails or the package folder is still there). Before
   writing any fix, show that it fails on 0.2.8.
   **[USER, Windows]** Script done (unrun). From the repo folder: `powershell -ExecutionPolicy Bypass -File .github\scripts\winget-sandbox-test.ps1`;
   exit 4 + the printed step 2b–d checks = reproduced on 0.2.8. Paste its log; check the echoed script for wrapped lines.
5. **[agent]** Fix the root cause within the constraints above. Rerun the Sandbox test and show it passes.
   Run `uv run pytest`, ruff and pyright in `app/`. Update the README's uninstall note if users still have
   to do anything.

## Step 5 design: user decision, open it at the next session's start

- Prefix to `Lib\` is 200 chars (user `PC`); fixed parts: winget's 119, frozen `Setup.cs`'s `app\.uv\python\` (15), uv's `cpython-3.12.14-windows-x86_64-none\` (36).
- Model (local Linux CPython 3.12.11 tree mapped to Windows paths): non-pip stdlib reaches 266 chars at user `PC`, 284 at a 20-char user; deleting pip alone is not enough.
- First: measure the real Windows tree (python-build-standalone `cpython-3.12.14-…-windows-x86_64` archive listing): long paths per folder, at 2- and 20-char user names.
- Options to put to the user: flatten the zip's top folder (−26, next manifest's `RelativeFilePath`) + delete pip/caches in `setup.py`;
  a README pre-uninstall command; or a `Setup.cs` change (frozen: ask). Add a CI check: max relative path ≤ 259 − winget prefix at a 20-char user.
- Sandbox user `WDAGUtilityAccount` (17 chars) makes paths longer than on the owner's PC: expect step 4 to reproduce.

## Cleaning up the owner's PC

Done 2026-12-15: step 2g's long-path delete let `winget uninstall` succeed.
