"""File-driven Ax/BoTorch active-learning worker.

The worker deliberately does not control instruments or edit candidate measurements.
It reads candidate_pool.csv, records historical trials in an in-memory Ax Client,
fits one BoTorch GP per outcome, and writes recommendations.csv / status.yaml.
"""

from __future__ import annotations

import logging
import os
import time
from datetime import datetime, timezone
from typing import Any

import numpy as np
import pandas as pd
import torch
import yaml

from ax.api.client import Client
from ax.api.configs import RangeParameterConfig
from botorch.acquisition.active_learning import qNegIntegratedPosteriorVariance
from botorch.fit import fit_gpytorch_mll
from botorch.models import SingleTaskGP
from gpytorch.mlls import ExactMarginalLogLikelihood

from app.core.config import (
    ACTIVE_LEARNING_DIR,
    ACTIVE_LEARNING_SETTINGS,
)

CONTROL_FILE = ACTIVE_LEARNING_DIR / "control.yaml"
STATUS_FILE = ACTIVE_LEARNING_DIR / "status.yaml"
CANDIDATE_FILE = ACTIVE_LEARNING_DIR / "candidate_pool.csv"
RECOMMENDATION_FILE = ACTIVE_LEARNING_DIR / "recommendations.csv"
PID_FILE = ACTIVE_LEARNING_DIR / ".engine.pid"
LOG_DIR = ACTIVE_LEARNING_DIR / "logs"
LOG_FILE = LOG_DIR / "active_learning.log"

PARAMETER_NAMES = list(
    ACTIVE_LEARNING_SETTINGS.get("parameter_columns") or [
        "cu_fraction",
        "s_excess_ratio",
        "sulfurization_temp_C",
        "sulfurization_time_min",
        "sputter_pressure_mTorr",
        "substrate_temp_C",
        "total_metal_power_W",
        "deposition_time_min",
        "ramp_rate_C_min",
        "carrier_gas_flow_sccm",
    ]
)
OUTCOME_NAMES = list(
    ACTIVE_LEARNING_SETTINGS.get("outcome_columns") or [
        "bandgap_eV",
        "log10_sheet_resistance",
        "optical_absorption_800nm_pct",
        "spectral_homogeneity_score",
    ]
)
CANDIDATE_ID_COLUMN = str(
    ACTIVE_LEARNING_SETTINGS.get("candidate_id_column") or "candidate_id"
)
EXPERIMENT_STATUS_COLUMN = str(
    ACTIVE_LEARNING_SETTINGS.get("experiment_status_column") or "experiment_status"
)
POLL_SECONDS = max(
    2.0, float(ACTIVE_LEARNING_SETTINGS.get("poll_interval_seconds", 10))
)
MIN_OBSERVATIONS = max(
    3, int(ACTIVE_LEARNING_SETTINGS.get("minimum_observations_per_metric", 10))
)
BATCH_SIZE = max(1, int(ACTIVE_LEARNING_SETTINGS.get("batch_size", 5)))
SEED = int(ACTIVE_LEARNING_SETTINGS.get("random_seed", 20261230))
SCORE_CHUNK_SIZE = max(
    1, int(ACTIVE_LEARNING_SETTINGS.get("score_chunk_size", 16))
)
PLATEAU_RELATIVE_CHANGE = float(
    ACTIVE_LEARNING_SETTINGS.get("plateau_relative_change", 0.01)
)

COMPLETE_STATES = {"COMPLETED", "COMPLETE", "DONE", "FINISHED", "MEASURED"}
RUNNING_STATES = {"RUNNING", "IN_PROGRESS", "IN PROGRESS"}
FAILED_STATES = {"FAILED", "ERROR"}
SKIPPED_STATES = {"SKIPPED", "CANCELLED", "CANCELED"}

torch.set_default_dtype(torch.double)
torch.set_num_threads(1)
torch.manual_seed(SEED)
np.random.seed(SEED)


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def atomic_write_yaml(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    with temporary.open("w", encoding="utf-8", newline="\n") as stream:
        yaml.safe_dump(payload, stream, sort_keys=False, allow_unicode=True)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, path)


