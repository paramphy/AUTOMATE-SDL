# Troubleshooting

Use these checks before changing configuration or restarting components.

## Control Center does not open

- Confirm the backend is running on port 8000.
- Open [http://localhost:8000/docs](http://localhost:8000/docs) to check the API.
- Confirm the frontend is running on port 5173, or use the approved Windows launcher.
- Check the launcher logs in **runtime/logs** when using background mode.

## A station or instrument appears offline

- Confirm the station script is running on the correct instrument PC.
- Confirm the PC can access the configured shared root.
- Check **heartbeat/stations/<STATION_ID>.json**.
- Check **heartbeat/machines/<MACHINE_ID>.json**; only one station process per PC should publish this file.
- Confirm **MACHINE_ID** and **STATION_ID** match the **stations** section in **orchestration_config.yaml**.

A missing or stale heartbeat is not treated as online.

## A task stays pending

A pending task may be waiting for the local operator to confirm sample loading. Check the station PC and its operator prompt. Pending does not necessarily mean the instrument is running.

## A campaign folder is missing

Confirm **campaigns_root** points to the parent folder containing the campaign directories. Each campaign should contain **campaign_master.yaml** and **experiments/generation_manifest.yaml**. The Control Center account must have permission to read the folder.

## A task failed or is uncertain

Check the instrument locally and inspect the station status file before retrying. A failed or blocked task may still require physical operator attention. Do not manually delete a claimed instruction file or mark a task failed without confirming the instrument state.

## Existing output is reported as a conflict

Review the existing experiment output before deciding what to do. The system does not silently overwrite an output folder. Use the Control Center's conflict handling and preserve previous data.

## NOMAD status is missing or shows an error

Open **Data & Files** and check the experiment manifest status and NOMAD server health. This page is a read-only status overview; it does not browse measurement files. Check the local manifest and NOMAD directly for further details.
