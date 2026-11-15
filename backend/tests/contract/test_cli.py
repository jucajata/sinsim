"""Contrato del CLI (contracts/cli.md): códigos de salida y salida JSON."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from sinsim import cli
from tests.conftest import make_context

runner = CliRunner()


@pytest.fixture
def ctx(snapshot_root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    context = make_context(snapshot_root, tmp_path / "cases")
    monkeypatch.setattr(cli, "build_context", lambda: context)
    return context


def test_snapshots_list_shows_fixture(ctx):
    result = runner.invoke(cli.app, ["snapshots", "list"])
    assert result.exit_code == 0, result.output
    assert "2026-10-20" in result.output and "sí" in result.output
    result = runner.invoke(cli.app, ["snapshots", "list", "--json"])
    assert result.exit_code == 0 and json.loads(result.output)[0]["date"] == "2026-10-20"


def test_run_converges_and_prints_quality_and_trace(ctx):
    result = runner.invoke(cli.app, ["run", "--fecha", "2026-10-20", "--periodo", "19"])
    assert result.exit_code == 0, result.output
    out = result.output
    assert "Reporte de calidad" in out and "Flujo sobre despacho programado" in out
    assert "Estado: convergio" in out and "pandapower 3.5.6" in out
    assert "Peores tensiones" in out and "Mayores cargabilidades" in out
    assert "PROGRAM_NOT_REAL_STATE" in out


def test_run_json_output(ctx):
    result = runner.invoke(cli.app, ["run", "--fecha", "2026-10-20", "--periodo", "19", "--json"])
    assert result.exit_code == 0, result.output
    data = json.loads(result.output)
    assert set(data) == {"case", "run"} and data["run"]["status"] == "convergio"
    assert data["case"]["quality"]["balance"]["coverage_pct"] > 80


def test_exit_codes(ctx):
    assert runner.invoke(cli.app, ["run", "--fecha", "2000-01-01", "--periodo", "1"]).exit_code == 1
    assert (
        runner.invoke(cli.app, ["run", "--fecha", "2026-10-20", "--periodo", "25"]).exit_code == 2
    )
    assert runner.invoke(cli.app, ["run", "--fecha", "2026-13-01", "--periodo", "1"]).exit_code == 2
    assert runner.invoke(cli.app, ["run", "--fecha", "2099-01-01", "--periodo", "1"]).exit_code == 2
    assert (
        runner.invoke(
            cli.app, ["run", "--fecha", "2026-10-20", "--periodo", "1", "--tipo", "xx"]
        ).exit_code
        == 2
    )
    r = runner.invoke(cli.app, ["run", "--fecha", "2000-01-01", "--periodo", "1"])
    assert "SNAPSHOT_NOT_FOUND" in r.output and "sinsim scrape" in r.output


def test_run_prints_voltage_control_block_and_json_has_control(ctx):
    """Spec 005, T519: bloque «Control de tensión» y `run.control` en `--json`."""
    result = runner.invoke(cli.app, ["run", "--fecha", "2026-10-20", "--periodo", "19"])
    assert result.exit_code == 0, result.output
    assert "Control de tensión (modelo controlado)" in result.output
    assert "Elevadores:" in result.output
    result = runner.invoke(cli.app, ["run", "--fecha", "2026-10-20", "--periodo", "19", "--json"])
    data = json.loads(result.output)
    assert data["run"]["control"]["status"] in ("cerrado", "sin_cerrar")


def test_print_control_unclosed_and_simple(capsys):
    """El bloque lista hasta 10 equipos que siguen cambiando y dice «modelo simple»."""
    from datetime import UTC, date, datetime

    from sinsim.domain.entities import ControlReport, Run, SolverSettings, Trace

    solver = SolverSettings(
        algorithm="nr",
        tolerance_mva=1e-8,
        max_iteration=30,
        init="dc",
        enforce_q_lims=True,
        distributed_slack=True,
    )
    trace = Trace(
        snapshot_date=date(2026, 10, 20),
        dispatch_date=date(2026, 10, 20),
        period=1,
        flow_type="ac",
        pandapower_version="3.5.6",
        sinsim_version="0",
        solver=solver,
        case_id="x",
    )
    base = Run(
        run_id="r",
        case_id="x",
        flow_type="ac",
        status="convergio",
        label="l",
        solver=solver,
        trace=trace,
        created_at=datetime.now(UTC),
        control=ControlReport(
            status="sin_cerrar",
            iterations=40,
            start="consigna_inicial",
            still_changing=[f"e{i:02d}" for i in range(12)],
        ),
    )
    cli._print_control(base)
    out = capsys.readouterr().out
    assert "sin cerrar tras 40 flujos" in out and "e09" in out and "e10" not in out
    cli._print_control(
        base.model_copy(update={"control": ControlReport(status="no_aplica", iterations=1)})
    )
    assert "modelo simple (sin control)" in capsys.readouterr().out
