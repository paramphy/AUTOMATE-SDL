# Active learning

The Active Learning page provides a file-driven exploration loop using Ax for trial bookkeeping and BoTorch for Gaussian Process models and uncertainty-based candidate selection.

It is deliberately separate from campaign orchestration. It does not dispatch experiments, create station instructions, or control instruments. Operators review the recommendations and use Campaign Manager to execute selected experiments.

## Runtime layout

The files are stored under backend/data/active_learning/ by default:

~~~text
active_learning/
├── candidate_pool.csv
├── recommendations.csv
├── status.yaml
├── control.yaml
└── logs/
    └── active_learning.log
~~~

The folder is created by the backend. Runtime CSV/YAML/log files and the dedicated virtual environment are ignored by Git.

## Candidate CSV contract

Copy the Sobol-generated candidate table to:

~~~text
backend/data/active_learning/candidate_pool.csv
~~~

The CSV must contain these columns:

- candidate_id: unique, stable identifier for each candidate. It can be your candidate ID or a stable experiment ID.
- Ten numeric input columns, as configured in backend/config/orchestration_config.yaml.
- Four outcome columns. Leave these cells empty until measurements are available.
- experiment_status is optional but strongly recommended.

Default input columns:

~~~text
cu_fraction
s_excess_ratio
sulfurization_temp_C
sulfurization_time_min
sputter_pressure_mTorr
substrate_temp_C
total_metal_power_W
deposition_time_min
ramp_rate_C_min
carrier_gas_flow_sccm
~~~

Default outcome columns:

~~~text
bandgap_eV
log10_sheet_resistance
optical_absorption_800nm_pct
spectral_homogeneity_score
~~~

The optional experiment_status column should use:

- NOT_STARTED for candidates not yet selected.
- RUNNING while an experiment is executing.
- COMPLETED when its measurements are ready.
- FAILED or SKIPPED for candidates that should not be recommended again.

If the status column is absent, a candidate is treated as completed only when all four outcome fields are populated. Keep the column if some measurements may legitimately remain missing after an experiment is complete. In that case, set experiment_status=COMPLETED; each outcome model will use the non-missing observations available for its own metric.

**File ownership:** the active-learning worker only reads candidate_pool.csv. It never edits experimental inputs or measurement results. Your result-export process or operator updates the CSV. Write replacement CSVs atomically where possible (write a temporary file and rename it into place) to avoid the worker reading a partially written file.

## Installation

The main AUTOMATE-SDL backend does not install Ax, BoTorch or PyTorch.

On Windows, install Python 3.12 and run once from PowerShell:

~~~powershell
cd backend
.\setup-active-learning.ps1
~~~

This creates:

~~~text
backend/.venv-active-learning/
~~~

The main backend Python environment is unchanged. The worker is started by FastAPI using the dedicated interpreter.

If Python 3.12 is installed under a different launcher tag, edit backend/setup-active-learning.ps1 accordingly. The configured runtime executable is in active_learning.python_executable in backend/config/orchestration_config.yaml.

## Operation

1. Generate the Sobol candidate pool and copy it to candidate_pool.csv.
2. Make sure the candidate IDs are stable and unique.
3. Sign in to the Control Center and open **Active Learning**.
4. Confirm the CSV and isolated Python environment are ready.
5. Press **Start**.
6. The worker waits until every outcome has at least 10 usable observations.
7. It fits four independent exact Gaussian Processes, one for each outcome.
8. BoTorch scores the unmeasured candidate pool using qNegIntegratedPosteriorVariance. The four outcomes are standardized separately and their acquisition scores are combined with equal weights.
9. The top batch_size candidates are appended to recommendations.csv. The worker then waits for that recommended batch to be measured before selecting another batch.
10. Review the recommendations and execute selected experiments through Campaign Manager. Do not expect this page to dispatch experiments automatically.
11. Update the corresponding candidate rows in candidate_pool.csv with measurements and, when used, experiment_status. The worker detects the completed batch and starts the next iteration.

The batch size and polling interval are configurable in backend/config/orchestration_config.yaml.

## Status and controls

- status.yaml is the worker's status report, including progress, per-outcome observation counts, standardized posterior uncertainty, a history of iterations and a convergence/plateau indicator.
- control.yaml is written by the UI with START, PAUSE, RESUME or STOP.
- recommendations.csv is an append-only record of recommended candidates and their acquisition scores.
- logs/active_learning.log records worker activity and errors.

Pause prevents new recommendations but preserves the current batch and files. Stop ends the worker process; it does not stop experiments already imported into or running through Campaign Manager.

A PLATEAU_CANDIDATE status means the recent reductions in mean standardized posterior uncertainty have become small. It is a review flag, not an automatic stopping rule and not proof that the material system is fully understood. Prediction accuracy and scientific coverage must also be reviewed.

## Missing measurements and model scope

Each outcome is modelled independently. A completed experiment can contribute to the models for the outcomes that have values, while missing outcomes are omitted from their respective model fits. The worker waits for a recommended experiment to be marked completed (or, without an explicit status column, for all four outcomes to be present) before selecting another batch.

The first version uses exact Gaussian Processes. This is appropriate for an initial candidate pool and modest numbers of completed measurements. Monitor fitting time as the dataset grows; this version does not yet switch automatically to approximate/variational GP models.

The reported uncertainty is the mean posterior standard deviation over the candidate pool, in standardized outcome units. It is a model diagnostic, not a physical measurement uncertainty. Refitting GP hyperparameters can cause this value to increase between iterations.

## Configuration

Default columns and thresholds are in backend/config/orchestration_config.yaml under active_learning:

- minimum_observations_per_metric: default 10.
- batch_size: default 5.
- poll_interval_seconds: default 10.
- parameter_columns: candidate inputs.
- outcome_columns: measurements modelled separately.

This first version supports one active-learning workspace at a time. Back up the folder before replacing a candidate pool for a different study.
