import { test, expect } from "@playwright/test";
import { worstOrigin, chipLabels, splitCriticalInputs } from "../src/provenance.js";

test("a row takes the worst origin of its fields", () => {
  const provenance = { "fault.current_a": { kind: "user" }, "fault.clearing_time_s": { kind: "document" }, "fault.surface_resistivity_ohm_m": { kind: "assumption" } };
  expect(chipLabels[worstOrigin(provenance, "fault").kind]).toBe("Supuesto");
  expect(worstOrigin({ "fault.a": { kind: "user" }, "fault.b": { kind: "claim" } }, "fault").kind).toBe("claim");
  expect(worstOrigin({ "fault.a": { kind: "schema_default" }, "fault.b": { kind: "claim" } }, "fault").kind).toBe("schema_default");
  expect(worstOrigin({ geometry: { kind: "user" } }, "geometry").kind).toBe("user");
  expect(worstOrigin({}, "fault")).toBeNull();
  expect(worstOrigin({ "faulty.x": { kind: "assumption" } }, "fault")).toBeNull();
});

test("absent critical inputs block, assumed ones only make the result provisional", () => {
  const snapshot = { fault: { current_a: 1000, clearing_time_s: 0.5, surface_resistivity_ohm_m: 3000 } };
  const provenance = { "fault.current_a": { kind: "user" }, "fault.clearing_time_s": { kind: "user" }, "fault.surface_resistivity_ohm_m": { kind: "assumption" } };
  const paths = ["fault.current_a", "fault.surface_resistivity_ohm_m", "fault.surface_thickness_m"];
  expect(splitCriticalInputs(snapshot, provenance, paths)).toEqual({ absent: ["fault.surface_thickness_m"], assumed: ["fault.surface_resistivity_ohm_m"] });
});
