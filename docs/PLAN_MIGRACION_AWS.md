# Plan ultraespecífico — migración AWS compatible con desarrollo local

**Estado:** plan de trabajo, sin cambios de infraestructura aplicados.
**Meta:** mover producción a AWS con costo cercano a cero en reposo, conservar `make local-up` con Docker Compose y mantener los servicios locales como adaptadores alternativos.
**Presupuesto de referencia:** [PRESUPUESTO_AWS.md](PRESUPUESTO_AWS.md).
**Backlog de arquitectura:** [BACKLOG_OPTIMIZACION_AWS.md](BACKLOG_OPTIMIZACION_AWS.md).

## Decisiones y límites de diseño

1. **Dos entornos, mismos casos de uso.** Local conserva PostgreSQL + Neo4j durante la transición, Redis + Celery, MinIO, Tesseract + ClamAV y Phoenix opcional. Producción usa adaptadores AWS. La selección se hace en el composition root (`build_services`/configuración), no con `if AWS` dispersos en dominio o rutas.
2. **La base se pausa.** Aurora PostgreSQL Serverless v2 puede auto-pausar a 0 ACU en versiones/regiones compatibles; una conexión abierta impide la pausa y la reanudación típica ronda 15 s. Conexiones y timeouts deben probarse. [Auto-pausa](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-serverless-v2-auto-pause.html)
3. **Evitar NAT Gateway por costo.** Una Lambda dentro de una VPC privada sí puede llegar por red privada a Aurora; necesita NAT únicamente si también debe llamar APIs públicas como OpenRouter, Mercado Pago, Resend, PostHog o Nominatim. En `us-east-1`, un NAT con IPv4 cuesta aproximadamente **US$36.50/mes fijo** (730 h), antes de tráfico. Elegimos probar Aurora Data API primero: evita esa red y no tiene mínimo mensual; factura por unidades de petición y tiene 1 millón de unidades gratis al mes durante el primer año. Esta app requiere adaptar la capa completa de SQLAlchemy/transacciones, así que esa refactorización es el costo de ingeniería que se intercambia por el ahorro fijo. [Precios de NAT e IPv4](https://aws.amazon.com/vpc/pricing/), [precios y unidades de Data API](https://aws.amazon.com/rds/aurora/pricing/), [RDS Data API](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/data-api.html)
4. **Plan alterno de red:** si el spike de Data API no pasa paridad, detener el diseño AWS y volver a decidir entre rediseñar el acceso SQL, aceptar NAT con su costo fijo, o usar otra base. No desplegar NAT por accidente.
5. **Trabajos siempre asíncronos desde HTTP.** API Gateway/Lambda acepta, persiste y encola; el cliente consulta el estado ya implementado en endpoints de jobs/cálculos/optimizer. No enviar archivos grandes a través de API Gateway.
6. **Límites de compute:** Lambda asíncrona/Event Function admite hasta 30 minutos según el límite actual; las solicitudes de Lambda Web Functions tienen límite de 15 minutos. El optimizer topológico configura hasta 55 minutos y requiere Fargate bajo demanda o checkpoints. El optimizer discreto (27.5 min configurados) se benchmarkea antes de asignarlo a Lambda. [Cuotas Lambda](https://docs.aws.amazon.com/lambda/latest/dg/gettingstarted-limits.html)
7. **No cambia el flujo local por defecto.** Los objetivos actuales `make local-up`, `make local-down`, `make test`, `make lint`, `make migrate` siguen ejecutando PostgreSQL/Redis/MinIO/Celery locales. Los servicios mock/AWS se activan con targets y configuración adicionales.
8. **Sin credenciales AWS de larga duración en GitHub.** CI/CD usa GitHub OIDC con roles IAM separados para plan, staging y producción; producción queda detrás de un GitHub Environment protegido.

## Datos confirmados y adaptadores en el código

- Repositorio GitHub cuya confianza OIDC debe autorizarse: `cdrojasm/allectricity.com`.
- Región objetivo: `us-east-1`. En la cuenta autenticada hay perfiles Bedrock activos para GPT-6.2 Sol y Claude Haiku 4.5. El código actual usa OpenAI Chat Completions y Responses; para compatibilidad directa se debe elegir un modelo Bedrock que soporte ambas APIs. Claude Haiku 4.5 requiere otra API de mensajes y no se debe mapear al cliente actual sin un adaptador distinto.
- `backend/src/infrastructure/agents/llm_provider.py` conserva OpenRouter por defecto y acepta `LLM_PROVIDER=bedrock`, `BEDROCK_API_KEY`, `BEDROCK_DEFAULT_MODEL_ID` y `BEDROCK_MODEL_MAP`. El mapa conserva los nombres lógicos aprobados en Phoenix y los traduce a IDs Bedrock. La clave Bedrock va en Secrets Manager; no en GitHub. La ruta `openrouter:web_search` no es portable a Bedrock; con Bedrock se requiere `TAVILY_API_KEY` para búsqueda de materiales.
- `backend/src/infrastructure/entrypoint/worker/tasks.py` acepta `MAIL_PROVIDER=ses`. SES usa el rol IAM de ejecución, `MAIL_FROM` y opcionalmente `SES_CONFIGURATION_SET`; local sigue usando SMTP y Railway puede continuar con Resend.
- La sesión AWS actual confirma que `rds:DescribeDBEngineVersions` ya está permitido y lista versiones en `us-east-1`; `rds:DescribeDBClusters` todavía recibe un deny explícito de SCP. El primer apply de state recibió deny para `s3:CreateBucket`; tras actualizar la policy, AWS creó el bucket, pero Terraform no pudo completar su waiter porque `HeadBucket` necesita `s3:ListBucket` y devolvió 403. Luego el refresh del recurso base fue denegado en `s3:GetBucketPolicy`, `s3:GetBucketTagging` y `s3:GetBucketAcl`. El bucket está registrado en el state local y sus configuraciones de seguridad siguen pendientes. El administrador de Organizations debe permitir para ese bucket `s3:ListBucket`, `s3:GetBucketLocation`, `s3:GetBucketPolicy`, `s3:GetBucketTagging`, `s3:GetBucketAcl`, lectura de configuraciones (`s3:GetBucketPublicAccessBlock`, `s3:GetBucketVersioning`, `s3:GetEncryptionConfiguration`, `s3:GetBucketOwnershipControls`) y las acciones de escritura del plan (`s3:PutBucketPublicAccessBlock`, `s3:PutBucketVersioning`, `s3:PutEncryptionConfiguration`, `s3:PutBucketOwnershipControls`). También `rds:DescribeDBClusters` para revisar clústeres existentes.
- AWS Identity Center ya tiene un proveedor SAML para el acceso humano federado. En cambio, la cuenta todavía no tiene un proveedor OIDC de `token.actions.githubusercontent.com` ni roles para GitHub Actions; el login humano vía Google/SAML no autentica el workflow de despliegue. La confianza de CI debe limitarse al repositorio `cdrojasm/allectricity.com` y sus environments protegidos.
- Las consultas RDS confirmaron `17.11` en `us-east-1`; cumple la disponibilidad de Data API y auto pausa a cero ACU. Los ejemplos de Terraform para ambos entornos usan esa versión como punto de partida; todavía requieren ejecutar y revisar un plan real antes de aprovisionar.

## Fase 0 — spikes técnicos que desbloquean arquitectura

- [ ] **S0.1 Data API con el esquema actual.** Ya existe un cliente boto3 aislado en `backend/src/infrastructure/persistence/aws_data_api/client.py` para parámetros tipados, resultados y transaction IDs. Falta integrarlo con las operaciones SQLAlchemy Core, validar `RETURNING`, tipos JSON/UUID/fechas/bytes, rowcount, orden/paginación y respuesta superior a 1 MiB.
- [ ] **S0.2 Transacciones.** Probar `BeginTransaction`/`CommitTransaction`/`RollbackTransaction`, lock de `security_lock`, decremento concurrente de bolsa de tokens, unicidad e idempotencia. RDS Data API es stateless desde el cliente, pero mantiene transacción con token; comprobar latencia y conflictos.
- [ ] **S0.3 Migraciones Alembic.** Probar si Alembic puede correr por Data API; si no, definir una Lambda de migración en subred privada con conexión PostgreSQL directa, sin NAT, invocada una sola vez por release.
- [ ] **S0.4 Rendimiento/costo de Data API.** Ejecutar consultas representativas de login, proyecto, chat, claims, artefactos, cálculo y optimizer; validar límites de payload, latencia, concurrencia y costo API. Documentar decisión GO/NO-GO en `docs/ADR/ADR-aws-data-api.md`.
- [ ] **S0.5 Lambda y binarios.** Empaquetar el solver C++ en contenedor Lambda y benchmarkear cold start, tamaño de imagen, memoria/CPU y duración de cálculo real. Medir por separado cálculo potencial, optimizer discreto, topológico y PDF/Chromium.
- [ ] **S0.6 OCR y malware.** Correr corpus de documentos de `docs/documentos_prueba` por OCR local y Textract; comparar texto, tablas, español, calidad y costo. Probar estados de GuardDuty: limpio, amenaza, error y sin resultado.
- [ ] **Salida de fase:** no crear entorno AWS persistente hasta cerrar S0.1–S0.6, identificar tareas que necesitan Fargate y actualizar presupuesto.

## Fase 1 — puertos/adaptadores sin romper local

### Cola y despacho de jobs

- [ ] **C1.1 Puerto de despacho.** Crear `backend/src/application/ports/job_dispatcher.py` con `enqueue(job_type, job_id, queue, deduplication_key)` y contratos de error/transient.
- [ ] **C1.2 Adaptador Celery.** Crear `backend/src/infrastructure/jobs/celery_dispatcher.py` que encapsule `delay`/`apply_async`, conserve nombres de colas, task IDs y comportamiento actual. `tasks.py` registra handlers, no es importado por rutas para publicar tareas.
- [ ] **C1.3 Adaptador SQS.** Crear `backend/src/infrastructure/jobs/sqs_dispatcher.py`; serializar solo tipo + ID + versión de mensaje (no documentos/resultados), usar boto3, URL de cola desde settings y claves de idempotencia.
- [ ] **C1.4 Reemplazar publicaciones directas.** Cambiar referencias directas en `file_routes.py`, `knowledge_graph_routes.py`, `artifact_routes.py`, `optimizer_routes.py`, `material_catalog_routes.py`, `study_routes.py`, `subscription_routes.py`, `billing_routes.py` y `tasks.py` por el puerto.
- [ ] **C1.5 Outbox transaccional.** Añadir tabla `job_outbox` a `identity_schema.py` y migración Alembic; las rutas guardan job + outbox en la misma transacción; dispatcher confirma envío y marca published. Un reconciler recupera eventos no publicados. Evita commit en DB exitoso con mensaje SQS perdido.
- [ ] **C1.6 Idempotencia/reintentos.** Cada handler valida estado persistido antes de actuar; dedupe por job ID; errores transitorios reintentan; fallos definitivos se guardan como failed; DLQ y redrive documentados. SQS entrega al menos una vez, por lo que puede duplicar mensajes. [SQS/Lambda](https://docs.aws.amazon.com/lambda/latest/dg/with-sqs.html)
- [ ] **C1.7 Mantener tareas Celery actuales.** `backend/src/infrastructure/entrypoint/worker/tasks.py` conserva tareas locales y registra el mismo catálogo de handlers que las Lambdas AWS; no clonar lógica de negocio.

### Storage, OCR y antivirus

- [ ] **C1.8 Puerto de objetos.** Crear `backend/src/application/ports/object_storage.py`; cubrir presign upload/download, read, exists, remove, promote, write y list/catalog según llamadas existentes.
- [ ] **C1.9 Adaptador MinIO.** Mover la implementación actual a `backend/src/infrastructure/storage/minio_storage.py`; conservar MinIO como default local y respetar `MINIO_*`.
- [ ] **C1.10 Adaptador S3.** Crear `backend/src/infrastructure/storage/s3_storage.py`; generar presigned PUT/GET con boto3, buckets/quarantine definidos por settings y cifrado en reposo. No exponer buckets públicos.
- [ ] **C1.11 Carga directa.** En `file_routes.py`, mantener creación/confirmación de upload y la URL prefirmada; el cliente carga directamente a S3. Configurar CORS para `https://allectricity.com`, métodos PUT/GET y headers mínimos.
- [ ] **C1.12 Eventos de S3.** Normalizar evento `ObjectCreated` a mensaje de trabajo con `upload_id`, ignorar claves ajenas y validar que el objeto corresponda a upload pendiente. Usar EventBridge → SQS para no acoplar el bucket a una Lambda frágil.
- [ ] **C1.13 Contratos OCR.** Crear `backend/src/application/ports/ocr.py`; adaptador local conserva `OCR_SERVICE_URL` y `document_sources.py`; adaptador AWS usa Textract síncrono para imágenes/páginas simples y asíncrono para PDFs multipágina.
- [ ] **C1.14 Contratos de seguridad de archivo.** Crear `backend/src/application/ports/malware_scanner.py`; local implementa ClamAV; producción consume resultado de GuardDuty/EventBridge. No marcar archivo `available` ni copiarlo a bucket limpio antes de resultado limpio.
- [ ] **C1.15 Estado de escaneo.** Extender esquema/estados de `file_uploads` con `scan_pending`, `scan_clean`, `scan_threat`, `scan_error` si los estados actuales no alcanzan; crear reconciliación de resultado tardío y timeout. Mapeo versionado en frontend.
- [ ] **C1.16 Extracción común.** Mantener `knowledge_extraction.py` y reglas actuales; solo cambiar puertos OCR/antivirus. Añadir fixture de resultados Textract para que el parser se pruebe offline.

### Grafo, prompts y telemetría

- [ ] **C1.17 Schema relacional KG.** Crear migración Alembic para `kg_extraction_runs`, `kg_claims`, `kg_evidence`, `kg_entities`, `kg_questions`, `kg_review_decisions` y tablas de vínculos; claves únicas reproducen `stable_key`; índices por `project_id`, `status`, `entity_key`, `upload_id`.
- [ ] **C1.18 Repositorio Postgres KG.** Implementar `backend/src/infrastructure/persistence/postgres_knowledge_graph.py` con todos los métodos de `KnowledgeGraphRepository`: runs, list/get claims, accepted attributes, apply decision, questions, entity_map, summary, tokens.
- [ ] **C1.19 Composición dual.** Cambiar `backend/src/infrastructure/security/container.py` a `Services` tipados por puertos. Local puede seleccionar Neo4j durante la migración; Postgres KG se habilita mediante setting. Una vez parity aprobada, local y AWS usan Postgres y se archiva Neo4j.
- [ ] **C1.20 Migrador Neo4j.** Crear `scripts/migrate_neo4j_kg_to_postgres.py` en modo dry-run por defecto, paginado, idempotente y con conteos/hash de claims, evidence, runs, decisiones y preguntas. Opción explícita `--apply`; comparar antes/después.
- [ ] **C1.21 Prompt catalog.** Crear `backend/src/infrastructure/agents/static_prompt_catalog.py` (semillas del repo) para local sin Phoenix y `s3_prompt_catalog.py` o `dynamodb_prompt_catalog.py` para producción con versiones inmutables, alias staging/production, caché y rollback.
- [ ] **C1.22 Prompt management UI/API.** Crear migraciones/modelos/endpoints protegidos de admin para lista, diff, preview, publicar, rollback y auditoría. Validar nombres y parámetros contra allowlist ya definida en `phoenix_prompt_catalog.py`; el modelo y tools no vienen de texto arbitrario.
- [ ] **C1.23 Telemetría desacoplada.** `telemetry.py` mantiene no-op/local Phoenix opcional; AWS exporta spans minimizados por OTLP a un collector/Firehose o archivo S3. Definir esquema JSONL/Parquet, particiones por fecha/servicio y retención; excluir prompts/documentos/PII por defecto.
- [ ] **C1.24 Phoenix diagnóstico.** Dejar Phoenix solo en Compose/perfil local. Crear runbook `docs/RUNBOOK_PHOENIX_TEMPORAL.md` para levantar instancia aislada, importar/reproducir trazas seleccionadas y apagarla; no conectarla a la DB de producto.
- [ ] **C1.25 PostHog.** Mantener `error_tracking.py` existente; mover su host/config a PostHog Cloud. Añadir analítica de producto desde frontend con lista de eventos permitidos y sin contenido sensible.

### Configuración y pruebas de compatibilidad

- [ ] **C1.26 Config por entorno.** Extender `backend/src/infrastructure/security/settings.py` con `SPAT_RUNTIME=local|aws`, nombres de buckets/colas, región, secret references, prompt source, OCR source y scanner source. Validar combinaciones al arrancar.
- [ ] **C1.27 Dependency injection.** `build_services()` crea adaptadores según settings; no importar boto3/clientes AWS al importar la app local. Fallar con mensaje claro si falta una variable del adaptador activo.
- [ ] **C1.28 Compatibilidad Compose.** Mantener `deploy/local/docker/docker-compose.yml` funcional; añadir opcional `deploy/local/docker/docker-compose.aws-mock.yml` solo para LocalStack si aporta pruebas S3/SQS útiles.
- [ ] **C1.29 Makefile local.** Añadir `make aws-mock-up`, `make aws-mock-down`, `make aws-contract-test`; no modificar el comportamiento de `make local-up/down/test/lint`.
- [ ] **C1.30 Pruebas de contrato.** Añadir `tests/contracts/test_object_storage_contract.py`, `test_job_dispatcher_contract.py`, `test_knowledge_graph_repository_contract.py`, `test_ocr_contract.py` y `test_malware_scanner_contract.py`; ejecutar cada contrato contra fake/local y adaptador AWS mock donde corresponda.
- [ ] **C1.31 Fixtures/cobertura.** Añadir fixtures de eventos S3, GuardDuty, Textract y SQS en `tests/fixtures/aws/`; validar duplicados, orden, mensajes malformados y reintentos.
- [ ] **C1.32 Salud/readiness.** Cambiar `system_routes.py`: distinguir readiness de API y estado de integraciones; health check no debe hacer llamadas frecuentes que mantengan Aurora despierta. No requerir worker/Redis/Neo4j en producción.

## Fase 2 — Terraform reproducible

### Estructura de archivos

```text
infra/aws/terraform/
  .gitignore
  README.md
  Makefile
  bootstrap/
    versions.tf
    providers.tf
    variables.tf
    main.tf
    outputs.tf
  environments/
    staging/
      backend.hcl
      terraform.tfvars
    production/
      backend.hcl
      terraform.tfvars
  modules/
    state/
      variables.tf
      main.tf
      outputs.tf
    identity/
      variables.tf
      iam.tf
      github_oidc.tf
      outputs.tf
    network/
      variables.tf
      vpc.tf
      subnets.tf
      security_groups.tf
      outputs.tf
    data/
      variables.tf
      aurora.tf
      secrets.tf
      outputs.tf
    storage/
      variables.tf
      buckets.tf
      cors.tf
      lifecycle.tf
      events.tf
      outputs.tf
    queues/
      variables.tf
      queues.tf
      redrive.tf
      outputs.tf
    compute/
      variables.tf
      ecr.tf
      lambda_api.tf
      lambda_workers.tf
      lambda_migrate.tf
      ecs_optimizer.tf
      schedules.tf
      outputs.tf
    web/
      variables.tf
      frontend_bucket.tf
      cloudfront.tf
      dns.tf
      outputs.tf
    observability/
      variables.tf
      logs.tf
      alarms.tf
      budgets.tf
      outputs.tf
  versions.tf
  providers.tf
  backend.tf
  variables.tf
  locals.tf
  data.tf
  main.tf
  outputs.tf
  staging.tfvars.example
  production.tfvars.example
```

### Tareas Terraform

- [ ] **T2.1 Toolchain.** Decidir y fijar versiones Terraform y `hashicorp/aws` en `versions.tf`; commit `.terraform.lock.hcl`; bootstrap inicial separado de estado remoto. No incluir backend values ni secretos en state local versionado.
- [ ] **T2.2 Bucket de state.** `bootstrap/main.tf`: bucket S3 cifrado, versionado, bloqueo de acceso público y lifecycle de versiones antiguas; configurar state locking nativo S3 (`use_lockfile`) en backend remoto. Documentar recuperación del state.
- [ ] **T2.3 Backend por entorno.** `environments/staging/backend.hcl` y `production/backend.hcl` fijan keys distintas; `terraform.tfvars` solo contiene parámetros no secretos. Prohibir state de prod en el key de staging.
- [ ] **T2.4 Provider/labels.** `providers.tf` define región desde variable; `locals.tf` aplica tags `Project=allectricity`, `Environment`, `ManagedBy=Terraform`, `CostCenter`. No hardcodear account ID en recursos.
- [ ] **T2.5 GitHub OIDC/IAM.** `modules/identity/github_oidc.tf` crea trust provider y roles distintos: terraform-plan read-only, staging deploy y production deploy. Condicionar trust a repo, branch/environment y aud `sts.amazonaws.com`; sin AWS access keys de GitHub.
- [ ] **T2.6 VPC de DB.** `modules/network/vpc.tf` y `subnets.tf`: VPC con subredes privadas en al menos dos AZ para Aurora, DB subnet group y DNS hostnames; sin NAT Gateway. `security_groups.tf` sin ingress público ni regla amplia `0.0.0.0/0` a 5432.
- [ ] **T2.7 Aurora.** `modules/data/aurora.tf`: Aurora PostgreSQL Serverless v2, engine version compatible con región + Data API + auto-pause 0 ACU; encrypted storage, backup retention configurable, deletion protection en prod, Data API habilitada y subnet group privado. `max_capacity` configurable y alarma si escala inesperadamente.
- [ ] **T2.8 Secreto DB.** `modules/data/secrets.tf`: generar credencial en Secrets Manager, rotación inicialmente documentada como manual o mecanismo compatible; nunca `terraform output` la contraseña. App usa ARN/role, no valor plaintext en variables.
- [ ] **T2.9 S3.** `modules/storage/buckets.tf`: quarantine, documents, designs, templates, prompt versions y traces; Block Public Access, cifrado, versioning donde se justifique, ownership enforced. CORS de `PUT` para el bucket de cuarentena ya está implementado con orígenes configurables. Falta revisar lifecycle/retención para los demás buckets y justificar versioning.
- [ ] **T2.10 Eventos de objetos.** `events.tf`: EventBridge habilitado para S3; reglas a SQS para objeto subido y resultado GuardDuty/Textract. Nunca crear ruta que procese el archivo antes del resultado limpio.
- [ ] **T2.11 SQS.** `modules/queues/queues.tf`: colas por familia de carga (documents, agent, calculation, optimizer, mail, render) con retención/visibility timeout parametrizados. `redrive.tf` define DLQ y maxReceiveCount; visibilidad mayor a seis veces el timeout del consumidor cuando aplica. [Configuración SQS](https://docs.aws.amazon.com/lambda/latest/dg/services-sqs-configure.html)
- [ ] **T2.12 ECR.** `modules/compute/ecr.tf`: repos separados para api Lambda, worker Lambda, migration Lambda y optimizer Fargate; image scanning, immutable tags y lifecycle por digest antiguo.
- [ ] **T2.13 API Lambda.** `lambda_api.tf`: imagen API + Lambda Web Adapter, timeout para requests HTTP breves, memoria ajustable, reserved concurrency con límite inicial, execution role mínimo, variables no secretas, secretos por ARN y alias `live`.
- [ ] **T2.14 API Gateway.** Integración HTTP API con Lambda proxy, payload v2, CORS, throttling, access logs redacted y custom domain/certificate; mapear paths existentes `/api/v1/*`. No enviar request bodies grandes de archivos.
- [ ] **T2.15 Worker Lambda.** `lambda_workers.tf`: funciones/event source mappings por cola; batch size inicial 1 para jobs largos; `ReportBatchItemFailures`; DLQ, reserved concurrency, timeout por task y role limitado a sus recursos.
- [ ] **T2.16 Worker Fargate.** `ecs_optimizer.tf`: ECS cluster sin EC2, task definition para optimizer topológico y render si Chromium no cabe/conviene en Lambda; runTask por evento con desired count cero, límites CPU/RAM, no ingress, logs cortos y cierre al terminar. No crear servicio ECS con min tasks 1.
- [ ] **T2.17 Migración DB.** `lambda_migrate.tf`: función de una sola ejecución en subred privada y SG que solo alcanza Aurora 5432; ejecutar Alembic con conexión PostgreSQL directa; nunca autoejecutar DDL en cada instancia del API.
- [ ] **T2.18 Scheduler.** `schedules.tf`: reglas EventBridge para reconciliaciones/outbox/expiración con periodicidad mínima que no mantenga Aurora despierta continuamente; habilitadas solo si staging demuestra que la tarea es necesaria.
- [ ] **T2.19 Frontend.** `modules/web/frontend_bucket.tf`: bucket privado; CloudFront OAC; SPA fallback sin hacer bucket público; certificado ACM en región requerida por CloudFront; cabeceras de seguridad y cache headers separados para `index.html` y assets.
- [ ] **T2.20 DNS.** `dns.tf` importará zona existente solo después de identificar proveedor actual; por defecto no recrear ni cambiar nameservers. Añadir alias al CloudFront y API domain con rollback documentado.
- [ ] **T2.21 GuardDuty/Textract.** Permisos IAM para Textract; habilitar Malware Protection for S3 con plan que apunta solo a quarantine y publicar resultados a EventBridge. Confirmar disponibilidad/región y política de cifrado antes de apply.
- [ ] **T2.22 Logs/métricas/costos.** `modules/observability/logs.tf` retención explícita; `alarms.tf` errores Lambda, duración, DLQ no vacía, DB resume/fallo y gasto; `budgets.tf` presupuesto mensual y notificaciones. Sin dashboards de métricas de alta cardinalidad por defecto.
- [ ] **T2.23 Make targets.** `infra/aws/terraform/Makefile`: `fmt`, `validate`, `plan ENV=staging`, `plan ENV=production`, `apply ENV=staging`; target de prod no ejecuta apply sin confirmación/approval de GitHub.
- [ ] **T2.24 Validaciones estáticas.** CI ejecuta fmt, `terraform init -backend=false`, validate, `terraform test` para módulos y scanner IaC (Checkov/tfsec a decidir); no requiere credenciales AWS en pull request.
- [ ] **T2.25 Outputs seguros.** Solo ARN, URL pública y nombres no sensibles en `outputs.tf`; outputs marcados sensitive donde corresponda; revisar state y plan para asegurar que no impriman secretos.

## Fase 3 — migración backend por contratos

- [ ] **B3.1 Persistencia Lambda.** Decisión S0 Data API completada; implementar `backend/src/infrastructure/persistence/rds_data_api_store.py` con `transaction()`, `SQLRecords`, mapping a SQLAlchemy Core y propagación SQLSTATE. Mantener `SQLIdentityStore` sin cambios para local.
- [ ] **B3.2 Settings/Data API.** Añadir `AWS_REGION`, `AURORA_RESOURCE_ARN`, `AURORA_SECRET_ARN`, `AURORA_DATABASE`; credencial leída vía Secrets Manager SDK, IAM authz por ARN; no exponer secretos en logs.
- [ ] **B3.3 Manejo de transacción.** Context manager inicia/commitea/rollback Data API; reintento con backoff+jitter solo para errores transitorios; no reintentar writes no idempotentes a ciegas.
- [ ] **B3.4 Pool local solamente.** `SQLIdentityStore` sigue usando SQLAlchemy connection pool en procesos locales; Lambda Data API no mantiene sockets. Si se decide usar direct PG en algún worker, configurar `NullPool`, cerrar y verificar que Aurora realmente auto-pausa.
- [ ] **B3.5 Alembic runtime.** `backend/migrations/env.py` admite conexión PostgreSQL directa para migrator Lambda; local `make migrate` sigue usando compose. Evitar correr migraciones concurrentes.
- [ ] **B3.6 Migración Neo4j.** Ejecutar migrador en dry-run, exportar snapshot de volumen, importar a PostgreSQL, comparar counts/hashes y consultas de API; mantener Neo4j local hasta cierre. En prod migrar datos antes del cambio de código o usar ventana de solo escritura controlada.
- [ ] **B3.7 Archivos históricos.** Crear inventario de objetos MinIO por bucket/key/tamaño/hash y sincronizar a S3; comparar cantidad, bytes y hashes; reintentar fallidos; congelar uploads durante cutover final o hacer doble escritura por ventana breve.
- [ ] **B3.8 Roles y permisos.** `Settings` conserva autenticación JWT y Google Identity actuales; no cambiar identidad a Cognito dentro de la misma etapa. Secrets (JWT, OpenRouter, MercadoPago, Resend, mail encryption) se mapean a Secrets Manager/SSM.
- [ ] **B3.9 Webhooks/pagos.** Mantener idempotencia Mercado Pago y outbox; SQS no reemplaza los registros durable de eventos. Validar duplicados y reconciliación cuando el evento se reintente.

## Fase 4 — API, workers y recursos

- [ ] **D4.1 Lambda ASGI.** Crear `deploy/aws/lambda/Dockerfile.api` desde dependencias bloqueadas; añadir Lambda Web Adapter y comando Uvicorn existente. No modificar Dockerfile local.
- [ ] **D4.2 Handler Lambda.** Crear `backend/src/infrastructure/entrypoint/aws/lambda_api.py` o usar adapter HTTP sin handler custom; `create_app` mantiene lifespan, middleware y endpoint policies.
- [ ] **D4.3 Inicialización por invocación.** Confirmar lifecycle FastAPI bajo Lambda; cachear clients AWS seguros entre invocaciones; nunca cachear sesión SQL o conexión persistente que impida auto-pausa.
- [ ] **D4.4 Enqueue API.** Cambiar los casos que ejecutan LLM/cálculo/render/documentos para responder job ID + estado; no esperar trabajo largo en HTTP. Frontend sigue consultando job existente.
- [ ] **D4.5 Worker entrypoint SQS.** Crear `backend/src/infrastructure/entrypoint/aws/sqs_worker.py`; mapear `message_type` a handler de `tasks.py` separado de Celery; reportar fallos parciales correctamente.
- [x] **D4.5a Dispatcher y consumidor SQS iniciales.** `JobDispatcher` usa Celery por defecto para local y `SPAT_RUNTIME=aws` para publicar sobres versionados a SQS; `backend/src/infrastructure/entrypoint/aws/sqs_worker.py` invoca los handlers Celery existentes y retorna `batchItemFailures`. Configurar el event source mapping con `ReportBatchItemFailures`.
- [ ] **D4.5b Runtime de workers AWS.** Construir la imagen desde la raíz del repo con `docker build -f deploy/aws/lambda/Dockerfile.worker -t spat-sqs-worker .`; usa `dependencies/requirements/aws-worker.txt` (generado por `make python-lock`). El perfil incluye boto3 y los extras que el catálogo actual de tareas puede importar; cuando se separen imágenes por cola, adelgazar los perfiles según imports reales.
- [ ] **D4.5c Variables de dispatch.** Configurar `SPAT_RUNTIME=aws` en API y workers que puedan publicar tareas. Inyectar `AWS_REGION` y `SPAT_SQS_QUEUE_URL_AGENT`, `_DOCUMENTS`, `_CALCULATIONS`, `_OPTIMIZER`, `_MAIL`, `_BILLING`, `_RENDER` y `_DEFAULT` (cada nombre precedido por `SPAT_SQS_QUEUE_URL_`; valores: URL de SQS, no ARN). Los workers con tareas encadenadas también requieren URLs de las colas destino. Mantener `SPAT_RUNTIME` sin configurar en Compose para conservar Celery local; credenciales AWS vienen del execution role, nunca de variables estáticas.
- [ ] **D4.5d Tiempo y reintentos SQS.** Lambda tiene máximo 900 s por invocación; `modules/queues/queues.tf` configura 5400 s de visibilidad (6 × 900 s). Si se configura batching distinto de cero, sumar esa ventana al mínimo requerido. Las tareas configuradas a 600 s (agent/cálculo) requieren timeout Lambda de al menos ese valor y visibilidad acorde; optimizer topológico (3300 s) y discreto (1650 s) exceden el límite de Lambda, así que hay que bajarlas/partirlas con checkpoints o derivarlas a Fargate. Habilitar respuesta parcial `ReportBatchItemFailures` para que un fallo no reentregue registros exitosos del mismo lote.
- [ ] **D4.6 Solver.** Crear imagen Lambda `deploy/aws/lambda/Dockerfile.solver`; usar contenedor solo si benchmark aprueba; colas de cálculo y límite de concurrencia independiente; persistir output en DB/S3 con idempotencia.
- [ ] **D4.7 Optimizer discreto.** Lambda asíncrona/SQS si P95 y máximo quedan por debajo de timeout; si no, task Fargate. Guardar checkpoints existentes y permitir reanudación.
- [ ] **D4.8 Optimizer topológico.** Fargate RunTask on-demand desde worker/orquestador; monitorizar ECS task ARN; actualizar estado en DB; recuperar task interrumpida desde checkpoint; no mantener servicio Fargate activo.
- [ ] **D4.9 Render PDF.** Medir tamaño y cold start de Chromium; si empaquetado Lambda es pesado, Fargate RunTask puntual; URL pública interna cambia de `PUBLIC_APP_URL=http://app:80` a frontend URL o render HTML aislado autenticado.
- [ ] **D4.10 Agent/LLM.** Lambda para pasos acotados; separar cada llamada de modelo como paso reanudable (ya existe agent step). Guardar contexto en DB/S3, no estado de ejecución; límites de tokens preservados.
- [ ] **D4.11 Callbacks AWS.** Añadir handlers de EventBridge para Textract/GuardDuty y reconciliador programado. Evitar una invocación recurrente de healthcheck que abra Aurora sin necesidad.
- [ ] **D4.12 Secrets/env.** Crear `backend/src/infrastructure/config/aws_secrets.py`; cargar/cachear secretos versionados; IAM read mínimo por función; no renderizar los valores en logging o `repr(Settings)`.
- [ ] **D4.13 Logs seguros.** Asegurar que middleware y errores no registren body/header/token/email/documento; correlacionar request ID, job ID y trace ID opaco.

## Fase 5 — frontend, datos y cutover

- [ ] **M5.1 Config frontend.** Añadir `VITE_API_BASE_URL`/config runtime pública para dominio API; distinguir staging/production; `make frontend-build` sigue funcionando sin AWS.
- [ ] **M5.2 Build estático.** CI ejecuta `make frontend-build`, sube assets a bucket S3, CloudFront invalidation solo para `index.html`/manifest; conservar hashed assets cacheados.
- [ ] **M5.3 Bootstrap admin.** Crear script idempotente `scripts/aws_bootstrap_admin.py` o usar endpoint inicial de provisioning con credenciales inyectadas manualmente; no guardar password en Terraform/state/logs.
- [ ] **M5.4 Restore rehearsal.** Exportar Postgres, Neo4j KG y MinIO; restaurar en staging; revisar conteos de usuarios, proyectos, archivos, cálculos, runs, claims/evidence, subscriptions y pagos.
- [ ] **M5.5 Staging end-to-end.** Probar login, reset, crear proyecto, subida, cuarentena/scan, Textract, extracción, revisión KG, cálculo solver, optimizer, estudio PDF, Resend y webhook Mercado Pago sandbox.
- [ ] **M5.6 Shadow/dual verification.** Para datos no sensibles, ejecutar cálculo/extracción en paralelo Railway/AWS, comparar hashes/resultados y guardar discrepancias sin duplicar efectos externos (pagos/correos).
- [ ] **M5.7 Cutover storage.** Poner uploads en modo mantenimiento, copiar delta MinIO→S3, verificar hashes, cambiar frontend/API URLs, reactivar uploads y monitorizar DLQ/errores.
- [ ] **M5.8 Cutover DB/KG.** Congelar writes, migrar delta PostgreSQL + Neo4j→Aurora/Postgres KG, validar conteos/saldos/budgets; cambiar DNS/API target. Mantener Railway disponible read-only para rollback durante ventana acordada.
- [ ] **M5.9 Rollback.** Runbook con restauración DNS, detener nuevos trabajos AWS, drenar SQS/DLQ, sincronizar escrituras posteriores o marcar ventana read-only. No permitir split-brain entre Railway y AWS.
- [ ] **M5.10 Retiro.** Solo tras ventana estable: respaldar/exportar Railway, apagar por separado Phoenix, Neo4j, Redis/workers, MinIO, Postgres; confirmar en factura posterior qué cargos desaparecieron.

## Fase 6 — pipeline CI/CD AWS

### Accesos y seguridad del pipeline

- [ ] **P6.1 Ambientes GitHub.** Crear `staging` y `production` en GitHub Environments; producción requiere reviewer manual, rama `main` y protección de deployment. Config vars solo ARNs/region/account ID; no guardar AWS keys.
- [ ] **P6.2 OIDC.** Terraform crea GitHub OIDC provider y roles separados. Workflow usa `permissions: id-token: write, contents: read`; sesión STS corta con `aws-actions/configure-aws-credentials`; restringir `sub` al repo y environment.
- [ ] **P6.3 IAM least privilege.** Roles CI no pueden borrar buckets ni DB; Terraform apply role necesita gestionar recursos de infra, runtime roles distintos por Lambda/Task; prod apply bajo environment approval.
- [ ] **P6.4 Protección de artefactos.** Imagen etiquetada por SHA y digest; no desplegar `latest`; build produce SBOM y escaneo de vulnerabilidades; deployment consume exactamente el digest publicado por CI.

### Archivos del pipeline

- [ ] **P6.5 `.github/workflows/aws-ci.yml`.** En PR: `terraform fmt -check -recursive`, init sin backend, validate por módulos, pruebas Terraform, scan IaC y prueba de `aws_changed_services.py --self-test`; no ejecuta apply.
- [ ] **P6.6 `scripts/aws_changed_services.py`.** Mapear cambios por ruta a `terraform`, `api`, `workers`, `frontend`, `prompts`, `docs`; salidas JSON/outputs de Actions; incluir self-tests de reglas de prioridad, cambios simultáneos y paths desconocidos.
- [ ] **P6.7 Terraform plan workflow.** Crear `.github/workflows/aws-terraform-plan.yml`: PR publica plan de staging como artifact protegido, enmascara valores, resume recursos create/update/destroy y falla si propone reemplazo/eliminación de Aurora/S3 sin aprobación explícita.
- [ ] **P6.8 Terraform apply workflow.** Crear `.github/workflows/aws-terraform-apply.yml`: workflow_dispatch y push main después de CI; staging automático solo si cambió `infra/aws/terraform/**`; producción manual con environment approval; `concurrency` por state/env para bloquear applies paralelos.
- [ ] **P6.9 Backend CI integration.** Modificar `.github/workflows/ci.yml` para correr validaciones infra en cada PR, backend suite cuando cambian `backend/`, `tests/`, `Makefile` o dependencias; evitar suite backend para Terraform puro solo al agregar allowlist explícita.
- [ ] **P6.10 Railway coexistence.** No retirar `.github/workflows/deploy.yml` todavía. Crear workflow AWS separado, seleccionable por `workflow_dispatch`; evitar que el push a `main` mande tráfico a ambos proveedores automáticamente.
- [ ] **P6.11 Build imágenes.** Crear `.github/workflows/aws-app-deploy.yml`: login ECR por OIDC, buildx multiarch si necesario, cache, push tag SHA/digest, SBOM, vulnerability scan, y guardar manifest con SHA+digest como artifact.
- [ ] **P6.12 Deploy staging.** Tras CI: aplicar Terraform si cambió IaC; migrar DB con Lambda de migración; publicar alias Lambda staging; actualizar event source mappings; subir frontend; invalidar CloudFront; smoke de `/health` y rutas read-only.
- [ ] **P6.13 Deploy production.** Solo por aprobación del environment; migraciones expand-first (compatibles con versión anterior); deploy nuevas Lambda versions, canary alias 10%→100% observando errores; frontend luego API cuando el contrato sea compatible.
- [ ] **P6.14 Rollback automático/manual.** Si alarmas o smoke fallan, devolver alias Lambda a versión anterior y restaurar artefactos frontend anteriores. Terraform rollback solo con nuevo plan revisado; no `terraform destroy` como rollback.
- [ ] **P6.15 Tag de release/deployed.** Mantener tag de Railway hasta el final de la coexistencia. Añadir tag AWS separado `deployed/aws-production` solo tras deploy sano; usar SHA exacto del artefacto desplegado.
- [ ] **P6.16 Pipeline resumen.** En `$GITHUB_STEP_SUMMARY`: SHA, ambiente, digest, acciones Terraform, migración aplicada, alias/versiones, smoke result y URL de CloudFront/API; nunca variables secretas.
- [ ] **P6.17 Cambios de allowlist.** En `deploy/railway/changed_services.py`, clasificar `infra/aws/terraform/` y workflows AWS como no afectan imágenes Railway, actualizar `NO_BACKEND_TESTS` solo para paths IaC/workflows AWS y agregar casos a `self_test()`. CI sigue ejecutando terraform validation para esos paths.
- [ ] **P6.18 Makefile targets.** Agregar `terraform-fmt`, `terraform-validate`, `terraform-plan-staging`, `aws-adapters-test`, `aws-deploy-staging` (este último delega a workflow/manual; no guarda credenciales). Documentar precondiciones y tool versions.

## Definition of done de la migración

- [ ] `make local-up`, `make test`, `make lint`, `make migrate` continúan trabajando con servicios locales sin cuenta AWS ni variables AWS.
- [ ] Un test de contrato demuestra que el mismo use case funciona con adaptadores local y AWS.
- [ ] En reposo no hay API/worker/Neo4j/Phoenix/Redis/ClamAV siempre encendidos; Aurora pausa, sin conexiones retenidas.
- [ ] API responde async para cargas pesadas; ningún HTTP queda abierto esperando optimizer/document extraction/render.
- [ ] Solver y optimizer tienen benchmark, límite de recursos, ruta Lambda/Fargate justificada y resultado idempotente.
- [ ] Importación de MinIO y Neo4j a S3/Postgres tiene conteos/hash reconciliados y restauración ensayada.
- [ ] Terraform puede crear staging desde cero y pipeline despliega con OIDC, digest inmutable y rollback probado.
- [ ] Producción no se cambia de proveedor hasta tener alertas de gasto, DLQ visible, runbooks y aprobación del owner.

## Puntos que requieren confirmar al empezar implementación

- AWS account y región final (estimación usa us-east-1; validar latencia desde Colombia y disponibilidad Aurora Data API/auto-pause).
- Dominio/DNS actual de `allectricity.com` y quién lo administra; conservar proveedor actual si no hace falta migrarlo.
- Si RDS Data API pasa el spike; es la decisión técnica que evita NAT y permite que las Lambdas llamen integraciones públicas sin VPC.
- Retención de documentos, trazas y logs; política de backups; presupuesto/alarma mensual y correos de notificación.
- Qué funciones deben estar en primer release AWS y cuál será la ventana de solo lectura/cutover de Railway.
