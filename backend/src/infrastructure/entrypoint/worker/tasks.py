import os
import smtplib
import ssl
from email.message import EmailMessage
from functools import lru_cache

from celery import Celery
from celery.signals import task_failure, worker_process_init, worker_process_shutdown
from src.application.use_cases.identity import now
from src.application.use_cases.reset_mail import DeliverResetMail
from src.infrastructure.persistence.identity_store import SQLIdentityStore
from src.infrastructure.security.providers import FernetMessages
from src.infrastructure.storage.object_storage import ObjectStorage
from src.infrastructure.jobs.dispatcher import dispatch_task
from src.infrastructure.jobs.queue_mapping import TASK_QUEUES

celery_app = Celery(
    "spat", broker=os.getenv("CELERY_BROKER_URL", "redis://localhost:6379/0")
)
celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    task_ignore_result=True,
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    broker_connection_retry_on_startup=True,
    timezone="UTC",
    task_default_queue="default",
    task_routes={name: {"queue": queue} for name, queue in TASK_QUEUES.items()},
    beat_schedule={
        "reset-mail-outbox": {"task": "spat.dispatch_reset_mail", "schedule": 15.0},
        "reconcile-file-uploads": {"task": "spat.reconcile_file_uploads", "schedule": 60.0},
        "reconcile-mercadopago-events": {"task": "spat.reconcile_mercadopago_events", "schedule": 60.0},
        # Grace periods, expirations, monthly license recharges and retried cancellations.
        "enforce-subscriptions": {"task": "spat.enforce_subscriptions", "schedule": 600.0},
    },
)


@celery_app.task(name="spat.discover_materials", soft_time_limit=240, time_limit=270)
def discover_materials_job(job_id):
    """Run bounded supplier discovery and persist a pollable result."""
    from src.infrastructure.agents import uow
    from src.infrastructure.services import material_catalog_discovery

    store = upload_store()
    with store.transaction(write=True) as db:
        job = db.one("material_discovery_jobs", id=job_id)
        if not job or job["status"] != "queued":
            return
        db.change("material_discovery_jobs", job_id, status="running", updated_at=int(now()))
    block = uow.budget_block(job["owner_id"], store)
    if block is not None:
        with store.transaction(write=True) as db:
            db.change("material_discovery_jobs", job_id, status="failed",
                      error=uow.BudgetUnavailable(block).message, updated_at=int(now()))
        return
    try:
        request = job["request"]
        result = material_catalog_discovery.discover(
            geography=request.get("geography") or {},
            category=request["category"],
            query=request["query"],
            max_results=int(request.get("max_results", 8)),
            work_context=uow.WorkContext(user_id=job["owner_id"], project_id=request.get("project_id"),
                                         session_id=f"material_job:{job_id}", entity=f"material_job:{job_id}"),
        )
        with store.transaction(write=True) as db:
            db.change("material_discovery_jobs", job_id, status="completed", result=result,
                      error=None, updated_at=int(now()))
    except material_catalog_discovery.DiscoveryNotConfigured:
        if os.getenv("LLM_PROVIDER", "openrouter").strip().lower() == "bedrock":
            error = "Búsqueda de materiales no configurada. Define TAVILY_API_KEY para búsqueda web con Bedrock."
        else:
            error = ("Búsqueda de materiales no configurada. Define OPENROUTER_API_KEY y OPENROUTER_MODEL "
                     "(o TAVILY_API_KEY).")
        with store.transaction(write=True) as db:
            db.change("material_discovery_jobs", job_id, status="failed", error=error, updated_at=int(now()))
    except material_catalog_discovery.DiscoveryProviderError as exc:
        with store.transaction(write=True) as db:
            db.change("material_discovery_jobs", job_id, status="failed", error=str(exc)[:1000], updated_at=int(now()))
    except Exception:
        with store.transaction(write=True) as db:
            db.change("material_discovery_jobs", job_id, status="failed",
                      error="Ocurrió un error interno durante la búsqueda.", updated_at=int(now()))
        raise


