// User-facing glossary: one place where internal names become engineering language.
export const fieldLabels = {
  name: "Nombre",
  soil_layers: "Capas de suelo",
  soil_measurements: "Mediciones de resistividad",
  geometry: "Malla",
  "geometry.length_m": "Largo (m)",
  "geometry.width_m": "Ancho (m)",
  "geometry.conductor_spacing_m": "Retícula (m)",
  "geometry.conductor_spacing_x_m": "Separación en X (m)",
  "geometry.conductor_spacing_y_m": "Separación en Y (m)",
  "geometry.conductors": "Conductores trazados",
  "geometry.rods": "Posición de varillas",
  "geometry.burial_depth_m": "Profundidad (m)",
  "geometry.rods_count": "Varillas",
  "geometry.rod_length_m": "Longitud de varilla (m)",
  "fault.current_a": "Corriente de falla (A)",
  "fault.clearing_time_s": "Tiempo de despeje (s)",
  "fault.surface_resistivity_ohm_m": "Resistividad capa superficial (Ω·m)",
  "fault.surface_thickness_m": "Espesor capa superficial (m)",
  "fault.body_weight_kg": "Peso corporal (kg)",
  "conductor.material_id": "Material del conductor",
  "conductor.cross_section_mm2": "Sección del conductor (mm²)",
  "conductor.joint_type": "Tipo de unión",
  "conductor.maximum_temperature_c": "Temperatura máxima (°C)",
  "conductor.thermal_duration_s": "Duración térmica t_c (s)",
  "conductor.ambient_temperature_c": "Temperatura ambiente (°C)",
};
const fieldValueLabels = {
  "conductor.material_id": {
    copper_annealed: "Cobre recocido",
    copper_hard_drawn: "Cobre comercial duro",
    copper_clad_40: "Acero revestido de cobre, 40 %",
    copper_clad_30: "Acero revestido de cobre, 30 %",
    copper_clad_rod_17: "Varilla de acero revestida de cobre, 17 %",
    copper_clad_rod_20: "Varilla de acero revestida de cobre, 20 %",
    aluminum_clad_steel: "Acero revestido de aluminio",
    steel_1020: "Acero 1020",
    stainless_clad_rod: "Varilla revestida de acero inoxidable",
    zinc_coated_steel_rod: "Varilla de acero galvanizado",
    stainless_304: "Acero inoxidable 304",
    copper: "Cobre",
    aluminium: "Aluminio",
    aluminum: "Aluminio",
    steel: "Acero",
  },
  "conductor.joint_type": {
    bolted: "Apernada",
    brazed: "Brasada o a presión",
    welded: "Soldada o exotérmica",
    other: "Otra",
    mechanical: "Mecánica",
    exothermic: "Exotérmica",
  },
};
export const fieldValueLabel = (path, value) => fieldValueLabels[path]?.[value] || value;
export const provenanceLabels = { claim: "Extraído de documentos", document: "Documento", user: "Confirmado por el usuario", tool: "Calculado", assumption: "Supuesto", schema_default: "Valor predeterminado" };
export const studyStatusLabels = { draft: "borrador", published: "publicado", revoked: "revocado" };
export const pdfStatusLabels = { none: "Sin generar", pending: "En cola", running: "Generando…", ready: "Listo", failed: "Falló" };

// Plain label for a field path; unknown paths lose their dots and underscores instead of leaking raw keys.
export const fieldLabel = (path) => (fieldLabels[path] || String(path).replace(/[._]/g, " ")).replace(/\s*\([^)]*\)\s*$/, "");

// What a provenance entry says in engineering language.
export function referenceText(reference) {
  const kind = provenanceLabels[reference?.kind];
  const note = reference?.note;
  const ref = reference?.ref;
  const looksInternal = typeof ref === "string" && /^[0-9a-f]{8}-|^[0-9a-f]{16,}$/i.test(ref);
  // A note that only repeats the origin («Confirmado por el usuario · Confirmado por el usuario») adds nothing.
  const parts = [kind || "Origen registrado", note, ref && !looksInternal ? ref : null].filter(Boolean);
  return parts.filter((part, index) => parts.findIndex((other) => String(other).trim().toLowerCase() === String(part).trim().toLowerCase()) === index).join(" · ");
}

export const designStatusLabels = { sin_diseno: "Sin diseño", borrador: "Borrador", no_cumple: "No cumple", cumple: "Cumple" };

