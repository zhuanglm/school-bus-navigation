"""versions of declarative parser format configs

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-10

docs/PARSER-PLUGINS.md 2.6: one row per config version, at most one ENABLED per
format. Built-in configs ship in backend/parser_configs and are not copied here;
an ENABLED row replaces the built-in of the same format_id. A new table only;
no existing table is rebuilt. Patterns only, no student data.
"""
from alembic import op
import sqlalchemy as sa

revision = '0004'
down_revision = '0003'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'parser_configs',
        sa.Column('id', sa.Text(), nullable=False),
        sa.Column('format_id', sa.Text(), nullable=False),
        sa.Column('version', sa.Integer(), nullable=False),
        sa.Column('yaml_text', sa.Text(), nullable=False),
        sa.Column('sha256', sa.Text(), nullable=False),
        sa.Column('state', sa.Text(), nullable=False),
        sa.Column('created_by', sa.Text(), nullable=False),
        sa.Column('created_at', sa.Text(), nullable=False),
        sa.Column('reviewed_by', sa.Text(), nullable=True),
        sa.Column('reviewed_at', sa.Text(), nullable=True),
        sa.Column('enabled_by', sa.Text(), nullable=True),
        sa.Column('enabled_at', sa.Text(), nullable=True),
        sa.Column('retired_at', sa.Text(), nullable=True),
        sa.Column('validation_json', sa.Text(), nullable=True),
        sa.CheckConstraint("state IN ('DRAFT', 'TESTED', 'ENABLED', 'RETIRED')",
                           name=op.f('ck_parser_configs_state_enum')),
        sa.CheckConstraint("state <> 'ENABLED' OR (enabled_by IS NOT NULL AND enabled_at IS NOT NULL)",
                           name=op.f('ck_parser_configs_enabled_recorded')),
        sa.ForeignKeyConstraint(['created_by'], ['users.id'], name=op.f('fk_parser_configs_created_by_users')),
        sa.ForeignKeyConstraint(['reviewed_by'], ['users.id'], name=op.f('fk_parser_configs_reviewed_by_users')),
        sa.ForeignKeyConstraint(['enabled_by'], ['users.id'], name=op.f('fk_parser_configs_enabled_by_users')),
        sa.UniqueConstraint('format_id', 'version', name=op.f('uq_parser_configs_format_id_version')),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_parser_configs')))
    op.create_index('ux_parser_configs_enabled', 'parser_configs', ['format_id'], unique=True,
                    sqlite_where=sa.text("state = 'ENABLED'"), postgresql_where=sa.text("state = 'ENABLED'"))


def downgrade():
    op.drop_index('ux_parser_configs_enabled', table_name='parser_configs')
    op.drop_table('parser_configs')
