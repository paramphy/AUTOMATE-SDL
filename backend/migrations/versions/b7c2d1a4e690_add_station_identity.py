"""Add logical Station identity to task routing."""
from alembic import op
import sqlalchemy as sa

revision = "b7c2d1a4e690"
down_revision = "a19f4c2d8e71"
branch_labels = None
depends_on = None


def upgrade():
    # A task dispatched under the old machine-keyed protocol must not be
    # silently reissued into a new Station inbox during a protocol cutover.
    connection = op.get_bind()
    active = connection.execute(
        sa.text(
            "SELECT task_id, status FROM tasks "
            "WHERE status NOT IN ('completed', 'failed', 'cancelled', 'skipped', 'aborted', 'stopped')"
        )
    ).fetchall()
    if active:
        examples = ", ".join(f"{task_id} ({status})" for task_id, status in active[:10])
        raise RuntimeError(
            "Station ID migration blocked: finish or manually reconcile all active "
            f"tasks before upgrading. Active tasks: {examples}"
        )

    op.add_column("tasks", sa.Column("station_id", sa.String(length=100), nullable=True))
    op.create_index("ix_tasks_station_id", "tasks", ["station_id"], unique=False)


def downgrade():
    op.drop_index("ix_tasks_station_id", table_name="tasks")
    op.drop_column("tasks", "station_id")
