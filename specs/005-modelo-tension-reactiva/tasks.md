# Tareas: modelo de tensión y potencia reactiva del flujo

**Entrada**: [spec.md](./spec.md), [plan.md](./plan.md), [research.md](./research.md),
[data-model.md](./data-model.md), [contracts/](./contracts/), [quickstart.md](./quickstart.md)
**Constitución**: sin enmienda (plan, «Revisión de cumplimiento»). Las pruebas son condición de
cierre (VI.6, SC-033).

## Formato: `[ID] [P?] [Historia] Descripción con ruta`

- **[P]**: se puede hacer en paralelo (otro archivo, sin dependencias pendientes).
- **[US12]**: HU-12, flujo con tensiones creíbles en cualquier periodo (P1).
- **[US13]**: HU-13, saber qué hizo el modelo para sostener la tensión (P1).
- **[US14]**: HU-14, comparar con el modelo anterior (P3).

---

## Fase 1: Referencia y configuración

- [X] T500 Capturar, **antes de tocar código**, la referencia de la 0.7.2 en
  `backend/tests/fixtures/flujo_0_7_2_p20.json`, con el código de `main` y el snapshot incluido,
  periodo 20. Debe tener:
  - `vm_pu` por barra, y `p_mw` y `q_mvar` por generador;
  - las pérdidas, el estado y el `case_id`;
  - un script `backend/tests/fixtures/README.md` que diga cómo se generó.

  Es la base de la prueba del modelo «simple» (FR-085, SC-032).
- [X] T501 [P] Sección `[voltage]` en `config/defaults.toml`, con los valores de data-model §7.
  Cada valor lleva su `*_source`: S32, S34–S37 aprobados por el usuario el 2026-11-13; S39 del
  usuario; research R3 para `setpoint_search_hops = 4`, `setpoint_gens_per_bus = 2` y
  `max_iterations = 40`.

  `VoltageModelCfg(_Model)` en `backend/src/sinsim/config.py`, colgada de `Config.voltage`, valida:
  - `model: Literal["controlado", "simple"]`;
  - las bandas en (0, 2) con mínimo < máximo;
  - `setpoint_min_pu ≤ setpoint_start_pu ≤ setpoint_max_pu`;
  - `setpoint_step_pu > 0` y `max_iterations ≥ 1`;
  - `q_min_ratio ≤ 0`;
  - `cos_phi_default` en (0, 1].

---

## Fase 2: Fundamentos (bloquean HU-12, HU-13 y HU-14)

### Datos de PARATEC (research R7)

- [X] T502 [P] En `backend/src/sinsim/adapters/sources_to_pandapower/trafos.py`:
  - columna `ltc` (bool) en las tablas normalizadas `trafos2w` y `trafos3w`, desde `ltcFlag`
    (ya mapeado en `field_mapping.py`), con «`null` → `false`»;
  - en un transformador de dos devanados con `tap_side = "mv"` (tridevanado reducido a HV–MV,
    S8), corregir a `"lv"` y marcar `tap_side_corrected = true`.

  Pruebas en `backend/tests/unit/test_trafos.py`: `ltcFlag` true, false y null, y la corrección
  de `mv`.
- [X] T503 [P] En `backend/src/sinsim/adapters/sources_to_pandapower/shunts.py` y
  `field_mapping.py`:
  - mapear `isManeuverable → maneuverable`;
  - columna `maneuverable` (bool): reactores «1 → true, 0 o null → false»; condensadores de
    derivación siempre `true` (research R7);
  - columna `kind` (`reactor` | `condensador`).

  Pruebas en `backend/tests/unit/test_shunts.py`.
- [X] T504 En `backend/src/sinsim/adapters/storage/snapshots.py`, agregar
  `_with_voltage_control_attrs_from_raw`. Completa en memoria `ltc` y `maneuverable` desde `raw/`
  cuando la tabla no las trae, con el patrón de `_with_machine_params_from_raw`, y no escribe nada
  (III.3, III.4). Subir `SCRAPER_VERSION` en `backend/src/sinsim/scraper/writer.py`. Prueba con el
  snapshot de fixtures sin las columnas. Depende de T502 y T503.

