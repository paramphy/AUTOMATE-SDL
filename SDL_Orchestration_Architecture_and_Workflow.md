# SDL Orchestration System

## Architecture, Responsibilities, File-System Protocol and Experiment Workflow

**Purpose:** Explain the agreed SDL orchestration architecture to
researchers, developers and laboratory users.

**Scope:** Control Center, orchestrator, shared file system and
independent instrument stations/agents.

------------------------------------------------------------------------

## 1. Core idea

The orchestrator controls the **experiment workflow**, not the
instruments.

-   The **experiment file** defines the operations, their order, target
    stations and parameters.
-   The **orchestrator** reads the experiment, creates task
    instructions, decides when the next task may be issued, monitors
    task status and manages experiment-level Run, Pause, Resume and
    Abort.
-   The **instrument station/agent** receives tasks, asks the local user
    to confirm sample loading, executes the operation and reports its
    status.
-   The **Control Center** displays experiments and progress and sends
    experiment-level control commands.
-   The **shared file system** is the only communication channel between
    orchestrator and stations.
-   **SQLite** stores local Control Center records. Agents never connect
    to it.

The orchestrator does not operate hardware, choose scientific
parameters, optimize recipes, analyze scientific data, or remotely
pause/abort instrument operations. Instrument-level control remains with
the station and the local user.

## 2. Components and responsibilities

### Control Center

The user-facing application. It displays experiment and task progress
and provides Run, Pause, Resume and Abort controls. It communicates with
the backend through the application's API.

### Orchestrator

The workflow coordinator. It: 1. Reads and validates the experiment
definition. 2. Interprets its ordered steps. 3. Creates task instruction
files for the appropriate stations. 4. Issues the next eligible task
when workflow rules permit. 5. Monitors status files written by
stations. 6. Maintains experiment workflow state. 7. Recovers state
after restart.

It does not directly control instruments or perform station-specific
preparation.

### Instrument station/agent

Runs independently on the instrument computer. It watches its own task
inbox, validates instructions, prompts the local user for sample-loading
confirmation when required, executes locally registered operations,
controls its own instrument, saves outputs and writes status updates.
Local pause, abort and safety procedures remain under station/user
control.

### Shared file system

A shared network or synchronized folder accessible to the Control Center
host and station computers. It is the only orchestrator-agent
communication mechanism: no direct APIs, sockets, database connections
or imports.

### SQLite

A local database used by the Control Center backend for experiment/task
records, workflow state, timestamps, event history, errors and output
references. It is not shared with agents.

## 3. Shared folder structure

``` text
SDL-SHARED/
├── experiments/
│   ├── EXP-001.yaml
│   └── EXP-001-control.json
├── tasks/
│   ├── DEPOSITION-PC/
│   ├── RAMAN-PC/
│   └── HYPERSPECTRAL-PC/
├── status/
│   ├── DEPOSITION-PC/
│   ├── RAMAN-PC/
│   └── HYPERSPECTRAL-PC/
└── data/
    └── EXP-001/
        ├── deposition/
        ├── raman/
        └── hyperspectral/
```

-   `experiments/`: Original experiment definition and experiment-level
    control state.
-   `instructions/<STATION_ID>/`: Instructions written by the orchestrator for
    that station.
-   `status/<STATION_ID>/`: Status reports written by that station.
-   `data/`: Scientific outputs such as CSV, spectra, images, XRD data,
    hyperspectral cubes and logs.

The initial design does not require separate `processing`, `archive` or
`campaigns` directories. Task history can be kept in SQLite and status
records. Additional directories can be introduced only if a demonstrated
requirement arises.

## 4. Experiment file and task generation

The experiment file is the source of the workflow. For example:

``` yaml
experiment_id: EXP-001
description: CuS-ZnS thin-film characterization

steps:
  - step_id: STEP-001
    name: Thin film deposition
    machine: DEPOSITION-PC
    operation: deposit
    parameters:
      target_composition: CuS-ZnS
      thickness_nm: 500

  - step_id: STEP-002
    name: Raman measurement
    machine: RAMAN-PC
    operation: raman_measurement
    parameters:
      laser_power_mw: 5
      integration_time_ms: 1000

  - step_id: STEP-003
    name: Hyperspectral imaging
    machine: HYPERSPECTRAL-PC
    operation: hyperspectral_measurement
    parameters:
      measurement_mode: reflection
```

