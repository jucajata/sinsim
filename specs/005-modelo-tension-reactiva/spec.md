# Spec: modelo de tensión y potencia reactiva del flujo

**Feature**: 005-modelo-tension-reactiva | **Fecha**: 2026-11-13 | **Estado**: borrador para revisión
**Release objetivo**: 0.8.0
**Origen**: conversación con el usuario del 2026-11-13. Esta spec es el prerrequisito del análisis
de estabilidad dinámica: toda simulación dinámica parte de un flujo convergido, y con el modelo de
tensión actual el punto de partida no es creíble.

**Entrada**: «Modelo de tensión y reactiva del flujo de sinsim (spec 005). Problema: el flujo base
sobre el despacho programado tiene tensiones irreales y el periodo 21 no converge. Alcance
propuesto: límites de Q imputados de forma visible para generadores sin datos; elevadores en el
flujo (curados y genéricos donde falten); conmutación de condensadores y reactores por tensión con
un control determinista propio; control de taps de los transformadores con cambiador bajo carga;
consigna de tensión de generadores con fuente o supuesto documentado. Criterios públicos: los 24
periodos del snapshot incluido convergen y las barras quedan dentro del rango salvo excepciones
explicadas; todo queda visible; resultados deterministas. Los datos y modelos de PowerFactory
nunca entran al repositorio ni a las pruebas.»

## Problema

El flujo de sinsim sobre el despacho programado produce tensiones que no se parecen a la operación
del SIN, y en el pico de demanda no converge:

- En el caso del 2026-10-20, periodo 20, 20 barras de 57,5 kV o más quedan por debajo de 0,9 pu, la
  más baja en 0,68 pu (Mompox 115 kV), y los generadores absorben en conjunto unos 1 300 Mvar.
- El periodo 21 del mismo día no converge: la tensión colapsa en Mompox–Magangué. Su prueba está
  marcada como falla esperada desde la 0.7.1.

El diagnóstico del 2026-11-13 encontró cinco causas en el modelo, que se suman:

1. **Generadores sin límites de reactiva.** Cuando PARATEC no publica los límites de Q de todas las
   unidades de un recurso, el generador queda con Q libre (S5). En ese caso hay 66 así, que
   absorben 871 Mvar; una planta de 2 MW absorbe 389 Mvar.
2. **Condensadores siempre conectados.** Todos los condensadores de PARATEC entran en servicio sin
   importar la tensión; por ejemplo, 4 × 72 Mvar en San Marcos 230 kV.
3. **Sin transformadores elevadores en el flujo.** Los generadores se conectan directo a la barra
   de alta; el consumo de reactiva de sus elevadores no existe. Los elevadores ya están curados
   para el cortocircuito (spec 004), pero solo entran a ese cálculo.
4. **Consigna de tensión fija.** Todos los generadores regulan 1,0 pu en la barra de alta (S5).
5. **Taps en neutro.** Todos los transformadores quedan en la posición neutra (S6), aunque PARATEC
   indica cuáles tienen cambiador bajo carga.

Ningún ajuste aislado lo corrige: cambiar solo la consigna, solo los límites, solo los elevadores o
solo los condensadores deja errores locales grandes (zonas con sobretensión en el Caribe y Norte de
Santander, subtensión en Mompox–Magangué). Hace falta un modelo de tensión completo que haga lo
que hace el operador.

## Historias de usuario

### HU-12. Correr un flujo con tensiones creíbles en cualquier periodo (prioridad P1)

Como analista del SIN, quiero que el flujo de cualquier periodo del despacho converja con un
perfil de tensiones dentro de los rangos del código de redes, para poder usar el resultado como
punto de operación de otros análisis (N-1, estabilidad) y para revisar cargabilidades sin que una
tensión irreal las distorsione.

**Aceptación**

1. Con el snapshot incluido (2026-10-20), los 24 periodos convergen, incluido el 21.
2. En cada periodo, las barras de 57,5 kV o más quedan dentro del rango que fija la regulación
   para su nivel de tensión (FR-083); las que no, aparecen listadas con su tensión, el rango y la
   razón.