### Dominio

- [X] T505 [P] En `backend/src/sinsim/domain/entities.py`, agregar:
  - los tipos de data-model §1;
  - `StepUpUse`, `QLimitImputation`, `ShuntState`, `TapState`, `SetpointState`, `QLimitHit`,
    `BlockedDevice` y `ControlReport` (§5);
  - en `QualityReport`, `voltage_model`, `step_ups`, `q_limits_imputed` y `tap_side_corrected`;
  - en `Run`, `control: ControlReport | None = None`;
  - en `GeneratorResult`, `vm_pu_setpoint`, `q_min_mvar`, `q_max_mvar` y `at_q_limit`;
  - en `BranchResult`, `tap_pos`; en `Violation`, `cause`;
  - en `ResultSummary`, los cuatro contadores y `control_status` (§6).

  Toda lista nueva va con `[]` y todo opcional con `None`, para leer casos de la 0.7.x. Prueba de
  carga de un `case.json` y un `runs/*.json` de la 0.7.2 en
  `backend/tests/unit/test_entities_compat.py`.
- [X] T506 Reglas puras en `backend/src/sinsim/domain/voltage_control.py` (data-model §8, sin
  pandapower ni E/S):
  - `impute_q_limits`: recibe los `q_max` por unidad en Mvar, calculados en el adaptador
    (T509, III.1; F10), los suma y da `q_min = q_min_ratio · q_max`. El método es
    `factor_potencia_por_defecto` si alguna unidad usó `cos_phi_default`.
  - `units_online`: el menor número de unidades, ordenadas por `p_max` descendente, cuya suma
    cubre P (S34).
  - `generic_step_up`: bins `< 50`, `50–150` y `> 150` MVA; `vk` es la mediana del bin (o de
    todos si el bin está vacío) y `vn_lv`, la moda (S35).
  - `shunt_actions`: una acción por barra, en orden de `shunt_id`, con las bandas de S36.
    - Ignora barras sin tensión, en NaN (islas, F6).
    - No actúa en una barra con SVC o STATCOM que no esté en su límite de Q (F5).
    - Un shunt que volvería al estado que ya tuvo se congela, con
      `BlockedDevice(reason = oscila)` (F2).
  - `tap_actions` (ignora barras en NaN): cada tap mueve los pasos necesarios para que el lado de baja quede en
    `tap_band_pu`, recortados a `[tap_min, tap_max]`. El sentido sale de `tap_side` y del signo de
    `tap_step_percent` (research R3).
  - `setpoint_actions`: para cada barra fuera de rango, los `setpoint_gens_per_bus` generadores
    más cercanos a `setpoint_search_hops` saltos o menos; paso de `setpoint_step_pu` dentro de
    `[setpoint_min_pu, setpoint_max_pu]`; un ajuste por barra de generación; se congela el
    generador que cambie de sentido.
  - `out_of_range_cause` (F8), con las reglas en este orden:
    1. `control_sin_cerrar` si el estado es `sin_cerrar`;
    2. `equipo_bloqueado` si hay un equipo bloqueado a `setpoint_search_hops` saltos o menos;
    3. `generacion_en_limite` si un generador a esa distancia o menos está en su límite de Q;
    4. `extremo_radial` si la barra cuelga de la red mallada por un único camino (puente del
       grafo);
    5. si nada aplica, `sin_causa_identificada`.

    El grafo y las distancias se los pasa `services/` como datos.
