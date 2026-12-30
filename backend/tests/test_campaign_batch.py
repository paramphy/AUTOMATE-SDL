from __future__ import annotations

import csv
import json
from pathlib import Path

import yaml
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database.session import Base
from app.models import Campaign, Experiment


def _session():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    db = sessionmaker(
        bind=engine,
        autoflush=False,
        expire_on_commit=False,
    )()
    return engine, db


def _setup_document(campaign_id: str, experiment_id: str, experiment_name: str) -> dict:
    return {
        "schema_version": "2.0",
        "campaign_id": campaign_id,
        "experiment_id": experiment_id,
        "experiment_name": experiment_name,
        "materials": {
            "elements": ["Cu", "Zn", "S"],
            "stoichiometry": {"Cu": 0.3, "Zn": 0.2, "S": 0.5},
        },
        "synthesis": {
            "deposition": {
                "enabled": True,
                "method": "sputtering",
                "power_w": 50,
                "time_s": 300,
            },
            "post_processing": {"enabled": False},
        },
        "characterization": [],
    }


def _write_source_campaign(root: Path, candidate_count: int = 12):
    campaign_id = "CMP_BATCH_001"
    campaign_name = "Cu_Zn_S_batch_test"
    folder = root / campaign_name
    experiments_root = folder / "experiments"
    experiments_root.mkdir(parents=True)
    (folder / "campaign_master.yaml").write_text(
        yaml.safe_dump(
            {"campaign": {"id": campaign_id, "name": campaign_name}},
            sort_keys=False,
        ),
        encoding="utf-8",
    )

    entries = []
    prepared = []
    for index in range(1, candidate_count + 1):
        source_id = f"EXP_{index:04d}"
        name = f"Cu_Zn_S_candidate_{index:04d}"
        candidate_folder = experiments_root / name
        candidate_folder.mkdir()
        source_yaml = yaml.safe_dump(
            _setup_document(campaign_id, source_id, name),
            sort_keys=False,
        )
        setup_path = candidate_folder / "experiment_setup.yaml"
        setup_path.write_text(source_yaml, encoding="utf-8")
        entries.append({
            "experiment_id": source_id,
            "experiment_name": name,
            "directory": name,
            "setup_file": "experiment_setup.yaml",
        })
        prepared.append((
            f"{source_id}__runtime",
            source_id,
            name,
            source_yaml,
            index,
            setup_path,
            root / "data" / campaign_name / name,
        ))

    (experiments_root / "generation_manifest.yaml").write_text(
        yaml.safe_dump(
            {"campaign_id": campaign_id, "experiments": entries},
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    return folder, campaign_id, campaign_name, prepared


def _station_config():
    return {
        "routes": {"sputtering": "DEPOSITION"},
        "operations": {"sputtering": "sputtering"},
        "stations": {"DEPOSITION": {"machine_id": "DEPOSITION-PC"}},
        "settings": {"demo_mode_enabled": False},
    }


def test_campaign_import_loads_only_initial_ten_candidates(tmp_path, monkeypatch):
    from app import services_orchestration as orchestration
    from app.api.v1.endpoints import campaigns as campaign_api
    from app.api.v1.endpoints.campaigns import CampaignImport
    from app.campaign_batch import DATA_FILENAME, INDEX_FILENAME

    engine, db = _session()
    folder, campaign_id, campaign_name, _ = _write_source_campaign(tmp_path, 12)
    monkeypatch.setattr(campaign_api, "_campaign_root", lambda: tmp_path)
    monkeypatch.setattr(campaign_api, "SHARED_ROOT", tmp_path)
    monkeypatch.setattr(campaign_api, "OUTPUT_DIRECTORY", "data")
    monkeypatch.setattr(orchestration, "load_config", _station_config)

    try:
        result = campaign_api.import_campaign(
            CampaignImport(campaign_folder=folder.name),
            db,
        )
        experiments = (
            db.query(Experiment)
            .filter(Experiment.campaign_id == result["id"])
            .order_by(Experiment.campaign_order)
            .all()
        )
        campaign_data_root = tmp_path / "data" / campaign_name
        index = yaml.safe_load(
            (campaign_data_root / INDEX_FILENAME).read_text(encoding="utf-8")
        )
        with (campaign_data_root / DATA_FILENAME).open(
            "r", encoding="utf-8", newline=""
        ) as handle:
            rows = list(csv.DictReader(handle))

        assert len(experiments) == 10
        assert [item.campaign_order for item in experiments] == list(range(1, 11))
        assert result["counts"]["total"] == 10
        assert result["counts"]["candidate_total"] == 12
        assert result["counts"]["loaded"] == 10
        assert index["selected_indices"] == list(range(1, 11))
        assert index["converged"] is False
        assert len(index["candidates"]) == 12
        assert len(rows) == 12
        assert rows[0]["experiment_id"] == "EXP_0001"
        assert rows[0]["synthesis.deposition.power_w"] == "50"
    finally:
        db.close()
        engine.dispose()


def test_rolling_replenishment_imports_recommended_candidate_into_one_free_slot(
    tmp_path, monkeypatch
):
    from app import services_orchestration as orchestration
    from app.campaign_batch import initialize_campaign_batch, INDEX_FILENAME

    engine, db = _session()
    source_folder, campaign_id, campaign_name, prepared = _write_source_campaign(
        tmp_path, 12
    )
    data_root = tmp_path / "data" / campaign_name
    initialize_campaign_batch(
        data_root=data_root,
        source_campaign_folder=source_folder,
        campaign_id="CMP_BATCH_001__RUN2",
        source_campaign_id=campaign_id,
        prepared=[
            (
                f"{source_id}__runtime",
                source_id,
                name,
                source_yaml,
                order,
                source_path,
                data_path,
            )
            for _runtime, source_id, name, source_yaml, order, source_path, data_path in prepared
        ],
    )
    index_path = data_root / INDEX_FILENAME
    index = yaml.safe_load(index_path.read_text(encoding="utf-8"))
    index["selected_indices"].append(11)
    index_path.write_text(yaml.safe_dump(index, sort_keys=False), encoding="utf-8")

    campaign = Campaign(
        campaign_id="CMP_BATCH_001__RUN2",
        source_campaign_id=campaign_id,
        run_number=2,
        name=campaign_name,
        yaml_path=str(source_folder / "campaign_master.yaml"),
        status="running",
        execution_order=json.dumps([item[1] for item in prepared]),
    )
    db.add(campaign)
    db.flush()

    loaded = []
    for item in prepared[:10]:
        runtime_id, source_id, name, source_yaml, order, source_path, data_path = item
        experiment = Experiment(
            experiment_id=runtime_id,
            source_experiment_id=source_id,
            name=name,
            campaign_id=campaign.id,
            campaign_order=order,
            status="completed" if order == 1 else "queued",
            source_yaml=source_yaml,
            source_path=str(source_path),
            data_path=str(data_path),
            control_command="run",
            current_step_index=0,
        )
        db.add(experiment)
        loaded.append(experiment)
    db.flush()
    monkeypatch.setattr(orchestration, "load_config", _station_config)

    try:
        updated, batch_state = orchestration._replenish_campaign_batch(
            db, campaign, list(loaded)
        )
        assert batch_state is not None
        assert len(updated) == 11
        assert {item.campaign_order for item in updated} == set(range(1, 12))
        selected = [
            item for item in updated
            if item.campaign_order is not None and item.campaign_order > 10
        ]
        assert len(selected) == 1
        assert selected[0].source_experiment_id == "EXP_0011"
        assert sum(
            item.status not in {"completed", "skipped", "stopped", "aborted"}
            for item in updated
        ) == 10
    finally:
        db.close()
        engine.dispose()


def test_rolling_replenishment_never_exceeds_ten_unfinished_experiments(
    tmp_path, monkeypatch
):
    from app import services_orchestration as orchestration
    from app.campaign_batch import initialize_campaign_batch, INDEX_FILENAME

    engine, db = _session()
    source_folder, campaign_id, campaign_name, prepared = _write_source_campaign(
        tmp_path, 12
    )
    data_root = tmp_path / "data" / campaign_name
    initialize_campaign_batch(
        data_root=data_root,
        source_campaign_folder=source_folder,
        campaign_id="CMP_BATCH_001",
        source_campaign_id=campaign_id,
        prepared=prepared,
    )
    index_path = data_root / INDEX_FILENAME
    index = yaml.safe_load(index_path.read_text(encoding="utf-8"))
    index["selected_indices"].append(11)
    index_path.write_text(yaml.safe_dump(index, sort_keys=False), encoding="utf-8")

    campaign = Campaign(
        campaign_id="CMP_BATCH_001",
        source_campaign_id=campaign_id,
        name=campaign_name,
        yaml_path=str(source_folder / "campaign_master.yaml"),
        status="running",
        execution_order=json.dumps([item[1] for item in prepared]),
    )
    db.add(campaign)
    db.flush()
    loaded = []
    for item in prepared[:10]:
        runtime_id, source_id, name, source_yaml, order, source_path, data_path = item
        experiment = Experiment(
            experiment_id=runtime_id,
            source_experiment_id=source_id,
            name=name,
            campaign_id=campaign.id,
            campaign_order=order,
            status="queued",
            source_yaml=source_yaml,
            source_path=str(source_path),
            data_path=str(data_path),
        )
        db.add(experiment)
        loaded.append(experiment)
    db.flush()
    monkeypatch.setattr(orchestration, "load_config", _station_config)

    try:
        updated, _state = orchestration._replenish_campaign_batch(
            db, campaign, list(loaded)
        )
        assert len(updated) == 10
        assert {item.campaign_order for item in updated} == set(range(1, 11))
    finally:
        db.close()
        engine.dispose()
