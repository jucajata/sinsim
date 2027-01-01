"""Regla de la fecha de puesta en operación (FR-110, S51) y su lectura desde PARATEC."""

from __future__ import annotations

from datetime import date

import pandas as pd
import pytest

from sinsim.adapters.sources_to_pandapower import generators, lines, shunts, trafos
from sinsim.adapters.sources_to_pandapower._common import to_iso_date
from sinsim.domain.commissioning import starts_after
from sinsim.domain.entities import Island
from sinsim.domain.shortcircuit import units_sha256
from sinsim.services.commissioning import commissioned_or_all, not_yet_commissioned
from sinsim.services.islands import buses_reconnected_by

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


@pytest.mark.parametrize(
    ("p_mw", "p_max", "late", "expected"),
    [
        (50.0, 50.0, ["B"], ["A"]),  # la que ya opera alcanza justo
        (50.1, 50.0, ["B"], ["A", "B"]),  # no alcanza: la tardía ya generaba
        (50.1, None, ["B"], ["A"]),  # sin capacidad publicada no se puede comprobar
        (10.0, 50.0, ["A", "B"], ["A", "B"]),  # ninguna opera todavía
        (500.0, 50.0, [], ["A", "B"]),  # sin tardías no hay conflicto
    ],
)
def test_commissioned_or_all_keeps_late_units_only_when_needed(p_mw, p_max, late, expected):
    df = pd.DataFrame(
        {
            "unit": ["A", "B"],
            "p_max_mw": [p_max, 50.0],
            "commissioning_date": ["2026-10-10" if u in late else "2026-10-08" for u in "AB"],
        }
    )
    units, conflict = commissioned_or_all(df, ON, p_mw)
    assert units.unit.tolist() == expected
    assert conflict is bool(set(expected) & set(late))
    empty, conflict = commissioned_or_all(df.iloc[:0], ON, p_mw)
    assert empty.empty and conflict is False


def test_buses_reconnected_by_ignores_islands_that_the_links_do_not_join():
    islands = [
        Island(
            island_id=i,
            n_buses=len(buses),
            buses=buses,
            p_gen_lost_mw=0.0,
            p_demand_lost_mw=0.0,
            energized=i == 0,
        )
        for i, buses in enumerate([["A", "B"], ["C", "D"], ["E"], ["F"]])
    ]
    # X solo existe en los enlaces; E y F se unen entre sí, pero no con la isla energizada.
    links = [("B", "X"), ("X", "C"), ("E", "F")]
    assert buses_reconnected_by(islands, links) == {"C", "D"}
    assert buses_reconnected_by(islands, []) == set()


def test_units_hash_depends_on_the_commissioning_date():
    """Un `sc.json` calculado sin la fecha deja de estar vigente (FR-071, FR-110)."""
    df = pd.DataFrame({"unit_id": ["A"], "commissioning_date": ["2026-10-08"]})
    other = df.assign(commissioning_date="2026-10-10")
    hashes = {units_sha256(d) for d in (df, other, df.drop(columns="commissioning_date"))}
    assert len(hashes) == 3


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
