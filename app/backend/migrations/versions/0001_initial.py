"""Initial HamtaChat schema.

Revision ID: 0001_initial
Revises:
Create Date: 2026-12-14
"""
from __future__ import annotations

from alembic import op

from app.backend import models  # noqa: F401
from app.backend.database import Base

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    Base.metadata.create_all(bind=bind)


def downgrade() -> None:
    bind = op.get_bind()
    Base.metadata.drop_all(bind=bind)
