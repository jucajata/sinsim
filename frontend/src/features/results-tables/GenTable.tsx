import type { GeneratorResult } from "../../api/types";
import { fmtMvar, fmtMw, fmtPu } from "../../lib/format";

/** Tabla de generadores: P programada, P y Q resultantes, ajuste de la referencia, consigna y límites de Q. */
export function GenTable({
  rows,
  subareaOfBus,
}: {
  rows: GeneratorResult[];
  subareaOfBus: ReadonlyMap<string, string | null>;
}): JSX.Element {
  return (
    <table data-testid="table-generators">
      <thead>
        <tr>
          <th>Generador</th>
          <th>Barra</th>
          <th>Subárea</th>
          <th className="num">P programada</th>
          <th className="num">P</th>
          <th className="num">Q</th>
          <th className="num">Ajuste referencia</th>
          <th className="num">Consigna</th>
          <th className="num">Q mín</th>
          <th className="num">Q máx</th>
          <th>En límite de Q</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((g) => (
          <tr key={g.gen_id}>
            <td>{g.gen_id}</td>
            <td>{g.bus}</td>
            <td>{subareaOfBus.get(g.bus) ?? "sin subárea"}</td>
            <td className="num">{fmtMw(g.p_scheduled_mw)}</td>
            <td className="num">{fmtMw(g.p_mw)}</td>
            <td className="num">{fmtMvar(g.q_mvar)}</td>
            <td className="num">{fmtMw(g.slack_adjust_mw)}</td>
            <td className="num">{g.vm_pu_setpoint == null ? "—" : fmtPu(g.vm_pu_setpoint)}</td>
            <td className="num">{g.q_min_mvar == null ? "—" : fmtMvar(g.q_min_mvar)}</td>
            <td className="num">{g.q_max_mvar == null ? "—" : fmtMvar(g.q_max_mvar)}</td>
            <td>{g.at_q_limit ? "sí" : ""}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
