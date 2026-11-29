import { getProjectStage } from "./projectStage.js";
// Checklist de activación del Inicio. Lógica pura, sin React, para poder probarla con `node --test`.

export const EXAMPLE_KEY = "substation-40x30";
export const EXAMPLE_PREFIX = "Ejemplo ·";
export const FEW_PROJECTS = 2;
export const HIDE_KEY_PREFIX = "allectricity_activation_hidden:";

export const STEPS = [
  { id: "create", title: "Crea un proyecto", action: "Crear proyecto" },
  { id: "describe", title: "Describe la subestación", action: "Abrir el chat" },
  { id: "calculate", title: "Calcula", action: "Ir al resultado" },
  { id: "comply", title: "Llévalo a cumplir", action: "Cómo cumplir" },
  { id: "share", title: "Comparte el estudio", action: "Compartir estudio" },
];

export function isExampleProject(project) {
  if (!project) return false;
  if ((project.attachments || []).some((item) => item && item.kind === "example" && item.key === EXAMPLE_KEY)) return true;
  return String(project.name || "").startsWith(EXAMPLE_PREFIX);
}

// Etapa (1..5) de un proyecto: usa la máquina de estados única de `projectStage.js`.
const STAGE_PROGRESS = { sin_diseno: 1, con_diseno: 2, calculado: 3, no_cumple: 3, cumple_borrador: 4, publicado: 5 };
export function projectProgress(project) {
  return STAGE_PROGRESS[getProjectStage(project)] ?? 1;
}

// Devuelve los pasos con su estado, el paso actual y el proyecto al que apunta el botón.
// Los proyectos de ejemplo no cuentan: la activación es sobre el trabajo propio del usuario.
export function computeActivationChecklist(projects) {
  const own = (projects || []).filter((project) => !isExampleProject(project));
  let target = null;
  let best = 0;
  for (const project of own) { // la lista llega por fecha de actualización descendente: gana el más reciente en empate
    const progress = projectProgress(project);
    if (progress > best) { best = progress; target = project; }
  }
  const steps = STEPS.map((step, index) => ({ ...step, done: best > index }));
  const current = steps.find((step) => !step.done) || null;
  return {
    steps,
    current,
    target,
    ownCount: own.length,
    complete: current === null,
    // Solo cuentas con pocos proyectos propios; una cuenta con trayectoria no necesita el recorrido.
    eligible: own.length <= FEW_PROJECTS,
  };
}

export function shouldShowChecklist(checklist, hidden) {
  return Boolean(checklist) && checklist.eligible && !checklist.complete && !hidden;
}

export function readHidden(userId, storage = globalThis.localStorage) {
  try { return storage.getItem(HIDE_KEY_PREFIX + userId) === "1"; } catch { return false; }
}

export function writeHidden(userId, storage = globalThis.localStorage) {
  try { storage.setItem(HIDE_KEY_PREFIX + userId, "1"); } catch { /* sin almacenamiento: se vuelve a mostrar */ }
}
