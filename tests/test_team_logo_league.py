"""Shared abbreviations must not steal the other league's logo."""

from __future__ import annotations

import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
MARKS = json.loads((ROOT / "apps" / "web" / "lib" / "team-marks.json").read_text(encoding="utf-8"))


def test_buffalo_has_separate_nfl_and_cfb_marks():
    bills = MARKS["buffalo bills"]
    bulls = MARKS["buffalo"]
    assert bills["abbr"] == "BUF"
    assert bulls["abbr"] == "BUF"
    assert "nfl/500/buf" in bills["logo"]
    assert bulls["logo"].endswith("/2084.png")
    assert bulls["nick"] == "Bulls"


def test_other_shared_abbrs_keep_college_marks():
    for name, abbr, nick in (
        ("cincinnati", "CIN", "Bearcats"),
        ("houston", "HOU", "Cougars"),
        ("miami", "MIA", "Hurricanes"),
    ):
        row = MARKS[name]
        assert row["abbr"] == abbr
        assert row["nick"] == nick
        assert "/ncaa/" in row["logo"]
