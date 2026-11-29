// Pure rules of the guided tours (no React, no DOM): which tour a user is offered and whether a tour file is valid.
// The same module is used by the TourProvider, by the node tests and by scripts/check-tours.mjs (runs in `npm run build`).

export const NEW_USER_DAYS = 14;
export const MAX_STEPS = 5;
export const TOUR_ID = /^[a-z0-9][a-z0-9._-]{0,63}$/;
const ANCHOR = /^\[data-tour=(['"])([a-z0-9][a-z0-9-]*)\1\]$/;
const AUDIENCES = new Set(["new_user", "existing_user", "everyone"]);
const KINDS = new Set(["onboarding", "release"]);

export const kindOf = (tour) => tour.kind || "onboarding";

/** `[data-tour='x']` -> `x`, or null when the selector does not follow the convention. */
export const anchorName = (selector) => ANCHOR.exec(selector || "")?.[2] ?? null;

export function validateTour(tour, fileName = "") {
  const errors = [];
  const fail = (message) => errors.push(message);
  if (!tour || typeof tour !== "object") return ["no es un objeto JSON"];
  if (!TOUR_ID.test(tour.id || "")) fail(`id inválido: ${JSON.stringify(tour.id)}`);
  if (fileName && tour.id !== fileName.replace(/\.json$/, "")) fail(`el id (${tour.id}) debe coincidir con el nombre del archivo (${fileName})`);
  if (!Number.isInteger(tour.version) || tour.version < 1) fail("version debe ser un entero >= 1");
  if (tour.kind !== undefined && !KINDS.has(tour.kind)) fail(`kind debe ser onboarding o release, no ${tour.kind}`);
  const audience = tour.audience;
  if (!(AUDIENCES.has(audience) || /^role:[a-z_]+$/.test(audience || ""))) fail(`audience inválida: ${JSON.stringify(audience)}`);
  if (kindOf(tour) === "release" && !tour.since_release) fail("un tour de release requiere since_release (p. ej. 2026-12)");
  if (kindOf(tour) === "release" && !String(tour.title || "").trim()) fail("un tour de release requiere title (se muestra en «Novedad · …»)");
  if (!Array.isArray(tour.steps) || !tour.steps.length || tour.steps.length > MAX_STEPS) fail(`steps debe tener de 1 a ${MAX_STEPS} paradas`);
  (Array.isArray(tour.steps) ? tour.steps : []).forEach((step, index) => {
    if (!anchorName(step?.anchor)) fail(`parada ${index + 1}: anchor debe ser [data-tour='nombre'] (minúsculas y guiones)`);
    if (!String(step?.title || "").trim()) fail(`parada ${index + 1}: falta title`);
    if (!String(step?.body || "").trim()) fail(`parada ${index + 1}: falta body`);
  });
  return errors;
}

export function isNewUser(user, nowSec) {
  const created = Number(user?.created_at);
  return Number.isFinite(created) && created > 0 && nowSec - created <= NEW_USER_DAYS * 86400;
}

export function audienceMatches(tour, user, nowSec) {
  if (tour.audience === "everyone") return true;
  if (tour.audience === "new_user") return isNewUser(user, nowSec);
  if (tour.audience === "existing_user") return !isNewUser(user, nowSec);
  if (tour.audience?.startsWith("role:")) return (user?.roles || []).includes(tour.audience.slice(5));
  return false;
}

/** Where the tour resumes for this user, or null when it must not be offered (already finished or dismissed this version). */
export function resumeStep(tour, row) {
  if (!row || row.version < tour.version) return 0;
  if (row.status !== "seen") return null;
  return Math.min(Math.max(row.step, 0), tour.steps.length - 1);
}

/**
 * The one tour to offer now: a tour already under way first, then onboarding, then release tours by `since_release`.
 * At most one release tour per session (`releaseShown`), so an upgrade never buries the user in balloons.
 */
export function pickTour({ tours, user, progress, releaseShown = false, nowSec = Date.now() / 1000 }) {
  const rank = (tour) => [kindOf(tour) === "onboarding" ? 0 : 1, tour.since_release || "", tour.id];
  const compare = (a, b) => { const x = rank(a), y = rank(b); return x < y ? -1 : x > y ? 1 : 0; };
  const candidates = [];
  for (const tour of tours) {
    if (kindOf(tour) === "release" && releaseShown) continue;
    if (!audienceMatches(tour, user, nowSec)) continue;
    const step = resumeStep(tour, progress[tour.id]);
    if (step !== null) candidates.push({ tour, step, resumed: Boolean(progress[tour.id]) && step > 0 });
  }
  candidates.sort((a, b) => (b.resumed - a.resumed) || compare(a.tour, b.tour));
  return candidates[0] ? { tour: candidates[0].tour, step: candidates[0].step } : null;
}
