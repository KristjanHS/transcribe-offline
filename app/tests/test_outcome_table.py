"""README outcome rows equal `scripts/outcome_stats.py` over the history before its last edit.

The figures cover the parent of the commit that last edited README.md (HEAD while README.md has
uncommitted edits), so unrelated commits never stale them; editing README.md refreshes them.
"""

import re
import subprocess  # noqa: TID251  # test-only: runs git via the stats script; never imported by the app
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).parents[2]
STATS = "scripts/outcome_stats.py"


def run(*cmd: str) -> str:
    return subprocess.run(cmd, cwd=REPO, capture_output=True, text=True, check=True).stdout  # noqa: S603


def stats_rev() -> str:
    if run("git", "status", "--porcelain", "--", "README.md"):
        return "HEAD"
    return run("git", "log", "-1", "--format=%H", "--", "README.md").strip() + "^"


def test_readme_outcome_rows_match_the_stats_script() -> None:
    shallow = not (REPO / ".git").exists() or run("git", "rev-parse", "--is-shallow-repository")
    if shallow != "false\n":
        pytest.skip("needs the full git history; CI checks out a shallow clone")
    rev = stats_rev()
    out = run(sys.executable, "-I", STATS, rev)
    rows = dict(line.split(": ", 1) for line in out.splitlines())
    readme = (REPO / "README.md").read_text(encoding="utf-8")
    assert rows, f"{STATS} printed no rows"
    for label, value in rows.items():
        cell = re.search(rf"^\| {re.escape(label)} \| ([^|]+?) \|", readme, re.M)
        assert cell, f"README.md has no outcome row {label!r}"
        assert cell[1] == value, f"README {label!r}: {cell[1]}, `{STATS} {rev}`: {value}"
