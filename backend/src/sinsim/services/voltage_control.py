"""Control externo de tensión del modelo «controlado» (spec 005, FR-079 a FR-082; research R3, R4).

Envuelve `pandapower.runpp`. Primero busca un arranque que converja (R4). Después, en cada
iteración, sigue el orden de la RUR, art. 7.1.5.5.8.1: maniobra reactores y condensadores; si
nada cambió, mueve taps; si tampoco, y hay barras fuera de rango, ajusta consignas. Las reglas
de cada etapa son puras (`domain/voltage_control.py`); aquí solo se leen tensiones, se aplican
acciones y se corren flujos.

Si una tanda de acciones impide converger, se restaura la red de la iteración anterior y esos
equipos quedan bloqueados. El control termina cuando una iteración no cambia nada («cerrado») o
al llegar a `max_iterations` («sin_cerrar»).
"""

from __future__ import annotations

import math
import warnings
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

import networkx as nx
import pandapower as pp
import pandapower.topology as top
import pandas as pd
from scipy.sparse.linalg import MatrixRankWarning

from sinsim.config import LoadedConfig
from sinsim.domain import voltage_control as vrules
from sinsim.domain.entities import (
    BlockedDevice,
    ControlReport,
    ControlStatus,
    OutOfRangeCause,
    QLimitHit,
    SetpointState,
    ShuntState,
    StartStrategy,
    TapState,
)
from sinsim.domain.limits import VoltageBand
from sinsim.services.step_ups import FLOW_BUS_SUFFIX

COMPENSATOR_PREFIXES = ("svc:", "statcom:")
Q_TOL_MVAR = 1e-3
_STATE_TABLES = ("shunt", "trafo", "gen")
_RESULT_TABLES = (
    "res_bus",
    "res_line",
    "res_trafo",
    "res_trafo3w",
    "res_gen",
    "res_sgen",
    "res_load",
    "res_shunt",
    "res_ext_grid",
)


def params_from(cfg: LoadedConfig) -> vrules.ControlParams:
    """Parámetros del control desde la configuración."""
    v = cfg.config.voltage
    return vrules.ControlParams(
        capacitor_in_below_pu=v.capacitor_in_below_pu,
        capacitor_out_above_pu=v.capacitor_out_above_pu,
        reactor_in_above_pu=v.reactor_in_above_pu,
        reactor_in_above_500_pu=v.reactor_in_above_500_pu,
        reactor_out_below_pu=v.reactor_out_below_pu,
        tap_band_pu=(v.tap_band_pu[0], v.tap_band_pu[1]),
        setpoint_min_pu=v.setpoint_min_pu,
        setpoint_max_pu=v.setpoint_max_pu,
        setpoint_step_pu=v.setpoint_step_pu,
        setpoint_gens_per_bus=v.setpoint_gens_per_bus,
        tap_min_effect=v.tap_min_effect,
    )


def _band_of(kv: float, bands: list[VoltageBand]) -> tuple[float, float] | None:
    for b in bands:
        if b.vn_kv_min <= kv < b.vn_kv_max:
            return b.vm_min_pu, b.vm_max_pu
    return None


def _vm_nominal(net: pp.pandapowerNet) -> pd.Series:
    """Tensión de cada barra en pu de la tensión nominal de PARATEC (`nominal_kv`)."""
    vm = net.res_bus.vm_pu.reindex(net.bus.index)
    if "nominal_kv" in net.bus.columns:
        nominal = net.bus.nominal_kv.fillna(net.bus.vn_kv)
        return pd.Series(vm * net.bus.vn_kv / nominal)
    return pd.Series(vm)


def _is_regulating(name: str) -> bool:
    return not name.startswith(COMPENSATOR_PREFIXES)


def _snapshot(net: pp.pandapowerNet) -> dict[str, pd.DataFrame]:
    return {t: net[t].copy() for t in (*_STATE_TABLES, *_RESULT_TABLES) if t in net}


def _restore(net: pp.pandapowerNet, snap: Mapping[str, pd.DataFrame]) -> None:
    for t, df in snap.items():
        net[t] = df.copy()
    net["converged"] = True