- [X] T507 [P] Pruebas unitarias en `backend/tests/unit/test_voltage_control.py`, una o más por
  regla de T506: límites con cos φ publicado y por defecto; shunt que oscila se congela; barra con
  SVC no en límite no maniobra; barra en NaN se ignora; cada causa de `out_of_range_cause`; unidades en línea con 1, 2 y todas;
  elevador genérico por bin y bin vacío; condensador dentro, fuera y en banda; reactor en 500 kV
  con 1,02; un solo equipo por barra; tap con `hv`/`lv` y paso ±; tap en el límite; consigna con
  congelamiento por cambio de sentido; orden determinista.

### Elevadores y construcción del caso

- [X] T508 Mover `_step_up_row` y `_lv_side` de `backend/src/sinsim/services/sc.py` a
  `backend/src/sinsim/services/step_ups.py`, como funciones públicas `step_up_row` y `lv_side`.
  `sc.py` las importa. Las pruebas de cortocircuito existentes siguen pasando sin cambios.
- [X] T509 [P] En `backend/src/sinsim/adapters/sources_to_pandapower/generators.py`, la conversión
  que exige III.1 para S32: `q_max_mvar(p_max_mw, cos_phi) = p_max_mw · tan(arccos(cos_phi))`,
  con la fórmula en el docstring y una prueba con valor conocido (P = 90 MW, cos φ = 0,9 →
  43,59 Mvar).
- [X] T510 En `backend/src/sinsim/services/build_case.py` (`_locate_generation` y
  `make_inputs`), con `cfg.voltage.model == "controlado"`:
  - unidades en línea por recurso (S34);
  - límites de Q finitos para todo generador: publicados, o imputados por S32 para cualquier
    planta sin límites, despachada o no (S33), con `q_min_method` y `q_max_method`;
  - el elevador de cada recurso: curado desde `elevadores.csv` con `services/step_ups` en
    **todo** recurso con elevador curado (F1, decisión del usuario); genérico (S35) solo en los
    despachados centralmente sin elevador curado; mixto si un recurso tiene unidades con y sin
    elevador curado. Se arma la tabla `step_ups` y las columnas de `gens` de data-model §3;
  - `trafos.ltc`, `trafos.tap_side_corrected`, `shunts.kind` y `shunts.switchable`;
  - en `QualityReport`, los campos nuevos;
  - en `assumptions`, las entradas S32 a S39 con su texto y fuente.

  Con `"simple"`, el comportamiento de la 0.7.2 queda intacto. Depende de T504, T505, T506, T508
  y T509.
- [X] T511 En `backend/src/sinsim/adapters/sources_to_pandapower/net_builder.py`:
  - `ModelTables.step_ups`;
  - por cada fila, crear la barra `<gen_id>|term` (`vn_kv = vn_lv_kv`) y el transformador
    `elev:<gen_id>` (`sn_mva`, `vk_percent`, `vkr_percent`, `pfe_kw = 0`, `i0_percent = 0`, tap
    neutro), y poner el generador en la barra de terminal con `vm_pu = setpoint_start_pu`;
  - guardar `ltc` en `net.trafo` y `kind`/`switchable` en `net.shunt` como columnas propias.
    `switchable` es falso para un reactor de línea, es decir, uno cuyo nombre de PARATEC contiene
    «DE LINEA» (F7, regla del agente).

  Pruebas en `backend/tests/unit/test_net_builder.py` con `tiny_model()` más un elevador.
  Depende de T510.
- [ ] T512 En `backend/src/sinsim/services/sc.py`, `build_sc_net` descarta los transformadores
  `elev:` y las barras `|term` de `net.json` antes de crear sus fuentes (FR-087, research R8).
  Prueba en `backend/tests/integration/test_sc.py`: con el snapshot incluido, periodo 19, la Ikss
  de todas las barras es igual a la de la 0.7.2 (SC-032), con tolerancia de 1e-9 kA. Depende de
  T511.

### Control