def read_yaml(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        value = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, UnicodeError, yaml.YAMLError):
        return {}
    return value if isinstance(value, dict) else {}


def write_status(previous: dict[str, Any], **updates: Any) -> dict[str, Any]:
    payload = dict(previous)
    payload.update(updates)
    payload["last_updated"] = utc_now()
    atomic_write_yaml(STATUS_FILE, payload)
    return payload


def read_control() -> str:
    command = str(read_yaml(CONTROL_FILE).get("command", "START")).strip().upper()
    return command if command in {"START", "PAUSE", "RESUME", "STOP"} else "START"


def read_candidate_pool() -> pd.DataFrame:
    if not CANDIDATE_FILE.is_file():
        raise FileNotFoundError(
            f"Candidate file not found: {CANDIDATE_FILE}. "
            "Copy the Sobol-generated CSV to this location."
        )

    frame = pd.read_csv(CANDIDATE_FILE, dtype={CANDIDATE_ID_COLUMN: "string"})
    required = [CANDIDATE_ID_COLUMN, *PARAMETER_NAMES, *OUTCOME_NAMES]
    missing = [column for column in required if column not in frame.columns]
    if missing:
        raise ValueError(
            "candidate_pool.csv is missing required columns: " + ", ".join(missing)
        )
    if frame.empty:
        raise ValueError("candidate_pool.csv contains no candidate rows.")
    if frame[CANDIDATE_ID_COLUMN].isna().any():
        raise ValueError(f"{CANDIDATE_ID_COLUMN} contains empty values.")
    frame[CANDIDATE_ID_COLUMN] = frame[CANDIDATE_ID_COLUMN].astype(str).str.strip()
    if frame[CANDIDATE_ID_COLUMN].duplicated().any():
        duplicates = frame.loc[
            frame[CANDIDATE_ID_COLUMN].duplicated(), CANDIDATE_ID_COLUMN
        ].head(5).tolist()
        raise ValueError(f"Candidate IDs must be unique. Duplicates: {duplicates}")

    for column in [*PARAMETER_NAMES, *OUTCOME_NAMES]:
        frame[column] = pd.to_numeric(frame[column], errors="coerce")

    bad_inputs = frame[PARAMETER_NAMES].isna().any(axis=1)
    if bad_inputs.any():
        ids = frame.loc[bad_inputs, CANDIDATE_ID_COLUMN].head(5).tolist()
        raise ValueError(
            "Every candidate must have numeric values for all input parameters. "
            f"Invalid candidate IDs include: {ids}"
        )
    if not np.isfinite(frame[PARAMETER_NAMES].to_numpy(dtype=float)).all():
        raise ValueError("Candidate input parameters contain infinite values.")

    return frame.reset_index(drop=True)


def candidate_state(frame: pd.DataFrame) -> pd.Series:
    all_outcomes_present = frame[OUTCOME_NAMES].notna().all(axis=1)
    if EXPERIMENT_STATUS_COLUMN in frame.columns:
        states = (
            frame[EXPERIMENT_STATUS_COLUMN]
            .fillna("")
            .astype(str)
            .str.strip()
            .str.upper()
        )
        # An empty status is inferred as completed only when all four outcomes
        # are present. Explicit RUNNING / FAILED / SKIPPED states take priority.
        return states.mask(states.eq("") & all_outcomes_present, "COMPLETED")
    return pd.Series(
        np.where(all_outcomes_present, "COMPLETED", "NOT_STARTED"),
        index=frame.index,
        dtype="string",
    )


def active_parameter_columns(frame: pd.DataFrame) -> list[str]:
    """Return inputs that actually vary in this candidate pool."""
    active = [
        name
        for name in PARAMETER_NAMES
        if frame[name].nunique(dropna=True) > 1
    ]
    if not active:
        raise ValueError(
            "At least one configured input parameter must vary in candidate_pool.csv."
        )
    return active


