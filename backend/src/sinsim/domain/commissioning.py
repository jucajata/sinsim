"""Fecha de puesta en operación de un equipo (FR-110, S51): regla pura."""

from __future__ import annotations

from datetime import date


def starts_after(commissioning_date: str | None, on: date) -> bool:
    """Indica si el equipo entra en operación después de `on`.

    Args:
        commissioning_date: Fecha de puesta en operación, `YYYY-MM-DD`, o `None` si no se conoce.
        on: Fecha del despacho.

    Returns:
        `True` solo si la fecha se conoce y es posterior a `on`; el mismo día el equipo ya opera.
    """
    return commissioning_date is not None and date.fromisoformat(commissioning_date) > on


__all__ = ["starts_after"]
