// Acceso al agente (PR-65). El backend decide (Budgets.llm_block) y lo expone en GET /api/v1/billing/subscription como
// `agent_access`; aquí solo se decide QUÉ mostrar con ese dato:
//   - la pantalla de tres caminos, una sola vez, a la cuenta realmente nueva (sin bolsa, sin proyectos propios);
//   - el muro contextual en el chat, siempre que el agente esté bloqueado.
import { isExampleProject } from "./activationChecklist.js";

export const WELCOME_KEY_PREFIX = "allectricity_welcome_choice:";

export const isAgentBlocked = (access) => Boolean(access) && access.allowed === false;

/** Cuenta nueva: sin bolsa de tokens (budget_required) y sin proyectos propios (el de ejemplo no cuenta). */
export function shouldShowWelcomeChoice({ access, projects, seen }) {
  if (seen || !isAgentBlocked(access) || access.reason !== "budget_required") return false;
  return (projects || []).filter((project) => !isExampleProject(project)).length === 0;
}

export function readWelcomeSeen(userId, storage = globalThis.localStorage) {
  try { return storage.getItem(WELCOME_KEY_PREFIX + userId) === "1"; } catch { return false; }
}

export function writeWelcomeSeen(userId, storage = globalThis.localStorage) {
  try { storage.setItem(WELCOME_KEY_PREFIX + userId, "1"); } catch { /* sin almacenamiento: se vuelve a mostrar */ }
}

/** Texto del muro en el chat según el motivo del bloqueo. */
export function blockedCopy(access) {
  if (access?.reason === "budget_exhausted") {
    return {
      title: "Tu bolsa de tokens se agotó",
      body: "Mejora tu plan o espera la recarga mensual para seguir con el agente. Tus datos y versiones siguen guardados.",
    };
  }
  return {
    title: "El agente requiere un plan o un código de licencia",
    body: "Mientras tanto puedes dibujar el plano y calcular a mano: el cálculo es gratis.",
  };
}