def summarize_candidates(frame: pd.DataFrame) -> dict[str, int]:
    states = candidate_state(frame)
    complete = states.isin(COMPLETE_STATES)
    running = states.isin(RUNNING_STATES)
    failed = states.isin(FAILED_STATES)
    skipped = states.isin(SKIPPED_STATES)
    return {
        "total_candidates": int(len(frame)),
        "completed": int(complete.sum()),
        "running": int(running.sum()),
        "failed": int(failed.sum()),
        "skipped": int(skipped.sum()),
        "remaining": int((~(complete | running | failed | skipped)).sum()),
    }


def read_recommendations() -> pd.DataFrame:
    if not RECOMMENDATION_FILE.is_file():
        return pd.DataFrame()
    try:
        return pd.read_csv(
            RECOMMENDATION_FILE,
            dtype={CANDIDATE_ID_COLUMN: "string"},
        ).fillna({"recommendation_status": "RECOMMENDED"})
    except pd.errors.EmptyDataError:
        return pd.DataFrame()


def write_recommendations(frame: pd.DataFrame) -> None:
    temporary = RECOMMENDATION_FILE.with_suffix(".csv.tmp")
    frame.to_csv(temporary, index=False)
    os.replace(temporary, RECOMMENDATION_FILE)


def reconcile_recommendations(
    recommendations: pd.DataFrame,
    candidates: pd.DataFrame,
) -> pd.DataFrame:
    if recommendations.empty:
        return recommendations
    candidate_by_id = candidates.set_index(CANDIDATE_ID_COLUMN)
    updated = recommendations.copy()
    if "recommendation_status" not in updated:
        updated["recommendation_status"] = "RECOMMENDED"

    for index, recommendation in updated.iterrows():
        candidate_id = str(recommendation[CANDIDATE_ID_COLUMN])
        if candidate_id not in candidate_by_id.index:
            continue
        candidate_position = int(candidate_by_id.index.get_loc(candidate_id))
        state = candidate_state(candidates.loc[[candidate_position]]).iloc[0]
        if state in COMPLETE_STATES:
            updated.at[index, "recommendation_status"] = "COMPLETED"
        elif state in RUNNING_STATES:
            updated.at[index, "recommendation_status"] = "RUNNING"
        elif state in FAILED_STATES:
            updated.at[index, "recommendation_status"] = "FAILED"
        elif state in SKIPPED_STATES:
            updated.at[index, "recommendation_status"] = "SKIPPED"
    return updated


def metric_training_frame(
    candidates: pd.DataFrame,
    metric: str,
) -> pd.DataFrame:
    states = candidate_state(candidates)
    completed = states.isin(COMPLETE_STATES)
    # A metric can be learned from its own non-missing results. When an explicit
    # experiment_status column exists, only completed experiments are eligible.
    mask = candidates[metric].notna()
    if EXPERIMENT_STATUS_COLUMN in candidates.columns:
        mask &= completed
    return candidates.loc[mask].copy()


def create_ax_ledger(candidates: pd.DataFrame) -> Client:
    """Rebuild the Ax trial ledger from the CSV; the CSV remains the source of truth."""
    active_names = active_parameter_columns(candidates)
    bounds = {
        name: (
            float(candidates[name].min()),
            float(candidates[name].max()),
        )
        for name in active_names
    }

    client = Client(random_seed=SEED)
    client.configure_experiment(
        name="AUTOMATE_SDL_Active_Learning",
        parameters=[
            RangeParameterConfig(
                name=name,
                parameter_type="float",
                bounds=bounds[name],
            )
            for name in active_names
        ],
        description=(
            "File-driven active-learning campaign. Ax records completed trials; "
            "BoTorch selects candidates by global uncertainty reduction."
        ),
        owner="AUTOMATE-SDL",
    )
    client.configure_tracking_metrics(OUTCOME_NAMES)

    states = candidate_state(candidates)
    # Ax's ledger records fully measured trials. Outcome-specific GP models below
    # can still use partial measurements from a completed experiment.
    fully_measured = candidates[OUTCOME_NAMES].notna().all(axis=1)
    completed_rows = candidates.loc[states.isin(COMPLETE_STATES) & fully_measured]
    for _, row in completed_rows.iterrows():
        parameters = {name: float(row[name]) for name in active_names}
        raw_data = {
            metric: float(row[metric])
            for metric in OUTCOME_NAMES
            if pd.notna(row[metric])
        }
        if not raw_data:
            continue
        trial_index = client.attach_trial(
            parameters=parameters,
            arm_name=f"candidate_{str(row[CANDIDATE_ID_COLUMN])}",
        )
        client.complete_trial(trial_index=trial_index, raw_data=raw_data)
    return client