3. Ningún generador inyecta ni absorbe más reactiva que su límite publicado o imputado.

### HU-13. Saber qué hizo el modelo para sostener la tensión (prioridad P1)

Como analista, quiero ver qué condensadores y reactores quedaron conectados, en qué posición
quedó cada cambiador de taps, qué generadores llegaron a su límite de reactiva, qué elevadores se
usaron (curados o genéricos) y qué límites se imputaron, para juzgar la confianza del resultado en
cada zona y saber qué dato curar.

**Aceptación**

1. El reporte de calidad del caso, el reporte de control de la ejecución y la interfaz muestran,
   con conteos en el resumen y una lista por elemento:
   - cada condensador o reactor maniobrado, con su estado final y la tensión que lo motivó;
   - cada transformador cuyo tap se movió, con la posición final y su rango;
   - cada generador en su límite de reactiva;
   - cada generador con elevador genérico o con límites imputados, con el método.
2. La exportación del flujo incluye esas mismas listas.

### HU-14. Comparar con el modelo anterior (prioridad P3)

Como analista o desarrollador, quiero poder correr un caso con el modelo de tensión anterior
(consigna fija, taps en neutro, condensadores fijos, sin elevadores) para entender cuánto cambia un
resultado por el modelo de tensión.

**Aceptación**

1. Una opción de configuración elige entre el modelo «controlado» (por defecto) y el «simple»
   (comportamiento de la 0.7.x). La opción entra en el hash del caso y queda registrada en su
   trazabilidad.

## Requisitos funcionales

- **FR-076** Límites de reactiva faltantes (constitución III.5).
  - Unidad despachada centralmente sin límite publicado: el límite que falte se imputa a partir de
    su potencia máxima y su factor de potencia nominal publicados (S32).
  - Planta no despachada centralmente sin límites publicados: sigue regulando tensión con
    límites imputados por la misma regla (S33).
  - Ningún generador queda con reactiva ilimitada. Cada límite usado tiene origen: publicado o
    imputado con su método, y queda en la calidad.
- **FR-077** Elevadores en el flujo. Cada recurso despachado (centralmente o no) cuyas unidades
  tienen elevador curado en `data/equivalencias/elevadores.csv` entra en una barra de generación
  propia, a la tensión de baja del elevador. La une a su barra de alta el elevador equivalente de
  las unidades en línea (S34). La tabla de equivalencias es la misma del cortocircuito; no se
  duplica. El usuario lo decidió el 2026-11-13 (hallazgo F1 de /speckit-analyze).
- **FR-078** Elevador genérico. Un recurso despachado centralmente sin elevador en la tabla entra
  detrás de un elevador genérico, cuya impedancia y tensión de baja salen de los elevadores
  curados del mismo snapshot (S35). Queda listado en la calidad como «elevador genérico», para que
  el usuario cure la tabla.
- **FR-079** Consigna de tensión de los generadores (decisión del usuario, 2026-11-13, opción C).
  - Cada generador regula la tensión de su terminal, detrás de su elevador (FR-077, FR-078), y
    parte de una consigna de 1,0 pu (S39).
  - Como última acción del control (FR-082), la consigna se ajusta en pasos fijos dentro de una
    banda de 0,95 a 1,05 pu en la terminal (S39). Solo se ajusta si las acciones anteriores
    (reactores, condensadores y taps) no bastaron para llevar a su rango las barras de alta
    cercanas.
  - Los SVC y STATCOM no tienen elevador y regulan su barra con la misma consigna inicial (S10);
    como son continuos, actúan antes que los equipos discretos (casos límite).
  - La consigna final de cada generador queda en la calidad con su ajuste respecto a la consigna inicial.
- **FR-080** Condensadores y reactores. Los condensadores de derivación y los reactores que PARATEC
  marca como maniobrables (`isManeuverable`) se conectan o desconectan según la tensión de su
  barra, con una banda por nivel de tensión y una histéresis que impide que un equipo oscile
  (S36). Los reactores no maniobrables y los de línea quedan siempre en servicio, como hoy.
