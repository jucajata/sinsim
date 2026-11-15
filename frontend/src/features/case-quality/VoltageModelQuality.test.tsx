import { render, screen } from "@testing-library/react";

import type { QualityReport } from "../../api/types";
import { VoltageModelQuality } from "./VoltageModelQuality";

const base = {
  unlocated_resources: [],
  unlocated_demand: [],
  transfers: [],
  excluded: [],
  imputed: [],
  not_modeled: [],
  islands: [],
  physical_issues: [],
  balance: {
    p_scheduled_total_mw: 0,
    p_located_mw: 0,
    p_unlocated_mw: 0,
    coverage_pct: 100,
    p_demand_mw: 0,
    p_demand_unlocated_mw: 0,
    difference_mw: 0,
  },
} satisfies QualityReport;

describe("VoltageModelQuality (spec 005)", () => {
  it("no muestra nada con el modelo simple o en casos anteriores", () => {
    const { container } = render(<VoltageModelQuality quality={base} />);
    expect(container).toBeEmptyDOMElement();
  });

  it("lista elevadores, límites imputados y lado del tap corregido", () => {
    render(
      <VoltageModelQuality
        quality={{
          ...base,
          voltage_model: "controlado",
          step_ups: [
            { gen_id: "GUAVIO@GUAVIO|230", kind: "curado", trafo_ids: ["trafo:GUAVIO G1"], sn_mva: 810, vk_percent: 13.66, vn_lv_kv: 13.2, units_online: 3 },
            { gen_id: "X@Y|115", kind: "generico", trafo_ids: [], sn_mva: 50, vk_percent: 10, vn_lv_kv: 13.8, units_online: 1 },
          ],
          q_limits_imputed: [{ gen_id: "AUTOG@B|115", q_min_mvar: -1, q_max_mvar: 2, method: "factor_potencia_por_defecto", cos_phi: 0.9 }],
          tap_side_corrected: ["trafo:T 3W"],
        }}
      />,
    );
    expect(screen.getByTestId("step-ups")).toHaveTextContent("genérico");
    expect(screen.getByTestId("step-ups")).toHaveTextContent("trafo:GUAVIO G1");
    expect(screen.getByTestId("q-limits-imputed")).toHaveTextContent("factor de potencia por defecto");
    expect(screen.getByText("trafo:T 3W")).toBeInTheDocument();
  });
});