def fit_outcome_models(
    candidates: pd.DataFrame,
    minimum_observations: int,
) -> tuple[dict[str, dict[str, Any]], torch.Tensor, list[str]]:
    active_names = active_parameter_columns(candidates)
    x_values = torch.tensor(
        candidates[active_names].to_numpy(dtype=float),
        dtype=torch.double,
    )
    lower = x_values.min(dim=0).values
    upper = x_values.max(dim=0).values
    x_unit = (x_values - lower) / (upper - lower)

    fitted: dict[str, dict[str, Any]] = {}
    missing_counts = {}
    for metric in OUTCOME_NAMES:
        observed = metric_training_frame(candidates, metric)
        count = len(observed)
        missing_counts[metric] = count
        if count < minimum_observations:
            continue

        row_indices = observed.index.to_list()
        train_x = x_unit[row_indices]
        y = torch.tensor(
            observed[metric].to_numpy(dtype=float),
            dtype=torch.double,
        ).reshape(-1, 1)
        y_mean = y.mean(dim=0)
        y_scale = y.std(dim=0, unbiased=False).clamp_min(1e-8)
        train_y = (y - y_mean) / y_scale

        model = SingleTaskGP(train_X=train_x, train_Y=train_y)
        marginal_likelihood = ExactMarginalLogLikelihood(
            model.likelihood,
            model,
        )
        fit_gpytorch_mll(
            marginal_likelihood,
            optimizer_kwargs={"options": {"maxiter": 100}},
        )
        model.eval()
        model.likelihood.eval()

        with torch.no_grad():
            posterior = model.posterior(x_unit)
            mean_domain_std = float(
                posterior.variance.clamp_min(1e-12).sqrt().mean().item()
            )

        fitted[metric] = {
            "model": model,
            "observations": count,
            "outcome_mean": float(y_mean.item()),
            "outcome_scale": float(y_scale.item()),
            "mean_domain_std": mean_domain_std,
        }

    if len(fitted) != len(OUTCOME_NAMES):
        unavailable = {
            metric: missing_counts.get(metric, 0)
            for metric in OUTCOME_NAMES
            if metric not in fitted
        }
        raise InsufficientDataError(unavailable)

    return fitted, x_unit, active_names


class InsufficientDataError(Exception):
    def __init__(self, counts: dict[str, int]):
        self.counts = counts
        super().__init__("Not enough completed observations for every outcome.")


def score_candidates(
    fitted: dict[str, dict[str, Any]],
    all_x: torch.Tensor,
    candidate_positions: list[int],
    batch_size: int,
) -> pd.DataFrame:
    """Greedily select a diverse batch using equal-weighted qNIPV scores.

    After each selection, the point is passed as X_pending to every acquisition
    function. The next selection is therefore scored conditionally on the
    already-selected batch rather than re-ranking against the original model.
    """
    if not candidate_positions:
        return pd.DataFrame()

    integration_points = all_x.unsqueeze(0)
    acquisitions = {
        metric: qNegIntegratedPosteriorVariance(
            model=fitted[metric]["model"],
            mc_points=integration_points,
        )
        for metric in OUTCOME_NAMES
    }
    remaining = list(candidate_positions)
    rows: list[dict[str, float | int]] = []
    pending: torch.Tensor | None = None

    for batch_order in range(min(batch_size, len(remaining))):
        candidate_x = all_x[remaining]
        metric_scores: dict[str, list[float]] = {}

        for metric, acquisition in acquisitions.items():
            acquisition.set_X_pending(pending)
            values: list[float] = []
            with torch.no_grad():
                for start in range(0, len(candidate_x), SCORE_CHUNK_SIZE):
                    batch = candidate_x[start : start + SCORE_CHUNK_SIZE].unsqueeze(1)
                    scores = acquisition(batch).reshape(-1)
                    values.extend(float(value) for value in scores.cpu())
            metric_scores[metric] = values

        combined = np.mean(
            np.asarray(
                [metric_scores[metric] for metric in OUTCOME_NAMES],
                dtype=float,
            ),
            axis=0,
        )
        best_local_index = int(np.argmax(combined))
        candidate_position = remaining.pop(best_local_index)

        record: dict[str, float | int] = {
            "candidate_position": candidate_position,
            "batch_order": batch_order + 1,
            "combined_acquisition_score": float(combined[best_local_index]),
        }
        for metric in OUTCOME_NAMES:
            record[f"qNIPV_{metric}"] = float(
                metric_scores[metric][best_local_index]
            )
        rows.append(record)

        selected_point = all_x[candidate_position].unsqueeze(0)
        pending = (
            selected_point
            if pending is None
            else torch.cat([pending, selected_point], dim=0)
        )

    return pd.DataFrame(rows)