- **FR-081** Cambiadores de taps. Los transformadores que PARATEC marca con cambiador bajo carga
  (`ltcFlag`) mueven su tap, paso a paso y dentro del rango publicado, para llevar la tensión del
  lado regulado a una banda configurable (S36). Los demás quedan en la posición neutra (S6). Un
  transformador de dos devanados cuyo lado del cambiador viene publicado como «mv» se corrige al
  lado que corresponde según sus tensiones, y la corrección queda en la calidad. Un tap cuyo último
  movimiento cambió la tensión regulada menos del 25 % de lo esperado (pasos × paso) vuelve a su
  posición anterior y se bloquea «sin efecto», porque otra fuente sostiene esa barra y seguir
  moviéndolo solo hunde el otro lado. El usuario lo decidió el 2026-11-14, por el periodo 8
  (Suamox y Piedecuesta 230 kV).
- **FR-082** Orden y cierre del control. El control actúa en el orden que fija la regulación para
  subir o bajar la tensión (RUR, art. 7.1.5.5.8.1): reactores, condensadores, taps y, al final,
  consignas de generación. Recorre los equipos en un orden fijo, tiene un número máximo de
  iteraciones configurable y termina cuando ningún equipo cambia. Si no termina en ese máximo,
  el flujo informa el último estado, marca el caso como «control sin cerrar» y lista los equipos
  que seguían cambiando.
- **FR-083** Rangos de tensión. Los rangos de referencia son los del Código de Operación (RUR, art.
  7.1.5.5.2.1): 0,90–1,10 pu en 110, 115, 220 y 230 kV, y 0,90–1,05 pu en 500 kV. Para otras
  tensiones del STR (por ejemplo 66 kV) se usa 0,90–1,10 pu. Toda barra de 57,5 kV o más fuera de
  su rango queda en la calidad con la tensión, el rango y la causa probable (extremo radial sin
  compensación, generador en límite cercano, control sin cerrar).
- **FR-084** Visibilidad. El usuario decidió el 2026-11-13 separar lo que depende del caso de lo
  que depende de cada ejecución (hallazgo F3 de /speckit-analyze).
  - **Reporte de calidad del caso**:
    - `step_ups`: recursos con elevador curado, genérico o mixto;
    - `q_limits_imputed`: generadores con límites imputados y el método;
    - `tap_side_corrected`.
  - **Reporte de control de cada ejecución AC**:
    - `switched_shunts`: equipo, estado final y tensión que lo motivó;
    - `tap_changes`: transformador, posición final y rango;
    - `setpoints`;
    - `generators_at_q_limit`;
    - equipos bloqueados;
    - `status`.
  - **Barras fuera de rango**: son las violaciones de tensión del flujo, con su causa (FR-083).

  La interfaz muestra la calidad en su sección, y el control con el resultado del flujo, con conteos
  en el resumen. La exportación del flujo incluye todo.
- **FR-085** Modelo seleccionable. La configuración tiene una opción de modelo de tensión:
  «controlado» (por defecto, esta spec) o «simple» (S5, S6, condensadores fijos, sin elevadores,
  límites como en la 0.7.x). La opción entra en el hash de configuración y por tanto en el
  `case_id`, y se registra en la trazabilidad del caso y del flujo.
- **FR-086** Contingencias N-1. El análisis N-1 parte del estado de control del caso base (equipos
  conectados, taps y consignas) y no repite el control en cada contingencia: representa la red
  antes de que el operador actúe (S37). El reporte N-1 lo declara.
- **FR-087** Cortocircuito. El cálculo de cortocircuito no cambia: sigue construyendo su propia red
  con toda la generación en servicio (FR-062) y sus resultados sobre el snapshot incluido son
  idénticos a los de la 0.7.2.
- **FR-088** Determinismo. Con el mismo snapshot, el mismo despacho, el mismo periodo y la misma
  configuración, dos corridas producen los mismos resultados y los mismos estados de control,
  elemento por elemento.