This is illustrative. The actual schema must match the existing Campaign
Manager output and station operation names.

For each eligible step, the orchestrator: 1. Reads the next step. 2.
Identifies the target station. 3. Generates a unique task ID. 4. Copies
the operation and parameters into a task instruction. 5. Publishes the
instruction in that station's task directory. 6. Records that the step
has been issued. 7. Waits for the station's status report.

Example: `tasks/DEPOSITION-PC/task-001.json`

``` json
{
  "protocol_version": "1.0",
  "task_id": "task-001",
  "experiment_id": "EXP-001",
  "step_id": "STEP-001",
  "machine_id": "DEPOSITION-PC",
  "operation": "deposit",
  "parameters": {
    "target_composition": "CuS-ZnS",
    "thickness_nm": 500
  },
  "destination": "data/EXP-001/deposition"
}
```

The instruction is a request to the station, not a direct hardware
command. The station validates that the operation is supported locally.

### Initial sequencing rule

For version one, issue tasks sequentially: issue one step, wait for it
to be reported `COMPLETED`, then issue the next step. A `FAILED` task
must not be silently skipped. It should put the workflow into a clearly
reported blocked/attention condition until a failure policy or user
decision is defined. Parallel execution and conditional branching are
future extensions, not assumptions for the first version.

## 5. Task lifecycle and sample-loading confirmation

### Required behaviour

When a station receives a task, it may need the user to load a sample.
The station asks the user locally. **The task remains `PENDING` until
the user confirms and the station actually starts the operation.**

The orchestrator does not ask about sample loading and does not
determine whether a sample is physically present.

  -----------------------------------------------------------------------
  Task state                          Meaning
  ----------------------------------- -----------------------------------
  `PENDING`                           Task issued/received but not
                                      started. This includes waiting for
                                      sample-loading confirmation.

  `RUNNING`                           Station has started the operation.

  `COMPLETED`                         Operation finished successfully.

  `FAILED`                            Station reports an execution
                                      failure.
  -----------------------------------------------------------------------

A task may remain pending for a long time while waiting for the user.
This is expected, not automatically an error. A `detail` field can
explain the reason without creating another top-level task state.

Example pending status:

``` json
{
  "protocol_version": "1.0",
  "task_id": "task-001",
  "experiment_id": "EXP-001",
  "step_id": "STEP-001",
  "machine_id": "DEPOSITION-PC",
  "state": "pending",
  "detail": "waiting_for_sample_loading_confirmation",
  "updated_at": "2026-12-19T10:00:00Z"
}
```

After confirmation and when execution starts:

``` json
{
  "protocol_version": "1.0",
  "task_id": "task-001",
  "experiment_id": "EXP-001",
  "step_id": "STEP-001",
  "machine_id": "DEPOSITION-PC",
  "state": "running",
  "detail": "operation_started",
  "started_at": "2026-12-19T10:05:00Z",
  "updated_at": "2026-12-19T10:05:00Z"
}
```

After successful completion:

``` json
{
  "protocol_version": "1.0",
  "task_id": "task-001",
  "experiment_id": "EXP-001",
  "step_id": "STEP-001",
  "machine_id": "DEPOSITION-PC",
  "state": "completed",
  "detail": "operation_completed",
  "started_at": "2026-12-19T10:05:00Z",
  "completed_at": "2026-12-19T10:25:00Z",
  "updated_at": "2026-12-19T10:25:00Z",
  "output_files": ["data/EXP-001/deposition/result.csv"],
  "error": null
}
```

Station workflow: 1. Receive and validate task. 2. Prompt user to load
the sample. 3. Report/retain `PENDING` while waiting. 4. User confirms
at the station. 5. Start the local operation and report `RUNNING`. 6.
Save output and report `COMPLETED`, or report `FAILED`.

## 6. Experiment-level Run, Pause, Resume and Abort

These commands control workflow issuance only. They do not control
instrument hardware.

### Run

Allows the orchestrator to issue eligible tasks.

### Pause

When the user presses Pause: - Record experiment state as `PAUSED`. -
Stop creating/issuing new tasks. - Wait for Resume. - Do not send a
pause command to stations. - Do not stop tasks already running. - Do not
cancel tasks already pending at stations.

A task already issued remains with its station. It may continue running
or remain pending for sample confirmation. If it completes during the
pause, the orchestrator can record completion but must not issue the
next task until Resume.

