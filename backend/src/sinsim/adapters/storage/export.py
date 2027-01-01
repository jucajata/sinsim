"""Exportación de una ejecución (FR-032, SC-007; contracts/export-format.md).

Produce `barras.csv`, `lineas.csv`, `transformadores.csv`, `generadores.csv` y `metadatos.json`.
Los CSV van en UTF-8 sin BOM, separador `,`, decimal `.` y float64 sin redondear (`repr`), para
que la comparación valor a valor con la API sea exacta. Si la ejecución no convergió, solo se
escribe `metadatos.json` con el diagnóstico (FR-022).
"""

from __future__ import annotations

import csv
import io
import json
import zipfile
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from sinsim.domain.entities import Run, StudyCase

CSV_FILES = (
    "barras.csv",
    "lineas.csv",
    "transformadores.csv",
    "generadores.csv",
    "violaciones.csv",
    "control.csv",
)
METADATA_FILE = "metadatos.json"
CONTROL_FIELDS = (
    "etapa",
    "elemento",
    "estado_final",
    "valor_inicial",
    "valor_final",
    "barra",
    "vm_pu_disparo",
    "bloqueado",
    "motivo",
)


def _csv(rows: Sequence[BaseModel], extra: dict[str, Any] | None = None) -> bytes:
    """Serializa modelos a CSV; los floats conservan su precisión completa."""
    buf = io.StringIO()
    if not rows:
        return b""
    first = rows[0].model_dump()
    fields = list(first) + list(extra or {})
    writer = csv.DictWriter(buf, fieldnames=fields, lineterminator="\n")
    writer.writeheader()
    for row in rows:
        data = row.model_dump()
        data.update(extra or {})
        writer.writerow(
            {
                k: (repr(v) if isinstance(v, float) else ("" if v is None else v))
                for k, v in data.items()
            }
        )
    return buf.getvalue().encode("utf-8")


def _trafos_csv(rows: Iterable[BaseModel]) -> bytes:
    """Transformadores con la columna `tipo` (2w/3w) derivada de `kind`."""
    items = list(rows)
    if not items:
        return b""
    buf = io.StringIO()
    fields = [*items[0].model_dump().keys(), "tipo"]
    writer = csv.DictWriter(buf, fieldnames=fields, lineterminator="\n")
    writer.writeheader()
    for row in items:
        data = row.model_dump()
        kind = data.get("kind")
        data["tipo"] = "3w" if kind == "trafo3w" else "elevador" if kind == "elevador" else "2w"
        writer.writerow(
            {
                k: (repr(v) if isinstance(v, float) else ("" if v is None else v))
                for k, v in data.items()
            }
        )
    return buf.getvalue().encode("utf-8")


def control_csv(run: Run) -> bytes:
    """`control.csv` (spec 005): una fila por acción final del control; si no hay, el encabezado."""
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=CONTROL_FIELDS, lineterminator="\n")
    writer.writeheader()
    c = run.control
    if c is not None and c.status != "no_aplica":
        blocked = {b.element_id: b.reason for b in c.blocked}

        def row(**kw: Any) -> None:
            kw.setdefault("bloqueado", kw["elemento"] in blocked)
            kw.setdefault("motivo", blocked.get(kw["elemento"], ""))
            writer.writerow({k: (repr(v) if isinstance(v, float) else v) for k, v in kw.items()})

        for sh in c.switched_shunts:
            row(
                etapa=sh.stage,
                elemento=sh.shunt_id,
                estado_final="en servicio" if sh.in_service else "fuera de servicio",
                valor_inicial="en servicio",
                valor_final="en servicio" if sh.in_service else "fuera de servicio",
                barra=sh.bus,
                vm_pu_disparo=sh.vm_pu_trigger,
            )
        for t in c.tap_changes:
            row(
                etapa="tap",
                elemento=t.trafo_id,
                estado_final="en el límite" if t.at_limit else "movido",
                valor_inicial=t.tap_neutral,
                valor_final=t.tap_pos,
                barra="",
                vm_pu_disparo="",
            )
        for sp in c.setpoints:
            row(
                etapa="consigna",
                elemento=sp.gen_id,
                estado_final="ajustada",
                valor_inicial=1.0,
                valor_final=sp.vm_pu,
                barra="",
                vm_pu_disparo="",
            )
        listed = {s.shunt_id for s in c.switched_shunts} | {t.trafo_id for t in c.tap_changes}
        for b in c.blocked:
            if b.element_id not in listed:
                row(
                    etapa=b.stage,
                    elemento=b.element_id,
                    estado_final="bloqueado",
                    valor_inicial="",
                    valor_final="",
                    barra="",
                    vm_pu_disparo="",
                )
    return buf.getvalue().encode("utf-8")


