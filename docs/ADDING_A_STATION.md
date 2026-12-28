# Adding a New Station

This guide explains how to connect a new instrument computer and station agent to AUTOMATE SDL. It assumes the technique you want to run is already supported by the orchestrator.

## 1. Prepare the station agent

1. On the instrument PC, get the latest repository and open `sdl_station_starter/stations/`.
2. Copy `station_template.py` and give the copy a clear name, for example `my_instrument_station.py`.
3. Install the required Python packages, instrument SDKs, and drivers on that PC.
4. Implement the instrument-specific functions in the copied file:
   - `initialise()` – connect to and initialise the instrument.
   - `check_instrument()` – report whether it is ready.
   - `execute(operation, parameters, task)` – perform the requested operation and return its result.
   - `shutdown()` – safely release instrument resources.

## 2. Set the station identity

At the top of the station file, set:

```python
MACHINE_ID = "MY-INSTRUMENT-PC"
STATION_ID = "MY_INSTRUMENT"
SHARED_FOLDER = Path(r"\\\\server\\shared\\Orchestration")
```

- `MACHINE_ID` identifies the physical computer.
- `STATION_ID` identifies this station process and its single instrument. It must be unique.
- `SHARED_FOLDER` must point to the same shared root used by the Control Center and other stations.

Set `PUBLISH_MACHINE_HEARTBEAT = True` for exactly one station process on each physical computer. If multiple station processes run on the same PC, set it to `False` for all the others.

## 3. Register it in the Control Center

Edit `backend/config/orchestration_config.yaml`.

Add the station under `stations`:

```yaml
stations:
  MY_INSTRUMENT:
    name: My Instrument Station
    machine_id: MY-INSTRUMENT-PC
```

For an existing supported technique, point its route to the new `STATION_ID` and set the operation name that the station's `execute()` function handles:

```yaml
routes:
  technique_key: MY_INSTRUMENT

operations:
  technique_key: instrument.run
```

Use the actual technique key already recognised by the workflow and orchestrator. The operation string must match what the new station implements. Do not add a new technique key unless that technique is already supported by the workflow parser and scheduler; adding a completely new technique requires software changes beyond station registration.

Restart the backend after changing the YAML configuration.

## 4. Start and verify the station

1. Start the station script on the instrument PC.
2. Check that it can access the shared folder and publishes:
   - `heartbeat/stations/<STATION_ID>.json`
   - `heartbeat/machines/<MACHINE_ID>.json` (from the one process assigned to publish the machine heartbeat).
3. Confirm the station and instrument appear online/ready in the Control Center.
4. Run a controlled test task or test campaign. Confirm the station claims the correct instruction, publishes a terminal task status, and writes its output to the expected experiment folder.

Run the station in an interactive logged-in Windows session when operator confirmation popups are enabled. For background startup details, see the station starter [README](../sdl_station_starter/README.md).

## Important

Each station controls one instrument and communicates with the orchestrator only through shared-folder instruction, status, and heartbeat files. Do not add direct API, socket, or database communication. Do not test with a live sample until the station has passed a controlled test.
