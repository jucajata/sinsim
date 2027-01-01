"""SC-003, SC-004 y meta de rendimiento sobre el snapshot real incluido en el repositorio.

Desde la spec 005 (modelo de tensión controlado) verifica además, en cada periodo que converge,
SC-027 (≥ 95 % de barras en rango y toda violación de tensión con causa) y SC-028 (ningún
generador fuera de sus límites de Q, todos con límites finitos).

Requiere `data/paratec/2026-10-20/` y las equivalencias de `data/equivalencias/`.
"""

from __future__ import annotations

import time
from datetime import date
from pathlib import Path

import pytest

from sinsim.bootstrap import build_context
from sinsim.services import snapshots as snapshot_service
from sinsim.services.build_case import build_case
from sinsim.services.run_flow import run_flow

INCLUDED = date(2026, 10, 20)
ROOT = Path(__file__).resolve().parents[3]

pytestmark = pytest.mark.included_snapshot


@pytest.fixture(scope="module")
def ctx(tmp_path_factory: pytest.TempPathFactory):
    if not (ROOT / "data" / "paratec" / INCLUDED.isoformat()).exists():
        pytest.skip("el snapshot incluido no está en data/paratec/")
    return build_context(ROOT, cases_dir=tmp_path_factory.mktemp("cases"))


@pytest.fixture(scope="module")
def snapshot(ctx):
    return snapshot_service.load_verified(ctx.snapshots, INCLUDED)


# Spec 005, research R13 (decisión del usuario del 2026-11-14): con el modelo de tensión controlado
# convergen 23 de 24 periodos. En el pico del periodo 21 la red del modelo queda más allá del punto
# de colapso de tensión en Mompox–Magangué: cualquier consumo reactivo adicional (elevadores) la
# saca de la región con solución. Apunta a datos del área (demanda, compensación o topología), no
# al control; se investiga aparte.
_PICO_SIN_SOPORTE = pytest.mark.xfail(
    strict=True,
    reason="colapso de tensión en el pico (periodo 21): research R13 de la spec 005",
)


@pytest.mark.parametrize(
    "period", [pytest.param(p, marks=_PICO_SIN_SOPORTE) if p == 21 else p for p in range(1, 25)]
)
def test_every_period_converges_with_coverage_and_time(ctx, snapshot, period: int):
    t0 = time.perf_counter()
    built = build_case(
        snapshot=snapshot,
        dispatch_snapshot=snapshot,
        period=period,
        equivalences=ctx.equivalences,
        cfg=ctx.cfg,
        sinsim_version=ctx.version,
    )
    run = run_flow(built.case, built.net, "ac", ctx.cfg, ctx.version)
    elapsed = time.perf_counter() - t0
    assert run.status == "convergio", run.diagnostics
    assert built.case.quality.balance.coverage_pct >= 95.0, built.case.quality.balance
    assert elapsed < 30.0, f"periodo {period}: {elapsed:.1f} s"
    assert run.result is not None and run.result.summary.p_losses_mw > 0
    # SC-027: ≥ 95 % de barras ≥ 57,5 kV en rango; toda violación de tensión con causa.
    s = run.result.summary
    voltage = [v for v in s.violations if v.kind != "sobrecarga"]
    in_scope = [b for b in run.result.buses if b.vn_kv >= 57.5]
    assert len(voltage) <= 0.05 * len(in_scope), f"periodo {period}: {len(voltage)} fuera de rango"
    assert all(v.cause is not None for v in voltage)
    # SC-028: límites finitos y respetados (tolerancia 1e-3 Mvar).
    for g in run.result.generators:
        assert g.q_min_mvar is not None and g.q_max_mvar is not None, g.gen_id
        assert g.q_min_mvar - 1e-3 <= g.q_mvar <= g.q_max_mvar + 1e-3, g.gen_id
