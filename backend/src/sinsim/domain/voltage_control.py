"""Reglas puras del modelo de tensión y potencia reactiva (spec 005, data-model §8).

Sin pandapower ni E/S (constitución IV). `services/voltage_control.py` corre los flujos, arma las
entradas de estas funciones con las tensiones y estados de la red y aplica las acciones que
devuelven. El orden de las etapas es el de la RUR, art. 7.1.5.5.8.1: reactores y condensadores,
taps y, como último recurso, consignas de generación.

Supuestos: S32 y S33 (límites de Q), S34 (unidades en línea), S35 (elevador genérico), S36
(bandas), S39 (consignas). Hallazgos de /speckit-analyze: F2 (shunts que oscilan), F5 (SVC
primero), F6 (barras sin tensión), F8 (causa de una barra fuera de rango).
"""

from __future__ import annotations

import math
import statistics
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from sinsim.domain.entities import (
    BlockedDevice,
    ControlStage,
    ControlStatus,
    OutOfRangeCause,
    QLimitMethod,
)

# --- Parámetros ------------------------------------------------------------------


@dataclass(frozen=True)
class ControlParams:
    """Bandas y pasos del control; `services` los toma de `VoltageModelCfg`."""

    capacitor_in_below_pu: float
    capacitor_out_above_pu: float
    reactor_in_above_pu: float
    reactor_in_above_500_pu: float
    reactor_out_below_pu: float
    tap_band_pu: tuple[float, float]
    setpoint_min_pu: float
    setpoint_max_pu: float
    setpoint_step_pu: float
    setpoint_gens_per_bus: int
    tap_min_effect: float = 0.25


EHV_KV = 300.0
"""Por encima de esta tensión nominal rige la banda de reactores de 500 kV (S36)."""


# --- Imputaciones de construcción ------------------------------------------------


def units_online(p_mw: float, unit_pmax_mw: Sequence[float]) -> int:
    """Menor número de unidades, de mayor a menor potencia, cuya suma cubre `p_mw` (S34).

    Devuelve 0 si no hay unidades y nunca más que las disponibles.
    """
    pmax = sorted((p for p in unit_pmax_mw if p and p > 0), reverse=True)
    if not pmax:
        return 0
    total = 0.0
    for n, p in enumerate(pmax, start=1):
        total += p
        if total >= p_mw * (1 - 1e-9):
            return n
    return len(pmax)


def impute_q_limits(
    q_max_units_mvar: Sequence[float], used_default_cos_phi: bool, q_min_ratio: float
) -> tuple[float, float, QLimitMethod]:
    """Límites de reactiva imputados de un generador (S32, S33).

    Args:
        q_max_units_mvar: Q máxima de cada unidad en línea, ya en Mvar (el adaptador convierte
            P máx y cos φ, constitución III.1).
        used_default_cos_phi: Alguna unidad usó el cos φ por defecto.
        q_min_ratio: Q mín = `q_min_ratio` · Q máx (≤ 0).

    Returns:
        `(q_min_mvar, q_max_mvar, método)`.
    """
    q_max = float(sum(q for q in q_max_units_mvar if q > 0))
    method: QLimitMethod = (
        "factor_potencia_por_defecto" if used_default_cos_phi else "factor_potencia"
    )
    return q_min_ratio * q_max, q_max, method


@dataclass(frozen=True)
class CuratedStepUp:
    """Elevador curado del snapshot, insumo del genérico (S35)."""

    sn_mva: float
    vk_percent: float
    vkr_percent: float | None
    vn_lv_kv: float


def generic_step_up(
    s_mva: float, curated: Sequence[CuratedStepUp], bins_mva: tuple[float, float]
) -> tuple[float, float, float]:
    """Impedancia y tensión de baja del elevador genérico de un recurso (S35).

    `vk` y `vkr` son las medianas de los elevadores curados del mismo rango de potencia
    (`< bins[0]`, `bins[0]–bins[1]`, `> bins[1]`), o de todos si el rango está vacío; `vkr` es 0
    si ningún curado la publica. La tensión de baja es la más frecuente entre todos los curados
    (en empate, la menor).

    Returns:
        `(vk_percent, vkr_percent, vn_lv_kv)`.

    Raises:
        ValueError: Si no hay ningún elevador curado.
    """
    if not curated:
        raise ValueError("no hay elevadores curados para derivar el genérico")

    def bin_of(sn: float) -> int:
        return 0 if sn < bins_mva[0] else 1 if sn <= bins_mva[1] else 2

    same = [c for c in curated if bin_of(c.sn_mva) == bin_of(s_mva)] or list(curated)
    vk = statistics.median(c.vk_percent for c in same)
    vkrs = [c.vkr_percent for c in same if c.vkr_percent is not None and c.vkr_percent > 0]
    vkr = statistics.median(vkrs) if vkrs else 0.0
    counts: dict[float, int] = {}
    for c in curated:
        counts[c.vn_lv_kv] = counts.get(c.vn_lv_kv, 0) + 1
    vn_lv = min(counts, key=lambda kv: (-counts[kv], kv))
    return float(vk), float(vkr), float(vn_lv)


