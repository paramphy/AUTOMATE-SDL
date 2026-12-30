# AUTOMATE SDL

**Version:** 0.5.0  
**Status:** Feature-frozen; testing and stabilization.

AUTOMATE SDL coordinates laboratory campaigns, experiments, and instrument stations. The Control Center provides the user interface; the orchestrator schedules workflow tasks; independent station agents operate instruments.

Station agents communicate with the orchestrator only through shared-folder instruction, status, and heartbeat files. They do not connect to the backend API or SQLite database.

## Documentation

The documentation site is the main place to learn and operate the system:

**[AUTOMATE SDL Documentation](https://paramphy.github.io/AUTOMATE-SDL/)**

Start here:

- [Getting started](docs/GETTING_STARTED.md)
- [Campaign operation](docs/campaigns.md)
- [Active learning](docs/active-learning.md)
- [Installation and upgrades](docs/installation.md)
- [Windows background operation](docs/windows-deployment.md)
- [Station agent reference](docs/station-agent.md)
- [Detailed system reference](docs/technical-reference.md)

The guide for [adding a new station](https://github.com/paramphy/AUTOMATE-SDL/blob/docs/adding-new-station/docs/ADDING_A_STATION.md) is currently in a separate documentation pull request.

## Repository layout

| Directory | Contents |
|---|---|
| **backend/** | FastAPI backend, SQLite models, and orchestrator; optional isolated Ax/BoTorch active-learning worker |
| **frontend/** | React + TypeScript Control Center |
| **sdl_station_starter/** | Station templates and instrument station agents |
| **docs/** | User, installation, operations, and technical documentation |
| **.github/workflows/** | Automated tests and documentation publishing |

## Quick links

- Main configuration: **backend/config/orchestration_config.yaml**
- Backend API documentation: http://localhost:8000/docs
- Windows start/stop scripts: **start-sdl.ps1** and **stop-sdl.ps1**

## Documentation site setup

The documentation is built with [Zensical](https://zensical.org/) and published through GitHub Pages.

To preview it locally:

~~~powershell
py -3.11 -m venv .docs-venv
.\.docs-venv\Scripts\Activate.ps1
pip install -r requirements-docs.txt
zensical serve
~~~

Open http://localhost:8000.

To publish the site, enable **Settings → Pages → Build and deployment → Source: GitHub Actions** in the repository. The workflow deploys the site whenever documentation changes are pushed to **main**.

## Project scope

The feature set is frozen. Changes should focus on testing, bug fixes, safe data handling, deployment, and reliability. Avoid adding features or changing working behaviour without an explicit decision to reopen development.
