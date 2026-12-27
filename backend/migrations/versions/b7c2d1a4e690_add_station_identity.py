"""Add logical Station identity to task routing."""
from alembic import op
import sqlalchemy as sa

revision = "b7c2d1a4e690"
down_revision = "a19f4c2d8e71"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("tasks", sa.Column("station_id", sa.String(length=100), nullable=True))
    op.create_index("ix_tasks_station_id", "tasks", ["station_id"], unique=False)


def downgrade():
    op.drop_index("ix_tasks_station_id", table_name="tasks")
    op.drop_column("tasks", "station_id")
