# Installation and Upgrades

This page covers a standard Windows installation of the Control Center. For running the application without open terminals, see [Windows deployment](windows-deployment.md).

## Requirements

- Windows computer for the Control Center.
- Python 3.11.
- Node.js 22 or a compatible current LTS release.
- Access to the laboratory shared folder.
- Access to the Campaign Manager campaign folder.
- Instrument-specific drivers and SDKs installed separately on each station PC.

## Fresh installation

### 1. Get the repository

Open PowerShell:

~~~powershell
cd C:\LabSoftware
git clone https://github.com/paramphy/AUTOMATE-SDL.git
cd AUTOMATE-SDL
~~~

### 2. Configure the shared folders

Edit **backend/config/orchestration_config.yaml**.

Set:

- **paths.shared_root** to the shared folder used by the Control Center and all station agents.
- **paths.campaigns_root** to the parent folder containing Campaign Manager campaign folders.
- **settings.demo_mode_enabled** to **false** for normal laboratory operation.
- **stations**, **routes**, and **operations** to match the deployed station agents.

All computers must use the same shared root. Restart the backend after changing this file.

### 3. Install the backend

~~~powershell
cd C:\LabSoftware\AUTOMATE-SDL\backend
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
python -m app.seed
~~~

Run **python -m app.seed** for a fresh database setup. It creates missing default station and instrument records; it does not clear existing records.

### 4. Install and build the frontend

Open a second PowerShell window:

~~~powershell
cd C:\LabSoftware\AUTOMATE-SDL\frontend
npm ci
npm run build
~~~

### 5. Start the application

Start the backend:

~~~powershell
cd C:\LabSoftware\AUTOMATE-SDL\backend
.\.venv\Scripts\Activate.ps1
uvicorn app.main:app --host 0.0.0.0 --port 8000
~~~

Start the frontend in a second window:

~~~powershell
cd C:\LabSoftware\AUTOMATE-SDL\frontend
npm run dev
~~~

Open [http://localhost:5173](http://localhost:5173). The backend API documentation is at [http://localhost:8000/docs](http://localhost:8000/docs).

On the first run, create the initial local account when prompted. There is no published default password.

## Upgrade an existing installation

1. Stop the backend and frontend.
2. Back up **backend/data/sdl_control.db** and **backend/config/orchestration_config.yaml**.
3. Pull the intended update from **main**.
4. Update backend dependencies with **pip install -r requirements.txt**.
5. Update frontend dependencies with **npm ci**, then run **npm run build**.
6. Restart the application.

**Keep the existing SQLite database when upgrading. Do not delete it to install a new version.** Preserve the laboratory shared folder and its contents. Reconcile local configuration changes with the updated example rather than overwriting them blindly.

For unattended or background operation, use the repository's [Windows deployment instructions](windows-deployment.md).
