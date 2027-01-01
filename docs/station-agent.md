# Station Agent Reference

Station agents run independently on instrument computers. Each station controls one instrument and exchanges information with the orchestrator through the configured shared folder only.

## Where to start

The starter code is in **sdl_station_starter/stations/**. Copy **station_template.py** to create a new station, then implement the instrument-specific functions. Keep **sdl_shared_storage_guard.py** in the same directory as every station script; the station template and supplied agents import this shared-storage check. The detailed starter documentation is in the [station starter README](https://github.com/paramphy/AUTOMATE-SDL/blob/main/sdl_station_starter/README.md).

For registration in the Control Center, follow the separate [Adding a New Station guide](https://github.com/paramphy/AUTOMATE-SDL/blob/docs/adding-new-station/docs/ADDING_A_STATION.md).

## Station identity

Every station has two identifiers:

- **MACHINE_ID:** the physical computer.
- **STATION_ID:** the station process and the single instrument it controls.

The **STATION_ID** must match the entry in **backend/config/orchestration_config.yaml**. It determines the station's instruction and status folders.

## Shared-folder protocol

A station watches its own inbox and publishes status and heartbeat files:

~~~text
Orchestration/
├── instructions/<STATION_ID>/
├── status/<STATION_ID>/
└── heartbeat/
    ├── machines/<MACHINE_ID>.json
    └── stations/<STATION_ID>.json
~~~

All stations and the Control Center must use the same shared root. Only one station process per physical PC should publish the machine heartbeat; other station processes on that PC publish their own station heartbeats.

The station checks that the shared experiment folder is readable and writable before claiming an instruction and again immediately before execution. If the share is unavailable, it displays a blocking local warning, does not switch to a local output path, and stops accepting work. If storage is lost while an operation or result publication is in progress, the claimed task is left for researcher inspection; it is not automatically re-executed. The Control Center dashboard displays a persistent shared-storage warning when its own connection is unavailable, and the orchestrator pauses new scheduling.

The station claims an instruction, validates the target machine and station IDs, asks for local operator confirmation when enabled, executes the operation, and publishes a task status. Claimed instruction files are retained as recovery evidence; do not delete them casually.

## Running the station

Run the station script in the logged-in Windows session on the instrument PC. The operator confirmation window requires an interactive desktop. For automatic startup, see the station starter README and the [Windows deployment note](windows-deployment.md).

Before using a real sample, test the station with a controlled task and confirm:

- Its heartbeat is fresh and the instrument reports ready.
- It claims only instructions addressed to its own IDs.
- It reports completed, blocked, cancelled, or failed status correctly.
- Output files appear in the expected experiment technique folder.

Do not add direct API, socket, or database communication to a station agent.
