"""Serialize initial administrator bootstrap across processes."""
from alembic import op
import sqlalchemy as sa

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("admin_bootstrap", sa.Column("id", sa.Integer(), primary_key=True),
                    sa.CheckConstraint("id = 1", name="ck_admin_bootstrap_singleton"))
    op.execute("INSERT INTO admin_bootstrap (id) SELECT 1 WHERE EXISTS (SELECT 1 FROM users WHERE role = 'admin')")


def downgrade():
    if op.get_bind().execute(sa.text("SELECT COUNT(*) FROM admin_bootstrap")).scalar():
        raise RuntimeError("Administrator bootstrap state cannot be safely downgraded.")
    op.drop_table("admin_bootstrap")
