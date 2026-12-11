"""Google sign-in: provider identities, sign-in attempts and server-side sessions

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-10

ARCHITECTURE 8.4. New tables only; existing tables are not changed. The temporary
admin account and all its data stay as they are.
"""
from alembic import op
import sqlalchemy as sa

revision = '0006'
down_revision = '0005'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'user_identities',
        sa.Column('id', sa.Text(), nullable=False),
        sa.Column('user_id', sa.Text(), nullable=False),
        sa.Column('provider', sa.Text(), nullable=False),
        sa.Column('subject', sa.Text(), nullable=False),
        sa.Column('email', sa.Text(), nullable=True),
        sa.Column('display_name', sa.Text(), nullable=True),
        sa.Column('created_at', sa.Text(), nullable=False),
        sa.Column('last_login_at', sa.Text(), nullable=False),
        sa.CheckConstraint('length(trim(subject)) > 0', name=op.f('ck_user_identities_subject_nonblank')),
        sa.CheckConstraint("provider IN ('google')", name=op.f('ck_user_identities_provider_enum')),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_user_identities_user_id_users')),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_user_identities')),
        sa.UniqueConstraint('provider', 'subject', name=op.f('uq_user_identities_provider_subject')))
    op.create_table(
        'oidc_login_states',
        sa.Column('id', sa.Text(), nullable=False),
        sa.Column('purpose', sa.Text(), nullable=False),
        sa.Column('provider', sa.Text(), nullable=False),
        sa.Column('state_hash', sa.Text(), nullable=False),
        sa.Column('browser_hash', sa.Text(), nullable=False),
        sa.Column('nonce', sa.Text(), nullable=True),
        sa.Column('code_verifier', sa.Text(), nullable=True),
        sa.Column('subject', sa.Text(), nullable=True),
        sa.Column('email', sa.Text(), nullable=True),
        sa.Column('display_name', sa.Text(), nullable=True),
        sa.Column('created_at', sa.Text(), nullable=False),
        sa.Column('expires_at', sa.Text(), nullable=False),
        sa.Column('consumed_at', sa.Text(), nullable=True),
        sa.CheckConstraint("purpose IN ('LOGIN', 'REGISTER')", name=op.f('ck_oidc_login_states_purpose_enum')),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_oidc_login_states')),
        sa.UniqueConstraint('state_hash', name=op.f('uq_oidc_login_states_state_hash')))
    op.create_table(
        'user_sessions',
        sa.Column('id', sa.Text(), nullable=False),
        sa.Column('token_hash', sa.Text(), nullable=False),
        sa.Column('user_id', sa.Text(), nullable=False),
        sa.Column('method', sa.Text(), nullable=False),
        sa.Column('created_at', sa.Text(), nullable=False),
        sa.Column('expires_at', sa.Text(), nullable=False),
        sa.Column('revoked_at', sa.Text(), nullable=True),
        sa.CheckConstraint("method IN ('google', 'password')", name=op.f('ck_user_sessions_method_enum')),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_user_sessions_user_id_users')),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_user_sessions')),
        sa.UniqueConstraint('token_hash', name=op.f('uq_user_sessions_token_hash')))


def downgrade():
    op.drop_table('user_sessions')
    op.drop_table('oidc_login_states')
    op.drop_table('user_identities')
