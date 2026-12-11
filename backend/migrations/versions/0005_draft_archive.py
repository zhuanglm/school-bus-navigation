"""archive drafts replaced by a newer upload

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-10

trip_versions.archived_at / replaced_by_version_id: a draft replaced by a newer
upload of the same trip leaves review and is kept as history. Added with plain
ALTER TABLE ADD COLUMN, so the table and its triggers are not rebuilt.

version_run_notes was added to 0004 during development. A database migrated to
0004 before that change lacks the table, so it is created here when missing.
"""
from alembic import op
import sqlalchemy as sa

revision = '0005'
down_revision = '0004'
branch_labels = None
depends_on = None


def upgrade():
    if 'version_run_notes' not in sa.inspect(op.get_bind()).get_table_names():
        op.create_table(
            'version_run_notes',
            sa.Column('id', sa.Text(), nullable=False),
            sa.Column('version_id', sa.Text(), nullable=False),
            sa.Column('enc_note', sa.LargeBinary(), nullable=False),
            sa.Column('key_version', sa.Integer(), nullable=False),
            sa.ForeignKeyConstraint(['version_id'], ['trip_versions.id'], ondelete='CASCADE',
                                    name=op.f('fk_version_run_notes_version_id_trip_versions')),
            sa.UniqueConstraint('version_id', name=op.f('uq_version_run_notes_version_id')),
            sa.PrimaryKeyConstraint('id', name=op.f('pk_version_run_notes')))
    op.add_column('trip_versions', sa.Column('archived_at', sa.Text(), nullable=True))
    op.add_column('trip_versions', sa.Column('replaced_by_version_id', sa.Text(), nullable=True))


def downgrade():
    # version_run_notes belongs to 0004 and stays.
    op.execute('ALTER TABLE trip_versions DROP COLUMN replaced_by_version_id')
    op.execute('ALTER TABLE trip_versions DROP COLUMN archived_at')
