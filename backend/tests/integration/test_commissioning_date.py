"""Equipos con fecha de puesta en operación posterior al despacho (FR-110, S51).

Sin flujos: solo se construye el caso y la red de cortocircuito sobre el snapshot de fixtures
(despacho del 2026-10-20), con fechas cambiadas en memoria.
"""

from __future__ import annotations

import dataclasses
from pathlib import Path

import pandapower as pp
import pytest

from sinsim.adapters.storage.snapshots import ParquetSnapshotRepository
from sinsim.config import load_config, sinsim_version
from sinsim.scraper.writer import sha256_file
from sinsim.services import sc
from sinsim.services.build_case import build_case
from tests.conftest import SNAPSHOT_DATE

BEFORE, SAME, AFTER = "2026-10-19", "2026-10-20", "2026-10-21"
TABLES = ("lines", "trafos2w", "trafos3w", "generators", "shunts", "svc_statcom")
ID_COL = {
    "lines": "line_id",
    "trafos2w": "trafo_id",
    "trafos3w": "trafo_id",
    "generators": "unit_id",
    "shunts": "shunt_id",
    "svc_statcom": "id",
}


def with_dates(snapshot, changes: dict[str, dict[str, str | None]]):
    """Copia del snapshot con otra fecha de puesta en operación en los elementos dados."""
    new = {}
    for table, dates in changes.items():
        df = getattr(snapshot.tables, table).copy()
        ids = df[ID_COL[table]]
        assert set(dates) <= set(ids), set(dates) - set(ids)
        df["commissioning_date"] = [
            dates.get(i, d) for i, d in zip(ids, df.commissioning_date, strict=True)
        ]
        new[table] = df
    return dataclasses.replace(snapshot, tables=dataclasses.replace(snapshot.tables, **new))


def build(snapshot, equivalences):
    return build_case(
        snapshot=snapshot,
        dispatch_snapshot=snapshot,
        period=19,
        equivalences=equivalences,
        cfg=load_config(),
        sinsim_version=sinsim_version(),
    )


def names(net, table: str) -> set[str]:
    return set(net[table]["name"].astype(str))


@pytest.fixture(scope="module")
def base(fixture_snapshot, equivalences_repo):
    return build(fixture_snapshot, equivalences_repo)


# --- Relleno desde raw/ ---------------------------------------------------------------


def test_older_snapshot_gets_the_date_from_raw_without_writing(snapshot_root: Path):
    repo = ParquetSnapshotRepository(snapshot_root)
    folder = snapshot_root / SNAPSHOT_DATE.isoformat()
    before = {p: sha256_file(p) for p in folder.rglob("*") if p.is_file()}
    t = repo.load(SNAPSHOT_DATE).tables
    full = {name: getattr(t, name) for name in TABLES}
    assert all("commissioning_date" in df.columns for df in full.values())
    old = {name: df.drop(columns=["commissioning_date"]) for name, df in full.items()}
    filled = repo._with_commissioning_dates_from_raw(old, SNAPSHOT_DATE)
    for name in TABLES:
        got = filled[name].commissioning_date
        want = full[name].commissioning_date
        assert got.notna().any(), name
        assert got.where(got.notna(), None).tolist() == want.where(want.notna(), None).tolist()
    assert {p: sha256_file(p) for p in folder.rglob("*") if p.is_file()} == before


# --- Construcción del caso ------------------------------------------------------------


def test_included_date_excludes_nothing(base):
    q = base.case.quality
    assert not [n for n in q.not_modeled if "entra en operación" in n.reason]
    assert q.dispatched_before_commissioning == []


def test_network_equipment_before_same_after_and_missing(fixture_snapshot, equivalences_repo, base):
    """Líneas, transformadores, shunts y SVC: solo sale del modelo la fecha posterior."""
    in_net = set().union(
        *(names(base.net, n) for n in ("line", "trafo", "trafo3w", "shunt", "gen"))
    )
    dates = (BEFORE, SAME, AFTER, None)
    changes: dict[str, dict[str, str | None]] = {}
    for table in ("lines", "trafos2w", "trafos3w", "shunts", "svc_statcom"):
        ids = [i for i in getattr(fixture_snapshot.tables, table)[ID_COL[table]] if i in in_net]
        # Solo hay tres SVC/STATCOM en el modelo: su caso sin fecha va con los shunts.
        changes[table] = dict(zip(ids, dates, strict=False))
        assert len(changes[table]) >= 3, table
    built = build(with_dates(fixture_snapshot, changes), equivalences_repo)
    q = built.case.quality
    now = set().union(*(names(built.net, n) for n in ("line", "trafo", "trafo3w", "shunt", "gen")))
    excluded = {n.element: n.reason for n in q.not_modeled if "entra en operación" in n.reason}
    undated = {e for m in q.missing_commissioning_date for e in m.elements}
    for elements in changes.values():
        for element, fpo in elements.items():
            assert (element in now) is (fpo != AFTER), element
            assert (element in excluded) is (fpo == AFTER), element
            assert (element in undated) is (fpo is None), element
    assert len(excluded) == len(changes)
    assert all(AFTER in r and SAME in r for r in excluded.values())