@dataclass
class _State:
    """Memoria del control entre iteraciones."""

    blocked: dict[str, BlockedDevice] = field(default_factory=dict)
    shunt_prev: dict[str, bool] = field(default_factory=dict)
    shunt_trigger: dict[str, float] = field(default_factory=dict)
    tap_dir: dict[str, int] = field(default_factory=dict)
    tap_last: dict[str, vrules.TapMove] = field(default_factory=dict)
    gen_dir: dict[str, int] = field(default_factory=dict)

    def block(self, devices: list[BlockedDevice]) -> None:
        for d in devices:
            self.blocked.setdefault(d.element_id, d)

    def ids(self) -> set[str]:
        return set(self.blocked)


def _runpp(net: pp.pandapowerNet, solver: Mapping[str, Any], init: str) -> None:
    # Un intento que diverge (matriz singular, divisiones con NaN) es una no convergencia que el
    # control ya maneja (arranque siguiente o reversión); los avisos numéricos de numpy y scipy
    # solo ensucian la salida (`sinsim run --json`).
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        warnings.simplefilter("ignore", MatrixRankWarning)
        pp.runpp(net, init=init, numba=False, **solver)


def _start(
    net: pp.pandapowerNet, solver: Mapping[str, Any], cfg: LoadedConfig
) -> tuple[StartStrategy, Exception | None]:
    """Secuencia de arranque (research R4): inicial con DC, máximo con DC, inicial plano."""
    v = cfg.config.voltage
    regulating = net.gen.index[net.gen.name.astype(str).map(_is_regulating)]
    attempts: list[tuple[StartStrategy, float, str]] = [
        ("consigna_inicial", v.setpoint_start_pu, "dc"),
        ("consigna_maxima", v.setpoint_max_pu, "dc"),
        ("arranque_plano", v.setpoint_start_pu, "flat"),
    ]
    last: Exception | None = None
    for strategy, vm, init in attempts:
        net.gen.loc[regulating, "vm_pu"] = vm
        try:
            _runpp(net, solver, init)
            return strategy, None
        except Exception as exc:  # se prueba el siguiente arranque
            last = exc
    net.gen.loc[regulating, "vm_pu"] = v.setpoint_start_pu
    return "consigna_inicial", last


def _gen_hv_bus(net: pp.pandapowerNet) -> dict[int, int]:
    """Barra de alta de cada generador: la de su elevador si está en una barra de terminal."""
    lv_to_hv = dict(zip(net.trafo.lv_bus, net.trafo.hv_bus, strict=True))
    out: dict[int, int] = {}
    for i, g in net.gen.iterrows():
        b = int(g.bus)
        name = str(net.bus.at[b, "name"])
        out[int(i)] = int(lv_to_hv.get(b, b)) if name.endswith(FLOW_BUS_SUFFIX) else b
    return out