### Resume

When the user presses Resume: - Set experiment state to `RUNNING`. -
Read the latest task status. - Identify the next eligible step. - Issue
it if it has not already been issued.

Resume must not recreate completed tasks or duplicate instructions.

### Abort

When the user presses Abort: - Set experiment state to `ABORTED`. - Stop
creating/issuing new tasks. - Permanently close that experiment
workflow. - Do not offer Resume for that execution. - Do not send abort
commands to stations. - Do not stop or cancel tasks already running or
pending at stations.

To run the workflow again, create a new experiment execution.

### Control summary

  User command   Orchestrator action                       Direct instrument action
  -------------- ----------------------------------------- --------------------------
  Run            Allows task issuance                      None
  Pause          Stops issuing new tasks and waits         None
  Resume         Allows task issuance to continue          None
  Abort          Permanently stops further task issuance   None

**Important consequence:** An experiment can be `ABORTED` while a
station task is still `RUNNING`. This is intentional: the workflow has
ended, but the instrument operation was not remotely interrupted. The
Control Center must show experiment state separately from task state.

## 7. Recovery after orchestration-PC shutdown

An agent must not need the orchestrator to remain online to finish a
task it has already received.

If the orchestration PC shuts down: - Stations continue their
already-received tasks, assuming their own computers, instruments and
shared storage remain operational. - Stations continue writing status
and output files. - No new tasks are issued while the orchestrator is
offline.

When the orchestrator restarts, it should: 1. Load persisted experiment
and workflow records. 2. Read the experiment definition and control
state. 3. Scan relevant task status files. 4. Reconcile status with the
local database. 5. Identify steps already issued and completed. 6.
Continue issuing tasks only if the experiment is `RUNNING`. 7. Remain
idle if it is `PAUSED` or `ABORTED`.

It must not blindly restart from the first step.

### Preventing duplicate tasks

Every task has a unique, stable ID. The orchestrator records task
issuance and reconciles its database with task/status files after
restart. Task creation must be idempotent: processing the same
experiment step again must not create a second task for the same
execution.

If the database and shared folder disagree, the orchestrator should
reconcile cautiously. A temporarily missing file must not automatically
be interpreted as proof that a task was never issued.

### Recovery limitations

This design supports orchestrator restart, but does not guarantee
automatic recovery from every failure. An instrument-PC crash may
require local recovery. Shared-storage outage prevents reliable file
exchange. Delayed synchronization can make status temporarily stale.
Such cases should be reported as unknown/stale rather than incorrectly
marked completed.

## 8. Communication protocol and file safety

Communication uses JSON files.

### Orchestrator to station

The task instruction contains: - Protocol version. - Task ID. -
Experiment ID and step ID. - Machine ID. - Operation name. -
Parameters. - Relative output destination.

### Station to orchestrator

The status report contains: - Task ID, experiment ID, step ID and
machine ID. - Task state and optional detail. - Timestamps. -
Output-file references. - Error information, if applicable.

The station is authoritative for its task's execution state.

### Safe file publication

Network shares and synchronization services can expose delays or
partially copied files. Therefore: - Write to a temporary filename
first. - Close and flush the file. - Rename to the final name where
supported and tested. - Validate JSON before acting on it. - Retry reads
if a file is incomplete or temporarily unavailable. - Do not assume
rename is globally atomic across cloud-sync services. - Test the actual
storage provider and lab computers.

Published task instructions should be immutable. Status files are
updated when task state changes.

### Paths

Use paths relative to the configured shared root, for example:

`data/EXP-001/deposition/result.csv`

Do not embed machine-specific drive letters in task instructions.
Stations must validate paths and reject any path that escapes the
configured shared root.

## 9. Experiment state versus task state

These are separate levels of state.

### Experiment states

  State         Meaning
  ------------- --------------------------------------------
  `READY`       Defined and ready to start.
  `RUNNING`     Orchestrator may issue eligible tasks.
  `PAUSED`      Orchestrator is not issuing new tasks.
  `COMPLETED`   All required steps completed successfully.
  `ABORTED`     Workflow permanently terminated.

An implementation may later define an explicit error/attention state for
invalid definitions or failed tasks. A failure must never be silently
skipped.

