"""File-based campaign batching state shared with an external active-learning process.

AUTOMATE-SDL owns execution state in SQLite. The append-only experiment index
is the selection hand-off; the external selector owns its selected_indices and
converged values after campaign import.
"""
from __future__ import annotations

import csv
import json
import os
import uuid
from pathlib import Path
from typing import Any, Iterable

import yaml

BATCH_SIZE = 10
INDEX_FILENAME = "experiment_index.yaml"
DATA_FILENAME = "experimental_data.csv"
TERMINAL_EXPERIMENT_STATUSES = {"completed", "skipped", "stopped", "aborted"}


def _atomic_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f"{path.name}.{uuid.uuid4().hex}.tmp")
    temporary.write_text(text, encoding="utf-8", newline="")
    os.replace(temporary, path)


def _flatten_parameters(value: Any, prefix: str = "") -> dict[str, Any]:
    """Flatten nested experiment YAML into stable, human-readable CSV columns."""
    flattened: dict[str, Any] = {}
    if isinstance(value, dict):
        for key, child in value.items():
            key = str(key)
            if not prefix and key in {
                "experiment_id", "experiment_name", "name", "campaign_id",
                "progress", "description", "researcher", "created_at",
            }:
                continue
            child_prefix = f"{prefix}.{key}" if prefix else key
            flattened.update(_flatten_parameters(child, child_prefix))
    elif isinstance(value, list):
        if prefix:
            flattened[prefix] = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    elif prefix and value is not None:
        flattened[prefix] = value
    return flattened


def initialize_campaign_batch(
    *,
    data_root: Path,
    source_campaign_folder: Path,
    campaign_id: str,
    source_campaign_id: str,
    prepared: Iterable[tuple],
    batch_size: int = BATCH_SIZE,
) -> tuple[Path, Path]:
    """Create the candidate index and full parameter CSV for one execution run.

    prepared items are the existing import tuples:
    (runtime_id, source_id, name, yaml_text, manifest_order, source_path, data_path).
    Only the first batch is imported into SQLite by the caller. The CSV contains
    candidate inputs for the complete design space, not execution records.
    """
    prepared_items = list(prepared)
    if not prepared_items:
        raise ValueError("Cannot initialize a campaign batch without candidates.")
    if batch_size < 1:
        raise ValueError("batch_size must be positive.")

    candidates: list[dict[str, Any]] = []
    rows: list[dict[str, Any]] = []
    parameter_columns: set[str] = set()
    for _runtime_id, source_id, name, yaml_text, order, source_path, data_path in prepared_items:
        source_path = Path(source_path).resolve()
        try:
            relative_setup_path = source_path.relative_to(source_campaign_folder.resolve()).as_posix()
        except ValueError as exc:
            raise ValueError(f"Candidate setup file is outside its campaign folder: {source_path}") from exc

        document = yaml.safe_load(yaml_text) or {}
        if not isinstance(document, dict):
            raise ValueError(f"Candidate {source_id} does not contain a YAML mapping.")
        candidate_index = int(order)
        candidates.append({
            "index": candidate_index,
            "experiment_id": str(source_id),
            "experiment_name": str(name),
            "setup_path": relative_setup_path,
        })
        parameters = _flatten_parameters(document)
        parameter_columns.update(parameters)
        rows.append({
            "candidate_index": candidate_index,
            "experiment_id": str(source_id),
            "experiment_name": str(name),
            "data_path": str(data_path),
            **parameters,
        })

    selected_indices = list(range(1, min(batch_size, len(candidates)) + 1))
    index_document = {
        "schema_version": 1,
        "campaign_id": campaign_id,
        "source_campaign_id": source_campaign_id,
        "batch_size": batch_size,
        "total_candidates": len(candidates),
        # Append-only, 1-based manifest positions. The external selector appends
        # one new index after each result update; it must not reuse an index.
        "selected_indices": selected_indices,
        # Set true only when the active-learning algorithm has converged.
        "converged": False,
        "candidates": candidates,
    }
    index_path = data_root / INDEX_FILENAME
    csv_path = data_root / DATA_FILENAME
    _atomic_text(
        index_path,
        yaml.safe_dump(index_document, sort_keys=False, allow_unicode=True),
    )

    fieldnames = [
        "candidate_index", "experiment_id", "experiment_name", "data_path",
        *sorted(parameter_columns),
    ]
    from io import StringIO

    buffer = StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=fieldnames, extrasaction="ignore")
    writer.writeheader()
    for row in rows:
        writer.writerow(row)
    _atomic_text(csv_path, buffer.getvalue())
    return index_path, csv_path


def read_campaign_batch_index(data_root: Path) -> dict[str, Any] | None:
    """Read the run's selection file. A missing file means a legacy full campaign."""
    index_path = Path(data_root) / INDEX_FILENAME
    if not index_path.is_file():
        return None
    document = yaml.safe_load(index_path.read_text(encoding="utf-8")) or {}
    if not isinstance(document, dict) or document.get("schema_version") != 1:
        raise ValueError(f"Unsupported or invalid campaign index file: {index_path}")
    selected = document.get("selected_indices")
    candidates = document.get("candidates")
    if not isinstance(selected, list) or not isinstance(candidates, list):
        raise ValueError(f"Campaign index file is missing selected_indices or candidates: {index_path}")
    return document


def selected_candidate_indices(document: dict[str, Any]) -> list[int]:
    """Return unique, valid, 1-based candidate indices in selector order."""
    result: list[int] = []
    seen: set[int] = set()
    for value in document.get("selected_indices", []):
        if isinstance(value, bool):
            raise ValueError("Candidate indices must be positive integers.")
        try:
            index = int(value)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Invalid candidate index: {value!r}") from exc
        if index < 1 or index > int(document.get("total_candidates", 0)):
            raise ValueError(f"Candidate index is outside the campaign: {index}")
        if index not in seen:
            seen.add(index)
            result.append(index)
    return result