- [X] T513 En `backend/src/sinsim/services/voltage_control.py`:
  - `run_controlled(net, cfg) -> ControlReport`:
    - **arranque** (research R4): consigna 1,0 con arranque DC, luego `setpoint_max_pu` con DC,
      luego 1,0 plano; registra el que convergió en `start`;
    - **bucle** (research R3): orden reactor → condensador → tap → consigna, una etapa solo si la
      anterior no cambió nada, con los parámetros del solver de `cfg.solver`;
    - **reversión**: guarda una copia de `shunt`, `trafo`, `gen` y las tablas `res_*` del último
      flujo convergido; si la tanda siguiente no converge, la restaura y bloquea esos equipos con
      `reason = impide_converger`;
    - **cierre**: `cerrado` cuando nada cambia; `sin_cerrar` con `still_changing` al llegar a
      `max_iterations`;
    - **reporte**: `ControlReport` completo (data-model §5).

    Si no converge con ningún arranque, lanza la misma excepción que hoy maneja
    `run_flow.diagnose` (III.8).
  - `apply_control_state(net, control)`: aplica `in_service` de los shunts maniobrables,
    `tap_pos` de los `ltc` y consignas sin correr el flujo.

  Depende de T506 y T511.
- [X] T514 [P] Redes de prueba en `backend/tests/integration/test_voltage_toy_networks.py`
  (SC-030):
  - barra débil con condensador: entra bajo 0,97 y sale sobre 1,03;
  - transformador `ltc` que lleva la baja a 0,98–1,02 y se detiene en `tap_max`;
  - generador detrás de un elevador: la Q del elevador (`res_trafo.ql_mvar`) coincide con
    `I²·X` a mano, con tolerancia del 1 %;
  - tanda que impide converger: se revierte y queda en `blocked`;
  - consigna que cambiaría de sentido: se congela;
  - dos corridas dan el mismo `ControlReport`.

  Depende de T513.

**Punto de control**: el caso controlado se construye, la red tiene elevadores y el control corre
sobre redes de prueba.

---

## Fase 3: HU-12 — flujo con tensiones creíbles (P1) 🎯 MVP

**Objetivo**: los 24 periodos convergen con barras en rango y límites de Q respetados.
**Prueba independiente**: quickstart §1–§4 y §8.

- [X] T515 [US12] En `backend/src/sinsim/services/run_flow.py`:
  - en AC con el modelo «controlado», llamar a `run_controlled` y guardar `Run.control`;
  - llenar los campos nuevos de `GeneratorResult` (consigna final, límites y `at_q_limit` con
    tolerancia de 1e-3 Mvar) y de `BranchResult` (`tap_pos`; los elevadores con
    `trafo_id = elev:<gen_id>` y `kind = "elevador"`);
  - excluir las barras `|term` de `BusResult`;
  - poner `Violation.cause` con `out_of_range_cause`, y en `ResultSummary` los contadores y
    `control_status`.

  En DC, `control = None`. En el modelo «simple», `control.status = no_aplica`. Depende de T513.
- [X] T516 [US12] En `backend/src/sinsim/services/n1.py`, `Worker.__init__` aplica
  `apply_control_state(net, run.control)` antes de su flujo base (FR-086, S37). Llevar `run` hasta
  donde haga falta desde `api/routers/n1.py` y `cli.py`. La declaración (F9) es una advertencia con
  el texto de S37 en las advertencias del análisis N-1, visible en sus metadatos y en la
  interfaz. Actualizar
  `backend/tests/integration/test_n1.py::test_worker_base_flow_matches_saved_run` para que el flujo
  base del worker reproduzca la ejecución controlada. Depende de T515.
- [X] T517 [P] [US12] En `backend/src/sinsim/api/routers/runs.py`, la topología usa
  los resultados de la ejecución. Las barras `|term` y los elevadores no se dibujan, y la P y la Q
  de cada generador se suman en su barra de alta (F13). La topología no dibuja shunts, así que no
  necesita `apply_control_state` (ajuste del 2026-11-14). Depende de T515.
