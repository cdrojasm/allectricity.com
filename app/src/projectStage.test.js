import test from "node:test";
import assert from "node:assert/strict";
import { PROJECT_STAGES, getProjectStage, nextAction } from "./projectStage.js";

const ds = (state, extra = {}) => ({ design_status: { state, published: false, ...extra } });

test("getProjectStage cubre todos los estados", () => {
  assert.equal(getProjectStage(ds("sin_diseno")), "sin_diseno");
  assert.equal(getProjectStage(ds("borrador")), "con_diseno");
  assert.equal(getProjectStage(ds("borrador", { calculated: true })), "calculado");
  assert.equal(getProjectStage(ds("no_cumple")), "no_cumple");
  assert.equal(getProjectStage(ds("cumple")), "cumple_borrador");
  assert.equal(getProjectStage(ds("cumple", { published: true })), "publicado");
});

test("getProjectStage es tolerante con datos ausentes", () => {
  assert.equal(getProjectStage(null), "sin_diseno");
  assert.equal(getProjectStage({}), "sin_diseno");
  assert.equal(getProjectStage({ design_status: null }), "sin_diseno");
  assert.equal(getProjectStage(ds("desconocido")), "sin_diseno");
});

test("un estudio publicado no oculta que el diseño ya no cumple", () => {
  assert.equal(getProjectStage(ds("no_cumple", { published: true })), "no_cumple");
  assert.equal(getProjectStage(ds("borrador", { published: true })), "con_diseno");
});

test("nextAction devuelve id, label, hint y target para cada estado", () => {
  for (const stage of PROJECT_STAGES) {
    const a = nextAction(stage);
    assert.ok(a.id && a.label && a.hint && a.target, stage);
  }
  assert.equal(nextAction("sin_diseno").label, "Describe tu subestación");
  assert.equal(nextAction("con_diseno").label, "Calcular ahora");
  assert.equal(nextAction("no_cumple").label, "Cómo hacer que cumpla");
  assert.equal(nextAction("cumple_borrador").label, "Compartir estudio");
  assert.equal(new Set(PROJECT_STAGES.map((s) => nextAction(s).id)).size, PROJECT_STAGES.length);
});

test("nextAction no comparte estado mutable y tolera estados desconocidos", () => {
  nextAction("con_diseno").label = "x";
  assert.equal(nextAction("con_diseno").label, "Calcular ahora");
  assert.equal(nextAction("nope").id, nextAction("sin_diseno").id);
});
