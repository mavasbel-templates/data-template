"""SQLModel table entities; ORM types stay in the persistence layer."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Integer,
    Text,
    UniqueConstraint,
    func,
)
from sqlmodel import Field, SQLModel

BigIntPrimaryKey = BigInteger().with_variant(Integer(), "sqlite")
IDENTITY = Identity(always=True)


class IngestRunModel(SQLModel, table=True):
    """ORM entity mapped to the ingest_run table."""

    __tablename__ = "ingest_run"
    __table_args__ = (CheckConstraint("length(trim(source_ref)) > 0"),)

    id: int | None = Field(
        default=None,
        sa_column=Column(BigIntPrimaryKey, IDENTITY, primary_key=True),
    )
    started_at: datetime | None = Field(
        default=None,
        sa_column=Column(
            DateTime(timezone=True),
            nullable=False,
            server_default=func.now(),
        ),
    )
    source_ref: str = Field(
        sa_column=Column(Text, nullable=False),
    )


class SampleItemModel(SQLModel, table=True):
    """ORM entity mapped to the sample_item table."""

    __tablename__ = "sample_item"
    __table_args__ = (
        UniqueConstraint("ingest_run_id", "name"),
        CheckConstraint("length(trim(name)) > 0"),
        Index("sample_item_ingest_run_id_idx", "ingest_run_id"),
    )

    id: int | None = Field(
        default=None,
        sa_column=Column(BigIntPrimaryKey, IDENTITY, primary_key=True),
    )
    ingest_run_id: int = Field(
        sa_column=Column(
            BigIntPrimaryKey,
            ForeignKey("ingest_run.id", ondelete="RESTRICT"),
            nullable=False,
        ),
    )
    name: str = Field(
        sa_column=Column(Text, nullable=False),
    )
    created_at: datetime | None = Field(
        default=None,
        sa_column=Column(
            DateTime(timezone=True),
            nullable=False,
            server_default=func.now(),
        ),
    )
