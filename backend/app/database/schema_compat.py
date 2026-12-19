"""Small additive bootstrap for databases created by the previous Control Center build.

Alembic remains the migration history for future releases. This helper makes the
current release tolerant of the supplied pre-Alembic/unstamped SQLite database.
"""
from sqlalchemy import inspect, text
from app.database.session import engine, Base
from app import models  # noqa: F401 - register all ORM tables

COLUMNS = {
    'experiments': {
        'source_yaml': 'TEXT',
        'control_command': "VARCHAR(30) NOT NULL DEFAULT 'run'",
        'current_step_index': 'INTEGER NOT NULL DEFAULT 0',
    },
    'instruments': {
        'is_alive': 'BOOLEAN',
        'last_heartbeat': 'DATETIME',
    },
    'tasks': {
        'task_id': 'VARCHAR(120)',
        'step_id': 'VARCHAR(120)',
        'operation': 'VARCHAR(120)',
        'parameters': 'JSON',
        'destination': 'TEXT',
        'output_files': 'JSON',
        'error': 'TEXT',
        'started_at': 'DATETIME',
        'completed_at': 'DATETIME',
        'updated_at': 'DATETIME',
    },
}

def ensure_schema():
    Base.metadata.create_all(bind=engine)
    inspector=inspect(engine)
    with engine.begin() as conn:
        for table, columns in COLUMNS.items():
            existing={c['name'] for c in inspector.get_columns(table)}
            for name, sql_type in columns.items():
                if name not in existing:
                    conn.execute(text(f'ALTER TABLE {table} ADD COLUMN {name} {sql_type}'))
        conn.execute(text('CREATE UNIQUE INDEX IF NOT EXISTS ix_tasks_task_id ON tasks (task_id)'))
        # The uploaded baseline database was not consistently stamped by Alembic.
        # After ensuring the complete v0.4 schema, mark this known schema revision.
        conn.execute(text('CREATE TABLE IF NOT EXISTS alembic_version (version_num VARCHAR(32) NOT NULL PRIMARY KEY)'))
        current=conn.execute(text('SELECT version_num FROM alembic_version')).fetchone()
        if current is None:
            conn.execute(text("INSERT INTO alembic_version (version_num) VALUES ('a19f4c2d8e71')"))
        else:
            conn.execute(text("UPDATE alembic_version SET version_num='a19f4c2d8e71'"))