// Cost lines of the topology optimizer's rate card, in the order the run form asks for them.
export const rateLabels = {
  "material.conductor.unspecified": "Conductor (material)",
  "material.rod.unspecified": "Varilla (material)",
  "excavation.trench": "Excavación de zanja",
  "installation.conductor": "Tendido de conductor",
  "installation.rod": "Hincado de varilla",
  "installation.connection": "Conexiones",
  "assumption.trench_width_m": "Ancho de zanja",
};

// --- One table of technical values in words (PR-64) -------------------------------------------------------
// Internal bookkeeping paths of a change (fit metadata, provenance) that say nothing to the user.
const hiddenChangePrefixes = ["soil_model.", "provenance", "metadata"];
export const isHiddenChange = (path) => hiddenChangePrefixes.some((prefix) => String(path).startsWith(prefix));
// Fields a change card shows: those with a plain label, not internal keys, and not lists that were empty and stay empty.
export const visibleChanges = (changes = []) => changes.filter((change) =>
  change?.path && !isHiddenChange(change.path) && !(Array.isArray(change.after) && !change.after.length && !change.before?.length));
// Where the user was working («Funciones usadas recientemente»); an unknown id never shows raw.
export const featureLabels = {
  workspace: "Espacio de trabajo", "knowledge-graph": "Grafo de conocimiento", files: "Archivos del proyecto",
  measurements: "Mediciones de resistividad", soil: "Modelo de suelo", safety: "Parámetros eléctricos",
  plan: "Plano de puesta a tierra", artifact: "Diseño de puesta a tierra", materials: "Materiales y presupuesto",
  results: "Resultados de seguridad", study: "Estudio público",
};
export const featureLabel = (key) => featureLabels[key] || "Sección del proyecto";

// Optimizer errors that reach the screen with internal codes: a sentence with an action, the code kept as detail.
const optimizerCodeMessages = {
  normative_profile_not_selected: "Falta elegir un perfil normativo revisado. Elígelo en Restricciones de optimización.",
  mandatory_safety_profile_not_selected: "El perfil elegido no define criterios obligatorios de contacto y paso. Elige otro perfil en Restricciones de optimización.",
  jurisdiction_profile_mismatch: "La jurisdicción del perfil no coincide con el país del proyecto. Elige un perfil de ese país en Restricciones de optimización.",
};
const optimizerPatterns = [
  [/Every optimized variable must have an applicable approved discrete domain/i, "Alguna variable a optimizar no tiene opciones aprobadas en el catálogo. Revisa el catálogo de materiales o quita esa variable."],
  [/outside the resolved OP-05 candidate set/i, "Las cantidades usan opciones que el perfil normativo no admite. Revisa el catálogo y vuelve a intentar."],
  [/No resolved catalog option uses the requested cost currency/i, "Ninguna opción del catálogo está en la moneda de los precios. Cambia la moneda o carga precios en esa moneda."],
  [/rate card leaves cost lines unpriced/i, "Faltan precios unitarios. Complétalos en la tabla de precios o marca «No conozco los precios»."],
  [/artifact geometry must define the site length and width/i, "El diseño no tiene largo y ancho del sitio. Defínelos en Parámetros y vuelve a intentar."],
  [/supports version 1\.0 artifacts with one grid geometry/i, "El optimizador solo funciona con un diseño de una malla. Simplifica el diseño y vuelve a intentar."],
  [/rod_length_m is not a supported base parameter/i, "El largo de varilla no se puede optimizar en este diseño."],
  [/This alternative carries no geometry/i, "Esta alternativa no trae geometría para aplicar."],
];
const internalLooking = /OP-0\d|\b[a-z]+(?:_[a-z0-9]+)+\b/;

/** `{ message, detail }`: Spanish sentence with an action, plus the technical text (null when there is none). */
export function optimizerError(raw) {
  const text = String(raw || "").trim();
  if (!text) return { message: "", detail: null };
  const codes = Object.keys(optimizerCodeMessages).filter((code) => text.includes(code));
  if (codes.length) return { message: codes.map((code) => optimizerCodeMessages[code]).join(" "), detail: text };
  if (/^OP-05 context is blocked:/i.test(text)) {
    return { message: "El contexto normativo todavía no permite optimizar. Revisa el perfil normativo en Restricciones de optimización.", detail: text };
  }
  const known = optimizerPatterns.find(([pattern]) => pattern.test(text));
  if (known) return { message: known[1], detail: text };
  if (internalLooking.test(text)) return { message: "No se pudo completar la optimización. Revisa las restricciones y vuelve a intentar; el detalle técnico está abajo.", detail: text };
  return { message: text, detail: null };
}
