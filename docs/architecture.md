# System Architecture

AUTOMATE SDL has three main software parts: the Control Center, the orchestrator, and independent station agents.

## Components

| Component | Responsibility |
|---|---|
| **Control Center** | React + TypeScript interface and FastAPI backend. Stores campaign, experiment, and task records in local SQLite. |
| **Orchestrator** | Reads campaign workflows, schedules eligible tasks, tracks status, and updates experiment progress. |
| **Station agent** | Runs on an instrument PC, claims tasks for one instrument, operates it locally, and reports status. |
| **Shared folder** | File-based communication channel for instructions, status, heartbeats, and experimental outputs. |

## Communication model

~~~text
Browser
   |
   | HTTP API
   v
Control Center + Orchestrator ---- SQLite
   |
   | shared-folder JSON files
   v
Independent station agents
   |
   v
Laboratory instruments
~~~

Station agents communicate with the orchestrator exclusively through shared-folder files. They do not call the Control Center API, connect to SQLite, or use sockets.

## Station identity

- **MACHINE_ID** identifies a physical computer.
- **STATION_ID** identifies a station process and its one exclusively controlled instrument.

Each station has its own instruction inbox, task status folder, and station heartbeat. Exactly one station process per physical computer publishes the machine heartbeat.

## Task flow

1. The orchestrator creates a task and commits its identity to the local database.
2. It publishes an instruction file under **instructions/<STATION_ID>/**.
3. The addressed station claims and validates the instruction.
4. The station obtains local operator confirmation when required.
5. The station performs the operation and writes a status file.
6. The orchestrator reads the status and schedules the next eligible workflow step.

Station agents retain claimed instruction files. This helps prevent an uncertain physical task from being silently repeated after a station restart.

## Data layout

Campaign data follows:

~~~text
data/<CAMPAIGN_NAME>/<EXPERIMENT_NAME>/<TECHNIQUE>/
~~~

Standalone experiments use:

~~~text
data/standalone/<EXPERIMENT_NAME>/<TECHNIQUE>/
~~~

Each experiment data root also contains the orchestrator-managed **experiment_progress.yaml**. NOMAD upload status is recorded separately in **experiment_manifest.json**.

## Control semantics

Campaign Pause and Stop prevent new task issuance. They do not interrupt tasks already issued to a station. Instrument-level safety and interruption procedures remain local to the instrument station and operator.
