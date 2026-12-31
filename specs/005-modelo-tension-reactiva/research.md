# Investigación: modelo de tensión y potencia reactiva del flujo

**Feature**: 005-modelo-tension-reactiva | **Fecha**: 2026-11-13

Las mediciones son del snapshot incluido (2026-10-20), con pandapower 3.5.6 sin numba, en el
portátil del usuario. Los scripts del prototipo son desechables y están en el scratchpad de la
sesión. Una referencia privada se usó solo para orientar el diagnóstico: sus datos y resultados
no se citan aquí ni entran al repositorio.

## R1. Diagnóstico del modelo actual

- **Medición** (periodo 20):
  - 20 barras de 57,5 kV o más por debajo de 0,9 pu; la mínima es Mompox 115 kV, con 0,68 pu.
  - Los generadores absorben 1 296 Mvar en conjunto.
  - Los 66 generadores con límites NaN, que quedan con Q libre, absorben 871 Mvar.
  - Los 53 condensadores están en servicio (1 668 Mvar).
  - Las pérdidas reactivas de los 209 transformadores suman 681 Mvar. No hay elevadores.
  - El periodo 21 no converge.
- **Ajustes aislados**, cada uno por separado: consigna uniforme de 1,02 a 1,05 pu, límites de Q
  imputados, elevadores en el flujo y condensadores fuera. Ninguno deja menos del 3 % de barras
  fuera de rango sin crear sobretensiones en otras zonas. Los errores son locales: el corredor
  de 500 kV del Caribe y Norte de Santander quedan altos; Mompox–Magangué, Caño Limón y Chocó,
  bajos.
- **Conclusión**: hace falta el conjunto (FR-076 a FR-082), no un parámetro.

## R2. Controladores de pandapower o control propio

- **Medición**:
  - `DiscreteShuntController`, uno por condensador con banda de 0,97–1,03 pu, no converge en la
    red completa: llega al máximo de iteraciones por controlador.
  - `DiscreteTapControl` rechaza los 48 transformadores con `tap_side = "mv"`.
- **Decisión**: control propio en `services/voltage_control.py`, con las reglas puras en
  `domain/`. Así se controlan el orden regulatorio entre etapas, la reversión de tandas, la
  histéresis y el determinismo, y queda la traza que pide FR-084.
- **Alternativa descartada**: los controladores de pandapower con `run_control=True`. No ordenan
  las etapas, no revierten y no dejan traza por equipo.

## R3. Diseño del bucle

En cada iteración, después de un flujo convergido:

1. **Reactores y condensadores maniobrables**: un equipo por barra, en orden de identificador.
   - Un condensador entra si V < 0,97 pu y sale si V > 1,03 pu.
   - Un reactor entra si V > 1,03 pu (1,02 pu en 500 kV) y sale si V < 0,97 pu.
2. **Taps de los `ltc`**: solo si la etapa anterior no cambió nada. Cada tap se mueve de una vez
   los pasos necesarios para llevar el lado de baja a 0,98–1,02 pu, sin salir de su rango.
   - Con un paso por iteración, el periodo 20 no cerraba en 40 iteraciones (80 taps moviéndose).
   - El sentido depende del lado del cambiador y del signo del paso.
3. **Consignas**: solo si nada discreto cambió y hay barras fuera de rango.
   - A cada barra fuera de rango se le asignan los dos generadores más cercanos en la red, a 4
     saltos como máximo, y se mueve su consigna 0,01 pu en el sentido que corrige.
   - Los generadores de una misma barra se ajustan juntos, porque pandapower exige una sola
     consigna por barra.
   - Si un generador tiene que cambiar de sentido, se congela (histéresis).
4. **Reversión**: si una tanda impide converger, se restaura la red de la iteración anterior y
   esos equipos quedan bloqueados.
5. **Cierre**: termina cuando una iteración no cambia nada. Si llega a 40 iteraciones, el estado
   es «sin cerrar».

