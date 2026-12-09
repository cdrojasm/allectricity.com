"""Environment-selected object storage adapter.

MinIO remains the default for local Compose and existing Railway deployments. Set
``SPAT_STORAGE_BACKEND=s3`` only in AWS deployments; boto3 is imported lazily then.
"""

import os


class ObjectStorage:
    """Small compatibility facade for existing callers during adapter migration."""

    def __init__(self, backend: str | None = None, **adapter_options):
        selected = (backend or os.getenv("SPAT_STORAGE_BACKEND", "minio")).strip().lower()
        if selected in {"minio", "local"}:
            from src.infrastructure.storage.minio_storage import MinioObjectStorage

            adapter = MinioObjectStorage(**adapter_options)
            self.backend = "minio"
        elif selected == "s3":
            from src.infrastructure.storage.s3_storage import S3ObjectStorage

            adapter = S3ObjectStorage(**adapter_options)
            self.backend = "s3"
        else:
            raise ValueError(f"Unsupported SPAT_STORAGE_BACKEND: {selected}")
        self._adapter = adapter

    @property
    def uses_async_malware_scan(self):
        return self.backend == "s3"

    def __getattr__(self, name):
        return getattr(self._adapter, name)
