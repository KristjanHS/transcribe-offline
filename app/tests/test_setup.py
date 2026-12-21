import hashlib
import io
import ssl
import sys
from collections.abc import Callable
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import IO, Any

import pytest

from transcribe_offline import setup
from transcribe_offline.models import MODELS, MODELS_ROOT, REQUIRED_FILES, ModelPin

DATA = b"model bytes" * 1000
GOOD = hashlib.sha256(DATA).hexdigest()


def serve(url: str) -> IO[bytes]:
    return io.BytesIO(DATA)


def refuse(url: str) -> IO[bytes]:
    raise AssertionError(f"unexpected fetch: {url}")


def test_every_pin_covers_the_required_files() -> None:
    for pin in MODELS.values():
        assert sorted(pin.files) == sorted(REQUIRED_FILES)
        assert pin.url("model.bin").startswith("https://huggingface.co/")
        assert pin.commit in pin.url("model.bin")


def test_download_good_hash(tmp_path: Path) -> None:
    dest = tmp_path / "et" / "model.bin"
    setup.download("https://x/model.bin", dest, GOOD, fetch=serve)
    assert dest.read_bytes() == DATA
    assert not dest.with_name("model.bin.partial").exists()


def test_download_bad_hash_deletes_file(tmp_path: Path) -> None:
    dest = tmp_path / "model.bin"
    with pytest.raises(setup.ChecksumError, match="model.bin"):
        setup.download("https://x/model.bin", dest, "0" * 64, fetch=serve)
    assert list(tmp_path.iterdir()) == []


def test_leftover_partial_is_replaced(tmp_path: Path) -> None:
    dest = tmp_path / "model.bin"
    dest.with_name("model.bin.partial").write_bytes(b"truncated")
    setup.download("https://x/model.bin", dest, GOOD, fetch=serve)
    assert dest.read_bytes() == DATA
    assert list(tmp_path.iterdir()) == [dest]


def test_ensure_model_skips_verified_and_refetches_corrupt(tmp_path: Path) -> None:
    pin = ModelPin(repo="r/m", commit="c0ffee", subfolder="", files={"model.bin": GOOD})
    (tmp_path / "model.bin").write_bytes(DATA)
    setup.ensure_model(pin, tmp_path, fetch=refuse)
    (tmp_path / "model.bin").write_bytes(b"corrupt")
    setup.ensure_model(pin, tmp_path, fetch=serve)
    assert (tmp_path / "model.bin").read_bytes() == DATA


class FakeRun:
    def __init__(self, stdout: str = "", returncode: int = 0) -> None:
        self.stdout, self.returncode = stdout, returncode
        self.cmd: list[str] = []
        self.kwargs: dict[str, Any] = {}

    def __call__(self, cmd: list[str], **kwargs: Any) -> Any:
        self.cmd, self.kwargs = cmd, kwargs
        return self


def test_detect_gpu_reads_first_gpu_from_system32_nvidia_smi() -> None:
    run = FakeRun(
        "NVIDIA GeForce RTX 3060, Laptop, 12288, 560.94, 8.6\nTesla T4, 15360, 560.94, 7.5\n"
    )
    info = setup.detect_gpu({"SystemRoot": "D:\\Win"}, run=run, platform="win32")
    assert info == setup.GpuInfo("NVIDIA GeForce RTX 3060, Laptop", 12288, (560, 94), (8, 6))
    assert run.cmd[0].startswith("D:\\Win") and run.cmd[0].endswith("nvidia-smi.exe")
    assert str(info) == "NVIDIA GeForce RTX 3060, Laptop (12 GB, driver 560.94)"


@pytest.mark.parametrize(
    ("env", "smi"),
    [({"WSL_DISTRO_NAME": "Ubuntu"}, "/usr/lib/wsl/lib/nvidia-smi"), ({}, "/usr/bin/nvidia-smi")],
)
def test_detect_gpu_on_linux_runs_the_drivers_nvidia_smi(env: dict[str, str], smi: str) -> None:
    run = FakeRun("NVIDIA GeForce RTX 3070 Laptop GPU, 8192, 610.88, 8.6\n")
    info = setup.detect_gpu(env, run=run, platform="linux")
    assert info is not None and info.driver == (610, 88)
    assert run.cmd[0] == smi