# --- Acciones del control --------------------------------------------------------


@dataclass(frozen=True)
class Action:
    """Cambio que el control pide aplicar en la red."""

    stage: ControlStage
    element_id: str
    value: float | bool
    bus: str
    vm_pu: float


@dataclass(frozen=True)
class ShuntInput:
    """Condensador o reactor maniobrable."""

    shunt_id: str
    kind: str  # "reactor" | "capacitor"
    bus: str
    vn_kv: float
    in_service: bool


def _ok(v: float | None) -> bool:
    return v is not None and not math.isnan(v)


def shunt_actions(
    shunts: Sequence[ShuntInput],
    vm_pu: Mapping[str, float],
    params: ControlParams,
    *,
    previous_state: Mapping[str, bool],
    blocked: set[str],
    svc_free_buses: set[str],
) -> tuple[list[Action], list[BlockedDevice]]:
    """Maniobras de reactores y condensadores de una iteración (FR-080, S36).

    Una acción por barra como máximo, en orden de `shunt_id`. Se ignoran:
    - las barras sin tensión (NaN, islas; F6);
    - las barras con un SVC o STATCOM que aún no llega a su límite (`svc_free_buses`; F5);
    - los shunts bloqueados.

    Un shunt que volvería al estado que tuvo antes de su último cambio (`previous_state`) se
    bloquea con motivo «oscila» en vez de maniobrar (F2).

    Returns:
        `(acciones, bloqueos nuevos)`.
    """
    actions: list[Action] = []
    blocks: list[BlockedDevice] = []
    done: set[str] = set()
    for s in sorted(shunts, key=lambda x: x.shunt_id):
        if s.shunt_id in blocked or s.bus in done or s.bus in svc_free_buses:
            continue
        v = vm_pu.get(s.bus)
        if not _ok(v):
            continue
        assert v is not None
        if s.kind == "reactor":
            r_in = (
                params.reactor_in_above_500_pu if s.vn_kv > EHV_KV else params.reactor_in_above_pu
            )
            if s.in_service and v < params.reactor_out_below_pu:
                new = False
            elif not s.in_service and v > r_in:
                new = True
            else:
                continue
            stage: ControlStage = "reactor"
        else:
            if not s.in_service and v < params.capacitor_in_below_pu:
                new = True
            elif s.in_service and v > params.capacitor_out_above_pu:
                new = False
            else:
                continue
            stage = "condensador"
        if previous_state.get(s.shunt_id) == new:
            blocks.append(BlockedDevice(stage=stage, element_id=s.shunt_id, reason="oscila"))
            continue
        actions.append(Action(stage=stage, element_id=s.shunt_id, value=new, bus=s.bus, vm_pu=v))
        done.add(s.bus)
    return actions, blocks


@dataclass(frozen=True)
class TapInput:
    """Transformador con cambiador bajo carga; regula la tensión de su lado de baja."""

    trafo_id: str
    lv_bus: str
    tap_side: str  # "hv" | "lv"
    tap_pos: float
    tap_min: float
    tap_max: float
    tap_step_percent: float


@dataclass(frozen=True)
class TapMove:
    """Último movimiento de un tap: posición previa, pasos y tensión regulada antes de moverlo."""

    prev_pos: float
    steps: int
    vm_before: float


def tap_actions(
    trafos: Sequence[TapInput],
    vm_pu: Mapping[str, float],
    params: ControlParams,
    *,
    last_direction: Mapping[str, int],
    blocked: set[str],
    last_move: Mapping[str, TapMove] | None = None,
) -> tuple[list[Action], list[BlockedDevice]]:
    """Movimientos de taps de una iteración (FR-081, S36, research R3).

    Cada tap se mueve de una vez los pasos necesarios para llevar la baja a `tap_band_pu`,
    recortados a su rango. Con el tap en el lado de alta y paso positivo, subir la posición baja
    la tensión de baja; con el tap en el lado de baja, la sube; un paso negativo invierte el
    sentido. Un tap que tendría que invertir su último movimiento se bloquea por oscilación.

    Un tap cuyo último movimiento (`last_move`, solo los de la tanda anterior) cambió la tensión
    regulada menos de `tap_min_effect` veces lo esperado (pasos × paso) vuelve a su posición previa
    y se bloquea «sin efecto»: la barra la sostiene otra fuente y seguir moviéndolo solo
    empeora el otro lado (decisión del usuario del 2026-11-14, periodo 8).

    Returns:
        `(acciones, bloqueos nuevos)`.
    """
    lo, hi = params.tap_band_pu
    actions: list[Action] = []
    blocks: list[BlockedDevice] = []
    for t in sorted(trafos, key=lambda x: x.trafo_id):
        if t.trafo_id in blocked or not t.tap_step_percent:
            continue
        v = vm_pu.get(t.lv_bus)
        if not _ok(v):
            continue
        assert v is not None
        move = (last_move or {}).get(t.trafo_id)
        if move is not None:
            expected = move.steps * abs(t.tap_step_percent) / 100.0
            if abs(v - move.vm_before) < params.tap_min_effect * expected:
                actions.append(
                    Action(
                        stage="tap",
                        element_id=t.trafo_id,
                        value=move.prev_pos,
                        bus=t.lv_bus,
                        vm_pu=v,
                    )
                )
                blocks.append(
                    BlockedDevice(stage="tap", element_id=t.trafo_id, reason="sin_efecto")
                )
                continue
        if v > hi:
            want, dist = -1, v - hi
        elif v < lo:
            want, dist = 1, lo - v
        else:
            continue
        side = 1 if t.tap_side == "hv" else -1
        sign = side * (1 if t.tap_step_percent > 0 else -1)
        steps = max(1, math.ceil(dist / (abs(t.tap_step_percent) / 100.0) - 1e-9))
        new = min(max(t.tap_pos - want * sign * steps, t.tap_min), t.tap_max)
        if new == t.tap_pos:
            continue
        direction = 1 if new > t.tap_pos else -1
        if last_direction.get(t.trafo_id, direction) != direction:
            blocks.append(BlockedDevice(stage="tap", element_id=t.trafo_id, reason="oscila"))
            continue
        actions.append(Action(stage="tap", element_id=t.trafo_id, value=new, bus=t.lv_bus, vm_pu=v))
    return actions, blocks