def build_model_status(
    fitted: dict[str, dict[str, Any]],
    previous: dict[str, Any],
    completed_count: int,
) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]]]:
    old_model = previous.get("model") or {}
    old_baseline = old_model.get("baseline_relative_uncertainty") or {}
    current_relative = {
        metric: float(fitted[metric]["mean_domain_std"])
        for metric in OUTCOME_NAMES
    }
    baseline = {
        metric: float(old_baseline.get(metric, current_relative[metric]))
        for metric in OUTCOME_NAMES
    }
    metric_status = {}
    reductions = []
    for metric in OUTCOME_NAMES:
        value = current_relative[metric]
        base = max(baseline[metric], 1e-12)
        reduction = 1.0 - value / base
        reductions.append(reduction)
        metric_status[metric] = {
            "observations": int(fitted[metric]["observations"]),
            "mean_posterior_sd_standardized": value,
            "baseline_posterior_sd_standardized": base,
            "uncertainty_reduction_fraction": float(reduction),
        }

    global_relative = float(np.mean(list(current_relative.values())))
    global_reduction = float(np.mean(reductions))
    history = list(previous.get("history") or [])
    record = {
        "iteration": int(previous.get("iteration", 0)) + 1,
        "completed_experiments": int(completed_count),
        "global_mean_posterior_sd_standardized": global_relative,
        "global_uncertainty_reduction_fraction": global_reduction,
        "outcomes": {
            metric: metric_status[metric]["mean_posterior_sd_standardized"]
            for metric in OUTCOME_NAMES
        },
    }
    if not history or (
        history[-1].get("completed_experiments") != completed_count
        or history[-1].get("iteration") != record["iteration"]
    ):
        history.append(record)
    history = history[-200:]

    plateau = False
    if len(history) >= 4:
        recent = [
            float(item["global_mean_posterior_sd_standardized"])
            for item in history[-4:]
        ]
        changes = [
            (recent[index - 1] - recent[index]) / max(recent[index - 1], 1e-12)
            for index in range(1, len(recent))
        ]
        plateau = all(0.0 <= change < PLATEAU_RELATIVE_CHANGE for change in changes)

    convergence = {
        "status": "PLATEAU_CANDIDATE" if plateau else "EXPLORING",
        "plateau_candidate": bool(plateau),
        "global_uncertainty_reduction_fraction": global_reduction,
        "interpretation": (
            "Recent uncertainty reductions are small. Review validation quality and "
            "scientific coverage before deciding whether to stop."
            if plateau
            else "The model remains in exploration. This is not an optimization target."
        ),
    }
    model_status = {
        "type": "Independent exact Gaussian Processes",
        "acquisition_function": "qNegIntegratedPosteriorVariance",
        "outcomes": metric_status,
        "baseline_relative_uncertainty": baseline,
    }
    return model_status, convergence, history


def save_ax_ledger_summary(client: Client, previous: dict[str, Any]) -> dict[str, Any]:
    try:
        summary = client.summarize(trial_statuses=["completed"])
        ax_trials = int(len(summary))
    except Exception:
        ax_trials = int(previous.get("ax_completed_trials", 0))
    return {"ax_completed_trials": ax_trials}


