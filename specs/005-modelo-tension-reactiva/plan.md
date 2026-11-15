# Plan: modelo de tensión y potencia reactiva del flujo

**Feature**: 005-modelo-tension-reactiva | **Spec**: [spec.md](./spec.md) | **Fecha**: 2026-11-13
**Rama**: `005-modelo-tension-reactiva` | **Release**: 0.8.0
**Constitución**: 2.0.0 (PR #14) o 1.5.0. No requiere enmienda: no hay comandos públicos nuevos, y
lo que se persiste vive en `runs/`, que III.4 ya nombra. Ver «Revisión de cumplimiento».

## Resumen

El caso del modelo «controlado» se construye con:
- los elevadores de las unidades en línea, curados o genéricos;
- límites de Q para todo generador, publicados o imputados;
- la marca de los transformadores con cambiador bajo carga (`ltcFlag`) y de los reactores
  maniobrables (`isManeuverable`) de PARATEC.

El flujo AC corre dentro de un control externo determinista, que sigue el orden de acciones de la
RUR (art. 7.1.5.5.8.1):
1. maniobra reactores y condensadores por banda de tensión;
2. mueve taps;
3. como último recurso, ajusta la consigna de terminal de los generadores dentro de 0,95–1,05 pu.

Si una tanda de acciones impide converger, se revierte y sus equipos quedan bloqueados. El estado
final se guarda con la ejecución, se muestra en la interfaz y se exporta. El N-1 parte de ese
estado.

El prototipo de research R3 hizo converger el periodo 21 del 2026-10-20, que hoy colapsa, en
unos 10 s.

## Contexto técnico

- **Lenguajes y stack**: Python 3.12, pandapower 3.5.6, FastAPI y React + TypeScript, como hoy.
  **Sin dependencias nuevas.** No se usan los controladores de pandapower (research R2).
- **Datos** (research R7):
  - `trafos2w` y `trafos3w` ganan `ltc`, y `shunts` gana `maneuverable` (data-model §2). El
    scraper los escribe en los snapshots nuevos; en los anteriores se derivan en memoria desde
    `raw/`.
  - `field_mapping.py` ya mapea `ltcFlag → ltc` y suma `isManeuverable → maneuverable`.
- **Dominio puro** (`domain/voltage_control.py`, data-model §8):
  - imputación de límites de Q (S32) y unidades en línea (S34);
  - elevador genérico (S35);
  - reglas de acción por etapa (S36, S39);
  - histéresis y causa de barra fuera de rango.
- **Construcción del caso** (`services/build_case.py`):
  - con `model = "controlado"`, `_locate_generation` calcula las unidades en línea, los límites
    de Q (sin NaN) y el elevador de cada recurso despachado centralmente;
  - las tablas `step_ups` y las columnas nuevas van en `ModelTables`;
  - `net_builder.py` crea la barra `<gen_id>|term`, el transformador `elev:<gen_id>` y el
    generador en la terminal.

  Los elevadores reutilizan `services/sc._step_up_row` y `_lv_side`, que se mueven a un módulo
  compartido (`services/step_ups.py`) para no duplicar el casado.
- **Control** (`services/voltage_control.py`):
  - `run_controlled(net, cfg) -> ControlReport` envuelve `runpp`, con la secuencia de arranque de
    research R4 y el bucle de research R3;
  - `run_flow.py` lo llama en AC cuando el modelo es «controlado». El DC y el modelo «simple»
    siguen igual.
- **Persistencia** (research R8):
  - `Run.control` va en `runs/<run_id>.json`;
  - `services/n1.py` aplica `run.control` sobre `net.json` antes de su flujo base;
  - `api/routers/runs.py` (topología) lo usa para mostrar los equipos conectados.
- **Cortocircuito** (FR-087):
  - `build_sc_net` quita del `net.json` las barras `|term` y los transformadores `elev:` antes de
    crear sus propias fuentes;
  - la prueba SC-032 fija que los resultados del snapshot incluido no cambian.
- **Resultados**: `GeneratorResult`, `BranchResult`, `Violation` y `ResultSummary` ganan campos
  (data-model §6). Las violaciones de tensión siguen usando `[limits.voltage]`.
- **Configuración**: sección `[voltage]` y `VoltageModelCfg` (data-model §7), con `*_source` en cada
  valor.
- **API**: sin endpoints nuevos; cambian los esquemas
  ([contracts/openapi-voltage.yaml](./contracts/openapi-voltage.yaml)) y se actualiza
  `specs/001-flujo-potencia-despacho/contracts/openapi.yaml`.
- **CLI y exportación**: bloque «Control de tensión», `control.csv` y columnas nuevas
  ([contracts/cli-export-voltage.md](./contracts/cli-export-voltage.md)).
- **Interfaz**:
  - `features/case-quality/CaseQuality.tsx`: sección «Control de tensión», con elevadores,
    límites imputados y lado del tap corregido;
  - `features/results-tables/`: contadores del control en el resumen, una pestaña o sección
    «Control» con los equipos maniobrados, los taps, las consignas, los generadores en límite y
    los bloqueados, y las columnas nuevas de generadores;
  - tipos en `api/types.ts`.
- **Pruebas**:
  - unitarias de `domain/voltage_control.py`: cada regla, la histéresis y el orden;
  - redes de prueba (SC-030): condensador por banda, tap en sentido y límite, reactiva del
    elevador a mano, reversión;
  - integración sobre el snapshot incluido: 24 periodos sin `xfail` (SC-026), rango (SC-027),
    límites de Q (SC-028), determinismo (SC-029), modelo simple igual a la 0.7.2, cortocircuito
    sin cambios y N-1 con estado de control (SC-032);
  - contrato de API, CLI y exportación;
  - Vitest de las secciones nuevas.

  Ninguna prueba usa datos de PowerFactory.

## Revisión de cumplimiento de la constitución

- **I. Naturaleza**: el flujo AC ya está en alcance. Esta feature mejora su modelo y no agrega
  estabilidad ni optimización.
- **II. Stack**: sin dependencias nuevas.
- **III. Reglas de dominio**:
  - III.1 unidades: la conversión de pu de máquina a MVA y Mvar de los límites ocurre en
    `adapters/sources_to_pandapower/generators.py`, con fórmula y prueba;
  - III.3 y III.4: las columnas `ltc` y `maneuverable` se derivan en memoria desde `raw/` en los
    snapshots anteriores, y ninguno se modifica. El estado de control vive en `runs/`;
  - III.5 sin parámetros inventados: los límites de Q, los elevadores genéricos y las unidades en
    línea se imputan de forma explícita, con método y lista visible (FR-084). Las bandas del
    control son configurables con fuente (III.9) y fueron aprobadas por el usuario el 2026-11-13;
  - III.6 punto de operación: no cambia; la P sigue saliendo del despacho;
  - III.7 trazabilidad: `voltage_model` y el estado de control quedan en la ejecución y en
    `metadatos.json`;
  - III.8 convergencia: un flujo que no converge con ninguna secuencia de arranque sigue saliendo
    como `no_convergio` con diagnóstico. Un control «sin cerrar» se informa como tal;
  - III.9: rangos de tensión de `[limits.voltage]` (CREG 025/1995, CREG 153/2019); bandas y pasos
    del control con su `*_source`.
- **IV. Estructura**: las reglas puras van en `domain/`; `pandapowerNet` solo en `services/` y
  `adapters/`. Sin comandos públicos nuevos.
- **V. Errores**: sin códigos nuevos. La no convergencia tras todos los arranques usa el
  diagnóstico existente.
- **VI. Agente**:
  - cada campo, columna, archivo y clave de configuración está en este plan y en el data-model
    (VI.2);
  - los valores sin norma (S32, S34–S37) los aprobó el usuario el 2026-11-13 (VI.4);
  - no se toca `data/paratec/` (VI.5).

## Decisiones del usuario (2026-11-13)

1. El modelo de reactiva va antes que la estabilidad dinámica.
2. Consigna de tensión (FR-079, opción C): 1,02 pu en la terminal, ajustable como último recurso
   dentro de 0,95–1,05 pu (S39).
3. Los datos de PowerFactory solo sirven de validación interna y nunca entran al repositorio.
4. SC-027 exige al menos el 95 % de las barras en rango por periodo, con causa para cada barra
   fuera de rango (research R10).
5. S33 revisado: las plantas sin límites publicados siguen regulando con límites imputados
   (research R5).
6. Aprobados los valores de S32, S34, S35, S36 y S37.

## Decisiones de diseño (del agente)

- **Control propio, no los controladores de pandapower** (research R2).
- **Reversión y bloqueo** de la tanda que impide converger, en vez de declarar no convergencia
  (research R3).
- **Secuencia de arranque** 1,0 → 1,05 → plano (research R4). Arrancar en 1,05 está dentro de la
  banda aprobada en S39.
- **Estado de control en la ejecución**, no en `net.json`: el caso no depende del periodo de
  control y el N-1 lo vuelve a aplicar (research R8).
- **Elevadores marcados** (`elev:`, `|term`) para que el cortocircuito los descarte.

## Estructura

```text
backend/src/sinsim/
├── domain/voltage_control.py               # reglas puras S32–S36, S39, histéresis, causas (nuevo)
├── domain/entities.py                      # + ControlReport y estados; campos nuevos (data-model §4–6)
├── adapters/sources_to_pandapower/field_mapping.py  # + isManeuverable
├── adapters/sources_to_pandapower/shunts.py         # + maneuverable, kind
├── adapters/sources_to_pandapower/trafos.py         # + ltc; corrección de tap_side mv
├── adapters/sources_to_pandapower/generators.py     # + límites de Q en Mvar (III.1)
├── adapters/sources_to_pandapower/net_builder.py    # + step_ups, barras |term, gens en terminal
├── adapters/storage/snapshots.py           # + derivación de ltc/maneuverable desde raw/
├── adapters/storage/export.py              # + control.csv y columnas nuevas
├── services/step_ups.py                    # casado unidad→elevador compartido con sc.py (nuevo)
├── services/voltage_control.py             # run_controlled: arranque, bucle, reversión (nuevo)
├── services/build_case.py                  # unidades en línea, límites de Q, elevadores
├── services/run_flow.py                    # llama al control en AC «controlado»
├── services/n1.py                          # aplica run.control antes del flujo base
├── services/sc.py                          # descarta elev:/|term del net.json
├── api/routers/runs.py                     # topología con estado de control
├── config.py                               # + VoltageModelCfg
└── cli.py                                  # + bloque «Control de tensión»
config/defaults.toml                        # + [voltage]
backend/tests/
├── unit/test_voltage_control.py
├── integration/test_voltage_toy_networks.py, test_voltage_model.py, test_all_periods.py (sin xfail)
└── contract/test_api.py, test_cli.py, test_export.py (campos nuevos)
frontend/src/
├── features/case-quality/CaseQuality.tsx   # + sección «Control de tensión»
├── features/results-tables/{ResultsTables.tsx, GenTable.tsx, ControlTable.tsx}
└── api/types.ts
```

Documentación:
- README: sección «Modelo de tensión».
- `docs/supuestos.md`: S5 y S6 solo para el modelo simple; S32 a S39 nuevos.
- CHANGELOG 0.8.0, que advierte que cambian el `case_id` y los resultados.
- `openapi.yaml` de la spec 001.
- Versión 0.8.0 en backend y frontend.

## Riesgos

- **Zonas sin datos públicos**: Caño Limón tiene un SVC y condensadores en 34,5 kV que PARATEC no
  publica dentro del alcance; Chocó tiene alimentación radial larga. Esas barras quedan fuera de
  rango y se listan con causa. Curar equivalencias o compensación es trabajo aparte.
- **Control sin cerrar**: en el periodo 20 el prototipo llegó al máximo de iteraciones con 1 a 3
  cambios por iteración, que oscilaban en las consignas. La histéresis y el bloqueo por cambio de
  sentido lo acotan; si persiste, el caso se informa «sin cerrar» con los equipos.
- **Rendimiento**: entre 20 y 40 flujos de 0,4 s, unos 10 s por periodo, más la construcción. Se
  cumple SC-031 con margen, aunque el N-1 no se encarece porque no repite el control.
- **Diferencias frente a la operación real**: sin las consignas reales del CND (S39), el perfil
  depende de las bandas. Se valida internamente y no se publica.

## Seguimiento de complejidad

No hay violaciones de la constitución que justificar.