- **FR-089** Documentación. `docs/supuestos.md` reemplaza S5 y S6 en el modelo controlado y agrega
  S32–S39. README y CHANGELOG describen el cambio y advierten que cambia el `case_id` y los
  resultados de todos los casos.

## Casos límite

- Un recurso con unidades de elevador curado y unidades sin elevador: las unidades con elevador
  van detrás de él; la parte sin elevador usa el genérico, y el recurso queda listado como mixto.
- Dos unidades que comparten un elevador (G12 de tres devanados): el elevador se cuenta una vez.
- Un elevador de tres devanados: se usa el par alta–baja de la unidad, como en el cortocircuito.
- Un recurso con P programada cero en el periodo: no entra al flujo, como hoy; no se crea su barra
  de generación.
- Un tap que llega al extremo de su rango sin alcanzar la banda: queda en el extremo y se lista en
  `tap_changes` como «en el límite».
- Un condensador cuya conexión sube la tensión por encima de la banda y cuya desconexión la baja
  por debajo: la histéresis lo deja en el último estado estable y no oscila.
- Un SVC o STATCOM en la misma barra que condensadores maniobrables: el compensador regula
  primero, porque es continuo; los condensadores solo actúan si el compensador llega a su límite.
- Una isla del modelo (S11): el control actúa solo sobre la componente energizada.
- El flujo no converge con el estado inicial. Se reintenta en este orden: consigna inicial (S39) con
  arranque DC, consigna 1,05 pu (máximo de la banda de S39) con arranque DC y consigna inicial con
  arranque plano. Solo si los tres fallan se declara no convergencia, y el reporte dice qué
  arranque convergió. Lo decidió el usuario el 2026-11-13 (hallazgo F4; research R4).
- Modelo «simple» elegido: el resultado coincide con el de la 0.7.2 para el mismo caso, salvo el
  `case_id`.

## Entidades clave

- **Estado de control**: para cada equipo controlable (condensador, reactor maniobrable,
  transformador con cambiador bajo carga, generador), su estado final (conectado o no, posición de
  tap, consigna, en límite o no) y la razón.
- **Elevador del flujo**: recurso, transformadores usados (curados o genérico), potencia y tensión
  de baja equivalentes, unidades en línea supuestas.
- **Límite de reactiva**: generador, Q mínima y máxima usadas, origen de cada una (publicado,
  imputado y método).
- **Barra fuera de rango**: barra, tensión, rango aplicable, causa probable.

## Fuera de alcance

- Transformadores de distribución entre la barra del STR y la carga (S38).
- Optimización del perfil de tensión (flujo óptimo de reactiva) o despacho de reactiva.
- Control secundario de tensión y coordinación entre áreas.
- Cambio de topología por tensión (abrir o cerrar líneas), aunque la regulación lo admite como
  último recurso.
- Estabilidad de tensión (curvas PV o QV) y estabilidad dinámica; esta spec solo entrega el punto
  de operación.
- Validación pública contra modelos de terceros: sinsim se valida internamente con referencias que
  no se publican ni entran al repositorio.

## Criterios de éxito

- **SC-026** Con el modelo controlado convergen 23 de los 24 periodos del snapshot incluido. El
  periodo 21, el pico de demanda, sigue como limitación conocida: su prueba queda marcada como falla
  esperada, con el motivo actualizado. El usuario lo decidió el 2026-11-14 (research R13).
- **SC-027** En cada periodo del snapshot incluido, al menos el 95 % de las barras de 57,5 kV o más
  quedan dentro de su rango (FR-083), y cada barra fuera de rango está listada con su causa
  (decisión del usuario, 2026-11-13; research R10: con datos públicos el prototipo deja entre el
  0,8 % y el 4,9 % fuera de rango, en zonas con equipos que PARATEC no publica).
- **SC-028** En cada periodo, ningún generador tiene reactiva fuera de su límite, y todo generador
  tiene límites finitos con origen publicado o imputado.
