"""Los casos y ejecuciones guardados con la 0.7.x se siguen leyendo (spec 005, T505)."""

from __future__ import annotations

import json
from pathlib import Path

from sinsim.domain.entities import Run, StudyCase

DEMO = Path(__file__).resolve().parents[3] / "cases" / "demo"


def test_case_and_run_from_0_7_load_with_defaults():
    case = StudyCase.model_validate(json.loads((DEMO / "case.json").read_text(encoding="utf-8")))
    assert case.quality.voltage_model == "simple"
    assert case.quality.step_ups == [] and case.quality.q_limits_imputed == []
    run_file = next((DEMO / "runs").glob("*.json"))
    run = Run.model_validate(json.loads(run_file.read_text(encoding="utf-8")))
    assert run.control is None
    assert run.result is not None
    assert all(g.at_q_limit is False for g in run.result.generators)
    assert run.result.summary.control_status is None
