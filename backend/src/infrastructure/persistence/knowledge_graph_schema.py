"""Relational tables for the provenance-first knowledge graph repository.

The domain still models entities and relationships; this storage adapter persists that model in
ordinary relational rows so local and AWS deployments can share PostgreSQL.
"""

from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    ForeignKey,
    Index,
    JSON,
    MetaData,
    String,
    Table,
    Text,
    UniqueConstraint,
)

metadata = MetaData()

kg_documents = Table(
    "kg_documents",
    metadata,
    Column("upload_id", String(160), primary_key=True),
    Column("project_id", String(160), nullable=False),
    Column("owner_id", String(160)),
    Column("filename", String(512), nullable=False, default=""),
    Column("object_key", Text),
    Column("mime_type", String(160)),
    Column("content_sha256", String(64)),
    Column("latest_run_id", String(64)),
    Column("created_at", BigInteger, nullable=False),
    Column("updated_at", BigInteger, nullable=False),
)
Index("ix_kg_documents_project", kg_documents.c.project_id)

kg_runs = Table(
    "kg_extraction_runs",
    metadata,
    Column("run_id", String(64), primary_key=True),
    Column("project_id", String(160), nullable=False),
    Column("upload_id", ForeignKey("kg_documents.upload_id", ondelete="CASCADE"), nullable=False),
    Column("started_at", BigInteger, nullable=False),
    Column("status", String(40), nullable=False),
    Column("llm_tokens", BigInteger, nullable=False, default=0),
    Column("superseded_by", String(64)),
    Column("payload", JSON, nullable=False),
)
Index("ix_kg_runs_project_started", kg_runs.c.project_id, kg_runs.c.started_at)
Index("ix_kg_runs_upload_started", kg_runs.c.upload_id, kg_runs.c.started_at)

kg_entities = Table(
    "kg_entities",
    metadata,
    Column("entity_key", String(64), primary_key=True),
    Column("project_id", String(160), nullable=False),
    Column("entity_type", String(80), nullable=False),
    Column("name", String(512), nullable=False),
    Column("created_at", BigInteger, nullable=False),
    UniqueConstraint("project_id", "entity_key", name="uq_kg_entities_project_key"),
)
Index("ix_kg_entities_project_type_name", kg_entities.c.project_id, kg_entities.c.entity_type,
      kg_entities.c.name)

kg_claims = Table(
    "kg_claims",
    metadata,
    Column("claim_id", String(64), primary_key=True),
    Column("project_id", String(160), nullable=False),
    Column("upload_id", ForeignKey("kg_documents.upload_id", ondelete="CASCADE"), nullable=False),
    Column("run_id", ForeignKey("kg_extraction_runs.run_id", ondelete="CASCADE"), nullable=False),
    Column("kind", String(32), nullable=False),
    Column("status", String(32), nullable=False),
    Column("entity_key", String(64)),
    Column("entity_type", String(80)),
    Column("attribute", String(120)),
    Column("created_at", BigInteger, nullable=False),
    Column("updated_at", BigInteger, nullable=False),
    Column("payload", JSON, nullable=False),
)
Index("ix_kg_claims_project_status_created", kg_claims.c.project_id, kg_claims.c.status,
      kg_claims.c.created_at)
Index("ix_kg_claims_project_upload", kg_claims.c.project_id, kg_claims.c.upload_id)
Index("ix_kg_claims_project_kind", kg_claims.c.project_id, kg_claims.c.kind)
Index("ix_kg_claims_entity_attribute", kg_claims.c.entity_key, kg_claims.c.attribute,
      kg_claims.c.status)

kg_evidence = Table(
    "kg_evidence",
    metadata,
    Column("evidence_id", String(64), primary_key=True),
    Column("upload_id", ForeignKey("kg_documents.upload_id", ondelete="CASCADE"), nullable=False),
    Column("quote", Text, nullable=False),
    Column("start_offset", BigInteger, nullable=False),
    Column("end_offset", BigInteger, nullable=False),
    Column("locator", JSON, nullable=False),
    Column("ocr_quality", JSON),
    Column("ocr_needs_review", Boolean, nullable=False, default=False),
    Column("text_sha256", String(64), nullable=False),
)
Index("ix_kg_evidence_upload", kg_evidence.c.upload_id)

kg_claim_evidence = Table(
    "kg_claim_evidence",
    metadata,
    Column("claim_id", ForeignKey("kg_claims.claim_id", ondelete="CASCADE"), primary_key=True),
    Column("evidence_id", ForeignKey("kg_evidence.evidence_id", ondelete="CASCADE"), primary_key=True),
)

kg_claim_links = Table(
    "kg_claim_links",
    metadata,
    Column("source_claim_id", ForeignKey("kg_claims.claim_id", ondelete="CASCADE"), primary_key=True),
    Column("target_claim_id", ForeignKey("kg_claims.claim_id", ondelete="CASCADE"), primary_key=True),
    Column("link_type", String(24), primary_key=True),
)
Index("ix_kg_claim_links_target_type", kg_claim_links.c.target_claim_id, kg_claim_links.c.link_type)

kg_questions = Table(
    "kg_review_questions",
    metadata,
    Column("key", String(64), primary_key=True),
    Column("project_id", String(160), nullable=False),
    Column("upload_id", ForeignKey("kg_documents.upload_id", ondelete="CASCADE"), nullable=False),
    Column("kind", String(60), nullable=False),
    Column("question", Text, nullable=False),
    Column("status", String(32), nullable=False),
    Column("resolution", Text),
    Column("resolved_by", String(160)),
    Column("resolved_at", BigInteger),
    Column("created_at", BigInteger, nullable=False),
    Column("updated_at", BigInteger, nullable=False),
)
Index("ix_kg_questions_project_status_created", kg_questions.c.project_id, kg_questions.c.status,
      kg_questions.c.created_at)

kg_question_claims = Table(
    "kg_question_claims",
    metadata,
    Column("question_key", ForeignKey("kg_review_questions.key", ondelete="CASCADE"), primary_key=True),
    Column("claim_id", ForeignKey("kg_claims.claim_id", ondelete="CASCADE"), primary_key=True),
)

kg_review_decisions = Table(
    "kg_review_decisions",
    metadata,
    Column("decision_id", String(64), primary_key=True),
    Column("project_id", String(160), nullable=False),
    Column("claim_id", ForeignKey("kg_claims.claim_id", ondelete="CASCADE"), nullable=False),
    Column("actor_id", String(160), nullable=False),
    Column("decided_at", BigInteger, nullable=False),
    Column("payload", JSON, nullable=False),
)
Index("ix_kg_decisions_claim_time", kg_review_decisions.c.claim_id, kg_review_decisions.c.decided_at)