- **Medición**: periodo 21, cerrado en 8 iteraciones, con 88 equipos bloqueados por impedir
  converger. Periodo 20, 40 iteraciones; al final cambiaban 1 a 3 consignas por iteración, antes
  de agregar la histéresis por sentido.

## R4. Arranque

- **Medición**: el periodo 21 no converge desde consignas de 1,0 pu con arranque DC. Converge
  desde 1,05 pu, o con arranque plano.
- **Decisión**: probar en orden consigna inicial (S39) con arranque DC, consigna máxima de la banda (1,05)
  con arranque DC, y consigna inicial con arranque plano. Se registra cuál convergió (`start`).
  Arrancar en 1,05 está dentro de la banda de S39, y el control luego baja las consignas donde
  sobra tensión.

## R5. Plantas sin límites de Q publicados (S33)

- **Medición**: las 66 son plantas no despachadas centralmente, entre ellas autogeneradores.

  | Periodo | Q nula, sin regular (S33 propuesto) | Regulando con límites por factor de potencia |
  |---|---|---|
  | 20 | 5,1 % fuera de rango | 4,9 % |
  | 21 | 7,2 % | 3,6 % |

  Con Q nula, zonas como Caño Limón pierden su único soporte de tensión.
- **Decisión** (aprobada por el usuario el 2026-11-13): reemplazar S33. Toda planta sin límites publicados recibe
  límites imputados por S32 y sigue regulando.

## R6. Elevadores

- **Medición** (periodo 20): 42 recursos con elevador curado y 17 con genérico. Los demás son
  plantas no despachadas centralmente, que quedan en su barra de alta como hoy.
- **Elevador genérico** (S35):
  - impedancia: mediana de `vk` de los elevadores curados por rango de potencia (< 50, 50–150 y
    > 150 MVA);
  - tensión de baja: la más frecuente entre ellos.

## R7. Datos de PARATEC para el control

- **`ltcFlag`**: 755 transformadores en `true`. `field_mapping.py` lo mapea a `ltc`, pero no
  llega al modelo: los 209 transformadores del caso tienen `oltc = false`.
- **`isManeuverable`**: está en los reactores (49 de 81 maniobrables); los condensadores no lo
  publican. Decisión: los condensadores de derivación se tratan como maniobrables, porque así se
  operan (RUR art. 7.1.5.5.8.1 los nombra como acción de control).
- **`tap_side = "mv"`**: aparece en 48 transformadores de dos devanados, que son tridevanados
  reducidos a HV–MV (S8). Se corrige a `lv`.
- **Snapshots anteriores**: las columnas nuevas se derivan en memoria desde `raw/` (III.4).

## R8. Persistencia y efecto sobre N-1, topología y cortocircuito

- **Hallazgo**: solo se persiste `net.json`, la red antes del flujo.
  - El N-1 recarga esa red y corre su propio flujo base.
  - La topología y el cortocircuito también la leen.
  - El cortocircuito conserva las barras y transformadores de `net.json` y descarta `net.gen`.
- **Decisión**:
  - **Construcción del caso**: los elevadores, los límites de Q y las marcas `ltc` y `switchable`
    se hacen ahí, así que quedan en `net.json` y en el `case_id`.
  - **Estado final del control**: se guarda en `Run.control`. El N-1 y la topología lo aplican
    sobre `net.json`.
  - **Cortocircuito**: descarta los elementos `elev:` y las barras `|term` antes de construir sus
    fuentes, y sus resultados no cambian (FR-087).

## R9. Rendimiento

- **Medición**: un flujo tarda 0,4 s; el control completo, entre 8 y 10 s por periodo (de 8 a 40
  flujos).
- **Conclusión**: con la construcción del caso (unos 10 s), SC-031 (< 30 s) se cumple. El N-1 no
  repite el control (S37), así que su tiempo no cambia.

## R10. Alcance alcanzable de SC-027