- [ ] T518 [US12] En `backend/tests/integration/test_all_periods.py`, el periodo 21 sigue como
  falla esperada; se actualiza el motivo de `_PICO_SIN_SOPORTE` con lo encontrado en research
  R13 (SC-026, decisión del usuario del 2026-11-14). Crear
  `backend/tests/integration/test_voltage_model.py`, que recorre los 23 periodos que convergen del
  snapshot incluido y verifica:
  - **SC-027**: `≥ 95 %` de las barras de 57,5 kV o más dentro de `[limits.voltage]` y toda
    violación de tensión con `cause`;
  - **SC-028**: ningún generador fuera de `[q_min, q_max]`, con tolerancia de 1e-3 Mvar, y todos
    con límites finitos y método;
  - **SC-029**: dos corridas del periodo 20 con `result` y `control` iguales;
  - **SC-031**: menos de 30 s por periodo.

  Depende de T515.

**Punto de control**: HU-12 completa. `sinsim run --fecha 2026-10-20 --periodo 21` converge.

---

## Fase 4: HU-13 — ver qué hizo el modelo (P1)

**Objetivo**: el estado de control y las imputaciones son visibles en el CLI, la exportación, la
API y la interfaz.
**Prueba independiente**: quickstart §2 y §7.

- [X] T519 [P] [US13] En `backend/src/sinsim/cli.py`, para `sinsim run`, el bloque «Control de
  tensión» y los conteos de calidad nuevos, tal como en
  [contracts/cli-export-voltage.md](./contracts/cli-export-voltage.md). En
  `backend/tests/contract/test_cli.py`, el texto con `cerrado`, con `sin cerrar` (máximo 10
  nombres) y con el modelo simple, y `--json` con `run.control`.
- [X] T520 [P] [US13] En `backend/src/sinsim/adapters/storage/export.py`:
  - `control.csv`, con las columnas `etapa`, `elemento`, `estado_final`, `valor_inicial`,
    `valor_final`, `barra`, `vm_pu_disparo`, `bloqueado` y `motivo`; con solo el encabezado en el
    modelo simple;
  - columnas nuevas en `generadores.csv`, `transformadores.csv` (`tap_pos`, filas `elevador`) y
    `violaciones.csv` (`causa`);
  - `metadatos.json` con `voltage_model`, `control_status`, `control_iterations`,
    `control_start` y los conteos de `quality_summary`.

  Prueba en `backend/tests/contract/test_export.py`.
- [X] T521 [P] [US13] API: los modelos de respuesta ya serializan los campos nuevos (sin
  endpoints nuevos). Incorporar el delta de
  [contracts/openapi-voltage.yaml](./contracts/openapi-voltage.yaml) en
  `specs/001-flujo-potencia-despacho/contracts/openapi.yaml`. Pruebas de contrato en
  `backend/tests/contract/test_api.py`: `GET` de caso con `quality.step_ups`, `GET` de ejecución
  con `control`, y una ejecución de la 0.7.2 sin `control`, que sigue respondiendo 200.
- [X] T522 [P] [US13] En `frontend/src/api/types.ts`, los tipos de data-model §4–§6, opcionales
  para casos antiguos. En `frontend/src/features/case-quality/CaseQuality.tsx`, la sección «Control
  de tensión» con elevadores (curado, genérico o mixto, con `trafo_ids` y unidades en línea),
  límites de Q imputados (método y cos φ) y lado del tap corregido. Vitest en
  `CaseQuality.test.tsx`.
- [X] T523 [US13] En `frontend/src/features/results-tables/`:
  - contadores del control y `control_status` en el resumen de `ResultsTables.tsx`;
  - `ControlTable.tsx` nuevo, con los equipos maniobrados, los taps fuera de neutro (marca «en
    el límite»), las consignas distintas de 1,0, los generadores en límite de Q, los bloqueados
    con su motivo y `still_changing`;
  - en `GenTable.tsx`, las columnas de consigna, límites y «en límite»;
  - la causa en la lista de violaciones.

  Vitest en `ControlTable.test.tsx`. Depende de T522.

**Punto de control**: HU-13 completa. Quickstart §7 se ve en la interfaz.