@celery_app.task(name="spat.run_async_job", soft_time_limit=240, time_limit=270)
def run_async_job(job_id):
    """Run one background job (src/domain/jobs.py); the queue was chosen by its kind at dispatch."""
    from src.application.use_cases import async_jobs
    from src.infrastructure.services.async_job_handlers import HANDLERS

    async_jobs.run(upload_store(), job_id, HANDLERS)


def send_async_job(job: dict) -> None:
    """Publish a committed job to the queue whose worker carries its dependencies."""
    from src.domain.jobs import QUEUES, JobKind

    dispatch_task("spat.run_async_job", job["id"], task_id=job["id"],
                  queue=QUEUES[JobKind(job["kind"])])


@celery_app.task(name="spat.render_study_pdf", autoretry_for=(Exception,), retry_backoff=30, max_retries=2)
def render_study_pdf(study_id):
    """Render the public study route with Chromium and store the immutable PDF."""
    from io import BytesIO
    from src.infrastructure.storage.object_storage import ObjectStorage

    store = upload_store()
    with store.transaction() as db:
        study = db.one("studies", id=study_id)
    if not study or study["status"] != "published":
        return
    try:
        from playwright.sync_api import sync_playwright
        base = os.getenv("PUBLIC_APP_URL", "http://app:80").rstrip("/")
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            page = browser.new_page()
            render_token = os.getenv("STUDY_RENDER_TOKEN", "")
            page.goto(f"{base}/e/{study['slug']}?render_token={render_token}", wait_until="networkidle")
            pdf = page.pdf(format="A4", print_background=True, margin={"top": "12mm", "right": "12mm", "bottom": "12mm", "left": "12mm"})
            browser.close()
        key = f"studies/{study['id']}.pdf"
        storage = ObjectStorage()
        storage.write_object(storage.allowed_buckets["designs"], key, pdf, "application/pdf")
        current_time = int(now())
        with store.transaction(write=True) as db:
            db.change("studies", study_id, pdf_key=key, pdf_status="ready", pdf_error=None, pdf_updated_at=current_time)
    except Exception as exc:
        with store.transaction(write=True) as db:
            db.change("studies", study_id, pdf_status="failed", pdf_error=str(exc)[:500], pdf_updated_at=int(now()))
        raise


# The same mail serves an invitation (new engineer) and a forgotten password, so the copy fits both.
RESET_SUBJECT = "Tu enlace de acceso a Allectricity"


