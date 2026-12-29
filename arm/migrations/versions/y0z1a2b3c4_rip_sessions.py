"""Add ripping sessions, and the session a drive and a job are set to.

Runs on SQLite, MariaDB, MySQL and PostgreSQL. The two session_id columns
carry no foreign key: SQLite can't add one to an existing table, and the
API clears a drive's session when the session is deleted.

Revision ID: y0z1a2b3c4
Revises: x9y0z1a2b3
Create Date: 2026-12-29
"""
import json

import sqlalchemy as sa
from alembic import op

revision = "y0z1a2b3c4"
down_revision = "x9y0z1a2b3"
branch_labels = None
depends_on = None

# The sessions a database starts with. Kept here, not imported from the
# application, so this migration always inserts what it inserted when it
# was written. arm.services.sessions.DEFAULT_SESSIONS holds the same rows
# for databases that are built from the models.
DEFAULT_SESSIONS = (
    ("Movie", "movie", "Rips every title on the disc as a movie.", {}),
    ("Movie, main feature only", "movie", "Rips only the film and leaves the extras.", {"MAINFEATURE": True}),
    ("TV series", "series", "Rips each episode to its own file.", {}),
    ("Music, FLAC", "music", "Rips audio CDs to lossless FLAC.", {"AUDIO_FORMAT": "flac"}),
    ("Music, MP3", "music", "Rips audio CDs to MP3.", {"AUDIO_FORMAT": "mp3"}),
    ("Home movie", "home_movie", "Rips every title with no title lookup.", {"MINLENGTH": 0}),
    ("Disc image", "iso", "Copies the whole disc to one ISO file.", {}),
)


def upgrade():
    rip_session = op.create_table(
        "rip_session",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("name", sa.String(length=100), nullable=False, unique=True),
        sa.Column("description", sa.String(length=255), nullable=False, server_default=""),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("overrides", sa.Text(), nullable=False),
    )
    op.bulk_insert(rip_session, [
        {"name": name, "kind": kind, "description": description,
         "overrides": json.dumps(overrides, sort_keys=True)}
        for name, kind, description, overrides in DEFAULT_SESSIONS
    ])
    op.add_column("system_drives", sa.Column("session_id", sa.Integer(), nullable=True))
    op.add_column("job", sa.Column("session_id", sa.Integer(), nullable=True))


def downgrade():
    op.drop_column("job", "session_id")
    op.drop_column("system_drives", "session_id")
    op.drop_table("rip_session")
