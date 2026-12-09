# Backlog propuesto — optimización de costos y migración AWS

> Propuesta nacida de la revisión de diciembre de 2026. Son iniciativas por evaluar; no implica que AWS ya esté seleccionado ni que se haya iniciado la migración. Objetivo: costo cercano a cero cuando no haya usuarios, conservando una ruta clara para escalar.

## Decisión de destino

- Frontend estático en S3 + CloudFront.
- API FastAPI adaptada a AWS Lambda detrás de API Gateway.
- SQS para trabajos asíncronos; Lambda para tareas compatibles con sus límites; Fargate bajo demanda como escape para trabajos largos/pesados.
- S3 reemplaza MinIO. Textract se evalúa como OCR administrado y GuardDuty Malware Protection for S3 para archivos en cuarentena.
- Apagar el Phoenix autoalojado. Sustituir la gestión de prompts por una interfaz propia y guardar versiones/publicación en almacenamiento AWS.
- PostHog Cloud para analítica de producto, sin tratarlo como sustituto de Phoenix para trazas de LLM.
- Mantener PostgreSQL como fuente de verdad inicialmente. Evaluar su costo en reposo antes de escoger el servicio administrado.
- Decisión acordada 7 dic 2026: `scale-to-zero` para producción; se acepta el despertar típico de Aurora de ~15 segundos y posibles cold starts de Lambda para bajar el costo en reposo. El perfil `warm` queda como alternativa si la experiencia medida lo exige.
- Pausar Neo4j como servicio de producción: migrar las operaciones del repositorio de conocimiento a tablas relacionales de PostgreSQL. El modelo conceptual de entidades, afirmaciones y relaciones sigue existiendo; lo que se elimina es el servidor de grafo.
- Archivar telemetría de LLM en S3 y consultarla con Athena; levantar Phoenix temporalmente solo para investigaciones que se beneficien de su interfaz.

## Backlog priorizado

