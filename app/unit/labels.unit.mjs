// Unit tests of the label tables. Run: node --test app/unit/labels.unit.mjs (outside Playwright's testDir on purpose).
import test from "node:test";
import assert from "node:assert/strict";
import { featureLabel, fieldValueLabel, isHiddenChange, optimizerError, visibleChanges } from "../src/labels.js";

test("technical values become Spanish", () => {
  assert.equal(fieldValueLabel("conductor.material_id", "copper_hard_drawn"), "Cobre comercial duro");
  assert.equal(fieldValueLabel("conductor.joint_type", "bolted"), "Apernada");
});

test("change cards hide internal paths and empty lists", () => {
  assert.ok(isHiddenChange("soil_model.source"));
  const shown = visibleChanges([
    { path: "soil_model.source", after: "materials" },
    { path: "geometry.conductors", after: [{ start: 1 }] },
    { path: "geometry.rods", after: [] },
    { path: "geometry.width_m", after: 31 },
  ]).map((change) => change.path);
  assert.deepEqual(shown, ["geometry.conductors", "geometry.width_m"]);
});

test("recent activity says estudio, never study", () => {
  assert.equal(featureLabel("study"), "Estudio público");
  assert.equal(featureLabel("algo_interno"), "Sección del proyecto");
});

test("optimizer errors: Spanish action, code only in the detail", () => {
  const blocked = optimizerError("OP-05 context is blocked: normative_profile_not_selected");
  assert.match(blocked.message, /Restricciones de optimización/);
  assert.doesNotMatch(blocked.message, /normative_profile_not_selected|OP-05/);
  assert.match(blocked.detail, /normative_profile_not_selected/);
  const odd = optimizerError("OP-05 context is blocked: some_new_code");
  assert.doesNotMatch(odd.message, /some_new_code/);
  assert.equal(optimizerError("Algo en español").detail, null);
  assert.deepEqual(optimizerError(""), { message: "", detail: null });
});
