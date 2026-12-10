"""Store explainable renewal recommendations and human reviews."""

import sqlalchemy as sa
from alembic import op

revision = "0008_analytics_recommendations"
down_revision = "0007_users_auth"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "renewal_recommendations",
        sa.Column("recommendation_id", sa.String(length=36), nullable=False),
        sa.Column("policy_id", sa.String(length=36), nullable=False),
        sa.Column("renewal_id", sa.String(length=36), nullable=False),
        sa.Column("model_version", sa.String(length=50), nullable=False),
        sa.Column("input_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("risk_score", sa.Integer(), nullable=False),
        sa.Column("churn_likelihood", sa.Numeric(5, 4), nullable=False),
        sa.Column("premium_change_percent", sa.Numeric(9, 4), nullable=False),
        sa.Column("current_premium", sa.Numeric(12, 2), nullable=False),
        sa.Column("proposed_premium", sa.Numeric(12, 2), nullable=False),
        sa.Column("suggested_premium", sa.Numeric(12, 2), nullable=False),
        sa.Column("reviewed_premium", sa.Numeric(12, 2), nullable=True),
        sa.Column("recommendation_type", sa.String(length=40), nullable=False),
        sa.Column("feature_snapshot_json", sa.Text(), nullable=False),
        sa.Column("explanation_json", sa.Text(), nullable=False),
        sa.Column(
            "review_status", sa.String(length=30), server_default="PENDING_REVIEW", nullable=False
        ),
        sa.Column("reviewer_id", sa.String(length=36), nullable=True),
        sa.Column("reviewer_note", sa.Text(), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint("risk_score >= 0 AND risk_score <= 100", name="ck_recommendation_score"),
        sa.CheckConstraint(
            "churn_likelihood >= 0 AND churn_likelihood <= 1",
            name="ck_recommendation_likelihood",
        ),
        sa.CheckConstraint(
            "review_status IN ('PENDING_REVIEW', 'APPROVED', 'REJECTED', 'MODIFIED')",
            name="ck_recommendation_review_status",
        ),
        sa.ForeignKeyConstraint(["policy_id"], ["policies.policy_id"]),
        sa.ForeignKeyConstraint(["renewal_id"], ["renewals.renewal_id"]),
        sa.ForeignKeyConstraint(["reviewer_id"], ["users.user_id"]),
        sa.PrimaryKeyConstraint("recommendation_id"),
        sa.UniqueConstraint("renewal_id", "input_fingerprint", name="uq_recommendation_snapshot"),
    )
    op.create_index(
        "ix_recommendation_review_created",
        "renewal_recommendations",
        ["review_status", "created_at"],
    )
    op.create_index(
        "ix_recommendation_policy_created",
        "renewal_recommendations",
        ["policy_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_recommendation_policy_created", table_name="renewal_recommendations")
    op.drop_index("ix_recommendation_review_created", table_name="renewal_recommendations")
    op.drop_table("renewal_recommendations")
