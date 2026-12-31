"""Reglas puras del modelo de tensión (spec 005, T506–T507)."""

from __future__ import annotations

import math

import pytest

from sinsim.domain import voltage_control as vc

P = vc.ControlParams(
    capacitor_in_below_pu=0.97,
    capacitor_out_above_pu=1.03,
    reactor_in_above_pu=1.03,
    reactor_in_above_500_pu=1.02,
    reactor_out_below_pu=0.97,
    tap_band_pu=(0.98, 1.02),
    setpoint_min_pu=0.95,
    setpoint_max_pu=1.05,
    setpoint_step_pu=0.01,
    setpoint_gens_per_bus=2,
)


# --- S34, S32/S33, S35 -------------------------------------------------------------


@pytest.mark.parametrize(
    ("p", "units", "n"),
    [(50, [100, 100, 100], 1), (150, [100, 100, 100], 2), (400, [100, 100, 100], 3), (90, [], 0)],
)
def test_units_online_smallest_number_covering_p(p, units, n):
    assert vc.units_online(p, units) == n


def test_units_online_uses_largest_units_first():
    assert vc.units_online(120, [20, 130, 20]) == 1


def test_impute_q_limits_published_cos_phi():
    q_min, q_max, method = vc.impute_q_limits([43.59, 43.59], False, -0.5)
    assert q_max == pytest.approx(87.18)
    assert q_min == pytest.approx(-43.59)
    assert method == "factor_potencia"


def test_impute_q_limits_default_cos_phi_method():
    *_, method = vc.impute_q_limits([10.0], True, -0.5)
    assert method == "factor_potencia_por_defecto"


CURATED = [
    vc.CuratedStepUp(30, 8.0, 0.4, 13.8),
    vc.CuratedStepUp(40, 10.0, None, 13.8),
    vc.CuratedStepUp(120, 12.0, 0.3, 13.8),
    vc.CuratedStepUp(300, 14.0, 0.2, 16.5),
]


def test_generic_step_up_uses_bin_median_and_most_frequent_lv():
    vk, vkr, vlv = vc.generic_step_up(35, CURATED, (50, 150))
    assert vk == pytest.approx(9.0)
    assert vkr == pytest.approx(0.4)
    assert vlv == 13.8


def test_generic_step_up_empty_bin_falls_back_to_all():
    only_small = [c for c in CURATED if c.sn_mva < 50]
    vk, _, _ = vc.generic_step_up(500, only_small, (50, 150))
    assert vk == pytest.approx(9.0)


def test_generic_step_up_without_curated_raises():
    with pytest.raises(ValueError):
        vc.generic_step_up(100, [], (50, 150))


# --- Shunts (S36, F2, F5, F6) ------------------------------------------------------


def _cap(i="c1", bus="B", on=False, kv=115.0):
    return vc.ShuntInput(shunt_id=i, kind="capacitor", bus=bus, vn_kv=kv, in_service=on)


def _rea(i="r1", bus="B", on=False, kv=230.0):
    return vc.ShuntInput(shunt_id=i, kind="reactor", bus=bus, vn_kv=kv, in_service=on)


def _shunts(items, vm, prev=None, blocked=None, svc=None):
    return vc.shunt_actions(
        items,
        vm,
        P,
        previous_state=prev or {},
        blocked=blocked or set(),
        svc_free_buses=svc or set(),
    )


@pytest.mark.parametrize(
    ("on", "v", "expected"),
    [(False, 0.96, [True]), (False, 0.98, []), (True, 1.04, [False]), (True, 1.0, [])],
)
def test_capacitor_switches_by_band(on, v, expected):
    acts, _ = _shunts([_cap(on=on)], {"B": v})
    assert [a.value for a in acts] == expected


def test_reactor_500kv_uses_its_own_threshold():
    acts, _ = _shunts([_rea(kv=500.0)], {"B": 1.025})
    assert [a.value for a in acts] == [True]
    acts, _ = _shunts([_rea(kv=230.0)], {"B": 1.025})
    assert acts == []


def test_one_shunt_per_bus_in_id_order():
    acts, _ = _shunts([_cap("c2"), _cap("c1")], {"B": 0.9})
    assert [a.element_id for a in acts] == ["c1"]


def test_shunt_that_would_go_back_is_frozen():
    acts, blocks = _shunts([_cap(on=True)], {"B": 1.05}, prev={"c1": False})
    assert acts == []
    assert blocks[0].reason == "oscila" and blocks[0].element_id == "c1"


def test_bus_with_free_svc_is_left_to_the_svc():
    acts, _ = _shunts([_cap()], {"B": 0.9}, svc={"B"})
    assert acts == []


def test_bus_without_voltage_is_ignored():
    acts, _ = _shunts([_cap()], {"B": math.nan})
    assert acts == []


# --- Taps --------------------------------------------------------------------------


def _tap(side="hv", step=1.25, pos=10, lo=1, hi=21, i="t1"):
    return vc.TapInput(
        trafo_id=i,
        lv_bus="L",
        tap_side=side,
        tap_pos=pos,
        tap_min=lo,
        tap_max=hi,
        tap_step_percent=step,
    )


