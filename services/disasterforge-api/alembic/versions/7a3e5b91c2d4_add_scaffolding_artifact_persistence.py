"""add_scaffolding_artifact_persistence

Revision ID: 7a3e5b91c2d4
Revises: 5f3d9c1a7b2e
Create Date: 2026-09-11 09:00:00.000000

Sprint 5.5E — Artifact persistence for the scaffolding lifecycle.

Adds authoritative generation linkage plus content fingerprint metadata to
``application_artifacts``:

  * ``generation_id`` — the ``ApplicationGeneration`` that materialized the
    artifact (NULL for legacy / manually created records).
  * ``size`` — byte size of the on-disk artifact.
  * ``sha256`` — SHA-256 hex digest of the artifact content.

Uniqueness changes:

  * The original global constraint ``uq_application_artifact_path``
    (``application_id + artifact_path``) is replaced by a **partial** unique
    index that only applies to records without a generation
    (``generation_id IS NULL``). This preserves Sprint 5.1 behaviour for
    legacy artifacts while allowing different generations to persist the same
    relative path independently.
  * A new **partial** unique index
    ``uq_application_artifact_generation_path``
    (``generation_id + artifact_path``) enforces idempotency within a single
    generation.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '7a3e5b91c2d4'
down_revision: Union[str, None] = '5f3d9c1a7b2e'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        'application_artifacts',
        sa.Column('generation_id', sa.Uuid(), nullable=True),
    )
    op.add_column(
        'application_artifacts',
        sa.Column('size', sa.BigInteger(), nullable=True),
    )
    op.add_column(
        'application_artifacts',
        sa.Column('sha256', sa.String(length=64), nullable=True),
    )
    op.create_foreign_key(
        'fk_application_artifacts_generation_id',
        'application_artifacts',
        'application_generations',
        ['generation_id'],
        ['id'],
        ondelete='SET NULL',
    )
    op.create_index(
        op.f('ix_application_artifacts_generation_id'),
        'application_artifacts',
        ['generation_id'],
        unique=False,
    )
    op.drop_constraint(
        'uq_application_artifact_path',
        'application_artifacts',
        type_='unique',
    )
    op.create_index(
        'uq_application_artifact_path',
        'application_artifacts',
        ['application_id', 'artifact_path'],
        unique=True,
        postgresql_where=sa.text('generation_id IS NULL'),
    )
    op.create_index(
        'uq_application_artifact_generation_path',
        'application_artifacts',
        ['generation_id', 'artifact_path'],
        unique=True,
        postgresql_where=sa.text('generation_id IS NOT NULL'),
    )


def downgrade() -> None:
    op.drop_index(
        'uq_application_artifact_generation_path',
        table_name='application_artifacts',
    )
    op.drop_index(
        'uq_application_artifact_path',
        table_name='application_artifacts',
    )
    op.create_unique_constraint(
        'uq_application_artifact_path',
        'application_artifacts',
        ['application_id', 'artifact_path'],
    )
    op.drop_index(
        op.f('ix_application_artifacts_generation_id'),
        table_name='application_artifacts',
    )
    op.drop_constraint(
        'fk_application_artifacts_generation_id',
        'application_artifacts',
        type_='foreignkey',
    )
    op.drop_column('application_artifacts', 'sha256')
    op.drop_column('application_artifacts', 'size')
    op.drop_column('application_artifacts', 'generation_id')