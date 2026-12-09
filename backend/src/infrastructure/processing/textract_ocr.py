"""Synchronous Amazon Textract adapter for supported single-page images.

This adapter is intentionally not wired into ``document_sources.ocr_image`` yet.
The caller can preserve the existing OCR result shape while the Textract
provider is evaluated against the current OCR service.
"""

import io
import os


MAX_SYNC_BYTES = 10 * 1024 * 1024
MAX_IMAGE_SIDE = 10_000
DEFAULT_MIN_CONFIDENCE = 80.0


class TextractOCRUnavailable(RuntimeError):
    """Textract throttling or service failures that should be retried."""


class TextractImageOCR:
    """Detect text in one JPEG/PNG image and return the current OCR service shape."""

    def __init__(self, *, client=None, region_name=None, min_confidence=None):
        self._client = client
        self.region_name = (region_name or os.getenv("AWS_REGION")
                            or os.getenv("AWS_DEFAULT_REGION") or None)
        self.min_confidence = float(
            min_confidence if min_confidence is not None
            else os.getenv("TEXTRACT_OCR_MIN_CONFIDENCE", str(DEFAULT_MIN_CONFIDENCE))
        )
        if not 0 <= self.min_confidence <= 100:
            raise ValueError("min_confidence must be between 0 and 100")

    @property
    def client(self):
        if self._client is None:
            import boto3

            self._client = boto3.client("textract", region_name=self.region_name)
        return self._client

    @staticmethod
    def _image_size(data):
        try:
            from PIL import Image, UnidentifiedImageError

            with Image.open(io.BytesIO(data)) as image:
                if image.format not in {"JPEG", "PNG"}:
                    raise ValueError("Textract OCR supports JPEG and PNG images only")
                width, height = image.size
        except ValueError:
            raise
        except (UnidentifiedImageError, OSError) as exc:
            raise ValueError("Textract OCR received an invalid image") from exc
        if width > MAX_IMAGE_SIDE or height > MAX_IMAGE_SIDE:
            raise ValueError("Textract OCR image dimensions exceed 10,000 pixels")
        return width, height

    def recognize(self, data: bytes) -> dict:
        """Recognize a single JPEG/PNG image of at most 10 MB.

        Multipage PDF handling is deliberately outside this adapter. The current
        document parser rasterizes PDF pages individually before OCR, so a future
        provider integration must retain that one-image-per-call boundary or add
        Textract's asynchronous Start/Get workflow for source PDFs.
        """
        if not isinstance(data, bytes) or not data:
            raise ValueError("Textract OCR requires non-empty image bytes")
        if len(data) > MAX_SYNC_BYTES:
            raise ValueError("Textract synchronous OCR image exceeds 10 MB")
        width, height = self._image_size(data)

        try:
            response = self.client.detect_document_text(Document={"Bytes": data})
        except Exception as exc:
            # Inspect only actionable Textract service errors; all unexpected SDK
            # or programming errors keep their original type and traceback.
            response = getattr(exc, "response", None)
            error = response.get("Error", {}) if isinstance(response, dict) else {}
            code = error.get("Code") if isinstance(error, dict) else None
            if code in {"BadDocumentException", "DocumentTooLargeException",
                        "InvalidParameterException", "UnsupportedDocumentException"}:
                raise ValueError("Textract rejected the image format or contents") from exc
            if code in {"InternalServerError", "ProvisionedThroughputExceededException",
                        "ThrottlingException"}:
                raise TextractOCRUnavailable("Textract is temporarily unavailable") from exc
            raise

        blocks = response.get("Blocks", [])
        line_blocks = [block for block in blocks if block.get("BlockType") == "LINE"]
        word_blocks = [block for block in blocks if block.get("BlockType") == "WORD"]
        lines = []
        for block in line_blocks:
            text = block.get("Text", "")
            if not text.strip():
                continue
            confidence = float(block.get("Confidence", 0.0))
            box = (block.get("Geometry") or {}).get("BoundingBox") or {}
            bbox = None
            if box:
                bbox = [
                    round(float(box.get("Left", 0.0)) * width),
                    round(float(box.get("Top", 0.0)) * height),
                    round(float(box.get("Width", 0.0)) * width),
                    round(float(box.get("Height", 0.0)) * height),
                ]
            line = {"text": text, "confidence": confidence}
            if bbox is not None:
                line["bbox"] = bbox
            lines.append(line)

        confidence_blocks = word_blocks or line_blocks
        confidences = [float(block.get("Confidence", 0.0)) for block in confidence_blocks]
        word_count = len(word_blocks) if word_blocks else sum(len(line["text"].split()) for line in lines)
        low_confidence_count = sum(value < self.min_confidence for value in confidences)
        low_confidence_ratio = low_confidence_count / len(confidences) if confidences else 1.0
        mean_confidence = sum(confidences) / len(confidences) if confidences else 0.0
        text = "\n".join(line["text"] for line in lines)

        return {
            "text": text,
            "lines": lines,
            "mean_confidence": round(mean_confidence, 2),
            "low_confidence_ratio": round(low_confidence_ratio, 3),
            "word_count": word_count,
            "needs_review": any(line["confidence"] < self.min_confidence for line in lines),
        }