@pytest.mark.parametrize(
    ("stdout", "returncode"),
    [
        ("", 0),
        ("RTX 3060, [N/A], 560.94, 8.6\n", 0),
        ("RTX 3060, 12288, 560.94\n", 0),  # a driver without the compute_cap field
        ("RTX 3060, 12288, 560.94, 8.6\n", 9),
    ],
    ids=["no-output", "unparsable", "no-compute-cap", "exit-code"],
)
def test_detect_gpu_any_doubt_is_none(stdout: str, returncode: int) -> None:
    assert setup.detect_gpu({}, run=FakeRun(stdout, returncode)) is None


def test_detect_gpu_missing_tool_is_none() -> None:
    def run(*_a: Any, **_kw: Any) -> Any:
        raise FileNotFoundError("nvidia-smi")

    assert setup.detect_gpu({}, run=run) is None


@pytest.mark.parametrize(
    ("info", "capable"),
    [
        (setup.GpuInfo("RTX 3050", 4096, (528, 33), (8, 6)), True),
        (setup.GpuInfo("RTX 3050", 4096, (528, 24), (8, 6)), False),  # below CUDA 12 on Windows
        (setup.GpuInfo("RTX 3050", 4096, (525, 60, 13), (8, 6)), False),  # Linux CUDA 12 floor
        (setup.GpuInfo("GTX 1050", 3072, (560, 94), (6, 1)), False),  # too little VRAM
        (setup.GpuInfo("GTX 1070", 8192, (560, 94), (6, 1)), False),  # Pascal: no float16
        (None, False),
    ],
)
def test_gpu_capable_needs_driver_and_vram(info: setup.GpuInfo | None, capable: bool) -> None:
    assert setup.gpu_capable(info) is capable


def test_sync_gpu_group_runs_bundled_uv_frozen(tmp_path: Path) -> None:
    run = FakeRun(returncode=1)
    assert setup.sync_gpu_group(tmp_path, run=run, platform="win32") is False
    assert run.cmd == [
        str(tmp_path / ".uv" / "uv.exe"),
        "sync",
        "--frozen",
        "--no-dev",
        "--group",
        "gpu",
        "--python",
        "{}.{}.{}".format(*sys.version_info[:3]),
    ]
    assert run.kwargs["cwd"] == tmp_path
    setup.sync_gpu_group(tmp_path, run=run, platform="linux")
    assert run.cmd[0] == "uv"  # the user's own uv, on PATH


def test_start_app_opens_the_venv_pythonw_detached_on_windows_outside_ci(tmp_path: Path) -> None:
    python = str(tmp_path / ".venv" / "Scripts" / "python.exe")
    run = FakeRun()
    setup.start_app(env={}, run=run, platform="win32", python=python, root=tmp_path)
    assert run.cmd == [
        str(tmp_path / ".venv" / "Scripts" / "pythonw.exe"),
        "-m",
        "transcribe_offline",
    ]
    assert run.kwargs == {"cwd": tmp_path, "creationflags": setup.DETACHED}
    for env, platform in (({"CI": "1"}, "win32"), ({}, "linux")):
        skipped = FakeRun()
        setup.start_app(env=env, run=skipped, platform=platform, python=python, root=tmp_path)
        assert skipped.cmd == []


