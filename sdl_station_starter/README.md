# SDL single-file Station starter

This starter contains three independent Station programs. Each Station is one Python file and includes its own shared-folder protocol, heartbeats, operator popup, instruction validation, status publishing and operation implementation.

```text
stations/
  station_template.py   # copy this file to create a new Station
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
- `heartbeat/instruments/<INSTRUMENT_ID>.json`

When a task is claimed, the instruction is atomically renamed in-place to `task-....json.claimed`. The claimed file is deliberately retained. If the Station crashes, it will **not** silently repeat a physical operation. Inspect the instrument and status before manually deciding how to recover it.

## Configure and run the Pi demo first

1. Edit `SHARED_FOLDER` in `stations/pi_demo_station.py` to the actual shared root, or use the mapped drive available to the logged-in user.
2. Run the Station in an interactive Windows user session:

   ```powershell
   python stations/pi_demo_station.py
   ```

3. From another terminal, submit a task:

   ```powershell
   python examples/submit_task.py --shared Z:\SDL-SHARED --machine DEMO-PC --instrument PI-DEMO --operation demo.estimate_pi --parameters '{"samples": 1000000, "seed": 7}'
   ```

4. The Station popup appears. Press **Ready / Start**. Check `status/DEMO-PC/<task_id>.json` for `completed` and the `pi_estimate` result.

The popup is mandatory for every task by default. **Problem** publishes `blocked`; **Cancel** publishes `cancelled`. A blocked or cancelled task is not automatically retried.

## ThorCam Station

1. On the camera PC, install the Thorlabs TSI Camera SDK and its native dependencies, use 64-bit Python, and install the user's `thorcam_api` package in that environment.
2. Edit `MACHINE_ID`, `SHARED_FOLDER` and timing settings at the top of `stations/thorcam_station.py`.
3. Run it in the logged-in desktop session:

   ```powershell
   python stations/thorcam_station.py
   ```

4. Submit a capture task (adjust the path as needed):

   ```powershell
   python examples/submit_task.py --shared Z:\SDL-SHARED --machine SULFURIZATION-PC --instrument THORCAM --operation camera.capture --experiment EXP_0001 --sample SAMPLE_001 --parameters '{"output_path":"data/EXP_0001/hyperspectral/thorcam_test.tif","exposure_ms":10,"gain":0,"binning":1}'
   ```

The camera Station expects the wrapper interface previously discussed: `from thorcam_api import ThorCam`, context-manager use, `set_parameters(exposure_ms=..., gain=..., binning=...)`, `capture()`, and `save(frame, path)`. I have not been able to inspect the currently installed `thorcam_api` source in this conversation, so verify these method signatures against the installed v0.1 package before connecting the camera. If they differ, only the `check_instrument()` and `execute()` hooks should need adjustment.

A `camera.check` task can test connectivity without capturing a frame. The camera check opens and closes the camera, so it may briefly reserve the device; increase `INSTRUMENT_CHECK_INTERVAL_S` or adapt the check if this conflicts with acquisition.

## Windows popup requirement

The Station can run as a background process, but Tkinter needs an interactive desktop. In Task Scheduler, select **Run only when user is logged on** if the popup must be visible. A Windows service or a task running in a non-interactive session will not display the popup to the operator.

## Task and status conventions

Instruction JSON requires `operation`; recommended fields are `task_id`, `experiment_id`, `sample_id`, `machine_id`, `instrument_id`, `parameters`, and `operator_instructions`. The Station requires exact `machine_id` and `instrument_id` matches before claiming an instruction. Each instrument agent skips instructions addressed to other instruments sharing the same machine inbox.

Statuses currently published: `waiting_for_operator`, `running`, `completed`, `blocked`, `cancelled`, `failed`. Machine heartbeat states include `online`, `busy`, `offline`; instrument heartbeat states include `ready`, `unavailable`, `waiting_for_operator`, `busy`, `fault`, `offline`.

This is a starter protocol, not yet a full production recovery mechanism. Ensure the Orchestrator uses unique task IDs and treats status files as the task outcome. Do not delete `.claimed` files until recovery has been reviewed.


## Station identity (protocol 1.1)

Every Station configuration must define three independent identifiers:

- `MACHINE_ID`: physical computer (for example, `SULFURIZATION-PC`).
- `STATION_ID`: unique running Station process (for example, `THORCAM` or `SULFURIZATION`).
- `INSTRUMENT_ID`: instrument controlled by that process.

The orchestrator writes each task to `instructions/<STATION_ID>/` and reads the matching status from `status/<STATION_ID>/`. The task JSON contains all three identifiers. A Station must validate all three before execution.

Each Station publishes `heartbeat/stations/<STATION_ID>.json` and `heartbeat/instruments/<INSTRUMENT_ID>.json`. Exactly one process per physical computer should publish `heartbeat/machines/<MACHINE_ID>.json`; set `PUBLISH_MACHINE_HEARTBEAT = False` in all other Station processes on that computer.

Multiple Stations may therefore run on one computer without sharing an inbox or overwriting each other's task status.
