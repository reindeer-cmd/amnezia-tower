"""add server ssh auth method

Revision ID: 8f3c1b2d4e5a
Revises: 363a02a2d3c0
Create Date: 2027-01-01 19:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import sqlmodel


# revision identifiers, used by Alembic.
revision: str = '8f3c1b2d4e5a'
down_revision: Union[str, Sequence[str], None] = '363a02a2d3c0'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('servers', schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                'ssh_auth',
                sqlmodel.sql.sqltypes.AutoString(),
                nullable=False,
                server_default='password',
            )
        )


def downgrade() -> None:
    with op.batch_alter_table('servers', schema=None) as batch_op:
        batch_op.drop_column('ssh_auth')
