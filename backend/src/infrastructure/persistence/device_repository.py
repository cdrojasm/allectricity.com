"""Tabla `user_devices`: navegadores desde los que una persona ha iniciado sesion."""

from sqlalchemy import BigInteger, Boolean, CheckConstraint, Column, ForeignKey, Index, String, Table, UniqueConstraint

from src.infrastructure.persistence.identity_schema import TABLES, metadata

user_devices = Table(
    "user_devices", metadata,
    Column("id", String(36), primary_key=True),
    Column("user_id", String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
    Column("device_id", String(64), nullable=False),
    Column("name", String(80), nullable=False),
    Column("user_agent", String(400)),
    Column("browser", String(40), nullable=False),
    Column("platform", String(40), nullable=False),
    Column("kind", String(10), nullable=False),
    Column("ip_first", String(64)),
    Column("ip_last", String(64)),
    Column("first_seen", BigInteger, nullable=False),
    Column("last_seen", BigInteger, nullable=False),
    Column("status", String(10), nullable=False),
    Column("trusted", Boolean, nullable=False),
    Column("revoked_at", BigInteger),
    Column("revoked_by", String(36)),
    UniqueConstraint("user_id", "device_id", name="uq_user_devices_user_device"),
    CheckConstraint("status IN ('active', 'revoked', 'blocked')", name="ck_user_devices_status"),
)
Index("ix_user_devices_user", user_devices.c.user_id, user_devices.c.last_seen)
# `db.add/many/change` look tables up here; identity_schema built the map before this module loaded.
TABLES["user_devices"] = user_devices
