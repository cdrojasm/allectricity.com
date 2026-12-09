"""Stable mapping from Celery task names to logical queues shared by both runtimes."""

TASK_QUEUES = {
    "spat.discover_materials": "agent",
    "spat.agent_run_step": "agent",
    "spat.resolve_chat_message": "agent",
    "spat.scan_file_upload": "documents",
    "spat.reprocess_document": "documents",
    "spat.reconcile_file_uploads": "documents",
    "spat.calculate_artifact_potential": "calculations",
    "spat.optimize_topology": "optimizer",
    "spat.optimize_discrete": "optimizer",
    "spat.render_study_pdf": "render",
    "spat.dispatch_reset_mail": "mail",
    "spat.send_reset_mail": "mail",
    "spat.process_mercadopago_event": "billing",
    "spat.reconcile_mercadopago_events": "billing",
    "spat.create_mercadopago_subscription": "billing",
    "spat.enforce_subscriptions": "billing",
    "spat.run_async_job": "default",
}


def queue_for(task_name: str, explicit_queue: str | None = None) -> str:
    if explicit_queue:
        return explicit_queue
    return TASK_QUEUES.get(task_name, "default")
