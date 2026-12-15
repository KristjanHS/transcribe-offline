# CLAUDE.md

Minimal offline speech-to-text: Windows GUI + Linux CLI (Estonian + English, CPU or NVIDIA GPU, faster-whisper). The codebase is kept deliberately small so security reviewers can read all of it. Design: the minimal-app design plan under `docs/plans/archive/`.

## Invariants (a change that breaks one needs an explicit decision, not a workaround)

1. **No network at runtime.** Network code lives only in `app/transcribe_offline/setup.py` and the installers `installer/Setup.cs` / `install.bat` (install time). Ruff `TID251` bans network/process APIs everywhere else. All model files in `models.REQUIRED_FILES` must be present, or faster-whisper falls back to downloading a tokenizer.
2. **Every download is pinned**: uv by SHA-256 in `pins.txt`, wheels by `uv.lock` hashes, models by commit + SHA-256 in `models.py`.
3. **Nothing is written outside the install folder**, except the `.txt` transcripts written beside the user's audio, the Windows Start-menu shortcut `setup.py` adds (user ruling 2026-12-15), and on Linux the cache and Python of the user's own uv (ruling: no Linux installer).
4. **Minimal by default.** Don't add features, dependencies, or config knobs without being asked; the reviewer's reading time is the product.

## Commands (run in `app/`, or `uv --directory app …`)

- Env: `uv sync`
- Tests: `uv run pytest` (unit, offline); `uv run pytest -m slow` (real-model smoke test, needs `models/`)
- Lint/types: `uv run ruff check . && uv run ruff format --check . && uv run pyright`
- No `print` in app code — use `logging`. Tests: no monkeypatch/mocks; inject defaulted parameters.
- Conventional Commits; primary branch `main`.