def run_cycle(previous_status: dict[str, Any]) -> dict[str, Any]:
    candidates = read_candidate_pool()
    counts = summarize_candidates(candidates)
    recommendations = read_recommendations()
    reconciled = reconcile_recommendations(recommendations, candidates)
    if not reconciled.equals(recommendations):
        write_recommendations(reconciled)
    recommendations = reconciled

    pending = (
        recommendations[
            recommendations["recommendation_status"].astype(str).str.upper().isin(
                {"RECOMMENDED", "RUNNING"}
            )
        ]
        if not recommendations.empty and "recommendation_status" in recommendations
        else pd.DataFrame()
    )

    status_payload = dict(previous_status)
    status_payload.update({
        "state": "RUNNING",
        "mode": "ACTIVE_LEARNING",
        "phase": "CHECKING_DATA",
        "counts": {
            **counts,
            "recommended_total": int(
                recommendations[CANDIDATE_ID_COLUMN].nunique()
            ) if not recommendations.empty and CANDIDATE_ID_COLUMN in recommendations else 0,
            "awaiting_results": int(len(pending)),
            "remaining": max(
                0,
                counts["remaining"] - int(
                    pending.loc[
                        pending["recommendation_status"].astype(str).str.upper()
                        == "RECOMMENDED",
                        CANDIDATE_ID_COLUMN,
                    ].nunique()
                ),
            ) if not pending.empty and CANDIDATE_ID_COLUMN in pending else counts["remaining"],
        },
        "files": {
            "candidate_pool": str(CANDIDATE_FILE),
            "recommendations": str(RECOMMENDATION_FILE),
            "status": str(STATUS_FILE),
            "control": str(CONTROL_FILE),
        },
        "last_error": None,
    })

    if len(pending):
        status_payload["phase"] = "WAITING_FOR_RESULTS"
        status_payload["message"] = (
            "Waiting for the currently recommended batch to be measured and recorded "
            "in candidate_pool.csv."
        )
        return write_status(previous_status, **status_payload)

    states = candidate_state(candidates)
    completed_rows = candidates.loc[states.isin(COMPLETE_STATES)]
    metric_counts = {
        metric: int(len(metric_training_frame(candidates, metric)))
        for metric in OUTCOME_NAMES
    }
    if any(count < MIN_OBSERVATIONS for count in metric_counts.values()):
        status_payload["phase"] = "WAITING_FOR_DATA"
        status_payload["model"] = {
            **(previous_status.get("model") or {}),
            "type": "Independent exact Gaussian Processes",
            "acquisition_function": "qNegIntegratedPosteriorVariance",
            "observations": metric_counts,
            "minimum_observations_per_metric": MIN_OBSERVATIONS,
        }
        status_payload["message"] = (
            "Waiting until every outcome has at least "
            f"{MIN_OBSERVATIONS} usable observations."
        )
        return write_status(previous_status, **status_payload)

    selected_ids = (
        set(recommendations[CANDIDATE_ID_COLUMN].astype(str).tolist())
        if not recommendations.empty and CANDIDATE_ID_COLUMN in recommendations
        else set()
    )
    excluded_states = states.isin(COMPLETE_STATES | RUNNING_STATES | FAILED_STATES | SKIPPED_STATES)
    available_mask = ~excluded_states & ~candidates[CANDIDATE_ID_COLUMN].isin(selected_ids)
    candidate_positions = candidates.index[available_mask].tolist()
    if not candidate_positions:
        status_payload["state"] = "COMPLETED"
        status_payload["phase"] = "POOL_EXHAUSTED"
        status_payload["message"] = "No unmeasured candidates remain in candidate_pool.csv."
        return write_status(previous_status, **status_payload)

    ledger = create_ax_ledger(candidates)
    fitted, all_x, active_names = fit_outcome_models(candidates, MIN_OBSERVATIONS)
    model_status, convergence, history = build_model_status(
        fitted,
        previous_status,
        completed_count=len(completed_rows),
    )
    model_status["active_parameters"] = active_names
    model_status["fixed_parameters"] = [
        name for name in PARAMETER_NAMES if name not in active_names
    ]
    batch = score_candidates(
        fitted,
        all_x,
        candidate_positions,
        batch_size=BATCH_SIZE,
    )

    iteration = int(previous_status.get("iteration", 0)) + 1
    now = utc_now()
    new_rows = []
    for _, score_row in batch.iterrows():
        position = int(score_row["candidate_position"])
        candidate = candidates.iloc[position]
        new_row: dict[str, Any] = {
            CANDIDATE_ID_COLUMN: str(candidate[CANDIDATE_ID_COLUMN]),
            "iteration": iteration,
            "batch_order": int(score_row["batch_order"]),
            "recommendation_status": "RECOMMENDED",
            "combined_acquisition_score": float(score_row["combined_acquisition_score"]),
            "recommended_at": now,
        }
        for metric in OUTCOME_NAMES:
            new_row[f"qNIPV_{metric}"] = float(score_row[f"qNIPV_{metric}"])
        for parameter in PARAMETER_NAMES:
            new_row[parameter] = float(candidate[parameter])
        new_rows.append(new_row)

    added = pd.DataFrame(new_rows)
    updated_recommendations = (
        pd.concat([recommendations, added], ignore_index=True)
        if not recommendations.empty
        else added
    )
    write_recommendations(updated_recommendations)

    ledger_counts = save_ax_ledger_summary(ledger, previous_status)
    status_payload.update({
        "state": "RUNNING",
        "phase": "WAITING_FOR_RESULTS",
        "iteration": iteration,
        "model": model_status,
        "convergence": convergence,
        "history": history,
        "counts": {
            **counts,
            "recommended_total": int(
                updated_recommendations[CANDIDATE_ID_COLUMN].nunique()
            ),
            "awaiting_results": int(len(new_rows)),
            "remaining": max(0, counts["remaining"] - len(new_rows)),
        },
        "last_recommendations": new_rows,
        **ledger_counts,
        "message": (
            f"Recommended {len(new_rows)} candidate(s). Waiting for their results "
            "before selecting another batch."
        ),
    })
    return write_status(previous_status, **status_payload)


