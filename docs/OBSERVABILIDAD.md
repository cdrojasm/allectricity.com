# Observabilidad

## Reparto de roles

| Herramienta | Para qué | No para |
|---|---|---|
| **Phoenix** (ya en el stack, puerto 6006) | Trazas de LLM y del agente: prompts, llamadas a modelos, herramientas, tokens y costo | Analítica de producto, errores del navegador |
| **PostHog** | Errores (frontend y backend), grabación de sesiones (session replay), analítica de producto (embudos, uso de funciones) | Contenido de las llamadas al LLM |

Una traza del agente vive en Phoenix; si hace falta cruzarla con una sesión, se usa el id interno del proyecto o del job, nunca texto.

## Reglas de privacidad

- **Sin datos personales:** no se envían nombres, correos, teléfonos ni direcciones. Identificar solo con ids internos (usuario, organización, proyecto).
- **Sin contenido de documentos** en eventos, errores ni replay: ni texto extraído, ni mediciones, ni planos, ni mensajes del chat. En el replay, enmascarar todo el texto y los campos de entrada por defecto y bloquear las vistas con documentos y el chat.
- Los eventos llevan ids y contadores (qué función, cuánto tardó), no valores del diseño.
- Los errores se limpian de URLs con tokens y de cuerpos de petición antes de enviarse.
- La clave pública del proyecto (`phc_`, frontend) solo permite enviar eventos; la clave de backend no se publica ni se commitea.
- Todo apagado por defecto: sin `POSTHOG_ENABLED=true` y sin clave, no se envía nada.

## Estado

- **PostHog Cloud** (nivel gratuito): se crea el proyecto en https://us.posthog.com (o eu.posthog.com si se prefiere región UE) y se copia la clave `phc_...`.
- Variables en `config/.env.example`. Backend: `POSTHOG_ENABLED=true`, `POSTHOG_API_KEY`, `POSTHOG_HOST`. Frontend (se fijan al construir): `VITE_POSTHOG_KEY`, `VITE_POSTHOG_HOST`. En Railway van como variables del servicio (el frontend las recibe como build args).
- El host del frontend y el del backend deben ser el mismo (`https://us.i.posthog.com` o `https://eu.i.posthog.com`).
- Se probó un PostHog autoalojado local y se descartó: ~42 contenedores y ~8 GB de RAM. Si algún día se quiere, el hobby oficial de PostHog es el punto de partida.
- Antes de activar replay con usuarios reales, revisar la política de privacidad y el aviso de grabación de sesiones.
