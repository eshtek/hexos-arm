"""Keep what TheDiscDB knows about a job's disc

Revision ID: z1a2b3c4d5
Revises: y0z1a2b3c4
Create Date: 2026-12-29

One nullable text column on job. A disc found in TheDiscDB
(arm.services.discdb) has its match stored here as JSON, so the titles can
be named once they are scanned. No existing row is changed.
"""
import sqlalchemy as sa
from alembic import op

revision = "z1a2b3c4d5"
down_revision = "y0z1a2b3c4"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("job", sa.Column("disc_match", sa.Text(), nullable=True))


def downgrade():
    op.drop_column("job", "disc_match")
