"""Add business constraints to the initial domain schema."""

from alembic import op

revision = "0002_domain_constraints"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def upgrade() -> None:
    constraints = {
        "policies": [
            ("ck_policy_coverage_positive", "coverage_amount > 0"),
            ("ck_policy_premium_positive", "premium_amount > 0"),
            (
                "ck_policy_status",
                "policy_status IN ('ACTIVE','CANCELLED','EXPIRED','UNDER_REVIEW')",
            ),
        ],
        "renewals": [
            ("ck_renewal_cycle_positive", "renewal_cycle > 0"),
            ("ck_renewal_premium_positive", "proposed_premium > 0"),
            (
                "ck_renewal_status",
                "renewal_status IN ('PENDING','OFFERED','ACCEPTED','DECLINED','RENEWED','LAPSED','ESCALATED','MANUAL_REVIEW')",
            ),
        ],
        "renewal_offers": [
            ("ck_offer_premium_positive", "premium_amount > 0"),
            ("ck_offer_version_positive", "offer_version > 0"),
        ],
        "payments": [
            ("ck_payment_amount_positive", "amount > 0"),
            (
                "ck_payment_status",
                "payment_status IN ('PENDING','PROCESSING','SUCCEEDED','DECLINED','UNKNOWN','REFUNDED')",
            ),
        ],
    }
    for table, checks in constraints.items():
        with op.batch_alter_table(table) as batch:
            for name, expression in checks:
                batch.create_check_constraint(name, expression)


def downgrade() -> None:
    names = {
        "policies": [
            "ck_policy_status",
            "ck_policy_premium_positive",
            "ck_policy_coverage_positive",
        ],
        "renewals": [
            "ck_renewal_status",
            "ck_renewal_premium_positive",
            "ck_renewal_cycle_positive",
        ],
        "renewal_offers": ["ck_offer_version_positive", "ck_offer_premium_positive"],
        "payments": ["ck_payment_status", "ck_payment_amount_positive"],
    }
    for table, constraints in names.items():
        with op.batch_alter_table(table) as batch:
            for name in constraints:
                batch.drop_constraint(name, type_="check")
