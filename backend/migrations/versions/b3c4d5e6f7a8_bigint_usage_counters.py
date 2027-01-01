"""use bigint for usage and resource counters

Revision ID: b3c4d5e6f7a8
Revises: a1b2c3d4e5f6
Create Date: 2027-01-01 23:00:00.000000

PostgreSQL INTEGER is 32-bit and overflows for byte counters such as disk/RAM
totals, cumulative network traffic and per-user data limits. SQLite integers
are already 64-bit, so the type change only needs DDL on PostgreSQL.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'b3c4d5e6f7a8'
down_revision: Union[str, Sequence[str], None] = 'a1b2c3d4e5f6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_BIGINT_COLUMNS: dict[str, list[tuple[str, bool]]] = {
    "server_history": [
        ("mem_total", True),
        ("mem_used", True),
        ("disk_total", True),
        ("disk_used", True),
        ("net_rx", True),
        ("net_tx", True),
        ("awg_rx", False),
        ("awg_tx", False),
    ],
    "peers": [
        ("last_rx", False),
        ("last_tx", False),
    ],
    "samples": [
        ("rx", False),
        ("tx", False),
        ("rx_delta", False),
        ("tx_delta", False),
    ],
    "snapshots": [
        ("rx_total", False),
        ("tx_total", False),
        ("rx_delta", False),
        ("tx_delta", False),
    ],
    "panel_users": [
        ("data_limit_bytes", False),
    ],
}


def upgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    for table, columns in _BIGINT_COLUMNS.items():
        for column, nullable in columns:
            op.alter_column(
                table,
                column,
                existing_type=sa.Integer(),
                type_=sa.BigInteger(),
                existing_nullable=nullable,
            )


def downgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    for table, columns in _BIGINT_COLUMNS.items():
        for column, nullable in columns:
            op.alter_column(
                table,
                column,
                existing_type=sa.BigInteger(),
                type_=sa.Integer(),
                existing_nullable=nullable,
            )