def _reset_minutes():
    return max(1, int(os.getenv("AUTH_RESET_SECONDS", "1800")) // 60)


def reset_body(reset_url):
    return (
        "Hola,\n\n"
        "Usa este enlace para crear o cambiar tu contraseña de Allectricity:\n\n"
        + reset_url
        + f"\n\nEl enlace vence en {_reset_minutes()} minutos y solo sirve una vez.\n"
        "Si no lo pediste, ignora este correo: tu cuenta sigue igual.\n\n"
        "— Allectricity · Diseño de puesta a tierra"
    )


def reset_html(reset_url):
    from html import escape

    url = escape(reset_url, quote=True)
    minutes = _reset_minutes()
    font = "-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif"
    return f"""<!doctype html>
<html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="light"><title>{RESET_SUBJECT}</title></head>
<body style="margin:0;padding:0;background:#edf0ee;">
<div style="display:none;max-height:0;overflow:hidden;">Crea o cambia tu contraseña. El enlace vence en {minutes} minutos.</div>
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#edf0ee;padding:32px 16px;">
<tr><td align="center">
  <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:520px;background:#ffffff;border-radius:14px;overflow:hidden;border:1px solid #e5ebe8;">
    <tr><td style="background:#247c6c;padding:22px 32px;font-family:{font};">
      <span style="color:#ffffff;font-size:20px;font-weight:700;letter-spacing:.3px;">Allectricity</span>
      <span style="color:#cfe6e1;font-size:13px;padding-left:8px;">Diseño de puesta a tierra</span>
    </td></tr>
    <tr><td style="padding:32px 32px 8px;font-family:{font};color:#1f2a30;">
      <h1 style="margin:0 0 12px;font-size:22px;line-height:1.3;font-weight:700;">Tu enlace de acceso</h1>
      <p style="margin:0 0 24px;font-size:15px;line-height:1.6;color:#5d6b74;">
        Usa este botón para crear o cambiar tu contraseña y entrar a Allectricity.</p>
      <table role="presentation" cellpadding="0" cellspacing="0"><tr>
        <td style="border-radius:10px;background:#247c6c;">
          <a href="{url}" style="display:inline-block;padding:14px 28px;font-size:15px;font-weight:600;color:#ffffff;text-decoration:none;border-radius:10px;">Elegir mi contraseña</a>
        </td></tr></table>
      <p style="margin:24px 0 0;font-size:13px;line-height:1.6;color:#746f66;">
        El enlace vence en <strong>{minutes} minutos</strong> y solo sirve una vez.</p>
    </td></tr>
    <tr><td style="padding:20px 32px 28px;font-family:{font};">
      <p style="margin:0 0 6px;font-size:12px;color:#8b97a2;">¿El botón no funciona? Copia este enlace en tu navegador:</p>
      <p style="margin:0;font-size:12px;line-height:1.5;word-break:break-all;"><a href="{url}" style="color:#247c6c;">{url}</a></p>
    </td></tr>
    <tr><td style="padding:16px 32px;background:#fbfcfb;border-top:1px solid #e5ebe8;font-family:{font};font-size:12px;line-height:1.5;color:#8b97a2;">
      Si no pediste este correo, ignóralo: tu cuenta sigue igual.
    </td></tr>
  </table>
</td></tr></table>
</body></html>"""


class SMTPMailer:
    """Local stack (Mailpit) and any host that allows outbound SMTP."""

    def send_reset(self, recipient, reset_url, message_id):
        host = os.environ["SMTP_HOST"]
        port = int(os.getenv("SMTP_PORT", "587"))
        starttls = os.getenv("SMTP_STARTTLS", "true").lower() == "true"
        if not starttls and os.getenv("SPAT_ENVIRONMENT", "local") not in {
            "local",
            "test",
        }:
            raise ValueError("SMTP STARTTLS is required outside local/test")
        message = EmailMessage()
        message["Subject"] = RESET_SUBJECT
        message["From"] = os.environ["SMTP_FROM"]
        message["To"] = recipient
        message["Message-ID"] = f"<{message_id}@spat.local>"
        message.set_content(reset_body(reset_url))
        message.add_alternative(reset_html(reset_url), subtype="html")
        with smtplib.SMTP(host, port, timeout=20) as smtp:
            if starttls:
                smtp.starttls(context=ssl.create_default_context())
            if os.getenv("SMTP_USERNAME"):
                smtp.login(os.environ["SMTP_USERNAME"], os.environ["SMTP_PASSWORD"])
            smtp.send_message(message)


class ResendMailer:
    """HTTPS API of Resend: for hosts that block outbound SMTP (Railway below Pro)."""

    url = "https://api.resend.com/emails"

    def __init__(self, opener=None):
        import urllib.request

        self.opener = opener or urllib.request.urlopen

    def send_reset(self, recipient, reset_url, message_id):
        import json
        import urllib.request

        body = json.dumps({
            "from": os.getenv("MAIL_FROM") or os.environ["SMTP_FROM"],
            "to": [recipient],
            "subject": RESET_SUBJECT,
            "text": reset_body(reset_url),
            "html": reset_html(reset_url),
        }).encode()
        request = urllib.request.Request(self.url, data=body, method="POST", headers={
            "Authorization": f"Bearer {os.environ['RESEND_API_KEY']}",
            "Content-Type": "application/json",
            "User-Agent": "spat-mail-worker",
            # Resend drops a repeated send with the same key, so a retry after a lost response is harmless.
            "Idempotency-Key": f"reset-{message_id}",
        })
        with self.opener(request, timeout=20) as response:
            if response.status >= 300:
                raise RuntimeError(f"Resend respondió {response.status}")


class SESMailer:
    """Amazon SES v2 mailer. Lambda uses its execution role; no SMTP/API key is stored."""

    def __init__(self, client=None):
        if client is None:
            import boto3

            client = boto3.client("sesv2", region_name=os.getenv("AWS_REGION") or "us-east-1")
        self.client = client

    def send_reset(self, recipient, reset_url, message_id):
        sender = os.getenv("MAIL_FROM") or os.environ["SMTP_FROM"]
        body = {
            "Text": {"Data": reset_body(reset_url), "Charset": "UTF-8"},
            "Html": {"Data": reset_html(reset_url), "Charset": "UTF-8"},
        }
        request = {
            "FromEmailAddress": sender,
            "Destination": {"ToAddresses": [recipient]},
            "Content": {"Simple": {
                "Subject": {"Data": RESET_SUBJECT, "Charset": "UTF-8"},
                "Body": body,
            }},
            "EmailTags": [{"Name": "outbox_message_id", "Value": str(message_id)}],
        }
        if configuration_set := os.getenv("SES_CONFIGURATION_SET", "").strip():
            request["ConfigurationSetName"] = configuration_set
        self.client.send_email(**request)


def mailer():
    provider = os.getenv("MAIL_PROVIDER", "smtp").lower()
    if provider == "resend":
        return ResendMailer()
    if provider == "ses":
        return SESMailer()
    if provider == "smtp":
        return SMTPMailer()
    raise ValueError(f"MAIL_PROVIDER desconocido: {provider}")


@lru_cache
def dependencies():
    store = SQLIdentityStore(os.environ["DATABASE_URL"])
    return store, DeliverResetMail(
        store, FernetMessages(os.environ["AUTH_MAIL_ENCRYPTION_KEY"]), mailer()
    )


@lru_cache
def knowledge_graph():
    backend = os.getenv("SPAT_KNOWLEDGE_GRAPH_BACKEND", "neo4j").strip().lower()
    if backend == "postgres":
        from src.infrastructure.persistence.postgres_knowledge_graph import PostgresKnowledgeGraph

        return PostgresKnowledgeGraph(upload_store().engine)
    if backend == "neo4j":
        from src.infrastructure.persistence.knowledge_graph_store import Neo4jKnowledgeGraph

        return Neo4jKnowledgeGraph.from_env()
    raise ValueError("SPAT_KNOWLEDGE_GRAPH_BACKEND must be 'neo4j' or 'postgres'")


@worker_process_init.connect
def _start_tracing(**_):
    """Each prefork child exports its own spans (the batch exporter runs a thread per process)."""
    from src.infrastructure.agents import telemetry

    telemetry.setup("worker")
    from src.infrastructure.observability import error_tracking

    error_tracking.setup("worker")


@worker_process_shutdown.connect
def _flush_tracing(**_):
    from src.infrastructure.agents import telemetry

    telemetry.flush()
    from src.infrastructure.observability import error_tracking

    error_tracking.flush()


@task_failure.connect
def _report_task_failure(sender=None, exception=None, **_):
    """Every task that ends in an error (retries included); only the task name goes along, never its arguments."""
    from src.infrastructure.observability import error_tracking

    if exception is not None:
        error_tracking.capture_exception(exception, job_type=getattr(sender, "name", None))


@lru_cache
def upload_store():
    return SQLIdentityStore(os.environ["DATABASE_URL"])


@celery_app.task(name="spat.dispatch_reset_mail")
def dispatch_reset_mail():
    store, _ = dependencies()
    with store.transaction() as db:
        pending = [
            row["id"]
            for row in db.many("mail_outbox", sent_at=None)
            if row["available_at"] <= now()
        ][:100]
    for message_id in pending:
        dispatch_task("spat.send_reset_mail", message_id)


@celery_app.task(
    name="spat.send_reset_mail",
    autoretry_for=(RuntimeError,),
    retry_backoff=60,
    retry_jitter=True,
    max_retries=5,
)
def send_reset_mail(message_id):
    _, delivery = dependencies()
    delivery.execute(message_id)


@celery_app.task(name="spat.agent_run_step", soft_time_limit=540, time_limit=600)
def agent_run_step(run_id):
    """One resumable step of the grounding design agent for a run."""
    from src.application.use_cases.agent_runs import run_step
    from src.infrastructure.agents import design_agent

    store = upload_store()
    run_step(store, run_id, design_agent.GroundingDesignAgent(store) if design_agent.enabled() else None,
             dispatch_calculation=lambda calculation_id: dispatch_task(
                 "spat.calculate_artifact_potential", calculation_id, task_id=calculation_id))


def enqueue_agent_step(run_id):
    from uuid import uuid4

    dispatch_task("spat.agent_run_step", run_id, task_id=f"{run_id}:{uuid4().hex[:12]}")


@celery_app.task(name="spat.resolve_chat_message")
def resolve_chat_message(message_id):
    """Legacy entry point kept for messages queued before agent runs existed."""
    with upload_store().transaction() as db:
        message = db.one("chat_messages", id=message_id)
    if message and message.get("run_id"):
        agent_run_step(message["run_id"])


@celery_app.task(name="spat.calculate_artifact_potential", soft_time_limit=540, time_limit=600)
def calculate_artifact_potential(calculation_id):
    """Run the C++ potential engine for an artifact version and persist result and trace."""
    from src.application.use_cases.agent_runs import AgentRuns
    from src.infrastructure.calculations.artifact_potential import run_potential_calculation

    try:
        run_potential_calculation(upload_store(), calculation_id)
    finally:
        # An agent run waiting for this calculation continues with its result.
        run_id = AgentRuns(upload_store()).calculation_finished(calculation_id)
        if run_id:
            enqueue_agent_step(run_id)


@celery_app.task(name="spat.optimize_topology", soft_time_limit=3000, time_limit=3300)
def optimize_topology(run_id):
    """Run a queued topological optimizer run; a redelivered task resumes from the run's checkpoint."""
    from src.application.use_cases.optimizer_topology_job import TopologyJobDeps, execute_topology_run
    from src.application.use_cases.optimizer_topology_run import run_topology_optimizer
    from src.infrastructure.calculations.optimizer_topology_inputs import build_inputs, evaluate_base
    from src.infrastructure.calculations.potential_engine_client import PotentialEngineClient
    from src.infrastructure.persistence.optimizer_run_repository import OptimizerRunRepository

    execute_topology_run(TopologyJobDeps(
        store=upload_store(), repository=OptimizerRunRepository, client_factory=PotentialEngineClient,
        run_optimizer=run_topology_optimizer, build_inputs=build_inputs, evaluate_base=evaluate_base), run_id)


@celery_app.task(name="spat.optimize_discrete", soft_time_limit=1500, time_limit=1650)
def optimize_discrete(run_id):
    """Evaluate a queued discrete optimizer run (OP-06/OP-19) and store its alternatives."""
    from src.infrastructure.calculations.optimizer_discrete_job import execute_discrete_run

    execute_discrete_run(upload_store(), run_id)


@celery_app.task(name="spat.scan_file_upload", bind=True, autoretry_for=(Exception,), retry_backoff=30, retry_jitter=True, max_retries=5)
def scan_file_upload(self, upload_id):
    from time import time
    from src.infrastructure.processing.knowledge_extraction import extract_knowledge

    store = upload_store()
    with store.transaction(write=True) as db:
        upload = db.one("file_uploads", id=upload_id)
        if not upload or upload["status"] in {"available", "rejected", "expired"}:
            return
        started_at = int(time())
        db.change("file_uploads", upload_id, status="scanning", updated_at=started_at,
                  processing_started_at=started_at,
                  attempt_count=int(upload.get("attempt_count") or 0) + 1, last_error=None)

    storage = ObjectStorage()
    # GuardDuty Malware Protection for S3 reports asynchronously. Only the
    # trusted EventBridge callback persists "clean"; regular API/reconciler
    # jobs must wait without reading or promoting the quarantine object.
    if storage.uses_async_malware_scan and upload.get("malware_scan_status") != "clean":
        return
    maximum = int(os.getenv("UPLOAD_MAX_BYTES", str(20 * 1024 * 1024)))
    try:
        if not storage.exists(storage.quarantine_bucket, upload["quarantine_key"]):
            if storage.exists(upload["target_bucket"], upload["object_key"]):
                with store.transaction(write=True) as db:
                    db.change("file_uploads", upload_id, status="available", updated_at=int(time()),
                              processing_started_at=None, last_error=None)
                return
            with store.transaction(write=True) as db:
                db.change("file_uploads", upload_id, status="failed", updated_at=int(time()),
                          processing_started_at=None,
                          last_error="No se encontró el archivo en cuarentena. Sube el archivo de nuevo.")
            return
        data = storage.read(upload["quarantine_key"], maximum)
        detected = storage.detected_mime(data)
        if detected != upload["expected_mime"]:
            raise ValueError("File content does not match the declared MIME type")
        if not storage.uses_async_malware_scan:
            storage.scan(data)
        source, run = extract_knowledge(upload, data, detected, knowledge_graph())
        announce_interrogation(store, upload, run)
        ocr = source.ocr
        storage.promote(
            upload["quarantine_key"], upload["target_bucket"], upload["object_key"], detected
        )
    except ValueError:
        with store.transaction(write=True) as db:
            db.change("file_uploads", upload_id, status="rejected", updated_at=int(time()),
                      processing_started_at=None,
                      last_error="El archivo no superó la validación de seguridad o formato.")
        return
    except Exception as exc:
        # Infrastructure errors remain retryable and never make the object available.
        retrying = self.request.retries < self.max_retries
        retry_status = "scanning" if retrying else "failed"
        retry_error = ("Error temporal durante el procesamiento. Reintentando automáticamente."
                       if retrying else
                       f"No se pudo completar el procesamiento ({type(exc).__name__}). Puedes reintentar.")
        with store.transaction(write=True) as db:
            db.change("file_uploads", upload_id, status=retry_status, updated_at=int(time()),
                      processing_started_at=started_at if not retrying else None,
                      last_error=retry_error)
        raise
    with store.transaction(write=True) as db:
        db.change(
            "file_uploads",
            upload_id,
            status="available",
            processing_started_at=None,
            ocr_confidence=ocr.get("mean_confidence"),
            ocr_low_confidence_ratio=ocr.get("low_confidence_ratio"),
            ocr_needs_review=ocr.get("needs_review", False),
            last_error=None,
            updated_at=int(time()),
        )


@celery_app.task(name="spat.reprocess_document", bind=True, autoretry_for=(RuntimeError,),
                 retry_backoff=30, retry_jitter=True, max_retries=3)
def reprocess_document(self, upload_id):
    """Vuelve a extraer un documento disponible (p. ej. tras cambiar prompt, modelo, parser o
    el límite de tokens). Si nada cambió, la ejecución ya existe y no se duplica."""
    import logging
    from time import time
    from src.infrastructure.processing.knowledge_extraction import extract_knowledge

    store = upload_store()
    with store.transaction() as db:
        upload = db.one("file_uploads", id=upload_id)
    if not upload or upload["status"] != "available":
        return
    storage = ObjectStorage()
    maximum = int(os.getenv("UPLOAD_MAX_BYTES", str(20 * 1024 * 1024)))
    data = storage.read_object(upload["target_bucket"], upload["object_key"], maximum)
    try:
        source, run = extract_knowledge(upload, data, upload["expected_mime"], knowledge_graph())
    except ValueError as exc:
        logging.getLogger(__name__).warning("reprocess %s rejected: %s", upload_id, exc)
        return
    if run["status"] == "already_processed":
        return
    announce_interrogation(store, upload, run)
    with store.transaction(write=True) as db:
        db.change("file_uploads", upload_id, updated_at=int(time()),
                  ocr_confidence=source.ocr.get("mean_confidence"),
                  ocr_low_confidence_ratio=source.ocr.get("low_confidence_ratio"),
                  ocr_needs_review=source.ocr.get("needs_review", False))


def announce_interrogation(store, upload: dict, run: dict) -> None:
    """Publica el resumen estructurado en la conversación más reciente del proyecto."""
    from time import time
    from uuid import uuid4
    from src.domain.knowledge_graph.interrogation import interrogation_text

    interrogation = run.get("interrogation")
    if not interrogation:
        return
    with store.transaction(write=True) as db:
        states = db.many("agent_conversation_state", project_id=upload["project_id"], limit=100)
        if not states:
            return
        state = max(states, key=lambda item: (item.get("updated_at", 0), item["id"]))
        now = int(time())
        payload = {**interrogation, "run_id": run.get("run_id"), "upload_id": upload.get("id"),
                   "filename": upload.get("filename", "")}
        db.add("chat_messages", id=str(uuid4()), conversation_id=state["id"], source="notification",
               text=interrogation_text(interrogation, upload.get("filename", "")), type="text",
               generated_at=now, created_at=now, updated_at=now, status="completed", task_id=None,
               run_id=None, payload=payload, created_ms=now * 1000)
        db.change("conversations", state["id"], updated_at=now)


@celery_app.task(name="spat.process_mercadopago_event", bind=True, soft_time_limit=120, time_limit=150)
def process_mercadopago_event(self, event_id):
    """Re-read the resource of a stored Mercado Pago notification; transient errors retry with back-off."""
    from src.infrastructure.billing import events, mercadopago

    try:
        events.process_event(upload_store(), event_id)
    except mercadopago.ResourceUnavailable as exc:
        # Past max_retries the event stays `received` and the reconciler picks it up again.
        raise self.retry(exc=exc, countdown=min(30 * 2 ** self.request.retries, 900), max_retries=4)


@celery_app.task(name="spat.create_mercadopago_subscription", bind=True, soft_time_limit=90, time_limit=120)
def create_mercadopago_subscription(self, subscription_id, card_token, payer_email):
    """Create a preapproval after decrypting the short-lived broker payload.

    The subscription id remains the idempotency key, so a retry cannot charge twice.
    """
    from src.infrastructure.billing import mercadopago
    from src.infrastructure.billing.subscriptions import Subscriptions

    subscriptions = Subscriptions(upload_store())
    try:
        clear_card_token = FernetMessages(os.environ["AUTH_MAIL_ENCRYPTION_KEY"]).decrypt(card_token)
        subscriptions.create_remote(subscription_id, clear_card_token, payer_email, retry=self.request.retries > 0)
    except mercadopago.ResourceUnavailable as exc:
        if self.request.retries >= 3:
            subscriptions.fail(subscription_id, "Mercado Pago no respondió. Inténtalo de nuevo en unos minutos.")
            return
        raise self.retry(exc=exc, countdown=15 * 2 ** self.request.retries)


@celery_app.task(name="spat.enforce_subscriptions")
def enforce_subscriptions():
    from src.infrastructure.billing.subscriptions import Subscriptions

    return Subscriptions(upload_store()).enforce()


@celery_app.task(name="spat.reconcile_mercadopago_events")
def reconcile_mercadopago_events():
    """Enqueue notifications whose task was lost (broker down when the webhook arrived, worker restart)."""
    from src.infrastructure.billing import events

    for event_id in events.stale_events(upload_store()):
        dispatch_task("spat.process_mercadopago_event", event_id)


@celery_app.task(name="spat.reconcile_file_uploads")
def reconcile_file_uploads():
    """Recover lost scan jobs and expire abandoned uploads without deleting their records."""
    from time import time

    store = upload_store()
    storage = ObjectStorage()
    now = int(time())
    pending_after = int(os.getenv("UPLOAD_PENDING_RECOVERY_SECONDS", "300"))
    queued_after = int(os.getenv("UPLOAD_QUEUED_STALE_SECONDS", "1200"))
    scanning_after = int(os.getenv("UPLOAD_SCAN_STALE_SECONDS", "2700"))
    orphan_after = int(os.getenv("UPLOAD_ORPHAN_EXPIRY_SECONDS", "86400"))
    retention = int(os.getenv("UPLOAD_QUARANTINE_RETENTION_SECONDS", "2592000"))
    max_attempts = int(os.getenv("UPLOAD_MAX_ATTEMPTS", "10"))

    def transition(upload, expected_status, **changes):
        with store.transaction(write=True) as db:
            current = db.one("file_uploads", id=upload["id"])
            if (not current or current["status"] != expected_status
                    or current["updated_at"] != upload["updated_at"]):
                return False
            db.change("file_uploads", upload["id"], **changes)
            return True

    for status in ("pending", "scanning"):
        with store.transaction() as db:
            candidates = db.ordered("file_uploads", "updated_at", limit=1000, status=status)
        for upload in candidates:
            age = now - int(upload["updated_at"])
            started_at = upload.get("processing_started_at")
            stale_age = now - int(started_at or upload["updated_at"])
            stale_after = pending_after if status == "pending" else scanning_after if started_at else queued_after
            if stale_age < stale_after:
                continue
            # S3's result callback, rather than the polling reconciler, is the
            # authority that releases an object for extraction. Still expire
            # uploads whose client never completed the PUT.
            if storage.uses_async_malware_scan and upload.get("malware_scan_status") != "clean":
                if (status == "pending" and age >= orphan_after
                        and not storage.exists(storage.quarantine_bucket, upload["quarantine_key"])):
                    transition(upload, status, status="expired", updated_at=now,
                               processing_started_at=None,
                               last_error="La carga expiró antes de completarse. Sube el archivo de nuevo.")
                continue
            quarantine_exists = storage.exists(storage.quarantine_bucket, upload["quarantine_key"])
            if not quarantine_exists:
                promoted = storage.exists(upload["target_bucket"], upload["object_key"])
                if promoted:
                    transition(upload, status, status="available", updated_at=now, processing_started_at=None, last_error=None)
                elif status == "pending" and age >= orphan_after:
                    transition(upload, status, status="expired", updated_at=now,
                               processing_started_at=None,
                               last_error="La carga expiró antes de completarse. Sube el archivo de nuevo.")
                elif status == "scanning":
                    transition(upload, status, status="failed", updated_at=now,
                               processing_started_at=None,
                               last_error="No se encontró el archivo cargado. Sube el archivo de nuevo.")
                continue
            attempts = int(upload.get("attempt_count") or 0)
            if attempts >= max_attempts:
                transition(upload, status, status="failed", updated_at=now, processing_started_at=None,
                           last_error="Se agotaron los reintentos automáticos. Puedes reintentar el archivo.")
                continue
            if not transition(upload, status, status="scanning", updated_at=now, processing_started_at=None,
                              last_error=None):
                continue
            try:
                dispatch_task("spat.scan_file_upload", upload["id"])
            except Exception:
                with store.transaction(write=True) as db:
                    current = db.one("file_uploads", id=upload["id"])
                    if current and current["status"] == "scanning" and current["updated_at"] == now:
                        db.change("file_uploads", upload["id"], status="pending", updated_at=now, processing_started_at=None,
                                  last_error="No se pudo poner el archivo en cola. Se volverá a intentar.")

    cleanup_candidates = []
    with store.transaction() as db:
        for status in ("expired", "rejected"):
            cleanup_candidates.extend(
                db.ordered(
                    "file_uploads",
                    "updated_at",
                    limit=1000,
                    status=status,
                    quarantine_deleted_at=None,
                )
            )
    for upload in cleanup_candidates:
        if now - int(upload["updated_at"]) < retention:
            continue
        if storage.exists(storage.quarantine_bucket, upload["quarantine_key"]):
            storage.remove_quarantine(upload["quarantine_key"])
        with store.transaction(write=True) as db:
            current = db.one("file_uploads", id=upload["id"])
            if current and current["status"] in {"expired", "rejected"} and current.get("quarantine_deleted_at") is None:
                db.change("file_uploads", upload["id"], quarantine_deleted_at=now)
