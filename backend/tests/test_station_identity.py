from pathlib import Path
from types import SimpleNamespace

from app import services_orchestration as orchestration


def test_two_stations_on_one_machine_resolve_to_distinct_station_ids(monkeypatch):
    config = {
        "routes": {
            "sulfurization": "SULFURIZATION",
            "thorcam": "THORCAM",
        },
        "operations": {
            "sulfurization": "sulfurization",
            "thorcam": "camera.capture",
        },
        "stations": {
            "SULFURIZATION": {
                "machine_id": "SULFURIZATION-PC",
                "instruments": ["SULFURIZATION"],
            },
            "THORCAM": {
                "machine_id": "SULFURIZATION-PC",
                "instruments": ["THORCAM"],
            },
        },
        "technique_instruments": {
            "sulfurization": "SULFURIZATION",
            "thorcam": "THORCAM",
        },
        "settings": {"demo_mode_enabled": False},
    }
    monkeypatch.setattr(orchestration, "load_config", lambda: config)

    document = {
        "experiment_id": "EXP_STATION_ID_TEST",
        "materials": {},
        "synthesis": {
            "deposition": {"enabled": False},
            "post_processing": {
                "enabled": True,
                "method": "sulfurization",
            },
        },
        "characterization": [
            {"technique": "thorcam", "enabled": True},
        ],
    }

    steps = orchestration.build_steps(document)

    assert [step["station_id"] for step in steps] == [
        "SULFURIZATION",
        "THORCAM",
    ]
    assert [step["machine_id"] for step in steps] == [
        "SULFURIZATION-PC",
        "SULFURIZATION-PC",
    ]
    assert [orchestration._resolve_step_instrument(step) for step in steps] == [
        "SULFURIZATION",
        "THORCAM",
    ]


def test_instruction_and_status_paths_are_station_scoped(monkeypatch, tmp_path):
    monkeypatch.setattr(orchestration, "SHARED_ROOT", tmp_path)
    monkeypatch.setattr(orchestration, "INSTRUCTION_DIRECTORY", "instructions")
    monkeypatch.setattr(orchestration, "STATUS_DIRECTORY", "status")

    task = SimpleNamespace(
        station_id="THORCAM",
        task_id="task-station-scope",
        machine=None,
    )

    assert orchestration._instruction_file(task) == (
        tmp_path / "instructions" / "THORCAM" / "task-station-scope.json"
    )
    assert orchestration._status_file(task) == (
        tmp_path / "status" / "THORCAM" / "task-station-scope.json"
    )
