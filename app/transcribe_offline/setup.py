"""Install time (`python -m transcribe_offline.setup`); the only module with network or processes.

On a capable NVIDIA GPU, adds the locked `gpu` dependency group (uv sync). Then fetches every pinned
model file into models/<lang>/, verifies its SHA-256, skips files already verified, and deletes
uv's cache and pip from the app folder. On Windows it then adds a Start-menu shortcut and opens
the app, so the first install ends with its window open.
"""

from __future__ import annotations

import hashlib
import http.client
import logging
import os
import shutil
import ssl
import subprocess  # nosec B404  # nvidia-smi, uv, powershell and the app's pythonw.exe only, list args
import sys
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path, PurePath
from typing import IO, Any

import certifi

from transcribe_offline import APP_ROOT
from transcribe_offline.engine import LANGUAGES
from transcribe_offline.models import MODELS, MODELS_ROOT, ModelPin

log = logging.getLogger(__name__)

CHUNK = 1 << 20
LOG_EVERY = 100 << 20

MIN_GPU_DRIVER = (528, 33)  # CUDA 12.0 on Windows; also used on Linux, so one floor everywhere
MIN_GPU_VRAM_MIB = 4000
MIN_GPU_COMPUTE = (7, 0)  # ctranslate2 runs float16 on CUDA only from Volta on

Fetch = Callable[[str], IO[bytes]]
Run = Callable[..., Any]


class ChecksumError(Exception):
    pass


@dataclass(frozen=True)
class GpuInfo:
    name: str
    vram_mib: int
    driver: tuple[int, ...]
    compute: tuple[int, ...]

    def __str__(self) -> str:
        driver = ".".join(map(str, self.driver))
        return f"{self.name} ({self.vram_mib / 1024:.0f} GB, driver {driver})"


def detect_gpu(
    env: Mapping[str, str] = os.environ, run: Run = subprocess.run, platform: str = sys.platform
) -> GpuInfo | None:
    """First GPU from nvidia-smi (ships with every NVIDIA driver); None on any doubt."""
    if platform == "win32":
        smi = str(Path(env.get("SystemRoot", "C:\\Windows"), "System32", "nvidia-smi.exe"))
    else:  # on WSL the Windows driver provides it
        smi = "/usr/lib/wsl/lib/nvidia-smi" if "WSL_DISTRO_NAME" in env else "/usr/bin/nvidia-smi"
    cmd = [
        smi,
        "--query-gpu=name,memory.total,driver_version,compute_cap",
        "--format=csv,noheader,nounits",
    ]
    try:
        result = run(cmd, capture_output=True, text=True, timeout=15, check=False)
        line = result.stdout.splitlines()[0]
        name, vram, driver, compute = (part.strip() for part in line.rsplit(",", 3))
        info = GpuInfo(name, int(float(vram)), version(driver), version(compute))
    except (OSError, subprocess.SubprocessError, IndexError, ValueError):
        return None
    return info if result.returncode == 0 else None


def version(text: str) -> tuple[int, ...]:
    return tuple(int(n) for n in text.split("."))


def gpu_capable(info: GpuInfo | None) -> bool:
    return (
        info is not None
        and info.vram_mib >= MIN_GPU_VRAM_MIB
        and info.driver >= MIN_GPU_DRIVER
        and info.compute >= MIN_GPU_COMPUTE
    )


def sync_gpu_group(
    root: Path = APP_ROOT, run: Run = subprocess.run, platform: str = sys.platform
) -> bool:
    # The installer's environment (UV_* settings, cleared variables) is inherited unchanged.
    python = "{}.{}.{}".format(
        *sys.version_info[:3]
    )  # as the installer's sync, so UV_PYTHON can't recreate .venv
    cmd = [
        str(root / ".uv" / "uv.exe") if platform == "win32" else "uv",  # Linux: the user's own uv
        "sync",
        "--frozen",
        "--no-dev",
        "--group",
        "gpu",
        "--python",
        python,
    ]
    return run(cmd, cwd=root, check=False).returncode == 0


def tls_context(context: ssl.SSLContext | None = None) -> ssl.SSLContext:
    """System roots plus certifi's. Python reads only the roots already in the Windows store; a
    fresh Windows adds most (huggingface.co's Amazon root too) only when it checks a chain."""
    context = context or ssl.create_default_context()
    context.load_verify_locations(certifi.where())
    return context


def open_url(url: str) -> IO[bytes]:
    # Only https URLs built from models.py pins; urllib honours HTTPS_PROXY.
    return urllib.request.urlopen(url, context=tls_context(), timeout=60)  # noqa: S310  # nosec B310


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


def download(url: str, dest: Path, expected: str, fetch: Fetch = open_url) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    partial = dest.with_name(dest.name + ".partial")
    digest = hashlib.sha256()
    done = 0
    try:
        with fetch(url) as resp, open(partial, "wb") as out:
            total_mb = (getattr(resp, "length", None) or 0) >> 20
            while chunk := resp.read(CHUNK):
                out.write(chunk)
                digest.update(chunk)
                done += len(chunk)
                if done % LOG_EVERY < len(chunk):
                    log.info("  %s: %d / %d MB", dest.name, done >> 20, total_mb)
    except BaseException:
        partial.unlink(missing_ok=True)
        raise
    actual = digest.hexdigest()
    if actual != expected:
        partial.unlink()
        raise ChecksumError(f"{dest}: expected SHA-256 {expected}, got {actual}")
    partial.replace(dest)