def run_controlled(
    net: pp.pandapowerNet, cfg: LoadedConfig, solver: Mapping[str, Any]
) -> ControlReport:
    """Corre el flujo AC con el control de tensión y deja la red en el estado final.

    Args:
        net: Red del caso (modelo «controlado»); se modifica en sitio.
        cfg: Configuración (`[voltage]` y `[limits.voltage]`).
        solver: Argumentos de `runpp` salvo `init` (algoritmo, tolerancia, iteraciones,
            `enforce_q_lims`, `distributed_slack`).

    Returns:
        El reporte de control (data-model §5).

    Raises:
        Exception: La de `runpp` si ningún arranque converge (III.8; la diagnostica `run_flow`).
    """
    vcfg = cfg.config.voltage
    params = params_from(cfg)
    bands = cfg.config.voltage_bands()
    start, error = _start(net, solver, cfg)
    if error is not None:
        raise error

    names = net.bus.name.astype(str)
    nominal = (
        net.bus.nominal_kv.fillna(net.bus.vn_kv)
        if "nominal_kv" in net.bus.columns
        else net.bus.vn_kv
    )
    in_scope = (net.bus.vn_kv >= cfg.config.network.min_vn_kv) & ~names.str.endswith(
        FLOW_BUS_SUFFIX
    )
    band_by_bus = {int(b): _band_of(float(nominal[b]), bands) for b in net.bus.index[in_scope]}
    graph = top.create_nxgraph(net, include_trafos=True, include_trafo3ws=True)
    hv_of = _gen_hv_bus(net)
    regulating = [int(i) for i in net.gen.index if _is_regulating(str(net.gen.at[i, "name"]))]
    initial_vm = {int(i): float(net.gen.at[i, "vm_pu"]) for i in regulating}
    switchable = (
        net.shunt.index[net.shunt["switchable"].astype("boolean").fillna(False).astype(bool)]
        if "switchable" in net.shunt.columns
        else pd.Index([])
    )
    ltc = (
        net.trafo.index[
            net.trafo["ltc"].astype("boolean").fillna(False).astype(bool)
            & net.trafo.tap_step_percent.notna()
        ]
        if "ltc" in net.trafo.columns
        else pd.Index([])
    )
    compensators = net.gen.index[~net.gen.name.astype(str).map(_is_regulating)]

    st = _State()
    last_batch: list[vrules.Action] = []
    snap = _snapshot(net)
    status: ControlStatus = "sin_cerrar"
    iterations = 1
    for it in range(vcfg.max_iterations):
        if it:
            iterations += 1
            try:
                _runpp(net, solver, "results")
                snap = _snapshot(net)
            except Exception:  # la tanda impide converger: se revierte
                _restore(net, snap)
                st.block(
                    [
                        BlockedDevice(
                            stage=a.stage, element_id=a.element_id, reason="impide_converger"
                        )
                        for a in last_batch
                    ]
                )
        vm_nom = _vm_nominal(net)
        vm_by_name = {str(names[b]): float(vm_nom[b]) for b in net.bus.index}
        blocked = st.ids()

        # 1-2. Reactores y condensadores (FR-080).
        svc_free = set()
        for i in compensators:
            q = float(net.res_gen.at[i, "q_mvar"])
            lo, hi = float(net.gen.at[i, "min_q_mvar"]), float(net.gen.at[i, "max_q_mvar"])
            if not (abs(q - lo) <= Q_TOL_MVAR or abs(q - hi) <= Q_TOL_MVAR):
                svc_free.add(str(names[int(net.gen.at[i, "bus"])]))
        shunts_in = [
            vrules.ShuntInput(
                shunt_id=str(net.shunt.at[i, "name"]),
                kind=str(net.shunt.at[i, "kind"]),
                bus=str(names[int(net.shunt.at[i, "bus"])]),
                vn_kv=float(nominal[int(net.shunt.at[i, "bus"])]),
                in_service=bool(net.shunt.at[i, "in_service"]),
            )
            for i in switchable
        ]
        actions, blocks = vrules.shunt_actions(
            shunts_in,
            vm_by_name,
            params,
            previous_state=st.shunt_prev,
            blocked=blocked,
            svc_free_buses=svc_free,
        )
        st.block(blocks)
        # 3. Taps (FR-081).
        if not actions:
            taps_in = [
                vrules.TapInput(
                    trafo_id=str(net.trafo.at[i, "name"]),
                    lv_bus=str(names[int(net.trafo.at[i, "lv_bus"])]),
                    tap_side=str(net.trafo.at[i, "tap_side"]),
                    tap_pos=float(net.trafo.at[i, "tap_pos"]),
                    tap_min=float(net.trafo.at[i, "tap_min"]),
                    tap_max=float(net.trafo.at[i, "tap_max"]),
                    tap_step_percent=float(net.trafo.at[i, "tap_step_percent"]),
                )
                for i in ltc
            ]
            actions, blocks = vrules.tap_actions(
                taps_in,
                vm_by_name,
                params,
                last_direction=st.tap_dir,
                blocked=blocked,
                last_move=st.tap_last,
            )
            st.block(blocks)
        # 4. Consignas, último recurso (FR-079).
        if not actions:
            out = []
            for b, band in band_by_bus.items():
                if band is None:
                    continue
                need = vrules.needs(float(vm_nom[b]), band[0], band[1])
                if need:
                    out.append((str(names[b]), need, float(vm_nom[b])))
            if out:
                gens_in = {
                    str(net.gen.at[i, "name"]): vrules.GenInput(
                        gen_id=str(net.gen.at[i, "name"]),
                        bus=str(names[int(net.gen.at[i, "bus"])]),
                        vm_pu=float(net.gen.at[i, "vm_pu"]),
                    )
                    for i in regulating
                }
                hv_name = {str(net.gen.at[i, "name"]): int(hv_of[i]) for i in regulating}
                nearest: dict[str, list[str]] = {}
                for bus_name, _, _ in out:
                    b = int(net.bus.index[names == bus_name][0])
                    dist = nx.single_source_shortest_path_length(
                        graph, b, cutoff=vcfg.setpoint_search_hops
                    )
                    nearest[bus_name] = [
                        g for _, g in sorted((dist[h], g) for g, h in hv_name.items() if h in dist)
                    ]
                actions, blocks = vrules.setpoint_actions(
                    out, nearest, gens_in, params, last_direction=st.gen_dir, blocked=blocked
                )
                st.block(blocks)

        if not actions:
            status = "cerrado"
            break
        # Aplicar la tanda. Solo los taps de esta tanda cuentan para la regla «sin efecto».
        st.tap_last = {}
        for a in actions:
            if a.stage in ("reactor", "condensador"):
                i = net.shunt.index[net.shunt.name.astype(str) == a.element_id][0]
                st.shunt_prev[a.element_id] = bool(net.shunt.at[i, "in_service"])
                st.shunt_trigger[a.element_id] = a.vm_pu
                net.shunt.at[i, "in_service"] = bool(a.value)
            elif a.stage == "tap":
                i = net.trafo.index[net.trafo.name.astype(str) == a.element_id][0]
                old = float(net.trafo.at[i, "tap_pos"])
                st.tap_dir[a.element_id] = 1 if float(a.value) > old else -1
                net.trafo.at[i, "tap_pos"] = int(a.value)
                if a.element_id not in st.blocked:
                    st.tap_last[a.element_id] = vrules.TapMove(
                        prev_pos=old, steps=abs(int(a.value) - int(old)), vm_before=a.vm_pu
                    )
            else:
                b = int(net.bus.index[names == a.element_id][0])
                same = net.gen.index[
                    (net.gen.bus == b) & net.gen.name.astype(str).map(_is_regulating)
                ]
                old = float(net.gen.at[same[0], "vm_pu"])
                st.gen_dir[a.element_id] = 1 if float(a.value) > old else -1
                net.gen.loc[same, "vm_pu"] = float(a.value)
        last_batch = actions
    else:
        # Se agotaron las iteraciones con la última tanda aplicada: correr su flujo.
        try:
            _runpp(net, solver, "results")
            iterations += 1
        except Exception:
            _restore(net, snap)
    return _report(
        net,
        status=status,
        iterations=iterations,
        start=start,
        state=st,
        initial_vm=initial_vm,
        regulating=regulating,
        switchable=list(switchable),
        ltc=list(ltc),
        still_changing=[a.element_id for a in last_batch] if status == "sin_cerrar" else [],
    )


