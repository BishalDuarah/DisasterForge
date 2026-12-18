"""create_application_generation_models

Revision ID: e2c9fecfe9d9
Revises: 05dd01c9ce9b
Create Date: 2026-09-06 19:47:22.262085

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'e2c9fecfe9d9'
down_revision: Union[str, None] = '05dd01c9ce9b'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Unique index supporting the composite project-scope foreign key on
    # applications: (project_id, source_plan_id) -> project_plans(project_id, id).
    op.create_index('uq_project_plans_project_id_id', 'project_plans', ['project_id', 'id'], unique=True)
    op.create_table('applications',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('project_id', sa.Uuid(), nullable=False),
    sa.Column('source_plan_id', sa.Uuid(), nullable=True),
    sa.Column('name', sa.String(length=255), nullable=False),
    sa.Column('description', sa.String(length=2000), nullable=True),
    sa.Column('status', sa.String(length=50), nullable=False),
    sa.Column('created_by', sa.Uuid(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("status IN ('DRAFT', 'GENERATING', 'GENERATED', 'FAILED')", name='ck_application_status'),
    sa.ForeignKeyConstraint(['created_by'], ['users.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['project_id', 'source_plan_id'], ['project_plans.project_id', 'project_plans.id'], ondelete='RESTRICT', name='fk_applications_source_plan_project_scope'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_applications_created_by'), 'applications', ['created_by'], unique=False)
    op.create_index(op.f('ix_applications_project_id'), 'applications', ['project_id'], unique=False)
    op.create_index(op.f('ix_applications_source_plan_id'), 'applications', ['source_plan_id'], unique=False)
    op.create_table('application_modules',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('application_id', sa.Uuid(), nullable=False),
    sa.Column('module_code', sa.String(length=50), nullable=False),
    sa.Column('name', sa.String(length=255), nullable=False),
    sa.Column('description', sa.String(length=1000), nullable=True),
    sa.Column('module_type', sa.String(length=100), nullable=True),
    sa.Column('source_task_id', sa.Uuid(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['application_id'], ['applications.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['source_task_id'], ['project_tasks.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('application_id', 'module_code', name='uq_application_module_code')
    )
    op.create_index(op.f('ix_application_modules_application_id'), 'application_modules', ['application_id'], unique=False)
    op.create_index(op.f('ix_application_modules_source_task_id'), 'application_modules', ['source_task_id'], unique=False)
    op.create_table('application_artifacts',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('application_id', sa.Uuid(), nullable=False),
    sa.Column('module_id', sa.Uuid(), nullable=True),
    sa.Column('source_task_id', sa.Uuid(), nullable=True),
    sa.Column('artifact_path', sa.String(length=500), nullable=False),
    sa.Column('artifact_type', sa.String(length=100), nullable=True),
    sa.Column('content_metadata', sa.JSON(), nullable=True),
    sa.Column('status', sa.String(length=50), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("status IN ('PENDING', 'GENERATED', 'FAILED')", name='ck_application_artifact_status'),
    sa.ForeignKeyConstraint(['application_id'], ['applications.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['module_id'], ['application_modules.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['source_task_id'], ['project_tasks.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('application_id', 'artifact_path', name='uq_application_artifact_path')
    )
    op.create_index(op.f('ix_application_artifacts_application_id'), 'application_artifacts', ['application_id'], unique=False)
    op.create_index(op.f('ix_application_artifacts_module_id'), 'application_artifacts', ['module_id'], unique=False)
    op.create_index(op.f('ix_application_artifacts_source_task_id'), 'application_artifacts', ['source_task_id'], unique=False)
    # ### end Alembic commands ###


def downgrade() -> None:
    # ### commands auto generated by Alembic - please adjust! ###
    op.drop_index(op.f('ix_application_artifacts_source_task_id'), table_name='application_artifacts')
    op.drop_index(op.f('ix_application_artifacts_module_id'), table_name='application_artifacts')
    op.drop_index(op.f('ix_application_artifacts_application_id'), table_name='application_artifacts')
    op.drop_table('application_artifacts')
    op.drop_index(op.f('ix_application_modules_source_task_id'), table_name='application_modules')
    op.drop_index(op.f('ix_application_modules_application_id'), table_name='application_modules')
    op.drop_table('application_modules')
    op.drop_index(op.f('ix_applications_source_plan_id'), table_name='applications')
    op.drop_index(op.f('ix_applications_project_id'), table_name='applications')
    op.drop_index(op.f('ix_applications_created_by'), table_name='applications')
    op.drop_table('applications')
    op.drop_index(op.f('uq_project_plans_project_id_id'), table_name='project_plans')
    # ### end Alembic commands ###