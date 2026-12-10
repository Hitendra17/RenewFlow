"""Add authentication principals."""

import sqlalchemy as sa
from alembic import op

revision = "0007_users_auth"
down_revision = "0006_payment_reconciliation"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    # The previous initial migration used current metadata dynamically. Some
    # local databases therefore already contain users while still at 0006.
    if not inspector.has_table("users"):
        op.create_table(
            "users",
            sa.Column("user_id", sa.String(length=36), nullable=False),
            sa.Column("email", sa.String(length=254), nullable=False),
            sa.Column("password_hash", sa.String(length=300), nullable=False),
            sa.Column("role", sa.String(length=20), nullable=False),
            sa.Column("customer_id", sa.String(length=36), nullable=True),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
            sa.CheckConstraint("role IN ('ADMIN', 'AGENT', 'CUSTOMER')", name="ck_user_role"),
            sa.ForeignKeyConstraint(["customer_id"], ["customers.customer_id"]),
            sa.PrimaryKeyConstraint("user_id"),
            sa.UniqueConstraint("customer_id", name="uq_user_customer"),
            sa.UniqueConstraint("email", name="uq_user_email"),
        )
        inspector = sa.inspect(bind)
    existing_indexes = {index["name"] for index in inspector.get_indexes("users")}
    for name, column in (("ix_users_email", "email"), ("ix_users_role", "role")):
        if name not in existing_indexes:
            op.create_index(name, "users", [column])


def downgrade() -> None:
    op.drop_index("ix_users_role", table_name="users")
    op.drop_index("ix_users_email", table_name="users")
    op.drop_table("users")
