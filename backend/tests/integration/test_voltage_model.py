"""Modelo de tensión sobre el snapshot real incluido (spec 005: SC-029, SC-032, FR-085, FR-087).

SC-026 a SC-028 y SC-031 los verifica `test_all_periods.py` en cada periodo, para no correr dos
veces los 24 flujos.
"""

from __future__ import annotations

import dataclasses
import json
from datetime import date
from pathlib import Path

import pandapower as pp
import pytest

from sinsim.bootstrap import build_context
from sinsim.config import LoadedConfig
from sinsim.services import sc as sc_service
from sinsim.services import snapshots as snapshot_service
from sinsim.services.build_case import build_case
from sinsim.services.run_flow import run_flow

INCLUDED = date(2026, 10, 20)
ROOT = Path(__file__).resolve().parents[3]
REFERENCE = (
    Path(__file__).resolve().parents[1] / "fixtures" / "referencias" / "flujo_0_7_2_p20.json"
)

pytestmark = pytest.mark.included_snapshot


@pytest.fixture(scope="module")
def ctx(tmp_path_factory: pytest.TempPathFactory):
    if not (ROOT / "data" / "paratec" / INCLUDED.isoformat()).exists():
        pytest.skip("el snapshot incluido no está en data/paratec/")
    return build_context(ROOT, cases_dir=tmp_path_factory.mktemp("cases"))


@pytest.fixture(scope="module")
def snapshot(ctx):
    return snapshot_service.load_verified(ctx.snapshots, INCLUDED)


def simple_cfg(cfg: LoadedConfig) -> LoadedConfig:
    """Misma configuración con `[voltage] model = "simple"` (y otro hash, como en un TOML aparte)."""
    voltage = cfg.config.voltage.model_copy(update={"model": "simple"})
    return dataclasses.replace(
        cfg,
        config=cfg.config.model_copy(update={"voltage": voltage}),
        sha256=cfg.sha256 + "-simple",
    )


def _flow(ctx, snapshot, period: int, cfg: LoadedConfig):
    built = build_case(
        snapshot=snapshot,
        dispatch_snapshot=snapshot,
        period=period,
        equivalences=ctx.equivalences,
        cfg=cfg,
        sinsim_version=ctx.version,
    )
    return built, run_flow(built.case, built.net, "ac", cfg, ctx.version)


def test_two_runs_give_identical_results_and_control(ctx, snapshot):
    """SC-029 (FR-088)."""
    _, a = _flow(ctx, snapshot, 20, ctx.cfg)
    _, b = _flow(ctx, snapshot, 20, ctx.cfg)
    assert a.control is not None and a.control == b.control
    assert a.result == b.result


def test_simple_model_reproduces_0_7_2(ctx, snapshot):
    """SC-032 / FR-085 (T524): el modelo «simple» da el flujo de la 0.7.2 (salvo el `case_id`)."""
    ref = json.loads(REFERENCE.read_text(encoding="utf-8"))
    built, run = _flow(ctx, snapshot, 20, simple_cfg(ctx.cfg))
    assert run.status == ref["status"] == "convergio"
    assert run.control is not None and run.control.status == "no_aplica"
    assert built.case.case_id != ref["case_id"]
    assert run.result is not None
    buses = {b.bus_id: b.vm_pu for b in run.result.buses}
    assert buses.keys() == ref["buses"].keys()
    assert max(abs(buses[k] - v) for k, v in ref["buses"].items()) < 1e-9
    gens = {g.gen_id: (g.p_mw, g.q_mvar) for g in run.result.generators}
    assert gens.keys() == ref["generators"].keys()
    for k, (p, q) in ref["generators"].items():
        assert abs(gens[k][0] - p) < 1e-6 and abs(gens[k][1] - q) < 1e-6, k
    assert abs(run.result.summary.p_losses_mw - ref["p_losses_mw"]) < 1e-6


def test_short_circuit_unchanged_by_flow_step_ups(ctx, snapshot):
    """SC-032 / FR-087 (T512): el cortocircuito descarta los elevadores del flujo."""

    def ikss(cfg: LoadedConfig) -> dict[str, float]:
        built = build_case(
            snapshot=snapshot,
            dispatch_snapshot=snapshot,
            period=19,
            equivalences=ctx.equivalences,
            cfg=cfg,
            sinsim_version=ctx.version,
        )
        run = run_flow(built.case, built.net, "dc", cfg, ctx.version)
        analysis = sc_service.calculate(
            case_id=built.case.case_id,
            run_id=run.run_id,
            trace=run.trace,
            net_json=pp.to_json(built.net),
            snapshot=snapshot,
            cfg=cfg,
            equivalences=ctx.equivalences,
        )
        return {b.bus_id: b.ikss_ka for b in analysis.buses}

    controlled, simple = ikss(ctx.cfg), ikss(simple_cfg(ctx.cfg))
    assert controlled.keys() == simple.keys()
    assert max(abs(controlled[k] - simple[k]) for k in simple) < 1e-9
