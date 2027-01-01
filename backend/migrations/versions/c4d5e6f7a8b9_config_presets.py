"""add global service config presets

Revision ID: c4d5e6f7a8b9
Revises: b3c4d5e6f7a8
Create Date: 2027-01-02 00:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import sqlmodel


revision: str = 'c4d5e6f7a8b9'
down_revision: Union[str, Sequence[str], None] = 'b3c4d5e6f7a8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'config_presets',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('service', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('name', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('description', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('config_json', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('is_default', sa.Integer(), nullable=False),
        sa.Column('created_at', sa.Integer(), nullable=False),
        sa.Column('updated_at', sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('service', 'name', name='uq_config_preset_service_name'),
    )
    with op.batch_alter_table('config_presets', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('idx_config_presets_service'), ['service'], unique=False)

    with op.batch_alter_table('server_services', schema=None) as batch_op:
        batch_op.add_column(sa.Column(
            'config_mode', sqlmodel.sql.sqltypes.AutoString(),
            nullable=False, server_default='custom',
        ))
        batch_op.add_column(sa.Column('preset_id', sa.Integer(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('server_services', schema=None) as batch_op:
        batch_op.drop_column('preset_id')
        batch_op.drop_column('config_mode')
    with op.batch_alter_table('config_presets', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('idx_config_presets_service'))
    op.drop_table('config_presets')
