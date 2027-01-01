"""Snapshots anteriores reciben `ltc` y `maneuverable` desde `raw/` sin modificarse (spec 005, T504)."""

from __future__ import annotations

from pathlib import Path

from sinsim.adapters.storage.snapshots import ParquetSnapshotRepository
from sinsim.scraper.writer import sha256_file
from tests.conftest import SNAPSHOT_DATE


def _checksums(root: Path) -> dict[str, str]:
    return {p.relative_to(root).as_posix(): sha256_file(p) for p in root.rglob("*") if p.is_file()}


def test_new_snapshots_carry_ltc_and_maneuverable(fixture_snapshot):
    t = fixture_snapshot.tables
    assert "ltc" in t.trafos2w.columns and "ltc" in t.trafos3w.columns
    assert "maneuverable" in t.shunts.columns
    assert t.shunts[t.shunts.kind == "capacitor"].maneuverable.all()


def test_older_snapshot_gets_ltc_and_maneuverable_from_raw_without_writing(snapshot_root: Path):
    repo = ParquetSnapshotRepository(snapshot_root)
    before = _checksums(snapshot_root / SNAPSHOT_DATE.isoformat())
    t = repo.load(SNAPSHOT_DATE).tables
    t2, t3, sh = repo._with_voltage_control_attrs_from_raw(
        t.trafos2w.drop(columns=["ltc"]),
        t.trafos3w.drop(columns=["ltc"]),
        t.shunts.drop(columns=["maneuverable"]),
        SNAPSHOT_DATE,
    )
    assert t2.ltc.dtype == bool and t3.ltc.dtype == bool
    assert t2.ltc.tolist() == t.trafos2w.ltc.astype(bool).tolist()
    assert sh.maneuverable.tolist() == t.shunts.maneuverable.astype(bool).tolist()
    assert _checksums(snapshot_root / SNAPSHOT_DATE.isoformat()) == before
