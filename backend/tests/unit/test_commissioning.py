"""Regla de la fecha de puesta en operación (FR-110, S51) y su lectura desde PARATEC."""

from __future__ import annotations

from datetime import date

import pandas as pd
import pytest

from sinsim.adapters.sources_to_pandapower import generators, lines, shunts, trafos
from sinsim.adapters.sources_to_pandapower._common import to_iso_date
from sinsim.domain.commissioning import starts_after
from sinsim.services.commissioning import commissioned_or_all, not_yet_commissioned

ON = date(2026, 10, 9)


@pytest.mark.parametrize(
    ("fpo", "expected"),
    [
        ("2026-10-08", False),
        ("2026-10-09", False),  # el mismo día del despacho: ya entra
        ("2026-10-10", True),
        (None, False),  # sin fecha: se mantiene
    ],
)
def test_starts_after(fpo, expected):
    assert starts_after(fpo, ON) is expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("2026-10-18T00:00:00", "2026-10-18"),
        ("2026-09-26", "2026-09-26"),
        (" 2026-09-26 ", "2026-09-26"),
        ("-", None),
        ("", None),
        (None, None),
        ("18/10/2026", None),
        ("2026-13-40", None),
        (20261018, None),
    ],
)
def test_to_iso_date_formats_seen_in_paratec(raw, expected):
    assert to_iso_date(raw) == expected


def test_not_yet_commissioned_tolerates_every_missing_marker():
    df = pd.DataFrame({"commissioning_date": ["2026-10-10", "2026-10-09", None, float("nan")]})
    assert not_yet_commissioned(df, ON).tolist() == [True, False, False, False]
    assert not_yet_commissioned(df.iloc[:0], ON).tolist() == []


def test_commissioned_or_all_keeps_everything_only_when_nothing_has_started():
    df = pd.DataFrame({"unit": ["A", "B"], "commissioning_date": ["2026-10-08", "2026-10-10"]})
    units, conflict = commissioned_or_all(df, ON)
    assert units.unit.tolist() == ["A"] and conflict is False
    units, conflict = commissioned_or_all(df[df.unit == "B"], ON)
    assert units.unit.tolist() == ["B"] and conflict is True
    units, conflict = commissioned_or_all(df.iloc[:0], ON)
    assert units.empty and conflict is False


def test_parsers_read_the_field_of_each_entity():
    """PARATEC usa `fpoDate` en todo menos en los condensadores (`dateFpo`)."""
    fpo = {"fpoDate": "2026-10-18T00:00:00"}
    declared = {"X": (230.0,)}
    expected = ["2026-10-18"]
    assert lines.parse_lines([fpo], {}, declared).commissioning_date.tolist() == expected
    two = {**fpo, "windingsList": [{"nomVoltage": v, "nomCapacity": 10} for v in (230, 115)]}
    three = {**fpo, "windingsList": [{"nomVoltage": v, "nomCapacity": 9} for v in (230, 115, 13.8)]}
    t2, t3 = trafos.parse_transformers([two, three], declared)
    assert t2.commissioning_date.tolist() == t3.commissioning_date.tolist() == expected
    gens = generators.parse_generators([fpo], [fpo], [fpo], [fpo], declared)
    assert gens.commissioning_date.tolist() == expected * 4
    assert shunts.parse_svc_statcom([fpo], declared).commissioning_date.tolist() == expected
    sh = shunts.parse_shunts([fpo], [{"dateFpo": "2014-12-04T00:00:00"}], declared)
    assert sh.commissioning_date.tolist() == ["2026-10-18", "2014-12-04"]
