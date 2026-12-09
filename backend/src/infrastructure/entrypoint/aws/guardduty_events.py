"""EventBridge handler for GuardDuty Malware Protection for S3 results.

Only ``NO_THREATS_FOUND`` releases a quarantine object to the normal extraction
worker. GuardDuty is asynchronous; this endpoint never scans object bytes itself.
"""

import logging
from time import time
from urllib.parse import unquote_plus

logger = logging.getLogger(__name__)


def _object_details(event: dict) -> tuple[str | None, str | None, str | None]:
    detail = event.get("detail") or {}
    scan = detail.get("scanResultDetails") or {}
    result = scan.get("scanResultStatus") or detail.get("scanResultStatus")
    # Malware Protection for S3 scan-result events place s3ObjectDetails
    # directly under detail. Some finding-shaped events wrap it in
    # resourceDetails, so accept both shapes.
    resource = detail.get("resourceDetails") or {}
    s3_details = detail.get("s3ObjectDetails") or resource.get("s3ObjectDetails") or {}
    if isinstance(s3_details, list):
        s3_details = s3_details[0] if s3_details else {}
    bucket = s3_details.get("bucketName") or s3_details.get("bucket")
    key = s3_details.get("objectKey") or s3_details.get("key")
    return result, bucket, unquote_plus(key) if key else None


def lambda_handler(event, _context):
    """Persist GuardDuty verdicts and enqueue processing only for clean files."""
    if event.get("source") != "aws.guardduty" or "malware" not in str(event.get("detail-type", "")).lower():
        return {"handled": False, "reason": "not_guardduty_malware_event"}
    result, bucket, key = _object_details(event)
    if not result or not bucket or not key:
        logger.warning("Ignoring GuardDuty event without scan result/object details")
        return {"handled": False, "reason": "missing_scan_details"}

    from src.infrastructure.entrypoint.worker.tasks import upload_store
    from src.infrastructure.jobs.dispatcher import dispatch_task
    from src.infrastructure.storage.object_storage import ObjectStorage

    storage = ObjectStorage()
    if bucket != storage.quarantine_bucket:
        return {"handled": False, "reason": "bucket_not_quarantine"}

    normalized = str(result).upper()
    verdict = "clean" if normalized == "NO_THREATS_FOUND" else (
        "threat" if normalized == "THREATS_FOUND" else "failed"
    )
    now = int(time())
    store = upload_store()
    with store.transaction(write=True) as db:
        upload = db.one("file_uploads", quarantine_key=key)
        if not upload:
            # S3 can publish a result before the DB write becomes visible only
            # if application upload creation failed; retrying the event won't fix it.
            logger.warning("GuardDuty result has no matching upload row")
            return {"handled": False, "reason": "upload_not_found"}
        current = upload.get("malware_scan_status")
        if (current == "clean" and verdict == "clean" and upload["status"] == "scanning"
                and upload.get("processing_started_at") is not None):
            # The extraction worker has claimed this upload; duplicate
            # EventBridge deliveries must not reset its lease or enqueue a
            # concurrent extraction. A clean row without a start time is
            # deliberately re-dispatched below to recover enqueue failures.
            return {"handled": True, "duplicate": True, "verdict": verdict}
        if current == verdict and upload["status"] in {"available", "rejected"}:
            return {"handled": True, "duplicate": True, "verdict": verdict}
        if verdict == "clean":
            db.change("file_uploads", upload["id"], malware_scan_status="clean",
                      status="scanning", updated_at=now, processing_started_at=None,
                      last_error=None)
        elif verdict == "threat":
            db.change("file_uploads", upload["id"], malware_scan_status="threat",
                      status="rejected", updated_at=now, processing_started_at=None,
                      last_error="El archivo fue rechazado por el análisis de seguridad.")
        else:
            db.change("file_uploads", upload["id"], malware_scan_status="failed",
                      status="failed", updated_at=now, processing_started_at=None,
                      last_error="GuardDuty no pudo completar el análisis de seguridad.")

    if verdict == "clean":
        # If dispatch fails, the EventBridge retry sees the persisted clean
        # verdict and re-dispatches; the task itself is state guarded.
        dispatch_task("spat.scan_file_upload", upload["id"])
    return {"handled": True, "verdict": verdict}
