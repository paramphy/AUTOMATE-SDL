# SDL Control Center architecture — v0.2

```text
Browser (React + TypeScript)
          |
          | HTTP GET /api/v1/*
          v
FastAPI backend
          |
          | SQLAlchemy
          v
SQLite database (backend host local disk)
```

The frontend does not connect to SQLite directly. The backend is the only database client. Scientific raw data remains in experiment storage; the database should hold metadata and file references, not large hyperspectral cubes or raw measurement archives.

The current API is read-oriented except for the machine registration endpoint. No instrument process, agent, orchestration, or hardware-control connection is implemented.


## Database schema management

Alembic owns schema changes. On a fresh installation, run `alembic upgrade head` from `backend/`. Do not use SQLAlchemy `create_all()` at application startup. For an existing v0.2 database created by the original starter, back it up and stamp the initial revision once; see the root README.
