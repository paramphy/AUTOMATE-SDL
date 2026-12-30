# AUTOMATE SDL Documentation

AUTOMATE SDL is a campaign execution and laboratory orchestration system for coordinating experiments across independent instrument stations.

Use this site for day-to-day operation, installation, station setup, and system reference.

## Start here

| What you need to do | Read this |
|---|---|
| Use the system for the first time | [Getting started](GETTING_STARTED.md) |
| Import, run, and monitor a campaign | [Campaign operation](campaigns.md) |
| Run model-guided materials exploration | [Active learning](active-learning.md) |
| Install or update the Control Center | [Installation and upgrades](installation.md) |
| Add an instrument station | [Adding a station](https://github.com/paramphy/AUTOMATE-SDL/blob/docs/adding-new-station/docs/ADDING_A_STATION.md) |
| Configure or troubleshoot a station agent | [Station agent reference](station-agent.md) |
| Understand the system design | [Architecture](architecture.md) |
| Run the Control Center in the background | [Windows deployment](windows-deployment.md) |

## How the system fits together

- **Control Center:** user interface and backend.
- **Orchestrator:** schedules experiment workflow tasks.
- **Station agents:** independently run on instrument computers and operate one instrument each.
- **Shared folder:** carries task instructions, status updates, heartbeats, and experiment outputs.
- **Active learning:** a separate Ax/BoTorch worker proposes candidate experiments from a CSV pool. It does not execute experiments or change station behaviour.

The station agents do not communicate directly with the backend API or SQLite database.

## Project status

The system is feature-frozen and in its testing and stabilization phase. Documentation describes the existing implementation; it is not a roadmap for new features.

For detailed operational and implementation notes, see the [technical reference](technical-reference.md).
