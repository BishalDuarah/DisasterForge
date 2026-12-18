"""create_application_generation_models

Revision ID: 5f3d9c1a7b2e
Revises: 394b990c3326
Create Date: 2026-09-09 07:10:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '5f3d9c1a7b2e'
down_revision: Union[str, None] = '394b990c3326'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table('application_generations',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('project_id', sa.Uuid(), nullable=False),
    sa.Column('source_plan_id', sa.Uuid(), nullable=False),
    sa.Column('source_plan_version', sa.Integer(), nullable=False),
    sa.Column('template_id', sa.Uuid(), nullable=False),
    sa.Column('technology_profile_id', sa.Uuid(), nullable=False),
    sa.Column('status', sa.String(length=50), nullable=False),
    sa.Column('specification', sa.JSON(), nullable=True),
    sa.Column('agent_type', sa.String(length=100), nullable=False),
    sa.Column('agent_version', sa.String(length=50), nullable=False),
    sa.Column('prompt_version', sa.String(length=50), nullable=False),
    sa.Column('provider', sa.String(length=50), nullable=False),
    sa.Column('model', sa.String(length=100), nullable=False),
    sa.Column('user_request', sa.String(length=2000), nullable=False),
    sa.Column('input_snapshot', sa.JSON(), nullable=False),
    sa.Column('started_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('completed_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('latency_ms', sa.Integer(), nullable=True),
    sa.Column('input_tokens', sa.Integer(), nullable=True),
    sa.Column('output_tokens', sa.Integer(), nullable=True),
    sa.Column('total_tokens', sa.Integer(), nullable=True),
    sa.Column('error_code', sa.String(length=100), nullable=True),
    sa.Column('error_message', sa.String(length=1000), nullable=True),
    sa.Column('created_by', sa.Uuid(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("status IN ('RUNNING', 'GENERATED', 'FAILED')", name='ck_application_generation_status'),
    sa.ForeignKeyConstraint(['created_by'], ['users.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['project_id', 'source_plan_id'], ['project_plans.project_id', 'project_plans.id'], ondelete='RESTRICT', name='fk_application_generations_source_plan_project_scope'),
    sa.ForeignKeyConstraint(['template_id'], ['application_templates.id'], ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['technology_profile_id'], ['technology_profiles.id'], ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_application_generations_project_id'), 'application_generations', ['project_id'], unique=False)
    op.create_index(op.f('ix_application_generations_source_plan_id'), 'application_generations', ['source_plan_id'], unique=False)
    op.create_index(op.f('ix_application_generations_template_id'), 'application_generations', ['template_id'], unique=False)
    op.create_index(op.f('ix_application_generations_technology_profile_id'), 'application_generations', ['technology_profile_id'], unique=False)
    op.create_index(op.f('ix_application_generations_created_by'), 'application_generations', ['created_by'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_application_generations_created_by'), table_name='application_generations')
    op.drop_index(op.f('ix_application_generations_technology_profile_id'), table_name='application_generations')
    op.drop_index(op.f('ix_application_generations_template_id'), table_name='application_generations')
    op.drop_index(op.f('ix_application_generations_source_plan_id'), table_name='application_generations')
    op.drop_index(op.f('ix_application_generations_project_id'), table_name='application_generations')
    op.drop_table('application_generations')