def test_frontier_ignores_late_transformers_but_keeps_dispatched_generation(
    fixture_snapshot, equivalences_repo, base
):
    """Sin el transformador de frontera la demanda queda no ubicada; lo despachado se conserva."""
    t = fixture_snapshot.tables
    transfers = base.case.quality.transfers
    gen = next(x for x in transfers if x.kind == "gen" and x.p_mw > 0)
    demand = next(x for x in transfers if x.kind == "demand")
    subs = tuple(f"{x.from_bus.split('|')[0]}|" for x in (gen, demand))
    late = {
        name: {i: AFTER for i in df.trafo_id[df.hv_bus.astype(str).str.startswith(subs)]}
        for name, df in (("trafos2w", t.trafos2w), ("trafos3w", t.trafos3w))
    }
    q = build(with_dates(fixture_snapshot, late), equivalences_repo).case.quality
    assert demand.element not in {x.element for x in q.transfers}
    assert demand.element in {u.node for u in q.unlocated_demand}
    assert gen.element in {x.element for x in q.transfers}
    assert q.balance.p_located_mw == pytest.approx(base.case.quality.balance.p_located_mw)
    assert gen.element.split(" / ")[0] in {c.resource for c in q.dispatched_before_commissioning}


# --- Generación despachada y cortocircuito ----------------------------------------------


def _units(snapshot, equivalences, resource: str) -> list[str]:
    eq = equivalences.resolve_resource(resource, SNAPSHOT_DATE)
    g = snapshot.tables.generators
    return g.unit_id[g["plant" if eq.kind == "plant" else "unit"].isin(eq.paratec_ids)].tolist()


def _p(net, gen_id: str) -> float:
    return float(net.gen.p_mw[net.gen.name == gen_id].sum())


def _sc(snapshot, equivalences, built):
    net_json = pp.to_json(built.net)
    return sc.build_sc_net(net_json, snapshot, equivalences, load_config(), on=SNAPSHOT_DATE)


def test_dispatched_generation_and_short_circuit_sources(fixture_snapshot, equivalences_repo, base):
    """Recursos con parte de sus unidades tardías, con todas o sin fecha, y una unidad parada."""
    gens = sorted(g for g in names(base.net, "gen") if "@" in g)
    units = {g: _units(fixture_snapshot, equivalences_repo, g.split("@")[0]) for g in gens}
    single_bus = [g for g in gens if sum(h.split("@")[0] == g.split("@")[0] for h in gens) == 1]
    partial, whole, undated = [g for g in single_bus if len(units[g]) >= 2][:3]
    before = _sc(fixture_snapshot, equivalences_repo, base)
    sources = {s.unit_id for s in before.sources}
    dispatched = {u for us in units.values() for u in us}
    idle = next(u for u in sorted(sources) if u not in dispatched)
    late = {units[partial][0], *units[whole], idle}
    dates = {**dict.fromkeys(late, AFTER), **dict.fromkeys(units[undated], None)}
    snap = with_dates(fixture_snapshot, {"generators": dates})
    built = build(snap, equivalences_repo)
    q = built.case.quality

    assert q.balance == base.case.quality.balance
    for g in (partial, whole, undated):
        assert _p(built.net, g) == pytest.approx(_p(base.net, g))
    listed = {n.element for n in q.not_modeled if "entra en operación" in n.reason}
    assert listed == {units[partial][0], idle}
    (group,) = [m for m in q.missing_commissioning_date if m.kind == "unidad"]
    assert set(units[undated]) <= set(group.elements)
    (conflict,) = q.dispatched_before_commissioning
    assert conflict.resource == whole.split("@")[0]
    assert conflict.p_mw == pytest.approx(_p(base.net, whole))
    assert AFTER in conflict.reason
    assert any(w.startswith("DISPATCH_BEFORE_FPO") for w in built.case.warnings)

    after = _sc(snap, equivalences_repo, built)
    assert {s.unit_id for s in after.sources} == sources - listed
    assert {e.unit_id for e in after.excluded if e.reason == "fpo_posterior"} == listed
