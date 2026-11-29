"""Persist per-user guided tour progress."""

from alembic import op

from src.infrastructure.persistence.tour_repository import user_tour_progress


revision = "0033_user_tour_progress"
down_revision = "0032_quotation_templates"
branch_labels = None
depends_on = None


def upgrade():
    user_tour_progress.create(op.get_bind(), checkfirst=True)


def downgrade():
    user_tour_progress.drop(op.get_bind(), checkfirst=True)
