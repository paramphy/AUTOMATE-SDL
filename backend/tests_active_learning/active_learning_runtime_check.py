from __future__ import annotations

import numpy as np
import pandas as pd
import torch

from app.active_learning import engine


def make_candidate_frame() -> pd.DataFrame:
    rng = np.random.default_rng(42)
    count = 14
    frame = pd.DataFrame({
        "candidate_id": [f"CAND-{index:04d}" for index in range(count)],
        "cu_fraction": np.linspace(0.2, 0.8, count),
        "s_excess_ratio": np.full(count, 1.0),
        "sulfurization_temp_C": np.linspace(380.0, 520.0, count),
        "sulfurization_time_min": np.full(count, 30.0),
        "sputter_pressure_mTorr": np.full(count, 5.0),
        "substrate_temp_C": np.full(count, 100.0),
        "total_metal_power_W": np.full(count, 100.0),
        "deposition_time_min": np.full(count, 15.0),
        "ramp_rate_C_min": np.full(count, 10.0),
        "carrier_gas_flow_sccm": np.full(count, 50.0),
    })
    x = frame["cu_fraction"].to_numpy()
    temperature = frame["sulfurization_temp_C"].to_numpy()
    frame["bandgap_eV"] = 1.7 - 0.45 * x + 0.0002 * (temperature - 450) + rng.normal(0, 0.01, count)
    frame["log10_sheet_resistance"] = 4.0 - 1.1 * x + 0.001 * (temperature - 450) + rng.normal(0, 0.03, count)
    frame["optical_absorption_800nm_pct"] = 55 + 24 * x - 0.02 * (temperature - 450) + rng.normal(0, 0.4, count)
    frame["spectral_homogeneity_score"] = 0.55 + 0.2 * np.sin(np.pi * x) - 0.0002 * (temperature - 450) ** 2 + rng.normal(0, 0.01, count)
    frame["experiment_status"] = ["COMPLETED"] * 10 + ["NOT_STARTED"] * 4
    frame.loc[10:, engine.OUTCOME_NAMES] = np.nan
    return frame


def test_ax_can_record_completed_trials_with_tracking_metrics():
    frame = make_candidate_frame()
    client = engine.create_ax_ledger(frame)
    assert client is not None
    assert len(engine.active_parameter_columns(frame)) == 2


def test_four_gp_models_score_a_greedy_qnipv_batch():
    frame = make_candidate_frame()

    models, normalized_candidates, active_names = engine.fit_outcome_models(
        frame,
        minimum_observations=8,
    )

    assert set(models) == set(engine.OUTCOME_NAMES)
    assert active_names == ["cu_fraction", "sulfurization_temp_C"]

    recommendations = engine.score_candidates(
        fitted=models,
        all_x=normalized_candidates,
        candidate_positions=[10, 11, 12, 13],
        batch_size=2,
    )

    assert len(recommendations) == 2
    assert recommendations["candidate_position"].nunique() == 2
    assert recommendations["batch_order"].tolist() == [1, 2]
    assert np.isfinite(
        recommendations["combined_acquisition_score"].to_numpy()
    ).all()
