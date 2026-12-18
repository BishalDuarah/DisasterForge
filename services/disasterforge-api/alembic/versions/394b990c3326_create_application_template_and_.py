"""create application template and technology profile models

Revision ID: 394b990c3326
Revises: e2c9fecfe9d9
Create Date: 2026-09-07 15:48:07.962937

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '394b990c3326'
down_revision: Union[str, None] = 'e2c9fecfe9d9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table('application_templates',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('code', sa.String(length=100), nullable=False),
    sa.Column('name', sa.String(length=255), nullable=False),
    sa.Column('description', sa.String(length=1000), nullable=True),
    sa.Column('version', sa.String(length=50), nullable=False),
    sa.Column('configuration', sa.JSON(), nullable=True),
    sa.Column('status', sa.String(length=50), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("status IN ('ACTIVE', 'INACTIVE')", name='ck_application_template_status'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('code', 'version', name='uq_application_template_code_version')
    )
    op.create_table('technology_profiles',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('code', sa.String(length=100), nullable=False),
    sa.Column('name', sa.String(length=255), nullable=False),
    sa.Column('description', sa.String(length=1000), nullable=True),
    sa.Column('version', sa.String(length=50), nullable=False),
    sa.Column('configuration', sa.JSON(), nullable=True),
    sa.Column('status', sa.String(length=50), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("status IN ('ACTIVE', 'INACTIVE')", name='ck_technology_profile_status'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('code', 'version', name='uq_technology_profile_code_version')
    )
    op.create_table('application_template_profiles',
    sa.Column('template_id', sa.Uuid(), nullable=False),
    sa.Column('profile_id', sa.Uuid(), nullable=False),
    sa.ForeignKeyConstraint(['profile_id'], ['technology_profiles.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['template_id'], ['application_templates.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('template_id', 'profile_id')
    )
    op.add_column('applications', sa.Column('template_id', sa.Uuid(), nullable=True))
    op.add_column('applications', sa.Column('technology_profile_id', sa.Uuid(), nullable=True))
    op.create_index(op.f('ix_applications_technology_profile_id'), 'applications', ['technology_profile_id'], unique=False)
    op.create_index(op.f('ix_applications_template_id'), 'applications', ['template_id'], unique=False)
    op.create_foreign_key('fk_applications_technology_profile_id', 'applications', 'technology_profiles', ['technology_profile_id'], ['id'], ondelete='RESTRICT')
    op.create_foreign_key('fk_applications_template_id', 'applications', 'application_templates', ['template_id'], ['id'], ondelete='RESTRICT')


def downgrade() -> None:
    op.drop_constraint('fk_applications_template_id', 'applications', type_='foreignkey')
    op.drop_constraint('fk_applications_technology_profile_id', 'applications', type_='foreignkey')
    op.drop_index(op.f('ix_applications_template_id'), table_name='applications')
    op.drop_index(op.f('ix_applications_technology_profile_id'), table_name='applications')
    op.drop_column('applications', 'technology_profile_id')
    op.drop_column('applications', 'template_id')
    op.drop_table('application_template_profiles')
    op.drop_table('technology_profiles')
    op.drop_table('application_templates')