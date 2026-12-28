# Campaign Operation

This guide describes the normal campaign workflow after the Control Center is installed. For the first-time overview, see [Getting started](GETTING_STARTED.md).

## Before importing

Check that the required instrument stations are online and their instruments are ready. Confirm that the Control Center can access both the shared root and the Campaign Manager campaign folder.

## Import a campaign

1. Open **Campaigns**.
2. Select the campaign folder.
3. Choose **Create a new data folder** for a new run. This is the safest default because previous outputs are kept separately.
4. Select **Import / re-import**.
5. Review the campaign and experiment list.

Importing registers the campaign in AUTOMATE SDL. It does not start instrument operations.

## Start and monitor

Select **Start** when the campaign and its stations are ready. Monitor progress on the Dashboard and Campaigns pages. Open an experiment to inspect its workflow and task status.

Steps within an experiment execute sequentially. Different experiments may run concurrently when their next steps require different available instruments.

## Campaign controls

| Control | What it does |
|---|---|
| **Pause** | Stops issuing new tasks. Tasks already sent to stations continue to be monitored and may finish. |
| **Resume** | Allows the campaign queue to continue. |
| **Stop** | Stops issuing further campaign tasks and preserves progress/history. Already-issued station tasks may continue. |
| **Restart** | Reopens a stopped campaign when the saved state permits. |
| **Retry experiment** | Creates a new attempt for the failed workflow step. |
| **Skip experiment** | Marks the affected experiment as skipped and proceeds with the campaign. |

## Important: instrument operations are local

Pause, Stop, and Restart control workflow scheduling; they do not remotely interrupt an instrument operation already issued to a station.

Before retrying a failed or uncertain task, check the instrument and confirm that the previous operation has stopped and that repeating it is safe. Coordinate with the station operator. Never assume a task marked failed means the physical instrument stopped.

## Data folders

Campaign data is stored under:

~~~text
data/
└── <CAMPAIGN_NAME>/
    └── <EXPERIMENT_NAME>/
        ├── experiment_progress.yaml
        └── <TECHNIQUE>/
~~~

Standalone experiments are stored under **data/standalone/<EXPERIMENT_NAME>/**. Use a new data folder for each campaign run unless there is a deliberate and reviewed reason to reuse an existing location.

Do not manually edit **experiment_progress.yaml** or delete instruction/status files while a station may be working.
