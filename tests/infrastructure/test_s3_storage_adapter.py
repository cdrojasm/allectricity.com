import io

import pytest

from src.infrastructure.storage.object_storage import ObjectStorage
from src.infrastructure.storage.s3_storage import AsyncMalwareScanRequired, S3ObjectStorage


class ClientError(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.response = {"Error": {"Code": code}}


class Body:
    def __init__(self, data):
        self.body = io.BytesIO(data)
        self.closed = False

    def read(self, amount=-1):
        return self.body.read(amount)

    def close(self):
        self.closed = True
        self.body.close()


class FakeS3:
    def __init__(self):
        self.presigns = []
        self.objects = {}
        self.deleted = []
        self.copies = []
        self.puts = []
        self.buckets = {"quarantine", "documents", "designs", "plantillas"}

    def generate_presigned_url(self, operation, *, Params, ExpiresIn):
        self.presigns.append((operation, Params, ExpiresIn))
        return f"https://example.test/{operation}/{Params['Bucket']}/{Params['Key']}"

    def head_bucket(self, *, Bucket):
        if Bucket not in self.buckets:
            raise ClientError("404")

    def get_object(self, *, Bucket, Key):
        if (Bucket, Key) not in self.objects:
            raise ClientError("NoSuchKey")
        body = Body(self.objects[(Bucket, Key)])
        self.last_body = body
        return {"Body": body}

    def head_object(self, *, Bucket, Key):
        if (Bucket, Key) not in self.objects:
            raise ClientError("404")
        return {"ContentLength": len(self.objects[(Bucket, Key)])}

    def delete_object(self, *, Bucket, Key):
        self.deleted.append((Bucket, Key))
        self.objects.pop((Bucket, Key), None)

    def copy_object(self, **kwargs):
        self.copies.append(kwargs)

    def put_object(self, **kwargs):
        self.puts.append(kwargs)


def storage():
    client = FakeS3()
    return S3ObjectStorage(client=client), client


def test_s3_presigns_quarantine_upload_and_only_allowed_downloads():
    store, client = storage()

    upload = store.presign_upload("u/file.pdf", "application/pdf")
    download = store.presign_download("documents", "u/file.pdf", "report.pdf")

    assert upload.endswith("put_object/quarantine/u/file.pdf")
    assert download.endswith("get_object/documents/u/file.pdf")
    assert client.presigns[0][2] == 900
    assert client.presigns[1][2] == 300
    assert client.presigns[1][1]["ResponseContentDisposition"] == 'attachment; filename="report.pdf"'
    with pytest.raises(ValueError, match="not readable"):
        store.presign_download("quarantine", "u/file.pdf")


def test_s3_read_is_size_bounded_and_always_closes_body():
    store, client = storage()
    client.objects[("quarantine", "u/data")] = b"12345"

    assert store.read("u/data", 5) == b"12345"
    with pytest.raises(ValueError, match="maximum permitted size"):
        store.read("u/data", 4)
    assert client.last_body.closed


def test_s3_exists_only_suppresses_missing_object_errors():
    store, client = storage()
    client.objects[("documents", "known")] = b"x"

    assert store.exists("documents", "known") is True
    assert store.exists("documents", "missing") is False

    def forbidden(**kwargs):
        raise ClientError("403")

    client.head_object = forbidden
    with pytest.raises(ClientError):
        store.exists("documents", "denied")


def test_s3_promote_copies_with_content_type_then_removes_quarantine():
    store, client = storage()

    store.promote("u/a.pdf", "documents", "u/a.pdf", "application/pdf")

    assert client.copies == [{
        "Bucket": "documents",
        "Key": "u/a.pdf",
        "CopySource": {"Bucket": "quarantine", "Key": "u/a.pdf"},
        "MetadataDirective": "REPLACE",
        "ContentType": "application/pdf",
    }]
    assert client.deleted == [("quarantine", "u/a.pdf")]
    with pytest.raises(ValueError, match="not writable"):
        store.promote("u/a.pdf", "quarantine", "u/a.pdf", "application/pdf")


def test_s3_write_is_restricted_to_promoted_buckets():
    store, client = storage()

    store.write_object("designs", "study/result.pdf", b"pdf", "application/pdf")

    assert client.puts == [{
        "Bucket": "designs", "Key": "study/result.pdf", "Body": b"pdf", "ContentType": "application/pdf"
    }]
    with pytest.raises(ValueError, match="not writable"):
        store.write_object("quarantine", "bad", b"x", "text/plain")


def test_s3_scan_fails_closed_instead_of_faking_guardduty_as_synchronous():
    store, _ = storage()

    with pytest.raises(AsyncMalwareScanRequired, match="asynchronous"):
        store.scan(b"file bytes")


def test_object_storage_selects_s3_only_when_explicitly_requested(monkeypatch):
    client = FakeS3()
    monkeypatch.delenv("SPAT_STORAGE_BACKEND", raising=False)

    selected = ObjectStorage(backend="s3", client=client)

    assert selected.quarantine_bucket == "quarantine"
    assert selected._adapter.client is client


def test_object_storage_rejects_unknown_backend():
    with pytest.raises(ValueError, match="Unsupported SPAT_STORAGE_BACKEND"):
        ObjectStorage(backend="unknown")
