"""Persist the provenance-first knowledge graph in relational PostgreSQL tables."""

from alembic import op

from src.infrastructure.persistence.knowledge_graph_schema import metadata


revision = "0033_knowledge_graph_postgres"
down_revision = "0032_quotation_templates"
branch_labels = None
depends_on = None


def upgrade():
    metadata.create_all(op.get_bind(), checkfirst=True)


def downgrade():
    metadata.drop_all(op.get_bind(), checkfirst=True)