def ensure_model(pin: ModelPin, folder: Path, fetch: Fetch = open_url) -> None:
    for name, expected in pin.files.items():
        dest = folder / name
        if dest.is_file() and sha256_of(dest) == expected:
            log.info("  already downloaded and checked: %s", name)
            continue
        log.info("  downloading %s ...", name)
        download(pin.url(name), dest, expected, fetch)


DETACHED = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP: no console/Ctrl+C


def start_app(
    env: Mapping[str, str] = os.environ,
    run: Run = subprocess.Popen,
    platform: str = sys.platform,
    python: str = sys.executable,
    root: Path = APP_ROOT,
) -> None:
    """What Transcribe.bat does; skipped under CI (release CI, Scoop, the winget Sandbox test)."""
    if platform != "win32" or "CI" in env:
        return
    log.info("Starting Transcribe Offline ...")
    try:
        run(
            [str(Path(python).with_name("pythonw.exe")), "-m", "transcribe_offline"],
            cwd=root,
            creationflags=DETACHED,
        )
    except OSError as exc:  # setup itself succeeded; Transcribe.bat still starts the app
        log.warning("Could not start the app: %s", exc)


SHORTCUT_PS = (
    "$s = (New-Object -ComObject WScript.Shell).CreateShortcut($env:TO_LINK); "
    "$s.TargetPath = $env:TO_TARGET; $s.Arguments = '-m transcribe_offline'; "
    "$s.WorkingDirectory = $env:TO_CWD; $s.Save()"
)


def add_start_menu_shortcut(
    env: Mapping[str, str] = os.environ,
    run: Run = subprocess.run,
    platform: str = sys.platform,
    python: str = sys.executable,
    root: Path = APP_ROOT,
) -> None:
    """Start-menu shortcut to what start_app runs; skipped under CI (Scoop makes its own)."""
    if platform != "win32" or "CI" in env or "APPDATA" not in env:
        return
    windows = env.get("SystemRoot", "C:\\Windows")
    powershell = str(Path(windows, "System32", "WindowsPowerShell", "v1.0", "powershell.exe"))
    programs = Path(env["APPDATA"], "Microsoft", "Windows", "Start Menu", "Programs")
    paths = {
        "TO_LINK": str(programs / "Transcribe Offline.lnk"),
        "TO_TARGET": str(Path(python).with_name("pythonw.exe")),
        "TO_CWD": str(root),
    }
    try:
        run(
            [powershell, "-NoProfile", "-NonInteractive", "-Command", SHORTCUT_PS],
            env={**env, **paths},
            capture_output=True,
            timeout=60,
            check=True,
        )
    except (OSError, subprocess.SubprocessError) as exc:  # setup itself succeeded
        log.warning("Could not add the Start-menu shortcut: %s", exc)
        return
    log.info("Added Transcribe Offline to the Start menu.")


def long_path(path: PurePath, platform: str = sys.platform) -> str:
    """Windows: the \\\\?\\ prefix reaches paths over 259 characters, LongPathsEnabled or not."""
    return "\\\\?\\" + str(path) if platform == "win32" else str(path)


def prune(
    root: Path = APP_ROOT, base: Path = Path(sys.base_prefix), platform: str = sys.platform
) -> None:
    """Deletes what the app never runs and winget can't uninstall (paths over 259 characters):
    uv's cache, and pip of a Python uv installed in this folder (never Linux's own uv's)."""
    doomed = [root / ".uv" / "cache"]
    if root / ".uv" / "python" in base.parents:
        site = base / "Lib" / "site-packages"
        doomed += [site / "pip", *site.glob("pip-*.dist-info")]
    for path in doomed:
        if path.exists():
            try:
                shutil.rmtree(long_path(path, platform))
            except OSError as exc:  # setup itself succeeded
                log.warning("Could not delete %s, so winget uninstall may fail: %s", path, exc)


def main(
    root: Path = MODELS_ROOT,
    fetch: Fetch = open_url,
    detect: Callable[[], GpuInfo | None] = detect_gpu,
    sync: Callable[[], bool] = sync_gpu_group,
    shortcut: Callable[[], None] = add_start_menu_shortcut,
    start: Callable[[], None] = start_app,
    tidy: Callable[[], None] = prune,
) -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stdout)
    info = detect()
    if not gpu_capable(info):
        log.info("%s: the app will use the processor (CPU).", info or "No NVIDIA graphics card")
    else:
        log.info("%s: downloading the libraries that let the app use it (about 1.3 GB) ...", info)
        if not sync():
            log.error("Installing the graphics card libraries failed; run setup again.")
            return 1
    names = {code: name for name, code in LANGUAGES.items()}
    try:
        for model_dir, pin in MODELS.items():
            log.info(
                "%s speech model, huggingface.co/%s at %s:", names[model_dir], pin.repo, pin.commit
            )
            ensure_model(pin, root / model_dir, fetch)
    except ChecksumError as exc:
        log.error("A download did not match its pinned SHA-256 and was deleted: %s", exc)
        return 1
    except (OSError, http.client.HTTPException) as exc:
        log.error("Download failed (check the internet connection, then run setup again): %s", exc)
        return 1
    log.info("All files are downloaded and checked; from now on the app works offline.")
    tidy()
    shortcut()
    start()
    return 0


if __name__ == "__main__":
    sys.exit(main())
