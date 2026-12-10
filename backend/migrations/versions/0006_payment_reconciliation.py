"""Add payment verification attempt and error tracking."""

import sqlalchemy as sa
from alembic import op

revision = "0006_payment_reconciliation"
down_revision = "0005_notice_delivery_tracking"
branch_labels = None
depends_on = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    columns = {column["name"] for column in inspector.get_columns("payments")}
    with op.batch_alter_table("payments") as batch:
        if "verification_attempts" not in columns:
            batch.add_column(
                sa.Column("verification_attempts", sa.Integer(), nullable=False, server_default="0")
            )
        if "verified_at" not in columns:
            batch.add_column(sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True))
        if "last_error" not in columns:
            batch.add_column(sa.Column("last_error", sa.Text(), nullable=True))


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    columns = {column["name"] for column in inspector.get_columns("payments")}
    with op.batch_alter_table("payments") as batch:
        if "last_error" in columns:
            batch.drop_column("last_error")
        if "verified_at" in columns:
            batch.drop_column("verified_at")
        if "verification_attempts" in columns:
            batch.drop_column("verification_attempts")
