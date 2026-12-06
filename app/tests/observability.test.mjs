import { test } from "node:test";
import assert from "node:assert/strict";
import { initObservability, identifyUser, resetUser, captureEvent, captureError, isObservabilityActive } from "../src/observability.js";

test("observability is a total no-op without VITE_POSTHOG_KEY", () => {
  assert.equal(initObservability(), false);
  assert.equal(isObservabilityActive(), false);
  identifyUser({ id: "u1", role: "designer" });
  resetUser();
  captureEvent("x", { a: 1 });
  captureError(new Error("boom"), {});
});
