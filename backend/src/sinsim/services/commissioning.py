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


def commissioned_or_all(units: pd.DataFrame, on: date) -> tuple[pd.DataFrame, bool]:
    """Unidades de un recurso despachado que ya operan en `on`; si no hay ninguna, todas.

    El despacho programa potencia para el recurso, así que su generación no se descarta aunque
    PARATEC ponga todas sus unidades en operación más tarde.

    Returns:
        `(unidades, conflicto)`; `conflicto` es `True` si ninguna unidad opera todavía.
    """
    late = not_yet_commissioned(units, on)
    if len(units) and late.all():
        return units, True
    return units[~late], False


__all__ = ["COLUMN", "commissioned_or_all", "not_yet_commissioned"]
