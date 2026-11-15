"""Genera `flujo_0_7_2_p20.json`: referencia del flujo de la 0.7.2 (spec 005, T500).

Se corrió una vez con el código de la 0.7.2 (`main` en 940b0d5), antes de implementar el modelo de
tensión. Sirve para comprobar que el modelo «simple» reproduce la 0.7.2 (FR-085, SC-032).

Uso, desde `backend/`: `uv run python tests/fixtures/referencias/generar_flujo_0_7_2.py`.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from sinsim.bootstrap import build_context
from sinsim.services import snapshots as snapshot_service
from sinsim.services.build_case import build_case
from sinsim.services.run_flow import run_flow

ROOT = Path(__file__).resolve().parents[4]
OUT = Path(__file__).with_name("flujo_0_7_2_p20.json")


def main() -> None:
    ctx = build_context(ROOT)
    snap = snapshot_service.load_verified(ctx.snapshots, date(2026, 10, 20))
    built = build_case(
        snapshot=snap,
        dispatch_snapshot=snap,
        period=20,
        equivalences=ctx.equivalences,
        cfg=ctx.cfg,
        sinsim_version=ctx.version,
    )
    run = run_flow(built.case, built.net, "ac", ctx.cfg, ctx.version)
    assert run.result is not None
    ref = {
        "sinsim_version": ctx.version,
        "case_id": built.case.case_id,
        "status": run.status,
        "p_losses_mw": run.result.summary.p_losses_mw,
        "buses": {b.bus_id: b.vm_pu for b in run.result.buses},
        "generators": {g.gen_id: [g.p_mw, g.q_mvar] for g in run.result.generators},
    }
    OUT.write_text(json.dumps(ref, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
    print(OUT, len(ref["buses"]), "barras", len(ref["generators"]), "generadores")


if __name__ == "__main__":
    main()
