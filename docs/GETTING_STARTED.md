# Getting Started with AUTOMATE SDL

This guide is for laboratory users operating AUTOMATE SDL for the first time. It covers the normal workflow for running a campaign. Installation and system configuration are described in the main [README](../README.md).

## 1. Open the Control Center

1. Open the Control Center URL provided by your system administrator.
2. Sign in with your laboratory account.
3. If this is a new installation, create the initial account when prompted.

The **Dashboard** gives an overview of campaign progress and station/instrument status.

## 2. Check station availability

Before starting an experiment:

- Open **Machines** and **Instruments**.
- Check that the required machines and stations are online.
- Confirm that the instruments needed by your campaign are ready.
- If a required station is offline or an instrument is unavailable, ask the person responsible for that station before proceeding.

A station must be running and connected to the configured shared folder to receive work.

## 3. Import a campaign

1. Open **Campaigns**.
2. Select the campaign folder you want to run.
3. Choose **Create a new data folder** unless you have a specific reason to reuse an existing data folder. This keeps previous experimental data separate.
4. Select **Import / re-import**.
5. Review the imported campaign and its experiments.

Importing a campaign registers its experiments with AUTOMATE SDL. It does not start laboratory operations.

## 4. Start and monitor the campaign

1. When the campaign and required stations are ready, select **Start**.
2. Follow progress on the **Campaigns** and **Dashboard** pages.
3. Open an experiment to inspect its workflow and task status.
4. Follow any local instructions at the instrument station, such as sample-loading confirmation.

Experiments run their workflow steps in sequence. Different experiments may run at the same time when they need different available instruments.

## 5. If something goes wrong

If a task fails, becomes blocked, or is cancelled, the campaign may pause and require operator attention.

- **Retry experiment:** try the failed workflow step again after the problem has been resolved.
- **Skip experiment:** skip the affected experiment and allow the campaign to continue.
- **Pause:** stop issuing new tasks temporarily.
- **Resume:** allow scheduling to continue.
- **Stop campaign:** stop issuing new campaign tasks while preserving progress and history.

**Important:** Pause and Stop do not physically interrupt an operation that has already been sent to an instrument. Check the instrument and coordinate with the station operator before taking any physical action. Do not retry a task until you have confirmed that the previous operation is safe to repeat.

## 6. Check experimental data and NOMAD status

Open **Data & Files** to view the NOMAD upload status reported by the experiment manifests and the configured NOMAD server health.

This page is a status overview; it is not a file browser. Check the experiment's data folder or NOMAD directly when you need to inspect the actual measurement files.

## Basic operating reminders

- Import and review a campaign before starting it.
- Check station and instrument availability before running.
- Use **Create a new data folder** to keep each run's output separate.
- Do not manually edit generated progress files or delete shared-folder task files.
- When in doubt, contact the person responsible for the instrument before retrying or intervening.

For installation and upgrades, see [Installation](installation.md). For campaign controls, see [Campaign operation](campaigns.md), and for common issues see [Troubleshooting](troubleshooting.md).
