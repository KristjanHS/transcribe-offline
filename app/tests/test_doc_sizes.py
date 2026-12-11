import re
from pathlib import Path

REPO = Path(__file__).parents[2]
PY_CLAIM = re.compile(r"(\d+) lines of Python in `app/transcribe_offline/`")
CS_CLAIM = re.compile(r"`installer/Setup\.cs`, (\d+) lines")


def lines(path: Path) -> int:
    return path.read_bytes().count(b"\n")  # what wc -l counts, CRLF checkouts included


def test_security_md_line_counts_match_the_code() -> None:
    # Pins SECURITY.md's two size claims to `wc -l` of app/transcribe_offline/*.py and Setup.cs.
    text = (REPO / "SECURITY.md").read_text(encoding="utf-8")
    py, cs = PY_CLAIM.search(text), CS_CLAIM.search(text)
    assert py and cs, "SECURITY.md size sentence not found; update the regexes with it"
    py_real = sum(lines(p) for p in (REPO / "app/transcribe_offline").glob("*.py"))
    cs_real = lines(REPO / "installer/Setup.cs")
    assert (int(py[1]), int(cs[1])) == (py_real, cs_real), "SECURITY.md (py, cs) vs wc -l"
