# AUTOMATE SDL

**Version 0.5.0**

AUTOMATE SDL combines the Campaign Manager integration, Control Center dashboard, instrument-aware campaign scheduling, and independently deployed station agents. The Control Center and orchestrator use SQLite and a shared-folder instruction/status protocol; station agents do not connect to the backend API or database.

The application is configured through `backend/config/orchestration_config.yaml`. No environment variables are required for normal setup.

## Campaign import and execution (v0.5.0)

Campaign Manager generates one campaign folder containing a master definition, a generation manifest, and one `experiment_setup.yaml` for every generated experiment. Set `paths.campaigns_root` to the parent folder used by Campaign Manager. The default configuration points to the laboratory's `SDL Plans` share.

Expected layout:

```text
SDL Plans/
└── <CAMPAIGN_ID>/
    ├── campaign_master.yaml
    ├── experiment_setup.yaml
    └── experiments/
        ├── generation_manifest.yaml
        ├── EXP_0001/experiment_setup.yaml
        ├── EXP_0002/experiment_setup.yaml
        └── ...
```

Open **Campaigns** in AUTOMATE SDL, select any valid folder from the campaign-folder dropdown, and choose **Import / re-import**. Previously imported folders remain selectable. Every import creates a new execution record with a distinct campaign run ID; the original Campaign Manager campaign ID is retained as `source_campaign_id`, and the run number is displayed in the Control Center. The backend reads the campaign master and imports every experiment listed in `experiments/generation_manifest.yaml`, in manifest order. It validates the referenced setup files and their IDs before saving any campaign records. Import does not regenerate experiments or modify the Campaign Manager files.\n\nFor every import, select an **Experimental data handling** policy:\n\n- **Create a new data folder**: allocate new campaign-scoped runtime experiment IDs and new output roots. Previous run data remains untouched.\n- **Reuse latest data folder**: allocate new runtime IDs but reuse the latest run's experiment data roots. Before reuse, each existing experiment data root is moved to a sibling backup named with the new run number and a unique token. No previous files are deleted. This option is refused while any previous run still has a pending, operator-waiting, running, or blocked station task.\n\nThe first import keeps the source campaign ID as its execution campaign ID for compatibility. Subsequent imports get distinct execution campaign IDs, while station instructions keep the original source campaign ID and include a separate `campaign_run_id`.

Campaigns are the unit of submission; experiments are the unit of execution; instrument tasks are the unit of station work. Steps within each experiment run sequentially. Different experiments in a campaign may progress concurrently when their next tasks require available, independently reserved instruments. A failed, blocked, or cancelled task pauses further campaign scheduling and requires an operator decision. The dashboard shows campaign-level status and progress together with instrument health. Experiment-specific workflow details remain on the Campaigns and Experiments pages.

If a station reports a failed, blocked, or cancelled task, campaign progression stops and the campaign is marked as needing attention. The failed experiment and error details are shown on the Campaigns page. The operator can:

- **Retry experiment**: issue a new task attempt for the failed workflow step. The original failed task remains in task history.
- **Skip experiment**: mark the failed experiment as skipped and proceed to the next manifest entry.
- **Stop campaign**: stop issuing new tasks for the campaign. Already-issued station tasks are not remotely interrupted.

Pause prevents new task issuance but does not interrupt tasks already issued to stations. The orchestrator continues monitoring their status while paused; a failure is still surfaced to the dashboard. Resume continues the queue. **Stop** preserves progress and task history and does not remotely interrupt already-issued station tasks. A stopped campaign can be restarted from the saved progress using **Restart campaign**; the Control Center reopens it and resumes only when no unresolved task failure requires operator attention. Restart does not recreate already-issued active tasks.

The **Experiments** tab shows 10 records per page initially. Pagination changes only the displayed records; all imported experiments remain in SQLite and in the campaign queue.

