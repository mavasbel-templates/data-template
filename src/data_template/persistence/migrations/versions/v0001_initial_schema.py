"""initial ingest_run and sample_item schema

Revision ID: 0001_initial_schema
Revises:
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0001_initial_schema"
down_revision = None
branch_labels = None
depends_on = None

PRIMARY_KEY = sa.BigInteger().with_variant(sa.Integer(), "sqlite")
IDENTITY = sa.Identity(always=True)


def upgrade() -> None:
    op.create_table(
        "ingest_run",
        sa.Column("id", PRIMARY_KEY, IDENTITY, primary_key=True),
        sa.Column(
            "started_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("source_ref", sa.Text(), nullable=False),
        sa.CheckConstraint("length(trim(source_ref)) > 0"),
        if_not_exists=True,
    )
    op.create_table(
        "sample_item",
        sa.Column("id", PRIMARY_KEY, IDENTITY, primary_key=True),
        sa.Column(
            "ingest_run_id",
            PRIMARY_KEY,
            sa.ForeignKey("ingest_run.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint("length(trim(name)) > 0"),
        sa.UniqueConstraint("ingest_run_id", "name"),
        if_not_exists=True,
    )


def downgrade() -> None:
    op.drop_table("sample_item")
    op.drop_table("ingest_run")