| ID | Prioridad | Estado | Trabajo | Criterio de salida |
|---|---|---|---|---|
| AWS-01 | P0 | Parcial, medido Railway 7 dic 2026 | Línea base disponible para costo actual, memoria y volúmenes persistentes. Falta volumen de archivos/páginas y ejecuciones/duración por cola para modelar actividad. | Estimación por escenario y presupuesto mensual con cero usuarios, uso bajo y uso esperado; alarmas y límite de gasto configurados. |
| AWS-02 | P0 | Propuesto | Modelo de datos relacional para el grafo de conocimiento: runs, claims, evidence, entities, questions y decisions; preservar claves idempotentes, procedencia, estados, conflictos y revisiones. | Pruebas de paridad funcional para lecturas/escrituras actuales y consultas representativas; plan de exportación y reconciliación desde Neo4j. |
| AWS-03 | P0 | Propuesto | Adaptador PostgreSQL para `KnowledgeGraphRepository` y migraciones de esquema. Mantener API de aplicación para que la UI y los casos de uso no dependan del motor. | Datos migrados y reconciliados; endpoints de extracción, revisión y mapa de entidades operan sin Neo4j. |
| AWS-04 | P0 | Decidido: `scale-to-zero` | Usar Aurora PostgreSQL Serverless v2 con auto-pausa a 0 ACU, reintentos de conexión y timeouts superiores al tiempo típico de despertar; mantener perfil warm como alternativa si staging muestra latencia inaceptable. | Reanudación y p95 medidos en staging; costo mensual de reposo confirmado con AWS Pricing Calculator. |
| AWS-05 | P1 | Propuesto | Sustituir Phoenix para prompts por catálogo propio con versiones inmutables, etiqueta `staging`/`production`, selección de modelo y parámetros permitidos, historial y rollback. | Los agentes leen una versión publicada con caché/fallback; cambios auditables desde interfaz autenticada. |
| AWS-06 | P1 | Propuesto | Desacoplar trazas de LLM del servidor Phoenix: exportar OpenTelemetry/OTLP con datos minimizados a S3, particionar por fecha/servicio y consultar índices/archivos con Athena. | Se puede localizar una ejecución por trace ID y revisar tokens, modelo, duración, errores y costo sin mantener Phoenix encendido. Retención definida. |
| AWS-07 | P1 | Propuesto | Crear procedimiento de Phoenix temporal: levantar una instancia aislada para una sesión de investigación, importar/reproducir trazas seleccionadas si la versión lo soporta y apagarla al terminar. | Procedimiento validado; datos transaccionales no se mezclan con tablas de Phoenix. |
| AWS-08 | P1 | Propuesto | Instrumentar PostHog Cloud para analítica de producto, con eventos permitidos y política de privacidad; no enviar documentos, prompts completos ni datos personales. | Embudos y uso de funciones disponibles; costo bajo límites del plan y eventos revisados. |
| AWS-09 | P1 | Propuesto | Sustituir MinIO por S3: buckets privados, URLs prefirmadas, cuarentena, ciclo de vida y migración verificable de objetos. | Carga/descarga desde navegador y recuperación de archivos verificadas en staging. |
| AWS-10 | P1 | Propuesto | Evaluar Textract con documentos representativos frente al OCR actual, incluyendo escaneos, tablas, español, páginas difíciles y necesidad de revisión humana. | Precisión/cobertura y costo por página medidos; mantener adaptador OCR para cambiar proveedor. |
| AWS-11 | P1 | Propuesto | Integrar GuardDuty Malware Protection for S3 en cuarentena y bloquear procesamiento/publicación hasta resultado limpio. | Pruebas de archivo limpio, malware de prueba, error, demora y reintento; costo estimado por GB/objetos. |
| AWS-12 | P1 | Propuesto | Probar solver y optimizer en Lambda empaquetados como imagen de contenedor, con invocación asíncrona por SQS, estado/resultados persistidos y límites controlados. | Benchmark de problemas pequeños, típicos y máximos; casos que superen límites se enrutan a Fargate bajo demanda. |
| AWS-13 | P1 | Propuesto | Migrar Celery a SQS + Lambda/Fargate por tipo de trabajo y EventBridge Scheduler para tareas periódicas; definir idempotencia, DLQ y reintentos. | Cada cola actual tiene destino y políticas de reintento; no hay workers ociosos encendidos. |
| AWS-14 | P2 | Propuesto | Desplegar frontend S3/CloudFront, API Lambda/API Gateway y recursos con infraestructura como código en una cuenta/región de staging. | Pipeline repetible, logs/alertas/secretos configurados y costo de staging controlado. |
| AWS-15 | P2 | Propuesto | Migrar datos y tráfico gradualmente, comparar resultados con Railway y documentar rollback. | Flujos críticos conciliados; ventana de observación completada antes de apagar Railway. |
| AWS-16 | P2 | Propuesto | Retirar recursos Railway y Neo4j/Phoenix autoalojados tras validar respaldos y restauración. | Sin dependencias activas; respaldo archivado y runbook de recuperación probado. |
| AWS-17 | P2 | Opcional | Si las métricas de experiencia no cumplen, presupuestar y probar perfil `warm`: Lambda Provisioned Concurrency para el API y Aurora PostgreSQL sin auto-pausa. Definir límites de concurrencia, escalado y monitoreo de p95. | Comparación de p95 y costo fijo contra `scale-to-zero`; product owner decide si el ahorro de latencia compensa. |

## Sobre prescindir de Neo4j

Sí, se puede prescindir del **servicio Neo4j por ahora**, pero no simplemente apagándolo: el código actual usa `Neo4jKnowledgeGraph` para guardar y consultar runs, afirmaciones, evidencia, entidades, preguntas y decisiones de revisión; además, el API comprueba disponibilidad del grafo. Hay que migrar esas operaciones y los datos.

PostgreSQL puede representar esto con tablas relacionales y claves foráneas. Las relaciones entre entidades serían filas, y las consultas de revisión y procedencia se resolverían con joins e índices. Para el alcance actual —lecturas por proyecto, claims, evidencias, estado de revisión y mapa acotado— es una opción razonable. No elimina el concepto de grafo del dominio; elimina la base separada. Si más adelante aparecen consultas de recorridos profundos o el volumen/performance lo justifica, se puede reconsiderar un motor de grafo con evidencia de uso.

También se puede compartir la instancia PostgreSQL con el resto de la app, usando esquema/tablas propios, límites de conexión y respaldos coherentes. Compartir instancia no significa que Phoenix deba usar esa base: Phoenix se apaga y sus trazas se archivan en S3.

## Resultado esperado

Con cero usuarios y cero trabajos, frontend/compute, colas, OCR y escaneo deberían tener costo variable muy bajo. El costo residual lo fijarán principalmente PostgreSQL, almacenamiento/respaldos, logs, transferencia, dominio y los servicios de seguridad habilitados. La meta de costo mensual debe cerrarse en AWS Pricing Calculator con región y métricas de AWS-01; no asumir costo cero ni comprometer una cifra antes de esa medición.

## Línea base observada en Railway (7 dic 2026)

Lectura de solo consulta de `terra-piloto` / `production` mediante Railway CLI:

