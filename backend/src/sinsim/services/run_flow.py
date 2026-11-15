"""Ejecución del flujo de potencia sobre un caso (FR-020 a FR-026, FR-030, FR-031).

AC: Newton-Raphson con referencia distribuida y límites de reactiva. Si no converge, el
resultado es `no_convergio` con diagnóstico y sin tablas de resultados (FR-022). DC: `rundcpp`,
etiquetado como aproximación.
"""

from __future__ import annotations

import math
import uuid
from datetime import UTC, datetime
from typing import Any

import pandapower as pp
import pandas as pd

from sinsim.config import LoadedConfig
from sinsim.domain.entities import (
    LABEL_AC,
    LABEL_DC,
    BranchResult,
    BusResult,
    ControlReport,
    Diagnostics,
    FlowType,
    GeneratorResult,
    ResultSummary,
    Run,
    RunResult,
    RunStatus,
    SolverSettings,
    StudyCase,
    Trace,
)
from sinsim.domain.limits import branch_overload, bus_violation, limit_infos
from sinsim.domain.violations import violations_report
from sinsim.services.diagnostics import diagnose
from sinsim.services.step_ups import FLOW_BUS_SUFFIX, FLOW_TRAFO_PREFIX
from sinsim.services.voltage_control import run_controlled, violation_causes


def solver_settings(cfg: LoadedConfig) -> SolverSettings:
    """Parámetros del solver desde la configuración."""
    s = cfg.config.solver
    return SolverSettings(
        algorithm=s.algorithm,
        tolerance_mva=s.tolerance_mva,
        max_iteration=s.max_iteration,
        init=s.init,
        enforce_q_lims=s.enforce_q_lims,
        distributed_slack=s.distributed_slack,
    )


def run_flow(
    case: StudyCase,
    net: pp.pandapowerNet,
    flow_type: FlowType,
    cfg: LoadedConfig,
    sinsim_version: str,
) -> Run:
    """Corre el flujo y devuelve la ejecución con su trazabilidad.

    Args:
        case: Caso construido.
        net: Red del caso (ya con las islas fuera de servicio).
        flow_type: `"ac"` o `"dc"`.
        cfg: Configuración (solver y límites).
        sinsim_version: Versión de `sinsim`.

    Returns:
        `Run` con `status`, `trace`, y `result` o `diagnostics`.
    """
    settings = solver_settings(cfg)
    trace = Trace(
        snapshot_date=case.inputs.snapshot_date,
        dispatch_date=case.inputs.dispatch_date,
        period=case.inputs.period,
        flow_type=flow_type,
        pandapower_version=pp.__version__,
        sinsim_version=sinsim_version,
        solver=settings,
        case_id=case.case_id,
    )
    run_id = str(uuid.uuid4())
    label = LABEL_DC if flow_type == "dc" else LABEL_AC

    def make(
        status: RunStatus,
        *,
        result: RunResult | None = None,
        diagnostics: Diagnostics | None = None,
        control: ControlReport | None = None,
    ) -> Run:
        return Run(
            run_id=run_id,
            case_id=case.case_id,
            flow_type=flow_type,
            status=status,
            label=label,
            solver=settings,
            trace=trace,
            diagnostics=diagnostics,
            result=result,
            control=control,
            created_at=datetime.now(UTC),
        )

    if flow_type == "dc":
        pp.rundcpp(net, check_connectivity=True, numba=False)
        return make("convergio", result=_result(net, case, cfg, dc=True))
    solver: dict[str, Any] = {
        "algorithm": settings.algorithm,
        "max_iteration": settings.max_iteration,
        "tolerance_mva": settings.tolerance_mva,
        "enforce_q_lims": settings.enforce_q_lims,
        "distributed_slack": settings.distributed_slack,
        "calculate_voltage_angles": True,
        "check_connectivity": True,
        "v_debug": True,
    }
    if cfg.config.voltage.model == "controlado":
        # Spec 005: control de tensión alrededor del flujo (FR-079 a FR-082).
        try:
            control = run_controlled(net, cfg, solver)
        except pp.LoadflowNotConverged as exc:
            return make("no_convergio", diagnostics=diagnose(net, exc))
        result = _result(net, case, cfg, dc=False, control=control)
        return make("convergio", result=result, control=control)
    try:
        # numba no es dependencia; sin `numba=False` pandapower avisa en cada proceso.
        pp.runpp(net, init=settings.init, numba=False, **solver)
    except pp.LoadflowNotConverged as exc:
        return make("no_convergio", diagnostics=diagnose(net, exc))
    simple = ControlReport(status="no_aplica", iterations=1)
    return make(
        "convergio", result=_result(net, case, cfg, dc=False, control=simple), control=simple
    )


