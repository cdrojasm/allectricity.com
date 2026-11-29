// Máquina de estados del proyecto y «siguiente mejor acción» (PR-59; base de PR-60 y PR-66).
// Módulo puro: sin React ni red. Interfaz estable, exportada por nombre.
//
// Mapeo desde `project.design_status` (lo calcula `design_status()` en
// backend/.../artifact_routes.py y viaja en GET /api/v1/projects[/id]):
//   state "sin_diseno"                      -> sin_diseno
//   state "borrador"                        -> con_diseno (hay diseño sin veredicto vigente:
//                                              nunca calculado o calculado y ya desactualizado)
//                                              o calculado, si `calculated` es true (ver abajo)
//   state "no_cumple"                       -> no_cumple
//   state "cumple"                          -> cumple_borrador
//   state "cumple" + published (estudio)    -> publicado
// Notas:
//  - El backend colapsa «sin calcular», «desactualizado» y «no concluyente» en "borrador".
//    Por eso `calculado` (hay un cálculo vigente pero sin veredicto) solo se alcanza si el
//    backend agrega `design_status.calculated: true`; mientras no lo haga, ese caso es con_diseno.
//  - `publicado` exige además veredicto "cumple": si hay estudio publicado pero el diseño cambió
//    o ya no cumple, la acción útil sigue siendo la del estado real (calcular / hacer que cumpla).
//  - Sin `design_status` (proyecto recién creado o aún cargando) se asume sin_diseno.

export const PROJECT_STAGES = ["sin_diseno", "con_diseno", "calculado", "no_cumple", "cumple_borrador", "publicado"];

export function getProjectStage(project) {
  const status = project?.design_status ?? project;
  const state = status?.state;
  if (state === "cumple") return status.published ? "publicado" : "cumple_borrador";
  if (state === "no_cumple") return "no_cumple";
  if (state === "borrador") return status.calculated ? "calculado" : "con_diseno";
  return "sin_diseno";
}

// `target` le dice a la interfaz adónde ir: focus_chat | results | study. Los ids son estables
// para que tours y métricas (PR-66, PR-69) los referencien.
const ACTIONS = {
  sin_diseno: { id: "describe_substation", label: "Describe tu subestación", hint: "Cuéntale al agente qué quieres proteger o adjunta tus documentos.", target: "focus_chat" },
  con_diseno: { id: "calculate_now", label: "Calcular ahora", hint: "Ya hay un diseño: calcula para saber si cumple la norma.", target: "results" },
  calculado: { id: "review_result", label: "Revisar el resultado", hint: "Hay un cálculo vigente sin veredicto concluyente: revisa qué falta.", target: "results" },
  no_cumple: { id: "make_it_comply", label: "Cómo hacer que cumpla", hint: "Te mostramos tres caminos para corregir el diseño.", target: "results" },
  cumple_borrador: { id: "share_study", label: "Compartir estudio", hint: "El diseño cumple: arma el estudio y compártelo con tu cliente.", target: "study" },
  publicado: { id: "view_study", label: "Ver estudio publicado", hint: "Tu estudio ya está publicado; revisa o actualiza el enlace.", target: "study" },
};

export function nextAction(stage) {
  return { ...(ACTIONS[stage] ?? ACTIONS.sin_diseno) };
}
