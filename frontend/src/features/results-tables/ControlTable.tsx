import type { ControlReport } from "../../api/types";
import { fmtMvar, fmtNum, fmtPu } from "../../lib/format";

interface Props {
  control: ControlReport;
}

const STATUS_LABEL = { cerrado: "cerrado", sin_cerrar: "sin cerrar", no_aplica: "modelo simple (sin control)" } as const;
const START_LABEL = {
  consigna_inicial: "consigna inicial",
  consigna_maxima: "consigna máxima de la banda",
  arranque_plano: "arranque plano",
} as const;
const REASON_LABEL = {
  impide_converger: "impedía converger",
  oscila: "oscilaba",
  sin_efecto: "no movía su barra",
} as const;

/** Lo que hizo el control de tensión en esta ejecución (spec 005, HU-13, FR-084). */
export function ControlTable({ control: c }: Props): JSX.Element {
  if (c.status === "no_aplica") {
    return <p className="muted" data-testid="control">Control de tensión: modelo simple (sin control).</p>;
  }
  return (
    <details className="section" data-testid="control">
      <summary>
        Control de tensión: {STATUS_LABEL[c.status]} en {c.iterations} flujos
        {c.start ? ` (arranque ${START_LABEL[c.start]})` : ""}
      </summary>
      <p className="muted small">
        Orden de la RUR (art. 7.1.5.5.8.1): reactores y condensadores, taps y, como último recurso, consignas de generación.
      </p>
      <h4>Condensadores y reactores fuera de servicio ({c.switched_shunts.length})</h4>
      <table data-testid="control-shunts">
        <thead>
          <tr>
            <th>Equipo</th>
            <th>Barra</th>
            <th className="num">Tensión que lo motivó</th>
          </tr>
        </thead>
        <tbody>
          {c.switched_shunts.map((s) => (
            <tr key={s.shunt_id}>
              <td>{s.shunt_id}</td>
              <td>{s.bus}</td>
              <td className="num">{Number.isNaN(s.vm_pu_trigger) ? "—" : fmtPu(s.vm_pu_trigger)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <h4>Taps fuera de neutro ({c.tap_changes.length})</h4>
      <table data-testid="control-taps">
        <thead>
          <tr>
            <th>Transformador</th>
            <th className="num">Posición</th>
            <th className="num">Neutro</th>
            <th className="num">Rango</th>
            <th>En el límite</th>
          </tr>
        </thead>
        <tbody>
          {c.tap_changes.map((t) => (
            <tr key={t.trafo_id}>
              <td>{t.trafo_id}</td>
              <td className="num">{fmtNum(t.tap_pos, 0)}</td>
              <td className="num">{fmtNum(t.tap_neutral, 0)}</td>
              <td className="num">
                {fmtNum(t.tap_min, 0)}–{fmtNum(t.tap_max, 0)}
              </td>
              <td>{t.at_limit ? "sí" : ""}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <h4>Consignas distintas de 1,0 pu ({c.setpoints.length})</h4>
      <table data-testid="control-setpoints">
        <thead>
          <tr>
            <th>Generador</th>
            <th className="num">Consigna</th>
            <th className="num">Ajuste</th>
          </tr>
        </thead>
        <tbody>
          {c.setpoints.map((s) => (
            <tr key={s.gen_id}>
              <td>{s.gen_id}</td>
              <td className="num">{fmtPu(s.vm_pu)}</td>
              <td className="num">{fmtNum(s.delta_pu, 2)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <h4>Generadores en su límite de Q ({c.generators_at_q_limit.length})</h4>
      <table data-testid="control-q-limit">
        <thead>
          <tr>
            <th>Generador</th>
            <th className="num">Q</th>
            <th>Límite</th>
          </tr>
        </thead>
        <tbody>
          {c.generators_at_q_limit.map((h) => (
            <tr key={h.gen_id}>
              <td>{h.gen_id}</td>
              <td className="num">{fmtMvar(h.q_mvar)}</td>
              <td>{h.limit === "min" ? "mínimo (absorbe)" : "máximo (inyecta)"}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <h4>Equipos bloqueados ({c.blocked.length})</h4>
      <ul data-testid="control-blocked">
        {c.blocked.map((b) => (
          <li key={`${b.stage}:${b.element_id}`}>
            {b.element_id} ({b.stage}): {REASON_LABEL[b.reason]}
          </li>
        ))}
      </ul>
      {c.status === "sin_cerrar" && c.still_changing.length > 0 && (
        <p className="notice notice--warn">Siguen cambiando: {c.still_changing.slice(0, 10).join(", ")}</p>
      )}
    </details>
  );
}
