# SDL single-file Station starter

This starter contains independent Station programs. Each station script includes its own shared-folder protocol, heartbeats, operator popup, instruction validation, status publishing and operation implementation. Keep `sdl_shared_storage_guard.py` alongside the station scripts; it checks that the shared experiment folder is readable and writable before tasks are claimed or executed.

```text
stations/
  station_template.py          # copy this file to create a new Station
  sdl_shared_storage_guard.py  # required shared-storage availability guard
  thorcam_station.py    # Thorlabs camera Station using thorcam_api
  pi_demo_station.py    # hardware-free Monte Carlo pi test Station
examples/
  submit_task.py        # submit a test instruction into an inbox
```

## Shared-folder paths used

The code uses the agreed paths only; it does not create extra protocol directories:

- `instructions/<STATION_ID>/task-*.json`
- `status/<STATION_ID>/<task_id>.json`
- `heartbeat/machines/<MACHINE_ID>.json`
- Instrument readiness is included in `heartbeat/stations/<STATION_ID>.json`.

When a task is claimed, the instruction is atomically renamed in-place to `task-....json.claimed`. The claimed file is deliberately retained. If the Station crashes, it will **not** silently repeat a physical operation. Inspect the instrument and status before manually deciding how to recover it.

## Configure and run the Pi demo first

1. Edit `SHARED_FOLDER` in `stations/pi_demo_station.py` to the actual shared root, or use the mapped drive available to the logged-in user.
2. Run the Station in an interactive Windows user session:

   ```powershell
   python stations/pi_demo_station.py
   ```

3. From another terminal, submit a task:

   ```powershell
   python examples/submit_task.py --shared Z:\SDL-SHARED --machine DEMO-PC --station PI_DEMO --operation demo.estimate_pi --parameters '{"samples": 1000000, "seed": 7}'
   ```

4. The Station popup appears. Press **Ready / Start**. Check `status/DEMO-PC/<task_id>.json` for `completed` and the `pi_estimate` result.

The popup is mandatory for every task by default. **Problem** publishes `blocked`; **Cancel** publishes `cancelled`. A blocked or cancelled task is not automatically retried.

Before claiming work and immediately before starting an operation, the station verifies that the configured shared folder is mounted and writable. If the share becomes unavailable, a blocking warning is shown on the station PC and the station stops accepting tasks. Scientific outputs are never redirected to a local fallback. If storage fails during an operation or completion publication, leave the claimed task for researcher inspection; do not retry it automatically.

## ThorCam Station

1. On the camera PC, install the Thorlabs TSI Camera SDK and its native dependencies, use 64-bit Python, and install the user's `thorcam_api` package in that environment.
2. Edit `MACHINE_ID`, `SHARED_FOLDER` and timing settings at the top of `stations/thorcam_station.py`.
3. Run it in the logged-in desktop session:

   ```powershell
   python stations/thorcam_station.py
   ```

4. Submit a capture task (adjust the path as needed):

   ```powershell
   python examples/submit_task.py --shared Z:\SDL-SHARED --machine SULFURIZATION-PC --station THORCAM --operation camera.capture --experiment EXP_0001 --sample SAMPLE_001 --parameters '{"output_path":"data/EXP_0001/hyperspectral/thorcam_test.tif","exposure_ms":10,"gain":0}'
   ```

The camera Station expects the wrapper interface previously discussed: `from thorcam_api import ThorCam`, context-manager use, `set_parameters(exposure_ms=..., gain=...)`, `capture()`, and `save(frame, path)`. I have not been able to inspect the currently installed `thorcam_api` source in this conversation, so verify these method signatures against the installed v0.1 package before connecting the camera. If they differ, only the `check_instrument()` and `execute()` hooks should need adjustment.

A `camera.check` task can test connectivity without capturing a frame. The camera check opens and closes the camera, so it may briefly reserve the device; increase `INSTRUMENT_CHECK_INTERVAL_S` or adapt the check if this conflicts with acquisition.

## Windows popup requirement

The Station can run as a background process, but Tkinter needs an interactive desktop. In Task Scheduler, select **Run only when user is logged on** if the popup must be visible. A Windows service or a task running in a non-interactive session will not display the popup to the operator.

## Task and status conventions

Instruction JSON requires `operation`; recommended fields are `task_id`, `experiment_id`, `sample_id`, `machine_id`, `station_id`, `parameters`, and `operator_instructions`. The Station validates exact `machine_id` and `station_id` matches before claiming an instruction.

Statuses currently published: `waiting_for_operator`, `running`, `completed`, `blocked`, `cancelled`, `failed`. Machine heartbeat states include `online`, `busy`, `offline`. The Station heartbeat includes `instrument_state` values such as `ready`, `unavailable`, `waiting_for_operator`, `busy`, `fault`, and `offline`.

This is a starter protocol, not yet a full production recovery mechanism. Ensure the Orchestrator uses unique task IDs and treats status files as the task outcome. Do not delete `.claimed` files until recovery has been reviewed.


## Station identity (protocol 1.2)

Every Station configuration defines two identities:

- `MACHINE_ID`: physical computer (for example, `SULFURIZATION-PC`).
- `STATION_ID`: independently running Station process and the identity of its one exclusively controlled instrument (for example, `THORCAM` or `SULFURIZATION`).

The orchestrator writes each task to `instructions/<STATION_ID>/` and reads the matching status from `status/<STATION_ID>/`. Task JSON contains `machine_id` and `station_id`; a Station validates both before execution.

Each Station publishes one heartbeat at `heartbeat/stations/<STATION_ID>.json`. It includes the Station process state and `instrument_state` (ready, busy, unavailable, fault, or offline). Exactly one process per physical computer should publish `heartbeat/machines/<MACHINE_ID>.json`; set `PUBLISH_MACHINE_HEARTBEAT = False` in all other Station processes on that computer.

Multiple Stations may therefore run on one computer without sharing an inbox or overwriting each other's task status.
