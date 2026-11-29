// One concept of «supuesto» shared by Resumen, Resultado and the published study.
export const chipLabels = { claim: "Extraído", document: "Documento", user: "Confirmado", tool: "Calculado", assumption: "Supuesto", schema_default: "Predeterminado" };

// Worst origin first: a value nobody confirmed outranks one backed by a document or by the user.
const ORIGIN_RANK = { assumption: 5, schema_default: 4, claim: 3, document: 2, tool: 1, user: 0 };
export const originRank = (kind) => ORIGIN_RANK[kind] ?? 0;

// Provenance entries of a path and of everything below it («fault» covers «fault.current_a»).
export function entriesFor(provenance, path) {
  if (!provenance) return [];
  return Object.entries(provenance).filter(([key, source]) => source?.kind && (key === path || key.startsWith(`${path}.`))).map(([, source]) => source);
}

// The source that represents a row in the Resumen: the worst origin among its fields.
export function worstOrigin(provenance, path) {
  return entriesFor(provenance, path).reduce((worst, source) => (!worst || originRank(source.kind) > originRank(worst.kind) ? source : worst), null);
}

export const ASSUMED_KINDS = ["schema_default", "assumption"];

// Splits critical inputs into truly absent ones (they block the calculation) and assumed ones (provisional result).
export function splitCriticalInputs(snapshot, provenance, criticalPaths) {
  const value = (path) => path.split(".").reduce((v, key) => v?.[key], snapshot);
  const absent = []; const assumed = [];
  for (const path of criticalPaths) {
    const v = value(path);
    if (v == null || (Array.isArray(v) && !v.length)) { absent.push(path); continue; }
    if (provenance && Object.keys(provenance).length && (!provenance[path]?.kind || ASSUMED_KINDS.includes(provenance[path].kind))) assumed.push(path);
  }
  return { absent, assumed };
}
