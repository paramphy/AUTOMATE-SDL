# AUTOMATE SDL — Backend and orchestration

Version 0.5.0

This directory contains the FastAPI Control Center backend, SQLite database models, campaign orchestration service, and shared-folder protocol integration.

## Configuration

Edit `config/orchestration_config.yaml`.

- `paths.shared_root` points to the station instruction, status, heartbeat, and data share.
- `paths.campaigns_root` points to the parent directory where Campaign Manager creates campaign folders.
- `paths.database` is the local SQLite database. Keep this database when updating the application.
- `stations`, `routes`, and `operations` map Station IDs to physical machines and experiment techniques to operation names. Each Station controls one instrument.

The configured Campaign Manager folder is:

```yaml
paths:
  campaigns_root: '\\\\argos.storage.uu.se\\MyGroups$\\Bronze\\SOL_SDL\\SDL Plans'
```

Change this path only if Campaign Manager stores campaign folders somewhere else.

## Local login and API access

A new installation has no default credentials. On first start, the Control Center prompts the operator to create the initial local account with a password of at least 12 characters. The setup endpoint closes as soon as that first account is created.

Existing installations retain their existing user record during upgrade. Sign in with the existing credentials and change the password immediately from the workspace header. Login attempts are rate-limited to five failed attempts per client address within 15 minutes. Passwords are stored as salted PBKDF2 hashes; sessions use HTTP-only cookies. Successful login and authenticated state-changing API requests are written to the audit_logs table.

This release keeps one local operator account, so the audit trail cannot distinguish individual operators. It is not an internet-facing security system. Keep the backend port accessible only on the trusted laboratory network. The signing key is generated at backend/data/auth_secret.key; preserve it with the local backend data.

## Database migration

The Station identity protocol adds `tasks.station_id`. The existing instrument table is retained for compatibility with Control Center views, but its record key mirrors the Station ID; there is no independent instrument identity. Before starting the updated backend against an existing SQLite database, run the Alembic migration from the `backend` directory:

```powershell
python -m alembic upgrade head
```

This updates the existing database in place; do not delete or recreate the SQLite database. Back it up before upgrading. The migration deliberately refuses to run while any task is non-terminal: finish active tasks and manually reconcile any stranded or uncertain physical operation before the protocol cutover. Keep the old shared-folder files; do not delete them during deployment.

## Campaign import

The backend expects the Campaign Manager output structure:

```text
<campaigns_root>/<CAMPAIGN_ID>/
├── campaign_master.yaml
├── experiment_setup.yaml
└── experiments/
    ├── generation_manifest.yaml
    ├── EXP_0001/experiment_setup.yaml
    ├── EXP_0002/experiment_setup.yaml
    └── ...
```

The importer reads the manifest's `experiment_ids` array and validates each corresponding experiment setup in manifest order. It preserves each source YAML file, stores the source experiment ID, and assigns a campaign-scoped runtime ID because source IDs restart within each campaign. No changes are written back to Campaign Manager.

The frontend sends only the campaign folder ID. The backend resolves it beneath `campaigns_root`; arbitrary filesystem paths are not accepted. The `GET /api/v1/campaigns/folders` endpoint lists direct child folders that contain the required campaign master and generation manifest files, and indicates which folders have already been imported.

## Campaign execution

- Start imports the queue and begins the first experiment.
- Experiment tasks are issued through `instructions/<STATION_ID>/`. The physical machine ID and logical Station ID are separate; the Station ID owns the instruction, status, and instrument-health heartbeat.
- A following experiment is started only after every step in the current experiment has completed.
- A failed, blocked, or cancelled station task moves the campaign to `needs_attention`.
- Retry sets a retry pointer for the failed step and creates a new task ID. The previous failed task and event remain in history.
- Skip marks the experiment skipped and starts the next experiment in manifest order.
- Stop closes the campaign queue and marks the current experiment aborted. It does not remotely stop a station task already issued.
- Pause blocks future task creation but continues to monitor the active task. Resume continues the queue.

The orchestrator remains a workflow coordinator; it does not select scientific parameters or directly control instrument hardware.

## Active learning (separate optional environment)

The Control Center includes a small file-driven Active Learning page. It uses Ax to record trials and BoTorch to fit Gaussian Processes and rank unmeasured candidates by uncertainty reduction. It is separate from campaign execution and never dispatches experiments to stations.

See [Active learning](../docs/active-learning.md) for the CSV contract, setup, controls, and operation. Install its dependencies in the separate environment with `setup-active-learning.ps1`; do not add `requirements-active-learning.txt` to the main backend installation.

## Data and station protocol

Station agents continue to communicate only through shared-folder instruction, status, and heartbeat files. They do not access the Control Center API or SQLite database.

Campaign experiments use a campaign-scoped runtime experiment ID for the task protocol and data directories. Per-instrument data directories follow:

`data/<runtime_experiment_id>/<runtime_experiment_id>_<experiment_type>/`

The station controls its local execution and reports pending, running, completed, or failed status through its status JSON file.

## Install and run

```powershell
py -m venv .venv
.\\.venv\\Scripts\\Activate.ps1
python -m pip install -r requirements.txt
python -m app.seed
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Interactive API documentation is available at `http://localhost:8000/docs`.
