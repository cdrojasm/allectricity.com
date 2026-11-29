import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { anchorName, audienceMatches, pickTour, resumeStep, validateTour } from "./tourLogic.js";

const NOW = 1_800_000_000;
const newUser = { created_at: NOW - 86400, roles: ["designer"] };
const oldUser = { created_at: NOW - 90 * 86400, roles: ["viewer"] };
const step = (name) => ({ anchor: `[data-tour='${name}']`, title: "t", body: "b" });
const welcome = { id: "welcome", version: 1, audience: "new_user", steps: [step("a"), step("b")] };
const release = (id, since) => ({ id, version: 1, kind: "release", audience: "existing_user", since_release: since, steps: [step("c")] });
const pick = (tours, user, progress = {}, releaseShown = false) => pickTour({ tours, user, progress, releaseShown, nowSec: NOW });

test("the shipped welcome tour follows the convention", () => {
  const file = JSON.parse(readFileSync(new URL("./welcome.json", import.meta.url)));
  assert.deepEqual(validateTour(file, "welcome.json"), []);
  assert.equal(file.steps.length, 4);
});

test("validation reports bad anchors, ids, audiences and step counts", () => {
  const errors = validateTour({ id: "Bad", version: 0, audience: "robots", steps: [{ anchor: ".btn", title: "", body: "x" }] }, "bad.json");
  assert.equal(errors.length, 6, errors.join("\n"));
  assert.ok(validateTour({ ...welcome, steps: [] }).length);
  assert.ok(validateTour({ ...welcome, steps: Array(6).fill(step("a")) }).length);
  assert.ok(validateTour({ ...welcome, kind: "release" }).some((e) => e.includes("since_release")));
  assert.ok(validateTour({ ...welcome, kind: "release", since_release: "2026-12" }).some((e) => e.includes("title")), "a release tour needs a title for «Novedad · …»");
  assert.deepEqual(validateTour({ ...welcome, kind: "release", since_release: "2026-12", title: "Algo nuevo" }), []);
  assert.equal(anchorName("[data-tour=\"ok-1\"]"), "ok-1");
  assert.equal(anchorName(".data-tour"), null);
});

test("audience: new users are recent accounts, existing users the rest, roles by name", () => {
  assert.ok(audienceMatches(welcome, newUser, NOW) && !audienceMatches(welcome, oldUser, NOW));
  assert.ok(audienceMatches({ audience: "role:viewer" }, oldUser, NOW) && !audienceMatches({ audience: "role:viewer" }, newUser, NOW));
  assert.ok(!audienceMatches(welcome, { roles: [] }, NOW), "unknown creation date is never new");
});

test("a finished or dismissed tour is not offered again until its version goes up", () => {
  assert.equal(resumeStep(welcome, undefined), 0);
  assert.equal(resumeStep(welcome, { version: 1, status: "completed", step: 1 }), null);
  assert.equal(resumeStep(welcome, { version: 1, status: "dismissed", step: 0 }), null);
  assert.equal(resumeStep(welcome, { version: 1, status: "seen", step: 1 }), 1);
  assert.equal(resumeStep(welcome, { version: 1, status: "seen", step: 9 }), 1);
  assert.equal(resumeStep({ ...welcome, version: 2 }, { version: 1, status: "completed", step: 1 }), 0);
});

test("one tour at a time: onboarding first, and a single release tour per session", () => {
  const tours = [release("z-release", "2026-12"), release("a-release", "2026-11"), welcome];
  assert.equal(pick(tours, newUser).tour.id, "welcome");
  assert.equal(pick(tours, oldUser).tour.id, "a-release");
  assert.equal(pick(tours, oldUser, { "a-release": { version: 1, status: "completed", step: 0 } }).tour.id, "z-release");
  assert.equal(pick(tours, oldUser, {}, true), null);
  assert.equal(pick([welcome], newUser, {}, true).tour.id, "welcome", "the cap only applies to release tours");
});

test("a tour under way resumes before a new one starts", () => {
  const tours = [welcome, release("a-release", "2026-11")];
  const progress = { "a-release": { version: 1, status: "seen", step: 0 }, welcome: { version: 1, status: "seen", step: 1 } };
  assert.deepEqual(pick(tours, { ...newUser, roles: [] }, progress)?.tour.id, "welcome");
  assert.equal(pick(tours, oldUser, { "a-release": { version: 1, status: "seen", step: 0 } }).step, 0);
});
