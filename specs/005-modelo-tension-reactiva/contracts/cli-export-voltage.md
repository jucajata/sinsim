# Contrato: salida de `sinsim run` y exportación del flujo (delta 005)

Son cambios sobre [cli.md](../../001-flujo-potencia-despacho/contracts/cli.md) y
[export-format.md](../../001-flujo-potencia-despacho/contracts/export-format.md) de la spec 001. No
hay comandos ni opciones nuevas: el modelo de tensión se elige en la configuración (`[voltage]`,
FR-085), no por línea de comandos.

## `sinsim run` — salida en texto

Después del estado del flujo, si es AC, se imprime un bloque «Control de tensión»:

```
Control de tensión (modelo controlado): cerrado en 9 flujos, arranque consigna_inicial
  condensadores/reactores maniobrados: 12 · taps movidos: 41 · consignas ajustadas: 7
  generadores en límite de Q: 23 · equipos bloqueados: 0
  barras fuera de rango: 5 (ver violaciones)
```

- Con `status = sin_cerrar`, la primera línea dice «sin cerrar tras N flujos» y se agrega la línea
  «siguen cambiando: …», con un máximo de 10 nombres.
- Con el modelo «simple», el bloque dice «Control de tensión: modelo simple (sin control)».
- En DC el bloque no se imprime.
- Con `--json`, el objeto `run` incluye `control`
  ([openapi-voltage.yaml](./openapi-voltage.yaml)).

El reporte de calidad que se imprime antes del flujo suma tres conteos: «elevadores: N curados, M
genéricos, K mixtos», «límites de Q imputados: N» y «lado del tap corregido: N».

## Exportación (`--exportar DIR` y botón de la interfaz)

| Archivo | Cambio |
|---|---|
| `generadores.csv` | Columnas nuevas `vm_pu_setpoint`, `q_min_mvar`, `q_max_mvar` y `at_q_limit` |
| `transformadores.csv` | Columna nueva `tap_pos`; filas nuevas de elevadores (`tipo = elevador`) |
| `violaciones.csv` | Columna nueva `cause` (mismo nombre que el campo de `Violation`, como las demás columnas), vacía para las sobrecargas |
| `control.csv` (nuevo) | Una fila por acción final del control: `etapa` (reactor, condensador, tap, consigna), `elemento`, `estado_final`, `valor_inicial`, `valor_final`, `barra`, `vm_pu_disparo`, `bloqueado`, `motivo` |
| `metadatos.json` | Campos nuevos `voltage_model`, `control_status`, `control_iterations` y `control_start`. `quality_summary` suma `step_ups_curated`, `step_ups_generic`, `q_limits_imputed` y `tap_side_corrected` |

Con el modelo «simple», `control.csv` sale vacío, con solo el encabezado, y
`control_status = no_aplica`. La atribución a XM no cambia (III.10).