### Task states

  -----------------------------------------------------------------------
  State                               Meaning
  ----------------------------------- -----------------------------------
  `PENDING`                           Issued/received but not started,
                                      including waiting for sample
                                      confirmation.

  `RUNNING`                           Station has started the operation.

  `COMPLETED`                         Station reports success.

  `FAILED`                            Station reports failure.
  -----------------------------------------------------------------------

For example, an experiment can be `PAUSED` while one task remains
`RUNNING`. The task can continue locally even though the orchestrator is
waiting.

## 10. End-to-end example

For a three-step experiment---deposition, Raman measurement and
hyperspectral imaging:

1.  User submits the experiment definition.
2.  Orchestrator validates it and records the experiment.
3.  Orchestrator issues the deposition task to `DEPOSITION-PC`.
4.  Deposition station receives the task and asks the user to load the
    sample.
5.  Task remains `PENDING`.
6.  User confirms sample loading at the station.
7.  Station starts deposition and reports `RUNNING`.
8.  Station saves output and reports `COMPLETED`.
9.  Orchestrator reads completion and issues the Raman task.
10. Raman station asks for sample-loading confirmation and remains
    `PENDING`.
11. After confirmation, Raman executes and reports its status.
12. After Raman completion, orchestrator issues the hyperspectral task.
13. Hyperspectral station follows the same local confirmation and
    execution workflow.
14. After all required steps complete, orchestrator marks the experiment
    `COMPLETED`.

At any point, the user can Pause, Resume or Abort the workflow. These
actions follow the rules in Section 6.

## 11. Responsibility matrix

  --------------------------------------------------------------------------
  Function             Control Center    Orchestrator      Station/Agent
  -------------------- ----------------- ----------------- -----------------
  Display experiment   Yes               Supplies state    Supplies status
  progress                                                 

  Read experiment      No                Yes               No
  definition                                               

  Generate task        No                Yes               No
  instructions                                             

  Select station from  No                Yes               No
  experiment step                                          

  Ask user to confirm  No                No                Yes
  sample loading                                           

  Execute instrument   No                No                Yes
  operation                                                

  Control instrument   No                No                Yes
  hardware                                                 

  Local instrument     No                No                Yes
  pause/abort                                              

  Experiment-level     Sends user        Applies workflow  No remote action
  Pause/Resume/Abort   command           control           

  Report task status   Displays it       Monitors it       Writes it

  Save scientific      Displays          Tracks references Writes output
  output               references                          
  --------------------------------------------------------------------------

## 12. First-version implementation scope

Implement only: - Read and validate the existing experiment YAML
format. - Sequential task generation. - One task instruction per
experiment step. - Station-specific task directories. - Station-written
status files. - Pending status while sample-loading confirmation is
awaited. - Running, completed and failed task handling. -
Experiment-level Run, Pause, Resume and Abort. - Persistent workflow
state and restart recovery. - SQLite synchronization for the Control
Center. - Monitoring and clear error reporting.

Do not add parallel scheduling, automatic scientific decision-making,
remote instrument pause/abort, complex retry policies or additional
messaging infrastructure in the first version unless a concrete
requirement appears.

## 13. Final summary

**The experiment file defines what to do. The orchestrator decides when
the next task may be issued. The station asks the user to prepare the
instrument, executes the task and reports its status. The Control Center
displays and controls the experiment workflow.**

The orchestrator can be offline without automatically stopping a task
already running at a station. On restart, it recovers from persisted
workflow state and shared status files.

Pause, Resume and Abort affect only experiment flow. They do not
remotely operate or interrupt instruments. This keeps orchestration
independent of instrument hardware and straightforward to test and
maintain.


## 14. Physical machine and logical Station identities

The runtime protocol distinguishes three identifiers:

- `MACHINE_ID` identifies the physical computer. Machine heartbeats are stored at `heartbeat/machines/<MACHINE_ID>.json`.
- `STATION_ID` identifies one independently running Station process. Instructions and task statuses are stored under `instructions/<STATION_ID>/` and `status/<STATION_ID>/`.
- `INSTRUMENT_ID` identifies the instrument controlled by that Station. Instrument health is stored at `heartbeat/instruments/<INSTRUMENT_ID>.json`.

Each Station also publishes `heartbeat/stations/<STATION_ID>.json`. The orchestrator dispatches only when the target Station heartbeat, its physical machine and its instrument are healthy. A physical machine may host multiple Station processes; their Station IDs and folders must be unique. Only one process on a physical machine should own its machine heartbeat.