Campaign Manager experiment identifiers such as `EXP_0001` can repeat across campaigns. AUTOMATE SDL keeps the source identifier for display and uses a campaign-scoped runtime identifier internally to avoid database and task collisions. This runtime identifier is used in the shared data path.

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
- `GET /api/v1/experiments?offset=0&limit=10` (paginated; default 10)
- `GET /api/v1/campaigns`
- `GET /api/v1/campaigns/folders` (eligible folders under `campaigns_root`, with imported state)
- `POST /api/v1/campaigns/import` with `{ "campaign_folder": "<FOLDER_NAME>", "output_policy": "new_folder" }` (also accepts `replace_existing`; legacy `campaign_id` selector remains supported)
- `GET /api/v1/campaigns/{campaign_id}`
- `POST /api/v1/campaigns/{campaign_id}/start|pause|resume|stop|reopen`
- `POST /api/v1/campaigns/{campaign_id}/experiments/{experiment_id}/retry|skip|reopen|output-conflict`
- `GET /api/v1/campaigns/{campaign_id}/experiments?offset=0&limit=10`
- `POST /api/v1/experiments/import`
- `POST /api/v1/experiments/{id}/start`
- `POST /api/v1/experiments/{id}/pause`
- `POST /api/v1/experiments/{id}/resume`
- `POST /api/v1/experiments/{id}/abort`
- `GET /api/v1/tasks`

Interactive API documentation: `http://localhost:8000/docs`.

## Demo orchestration simulator (no laboratory hardware)

Open **Experiments** in the frontend and use **Create demo machine & experiment**. This creates a software-only `DEMO-PC`, a `DEMO-INSTRUMENT`, independent heartbeat JSON files, and a two-step demo experiment (`DEMO-ORCH-001`, then `DEMO-ORCH-002`, etc.). It does not contact or operate any real station.

1. Press **Run experiment** on the demo experiment.
2. The orchestrator publishes the first task to `instructions/DEMO-PC/`.
3. The task appears as `PENDING`. Press **Confirm sample loaded** to simulate the station's local user confirmation. The simulator writes a station-style `RUNNING` status JSON.
4. Press **Simulate completion** to write a `COMPLETED` status JSON and a small JSON result file.
5. The orchestrator then issues the second demo step. Repeat the confirmation and completion actions.
6. Try **Pause** while the second task is pending. The issued task remains available, but the orchestrator must not create another task. **Resume** allows workflow progression. **Abort** permanently closes the experiment workflow; it does not stop an already-issued demo task.

The simulator's confirm/complete buttons are only shown for `DEMO-PC` tasks. Real station tasks do not show these controls. Demo machine and instrument heartbeats are written separately under `heartbeat/machines/DEMO-PC.json` and `heartbeat/instruments/DEMO-INSTRUMENT.json`.

### Parallel campaign and instrument hand-off test

On the **Campaigns** page, use **Create parallel demo campaign**. It creates three campaign-managed experiments on one software-only `DEMO-PC`, sharing two virtual instruments: `DEMO-INSTRUMENT-A` and `DEMO-INSTRUMENT-B`. No real station agent or laboratory instrument is contacted.

1. Press **Start campaign**. The scheduler should issue two tasks in the same scheduling cycle: experiment 1 on instrument A and experiment 2 on instrument B. Experiment 3 also requests A, so it must remain queued with no task issued.
2. Open **Experiments**. For the first two tasks, press **Confirm sample loaded**. Both should become `RUNNING` while holding separate instrument reservations.
3. Press **Simulate completion** for either running task. On the next orchestration tick, that experiment should complete and the waiting third experiment should receive a task on the released instrument. The other original task should remain active.
4. Confirm the new task. There should again be two concurrently running tasks, one on each virtual instrument. Complete the remaining tasks to finish the campaign.

This is an end-to-end check of campaign scheduling, cross-experiment parallelism, per-instrument reservations, task status-file synchronization, completion, and reservation release. The simulator writes station-style task status files under `status/DEMO-PC/` and result JSON beneath each experiment's configured output destination. The existing single-experiment simulator remains available separately.


## Frontend refresh behaviour

Background polling updates data without replacing the page with a loading screen after the first successful load. This prevents the previous refresh cycle from remounting the page and jumping the scroll position to the top. Internal navigation links use React Router links rather than forcing a full browser reload.
