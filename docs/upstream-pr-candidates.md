# Upstream PR candidates

## microsoft/winget-pkgs
- `Tools/SandboxTest.ps1` calls `Invoke-WebRequest` without `-UseBasicParsing`, so Windows PowerShell 5.1 prompts: add the switch (default set in `.github/scripts/winget-sandbox-test.ps1:24`, `77f0f6a`).
- `Tools/SandboxTest.ps1` uses `Out-File -Path`, which only PowerShell 7 has: use `-FilePath` (downloaded script patched in `.github/scripts/winget-sandbox-test.ps1:60`, `8e44376`).

## PyAV-Org/PyAV
- The av 18.1.0 Windows wheel's `_core.pyd` is blocked by Windows App Control (already reported, PyAV#2418): pinned `av==16.0.1` in `app/pyproject.toml:30` (`3b79cc3`).
- av 16 types the container's `__exit__` as `bool`, so type checkers assume `with` may swallow exceptions: type it `None`; `try/finally` in `app/transcribe_offline/engine.py:166` (`3b79cc3`).

## SYSTRAN/faster-whisper
- `decode_audio` opens any FFmpeg format, codec or URL: accept `av.open` options (protocol/format/codec whitelists); own decoder in `app/transcribe_offline/engine.py:153` (`cb24f54`, `3ab37e4`).
- A local model folder without `tokenizer.json` triggers a network download, and without `preprocessor_config.json` the wrong mel-bin count is used silently: raise instead; files required in `app/transcribe_offline/models.py:9` (`88c4eaf`).
- `onnxruntime` (VAD only) and the full Hub download stack are hard dependencies: make them extras; excluded in `app/pyproject.toml:22` (`37ee905`).

## OpenNMT/CTranslate2
- On Windows `cublas64_12.dll` is loaded by bare name, which ignores `os.add_dll_directory`: load with the DLL-directory search flags; `PATH` prepended in `app/transcribe_offline/engine.py:72` (`8f31149`).
- On Linux a CUDA library missing from `LD_LIBRARY_PATH` aborts the process instead of raising: raise a Python error; path preset in `transcribe:8`, checked in `app/transcribe_offline/engine.py:77` (`c2d5b1d`).
- Interpreter exit while a model is still alive on another thread aborts in native code: the CLI joins the worker first in `app/transcribe_offline/cli.py:61` (`c2d5b1d`).

## astral-sh/uv
- `uv sync` writes a `uv-<hash>.lock` file to `%TEMP%` even with `UV_CACHE_DIR` set: keep it under the cache dir; `TEMP`/`TMP` redirected in `install.bat:26` and `installer/Setup.cs:111` (`beb9679`, `1168c3e`).

## python/cpython
- On Windows `ssl.create_default_context()` loads only roots already in the system store, so a fresh install fails TLS to hosts whose root is fetched on demand: certifi added in `app/transcribe_offline/setup.py:112` (`293ae45`).
