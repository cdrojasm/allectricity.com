"""AWS S3 implementation of the application's private object storage contract.

This adapter intentionally does not implement synchronous malware scanning. Production
must wait for GuardDuty's asynchronous result before processing or promoting an object.
"""

import os

from src.infrastructure.storage.mime import detected_mime


class AsyncMalwareScanRequired(RuntimeError):
    """Raised when a caller tries to use the local synchronous ClamAV contract on S3."""


def _error_code(exc):
    response = getattr(exc, "response", None)
    if isinstance(response, dict):
        return (response.get("Error") or {}).get("Code")
    return None


class S3ObjectStorage:
    """S3-backed object storage; AWS credentials come from the SDK credential chain/role."""

    def __init__(self, *, client=None, region_name=None):
        region = region_name or os.getenv("AWS_REGION") or os.getenv("AWS_DEFAULT_REGION") or "us-east-1"
        if client is None:
            # Keep boto3 optional for the existing MinIO development stack.
            import boto3

            client = boto3.client("s3", region_name=region,
                                  endpoint_url=os.getenv("S3_ENDPOINT_URL") or None)
        self.client = client
        self.region = region
        self.quarantine_bucket = os.getenv(
            "S3_QUARANTINE_BUCKET", os.getenv("MINIO_QUARANTINE_BUCKET", "quarantine")
        )
        self.allowed_buckets = {
            "documents": os.getenv("S3_DOCUMENTS_BUCKET", os.getenv("MINIO_DOCUMENTS_BUCKET", "documents")),
            "designs": os.getenv("S3_DESIGNS_BUCKET", os.getenv("MINIO_DESIGNS_BUCKET", "designs")),
            "templates": os.getenv("S3_TEMPLATES_BUCKET", os.getenv("MINIO_TEMPLATES_BUCKET", "plantillas")),
        }

    def presign_upload(self, key, mime_type):
        # Do not bind Content-Type into the signature: the current frontend sends no required headers.
        return self.client.generate_presigned_url(
            "put_object", Params={"Bucket": self.quarantine_bucket, "Key": key}, ExpiresIn=900
        )

    def presign_download(self, bucket, key, filename=None):
        if bucket not in self.allowed_buckets.values():
            raise ValueError("Bucket is not readable")
        params = {"Bucket": bucket, "Key": key}
        if filename:
            params["ResponseContentDisposition"] = f'attachment; filename="{filename}"'
        return self.client.generate_presigned_url("get_object", Params=params, ExpiresIn=300)

    def missing_buckets(self):
        missing = []
        for bucket in [self.quarantine_bucket, *self.allowed_buckets.values()]:
            try:
                self.client.head_bucket(Bucket=bucket)
            except Exception as exc:
                if _error_code(exc) in {"404", "NoSuchBucket", "NotFound"}:
                    missing.append(bucket)
                else:
                    raise
        return missing

    def read(self, key, max_bytes):
        return self._read(self.quarantine_bucket, key, max_bytes)

    def read_object(self, bucket, key, max_bytes):
        if bucket not in self.allowed_buckets.values():
            raise ValueError("Bucket is not readable")
        return self._read(bucket, key, max_bytes)

    def _read(self, bucket, key, max_bytes):
        response = self.client.get_object(Bucket=bucket, Key=key)
        body = response["Body"]
        try:
            data = body.read(max_bytes + 1)
            if len(data) > max_bytes:
                raise ValueError("File exceeds the maximum permitted size")
            return data
        finally:
            body.close()

    def exists(self, bucket, key):
        try:
            self.client.head_object(Bucket=bucket, Key=key)
            return True
        except Exception as exc:
            if _error_code(exc) in {"404", "NoSuchKey", "NotFound"}:
                return False
            raise

    def remove_quarantine(self, key):
        self.client.delete_object(Bucket=self.quarantine_bucket, Key=key)

    @staticmethod
    def detected_mime(data):
        return detected_mime(data)

    def scan(self, data):
        raise AsyncMalwareScanRequired(
            "S3 malware scanning is asynchronous; wait for GuardDuty's clean result before processing the object"
        )

    def promote(self, key, target_bucket, object_key, mime_type):
        if target_bucket not in self.allowed_buckets.values():
            raise ValueError("Bucket is not writable")
        self.client.copy_object(
            Bucket=target_bucket,
            Key=object_key,
            CopySource={"Bucket": self.quarantine_bucket, "Key": key},
            MetadataDirective="REPLACE",
            ContentType=mime_type,
        )
        self.client.delete_object(Bucket=self.quarantine_bucket, Key=key)

    def write_object(self, bucket, key, data, content_type):
        if bucket not in self.allowed_buckets.values():
            raise ValueError("Bucket is not writable")
        self.client.put_object(Bucket=bucket, Key=key, Body=data, ContentType=content_type)
