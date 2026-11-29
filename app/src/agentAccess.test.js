import test from "node:test";
import assert from "node:assert/strict";
import { blockedCopy, isAgentBlocked, readWelcomeSeen, shouldShowWelcomeChoice, writeWelcomeSeen } from "./agentAccess.js";

const blocked = { allowed: false, reason: "budget_required" };
const example = { id: "e", name: "Ejemplo · Subestación 40 × 30 m", attachments: [{ kind: "example", key: "substation-40x30" }] };
const own = { id: "p", name: "Mi subestación", attachments: [] };
const memory = () => { const data = {}; return { getItem: (k) => data[k] ?? null, setItem: (k, v) => { data[k] = v; } }; };

test("only a blocked agent counts as blocked (unknown state never blocks the UI)", () => {
  assert.equal(isAgentBlocked(null), false);
  assert.equal(isAgentBlocked({ allowed: true, reason: null }), false);
  assert.equal(isAgentBlocked(blocked), true);
});

test("the three-path screen is for a truly new account: no budget, no own projects, not seen", () => {
  assert.equal(shouldShowWelcomeChoice({ access: blocked, projects: [], seen: false }), true);
  assert.equal(shouldShowWelcomeChoice({ access: blocked, projects: [example], seen: false }), true, "the example does not count");
  assert.equal(shouldShowWelcomeChoice({ access: blocked, projects: [own], seen: false }), false, "has prior interactions");
  assert.equal(shouldShowWelcomeChoice({ access: blocked, projects: [], seen: true }), false, "only once");
  assert.equal(shouldShowWelcomeChoice({ access: { allowed: true }, projects: [], seen: false }), false, "has access");
  assert.equal(shouldShowWelcomeChoice({ access: { allowed: false, reason: "budget_exhausted" }, projects: [], seen: false }), false, "an exhausted budget is not a new account");
  assert.equal(shouldShowWelcomeChoice({ access: null, projects: [], seen: false }), false);
});

test("seen flag is remembered per user", () => {
  const storage = memory();
  assert.equal(readWelcomeSeen("u1", storage), false);
  writeWelcomeSeen("u1", storage);
  assert.equal(readWelcomeSeen("u1", storage), true);
  assert.equal(readWelcomeSeen("u2", storage), false);
});

test("the wall copy depends on why the agent is blocked", () => {
  assert.match(blockedCopy(blocked).title, /plan o un código/);
  assert.match(blockedCopy({ allowed: false, reason: "budget_exhausted" }).title, /se agotó/);
});
