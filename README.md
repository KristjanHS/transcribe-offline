# transcribe-offline

Offline Estonian and English speech-to-text, small enough to audit.

A small GUI on [Windows](#windows), a command-line tool on [Linux](#linux). Once installed, it needs no network.

[![CI](https://github.com/KristjanHS/transcribe-offline/actions/workflows/ci.yml/badge.svg)](https://github.com/KristjanHS/transcribe-offline/actions/workflows/ci.yml)
[![OpenSSF Scorecard](https://api.securityscorecards.dev/projects/github.com/KristjanHS/transcribe-offline/badge)](https://scorecard.dev/viewer/?uri=github.com/KristjanHS/transcribe-offline)
[![Latest release](https://img.shields.io/github/v/release/KristjanHS/transcribe-offline?sort=semver&label=latest%20release)](https://github.com/KristjanHS/transcribe-offline/releases/latest)
[![License](https://img.shields.io/github/license/KristjanHS/transcribe-offline)](LICENSE)

![The Linux CLI transcribing a 26-second English clip, then the transcript printed with timestamps](docs/img/linux-demo.gif)

## Quick start

### Windows

Windows 10 or 11. You don't need to be an administrator.

1. Right-click the Start button and choose **Terminal** (on Windows 10: **Windows PowerShell**).
2. Paste this line and press Enter:

   ```powershell
   winget install KristjanHS.TranscribeOffline
   ```

   If it asks you to agree to terms, type `Y` and press Enter. If it says `winget` is not recognized,
   install from the zip instead ([docs/install.md](docs/install.md)).

3. Close that window and open a new one the same way. Paste this line and press Enter:

   ```powershell
   transcribe-offline-setup
   ```

   It downloads the speech models (about 3.5 GB, so it can take a while) and opens the app when done.
4. Next time, open **Transcribe Offline** from the Start menu.

Pick your audio files, choose the language and press **Start**. Each transcript is saved as a `.txt`
file next to its audio file.

Other ways to install ([Scoop](https://scoop.sh) or the zip from the release page) are in
[docs/install.md](docs/install.md).

### Linux

Command-line tool (x86-64), with `git` and [uv](https://docs.astral.sh/uv/):

```sh
git clone https://github.com/KristjanHS/transcribe-offline.git
cd transcribe-offline/app
uv sync --frozen --no-dev                     # locked, hash-checked libraries
.venv/bin/python -m transcribe_offline.setup  # pinned, SHA-256-verified models, about 3 GB
cd .. && ./transcribe -l et talk.mp3          # -l en for English; several files at once are fine
```

A transcript has one line per segment:

```text
[00:00:00.00 --> 00:00:05.00] Tere.
[00:00:05.00 --> 00:00:10.00] Head aega.
```

Add `--no-timestamps` for plain text (`Tere.`, then `Head aega.`). On Windows, untick
**Include timestamps**.

### More

The rest is in [docs/install.md](docs/install.md): verifying the zip, GPU requirements, what to do when
Windows or an antivirus blocks setup, upgrades, and a Linux install without the setup script.

## What it does

- Transcribes Estonian or English audio with two pinned Whisper models.
- Saves each transcript as a `.txt` file next to its audio file.
- On Windows it's a small GUI. On Linux, `./transcribe -l et|en <files>` exits with 0 when every file
  worked, 1 if any failed, and 130 on Ctrl+C.
- Runs on an NVIDIA GPU when setup finds one that meets the requirements in
  [docs/install.md](docs/install.md), otherwise on the CPU.

## How it works

Install time and run time are split. Setup is the only code that goes online. It downloads uv, Python,
the locked libraries and the models, and checks uv, the libraries and the models against SHA-256 hashes
in the repo (`pins.txt`, `app/uv.lock`, `app/transcribe_offline/models.py`). For Python, `pins.txt` fixes
only the version; uv checks the download against the hashes built into it. The app itself runs under `guard.py`,
a Python audit hook (PEP 578) installed before anything else loads. It refuses sockets, child processes,
and writes anywhere except the app folder and next to the chosen audio. A ruff `TID251` ban rejects the
same imports at lint time in every module but `setup.py`, so a stray `socket` or `subprocess` import
fails CI before the hook would have to block it.
The hook only sees Python-level calls, not native code such as FFmpeg. [SECURITY.md](SECURITY.md) lists
what the app reads, writes and refuses. The flowchart and the design decisions, each with the alternative
it beat, are in [docs/architecture.md](docs/architecture.md).

## How it was built

**What agents wrote.** Claude Code wrote most of the code from written plans (`docs/plans/archive/`).
Once the agent claimed that hiding Tcl's `exec` and `socket` commands had been "verified by unit
test", but `interp invokehidden` got around the hiding in one line.

**What a human verified.** I settled each plan's open questions and reviewed what the agent produced.
Good thing, too: we dropped the Tcl hiding and banned `.call` and `.eval` in runtime modules. I ran the
Windows checks myself, and Windows was the hardest part to debug: App Control blocked PyAV 18's
`_core.pyd`, so the native wheels are pinned to versions that already ran on that PC. Bitdefender then
quarantined the installer, partly for starting `curl.exe` and `tar.exe`, so it now downloads and unzips
in managed C# code.

**How it is checked.** `uv --directory app run pytest` re-runs the tests with sockets disabled.
[Tests](#tests) lists the CI gates and the release check that installs as a standard Windows user.
[SECURITY.md](SECURITY.md#scope-of-the-import-ban) says what the import ban covers and what it misses.

These cases and three more, each with its diff, are in [docs/how-it-was-built.md](docs/how-it-was-built.md).
The workflow and agent setup are in [claudeconf](https://github.com/KristjanHS/claudeconf).

For engineering managers: this repo is one worked example of the
[delivery process](https://github.com/KristjanHS/claudeconf/blob/main/docs/delivery-process.md) described in
claudeconf; its [measurements](https://github.com/KristjanHS/claudeconf/blob/main/docs/measurements/README.md) are there too.

Outcomes, as shares of the commits an agent co-authored, from this repo's git history up to this
README's last edit. `python3 scripts/outcome_stats.py` prints them for the current commit, so later
commits can shift them. `app/tests/test_outcome_table.py` checks the table in a full clone; CI's shallow
clone skips it.

| Outcome | Share | Definition |
|---|---|---|
| Agent commits later reverted | 1% | non-merge commits with a `Co-Authored-By: Claude` trailer that a later `Revert` commit undoes |
| Agent commits that fix a review finding | 5% | the same commits whose subject is a `fix:` that names a review |

So most agent commits stood without a revert or a separate review fix. Both figures are floors, not
defect rates. A revert undoes a whole commit; code deleted by a later edit, such as the machinery in
[how-it-was-built §4](docs/how-it-was-built.md#4-agent-built-machinery-i-deleted), is not counted. A
review fix counts only as its own `fix:` commit; a finding fixed inside a `feat:` or `docs:` commit is
not.

Rewritten from the GUI path of [stt-faster](https://github.com/KristjanHS/stt-faster).

## Tests

```sh
uv --directory app run pytest
```

This runs the 53 test functions in `app/tests/` (a static count of `def test_`) with sockets disabled
(`--disable-socket` in `app/pyproject.toml`). `uv --directory app run pytest -m slow` adds the real-model
smoke test and needs `app/models/`.

CI runs on every push and pull request, and weekly so new advisories surface: ruff, pyright, bandit,
zizmor, pytest, pip-audit on the locked dependencies, and a compile of `installer/Setup.cs`. A release
also installs as a standard Windows user and fails if setup or the smoke test writes outside the folder.

## Limitations

- Two languages, Estonian and English (the `MODELS` keys in `app/transcribe_offline/models.py`).
- Windows 10 1803+ or 11, and x86-64 Linux. There is no macOS or ARM install path, and Linux gets the
  CLI only.
- GPU use is NVIDIA only, with the requirements in [docs/install.md](docs/install.md). A PC with any other GPU uses the CPU.
- Accuracy is not measured in this repo. The real-model smoke test only checks for one known word per
  language.
- Setup downloads about 3.5 GB once, plus 1.3 GB of CUDA libraries on an NVIDIA GPU. The models take about 3 GB.
- Each file is decoded into memory whole: at least 230 MB of RAM per hour of audio, with no length cap.
- Audio must be in a whitelisted container and codec (`FORMATS` and `CODECS` in
  `app/transcribe_offline/engine.py`); anything else is refused.
- `Transcribe-Setup.exe` is unsigned, so SmartScreen warns and some antivirus tools quarantine it.
- Proxies that require NTLM authentication may block the setup download.

## License

MIT. See [LICENSE](LICENSE).

## Code signing policy

`Transcribe-Setup.exe` is not signed yet; an application to [SignPath Foundation](https://signpath.org)'s
free open-source code signing is in progress. Approvals will happen only for exes built by `release.yml` from this repository.

- Committers, reviewers and approvers: [KristjanHS](https://github.com/KristjanHS) (sole maintainer).
- Privacy: this program will not transfer any information to other networked systems unless specifically
  requested by the user or the person installing or operating it. Setup downloads from GitHub
  ([privacy](https://docs.github.com/site-policy/privacy-policies/github-general-privacy-statement)),
  Astral, for Python ([privacy](https://astral.sh/legal/privacy)),
  PyPI ([privacy](https://policies.python.org/pypi.org/Privacy-Notice/)) and Hugging Face
  ([privacy](https://huggingface.co/privacy)); the app itself makes no network connections.