def _report(
    net: pp.pandapowerNet,
    *,
    status: ControlStatus,
    iterations: int,
    start: StartStrategy,
    state: _State,
    initial_vm: Mapping[int, float],
    regulating: list[int],
    switchable: list[Any],
    ltc: list[Any],
    still_changing: list[str],
) -> ControlReport:
    names = net.bus.name.astype(str)
    shunts = [
        ShuntState(
            shunt_id=str(net.shunt.at[i, "name"]),
            kind="reactor" if str(net.shunt.at[i, "kind"]) == "reactor" else "capacitor",
            in_service=bool(net.shunt.at[i, "in_service"]),
            bus=str(names[int(net.shunt.at[i, "bus"])]),
            vm_pu_trigger=float(state.shunt_trigger.get(str(net.shunt.at[i, "name"]), math.nan)),
            stage="reactor" if str(net.shunt.at[i, "kind"]) == "reactor" else "condensador",
        )
        for i in switchable
        if not bool(net.shunt.at[i, "in_service"])
    ]
    taps = []
    for i in ltc:
        t = net.trafo.loc[i]
        if float(t.tap_pos) != float(t.tap_neutral):
            taps.append(
                TapState(
                    trafo_id=str(t["name"]),
                    tap_pos=float(t.tap_pos),
                    tap_neutral=float(t.tap_neutral),
                    tap_min=float(t.tap_min),
                    tap_max=float(t.tap_max),
                    at_limit=float(t.tap_pos) in (float(t.tap_min), float(t.tap_max)),
                )
            )
    setpoints = [
        SetpointState(
            gen_id=str(net.gen.at[i, "name"]),
            vm_pu=float(net.gen.at[i, "vm_pu"]),
            delta_pu=round(float(net.gen.at[i, "vm_pu"]) - 1.0, 6),
        )
        for i in regulating
        if abs(float(net.gen.at[i, "vm_pu"]) - 1.0) > 1e-9
    ]
    del initial_vm  # las consignas se reportan respecto a 1,0 pu (data-model §5)
    hits: list[QLimitHit] = []
    for i in net.gen.index:
        q = float(net.res_gen.at[i, "q_mvar"])
        lo, hi = net.gen.at[i, "min_q_mvar"], net.gen.at[i, "max_q_mvar"]
        if pd.notna(lo) and q <= float(lo) + Q_TOL_MVAR:
            hits.append(QLimitHit(gen_id=str(net.gen.at[i, "name"]), q_mvar=q, limit="min"))
        elif pd.notna(hi) and q >= float(hi) - Q_TOL_MVAR:
            hits.append(QLimitHit(gen_id=str(net.gen.at[i, "name"]), q_mvar=q, limit="max"))
    return ControlReport(
        status=status,
        iterations=iterations,
        start=start,
        switched_shunts=shunts,
        tap_changes=taps,
        setpoints=setpoints,
        generators_at_q_limit=hits,
        blocked=sorted(state.blocked.values(), key=lambda d: (d.stage, d.element_id)),
        still_changing=sorted(still_changing),
    )