- Consumo de proyecto del ciclo actual al momento de consulta: **US$26.89** (ciclo 10 nov–10 dic, todavía incompleto). Run rate lineal usando 27 de 30 días: **~US$29.90/ciclo**; es una extrapolación, no la proyección oficial de Railway.
- El workspace reporta US$27.85 acumulados y US$31.86 estimados para el ciclo, pero incluye otros proyectos; para esta app usar la cifra del proyecto, no la del workspace.
- Los tres cargos principales del proyecto son ClamAV **US$7.32**, Neo4j **US$4.19** y Phoenix **US$3.55** acumulados; juntos son aproximadamente **56%** del consumo observado.
- Los 15 servicios y las 2 bases de datos aparecen online. La métrica consultada no mostró solicitudes HTTP agregadas para el API; no permite concluir cero requests porque la salida solo devolvió deployments. El CPU registrado es muy bajo en todos los procesos; el consumo persistente de memoria es el costo que más conviene quitar.
- Uso de memoria actual aproximado al consultar: ClamAV **1,072 MiB**, Neo4j **670 MiB**, Phoenix **575 MiB**, Postgres **71 MiB**, MinIO **160 MiB**, API **251 MiB**. Promedios de 30 días disponibles para Postgres: **51 MiB**; Phoenix: **366 MiB** (pico ~1,197 MiB). Son métricas del runtime, no tamaños para dimensionar directamente Lambda.
- Volúmenes observados: MinIO **653 MB**, Redis **338 MB**, Postgres **232 MB**, Neo4j **93 MB**, Phoenix **96 MB**; total aproximado **1.41 GB**. Los datos principales de Postgres son pequeños y el grafo ocupa menos de 100 MB, lo cual hace razonable evaluar consolidarlo en PostgreSQL.
- Limitación: Railway devolvió el costo acumulado del ciclo actual, pero no el desglose de tareas/páginas ni una cifra utilizable de solicitudes HTTP. Estimar Textract/GuardDuty y Lambda requiere esos volúmenes.

### Implicación inicial para AWS con cero usuarios

El costo actual no viene de cómputo ocupado; viene de tener contenedores y memoria residentes aunque casi no trabajen. Al pasar API y trabajos a escala cero, los cargos de compute pueden acercarse a cero cuando no haya invocaciones. Aurora PostgreSQL Serverless v2 permite auto-pausa a 0 ACU en versiones compatibles, y no cobra capacidad de instancia mientras está pausada; sí cobra almacenamiento y componentes asociados. La app debe tolerar el despertar de la base, típicamente alrededor de 15 segundos, y sus conexiones Lambda deben reintentar. [Auto-pausa Aurora](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-serverless-v2-auto-pause.html)

Con los **232 MB** actuales de Postgres y **653 MB** de objetos, el orden de magnitud esperado para un entorno sin tráfico sería **unos pocos dólares a la decena baja de dólares al mes**, principalmente almacenamiento, respaldos, logs y dominio; la cifra exacta depende de región, retención y opciones de disponibilidad. No se incluye transferencia relevante ni procesamiento OCR/antivirus porque se supone cero actividad. Este rango es una estimación inicial, no una cotización. Mantener alta disponibilidad, logs extensos o un mínimo de capacidad encendido cambia sustancialmente la cifra.

### Requisito de latencia: decisión pendiente

No se puede garantizar una experiencia completamente caliente si API y base de datos escalan ambas a cero. Lambda on-demand puede tener cold starts (la duración varía por runtime, tamaño del paquete e inicialización); Provisioned Concurrency mantiene entornos inicializados para el nivel configurado y reduce mucho ese riesgo, pero cuesta mientras está provisionado y el tráfico por encima del nivel puede volver a cold start. [Provisioned Concurrency](https://docs.aws.amazon.com/lambda/latest/dg/provisioned-concurrency.html)

Aurora Serverless v2 auto-pausado suele tardar unos **15 segundos** en reanudarse (y puede tardar más tras pausas largas). Para eliminar esa espera hay que mantener capacidad de base activa, lo cual contradice el objetivo de cero costo ocioso. [Reanudación de Aurora](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-serverless-v2-auto-pause.html)

La decisión del usuario es aceptar el despertar para iniciar barato: perfil **scale-to-zero**. Se configurarán reintentos de conexión, timeouts adecuados y una interfaz de carga. Si p95 o comentarios de usuarios muestran una demora inaceptable, AWS-17 permite evaluar el perfil warm por separado. No se presenta el perfil scale-to-zero como latencia constante ni como garantía de respuesta instantánea.
