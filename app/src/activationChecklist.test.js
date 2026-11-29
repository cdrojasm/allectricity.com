import test from "node:test";
import assert from "node:assert/strict";
import {
  computeActivationChecklist, isExampleProject, projectProgress, readHidden, shouldShowChecklist, writeHidden,
} from "./activationChecklist.js";

const project = (state, extra = {}) => ({ id: state, name: "P " + state, design_status: { state, published: false }, ...extra });

test("sin proyectos el paso actual es crear un proyecto", () => {
  const list = computeActivationChecklist([]);
  assert.equal(list.current.id, "create");
  assert.equal(list.target, null);
  assert.equal(list.eligible, true);
});

test("avanza con el estado del diseño del mejor proyecto", () => {
  assert.equal(computeActivationChecklist([project("sin_diseno")]).current.id, "describe");
  assert.equal(computeActivationChecklist([project("borrador")]).current.id, "calculate");
  assert.equal(computeActivationChecklist([project("no_cumple")]).current.id, "comply");
  assert.equal(computeActivationChecklist([project("cumple")]).current.id, "share");
  const done = computeActivationChecklist([{ ...project("cumple"), design_status: { state: "cumple", published: true } }]);
  assert.equal(done.complete, true);
  assert.equal(done.current, null);
});

test("el botón apunta al proyecto más avanzado, no al más reciente", () => {
  const list = computeActivationChecklist([project("sin_diseno"), project("no_cumple")]);
  assert.equal(list.target.id, "no_cumple");
});

test("el proyecto de ejemplo no cuenta ni por marca ni por nombre", () => {
  const marked = project("cumple", { attachments: [{ kind: "example", key: "substation-40x30" }] });
  const named = project("cumple", { name: "Ejemplo · Subestación 40 × 30 m" });
  assert.equal(isExampleProject(marked), true);
  assert.equal(isExampleProject(named), true);
  const list = computeActivationChecklist([marked, named]);
  assert.equal(list.ownCount, 0);
  assert.equal(list.current.id, "create");
});

test("solo se muestra a cuentas con pocos proyectos", () => {
  const many = computeActivationChecklist([project("borrador"), project("borrador"), project("borrador")]);
  assert.equal(many.eligible, false);
  assert.equal(shouldShowChecklist(many, false), false);
  assert.equal(shouldShowChecklist(computeActivationChecklist([project("borrador")]), false), true);
});

test("se oculta al completarse o al pulsar Ocultar", () => {
  const done = computeActivationChecklist([{ ...project("cumple"), design_status: { state: "cumple", published: true } }]);
  assert.equal(shouldShowChecklist(done, false), false);
  assert.equal(shouldShowChecklist(computeActivationChecklist([]), true), false);
});

test("projectProgress tolera proyectos sin estado", () => {
  assert.equal(projectProgress({}), 1);
  assert.equal(projectProgress(null), 1);
});

test("recuerda Ocultar por usuario y tolera almacenamiento roto", () => {
  const data = new Map();
  const storage = { getItem: (k) => data.get(k) ?? null, setItem: (k, v) => data.set(k, v) };
  assert.equal(readHidden("u1", storage), false);
  writeHidden("u1", storage);
  assert.equal(readHidden("u1", storage), true);
  assert.equal(readHidden("u2", storage), false);
  const broken = { getItem() { throw new Error("x"); }, setItem() { throw new Error("x"); } };
  assert.equal(readHidden("u1", broken), false);
  assert.doesNotThrow(() => writeHidden("u1", broken));
});
