// Product analytics, error tracking and session replay (self-hosted PostHog).
// Everything is a no-op unless VITE_POSTHOG_KEY is set, so dev and tests never send anything.
import posthog from "posthog-js";

const env = (typeof import.meta !== "undefined" && import.meta.env) || {};
let active = false;

function doNotTrack() {
  if (typeof navigator === "undefined") return false;
  const value = navigator.doNotTrack || (typeof window !== "undefined" && window.doNotTrack) || navigator.msDoNotTrack;
  return value === "1" || value === "yes";
}

export function initObservability() {
  const key = env.VITE_POSTHOG_KEY;
  const host = env.VITE_POSTHOG_HOST;  // no default: never fall back to PostHog Cloud
  if (active || !key || !host || typeof window === "undefined" || doNotTrack()) return false;
  try {
    posthog.init(key, {
      api_host: host,
      defaults: "2025-05-24",
      respect_dnt: true,
      person_profiles: "identified_only",
      capture_pageview: true,
      capture_exceptions: true,
      // No click/input autocapture: the app handles engineering data and documents.
      autocapture: false,
      session_recording: {
        maskAllInputs: true,
        maskTextSelector: "*",
        blockSelector: "[data-ph-block]",
        recordCrossOriginIframes: false,
      },
      mask_all_text: true,
      mask_all_element_attributes: true,
    });
    active = true;
  } catch {
    active = false;
  }
  return active;
}

export const isObservabilityActive = () => active;

// Internal id and role only: never email or name.
export function identifyUser({ id, role } = {}) {
  if (!active || !id) return;
  try { posthog.identify(String(id), role ? { role: String(role) } : undefined); } catch { /* ignore */ }
}

export function resetUser() {
  if (!active) return;
  try { posthog.reset(); } catch { /* ignore */ }
}

export function captureEvent(name, props) {
  if (!active || !name) return;
  try { posthog.capture(name, props); } catch { /* ignore */ }
}

export function captureError(err, ctx) {
  if (!active) return;
  try { posthog.captureException(err instanceof Error ? err : new Error(String(err)), ctx); } catch { /* ignore */ }
}
