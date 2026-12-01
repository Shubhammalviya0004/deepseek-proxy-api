"""Create immutable pricing versions and request cost snapshots."""
from alembic import op
import sqlalchemy as sa

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("model_pricing",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("model", sa.String(100), nullable=False),
        sa.Column("effective_at", sa.DateTime(), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("unit_tokens", sa.Integer(), nullable=False),
        sa.Column("input_price", sa.String(40), nullable=False),
        sa.Column("output_price", sa.String(40), nullable=False),
        sa.Column("cache_hit_price", sa.String(40)),
        sa.Column("cache_miss_price", sa.String(40)),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.UniqueConstraint("model", "effective_at", name="uq_model_pricing_effective"))
    op.create_index("ix_model_pricing_model", "model_pricing", ["model"])
    op.create_index("ix_model_pricing_effective_at", "model_pricing", ["effective_at"])
    with op.batch_alter_table("request_logs") as batch:
        batch.add_column(sa.Column("pricing_id", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("estimated_cost", sa.String(80), nullable=True))
        batch.add_column(sa.Column("cost_currency", sa.String(3), nullable=True))
        batch.create_foreign_key("fk_request_pricing", "model_pricing", ["pricing_id"], ["id"])


def downgrade():
    conn = op.get_bind()
    if conn.execute(sa.text("SELECT COUNT(*) FROM model_pricing")).scalar() or conn.execute(sa.text("SELECT COUNT(*) FROM request_logs WHERE pricing_id IS NOT NULL OR estimated_cost IS NOT NULL")).scalar():
        raise RuntimeError("Pricing history cannot be safely downgraded without data loss.")
    with op.batch_alter_table("request_logs") as batch:
        batch.drop_constraint("fk_request_pricing", type_="foreignkey")
        for name in ("pricing_id", "estimated_cost", "cost_currency"):
            batch.drop_column(name)
    op.drop_table("model_pricing")
