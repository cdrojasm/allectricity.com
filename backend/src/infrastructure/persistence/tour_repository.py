"""Per-user progress of guided tours: which version of each tour a user saw and how it ended."""

from sqlalchemy import BigInteger, CheckConstraint, Column, ForeignKey, Integer, String, Table, select, update

from src.infrastructure.persistence.identity_schema import metadata


user_tour_progress = Table(
    "user_tour_progress", metadata,
    Column("user_id", String(36), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
    Column("tour_id", String(64), primary_key=True),
    Column("version", Integer, nullable=False),
    Column("status", String(20), nullable=False),
    Column("step", Integer, nullable=False, server_default="0"),
    Column("updated_at", BigInteger, nullable=False),
    CheckConstraint("status IN ('seen', 'completed', 'dismissed')", name="ck_user_tour_progress_status"),
    CheckConstraint("version >= 1 AND step >= 0", name="ck_user_tour_progress_counters"),
)


class TourRepository:
    def __init__(self, connection):
        self.connection = connection

    def get(self, user_id, tour_id):
        row = self.connection.execute(select(user_tour_progress).where(
            user_tour_progress.c.user_id == user_id, user_tour_progress.c.tour_id == tour_id,
        )).mappings().first()
        return dict(row) if row else None

    def list(self, user_id):
        rows = self.connection.execute(select(user_tour_progress).where(
            user_tour_progress.c.user_id == user_id).order_by(user_tour_progress.c.tour_id)).mappings()
        return [dict(row) for row in rows]

    def save(self, user_id, tour_id, values):
        """Insert or replace the user's row for the tour (portable across SQLite and PostgreSQL)."""
        if self.get(user_id, tour_id):
            self.connection.execute(update(user_tour_progress).where(
                user_tour_progress.c.user_id == user_id, user_tour_progress.c.tour_id == tour_id).values(**values))
        else:
            self.connection.execute(user_tour_progress.insert().values(user_id=user_id, tour_id=tour_id, **values))
        return self.get(user_id, tour_id)
