"""Make escalation task creation safe under Activity retries."""

import sqlalchemy as sa
from alembic import op

revision = "0004_agent_task_idempotency"
down_revision = "0003_event_idempotency"
branch_labels = None
depends_on = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    columns = {column["name"] for column in inspector.get_columns("agent_tasks")}
    if "idempotency_key" not in columns:
        with op.batch_alter_table("agent_tasks") as batch:
            batch.add_column(sa.Column("idempotency_key", sa.String(length=200), nullable=True))
    indexes = {index["name"] for index in inspector.get_indexes("agent_tasks")}
    if "uq_agent_task_idempotency" not in indexes:
        op.create_index(
            "uq_agent_task_idempotency",
            "agent_tasks",
            ["idempotency_key"],
            unique=True,
            mssql_where=sa.text("idempotency_key IS NOT NULL"),
            sqlite_where=sa.text("idempotency_key IS NOT NULL"),
        )


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    indexes = {index["name"] for index in inspector.get_indexes("agent_tasks")}
    if "uq_agent_task_idempotency" in indexes:
        op.drop_index("uq_agent_task_idempotency", table_name="agent_tasks")
    columns = {column["name"] for column in inspector.get_columns("agent_tasks")}
    if "idempotency_key" in columns:
        with op.batch_alter_table("agent_tasks") as batch:
            batch.drop_column("idempotency_key")
