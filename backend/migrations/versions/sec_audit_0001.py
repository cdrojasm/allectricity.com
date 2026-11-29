"""Security audit trail, progressive login lockout and credential-stuffing tracking."""

from alembic import op

from src.infrastructure.persistence.identity_schema import (
    security_audit_events,
    auth_lockouts,
    auth_ip_attempts,
)


revision = "sec_audit_0001"
down_revision = "0032_quotation_templates"
branch_labels = None
depends_on = None

_TABLES = (security_audit_events, auth_lockouts, auth_ip_attempts)


def upgrade():
    for table in _TABLES:
        table.create(op.get_bind(), checkfirst=True)


def downgrade():
    for table in reversed(_TABLES):
        table.drop(op.get_bind(), checkfirst=True)
