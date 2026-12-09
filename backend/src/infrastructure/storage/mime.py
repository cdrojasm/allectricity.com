"""Content-based MIME detection shared by object storage adapters."""

import io
import zipfile

import magic


def detected_mime(data: bytes) -> str:
    detected = magic.from_buffer(data, mime=True)
    # DXF is ASCII; libmagic reports it as image/vnd.dxf or text/plain.
    if detected in {"text/plain", "image/vnd.dxf"} and b"SECTION" in data[:4096] and b"ENTITIES" in data:
        return "application/dxf"
    # Some libmagic builds report DOCX as a generic ZIP; confirm its Word part exists.
    if detected in {"application/zip", "application/octet-stream"} and data[:2] == b"PK":
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                if "word/document.xml" in archive.namelist():
                    return "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        except zipfile.BadZipFile:
            pass
    # libmagic classifies plain CSV as text/plain; only accept valid UTF-8 text here.
    if detected == "text/plain" and b"\0" not in data:
        try:
            data.decode("utf-8")
            return "text/csv"
        except UnicodeDecodeError:
            pass
    return detected