def apply_control_state(net: pp.pandapowerNet, control: ControlReport | None) -> None:
    """Aplica el estado final de una ejecución sobre la red del caso, sin correr el flujo.

    Lo usan el N-1 (FR-086, S37) y la topología. Con `control = None` (DC o 0.7.x) no hace nada.
    """
    if control is None:
        return
    off = {s.shunt_id for s in control.switched_shunts if not s.in_service}
    if off:
        mask = net.shunt.name.astype(str).isin(off)
        net.shunt.loc[mask, "in_service"] = False
    for t in control.tap_changes:
        mask = net.trafo.name.astype(str) == t.trafo_id
        net.trafo.loc[mask, "tap_pos"] = int(t.tap_pos)
    for s in control.setpoints:
        mask = net.gen.name.astype(str) == s.gen_id
        net.gen.loc[mask, "vm_pu"] = s.vm_pu


def violation_causes(
    net: pp.pandapowerNet, control: ControlReport, buses: list[str], hops: int
) -> dict[str, OutOfRangeCause]:
    """Causa probable de cada barra fuera de rango (FR-083; reglas de F8).

    - `equipo_bloqueado`: hay un equipo bloqueado (shunt, tap o consigna) a `hops` saltos o menos.
    - `generacion_en_limite`: hay un generador en su límite de Q a esa distancia o menos.
    - `extremo_radial`: la barra queda fuera de la componente principal al quitar los puentes del
      grafo (ramas sin paralelo cuya salida aísla una parte de la red).
    """
    if not buses:
        return {}
    names = net.bus.name.astype(str)
    idx_of = {n: int(i) for i, n in names.items()}
    graph = top.create_nxgraph(net, include_trafos=True, include_trafo3ws=True)
    simple: nx.Graph[Any] = nx.Graph()
    simple.add_nodes_from(graph.nodes)
    for u, v in graph.edges():
        if u != v:
            w = simple.get_edge_data(u, v, {"n": 0})["n"] + 1
            simple.add_edge(u, v, n=w)
    bridges = [(u, v) for u, v in nx.bridges(simple) if simple[u][v]["n"] == 1]
    meshed = simple.copy()
    meshed.remove_edges_from(bridges)
    main = max(nx.connected_components(meshed), key=len) if meshed.number_of_nodes() else set()
    blocked_buses: set[int] = set()
    for d in control.blocked:
        if d.stage in ("reactor", "condensador"):
            hit = net.shunt.index[net.shunt.name.astype(str) == d.element_id]
            blocked_buses |= {int(net.shunt.at[i, "bus"]) for i in hit}
        elif d.stage == "tap":
            hit = net.trafo.index[net.trafo.name.astype(str) == d.element_id]
            blocked_buses |= {int(net.trafo.at[i, "lv_bus"]) for i in hit}
        elif d.element_id in idx_of:
            blocked_buses.add(idx_of[d.element_id])
    at_limit = {h.gen_id for h in control.generators_at_q_limit}
    limit_buses = {
        int(net.gen.at[i, "bus"]) for i in net.gen.index if str(net.gen.at[i, "name"]) in at_limit
    }
    out: dict[str, OutOfRangeCause] = {}
    for name in buses:
        b = idx_of.get(name)
        if b is None:
            continue
        near = set(nx.single_source_shortest_path_length(graph, b, cutoff=hops))
        out[name] = vrules.out_of_range_cause(
            status=control.status,
            blocked_near=bool(near & blocked_buses),
            generator_at_limit_near=bool(near & limit_buses),
            radial=b not in main,
        )
    return out


__all__ = ["apply_control_state", "params_from", "run_controlled", "violation_causes"]
