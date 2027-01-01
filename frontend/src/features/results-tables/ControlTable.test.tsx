import { render, screen } from "@testing-library/react";

import type { ControlReport } from "../../api/types";
import { ControlTable } from "./ControlTable";

const control: ControlReport = {
  status: "sin_cerrar",
  iterations: 40,
  start: "consigna_maxima",
  switched_shunts: [{ shunt_id: "capacitor:SAN MARCOS 1", kind: "capacitor", in_service: false, bus: "SAN MARCOS|230", vm_pu_trigger: 1.04, stage: "condensador" }],
  tap_changes: [{ trafo_id: "trafo:OCAÑA 2", tap_pos: 6, tap_neutral: 9, tap_min: 1, tap_max: 17, at_limit: false }],
  setpoints: [{ gen_id: "GUAVIO@GUAVIO|230", vm_pu: 1.02, delta_pu: 0.02 }],
  generators_at_q_limit: [{ gen_id: "ITUANGO@ANTIOQUIA|500", q_mvar: -440, limit: "min" }],
  blocked: [{ stage: "condensador", element_id: "capacitor:X", reason: "oscila" }],
  still_changing: Array.from({ length: 12 }, (_, i) => `e${String(i).padStart(2, "0")}`),
};

describe("ControlTable (spec 005, HU-13)", () => {
  it("muestra estado, maniobras, taps, consignas, límites y bloqueos", () => {
    render(<ControlTable control={control} />);
    expect(screen.getByTestId("control")).toHaveTextContent("sin cerrar en 40 flujos");
    expect(screen.getByTestId("control")).toHaveTextContent("consigna máxima de la banda");
    expect(screen.getByTestId("control-shunts")).toHaveTextContent("capacitor:SAN MARCOS 1");
    expect(screen.getByTestId("control-taps")).toHaveTextContent("trafo:OCAÑA 2");
    expect(screen.getByTestId("control-setpoints")).toHaveTextContent("GUAVIO@GUAVIO|230");
    expect(screen.getByTestId("control-q-limit")).toHaveTextContent("mínimo (absorbe)");
    expect(screen.getByTestId("control-blocked")).toHaveTextContent("oscilaba");
    expect(screen.getByText(/Siguen cambiando/)).toHaveTextContent("e09");
    expect(screen.getByText(/Siguen cambiando/)).not.toHaveTextContent("e10");
  });

  it("con el modelo simple solo lo dice", () => {
    render(<ControlTable control={{ ...control, status: "no_aplica" }} />);
    expect(screen.getByTestId("control")).toHaveTextContent("modelo simple (sin control)");
  });
});
