"""Tests that the udev rule opens the vendor interface and no typing interface."""

from __future__ import annotations

import re
from fnmatch import fnmatchcase
from pathlib import Path

import pytest

RULE_FILES = list((Path(__file__).parents[1] / "packaging").glob("*.rules"))


def test_rule_only_grants_seat_access_and_sorts_before_logind() -> None:
    assert [path.name for path in RULE_FILES] == ["70-everest-max.rules"]
    rules = [ln for ln in RULE_FILES[0].read_text().splitlines() if ln and ln[0] != "#"]
    assert len(rules) == 1
    assert rules[0].startswith('SUBSYSTEM=="hidraw", ')
    assert rules[0].endswith(', TAG+="uaccess"')
    assert "MODE" not in rules[0] and "GROUP" not in rules[0]


@pytest.mark.parametrize(
    ("interface", "matches"),
    [
        ("ic03isc01ip01in00", False),
        ("ic03isc00ip00in01", False),
        ("ic03isc00ip00in02", False),
        ("ic03isc00ip00in03", True),
    ],
)
def test_rule_matches_the_vendor_interface_only(interface: str, matches: bool) -> None:
    pattern = re.search(r'ATTRS\{modalias\}=="([^"]+)"', RULE_FILES[0].read_text())
    assert pattern is not None
    for firmware in ("0057", "0060"):
        modalias = f"usb:v3282p0001d{firmware}dc00dsc00dp00{interface}"
        assert fnmatchcase(modalias, pattern.group(1)) is matches
