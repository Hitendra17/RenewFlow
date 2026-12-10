"""Track notification delivery attempts and provider errors."""

import sqlalchemy as sa
from alembic import op

revision = "0005_notice_delivery_tracking"
down_revision = "0004_agent_task_idempotency"
branch_labels = None
depends_on = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    columns = {column["name"] for column in inspector.get_columns("renewal_notices")}
    with op.batch_alter_table("renewal_notices") as batch:
        if "attempt_count" not in columns:
            batch.add_column(
                sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="0")
            )
        if "last_error" not in columns:
            batch.add_column(sa.Column("last_error", sa.Text(), nullable=True))


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    columns = {column["name"] for column in inspector.get_columns("renewal_notices")}
    with op.batch_alter_table("renewal_notices") as batch:
        if "last_error" in columns:
            batch.drop_column("last_error")
        if "attempt_count" in columns:
            batch.drop_column("attempt_count")