Prototipo sobre los 24 periodos del 2026-10-20, con R3, R4, R5 (variante que regula) y R6.

| Periodo | Hoy (0.7.2) | Fuera de rango | V mín | V máx |
|---|---|---|---|---|
| 1–5 | converge | 2,0–2,5 % | 0,84–0,87 | 1,09–1,10 |
| 6–18 | converge | 0,8–2,3 % | 0,79–0,90 | 1,08–1,09 |
| 19–20 | converge | 4,8–4,9 % | 0,70–0,76 | 1,08 |
| 21 | **no converge** | 3,6 % | 0,65 | 1,08 |
| 22–24 | converge | 2,8–3,0 % | 0,73–0,75 | 1,08 |

- **Resultado**: con el prototipo, **los 24 periodos convergen**.
- **Barras que quedan fuera de rango**: entre el 0,8 % y el 4,9 %. Son siempre las mismas zonas:
  - Caño Limón y Banadía. PARATEC no publica dentro del alcance el SVC ni los condensadores de
    34,5 kV que las sostienen.
  - Chocó (Istmina, Certeguí), por alimentación radial larga.
  - El Carmen y Mompox, en el pico.
  - El corredor de 500 kV del Caribe, cerca de 1,06–1,07 pu frente a 1,05.
- **Conclusión**: el 99 % de SC-027 no es alcanzable solo con datos públicos.
- **Decisión** (aprobada por el usuario el 2026-11-13): SC-027 pide al menos el 95 % de las barras en rango
  en cada periodo, con cada barra fuera de rango listada con su causa. Elevar el porcentaje
  queda para trabajo de datos: curar compensación fuera de alcance y enlaces radiales.

## R11. Modelo «simple»

- **Decisión**: con `model = "simple"` se usa exactamente el código de la 0.7.2: sin elevadores,
  límites NaN, consigna de 1,0 pu en la barra de alta y taps en neutro. Una prueba compara el
  resultado con el de la 0.7.2 para el mismo caso; solo cambia el `case_id`.

## R12. Los taps no tenían efecto en pandapower 3.x

- **Hallazgo** (implementación, T514): en pandapower 3.5.6 la posición del tap no cambia la
  relación del transformador si `tap_changer_type` no está definido. `net_builder` no lo definía,
  así que mover taps no tenía efecto. Los 90 taps que movía el prototipo de R3 y R10 tampoco
  cambiaban el resultado.
- **Decisión**: `net_builder` define `tap_changer_type = "Ratio"` en todo transformador con
  cambiador. El modelo «simple» no cambia: allí los taps quedan en neutro y la relación es 1.

## R13. El periodo 21 queda al borde del colapso de tensión

- **Medición** (2026-11-14, modelo controlado con taps efectivos):
  - **Periodo 20:** el control cierra en 30 iteraciones; 27 de 591 barras fuera de rango (4,6 %);
    construir y correr tarda 26 s. Con la consigna inicial de 1,0 pu y los taps sin efecto
    bloqueados (medido el 2026-12-31) quedan 17 de 591 (2,9 %), con el control cerrado.
  - **Periodo 21:** no converge con ninguno de los tres arranques de R4.
    - Sin los elevadores curados converge, con tensión mínima de 0,80 pu.
    - Con cualquiera de 29 de los 44 elevadores curados (incluso el de una planta de 2 MW), ya no
      converge.
    - Subiendo la carga por pasos con el control activo se llega al 98 %, con tensiones de
      0,32 pu que no son físicas.
- **Lectura**: a carga completa, la red del modelo está más allá del punto de colapso. Cualquier
  consumo reactivo adicional la saca de la región con solución. No es un elevador ni el control:
  apunta a datos del área Mompox–Magangué (demanda, compensación o topología).
- **Decisión** (usuario, 2026-11-14): la 005 cierra con el periodo 21 como limitación conocida
  (SC-026, 23 de 24 periodos). El periodo 21 se investiga después, como corrección aparte.