---

## Fase 5: HU-14 — comparar con el modelo anterior (P3)

**Objetivo**: `model = "simple"` reproduce la 0.7.2.
**Prueba independiente**: quickstart §6.

- [ ] T524 [US14] En `backend/tests/integration/test_voltage_model.py::test_simple_matches_0_7_2`,
  con `[voltage] model = "simple"` cargado en una configuración temporal: el periodo 20 reproduce
  `flujo_0_7_2_p20.json` (T500) con tolerancia de 1e-9 pu y 1e-6 MW/Mvar. Solo cambia el
  `case_id`, y `control.status = no_aplica`. Ajustar el código si difiere. Depende de T500 y
  T515.

---

## Fase 6: Cierre

- [X] T525 [P] En `docs/supuestos.md` (S32–S39, F11):
  - S5 y S6 limitados al modelo «simple»;
  - S32 a S39 nuevos, con su origen: aprobados por el usuario el 2026-11-13, S38 propuesto y S39
    del usuario;
  - S3 con la nota de S38.
- [X] T526 [P] README, sección «Modelo de tensión»:
  - qué hace el control y en qué orden (RUR art. 7.1.5.5.8.1);
  - cómo volver al modelo simple;
  - qué zonas quedan fuera de rango por datos que PARATEC no publica.
- [X] T527 [P] Cerrar la versión:
  - CHANGELOG `[Sin publicar]`, en «Cambiado» y «Añadido»: cambia el `case_id` y los resultados de
    todos los casos, el periodo 21 converge y se agrega `control.csv`;
  - versión 0.8.0 en `backend/pyproject.toml`, `backend/uv.lock` y `frontend/package.json`.
- [ ] T528 Correr el quickstart completo, la suite del backend, `ruff`, `mypy`, y Vitest, lint y
  typecheck del frontend; cobertura de `domain/` y `adapters/` ≥ 85 % (IV).
- [X] T529 Validación interna, **fuera del repositorio** (scratchpad): comparar las tensiones del
  modelo controlado con la referencia privada en los periodos 20 y 21, y anotar el resultado en
  la memoria del proyecto. Nada de esto se commitea.

---

## Dependencias

- Fase 1: T500 primero, antes de cualquier cambio de código. T501 en paralelo.
- Fase 2:
  - T502 y T503 en paralelo, y luego T504;
  - T505 en paralelo con T502 y T503; T506 depende de T505; T507 de T506;
  - T508 y T509 en paralelo;
  - T510 depende de T504, T505, T506, T508 y T509; T511 de T510; T512 de T511;
  - T513 depende de T506 y T511; T514 de T513.
- Fase 3 (HU-12) depende de la fase 2: T515, luego T516, T517 y T518 (T517 en paralelo).
- Fase 4 (HU-13) depende de T515. T519, T520, T521 y T522 en paralelo; T523 después de T522.
  HU-13 no depende de T516 ni de T518.
- Fase 5 (HU-14) depende de T500 y T515.
- Fase 6 al final: T525, T526 y T527 en paralelo; T528 cierra; T529 después de T528.

## Ejemplos en paralelo

- Al empezar: T501, T502, T503 y T505 a la vez, después de T500.
- En la fase 2: T507 (pruebas) mientras se hacen T508 y T509.
- Tras T515: T517, T519, T520, T521 y T522 a la vez (archivos distintos).
- En la fase 6: T525, T526 y T527 a la vez.

## Estrategia

1. **MVP = fases 1, 2 y 3 (HU-12)**: con eso 23 de 24 periodos convergen con tensiones creíbles,
   SC-026 a SC-029 se verifican
   y el N-1 parte del estado controlado. Ya sirve de punto de operación para la estabilidad.
2. **HU-13** hace visible lo que el MVP ya calcula.
3. **HU-14** fija la compatibilidad con la 0.7.2.
4. Cierre: documentación, 0.8.0, PR y release, previa autorización del usuario.