def test_start_menu_shortcut_runs_the_venv_pythonw_on_windows_outside_ci(tmp_path: Path) -> None:
    python = str(tmp_path / ".venv" / "Scripts" / "python.exe")
    env = {"APPDATA": "C:\\Users\\u\\AppData\\Roaming", "SystemRoot": "D:\\Win"}
    run = FakeRun()
    setup.add_start_menu_shortcut(env=env, run=run, platform="win32", python=python, root=tmp_path)
    powershell = Path("D:\\Win", "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
    flags = ["-NoProfile", "-NonInteractive", "-Command"]
    assert run.cmd == [str(powershell), *flags, setup.SHORTCUT_PS]
    programs = Path(env["APPDATA"], "Microsoft", "Windows", "Start Menu", "Programs")
    assert run.kwargs["env"] | env == run.kwargs["env"]
    assert run.kwargs["env"]["TO_LINK"] == str(programs / "Transcribe Offline.lnk")
    assert run.kwargs["env"]["TO_TARGET"] == str(tmp_path / ".venv" / "Scripts" / "pythonw.exe")
    assert run.kwargs["env"]["TO_CWD"] == str(tmp_path)
    assert run.kwargs["check"] is True  # a failing PowerShell must reach the warning
    for skip_env, platform in ((env | {"CI": "1"}, "win32"), (env, "linux")):
        skipped = FakeRun()
        setup.add_start_menu_shortcut(env=skip_env, run=skipped, platform=platform, python=python)
        assert skipped.cmd == []


def test_start_menu_shortcut_failure_only_warns(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    def fail(cmd: list[str], **kwargs: Any) -> Any:
        raise OSError("powershell blocked")

    env = {"APPDATA": str(tmp_path)}
    setup.add_start_menu_shortcut(env=env, run=fail, platform="win32", root=tmp_path)
    assert "Could not add the Start-menu shortcut: powershell blocked" in caplog.text


def fail_fetch(url: str) -> IO[bytes]:
    raise OSError("offline")


def no_start() -> None:
    raise AssertionError("app started or shortcut added after a failed setup")


def test_main_capable_gpu_syncs_before_models_and_stops_if_sync_fails(tmp_path: Path) -> None:
    def gpu() -> setup.GpuInfo:
        return setup.GpuInfo("RTX 3060", 12288, (560, 94), (8, 6))

    failed = setup.main(
        tmp_path, refuse, detect=gpu, sync=lambda: False, shortcut=no_start, start=no_start
    )
    assert failed == 1


def test_main_without_gpu_skips_sync(tmp_path: Path) -> None:
    def no_sync() -> bool:
        raise AssertionError("gpu group synced without a capable GPU")

    failed = setup.main(
        tmp_path, fail_fetch, detect=lambda: None, sync=no_sync, shortcut=no_start, start=no_start
    )
    assert failed == 1


@pytest.mark.slow
def test_main_adds_the_shortcut_then_starts_the_app_once_the_installed_models_verify() -> None:
    done: list[str] = []

    def step(name: str) -> Callable[[], None]:
        return lambda: done.append(name)

    shortcut, start, tidy = step("shortcut"), step("start"), step("tidy")
    failed = setup.main(
        MODELS_ROOT, refuse, detect=lambda: None, shortcut=shortcut, start=start, tidy=tidy
    )
    assert failed == 0
    assert done == ["tidy", "shortcut", "start"]


def python_with_pip(base: Path) -> Path:
    site = base / "Lib" / "site-packages"
    for name in ("pip", "pip-26.2.1.dist-info", "other"):
        (site / name).mkdir(parents=True)
        (site / name / "f.py").write_text("")
    return site


def test_prune_deletes_uv_cache_and_pip_only_from_a_python_inside_the_app_folder(
    tmp_path: Path,
) -> None:
    root = tmp_path / "app"
    (root / ".uv" / "cache" / "archive-v0").mkdir(parents=True)
    inside = python_with_pip(root / ".uv" / "python" / "cpython-3.12-windows-x86_64-none")
    outside = python_with_pip(tmp_path / "user-python")
    setup.prune(root, inside.parents[1])  # the real platform: CI's Windows leg deletes via \\?\
    setup.prune(root, outside.parents[1])
    assert not (root / ".uv" / "cache").exists()
    assert sorted(p.name for p in inside.iterdir()) == ["other"]
    assert sorted(p.name for p in outside.iterdir()) == ["other", "pip", "pip-26.2.1.dist-info"]


def test_long_path_prefixes_windows_paths_only() -> None:
    path = PureWindowsPath("C:/Users/PC/app/.uv")
    assert setup.long_path(path, "win32") == "\\\\?\\C:\\Users\\PC\\app\\.uv"
    # Pure paths pin the flavour: a bare Path is a WindowsPath on CI's Windows leg.
    assert setup.long_path(PurePosixPath("/home/u/app"), "linux") == "/home/u/app"


def test_tls_context_adds_roots_a_fresh_windows_store_lacks() -> None:
    bare = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)  # no roots: a fresh Windows lacks Amazon's
    context = setup.tls_context(bare)
    subjects = [str(cert["subject"]) for cert in context.get_ca_certs()]
    assert any("'Amazon Root CA 1'" in subject for subject in subjects)  # huggingface.co's root
    assert context is bare  # added to, not replaced: the system roots stay
    assert context.verify_mode == ssl.CERT_REQUIRED and context.check_hostname
