# Run AUTOMATE SDL in the Background on Windows

This guide explains how to run the existing Control Center using the repository's Windows launcher scripts. It does not change the backend, database, orchestration, station protocol, or station-agent code.

## One-time setup

1. Extract the project to a permanent folder, for example `C:\SDL\sdl-control-center`.
2. Complete the backend setup from the main README: create `backend\.venv`, install `backend\requirements.txt`, and run `python -m app.seed` only if this is a fresh database setup.
3. Install Node.js LTS if it is not already installed.
4. Open PowerShell in the project folder and run:

   ```powershell
   Set-ExecutionPolicy -Scope Process Bypass
   .\build-sdl.ps1
   ```

   This installs frontend dependencies and creates the production frontend build. Repeat it after frontend source changes.

5. Check `backend\config\orchestration_config.yaml`. Prefer a UNC shared-folder path (for example `\\server\share\SDL-SHARED`) over a mapped drive letter when the application is launched automatically, because mapped drives may not exist in another logon session.

## Start and stop manually

Start both services without terminal windows:

```powershell
.\start-sdl.ps1
```

Open `http://localhost:5173` (or `http://<host-PC-IP>:5173` from another permitted computer).

Stop the services:

```powershell
.\stop-sdl.ps1
```

Logs are written to `runtime\logs`. Process IDs are stored in `runtime\pids`. The `runtime` folder is generated at runtime and should not be committed to Git.

## Start automatically at Windows logon (Task Scheduler)

Task Scheduler is recommended because it is built into Windows and does not require installing a service manager.

1. Open **Task Scheduler** → **Create Task**.
2. Name: `SDL Control Center`.
3. Select **Run only when user is logged on**. This is recommended when the shared folder is a mapped drive or requires the user's interactive network credentials.
4. Add an **At log on** trigger for the Windows account that runs the Control Center.
5. Add an action: **Start a program**.
   - Program/script: `powershell.exe`
   - Arguments: `-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "C:\SDL\sdl-control-center\start-sdl.ps1"`
   - Start in: `C:\SDL\sdl-control-center`
6. In Settings, allow the task to be run on demand. Avoid configuring multiple simultaneous instances.
7. Save and use **Run** to test it. The services should start without leaving terminal windows open.

To stop at the end of a session, run `stop-sdl.ps1`. If you want automatic shutdown at logoff, create a separate At log off task that runs `stop-sdl.ps1`; note that Windows may terminate logoff tasks quickly, so manual stop is more reliable.

## Important operational notes

- The launcher uses Uvicorn on port `8000` and the Vite production preview server on port `5173`, matching the current frontend proxy configuration.
- Keep the Control Center PC awake while experiments are active. Sleep, shutdown, or network loss will stop orchestration monitoring and new task issuance. Already-issued station tasks may continue and report status files when connectivity returns.
- The shared folder must be reachable by the Windows account running the task.
- Do not run the old development servers (`uvicorn` / `npm run dev`) at the same time as this launcher; that can cause port conflicts.
- If a service does not start, inspect `runtime\logs\backend.err.log` or `runtime\logs\frontend.err.log`.
- The stop script terminates the process trees whose PIDs were recorded by the launcher. Do not manually edit PID files while services are running.