- **SC-029** Dos corridas del mismo caso dan resultados y estados de control idénticos.
- **SC-030** En redes de prueba pequeñas:
  - un condensador entra cuando la tensión baja de su banda y sale cuando la supera;
  - un tap se mueve en el sentido correcto y se detiene en su rango;
  - un generador detrás de su elevador consume la reactiva del elevador que se calcula a mano,
    con tolerancia del 1 %.
- **SC-031** Construir el caso y correr el flujo de un periodo con el modelo controlado tarda menos
  de 30 segundos en el portátil del usuario, como hoy.
- **SC-032** Los resultados de cortocircuito del snapshot incluido no cambian (FR-087), y con el
  modelo «simple» el flujo coincide con el de la 0.7.2.
- **SC-033** Todas las pruebas existentes pasan. Las nuevas cubren FR-076 a FR-088.

## Supuestos

- **S32 (aprobado por el usuario, 2026-11-13)** Límite de reactiva faltante de una unidad:
  - Q máxima = P máxima · tan(arccos(factor de potencia nominal));
  - Q mínima = −0,5 · Q máxima, del orden del límite de subexcitación típico de una máquina
    síncrona.

  Sin factor de potencia publicado se usa 0,9. Los valores van en la configuración con su cita.
- **S33 (aprobado por el usuario, 2026-11-13)** Las plantas no despachadas centralmente sin límites
  publicados siguen regulando tensión, con límites imputados por S32. Dejarlas con reactiva nula
  quita el único soporte de tensión de zonas como Caño Limón (research R5).
- **S34 (aprobado por el usuario, 2026-11-13)** El despacho es por recurso, no por unidad. Las unidades en línea se estiman
  como el menor número cuya potencia máxima suma cubre la P programada, y el elevador equivalente
  es el de esas unidades en paralelo.
- **S35 (aprobado por el usuario, 2026-11-13)** El elevador genérico tiene:
  - la potencia de las unidades en línea entre su factor de potencia;
  - la impedancia mediana de los elevadores curados del mismo snapshot en su rango de potencia;
  - la tensión de baja más frecuente entre esos elevadores.

  Es la misma regla de imputación por mediana del proyecto (S12).
- **S36 (aprobado por el usuario, 2026-11-13)** Bandas del control. Condensadores y reactores maniobrables:
  - un condensador entra si la tensión de su barra baja de 0,97 pu y sale si supera 1,03 pu;
  - un reactor entra si la tensión supera 1,03 pu y sale si baja de 0,97 pu (en 500 kV, 1,02 pu
    para entrar).

  Taps con cambiador bajo carga: llevan el lado regulado a 0,98–1,02 pu. Los valores son
  configurables y no tienen norma propia; la regulación solo fija los rangos admisibles y el orden
  de las acciones.
- **S37 (aprobado por el usuario, 2026-11-13)** En el N-1, los equipos de control quedan en el estado del caso base: la
  contingencia se evalúa antes de la acción del operador.
- **S38 (propuesto)** No se modelan transformadores de distribución entre la barra del STR y la
  carga. La reactiva de `PRON_BARRA` (`Ener.Reac`) es la del nodo de demanda y ya incluye lo que
  consume la red aguas abajo (S3). Decisión del agente, 2026-11-13.
- **S39 (aprobado por el usuario, 2026-11-13)** Consigna de tensión del modelo controlado.
  - Arranca en 1,0 pu en la terminal del generador. El 2026-11-14 se probó 1,02 pu y se descartó:
    deja 15 de 23 periodos por encima del umbral de SC-027 por sobretensión (decisión del usuario).
  - El control la ajusta en pasos de 0,01 pu dentro de 0,95–1,05 pu, solo como último recurso y en
    el orden de la regulación (RUR, art. 7.1.5.5.8.1).
  - Las consignas reales salen del planeamiento operativo eléctrico del CND, que no es público.
  - S5 (1,0 pu en la barra de alta) sigue vigente en el modelo «simple».
