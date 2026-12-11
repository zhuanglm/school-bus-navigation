"""shared library of positions confirmed by a person

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-08

PRD 8.1: positions a person confirmed are offered as candidates on other Runs
of the same transport authority whose stop has the same normalised name. A
new table only; no existing table is rebuilt, so every trigger stays in place.
Plain text, no student data (owner's decision: addresses are not encrypted).
"""
from alembic import op
import sqlalchemy as sa

revision = '0003'
down_revision = '0002'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'location_library',
        sa.Column('id', sa.Text(), nullable=False),
        sa.Column('authority_id', sa.Text(), nullable=False),
        sa.Column('kind', sa.Text(), nullable=False),
        sa.Column('match_key', sa.Text(), nullable=False),
        sa.Column('name_raw', sa.Text(), nullable=False),
        sa.Column('role', sa.Text(), nullable=False),
        sa.Column('lon', sa.Float(), nullable=False),
        sa.Column('lat', sa.Float(), nullable=False),
        sa.Column('approach_dir', sa.Text(), nullable=True),
        sa.Column('source_version_id', sa.Text(), nullable=False),
        sa.Column('source_point_id', sa.Text(), nullable=False),
        sa.Column('decision_id', sa.Text(), nullable=False),
        sa.Column('confirmed_by', sa.Text(), nullable=False),
        sa.Column('confirmed_at', sa.Text(), nullable=False),
        sa.Column('rule_version', sa.Text(), nullable=False),
        sa.Column('created_at', sa.Text(), nullable=False),
        sa.Column('retired_at', sa.Text(), nullable=True),
        sa.CheckConstraint("kind IN ('ADDRESS', 'INTERSECTION', 'SCHOOL', 'NAME')",
                           name=op.f('ck_location_library_kind_enum')),
        sa.CheckConstraint('((lon IS NULL) = (lat IS NULL)) AND (lon IS NULL OR (lon BETWEEN -180 AND 180 '
                           'AND lat BETWEEN -90 AND 90))', name=op.f('ck_location_library_coords')),
        sa.ForeignKeyConstraint(['authority_id'], ['transport_authorities.id'],
                                name=op.f('fk_location_library_authority_id_transport_authorities')),
        sa.ForeignKeyConstraint(['source_version_id'], ['trip_versions.id'], ondelete='CASCADE',
                                name=op.f('fk_location_library_source_version_id_trip_versions')),
        sa.ForeignKeyConstraint(['source_point_id'], ['version_points.id'], ondelete='CASCADE',
                                name=op.f('fk_location_library_source_point_id_version_points')),
        sa.ForeignKeyConstraint(['decision_id'], ['point_decisions.id'], ondelete='CASCADE',
                                name=op.f('fk_location_library_decision_id_point_decisions')),
        sa.ForeignKeyConstraint(['confirmed_by'], ['users.id'],
                                name=op.f('fk_location_library_confirmed_by_users')),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_location_library')))
    op.create_index('ix_location_library_key', 'location_library', ['authority_id', 'match_key'])


def downgrade():
    op.drop_index('ix_location_library_key', table_name='location_library')
    op.drop_table('location_library')
