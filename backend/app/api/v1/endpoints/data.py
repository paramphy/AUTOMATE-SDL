"""Read-only data catalogue and NOMAD API connectivity checks."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from time import perf_counter
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

import yaml
from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.core.config import APP_CONFIG
from app.database.session import get_db
from app.models import Campaign, Experiment

router = APIRouter()


def _experiment_metadata(experiment: Experiment) -> dict[str, Any]:
    """Extract a small display-safe metadata subset from the stored source YAML."""
    try:
        document = yaml.safe_load(experiment.source_yaml or "") or {}
    except yaml.YAMLError:
        document = {}
    if not isinstance(document, dict):
        document = {}

    materials = document.get("materials") or {}
    if not isinstance(materials, dict):
        materials = {}
    sample_metadata = document.get("sample_metadata") or {}
    if not isinstance(sample_metadata, dict):
        sample_metadata = {}

    elements = materials.get("elements") or []
    if isinstance(elements, str):
        elements = [elements]
    if not isinstance(elements, list):
        elements = []

    stoichiometry = materials.get("stoichiometry") or {}
    if not isinstance(stoichiometry, dict):
        stoichiometry = {}

    return {
        "sample_id": document.get("sample_id") or sample_metadata.get("sample_id"),
        "sample_name": (
            sample_metadata.get("sample_name")
            or sample_metadata.get("name")
            or document.get("sample_name")
        ),
        "elements": [str(element) for element in elements],
        "stoichiometry": stoichiometry,
    }


@router.get("/overview")
def read_only_data_overview(
    offset: int = Query(0, ge=0),
    limit: int = Query(25, ge=1, le=100),
    q: str = Query("", max_length=160),
    db: Session = Depends(get_db),
):
    """Return read-only campaign and experiment records for the Data page."""
    campaign_total = db.query(func.count(Campaign.id)).scalar() or 0
    experiment_total = db.query(func.count(Experiment.id)).scalar() or 0

    status_counts = dict(
        db.query(Experiment.status, func.count(Experiment.id))
        .group_by(Experiment.status)
        .all()
    )

    campaigns = db.query(Campaign).order_by(Campaign.created_at.desc(), Campaign.id.desc()).all()
    campaign_rows = []
    for campaign in campaigns:
        counts = dict(
            db.query(Experiment.status, func.count(Experiment.id))
            .filter(Experiment.campaign_id == campaign.id)
            .group_by(Experiment.status)
            .all()
        )
        campaign_rows.append({
            "id": campaign.id,
            "campaign_id": campaign.campaign_id,
            "source_campaign_id": campaign.source_campaign_id or campaign.campaign_id,
            "run_number": campaign.run_number or 1,
            "name": campaign.name,
            "status": campaign.status,
            "created_at": campaign.created_at.isoformat() if campaign.created_at else None,
            "experiment_count": sum(counts.values()),
            "completed_count": counts.get("completed", 0),
        })

    query = db.query(Experiment).outerjoin(Campaign)
    search = q.strip()
    if search:
        pattern = f"%{search}%"
        query = query.filter(or_(
            Experiment.experiment_id.ilike(pattern),
            Experiment.source_experiment_id.ilike(pattern),
            Experiment.name.ilike(pattern),
            Experiment.source_yaml.ilike(pattern),
            Campaign.campaign_id.ilike(pattern),
            Campaign.source_campaign_id.ilike(pattern),
            Campaign.name.ilike(pattern),
        ))

    total = query.count()
    experiments = (
        query.order_by(Experiment.created_at.desc(), Experiment.id.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )

    experiment_rows = []
    for experiment in experiments:
        metadata = _experiment_metadata(experiment)
        campaign = experiment.campaign
        experiment_rows.append({
            "id": experiment.id,
            "experiment_id": experiment.experiment_id,
            "source_experiment_id": experiment.source_experiment_id,
            "name": experiment.name,
            "status": experiment.status,
            "created_at": experiment.created_at.isoformat() if experiment.created_at else None,
            "data_path": experiment.data_path,
            "sample_id": metadata["sample_id"],
            "sample_name": metadata["sample_name"],
            "elements": metadata["elements"],
            "stoichiometry": metadata["stoichiometry"],
            "campaign_id": campaign.campaign_id if campaign else None,
            "source_campaign_id": (
                (campaign.source_campaign_id or campaign.campaign_id)
                if campaign else None
            ),
            "campaign_name": campaign.name if campaign else None,
            "run_number": (campaign.run_number or 1) if campaign else None,
            "campaign_order": experiment.campaign_order,
        })

    return {
        "summary": {
            "campaigns": campaign_total,
            "experiments": experiment_total,
            "completed": status_counts.get("completed", 0),
            "running": status_counts.get("running", 0),
            "needs_attention": status_counts.get("needs_attention", 0),
        },
        "campaigns": campaign_rows,
        "experiments": {
            "total": total,
            "offset": offset,
            "limit": limit,
            "items": experiment_rows,
        },
    }


@router.get("/nomad-health")
def nomad_health_check():
    """Perform a lightweight, non-destructive read request against the configured NOMAD API."""
    nomad_config = APP_CONFIG.get("nomad") or {}
    api_url = str(nomad_config.get("api_url") or "").strip().rstrip("/")
    timeout = max(1.0, min(float(nomad_config.get("timeout_seconds", 5)), 15.0))
    checked_at = datetime.now(timezone.utc).isoformat()

    if not api_url:
        return {
            "status": "not_configured",
            "configured": False,
            "api_url": None,
            "check_url": None,
            "message": "NOMAD API URL is not configured in orchestration_config.yaml.",
            "http_status": None,
            "latency_ms": None,
            "checked_at": checked_at,
        }

    parsed = urlparse(api_url)
    api_path_is_valid = parsed.path.rstrip("/").endswith("/api/v1")
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.netloc
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
        or not api_path_is_valid
    ):
        return {
            "status": "invalid_configuration",
            "configured": True,
            "api_url": api_url,
            "check_url": None,
            "message": "Configure nomad.api_url as a valid HTTP(S) NOMAD API base URL ending in /api/v1.",
            "http_status": None,
            "latency_ms": None,
            "checked_at": checked_at,
        }

    # NOMAD documents POST /entries/query for read-only Entry searches.
    # Request only one public Entry ID; this never uploads or modifies data.
    # No token is sent or stored by this connectivity check.
    check_url = f"{api_url}/entries/query"
    request_body = {
        "owner": "public",
        "query": {},
        "pagination": {"page_size": 1},
        "required": {"include": ["entry_id"]},
    }
    request = Request(
        check_url,
        data=json.dumps(request_body).encode("utf-8"),
        headers={"Accept": "application/json", "Content-Type": "application/json"},
        method="POST",
    )
    started = perf_counter()

    try:
        with urlopen(request, timeout=timeout) as response:
            http_status = int(response.status)
            latency_ms = round((perf_counter() - started) * 1000, 1)
            if 200 <= http_status < 300:
                status = "online"
                message = "NOMAD API responded successfully to a read-only entries request."
            else:
                status = "unhealthy"
                message = f"NOMAD API returned HTTP {http_status}."
    except HTTPError as error:
        http_status = int(error.code)
        latency_ms = round((perf_counter() - started) * 1000, 1)
        if http_status in {401, 403}:
            status = "authentication_required"
            message = "NOMAD is reachable, but anonymous read access is not permitted."
        elif http_status == 429:
            status = "rate_limited"
            message = "NOMAD is reachable but rate-limited this health check."
        else:
            status = "unhealthy"
            message = f"NOMAD API returned HTTP {http_status}."
    except (URLError, TimeoutError, OSError) as error:
        http_status = None
        latency_ms = round((perf_counter() - started) * 1000, 1)
        reason = getattr(error, "reason", None)
        detail = str(reason or error).strip()
        status = "unavailable"
        message = f"Could not reach NOMAD API: {detail[:240]}"

    return {
        "status": status,
        "configured": True,
        "api_url": api_url,
        "check_url": check_url,
        "message": message,
        "http_status": http_status,
        "latency_ms": latency_ms,
        "checked_at": checked_at,
    }