@pytest.mark.parametrize(
    ("side", "step", "v", "direction"),
    [
        ("hv", 1.25, 1.05, +1),  # tap en alta, paso +: subir posición baja la tensión de baja
        ("hv", 1.25, 0.95, -1),
        ("lv", 1.25, 1.05, -1),  # tap en baja: subir posición sube la tensión de baja
        ("hv", -1.25, 1.05, -1),  # paso negativo invierte
    ],
)
def test_tap_moves_in_the_right_direction(side, step, v, direction):
    acts, _ = vc.tap_actions([_tap(side, step)], {"L": v}, P, last_direction={}, blocked=set())
    assert len(acts) == 1
    assert (acts[0].value - 10) * direction > 0


def test_tap_moves_needed_steps_at_once():
    # 1,05 → banda 1,02: 0,03 / 0,0125 = 2,4 → 3 pasos
    acts, _ = vc.tap_actions([_tap()], {"L": 1.05}, P, last_direction={}, blocked=set())
    assert acts[0].value == 13


def test_tap_stops_at_its_limit():
    acts, _ = vc.tap_actions([_tap(pos=20, hi=21)], {"L": 1.2}, P, last_direction={}, blocked=set())
    assert acts[0].value == 21
    acts, _ = vc.tap_actions([_tap(pos=21, hi=21)], {"L": 1.2}, P, last_direction={}, blocked=set())
    assert acts == []


def test_tap_reversing_is_frozen():
    acts, blocks = vc.tap_actions(
        [_tap()], {"L": 0.95}, P, last_direction={"t1": +1}, blocked=set()
    )
    assert acts == [] and blocks[0].reason == "oscila"


def test_tap_without_effect_is_reverted_and_blocked():
    """El último movimiento (+2 pasos de 1,25 %) apenas cambió la baja: se revierte y se bloquea."""
    last = {"t1": vc.TapMove(prev_pos=8, steps=2, vm_before=0.975)}
    acts, blocks = vc.tap_actions(
        [_tap(step=-1.25)],
        {"L": 0.976},
        P,
        last_direction={"t1": +1},
        blocked=set(),
        last_move=last,
    )
    assert [(a.element_id, a.value) for a in acts] == [("t1", 8)]
    assert [(b.element_id, b.reason) for b in blocks] == [("t1", "sin_efecto")]


def test_tap_with_effect_keeps_moving():
    # 2 pasos de 1,25 % esperaban 0,025; cambió 0,010 (40 % > 25 %): sigue hacia la banda.
    last = {"t1": vc.TapMove(prev_pos=8, steps=2, vm_before=0.955)}
    acts, blocks = vc.tap_actions(
        [_tap(step=-1.25)],
        {"L": 0.965},
        P,
        last_direction={"t1": +1},
        blocked=set(),
        last_move=last,
    )
    assert blocks == [] and acts[0].value > 10


def test_tap_in_band_or_without_voltage_does_nothing():
    for v in (1.0, math.nan):
        acts, _ = vc.tap_actions([_tap()], {"L": v}, P, last_direction={}, blocked=set())
        assert acts == []


# --- Consignas (S39) ---------------------------------------------------------------


GENS = {
    "g1": vc.GenInput("g1", "T1", 1.0),
    "g2": vc.GenInput("g2", "T2", 1.0),
    "g3": vc.GenInput("g3", "T3", 1.05),
}


def _sp(oor, near, last=None, blocked=None):
    return vc.setpoint_actions(
        oor, near, GENS, P, last_direction=last or {}, blocked=blocked or set()
    )


def test_setpoint_raises_nearest_generators_for_low_bus():
    acts, _ = _sp([("X", +1, 0.88)], {"X": ["g1", "g2", "g3"]})
    assert [(a.element_id, a.value) for a in acts] == [("T1", 1.01), ("T2", 1.01)]


def test_setpoint_respects_band():
    acts, _ = _sp([("X", +1, 0.88)], {"X": ["g3"]})
    assert acts == []


def test_setpoint_reversal_is_frozen():
    acts, blocks = _sp([("X", -1, 1.12)], {"X": ["g1"]}, last={"T1": +1})
    assert acts == [] and blocks[0].element_id == "T1" and blocks[0].reason == "oscila"


def test_setpoint_first_need_wins_and_order_is_deterministic():
    a1, _ = _sp([("Y", -1, 1.12), ("X", +1, 0.88)], {"X": ["g1"], "Y": ["g1"]})
    a2, _ = _sp([("X", +1, 0.88), ("Y", -1, 1.12)], {"X": ["g1"], "Y": ["g1"]})
    assert a1 == a2 and a1[0].value == 1.01


# --- Causas (F8) -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("kw", "cause"),
    [
        (
            dict(status="sin_cerrar", blocked_near=True, generator_at_limit_near=True, radial=True),
            "control_sin_cerrar",
        ),
        (
            dict(status="cerrado", blocked_near=True, generator_at_limit_near=True, radial=True),
            "equipo_bloqueado",
        ),
        (
            dict(status="cerrado", blocked_near=False, generator_at_limit_near=True, radial=True),
            "generacion_en_limite",
        ),
        (
            dict(status="cerrado", blocked_near=False, generator_at_limit_near=False, radial=True),
            "extremo_radial",
        ),
        (
            dict(status="cerrado", blocked_near=False, generator_at_limit_near=False, radial=False),
            "sin_causa_identificada",
        ),
    ],
)
def test_out_of_range_cause_order(kw, cause):
    assert vc.out_of_range_cause(**kw) == cause


def test_needs():
    assert vc.needs(0.88, 0.9, 1.1) == 1
    assert vc.needs(1.12, 0.9, 1.1) == -1
    assert vc.needs(1.0, 0.9, 1.1) == 0
    assert vc.needs(math.nan, 0.9, 1.1) == 0
