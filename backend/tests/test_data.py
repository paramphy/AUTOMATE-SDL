import json
from urllib.error import HTTPError

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database.session import Base
from app.models import Campaign, Experiment
from app.api.v1.endpoints import data as data_api


def _session():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine, expire_on_commit=False)()
    return engine, db


def _experiment_yaml(experiment_id: str, elements: list[str], sample_id: str):
    stoichiometry = ", ".join(
        f"{element}: {1 / len(elements):.3f}" for element in elements
    )
    element_list = ", ".join(elements)
    return f"""schema_version: '2.0'
experiment_id: {experiment_id}
experiment_name: {experiment_id}_sample
sample_id: {sample_id}
sample_metadata:
  sample_name: Sample {sample_id}
materials:
  elements: [{element_list}]
  stoichiometry: {{{stoichiometry}}}
synthesis:
  deposition:
    enabled: false
  post_processing:
    enabled: false
characterization:
  - technique: hyperspectral
    enabled: true
"""


def test_data_overview_reads_campaigns_and_experiment_metadata():
    engine, db = _session()
    try:
        campaign = Campaign(
            campaign_id="CMP_DATA_RUN1",
            source_campaign_id="CMP_DATA",
            run_number=1,
            name="Cu-Zn-S campaign",
            status="completed",
        )
        db.add(campaign)
        db.flush()

        campaign_experiment = Experiment(
            experiment_id="CMP_DATA_RUN1_EXP_001",
            source_experiment_id="EXP_001",
            name="Cu-Zn-S sample 001",
            campaign_id=campaign.id,
            campaign_order=1,
            status="completed",
            data_path="data/CMP_DATA_RUN1_EXP_001",
            source_yaml=_experiment_yaml(
                "EXP_001", ["Cu", "Zn", "S"], "SAMPLE_001"
            ),
        )
        standalone_experiment = Experiment(
            experiment_id="STANDALONE_002",
            name="Standalone sample 002",
            status="running",
            data_path="data/STANDALONE_002",
            source_yaml=_experiment_yaml("STANDALONE_002", ["Cu", "S"], "SAMPLE_002"),
        )
        db.add_all([campaign_experiment, standalone_experiment])
        db.commit()

        result = data_api.read_only_data_overview(offset=0, limit=25, q="", db=db)

        assert result["summary"] == {
            "campaigns": 1,
            "experiments": 2,
            "completed": 1,
            "running": 1,
            "needs_attention": 0,
        }
        assert result["campaigns"][0]["campaign_id"] == "CMP_DATA_RUN1"
        assert result["campaigns"][0]["source_campaign_id"] == "CMP_DATA"
        assert result["campaigns"][0]["experiment_count"] == 1
        assert result["campaigns"][0]["completed_count"] == 1

        rows = {row["experiment_id"]: row for row in result["experiments"]["items"]}
        campaign_row = rows["CMP_DATA_RUN1_EXP_001"]
        assert campaign_row["campaign_name"] == "Cu-Zn-S campaign"
        assert campaign_row["run_number"] == 1
        assert campaign_row["sample_id"] == "SAMPLE_001"
        assert campaign_row["elements"] == ["Cu", "Zn", "S"]
        assert set(campaign_row["stoichiometry"]) == {"Cu", "Zn", "S"}
        assert campaign_row["data_path"] == "data/CMP_DATA_RUN1_EXP_001"

        standalone_row = rows["STANDALONE_002"]
        assert standalone_row["campaign_id"] is None
        assert standalone_row["elements"] == ["Cu", "S"]

        # This endpoint is a database reader: it does not change workflow state.
        db.refresh(campaign_experiment)
        assert campaign_experiment.status == "completed"
    finally:
        db.close()
        engine.dispose()


def test_data_overview_searches_experiment_yaml_metadata():
    engine, db = _session()
    try:
        db.add(Experiment(
            experiment_id="SEARCH_ZN_001",
            name="Binary film",
            status="ready",
            data_path="data/SEARCH_ZN_001",
            source_yaml=_experiment_yaml("SEARCH_ZN_001", ["Cu", "Zn"], "SAMPLE_ZN"),
        ))
        db.add(Experiment(
            experiment_id="SEARCH_CUS_002",
            name="Copper sulfide",
            status="ready",
            data_path="data/SEARCH_CUS_002",
            source_yaml=_experiment_yaml("SEARCH_CUS_002", ["Cu", "S"], "SAMPLE_CUS"),
        ))
        db.commit()

        result = data_api.read_only_data_overview(offset=0, limit=25, q="SAMPLE_ZN", db=db)

        assert result["experiments"]["total"] == 1
        assert result["experiments"]["items"][0]["experiment_id"] == "SEARCH_ZN_001"
    finally:
        db.close()
        engine.dispose()


def test_nomad_health_reports_not_configured(monkeypatch):
    monkeypatch.setattr(data_api, "APP_CONFIG", {"nomad": {"api_url": ""}})

    result = data_api.nomad_health_check()

    assert result["status"] == "not_configured"
    assert result["configured"] is False
    assert result["http_status"] is None


def test_nomad_health_uses_read_only_entries_query(monkeypatch):
    calls = []

    class FakeResponse:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, traceback):
            return False

    def fake_urlopen(request, timeout):
        calls.append((request.full_url, request.get_method(), timeout, json.loads(request.data.decode('utf-8'))))
        return FakeResponse()

    monkeypatch.setattr(data_api, "APP_CONFIG", {
        "nomad": {
            "api_url": "https://nomad.example.org/api/v1/",
            "timeout_seconds": 3,
        }
    })
    monkeypatch.setattr(data_api, "urlopen", fake_urlopen)

    result = data_api.nomad_health_check()

    assert result["status"] == "online"
    assert result["http_status"] == 200
    assert calls == [(
        "https://nomad.example.org/api/v1/entries/query",
        "POST",
        3.0,
        {
            "owner": "public",
            "query": {},
            "pagination": {"page_size": 1},
            "required": {"include": ["entry_id"]},
        },
    )]


def test_nomad_health_distinguishes_authentication_from_unreachable(monkeypatch):
    def denied(request, timeout):
        raise HTTPError(request.full_url, 403, "Forbidden", hdrs=None, fp=None)

    monkeypatch.setattr(data_api, "APP_CONFIG", {
        "nomad": {"api_url": "https://nomad.example.org/api/v1"}
    })
    monkeypatch.setattr(data_api, "urlopen", denied)

    result = data_api.nomad_health_check()

    assert result["status"] == "authentication_required"
    assert result["http_status"] == 403
    assert "reachable" in result["message"]



def test_nomad_health_rejects_url_without_api_v1_suffix(monkeypatch):
    monkeypatch.setattr(data_api, "APP_CONFIG", {
        "nomad": {"api_url": "https://nomad.example.org"}
    })

    result = data_api.nomad_health_check()

    assert result["status"] == "invalid_configuration"
    assert result["check_url"] is None
