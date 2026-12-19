"""Add orchestration workflow and instrument heartbeat fields"""
from alembic import op
import sqlalchemy as sa

revision = "a19f4c2d8e71"
down_revision = "cd27eb8c090a"
branch_labels = None
depends_on = None

def upgrade():
    op.add_column("experiments", sa.Column("source_yaml", sa.Text(), nullable=True))
    op.add_column("experiments", sa.Column("control_command", sa.String(length=30), nullable=False, server_default="run"))
    op.add_column("experiments", sa.Column("current_step_index", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("instruments", sa.Column("is_alive", sa.Boolean(), nullable=True))
    op.add_column("instruments", sa.Column("last_heartbeat", sa.DateTime(timezone=True), nullable=True))
    op.add_column("tasks", sa.Column("task_id", sa.String(length=120), nullable=True))
    op.create_index("ix_tasks_task_id", "tasks", ["task_id"], unique=True)
    op.add_column("tasks", sa.Column("step_id", sa.String(length=120), nullable=True))
    op.add_column("tasks", sa.Column("operation", sa.String(length=120), nullable=True))
    op.add_column("tasks", sa.Column("parameters", sa.JSON(), nullable=True))
    op.add_column("tasks", sa.Column("destination", sa.Text(), nullable=True))
    op.add_column("tasks", sa.Column("output_files", sa.JSON(), nullable=True))
    op.add_column("tasks", sa.Column("error", sa.Text(), nullable=True))
    op.add_column("tasks", sa.Column("started_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("tasks", sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("tasks", sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True))

def downgrade():
    for col in ["updated_at", "completed_at", "started_at", "error", "output_files", "destination", "parameters", "operation", "step_id"]:
        op.drop_column("tasks", col)
    op.drop_index("ix_tasks_task_id", table_name="tasks")
    op.drop_column("tasks", "task_id")
    op.drop_column("instruments", "last_heartbeat")
    op.drop_column("instruments", "is_alive")
    op.drop_column("experiments", "current_step_index")
    op.drop_column("experiments", "control_command")
    op.drop_column("experiments", "source_yaml")