@dataclass(frozen=True)
class GenInput:
    """Generador que regula tensión (consigna en su terminal o en su barra)."""

    gen_id: str
    bus: str
    vm_pu: float


def setpoint_actions(
    out_of_range: Sequence[tuple[str, int, float]],
    nearest_gens: Mapping[str, Sequence[str]],
    gens: Mapping[str, GenInput],
    params: ControlParams,
    *,
    last_direction: Mapping[str, int],
    blocked: set[str],
) -> tuple[list[Action], list[BlockedDevice]]:
    """Ajustes de consigna de una iteración, el último recurso del control (FR-079, S39).

    Args:
        out_of_range: `(barra, necesidad, tensión)`, con necesidad +1 si hay que subir la tensión
            y −1 si hay que bajarla.
        nearest_gens: Para cada barra, los generadores más cercanos en orden de distancia (a lo
            sumo `setpoint_search_hops` saltos; lo calcula `services`).
        gens: Generadores que regulan, por `gen_id`.
        params: Bandas y pasos.
        last_direction: Último sentido de ajuste por barra de generador.
        blocked: Barras de generador congeladas.

    Para cada barra fuera de rango, en orden de barra, se toman los `setpoint_gens_per_bus`
    primeros generadores; la primera necesidad asignada a un generador manda. Los generadores
    de una misma barra se ajustan juntos (una acción por barra de generador). Si el ajuste
    invertiría el sentido del anterior, la barra se congela (histéresis).

    Returns:
        `(acciones, bloqueos nuevos)`, con `element_id` = barra del generador.
    """
    need_of: dict[str, int] = {}
    for bus, need, _ in sorted(out_of_range):
        for gid in list(nearest_gens.get(bus, ()))[: params.setpoint_gens_per_bus]:
            need_of.setdefault(gid, need)
    actions: list[Action] = []
    blocks: list[BlockedDevice] = []
    done: set[str] = set()
    for gid in sorted(need_of):
        g = gens.get(gid)
        if g is None or g.bus in done or g.bus in blocked:
            continue
        need = need_of[gid]
        if last_direction.get(g.bus, need) != need:
            blocks.append(BlockedDevice(stage="consigna", element_id=g.bus, reason="oscila"))
            done.add(g.bus)
            continue
        new = round(g.vm_pu + need * params.setpoint_step_pu, 6)
        if not params.setpoint_min_pu - 1e-9 <= new <= params.setpoint_max_pu + 1e-9:
            continue
        actions.append(
            Action(stage="consigna", element_id=g.bus, value=new, bus=g.bus, vm_pu=g.vm_pu)
        )
        done.add(g.bus)
    return actions, blocks


def out_of_range_cause(
    *,
    status: ControlStatus,
    blocked_near: bool,
    generator_at_limit_near: bool,
    radial: bool,
) -> OutOfRangeCause:
    """Causa probable de una barra fuera de rango (FR-083; reglas de F8, en este orden)."""
    if status == "sin_cerrar":
        return "control_sin_cerrar"
    if blocked_near:
        return "equipo_bloqueado"
    if generator_at_limit_near:
        return "generacion_en_limite"
    if radial:
        return "extremo_radial"
    return "sin_causa_identificada"


def needs(vm: float, lo: float, hi: float) -> int:
    """+1 si la tensión está por debajo del rango, −1 si está por encima, 0 si está dentro."""
    if not _ok(vm):
        return 0
    return 1 if vm < lo else -1 if vm > hi else 0


__all__ = [
    "EHV_KV",
    "Action",
    "ControlParams",
    "CuratedStepUp",
    "GenInput",
    "ShuntInput",
    "TapInput",
    "generic_step_up",
    "impute_q_limits",
    "needs",
    "out_of_range_cause",
    "setpoint_actions",
    "shunt_actions",
    "tap_actions",
    "units_online",
]
