# Release notes: v0.4.7

Historical release notes for v0.4.7. The current repository README identifies the application as version 0.5.0.

- The experiment API now includes `planned_steps`, derived read-only from each experiment's stored source YAML.
- The workflow diagram renders every planned step from start to finish, including steps that have not yet been issued to a station.
- Existing task records determine each step's live state: completed, running, awaiting station confirmation, failed, or not yet issued.
- No database migration, task scheduling change, station-agent change, YAML schema change, or orchestration behavior change.
- Preserves the v0.4.6 hotfix importing the `Database` navigation icon.
