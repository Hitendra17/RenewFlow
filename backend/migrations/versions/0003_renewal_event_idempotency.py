"""Add idempotency key to renewal event history."""

import sqlalchemy as sa
from alembic import op

revision = "0003_event_idempotency"
down_revision = "0002_domain_constraints"
branch_labels = None
depends_on = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    columns = {column["name"] for column in inspector.get_columns("renewal_events")}
    if "event_key" not in columns:
        with op.batch_alter_table("renewal_events") as batch:
            batch.add_column(sa.Column("event_key", sa.String(length=200), nullable=True))
    indexes = {index["name"] for index in inspector.get_indexes("renewal_events")}
    if "uq_renewal_event_idempotency" not in indexes:
        op.create_index(
            "uq_renewal_event_idempotency",
            "renewal_events",
            ["event_key"],
            unique=True,
            mssql_where=sa.text("event_key IS NOT NULL"),
            sqlite_where=sa.text("event_key IS NOT NULL"),
        )


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    indexes = {index["name"] for index in inspector.get_indexes("renewal_events")}
    if "uq_renewal_event_idempotency" in indexes:
        op.drop_index("uq_renewal_event_idempotency", table_name="renewal_events")
    columns = {column["name"] for column in inspector.get_columns("renewal_events")}
    if "event_key" in columns:
        with op.batch_alter_table("renewal_events") as batch:
            batch.drop_column("event_key")
