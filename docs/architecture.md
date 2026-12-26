# AUTOMATE SDL architecture — file-driven orchestration

```text
Browser (React + TypeScript)
          | authenticated HTTP API
          v
FastAPI Control Center + Orchestrator
          |                        \
          | SQLAlchemy             \\ atomic JSON instruction/status files
          v                          \\
SQLite (backend host)                Station agents (instrument PCs)
                                         |
                                         v
                                  Physical instruments
```

The Control Center and orchestrator are the only SQLite clients. Independent station agents do not call the backend API, connect to the database, or use sockets; they communicate exclusively through the configured shared folder. They claim instructions with same-folder atomic renames, publish status files, and refresh their own instrument heartbeats while operations or operator dialogs block the station loop.

## Task dispatch and recovery

The orchestrator first commits a task and its `dispatch_pending` state. A separate dispatch pass then publishes the instruction using that stable task ID. If the process stops between the database commit and the file write, the task remains dispatchable. If the file was written before a failure, the next pass checks the same instruction, claimed, and status paths and reconciles them instead of creating a new task ID. An operator may mark a stranded running task failed only after confirming that the instrument heartbeat is stale and physically checking that no operation remains active.

Stop cancels only tasks that are verifiably unissued. It does not interrupt an operation already published to or claimed by a station. Machine liveness is derived from the machine heartbeat or any fresh configured instrument heartbeat; instrument readiness remains independent.

## Database schema management

The application uses its SQLAlchemy metadata and additive compatibility updates in `backend/app/database/schema_compat.py` for the current SQLite installation. Back up the local database before upgrading the application. Do not run the test suite against the lab installation: API tests use an isolated temporary database and disable the background scheduler.
