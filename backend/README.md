# SDL Control Center – orchestration integration

This version uses a single YAML configuration file. No `.env` file or environment variables are required for normal setup.

## 1. Configure the application

Open:

`backend/config/orchestration_config.yaml`

Set the shared folder as mounted on the Control Center PC:

```yaml
paths:
  data_directory: data
  database: data/sdl_control.db
  shared_root: "Z:/SDL-SHARED"
```

Use a UNC path if preferred, for example:

```yaml
shared_root: "\\\\LAB-SERVER\\SDL-SHARED"
```

Local relative paths such as `data/sdl_control.db` are resolved relative to the `backend/` directory. Shared subdirectories are resolved relative to `shared_root`.

The same file contains:
- `paths`: local database/data paths and shared-folder directory names.
- `settings`: heartbeat staleness threshold and monitoring interval.
- `stations`: registered station IDs and their instruments.
- `routes`: mapping from experiment YAML techniques to station IDs.
- `operations`: mapping from experiment techniques to exact station operation names.

Edit this file to add or rename stations, instruments, routes, or operation names. Restart the backend after changing configuration; the configuration is loaded at application startup.

## 2. Default station routing

| Experiment operation | Station |
|---|---|
| Sputtering | `DEPOSITION-PC` |
| Sulfurization | `SULFURIZATION-PC` |
| ThorCam | `SULFURIZATION-PC` |
| Hyperspectral | `HYPERSPECTRAL-PC` |
| Raman | `RAMAN-PC` |
| Sheet resistance | `SHEET-RESISTANCE-PC` |
| XRD | `XRD-PC` |
| SEM-EDS | `SEM-EDS-PC` |
| Profilometry | `PROFILOMETRY-PC` |

Change these assignments in the `routes` section. Change instrument associations in `stations`. The `operations` section must match the operation names registered by the station agents.

## 3. Install and start the backend

```powershell
cd backend
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m app.seed
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

The SQLite database is created at the configured `paths.database` location. Keep this database when updating the application; do not delete it to install a new version.

## 4. Start the frontend

In a second terminal:

```powershell
cd frontend
npm install
npm run dev
```

Open `http://localhost:5173`. The Vite development server proxies `/api` requests to `http://127.0.0.1:8000`.

## 5. Shared folder structure

The backend uses the configured shared root and subdirectory names:

```text
SDL-SHARED/
├── experiments/
├── instructions/<MACHINE_ID>/
├── status/<MACHINE_ID>/
├── heartbeat/
│   ├── machines/<MACHINE_ID>.json
│   └── instruments/<INSTRUMENT_ID>.json
└── data/<EXPERIMENT_ID>/
```

The task instruction and status folders remain compatible with the file-based station protocol. Agents do not access the Control Center database.

## 6. Heartbeat JSON

Machine and instrument heartbeats are independent. Separate files are supported:

`heartbeat/machines/DEPOSITION-PC.json`

```json
{"timestamp":"2026-12-19T10:00:00Z","alive":true}
```

`heartbeat/instruments/SPUTTERING.json`

```json
{"timestamp":"2026-12-19T10:00:00Z","alive":true}
```

A combined heartbeat file is also supported:

```json
{
  "machines": {"DEPOSITION-PC": {"timestamp":"2026-12-19T10:00:00Z","alive":true}},
  "instruments": {"SPUTTERING": {"timestamp":"2026-12-19T10:00:00Z","alive":true}}
}
```

The default stale threshold is 45 seconds and is configured under `settings.heartbeat_stale_seconds`. Missing heartbeat data is not treated as online. Machine and instrument status are evaluated separately.

## 7. Experiment workflow

1. Import an experiment YAML through `POST /api/v1/experiments/import`.
2. Start it through `POST /api/v1/experiments/{experiment_id}/start`.
3. The orchestrator reads enabled deposition, post-processing and characterization entries and issues tasks sequentially.
4. It writes task JSON to `instructions/<MACHINE_ID>/`.
5. The task remains `pending` while the station waits for local sample-loading confirmation.
6. The station reports `running` only after confirmation and operation start.
7. The station writes its task status to `status/<MACHINE_ID>/<task_id>.json`.
8. After completion, the orchestrator issues the next eligible task.

Pause stops issuing new tasks only. Resume allows task issuance to continue. Abort permanently terminates the experiment workflow and prevents further task issuance. Already-issued station tasks are not remotely stopped. Instrument-level pause and abort remain local to the station.

## 8. API endpoints

- `GET /api/v1/health`
- `GET /api/v1/machines`
- `GET /api/v1/instruments`
- `GET /api/v1/experiments`
- `POST /api/v1/experiments/import`
- `POST /api/v1/experiments/{id}/start`
- `POST /api/v1/experiments/{id}/pause`
- `POST /api/v1/experiments/{id}/resume`
- `POST /api/v1/experiments/{id}/abort`
- `GET /api/v1/tasks`

Interactive API documentation: `http://localhost:8000/docs`.

## Demo simulator

Use `POST /api/v1/demo/setup` to create a demo machine, instrument, heartbeat files and a two-step demo experiment. Start the returned experiment through the normal experiment start endpoint. Use `POST /api/v1/demo/tasks/{task_id}/confirm` to simulate local sample confirmation (writes a station-style `running` status) and `POST /api/v1/demo/tasks/{task_id}/complete` to simulate completion and create a dummy result file. These endpoints only accept tasks assigned to `DEMO-PC`; they do not operate real hardware.
