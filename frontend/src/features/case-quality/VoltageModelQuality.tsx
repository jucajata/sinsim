import type { QualityReport } from "../../api/types";
import { fmtMvar, fmtNum } from "../../lib/format";
import { Section } from "./Section";

interface Props {
  quality: QualityReport;
}

const STEP_UP_LABEL = { curado: "curado", generico: "genérico", mixto: "mixto" } as const;
const Q_METHOD_LABEL = {
  factor_potencia: "factor de potencia publicado",
  factor_potencia_por_defecto: "factor de potencia por defecto (0,9)",
} as const;

/**
 * Lo que el modelo de tensión «controlado» agregó al construir el caso (spec 005, FR-084):
 * elevadores en el flujo, límites de Q imputados y lado del tap corregido.
 */
export function VoltageModelQuality({ quality }: Props): JSX.Element | null {
  if (quality.voltage_model !== "controlado") return null;
  const steps = quality.step_ups ?? [];
  const imputed = quality.q_limits_imputed ?? [];
  const corrected = quality.tap_side_corrected ?? [];
  const generic = steps.filter((s) => s.kind !== "curado").length;
  return (
    <div data-testid="voltage-model-quality">
      <h3>Control de tensión</h3>
      <Section title="Elevadores en el flujo (genéricos o mixtos resaltados)" count={generic}>
        <p className="muted small">
          {steps.length} recursos detrás de su elevador: los curados vienen de elevadores.csv; los genéricos usan la mediana de los
          curados (S35). Cura la tabla para reemplazarlos.
        </p>
        <table data-testid="step-ups">
          <thead>
            <tr>
              <th>Recurso</th>
              <th>Elevador</th>
              <th className="num">S (MVA)</th>
              <th className="num">vk (%)</th>
              <th className="num">Baja (kV)</th>
              <th className="num">Unidades en línea</th>
              <th>Transformadores de PARATEC</th>
            </tr>
          </thead>
          <tbody>
            {steps.map((s) => (
              <tr key={s.gen_id}>
                <td>{s.gen_id}</td>
                <td>{STEP_UP_LABEL[s.kind]}</td>
                <td className="num">{fmtNum(s.sn_mva, 1)}</td>
                <td className="num">{fmtNum(s.vk_percent, 2)}</td>
                <td className="num">{fmtNum(s.vn_lv_kv, 1)}</td>
                <td className="num">{s.units_online}</td>
                <td>{s.trafo_ids.join("; ") || "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Section>
      <Section title="Límites de reactiva imputados" count={imputed.length}>
        <table data-testid="q-limits-imputed">
          <thead>
            <tr>
              <th>Generador</th>
              <th className="num">Q mín</th>
              <th className="num">Q máx</th>
              <th>Método</th>
              <th className="num">cos φ</th>
            </tr>
          </thead>
          <tbody>
            {imputed.map((q) => (
              <tr key={q.gen_id}>
                <td>{q.gen_id}</td>
                <td className="num">{fmtMvar(q.q_min_mvar)}</td>
                <td className="num">{fmtMvar(q.q_max_mvar)}</td>
                <td>{Q_METHOD_LABEL[q.method]}</td>
                <td className="num">{q.cos_phi === null ? "—" : fmtNum(q.cos_phi, 3)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Section>
      <Section title="Lado del tap corregido (mv → lv)" count={corrected.length} alert={false}>
        <ul>
          {corrected.map((t) => (
            <li key={t}>{t}</li>
          ))}
        </ul>
      </Section>
    </div>
  );
}
