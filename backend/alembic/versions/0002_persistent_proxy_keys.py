"""Add encrypted storage for stable proxy keys.

Revision ID: 0002
"""

import sqlalchemy as sa

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("api_keys", sa.Column("key_ciphertext", sa.String(512), nullable=True))


def downgrade():
    op.drop_column("api_keys", "key_ciphertext")
