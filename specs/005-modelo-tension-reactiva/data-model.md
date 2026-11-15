# Modelo de datos: modelo de tensión y potencia reactiva del flujo

**Feature**: 005-modelo-tension-reactiva | **Spec**: [spec.md](./spec.md)

Las entidades nuevas van en `backend/src/sinsim/domain/entities.py` y son Pydantic inmutables
(`Frozen`). Cada lista nueva tiene `[]` por defecto, para que los casos y ejecuciones guardados
con la 0.7.x se sigan leyendo.

## 1. Tipos

| Tipo | Valores |
|---|---|
| `VoltageModel` | `controlado`, `simple` |
| `QLimitMethod` | `publicado`, `factor_potencia` (S32), `factor_potencia_por_defecto` (S32, sin cos φ publicado) |
| `StepUpKind` | `curado`, `generico`, `mixto` |
| `ControlStage` | `reactor`, `condensador`, `tap`, `consigna` (orden de RUR art. 7.1.5.5.8.1) |
| `ControlStatus` | `cerrado`, `sin_cerrar`, `no_aplica` (modelo simple; en DC `control` es `null`) |
| `StartStrategy` | `consigna_inicial`, `consigna_maxima`, `arranque_plano` (research R4) |
| `OutOfRangeCause` | `extremo_radial`, `generacion_en_limite`, `control_sin_cerrar`, `equipo_bloqueado`, `sin_causa_identificada` |

## 2. Columnas nuevas de tablas normalizadas

Los snapshots nuevos las traen de origen, y la versión del scraper sube. Los anteriores las
completan en memoria desde `raw/` al cargarse, sin escribir nada (constitución III.4, patrón
`_with_machine_params_from_raw`).

| Tabla | Columna | Tipo | Origen PARATEC | Regla |
|---|---|---|---|---|
| `trafos2w`, `trafos3w` | `ltc` | bool | `ltcFlag` | `null` → `false` |
| `shunts` | `maneuverable` | bool | Reactor `isManeuverable` (1/0) | Condensadores: `true` (se maniobran por diseño; research R7) |

## 3. Tablas del caso (`ModelTables`)

- **`gens`**: se agregan estas columnas.
  - `terminal_bus` (str | null): barra de generación detrás del elevador.
  - `step_up_kind` (`StepUpKind` | null).
  - `q_min_method` y `q_max_method` (`QLimitMethod`).
  - `units_online` (int, S34).

  `bus` sigue siendo la barra de alta.
- **`step_ups`** (nueva): una fila por recurso con elevador.

  | Columna | Tipo | Regla |
  |---|---|---|
  | `step_up_id` | str | `elev:<gen_id>` |
  | `gen_id` | str | Recurso del despacho |
  | `hv_bus`, `lv_bus` | str | `lv_bus` = `<gen_id>\|term` |
  | `sn_mva` | float | Suma de los elevadores de las unidades en línea; mínimo 1,05 · P programada |
  | `vk_percent`, `vkr_percent` | float | Promedio de los curados, o la mediana del rango (S35) |
  | `vn_lv_kv` | float | Mediana de los curados, o la tensión de baja más frecuente (S35) |
  | `trafo_ids` | list[str] | Elevadores de PARATEC usados; vacío si el elevador es genérico |
  | `kind` | `StepUpKind` | |

- **`trafos`**: suma `ltc` (bool), y `tap_side_corrected` (bool) cuando un `mv` publicado en dos
  devanados se corrige (FR-081).
- **`shunts`**: usa la columna `kind` existente (`reactor` | `capacitor`) y suma `switchable`. Un shunt es maniobrable si es
  condensador, o si es reactor con `maneuverable = true` que no es de línea.

En el modelo «simple» no hay `step_ups`, los generadores no tienen `terminal_bus` y las columnas
nuevas no afectan nada.

## 4. Reporte de calidad del caso (`QualityReport`, campos nuevos)

| Campo | Tipo | Contenido |
|---|---|---|
| `voltage_model` | `VoltageModel` | Modelo con que se construyó el caso |
| `step_ups` | list[`StepUpUse`] | `gen_id`, `kind`, `trafo_ids`, `sn_mva`, `vk_percent`, `vn_lv_kv`, `units_online` |
| `q_limits_imputed` | list[`QLimitImputation`] | `gen_id`, `q_min_mvar`, `q_max_mvar`, `method`, `cos_phi` |
| `tap_side_corrected` | list[str] | Transformadores cuyo `mv` se corrigió |

## 5. Estado de control de una ejecución (`Run.control`, nuevo)

`ControlReport`, presente en ejecuciones AC; `null` en DC y en ejecuciones de la 0.7.x:

| Campo | Tipo | Contenido |
|---|---|---|
| `status` | `ControlStatus` | |
| `iterations` | int | Flujos corridos por el control |
| `start` | `StartStrategy` | Arranque que convergió |
| `switched_shunts` | list[`ShuntState`] | `shunt_id`, `kind` (`reactor` \| `capacitor`), `in_service`, `bus`, `vm_pu_trigger`, `stage` |
| `tap_changes` | list[`TapState`] | `trafo_id`, `tap_pos`, `tap_neutral`, `tap_min`, `tap_max`, `at_limit` |
| `setpoints` | list[`SetpointState`] | `gen_id`, `vm_pu` (consigna final en la terminal), `delta_pu` respecto a 1,0 |
| `generators_at_q_limit` | list[`QLimitHit`] | `gen_id`, `q_mvar`, `limit` (`min`/`max`) |
| `blocked` | list[`BlockedDevice`] | `stage`, `element_id`, `reason` (`impide_converger`, `oscila`) |
| `still_changing` | list[str] | Solo si `status = sin_cerrar` |

`switched_shunts` lista solo los equipos cuyo estado final difiere del de PARATEC (en servicio).
`tap_changes` lista solo los taps fuera de neutro, y `setpoints` solo las consignas distintas de 1,0.

### Persistencia del estado de control

El estado final (`in_service` de los shunts maniobrables, `tap_pos` de los `ltc` y consignas) se
guarda en el JSON de la ejecución (`runs/<run_id>.json`, campo `control`).
- El N-1 lo aplica sobre `net.json` antes de su flujo base (FR-086, research R8).
- La topología lo usa para mostrar el estado conectado.
- `net.json` sigue siendo la red antes del flujo.

## 6. Resultados por elemento (cambios)

- **`BusResult`**: sin cambios. Las barras de generación `|term` no se listan en la tabla de
  barras: no son barras de PARATEC.
- **`GeneratorResult`**: suma `vm_pu_setpoint` (float | null), `q_min_mvar` y `q_max_mvar`
  (float | null) y `at_q_limit` (bool).
- **`BranchResult` de transformadores**: suma `tap_pos` (float | null). Los elevadores del flujo
  aparecen con `trafo_id = elev:<gen_id>` y `kind = "elevador"`.
- **`Violation`** (tensión): suma `cause` (`OutOfRangeCause` | null). Es la lista de barras
  fuera de rango de FR-083; los rangos ya están en `[limits.voltage]` (CREG 025/1995 y CREG
  153/2019).
- **`ResultSummary`**: suma
  - `n_switched_shunts`, `n_tap_changes`, `n_setpoints_changed` y `n_gen_at_q_limit`;
  - `control_status`.

## 6 bis. Análisis N-1 (cambio)

- **`N1Analysis`** suma `warnings: list[str] = []`. Con el modelo controlado lleva el texto de S37
  (hallazgo F9).

## 7. Configuración (`[voltage]` en `config/defaults.toml`, `VoltageModelCfg` en `config.py`)

| Clave | Valor por defecto | Fuente |
|---|---|---|
| `model` | `"controlado"` | Spec 005, FR-085 |
| `capacitor_in_below_pu` / `capacitor_out_above_pu` | 0,97 / 1,03 | S36 (usuario) |
| `reactor_in_above_pu` / `reactor_in_above_500_pu` / `reactor_out_below_pu` | 1,03 / 1,02 / 0,97 | S36 (usuario) |
| `tap_band_pu` | [0,98, 1,02] | S36 (usuario) |
| `setpoint_start_pu` / `setpoint_min_pu` / `setpoint_max_pu` / `setpoint_step_pu` | 1,02 / 0,95 / 1,05 / 0,01 | S39 (usuario; 1,02 desde el 2026-11-14) |
| `setpoint_search_hops` / `setpoint_gens_per_bus` | 4 / 2 | Research R3 |
| `max_iterations` | 40 | Research R3 |
| `q_min_ratio` | −0,5 | S32 (usuario) |
| `cos_phi_default` | 0,9 | S32 (usuario) |
| `units_online_rule` | `"menor_numero_que_cubre_p"` | S34 (usuario) |
| `generic_step_up_bins_mva` | [50, 150] | S35 (usuario): rangos < 50, 50–150 y > 150 MVA |
| `line_reactor_marker` | `"DE LINEA"` | FR-080; regla de nombre (hallazgo F7) |

Cada clave tiene su `*_source`. La sección entra en el hash de la configuración (ya se hashea el
TOML completo), así que cambia el `case_id`.

## 8. Reglas puras (`domain/voltage_control.py`)

Sin pandapower ni E/S. Reciben tensiones y estados, y devuelven acciones.
- `impute_q_limits(units_online, cos_phis, cfg) -> (q_min, q_max, method)` (S32)
- `units_online(p_mw, unit_pmax) -> int` (S34)
- `generic_step_up(s_mva, curated) -> (vk, vkr, vn_lv)` (S35)
- `shunt_actions(states, voltages, cfg) -> list[Action]`: una por barra, en orden de `shunt_id`
- `tap_actions(trafos, voltages, cfg) -> list[Action]`: los pasos necesarios, recortados al rango
- `setpoint_actions(out_of_range, distances, last_direction, cfg) -> list[Action]`
- `out_of_range_cause(bus, context) -> OutOfRangeCause`
