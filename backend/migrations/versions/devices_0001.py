"""Administrador de dispositivos: tabla user_devices y vinculo desde auth_sessions."""

from alembic import op
from sqlalchemy import Column, String, inspect

from src.infrastructure.persistence.device_repository import user_devices


revision = "devices_0001"
down_revision = "sec_audit_0001"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    # 0001 crea desde la metadata actual en instalaciones nuevas, asi que puede existir ya.
    user_devices.create(bind, checkfirst=True)
    columns = {c["name"] for c in inspect(bind).get_columns("auth_sessions")}
    if "device_row_id" not in columns:
        op.add_column("auth_sessions", Column("device_row_id", String(36)))
        op.create_index("ix_auth_sessions_device_row_id", "auth_sessions", ["device_row_id"])


def downgrade():
    op.drop_index("ix_auth_sessions_device_row_id", table_name="auth_sessions")
    op.drop_column("auth_sessions", "device_row_id")
    user_devices.drop(op.get_bind(), checkfirst=True)
