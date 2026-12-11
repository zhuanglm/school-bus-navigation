"""automatic point checks, kept apart from human decisions

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-08

Exception-only review (docs/REVIEW-UX-CORRECTIONS.md): the recheck worker
records its own location result per point. These columns are never a user
decision; location_state / current_decision_id stay the human record. Plain
ADD COLUMN keeps every 0001 trigger in place (no table rebuild).
"""
from alembic import op
import sqlalchemy as sa

revision = '0002'
down_revision = '0001'
branch_labels = None
depends_on = None

COLUMNS = (('auto_state', sa.Text()),          # NORMAL | REVIEW | UNAVAILABLE, NULL before the first check
           ('auto_lon', sa.Float()), ('auto_lat', sa.Float()),
           ('auto_detail_json', sa.Text()),    # reason, both positions, unrounded distance, candidate id
           ('auto_rule', sa.Text()),           # rule / algorithm version that produced it
           ('auto_input_hash', sa.Text()),     # whole-Run input it was computed for
           ('auto_checked_at', sa.Text()))


def upgrade():
    for name, kind in COLUMNS:
        op.add_column('version_points', sa.Column(name, kind, nullable=True))


def downgrade():
    for name, _ in reversed(COLUMNS):
        op.drop_column('version_points', name)
