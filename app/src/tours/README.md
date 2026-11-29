# Tours guiados

Cada archivo `*.json` de esta carpeta es un tour. `index.js` los registra solo (no hay lista que editar) y el `TourProvider` (`app/src/components/TourProvider.jsx`) decide cuál mostrar.

## Convención por release

Una feature visible para el usuario añade o actualiza un tour **en el mismo PR**.

```json
{
  "id": "2026-12-matherra",        // = nombre del archivo; minúsculas, dígitos, . _ -
  "version": 1,                    // súbela para volver a mostrar el tour a quien ya lo vio
  "kind": "release",               // "onboarding" (por defecto) | "release"
  "audience": "existing_user",     // new_user | existing_user | everyone | role:designer
  "since_release": "2026-12",      // obligatorio en release; ordena la cola
  "title": "Matherra en el plano", // obligatorio en release: aparece en «Novedad · …» del menú ?
  "summary": "Una frase.",         // opcional: se ve al pasar el cursor sobre la novedad
  "steps": [                       // de 1 a 5 paradas
    {"anchor": "[data-tour='matherra-tab']", "title": "…", "body": "…"}
  ]
}
```

- **Ancla:** en el componente pon `data-tour="matherra-tab"` (un atributo, sin tocar nada más) y en el JSON `"[data-tour='matherra-tab']"`. Nunca por clase CSS: cambia. El nombre va en minúsculas y guiones y debe aparecer como texto literal en `app/src` (también vale `data-tour={cond ? "nombre" : undefined}`).
- **Colocación:** el globo va debajo o encima del control; si tapa algo importante, añade `"placement": "right"` a la parada para ponerlo al lado.
- **Disparo:** la parada se muestra cuando su ancla aparece en pantalla (un evento), nunca por tiempo. Si la ancla no está, el tour espera; al llegar a esa pantalla continúa, incluso en otra sesión. Hacer clic en el control resaltado cuenta como haber visto la parada.
- **Cola:** un tour a la vez; primero uno ya empezado, luego `onboarding`, luego `release` por `since_release`, con **máximo un tour de release por sesión**.
- **Audiencia:** `new_user` es una cuenta creada hace 14 días o menos; `existing_user`, el resto.
- **Estado:** `GET/PUT /api/v1/me/tours`. Guarda por usuario `tour_id`, `version`, `status` (`seen`, `completed`, `dismissed`) y `step`. `seen` + `step` es la última parada alcanzada; `completed`/`dismissed` + `step` dice dónde terminó o abandonó (las métricas por parada salen de ahí).
- **Relanzar y novedades:** el icono `?` del riel tiene «Repetir el recorrido» para los tours `onboarding` y una entrada «Novedad · título» por cada tour `release` (la más reciente primero). Esa lista es «Qué hay de nuevo»: no hay que mantener otra página.

## Test de anclas (CI)

`npm run build` (y por tanto `make frontend-build` y el job `frontend` de CI) corre antes `scripts/check-tours.mjs` y `node --test src/tours/*.test.mjs`. Fallan si un tour no cumple este esquema o si un `anchor` no aparece en `app/src`. Para correrlo solo: `npm --prefix app run check:tours`.
