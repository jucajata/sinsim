"""Elevadores de PARATEC: búsqueda y par alta–baja, compartidos por cortocircuito y flujo.

Spec 004 (FR-065) y spec 005 (FR-077, research R8). Los elementos que el flujo crea para los
elevadores se marcan con `FLOW_TRAFO_PREFIX` y `FLOW_BUS_SUFFIX` para que el cortocircuito los
descarte.
"""

from __future__ import annotations

import pandas as pd

from sinsim.domain import shortcircuit as rules

FLOW_TRAFO_PREFIX = "elev:"
"""Nombre de los transformadores elevadores del flujo: `elev:<gen_id>`."""
FLOW_BUS_SUFFIX = "|term"
"""Nombre de las barras de generación del flujo: `<gen_id>|term`."""


def step_up_row(trafo_id: str, t2: pd.DataFrame, t3: pd.DataFrame) -> tuple[pd.Series, str] | None:
    """Fila del elevador en `trafos2w` (`"2w"`) o `trafos3w` (`"3w"`), o `None` si no está."""
    hit = t2[t2["trafo_id"] == trafo_id]
    if not hit.empty:
        return hit.iloc[0], "2w"
    hit = t3[t3["trafo_id"] == trafo_id]
    if not hit.empty:
        return hit.iloc[0], "3w"
    return None


def positive_or_zero(value: object) -> float:
    """Pérdidas de cobre faltantes (NaN/None) valen 0 en la red de cortocircuito."""
    try:
        v = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 0.0
    return v if v == v and v > 0 else 0.0


def lv_side(row: pd.Series, kind: str, rated_u: float | None) -> tuple[float, float, float, float]:
    """`(vn_lv_kv, sn_mva, vk_percent, vkr_percent)` del par alta–baja del elevador.

    En un tridevanado se usa el devanado por debajo de 57,5 kV más cercano a `ratedU` (o el más
    bajo) y la impedancia del par alta–ese devanado según la convención de pandapower.
    """
    if kind == "2w":
        return (
            float(row["vn_lv_kv"]),
            float(row["sn_mva"]),
            float(row["vk_percent"]),
            positive_or_zero(row.get("vkr_percent")),
        )
    options: list[tuple[float, str]] = []
    for side in ("mv", "lv"):
        v = float(row[f"vn_{side}_kv"])
        if v < rules.SDL_MAX_KV:
            options.append((v, side))
    if not options:
        options = [(float(row["vn_lv_kv"]), "lv")]
    if rated_u is not None:
        v, side = min(options, key=lambda o: abs(o[0] - rated_u))
    else:
        v, side = min(options)
    # Convención de pandapower para 3 devanados: vk_hv = HV–MV, vk_mv = MV–LV, vk_lv = HV–LV.
    pair = "hv" if side == "mv" else "lv"
    sn = float(min(row["sn_hv_mva"], row[f"sn_{side}_mva"]))
    vkr = positive_or_zero(row.get(f"vkr_{pair}_percent"))
    return v, sn, float(row[f"vk_{pair}_percent"]), vkr


__all__ = ["FLOW_BUS_SUFFIX", "FLOW_TRAFO_PREFIX", "lv_side", "positive_or_zero", "step_up_row"]
