# Detailed AUTOMATE SDL Reference

> This page preserves the detailed operational and implementation reference. For routine use, start with the focused guides in the documentation navigation.

**Version:** 0.5.0  
**Status:** Feature-frozen; focus is on installation, verification, and stability.

AUTOMATE SDL is a campaign execution and laboratory orchestration system. It connects the Campaign Manager workflow to a Control Center, coordinates instrument tasks, and monitors independently deployed station agents.

The repository contains:

- **Control Center:** React + TypeScript frontend and FastAPI backend with a local SQLite database.
- **Orchestrator:** Runs with the backend and coordinates campaign/experiment workflows.
- **Station agents:** Independent software deployed on instrument computers.
- **Shared-folder protocol:** The Control Center/orchestrator and station agents exchange task instructions, status files, and heartbeat files through a shared folder. Station agents do not connect directly to the Control Center API or SQLite database.

The main configuration file is:

`backend/config/orchestration_config.yaml`

The configuration is loaded when the backend starts. Restart the backend after changing it.

## Contents

1. [Architecture and operating rules](#1-architecture-and-operating-rules)
2. [Fresh installation](#2-fresh-installation)
3. [Configuration](#3-configuration)
4. [Start the application](#4-start-the-application)
5. [Fresh installation versus upgrade](#5-fresh-installation-versus-upgrade)
6. [Shared-folder layout](#6-shared-folder-layout)
7. [Campaign import and execution](#7-campaign-import-and-execution)
8. [Demo simulator](#8-demo-simulator)
9. [Control Center pages](#9-control-center-pages)
10. [API endpoints](#10-api-endpoints)
11. [Operational checks and troubleshooting](#11-operational-checks-and-troubleshooting)

---

## 1. Architecture and operating rules

### Execution model

- A **campaign** is the unit of submission and scheduling.
- An **experiment** is the unit of workflow execution.
- An **instrument task** is the unit of work sent to a station agent.
- Steps within one experiment execute sequentially.
- Different experiments in a campaign may run concurrently when their next steps require different, available instruments.
- An instrument is reserved while its task is pending, awaiting operator confirmation, running, or blocked. A terminal task releases the reservation.

### Control semantics

These controls affect workflow orchestration. They do not remotely interrupt an operation already running on an instrument.

| Control | Orchestrator behaviour |
|---|---|
| Campaign/experiment Pause | Stops issuing new tasks. Already-issued tasks continue to be monitored and may finish. |
| Campaign Resume | Allows the campaign queue to continue. |
| Campaign Stop | Stops issuing further campaign tasks and preserves progress/history. Already-issued station tasks may continue. |
| Campaign Restart | Reopens a stopped campaign and resumes it only when the saved state permits. |
| Standalone experiment Abort | Permanently terminates that experiment workflow and prevents further task issuance. |
| Station-level pause/abort | Performed locally at the instrument station. |

A failed, blocked, or cancelled task requires operator attention. Campaign progression pauses according to the configured failure policy.

---

## 2. Fresh installation

These instructions create a clean Control Center installation with a new local SQLite database. They do not erase the existing shared storage or Campaign Manager source folders.

### 2.1 Before installing

On the existing installation:

1. Stop the backend and frontend.
2. Back up `backend/config/orchestration_config.yaml`.
3. Back up `backend/data/sdl_control.db`, if it exists.
4. Keep the existing shared runtime folder and its contents. Do not delete instruction/status files or experiment outputs as part of a software reinstall.

The SQLite database contains Control Center records such as campaigns, experiments, tasks, and their history. The shared folder contains station protocol files and experimental outputs. They are separate.

### 2.2 Clone the repository

Open PowerShell on the new Control Center computer:

```powershell
cd C:\LabSoftware
git clone https://github.com/paramphy/AUTOMATE-SDL.git
cd AUTOMATE-SDL
git checkout main
git pull origin main
```

Use a different installation directory if appropriate for the laboratory computer.

### 2.3 Configure the installation

Before starting the backend, open:

`backend/config/orchestration_config.yaml`

Set `shared_root` to the shared folder used by the station agents, and `campaigns_root` to the parent folder containing Campaign Manager campaign folders.

The default configuration uses these paths:

```yaml
paths:
  data_directory: data
  database: data/sdl_control.db
  shared_root: '\\argos.storage.uu.se\MyGroups$\Bronze\SOL_SDL\Orchestration'
  campaigns_root: '\\argos.storage.uu.se\MyGroups$\Bronze\SOL_SDL\SDL Plans'
```

For a real laboratory installation, set:

```yaml
settings:
  heartbeat_stale_seconds: 45
  monitor_interval_seconds: 2
  demo_mode_enabled: false
```

Keep the existing `stations`, `routes`, and `operations` sections unless the actual laboratory station configuration needs to change.

**Important:**

- `campaigns_root` is the Campaign Manager source location. AUTOMATE SDL reads campaign definitions from here; importing a campaign does not regenerate or modify its source files.
- `shared_root` is the runtime communication and data location used by the Control Center/orchestrator and station agents. All participating computers must use the same shared root.
- Do not point the Control Center at a new shared root unless the station agents are also configured to use it.
- `demo_mode_enabled: false` disables the demo simulator endpoints and the orchestrator's synthetic demo heartbeat refresh. Demo-specific station entries still appear in the station registry if they remain in the `stations` configuration.

### 2.4 Install the backend

```powershell
cd C:\LabSoftware\AUTOMATE-SDL\backend

py -m venv .venv
.\\.venv\\Scripts\\Activate.ps1

python -m pip install --upgrade pip
pip install -r requirements.txt

python -m app.seed
```

The seed script creates the default physical station and instrument records when they are missing. It does not clear existing database records.

The backend also applies its schema compatibility updates automatically when it starts.

### 2.5 Install the frontend

Open a second PowerShell window:

```powershell
cd C:\LabSoftware\AUTOMATE-SDL\frontend

npm install
npm run build
```

The build command checks TypeScript and creates the production frontend bundle in `frontend/dist/`.

---

## 3. Configuration

All normal application configuration is maintained in `backend/config/orchestration_config.yaml`. Environment variables are not required for the standard setup.

### Configuration sections

| Section | Purpose |
|---|---|
| `paths` | Local database/data paths and shared-folder locations. |
| `settings` | Heartbeat timeout, orchestration monitor interval, and demo-mode setting. |
| `stations` | Registered machine IDs and the instruments associated with each station. |
| `routes` | Maps experiment technique names to station IDs. |
| `stations` | Maps each Station ID to its physical machine. Each Station exclusively owns one instrument. |
| `operations` | Maps techniques to the exact operation names implemented by the station agents. |

Set `nomad.base_url` to the same NOMAD API base URL used by the Experiment Watcher. The dashboard checks it with a read-only `GET /info` request and sends no token.

Relative local paths such as `data/sdl_control.db` are resolved relative to the `backend/` directory. Shared subdirectories are resolved relative to `shared_root`.

### Default station routing

The default configuration includes the following technique-to-station routes:

| Technique | Station ID |
|---|---|
| Sputtering | `DEPOSITION-PC` |
| Sulfurization | `SULFURIZATION-PC` |
| ThorCam | `SULFURIZATION-PC` |
| Hyperspectral | `HYPERSPECTRAL-PC` |
| Sheet resistance | `SHEET-RESISTANCE-PC` |
| SEM-EDS | `SEM-EDS-PC` |
| Demo measurement/analysis | `DEMO-PC` |
| Thermodynamic database generation | `SIMULATION-PC` |

The configured `operations` values must match the operation names registered by the corresponding Station. Each workflow step resolves directly to a Station ID; that Station exclusively controls one instrument. Campaign and standalone imports validate every enabled step before accepting the workflow, so an invalid Station route is rejected before any earlier physical step can run.

The demo station registers `DEMO-INSTRUMENT`, `DEMO-INSTRUMENT-A`, and `DEMO-INSTRUMENT-B`. The thermodynamic station is mapped to `THERMODYNAMIC_DATABASE_GENERATOR`; this mapping makes task routing possible, but the current station `execute()` implementation remains a deliberate `NotImplementedError` placeholder until the scientific database-generation function is connected.

### Local Control Center login

New installations do not receive a published default password. On first start, the sign-in page prompts the operator to create the initial local account with a password of at least 12 characters. Initial setup is disabled automatically after that account has been created.

Existing installations retain their existing local account when upgraded. Sign in using the credentials already configured on that installation and change the password immediately using the workspace header. Login attempts are rate-limited (five failed attempts per client address within 15 minutes). Passwords are stored as salted PBKDF2 hashes, sessions use HTTP-only cookies, and authenticated state-changing API requests are recorded in the local SQLite audit_logs table.

This remains a single-account setup, so the audit log cannot distinguish individual operators. Initial setup is public only until the first account is created; keep port 8000 reachable only from the trusted, isolated laboratory network during setup and operation. The signing key is generated in backend/data/auth_secret.key and must be preserved with the local backend data.

### Settings page

The Control Center Settings page is informational and read-only. It does not edit or reload configuration. Its displayed station and route information is a static frontend snapshot in `frontend/src/WorkspacePages.tsx`; keep that display in sync if the YAML configuration is changed.

---

## 4. Start the application

### 4.1 Start the backend

In PowerShell:

```powershell
cd C:\LabSoftware\AUTOMATE-SDL\backend
.\\.venv\\Scripts\\Activate.ps1

uvicorn app.main:app --host 0.0.0.0 --port 8000
```

The backend creates/updates the SQLite schema and starts the orchestration and heartbeat monitor.

Check the API documentation:

[http://localhost:8000/docs](http://localhost:8000/docs)

### 4.2 Start the frontend

In a second PowerShell window:

```powershell
cd C:\LabSoftware\AUTOMATE-SDL\frontend
npm run dev
```

Open the Control Center:

[http://localhost:5173](http://localhost:5173)

The Vite development server proxies `/api` requests to `http://127.0.0.1:8000`.

On a new installation, create the initial local account on the sign-in page. On an existing installation, sign in with its existing credentials and change the password before operating the system.

For a laboratory installation, use the laboratory's approved method to keep the backend and frontend processes running. The commands above are the development-server startup instructions; they do not configure a Windows service or scheduled task.

---

## 5. Fresh installation versus upgrade

### Fresh installation

A fresh installation means:

- A clean repository checkout.
- A new local SQLite database at `backend/data/sdl_control.db`.
- The intended configuration copied or applied to the new checkout.
- The existing laboratory shared root and Campaign Manager source root retained, unless a coordinated migration to new locations is intended.

A fresh database starts with no previous campaign, experiment, or task history. The shared folder is **not** reset by creating a new database. Old demo YAML files, heartbeats, status files, instructions, and output folders may remain there.

Do not manually delete old files from `instructions/` or `status/` while station agents may still be processing tasks. Preserve existing data until it has been reviewed and archived safely.

### Upgrade an existing installation

To update an existing checkout:

1. Stop the backend and frontend.
2. Back up the SQLite database and local YAML configuration.
3. Pull the intended update from `main`.
4. Reinstall/update backend dependencies and frontend dependencies.
5. Build the frontend and restart both processes.

Example:

```powershell
cd C:\LabSoftware\AUTOMATE-SDL
git status
git pull origin main

cd backend
.\\.venv\\Scripts\\Activate.ps1
pip install -r requirements.txt

cd ..\frontend
npm install
npm run build
```

If the local YAML configuration has been modified, preserve it before pulling and reconcile it with the updated repository configuration. Do not overwrite it blindly.

**Keep the existing SQLite database when upgrading. Do not delete it to install a new version.** The backend applies additive schema compatibility updates at startup.

---

## 6. Shared-folder layout

The backend uses the configured shared root and subdirectory names. The default layout is:

```text
Orchestration/
├── experiments/
│   └── <EXPERIMENT_ID>.yaml
├── instructions/
│   └── <STATION_ID>/
├── status/
│   └── <STATION_ID>/
├── heartbeat/
│   ├── machines/
│   │   └── <MACHINE_ID>.json
│   └── stations/
│       └── <STATION_ID>.json
└── data/
    ├── standalone/
    │   └── <STANDALONE_EXPERIMENT_NAME>/
    │       ├── experiment_progress.yaml
    │       └── <TECHNIQUE>/
    ├── <CAMPAIGN_NAME>/
    │   ├── <EXPERIMENT_NAME_001>/
    │   │   ├── experiment_progress.yaml
    │   │   └── <TECHNIQUE>/
    │   ├── <EXPERIMENT_NAME_002>/
    │   │   ├── experiment_progress.yaml
    │   │   └── <TECHNIQUE>/
    │   └── ...
    └── <CAMPAIGN_NAME>__RUN2/
        ├── <EXPERIMENT_NAME_001>/
        │   ├── experiment_progress.yaml
        │   └── <TECHNIQUE>/
        └── <EXPERIMENT_NAME_002>/
            ├── experiment_progress.yaml
            └── <TECHNIQUE>/
```

The orchestrator publishes task instruction JSON files under instructions/<STATION_ID>/. Each Station validates station_id and machine_id before claiming a task. Stations publish task status JSON files under status/<STATION_ID>/. Each Station heartbeat at heartbeat/stations/<STATION_ID>.json reports both Station liveness and its instrument readiness; only one process per physical PC owns heartbeat/machines/<MACHINE_ID>.json.

When a target Station or its physical machine has no fresh heartbeat, the task remains visible as waiting_for_station. The Station heartbeat also reports its sole instrument's readiness, so the orchestrator can distinguish a live Station with an unavailable instrument from a ready Station. The orchestrator commits a dispatch intent before publishing the instruction. A recovery pass reconciles the stable task ID against instruction, claimed, and status files so a scheduler restart does not create a second physical attempt. Station agents refresh heartbeat files from a background thread while operator dialogs or instrument operations block the main loop.

Station agents do not connect to the Control Center database or API. The shared-folder protocol is their communication channel.

**Experiment data follows a campaign → experiment → technique hierarchy.** A campaign run owns one folder directly under `data/`; each experiment is a child of that campaign folder, and each station writes into a technique-named directory inside the experiment folder. Standalone experiments are stored under `data/standalone/<EXPERIMENT_NAME>/`. Campaign run folders use the campaign name for the first run and append `__RUN<n>` for later runs created with `new_folder`. Internal runtime experiment IDs remain unchanged for database records, task identity, and station instructions. Existing persisted data paths are not automatically renamed or moved. The NOMAD discovery/upload path is not updated by this change and will need a separate update for the nested layout.

Each experiment data root also contains an orchestrator-managed `experiment_progress.yaml`. The file retains the original experiment definition at the document root, including sample ID and sample metadata, all material elements and stoichiometry values, deposition and post-processing parameters, temperatures, pressures, rates, gas settings, recipe references, characterization settings, campaign definition, experiment name, and other source fields. The obsolete `materials.areal_density` field is not written. The orchestrator adds a compact `progress` section without replacing or summarizing the experimental definition.

The `progress` section contains only boolean `started`, `stopped`, and `done` flags for the experiment and each workflow step. A step with `started: true`, `done: false`, and `stopped: false` is in progress; all-false flags indicate a step that has not started. No progress timestamps, task history, summaries, or duplicated campaign metadata are added.

The orchestrator refreshes this snapshot after each monitoring cycle and only rewrites it when tracked information changes. Updates use a temporary file followed by an atomic replacement, so readers should not see a partially written YAML document. Do not edit `experiment_progress.yaml` manually; it is generated from the imported experiment YAML and the orchestrator's task records.

**Stop semantics are preserved:** the `stopped` flags describe the orchestrator workflow. They do not mean that an operation already issued to a station has been interrupted; the station and local operator remain responsible for that operation. Tasks in `waiting_for_station` or `dispatch_pending` are cancelled only if no instruction, claimed, or status file exists. The dispatcher atomically claims a `dispatch_pending` task by moving it to `dispatching`; once that claim wins, Stop treats the handoff as in flight and it may still reach the station. A dispatcher restart reconciles or republishes the same task ID.

### Heartbeat files

Machine and Station heartbeats are independent. The Station heartbeat includes instrument readiness. Example machine heartbeat:

```json
{
  "timestamp": "2026-12-19T10:00:00Z",
  "alive": true
}
```

Example Station heartbeat (instrument readiness is reported here):

```json
{
  "station_id": "THORCAM",
  "machine_id": "SULFURIZATION-PC",
  "timestamp": "2026-12-19T10:00:00Z",
  "state": "online",
  "instrument_state": "ready",
  "current_task_id": null
}
```

The default stale threshold is 45 seconds and is configured by `settings.heartbeat_stale_seconds`. Missing or stale heartbeat data is not treated as online.

---

## 7. Campaign import and execution

### Campaign Manager folder layout

Campaign Manager generates one folder per campaign. The expected layout is:

```text
SDL Plans/
└── <CAMPAIGN_ID>/
    ├── campaign_master.yaml
    ├── experiment_setup.yaml
    └── experiments/
        ├── generation_manifest.yaml
        ├── EXP_0001/
        │   └── experiment_setup.yaml
        ├── EXP_0002/
        │   └── experiment_setup.yaml
        └── ...
```

Set `paths.campaigns_root` to the parent directory containing these campaign folders.

### Import a campaign

1. Open **Campaigns** in the Control Center.
2. Select a campaign folder from the dropdown.
3. Choose the experimental data handling policy.
4. Select **Import / re-import**.
5. Start the campaign when ready.

Previously imported folders remain selectable. Every import creates an execution run with its own campaign run ID. The source Campaign Manager ID is retained as `source_campaign_id`, and the run number is displayed in the Control Center.

The backend reads the campaign master and validates the candidate experiments listed in `experiments/generation_manifest.yaml`, in manifest order. For a new rolling-batch campaign, only the initial ten selected experiments are saved as execution records; the complete candidate mapping and parameter table are written to the campaign run's `experiment_index.yaml` and `experimental_data.csv`. Later selections are imported by the orchestrator as execution slots become available. Import does not regenerate experiments or modify the Campaign Manager source files.

### Output policies

| Policy | Behaviour |
|---|---|
| **Create a new data folder** (`new_folder`) | Creates a new campaign run folder under `data/`, with one child directory per experiment. Later runs receive a `__RUN<n>` suffix. Previous campaign folders are kept untouched. This is the recommended default. |
| **Reuse latest data folder** (`replace_existing`) | Moves the latest nested campaign folder to one sibling backup folder, then reuses its original path. Previous files are preserved. For older flat layouts, existing experiment folders are backed up individually while the new nested campaign folder is created. This is refused while an older run has pending, operator-waiting, running, or blocked station tasks. |

If a task's output directory already exists, the Control Center raises an output-conflict decision. The operator can move the existing output to a backup and continue, or stop that experiment. The application does not silently overwrite existing output.

The first import keeps the source campaign ID as its execution campaign ID for compatibility. Subsequent imports receive distinct execution campaign IDs. Station instructions retain the original source campaign ID and also include the separate campaign run ID. If sanitizing two experiment names would produce the same folder name, the import is rejected rather than merging their output. A new import also refuses to use a descriptive folder that already exists outside the selected reuse policy.

### Scheduling and failure handling

Steps within each experiment run sequentially. Different experiments may run concurrently if their next tasks require available, independently reserved instruments.

If a station reports a failed, blocked, or cancelled task, campaign progression pauses and the campaign is marked as needing attention. The operator can:

- **Retry experiment:** issue a new task attempt for the failed workflow step. The original task remains in history.
- **Skip experiment:** mark the failed experiment as skipped and proceed to the next manifest entry.
- **Stop campaign:** stop issuing new tasks for the campaign. Already-issued station tasks may continue.

Pause prevents new task issuance but does not interrupt tasks already issued to stations. Resume allows scheduling to continue. Stop preserves progress and task history. Restart reopens the campaign from saved progress and resumes only when there is no unresolved failure requiring operator attention.

The Experiments page initially shows 10 records per page. Pagination changes only the displayed records; it does not remove experiments from the database or campaign queue.

Campaign Manager source IDs such as `EXP_0001` can repeat across campaigns. AUTOMATE SDL retains the source ID for display and uses a campaign-scoped runtime experiment ID internally to avoid database and task collisions.

---


### Rolling batches and active-learning hand-off

Campaign execution uses a rolling window of **10 selected, unfinished experiments**. The full candidate pool remains in the Campaign Manager source folder, but only the initial ten candidates are imported into SQLite. Later candidates are imported only when the active-learning process appends their 1-based candidate indices to the run's selection file.

Each campaign execution data folder contains:

- `experiment_index.yaml`: selection hand-off and stable candidate-index mapping.
- `experimental_data.csv`: one row per candidate, with the candidate's experiment ID, name, expected data path, and flattened input parameters from its experiment YAML.

The initial `experiment_index.yaml` contains `selected_indices: [1, ..., 10]` and `converged: false`. Candidate indices refer to the order in `generation_manifest.yaml` and are 1-based. The `candidates` section records the corresponding source experiment ID and relative setup-file path so the mapping remains explicit.

**External active-learning file contract**

1. Read `experimental_data.csv` and `experiment_index.yaml`.
2. After using new experimental results, append the next recommended candidate index to `selected_indices`. This list is append-only: preserve all existing values, do not remove or reorder them, and never append a duplicate or an index outside `1..total_candidates`.
3. Set `converged: true` when the active-learning algorithm has met its own stopping criterion. Do not set it merely because the current batch has finished.
4. Write the YAML through a temporary file followed by an atomic replacement. The active-learning process is the only writer of the index file after import; AUTOMATE-SDL reads it and does not overwrite selector updates.

The orchestrator compares the selected indices with the experiments already imported into SQLite. It imports enough newly selected candidates to keep at most ten selected, unfinished experiments in the execution window. Completion of one experiment frees a slot; if a new index is already available, it is imported on the next orchestration cycle. If no new index has been supplied, the campaign remains running and waits. If the index file is malformed or a selected candidate cannot be loaded, the campaign pauses with a recorded error; correct the file and resume the campaign. The orchestrator does not choose candidates itself.

The CSV is initialized with candidate inputs for the complete design space. The external results/analysis workflow adds measured-result columns and fills the appropriate row, matching by `experiment_id` (or `candidate_index`). It should preserve the existing candidate and parameter columns and use a temporary file plus atomic replacement when updating the CSV. AUTOMATE-SDL does not interpret raw measurements, calculate scientific results, train models, minimize uncertainty, or determine convergence.

When `converged` becomes true, any candidates already appended to `selected_indices` are still eligible for import and execution. The campaign becomes completed only after all selected candidates have reached terminal states. Candidates never selected by the algorithm are not executed.

The index and CSV are stored in the **campaign run's data folder**, not the Campaign Manager source folder. This keeps independent campaign runs and their selection histories separate. The batch window is currently fixed at ten; ordinary experiment and station task protocols are unchanged.


## 8. Demo simulator

The demo simulator is software-only. It does not contact or operate real laboratory instruments.

Set `settings.demo_mode_enabled: true` to enable it. The demo endpoints return not found when demo mode is disabled.

### Single demo experiment

1. Open **Experiments**.
2. Select **Create demo experiment**.
3. Start the created experiment.
4. When its task is pending, select **Confirm sample loaded** to simulate local station confirmation.
5. When it is running, select **Simulate completion**.
6. The orchestrator then issues the next demo workflow step.

The simulator creates a `DEMO-PC`, a `DEMO-INSTRUMENT`, synthetic heartbeats, task status files, and small JSON result files under the configured shared root.

### Parallel demo campaign and instrument hand-off

On the **Campaigns** page, select **Create parallel demo campaign**. It creates three simulated experiments sharing two virtual instruments: `DEMO-INSTRUMENT-A` and `DEMO-INSTRUMENT-B`.

1. Start the campaign. The first two experiments should receive tasks on separate instruments in the same scheduling cycle. The third experiment waits for instrument A.
2. Open **Experiments** and confirm the first two demo tasks.
3. Simulate completion of either task.
4. On the next orchestration tick, the waiting third experiment should receive the released instrument, while the other original task remains active.
5. Confirm and complete the remaining tasks.

This tests campaign scheduling, concurrent tasks, instrument reservations, status-file synchronization, and reservation release without laboratory hardware.

For a real laboratory installation, set `demo_mode_enabled: false`. Demo records in an old SQLite database and old demo files in shared storage are not automatically removed by disabling demo mode.

---

## 9. Control Center pages

| Page | Purpose |
|---|---|
| **Dashboard** | Overall campaign progress and instrument health. |
| **Campaigns** | Import/re-import campaigns, start/pause/resume/stop/restart, and handle campaign failures. |
| **Experiments** | Inspect experiment workflows and operate standalone experiments. Campaign-managed experiments are controlled from Campaigns. |
| **Machines** | View machine registration and heartbeat state. |
| **Instruments** | View instrument health and heartbeat details. |
| **Tasks & Queue** | Inspect station tasks and their status. |
| **Data & Files** | Read-only display of NOMAD upload state from each experiment root's `experiment_manifest.json`. |
| **Settings** | Static, read-only overview of application configuration. It does not edit settings or call a configuration API. |

The **Data & Files** page reads `experiment_manifest.json` from each direct experiment folder under `shared_root/data`. It summarizes uploaded experiments, active upload IDs, and errors, and provides a compact experiment list with expandable measurement details. Missing or invalid manifests are counted as errors. A separate read-only `GET /info` check reports whether the configured NOMAD server is reachable.

---

## 10. API endpoints

Interactive API documentation is available at `http://localhost:8000/docs`.

The main endpoints include:

- `GET /api/v1/health` (public)
- `GET /api/v1/auth/setup-status` and `POST /api/v1/auth/setup` (public; setup closes after the first account is created)
- `POST /api/v1/auth/login` (public, rate-limited)
- `GET /api/v1/auth/me`, `POST /api/v1/auth/logout`, and `POST /api/v1/auth/change-password` (authenticated)
- `GET /api/v1/data/nomad-manifests` (authenticated)
- `GET /api/v1/data/nomad-health` (authenticated)
- `GET /api/v1/machines`
- `GET /api/v1/instruments`
- `GET /api/v1/experiments?offset=0&limit=10`
- `GET /api/v1/campaigns`
- `GET /api/v1/campaigns/folders`
- `POST /api/v1/campaigns/import`
- `GET /api/v1/campaigns/{campaign_id}`
- `POST /api/v1/campaigns/{campaign_id}/start`
- `POST /api/v1/campaigns/{campaign_id}/pause`
- `POST /api/v1/campaigns/{campaign_id}/resume`
- `POST /api/v1/campaigns/{campaign_id}/stop`
- `POST /api/v1/campaigns/{campaign_id}/reopen`
- `GET /api/v1/campaigns/{campaign_id}/experiments?offset=0&limit=10`
- `POST /api/v1/experiments/import`
- `POST /api/v1/experiments/{experiment_id}/start`
- `POST /api/v1/experiments/{experiment_id}/pause`
- `POST /api/v1/experiments/{experiment_id}/resume`
- `POST /api/v1/experiments/{experiment_id}/abort`
- `GET /api/v1/tasks`
- `POST /api/v1/tasks/{task_id}/mark-failed` (requires confirmation that the instrument was physically checked; only allowed after its heartbeat becomes stale)

Demo endpoints are under `/api/v1/demo` and are available only when demo mode is enabled.

---

## 11. Operational checks and troubleshooting

### Before starting a real campaign

- Confirm the Control Center backend and frontend start without errors.
- Confirm `shared_root` is reachable from the Control Center computer.
- Confirm every station agent uses the same shared root.
- Confirm the machine heartbeat and the Station heartbeat (including `instrument_state`) are being updated.
- Confirm the required campaign folder appears in the Campaigns import dropdown.
- Import the campaign and inspect its planned experiments before starting.
- Use the **Create a new data folder** output policy for the first run unless there is a deliberate reason to reuse an existing data root.

### The frontend says the API is unavailable

- Confirm the backend is running on port 8000.
- Open `http://localhost:8000/docs` to check that the API responds.
- Confirm the frontend is running on port 5173 and is using its Vite API proxy.

### A machine or instrument appears offline

- Confirm the station agent is running.
- Confirm the station can access the shared root.
- Check that the expected heartbeat JSON file exists under `heartbeat/machines/` and `heartbeat/stations/`.
- Check that the heartbeat timestamp is recent and `alive` is `true`.
- Confirm the machine/instrument IDs match the `stations` section in the YAML configuration.

### Campaign folders do not appear

- Confirm `campaigns_root` points to the parent directory of the campaign folders.
- Confirm the Control Center computer has permission to read that directory.
- Confirm each campaign contains the expected master YAML and generation manifest files.

### A task remains pending

A pending task may be waiting for local sample-loading confirmation at the station. Check the station agent and its local operator workflow. Do not assume that pending means the instrument is executing.

### Existing test or demo data is present

A new SQLite database does not clean the shared runtime folder. Existing files under `experiments/`, `instructions/`, `status/`, `heartbeat/`, and `data/` may remain. Review and archive data deliberately; never remove instructions or status files while a station task may still be active.

---

**Stability policy:** Keep the current feature set fixed. Prioritise reproducible installation, configuration consistency, safe data handling, real-station verification, and bug fixes before considering further functionality.
