"""Control de tensión sobre redes de prueba (spec 005, SC-030; T514)."""

from __future__ import annotations

import copy
import math

import pandapower as pp
import pytest

from sinsim.config import load_config
from sinsim.services import voltage_control as svc

SOLVER = {
    "algorithm": "nr",
    "max_iteration": 30,
    "tolerance_mva": 1e-8,
    "enforce_q_lims": True,
    "distributed_slack": False,
    "calculate_voltage_angles": True,
}


@pytest.fixture(scope="module")
def cfg():
    return load_config()


def _weak_bus_with_capacitor(load_mvar: float) -> pp.pandapowerNet:
    net = pp.create_empty_network(f_hz=60.0, sn_mva=100.0)
    b0 = pp.create_bus(net, vn_kv=115.0, name="A|115")
    b1 = pp.create_bus(net, vn_kv=115.0, name="B|115")
    pp.create_ext_grid(net, b0, vm_pu=1.0)
    pp.create_line_from_parameters(
        net,
        b0,
        b1,
        length_km=60,
        r_ohm_per_km=0.05,
        x_ohm_per_km=0.4,
        c_nf_per_km=0.0,
        max_i_ka=1.0,
        name="L",
    )
    pp.create_load(net, b1, p_mw=40.0, q_mvar=load_mvar, name="carga")
    pp.create_shunt(
        net,
        b1,
        q_mvar=-15.0,
        name="capacitor:C1",
        kind="capacitor",
        switchable=True,
        in_service=False,
    )
    return net


def test_capacitor_enters_below_band(cfg):
    net = _weak_bus_with_capacitor(load_mvar=15.0)
    pp.runpp(net, numba=False)
    assert net.res_bus.vm_pu[1] < 0.97
    rep = svc.run_controlled(net, cfg, SOLVER)
    assert rep.status == "cerrado"
    assert bool(net.shunt.in_service[0]) is True
    assert net.res_bus.vm_pu[1] > net.res_bus.vm_pu[1] - 1  # flujo final con resultado
    assert rep.switched_shunts == []  # en servicio, como en PARATEC: no se lista


def test_capacitor_leaves_above_band(cfg):
    net = _weak_bus_with_capacitor(load_mvar=-25.0)  # carga capacitiva: tensión alta
    net.shunt.loc[0, "in_service"] = True
    pp.runpp(net, numba=False)
    assert net.res_bus.vm_pu[1] > 1.03
    rep = svc.run_controlled(net, cfg, SOLVER)
    assert bool(net.shunt.in_service[0]) is False
    assert [s.shunt_id for s in rep.switched_shunts] == ["capacitor:C1"]
    assert rep.switched_shunts[0].vm_pu_trigger > 1.03


def _ltc_net(tap_max: int = 21) -> pp.pandapowerNet:
    net = pp.create_empty_network(f_hz=60.0, sn_mva=100.0)
    hv = pp.create_bus(net, vn_kv=230.0, name="H|230")
    lv = pp.create_bus(net, vn_kv=115.0, name="L|115")
    pp.create_ext_grid(net, hv, vm_pu=1.0)
    pp.create_transformer_from_parameters(
        net,
        hv,
        lv,
        sn_mva=150,
        vn_hv_kv=230,
        vn_lv_kv=115,
        vkr_percent=0.3,
        vk_percent=12,
        pfe_kw=0,
        i0_percent=0,
        tap_side="hv",
        tap_neutral=11,
        tap_min=1,
        tap_max=tap_max,
        tap_pos=11,
        tap_step_percent=1.25,
        tap_changer_type="Ratio",
        name="trafo:T1",
        ltc=True,
    )
    pp.create_load(net, lv, p_mw=110.0, q_mvar=50.0)
    return net


def test_tap_brings_low_side_into_band(cfg):
    net = _ltc_net()
    pp.runpp(net, numba=False)
    assert net.res_bus.vm_pu[1] < 0.98
    rep = svc.run_controlled(net, cfg, SOLVER)
    assert net.trafo.tap_pos[0] < 11  # tap en alta con paso +: bajar posición sube la baja
    assert 0.98 <= net.res_bus.vm_pu[1] <= 1.02 + 1e-6
    assert rep.tap_changes[0].trafo_id == "trafo:T1"


def test_tap_stops_at_its_limit(cfg):
    net = _ltc_net()
    net.trafo.loc[0, ["tap_min", "tap_pos", "tap_neutral"]] = [10, 11, 11]
    rep = svc.run_controlled(net, cfg, SOLVER)
    assert net.trafo.tap_pos[0] == 10
    assert rep.tap_changes[0].at_limit is True


def test_step_up_reactive_matches_hand_calculation(cfg):
    net = pp.create_empty_network(f_hz=60.0, sn_mva=100.0)
    hv = pp.create_bus(net, vn_kv=230.0, name="H|230")
    term = pp.create_bus(net, vn_kv=13.8, name="G@H|230|term")
    pp.create_ext_grid(net, hv, vm_pu=1.0)
    pp.create_transformer_from_parameters(
        net,
        hv,
        term,
        sn_mva=120,
        vn_hv_kv=230,
        vn_lv_kv=13.8,
        vkr_percent=0.0,
        vk_percent=12.0,
        pfe_kw=0,
        i0_percent=0,
        name="elev:G@H|230",
        ltc=False,
    )
    pp.create_gen(net, term, p_mw=100.0, vm_pu=1.0, min_q_mvar=-50, max_q_mvar=60, name="G@H|230")
    svc.run_controlled(net, cfg, SOLVER)
    i_ka = float(net.res_trafo.i_lv_ka[0])
    x_ohm = 0.12 * 13.8**2 / 120
    q_hand = 3 * i_ka**2 * x_ohm
    assert float(net.res_trafo.ql_mvar[0]) == pytest.approx(q_hand, rel=0.01)


def test_batch_that_prevents_convergence_is_reverted_and_blocked(cfg, monkeypatch):
    net = _weak_bus_with_capacitor(load_mvar=15.0)
    calls = {"n": 0}
    real = svc._runpp

    def flaky(n, solver, init):
        calls["n"] += 1
        if calls["n"] == 2:  # el flujo tras la primera tanda
            raise pp.LoadflowNotConverged("forzado en la prueba")
        real(n, solver, init)

    monkeypatch.setattr(svc, "_runpp", flaky)
    rep = svc.run_controlled(net, cfg, SOLVER)
    assert bool(net.shunt.in_service[0]) is False
    assert [(b.element_id, b.reason) for b in rep.blocked] == [("capacitor:C1", "impide_converger")]
    assert rep.status == "cerrado"


def test_same_network_same_report(cfg):
    base = _ltc_net()
    a, b = copy.deepcopy(base), copy.deepcopy(base)
    ra = svc.run_controlled(a, cfg, SOLVER)
    rb = svc.run_controlled(b, cfg, SOLVER)
    assert ra == rb
    assert math.isclose(float(a.res_bus.vm_pu[1]), float(b.res_bus.vm_pu[1]), abs_tol=0)
