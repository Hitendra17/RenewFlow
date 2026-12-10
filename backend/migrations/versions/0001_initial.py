"""Initial RenewFlow business schema."""

from alembic import op

from app import models  # noqa: F401
from app.db.base import Base

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Keep the original migration's schema boundary stable as new models are
    # introduced. Authentication and analytics are added in later migrations.
    tables = [
        table
        for table in Base.metadata.sorted_tables
        if table.name not in {"users", "renewal_recommendations"}
    ]
    Base.metadata.create_all(bind=op.get_bind(), tables=tables)


def downgrade() -> None:
    Base.metadata.drop_all(bind=op.get_bind())
