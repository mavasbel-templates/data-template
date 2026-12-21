"""read path index on sample_item

Revision ID: 0002_sample_item_index
Revises: 0001_initial_schema
"""

from __future__ import annotations

from alembic import op

revision = "0002_sample_item_index"
down_revision = "0001_initial_schema"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index(
        "sample_item_ingest_run_id_idx",
        "sample_item",
        ["ingest_run_id"],
        unique=False,
        if_not_exists=True,
    )


def downgrade() -> None:
    op.drop_index("sample_item_ingest_run_id_idx", table_name="sample_item")