def main() -> None:
    ACTIVE_LEARNING_DIR.mkdir(parents=True, exist_ok=True)
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        filename=LOG_FILE,
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
    )
    logging.info("Active-learning worker started (PID %s).", os.getpid())
    PID_FILE.write_text(str(os.getpid()), encoding="ascii")

    status = read_yaml(STATUS_FILE)
    status.setdefault("state", "STARTING")
    status.setdefault("mode", "ACTIVE_LEARNING")
    status.setdefault("iteration", 0)
    status.setdefault("history", [])
    atomic_write_yaml(STATUS_FILE, status)

    try:
        while True:
            command = read_control()
            if command == "STOP":
                write_status(status, state="STOPPED", phase="STOPPED", message="Stopped by operator.")
                logging.info("Active-learning worker stopped by operator.")
                return
            if command == "PAUSE":
                status = write_status(
                    status,
                    state="PAUSED",
                    phase="PAUSED",
                    message="Paused by operator. No new candidates will be recommended.",
                )
                time.sleep(POLL_SECONDS)
                continue

            try:
                status = run_cycle(status)
                logging.info(
                    "Cycle finished: state=%s phase=%s iteration=%s",
                    status.get("state"),
                    status.get("phase"),
                    status.get("iteration", 0),
                )
            except InsufficientDataError as error:
                status = write_status(
                    status,
                    state="RUNNING",
                    phase="WAITING_FOR_DATA",
                    model={
                        **(status.get("model") or {}),
                        "observations": error.counts,
                        "minimum_observations_per_metric": MIN_OBSERVATIONS,
                    },
                    last_error=None,
                    message="Waiting for sufficient measurements for each outcome.",
                )
            except Exception as error:
                logging.exception("Active-learning cycle failed.")
                status = write_status(
                    status,
                    state="ERROR",
                    phase="ERROR",
                    last_error=f"{type(error).__name__}: {error}",
                    message="The active-learning worker encountered an error. Check the log file.",
                )
            time.sleep(POLL_SECONDS)
    finally:
        try:
            PID_FILE.unlink(missing_ok=True)
        except OSError:
            logging.exception("Could not remove active-learning PID file.")


if __name__ == "__main__":
    main()
