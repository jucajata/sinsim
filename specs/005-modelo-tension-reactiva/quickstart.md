# Quickstart: validar el modelo de tensión y reactiva

**Feature**: 005-modelo-tension-reactiva

Sirve para comprobar de punta a punta que la feature cumple la spec. Todo corre sin internet,
con el snapshot incluido (2026-10-20).

## Requisitos

- `uv sync` en `backend/` y `pnpm install` en `frontend/`, como siempre.
- `config/defaults.toml` con `[voltage] model = "controlado"`, que es el valor por defecto.

## 1. 23 de 24 periodos convergen con tensiones en rango (SC-026 a SC-028, SC-031)

```bash
cd backend && uv run pytest tests/integration/test_all_periods.py -q
```

Esperado: 23 pruebas pasan y el periodo 21 queda como falla esperada (`xfail`, research R13). Cada
periodo verifica también SC-027 y SC-028.

## 2. El control queda a la vista (HU-12, HU-13)

```bash
uv run sinsim run --fecha 2026-10-20 --periodo 20
```

Esperado:
- estado `convergio`;
- bloque «Control de tensión» con `cerrado` (o `sin cerrar` con la lista de equipos);
- barras fuera de rango dentro del umbral de SC-027, cada una con su causa en la lista de
  violaciones.

Con `--periodo 21` (limitación conocida, research R13) el estado es `no_convergio`, con
diagnóstico.

## 3. Determinismo, modelo simple y cortocircuito (SC-029, SC-032)

```bash
uv run pytest tests/integration/test_voltage_model.py -q
```

## 4. Determinismo (SC-029)

```bash
uv run sinsim run --fecha 2026-10-20 --periodo 20 --json > /tmp/a.json
uv run sinsim run --fecha 2026-10-20 --periodo 20 --json > /tmp/b.json
```

Esperado: `run.result` y `run.control` son iguales en los dos archivos. Solo cambian
`run_id` y las marcas de tiempo, como verifica la prueba de integración.

## 5. Reglas en redes de prueba (SC-030)

```bash
uv run pytest tests/unit/test_voltage_control.py tests/integration/test_voltage_toy_networks.py -q
```

Cubre:
- la entrada y salida de condensadores por banda;
- el sentido y el límite de un tap;
- la reactiva del elevador, contra el cálculo a mano;
- la histéresis de las consignas;
- la reversión de una tanda que impide converger.

## 6. Modelo simple, cortocircuito y N-1 (SC-032, FR-086)

```bash
uv run pytest tests/integration/test_voltage_model.py -k "simple or sc or n1" -q
```

Esperado:
- con `model = "simple"`, el flujo coincide con la 0.7.2;
- el cortocircuito del snapshot incluido no cambia;
- el flujo base del N-1 reproduce el de la ejecución con su estado de control.

## 7. Interfaz

Con `make dev`:
1. Abre el 2026-10-20, periodo 21, y corre el flujo.
2. En el resumen deben aparecer los contadores del control.
3. En la calidad, la sección «Control de tensión» debe listar los equipos maniobrados, los taps,
   las consignas y los generadores en límite.
4. La exportación debe incluir `control.csv`.

## 8. Rendimiento (SC-031)

La misma prueba del paso 1 mide cada periodo: construir el caso y correr el flujo debe tardar
menos de 30 s.

## Validación interna (fuera del repositorio)

La comparación de tensiones contra la referencia privada se corre con los scripts del scratchpad
de la sesión. Sus datos y resultados no entran al repositorio ni a estas pruebas.