def _result(
    net: pp.pandapowerNet,
    case: StudyCase,
    cfg: LoadedConfig,
    *,
    dc: bool,
    control: ControlReport | None = None,
) -> RunResult:
    bands = cfg.config.voltage_bands()
    loading = cfg.config.loading_limit()
    bus_name = net.bus.name.to_dict()
    bus_subarea = subareas_of(net)
    buses: list[BusResult] = []
    for idx, (vm_pu, nominal, vm_kv) in bus_vm_nominal(net).items():
        if str(bus_name[idx]).endswith(FLOW_BUS_SUFFIX):
            continue  # barras de terminal de los elevadores del flujo (spec 005)
        buses.append(
            BusResult(
                bus_id=str(bus_name[idx]),
                vn_kv=nominal,
                vm_pu=vm_pu,
                vm_kv=vm_kv,
                va_degree=float(net.res_bus.at[idx, "va_degree"]),
                violation=None if dc else bus_violation(vm_pu, nominal, bands),
                subarea=bus_subarea.get(idx),
            )
        )

    def branches(
        kind: str,
        table: pd.DataFrame,
        res: pd.DataFrame,
        fb: str,
        tb: str,
        pf: str,
        qf: str,
        pt: str,
        qt: str,
        i: str,
    ) -> list[BranchResult]:
        out = []
        for idx, row in res.iterrows():
            if not table.at[idx, "in_service"] or pd.isna(row[pf]):
                continue
            element = str(table.at[idx, "name"])
            out.append(
                BranchResult(
                    element_id=element,
                    kind="elevador" if element.startswith(FLOW_TRAFO_PREFIX) else kind,  # type: ignore[arg-type]
                    from_bus=str(bus_name[table.at[idx, fb]]),
                    to_bus=str(bus_name[table.at[idx, tb]]),
                    p_from_mw=float(row[pf]),
                    q_from_mvar=_nz(row[qf]),
                    p_to_mw=float(row[pt]),
                    q_to_mvar=_nz(row[qt]),
                    i_ka=_nz(row[i]),
                    loading_percent=_nz(row.loading_percent),
                    pl_mw=_nz(row.get("pl_mw", 0.0)),
                    ql_mvar=_nz(row.get("ql_mvar", 0.0)),
                    overload=branch_overload(_nz(row.loading_percent), loading),
                    subarea_from=bus_subarea.get(table.at[idx, fb]),
                    subarea_to=bus_subarea.get(table.at[idx, tb]),
                    tap_pos=_tap_pos(table, idx),
                )
            )
        return out

    lines = branches(
        "line",
        net.line,
        net.res_line,
        "from_bus",
        "to_bus",
        "p_from_mw",
        "q_from_mvar",
        "p_to_mw",
        "q_to_mvar",
        "i_from_ka",
    )
    trafos = branches(
        "trafo2w",
        net.trafo,
        net.res_trafo,
        "hv_bus",
        "lv_bus",
        "p_hv_mw",
        "q_hv_mvar",
        "p_lv_mw",
        "q_lv_mvar",
        "i_hv_ka",
    )
    trafos += branches(
        "trafo3w",
        net.trafo3w,
        net.res_trafo3w,
        "hv_bus",
        "lv_bus",
        "p_hv_mw",
        "q_hv_mvar",
        "p_lv_mw",
        "q_lv_mvar",
        "i_hv_ka",
    )

    at_limit = {h.gen_id for h in control.generators_at_q_limit} if control else set()
    gens: list[GeneratorResult] = []
    for idx, row in net.res_gen.iterrows():
        if not net.gen.at[idx, "in_service"] or pd.isna(row.p_mw):
            continue
        name = str(net.gen.at[idx, "name"])
        scheduled = float(net.gen.at[idx, "p_mw"])
        gens.append(
            GeneratorResult(
                gen_id=name,
                resource=name.split("@")[0],
                bus=str(bus_name[net.gen.at[idx, "bus"]]),
                p_scheduled_mw=scheduled,
                p_mw=float(row.p_mw),
                q_mvar=_nz(row.q_mvar),
                slack_adjust_mw=float(row.p_mw) - scheduled,
                vm_pu_setpoint=None if dc else float(net.gen.at[idx, "vm_pu"]),
                q_min_mvar=_opt(net.gen.at[idx, "min_q_mvar"]),
                q_max_mvar=_opt(net.gen.at[idx, "max_q_mvar"]),
                at_q_limit=name in at_limit,
            )
        )
    p_gen = (
        sum(g.p_mw for g in gens) + float(net.res_sgen.p_mw.sum())
        if len(net.res_sgen)
        else sum(g.p_mw for g in gens)
    )
    p_load = float(net.res_load.p_mw.sum()) if len(net.res_load) else 0.0
    p_losses = sum(b.pl_mw for b in lines + trafos)
    summary = ResultSummary(
        p_gen_mw=p_gen,
        p_load_mw=p_load,
        p_losses_mw=p_losses,
        slack_adjust_total_mw=sum(g.slack_adjust_mw for g in gens),
        n_voltage_violations=sum(1 for b in buses if b.violation),
        n_overloads=sum(1 for b in lines + trafos if b.overload),
        limits=limit_infos(bands, loading),
        warnings=list(case.warnings)
        + (["La aproximación DC no calcula tensiones, reactiva ni pérdidas."] if dc else []),
        violations=_with_causes(
            violations_report(buses, lines + trafos, bands, loading),
            net,
            control,
            cfg.config.voltage.setpoint_search_hops,
        ),
        n_switched_shunts=len(control.switched_shunts) if control else 0,
        n_tap_changes=len(control.tap_changes) if control else 0,
        n_setpoints_changed=len(control.setpoints) if control else 0,
        n_gen_at_q_limit=len(control.generators_at_q_limit) if control else 0,
        control_status=control.status if control else None,
    )
    return RunResult(buses=buses, lines=lines, trafos=trafos, generators=gens, summary=summary)


