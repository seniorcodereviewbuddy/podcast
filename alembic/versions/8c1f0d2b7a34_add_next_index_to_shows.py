"""Add next_index to shows

Revision ID: 8c1f0d2b7a34
Revises: 5ba77e74c697
Create Date: 2026-12-24 17:30:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "8c1f0d2b7a34"
down_revision: Union[str, Sequence[str], None] = "5ba77e74c697"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    with op.batch_alter_table("shows") as batch_op:
        batch_op.add_column(sa.Column("next_index", sa.Integer(), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table("shows") as batch_op:
        batch_op.drop_column("next_index")