def metadata(case: StudyCase, run: Run, attribution: str) -> dict[str, Any]:
    """Contenido de `metadatos.json`."""
    q = case.quality
    result = run.result
    return {
        "trace": run.trace.model_dump(mode="json"),
        "solver": run.solver.model_dump(mode="json"),
        "status": run.status,
        "case_id": case.case_id,
        "label": run.label,
        "quality_summary": {
            "balance": q.balance.model_dump(mode="json"),
            "unlocated_resources": len(q.unlocated_resources),
            "unlocated_demand": len(q.unlocated_demand),
            "transfers": len(q.transfers),
            "excluded": len(q.excluded),
            "imputed": len(q.imputed),
            "not_modeled": len(q.not_modeled),
            "missing_commissioning_date": sum(
                len(m.elements) for m in q.missing_commissioning_date
            ),
            "dispatched_before_commissioning": len(q.dispatched_before_commissioning),
            "islands": len(q.islands),
            "physical_issues": len(q.physical_issues),
            "step_ups_curated": sum(1 for u in q.step_ups if u.kind == "curado"),
            "step_ups_generic": sum(1 for u in q.step_ups if u.kind == "generico"),
            "step_ups_mixed": sum(1 for u in q.step_ups if u.kind == "mixto"),
            "q_limits_imputed": len(q.q_limits_imputed),
            "tap_side_corrected": len(q.tap_side_corrected),
        },
        "voltage_model": q.voltage_model,
        "control_status": run.control.status if run.control else None,
        "control_iterations": run.control.iterations if run.control else None,
        "control_start": run.control.start if run.control else None,
        "assumptions": case.assumptions,
        "limits": [lim.model_dump(mode="json") for lim in result.summary.limits] if result else [],
        "warnings": list(result.summary.warnings) if result else list(case.warnings),
        "diagnostics": run.diagnostics.model_dump(mode="json") if run.diagnostics else None,
        "attribution": attribution,
    }


def export_files(case: StudyCase, run: Run, attribution: str) -> dict[str, bytes]:
    """Archivos de la exportación: nombre → contenido."""
    files: dict[str, bytes] = {
        METADATA_FILE: json.dumps(
            metadata(case, run, attribution), ensure_ascii=False, indent=2
        ).encode("utf-8")
    }
    if run.result is None:
        return files
    r = run.result
    files["barras.csv"] = _csv(r.buses)
    files["lineas.csv"] = _csv(r.lines)
    files["transformadores.csv"] = _trafos_csv(r.trafos)
    files["generadores.csv"] = _csv(r.generators)
    # FR-037: una fila por violación, con límite y fuente; vacío si no hay ninguna.
    files["violaciones.csv"] = (
        _csv(r.summary.violations)
        if r.summary.violations
        else (b"kind,element,subarea,value,limit,deviation,unit,source,cause\n")
    )
    files["control.csv"] = control_csv(run)
    return files


def write_export(case: StudyCase, run: Run, attribution: str, out_dir: Path) -> list[Path]:
    """Escribe la exportación en un directorio y devuelve las rutas creadas."""
    out_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for name, content in export_files(case, run, attribution).items():
        path = out_dir / name
        path.write_bytes(content)
        written.append(path)
    return written


def export_zip(case: StudyCase, run: Run, attribution: str) -> bytes:
    """La exportación como `.zip` en memoria (para la API)."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, content in export_files(case, run, attribution).items():
            zf.writestr(name, content)
    return buf.getvalue()
