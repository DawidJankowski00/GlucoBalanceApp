"""add the GlucoAssist connection and the ids of imported entries

Revision ID: eee47bd93050
Revises: 7c1f0a94be25
Create Date: 2026-12-25 00:55:24.342953

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import glucobalance.models.types

# revision identifiers, used by Alembic.
revision: str = "eee47bd93050"
down_revision: str | Sequence[str] | None = "7c1f0a94be25"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    with op.batch_alter_table("carb_entries", schema=None) as batch_op:
        batch_op.add_column(sa.Column("external_id", sa.String(length=64), nullable=True))
        batch_op.create_unique_constraint(
            batch_op.f("uq_carb_entries_user_id"), ["user_id", "external_id"]
        )

    with op.batch_alter_table("cgm_connections", schema=None) as batch_op:
        batch_op.add_column(sa.Column("ingest_key_hash", sa.String(length=64), nullable=True))
        batch_op.add_column(
            sa.Column(
                "import_from", glucobalance.models.types.UTCDateTime(timezone=True), nullable=True
            )
        )
        batch_op.create_unique_constraint(
            batch_op.f("uq_cgm_connections_ingest_key_hash"), ["ingest_key_hash"]
        )

    with op.batch_alter_table("insulin_doses", schema=None) as batch_op:
        batch_op.add_column(sa.Column("external_id", sa.String(length=64), nullable=True))
        batch_op.create_unique_constraint(
            batch_op.f("uq_insulin_doses_user_id"), ["user_id", "external_id"]
        )


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table("insulin_doses", schema=None) as batch_op:
        batch_op.drop_constraint(batch_op.f("uq_insulin_doses_user_id"), type_="unique")
        batch_op.drop_column("external_id")

    with op.batch_alter_table("cgm_connections", schema=None) as batch_op:
        batch_op.drop_constraint(batch_op.f("uq_cgm_connections_ingest_key_hash"), type_="unique")
        batch_op.drop_column("import_from")
        batch_op.drop_column("ingest_key_hash")

    with op.batch_alter_table("carb_entries", schema=None) as batch_op:
        batch_op.drop_constraint(batch_op.f("uq_carb_entries_user_id"), type_="unique")
        batch_op.drop_column("external_id")