def _opt(value: object) -> float | None:
    try:
        v = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return None if math.isnan(v) else v


def _tap_pos(table: pd.DataFrame, idx: Any) -> float | None:
    if "tap_pos" not in table.columns:
        return None
    return _opt(table.at[idx, "tap_pos"])


def _with_causes(
    violations: list[Any], net: pp.pandapowerNet, control: ControlReport | None, hops: int
) -> list[Any]:
    """Pone la causa probable a las violaciones de tensión del modelo controlado (FR-083)."""
    if control is None or control.status == "no_aplica":
        return violations
    voltage = [v.element for v in violations if v.kind != "sobrecarga"]
    causes = violation_causes(net, control, voltage, hops)
    return [
        v.model_copy(update={"cause": causes.get(v.element)}) if v.kind != "sobrecarga" else v
        for v in violations
    ]


def bus_vm_nominal(net: pp.pandapowerNet) -> dict[int, tuple[float, float, float]]:
    """Tensión de cada barra en servicio con resultado, en pu del nominal de PARATEC.

    Devuelve índice de barra → `(vm_pu, nominal_kv, vm_kv)`. pandapower expresa `vm_pu` sobre
    `vn_kv` (la base del modelo); PARATEC declara un nominal que puede diferir (`nominal_kv`).
    La usan el flujo (FR-030) y el análisis N-1 (research R7 de la spec 003).
    """
    has_nominal = "nominal_kv" in net.bus.columns
    out: dict[int, tuple[float, float, float]] = {}
    for idx, row in net.res_bus.iterrows():
        if not net.bus.at[idx, "in_service"] or pd.isna(row.vm_pu):
            continue
        base_kv = float(net.bus.at[idx, "vn_kv"])
        nominal = float(net.bus.at[idx, "nominal_kv"]) if has_nominal else base_kv
        vm_kv = float(row.vm_pu) * base_kv
        out[int(idx)] = (vm_kv / nominal, nominal, vm_kv)
    return out


def subareas_of(net: pp.pandapowerNet) -> dict[Any, str]:
    """Índice de barra → subárea de PARATEC; las barras sin subárea no aparecen (FR-034)."""
    if "subarea" not in net.bus.columns:
        return {}
    return {int(i): str(v) for i, v in net.bus.subarea.items() if isinstance(v, str) and v.strip()}


def _nz(value: object) -> float:
    try:
        f = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 0.0
    return 0.0 if math.isnan(f) else f
