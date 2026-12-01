"""Add fenced leases without guessing ownership of existing reservations."""
from alembic import op
import sqlalchemy as sa

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("quota_reservations", sa.Column("owner_id", sa.String(64), nullable=True))
    for name in ("heartbeat_at", "lease_expires_at", "recovered_at"):
        op.add_column("quota_reservations", sa.Column(name, sa.DateTime(), nullable=True))
    op.create_index("ix_quota_reservations_lease_expires_at", "quota_reservations", ["lease_expires_at"])


def downgrade():
    if op.get_bind().execute(sa.text("SELECT COUNT(*) FROM quota_reservations WHERE owner_id IS NOT NULL OR recovered_at IS NOT NULL")).scalar():
        raise RuntimeError("Reservation lease history cannot be safely downgraded.")
    op.drop_index("ix_quota_reservations_lease_expires_at", table_name="quota_reservations")
    for name in ("recovered_at", "lease_expires_at", "heartbeat_at", "owner_id"):
        op.drop_column("quota_reservations", name)
