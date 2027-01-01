"""Filtro por fecha de puesta en operación, común al flujo y al cortocircuito (FR-110, S51)."""

from __future__ import annotations

from datetime import date

import pandas as pd

from sinsim.domain.commissioning import starts_after

COLUMN = "commissioning_date"


def not_yet_commissioned(df: pd.DataFrame, on: date) -> pd.Series:
    """Máscara de los equipos cuya fecha de puesta en operación es posterior a `on`."""
    return (
        df[COLUMN].map(lambda v: starts_after(v if isinstance(v, str) else None, on)).astype(bool)
    )


def commissioned_or_all(units: pd.DataFrame, on: date, p_mw: float) -> tuple[pd.DataFrame, bool]:
    """Unidades que ya operan en `on` si bastan para la potencia programada; si no, todas.

    Un despacho mayor que la capacidad de las unidades que ya operan (o sin ninguna que opere)
    indica que las tardías ya generaban: la generación no se descarta ni se concentra en las demás.

    Args:
        units: Unidades del recurso, con `p_max_mw` y la fecha de puesta en operación.
        on: Fecha del despacho.
        p_mw: Potencia programada del recurso en el periodo.

    Returns:
        `(unidades, conflicto)`; `conflicto` es `True` si hizo falta conservar unidades tardías.
        Si falta el `p_max_mw` de una unidad que ya opera, se supone que bastan.
    """
    late = not_yet_commissioned(units, on)
    started = units[~late]
    enough = len(started) > 0 and not p_mw > started.p_max_mw.astype(float).sum(skipna=False)
    if not late.any() or enough:
        return started, False
    return units, True


__all__ = ["COLUMN", "commissioned_or_all", "not_yet_commissioned"]
