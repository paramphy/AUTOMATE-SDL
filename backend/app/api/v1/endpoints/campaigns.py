from __future__ import annotations
import json
import hashlib
from pathlib import Path
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session
from sqlalchemy import func
import yaml

from app.database.session import get_db
from app.models import Campaign, Experiment, Task, TaskEvent
from app.services_orchestration import SHARED_ROOT, parse_experiment_yaml
from app.core.config import APP_CONFIG

router = APIRouter()

def _campaign_root() -> Path:
    return Path(APP_CONFIG.get("paths", {}).get("campaigns_root") or SHARED_ROOT).expanduser()

def _experiment_payload(exp: Experiment, db: Session):
    tasks = db.query(Task).filter(Task.experiment_id == exp.id).order_by(Task.id).all()
    try:
        _, steps = parse_experiment_yaml(exp.source_yaml or "")
        planned = [{"step_id": s["step_id"], "name": s["name"], "operation": s["operation"], "machine_id": s["machine_id"]} for s in steps]
    except Exception:
        planned = []
    return {
        "id": exp.id, "experiment_id": exp.experiment_id, "source_experiment_id": exp.source_experiment_id,
        "name": exp.name, "status": exp.status, "campaign_id": exp.campaign.campaign_id if exp.campaign else None,
        "campaign_order": exp.campaign_order, "control_command": exp.control_command,
        "current_step_index": exp.current_step_index, "planned_steps": planned,
        "tasks": [{
            "id": t.id, "task_id": t.task_id, "experiment_id": exp.experiment_id,
            "step_id": t.step_id, "name": t.name,
            "operation": t.operation or t.task_type, "status": t.status,
            "machine_id": t.machine.machine_id if t.machine else None,
            "machine_name": t.machine.name if t.machine else None,
            "instrument_id": t.instrument_id,
            "destination": t.destination,
            "error": t.error, "output_files": t.output_files,
            "created_at": t.created_at.isoformat() if t.created_at else None,
            "started_at": t.started_at.isoformat() if t.started_at else None,
            "completed_at": t.completed_at.isoformat() if t.completed_at else None,
        } for t in tasks]
    }

def serialize_campaign(campaign: Campaign, db: Session):
    base_query = db.query(Experiment).filter(Experiment.campaign_id == campaign.id)
    status_counts = dict(
        db.query(Experiment.status, func.count(Experiment.id))
        .filter(Experiment.campaign_id == campaign.id)
        .group_by(Experiment.status)
        .all()
    )
    total = sum(status_counts.values())
    counts = {
        "total": total,
        "completed": status_counts.get("completed", 0),
        "running": status_counts.get("running", 0),
        "failed": status_counts.get("needs_attention", 0),
        "skipped": status_counts.get("skipped", 0),
        "remaining": total - status_counts.get("completed", 0) - status_counts.get("skipped", 0),
    }
    current = None
    current_failure = None
    current_detail = None
    upcoming = []
    current_exp = None
    if campaign.current_experiment_id:
        current_exp = db.query(Experiment).filter_by(experiment_id=campaign.current_experiment_id).first()
        if current_exp:
            current = {
                "experiment_id": current_exp.experiment_id,
                "source_experiment_id": current_exp.source_experiment_id,
                "name": current_exp.name,
                "status": current_exp.status,
                "campaign_order": current_exp.campaign_order,
            }
            failed_task = db.query(Task).filter(Task.experiment_id == current_exp.id).order_by(Task.id.desc()).first()
            if campaign.status == "needs_attention" and current_exp.status == "needs_attention" and failed_task and failed_task.status in ("failed", "blocked", "cancelled"):
                current_failure = {
                    "experiment_id": current_exp.experiment_id,
                    "source_experiment_id": current_exp.source_experiment_id,
                    "task_id": failed_task.task_id,
                    "step_id": failed_task.step_id,
                    "task_name": failed_task.name,
                    "error": failed_task.error,
                    "status": failed_task.status,
                }
            current_detail = _experiment_payload(current_exp, db)
    next_query = base_query.filter(Experiment.status.notin_(["completed", "skipped", "aborted"]))
    if current_exp is not None:
        next_query = next_query.filter(Experiment.campaign_order > current_exp.campaign_order)
    upcoming = [
        {"experiment_id": e.experiment_id, "source_experiment_id": e.source_experiment_id,
         "name": e.name, "status": e.status, "campaign_order": e.campaign_order}
        for e in next_query.order_by(Experiment.campaign_order).limit(3).all()
    ]
    return {
        "id": campaign.id,
        "campaign_id": campaign.campaign_id,
        "name": campaign.name,
        "description": campaign.description,
        "status": campaign.status,
        "current_experiment_id": campaign.current_experiment_id,
        "current_experiment": current,
        "current_experiment_detail": current_detail,
        "failure_policy": campaign.failure_policy,
        "stop_reason": campaign.stop_reason,
        "created_at": campaign.created_at.isoformat() if campaign.created_at else None,
        "counts": counts,
        "upcoming_experiments": upcoming,
    }

def _set_campaign_pointer(db: Session, campaign: Campaign):
    experiments = (
        db.query(Experiment)
        .filter(Experiment.campaign_id == campaign.id)
        .order_by(Experiment.campaign_order)
        .all()
    )
    current = next((exp for exp in experiments if exp.status == "needs_attention"), None)
    if current is None:
        current = next(
            (exp for exp in experiments if exp.status not in ("completed", "skipped", "aborted")),
            None,
        )
    campaign.current_experiment_id = current.experiment_id if current else None
    return current


class CampaignImport(BaseModel):
    campaign_id: str

def _safe_campaign_dir(campaign_id: str) -> Path:
    import re
    if not campaign_id or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{2,79}", campaign_id):
        raise HTTPException(422, "Campaign ID must contain 3–80 letters, numbers, underscores or hyphens.")
    root = _campaign_root().resolve()
    candidate = (root / campaign_id).resolve()
    if root not in candidate.parents or not candidate.is_dir():
        raise HTTPException(404, f"Campaign folder '{campaign_id}' was not found under configured campaigns_root.")
    return candidate

@router.get("")
def list_campaigns(db: Session = Depends(get_db)):
    return [serialize_campaign(c, db) for c in db.query(Campaign).order_by(Campaign.created_at.desc()).all()]

@router.post("/import", status_code=201)
def import_campaign(payload: CampaignImport, db: Session = Depends(get_db)):
    folder = _safe_campaign_dir(payload.campaign_id)
    master_path = folder / "campaign_master.yaml"
    if not master_path.is_file():
        master_path = folder / "experiment_setup.yaml"
    manifest_path = folder / "experiments" / "generation_manifest.yaml"
    if not master_path.is_file() or not manifest_path.is_file():
        raise HTTPException(422, "Campaign must contain campaign_master.yaml and experiments/generation_manifest.yaml.")
    try:
        master = yaml.safe_load(master_path.read_text(encoding="utf-8")) or {}
        manifest = yaml.safe_load(manifest_path.read_text(encoding="utf-8")) or {}
        meta = master.get("campaign") or {}
        campaign_id = str(meta.get("id") or manifest.get("campaign_id") or folder.name)
        experiment_ids = manifest.get("experiment_ids") or []
        if not isinstance(experiment_ids, list) or not experiment_ids:
            raise ValueError("Generation manifest contains no experiment_ids.")
        if str(manifest.get("campaign_id") or campaign_id) != campaign_id:
            raise ValueError("Campaign ID differs between master YAML and generation manifest.")
        if campaign_id != folder.name:
            raise ValueError("Campaign ID in metadata must match its shared-storage folder name.")
        import re
        if len(set(map(str, experiment_ids))) != len(experiment_ids):
            raise ValueError("Generation manifest contains duplicate experiment IDs.")
        prepared = []
        for order, source_id in enumerate(experiment_ids, 1):
            source_id = str(source_id)
            if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}", source_id):
                raise ValueError(f"Unsupported experiment ID in generation manifest: {source_id!r}")
            source_path = folder / "experiments" / source_id / "experiment_setup.yaml"
            if not source_path.is_file():
                raise ValueError(f"Missing experiment setup: experiments/{source_id}/experiment_setup.yaml")
            doc = yaml.safe_load(source_path.read_text(encoding="utf-8")) or {}
            yaml_experiment_id = str(doc.get("experiment_id") or "").strip()
            if yaml_experiment_id != source_id:
                raise ValueError(
                    f"Experiment ID mismatch in {source_path}: "
                    f"the YAML declares {yaml_experiment_id!r}, "
                    f"but generation_manifest.yaml lists {source_id!r}. "
                    "Regenerate the experiment set or correct this setup file."
                )
            if str(doc.get("campaign_id") or campaign_id) != campaign_id:
                raise ValueError(f"Experiment {source_id} references another campaign.")
            # Keep the Campaign Manager YAML byte-for-byte as the source record.
            # Experiment IDs restart for every campaign, so use a compact,
            # stable campaign fingerprint for the internal runtime identifier.
            runtime_suffix = hashlib.sha256(campaign_id.encode("utf-8")).hexdigest()[:12]
            runtime_id = f"{source_id}__{runtime_suffix}"
            source_yaml = source_path.read_text(encoding="utf-8")
            parse_experiment_yaml(source_yaml)
            prepared.append((runtime_id, source_id, source_yaml, doc, order, source_path))
    except Exception as exc:
        raise HTTPException(422, f"Campaign validation failed: {exc}")
    if db.query(Campaign).filter_by(campaign_id=campaign_id).first():
        raise HTTPException(409, f"Campaign {campaign_id} has already been imported.")
    duplicates = [runtime_id for runtime_id, *_ in prepared if db.query(Experiment).filter_by(experiment_id=runtime_id).first()]
    if duplicates:
        raise HTTPException(409, f"Some campaign experiments are already imported: {', '.join(duplicates[:5])}")
    campaign = Campaign(
        campaign_id=campaign_id, name=str(meta.get("name") or campaign_id),
        description=meta.get("objective"), yaml_path=str(master_path), status="imported",
        execution_order=json.dumps([item[1] for item in prepared]), failure_policy="pause"
    )
    db.add(campaign)
    db.flush()
    for runtime_id, source_id, source_yaml, doc, order, source_path in prepared:
        db.add(Experiment(
            experiment_id=runtime_id, source_experiment_id=source_id, name=source_id,
            campaign_id=campaign.id, campaign_order=order, status="queued",
            source_yaml=source_yaml, source_path=str(source_path),
            data_path=str(SHARED_ROOT / "data" / runtime_id),
            control_command="run", current_step_index=0
        ))
    db.commit()
    db.refresh(campaign)
    return serialize_campaign(campaign, db)

@router.get("/folders")
def list_campaign_folders(db: Session = Depends(get_db)):
    """List importable campaign folders from the configured shared-storage root."""
    import re

    root = _campaign_root()
    try:
        root = root.resolve(strict=True)
    except (OSError, RuntimeError):
        raise HTTPException(503, "Configured campaigns_root is not accessible.")
    if not root.is_dir():
        raise HTTPException(503, "Configured campaigns_root is not a directory.")

    imported_ids = {
        campaign_id
        for (campaign_id,) in db.query(Campaign.campaign_id).all()
    }
    folders = []
    try:
        entries = sorted(root.iterdir(), key=lambda path: path.name.casefold())
    except OSError:
        raise HTTPException(503, "Could not read campaign folders from configured campaigns_root.")

    for folder in entries:
        if folder.is_symlink() or not folder.is_dir():
            continue
        try:
            resolved_folder = folder.resolve(strict=True)
        except (OSError, RuntimeError):
            continue
        if resolved_folder.parent != root:
            continue
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{2,79}", folder.name):
            continue
        master_path = resolved_folder / "campaign_master.yaml"
        if not master_path.is_file():
            master_path = resolved_folder / "experiment_setup.yaml"
        manifest_path = resolved_folder / "experiments" / "generation_manifest.yaml"
        if not master_path.is_file() or not manifest_path.is_file():
            continue
        folders.append({
            "campaign_id": folder.name,
            "is_imported": folder.name in imported_ids,
        })
    return folders


@router.get("/{campaign_id}")
def get_campaign(campaign_id: str, db: Session = Depends(get_db)):
    campaign = db.query(Campaign).filter_by(campaign_id=campaign_id).first()
    if not campaign: raise HTTPException(404, "Campaign not found.")
    return serialize_campaign(campaign, db)

@router.post("/{campaign_id}/start")
def start_campaign(campaign_id: str, db: Session = Depends(get_db)):
    campaign = db.query(Campaign).filter_by(campaign_id=campaign_id).first()
    if not campaign:
        raise HTTPException(404, "Campaign not found.")
    if campaign.status not in ("imported", "paused"):
        raise HTTPException(409, f"Cannot start campaign in state {campaign.status}.")

    experiments = (
        db.query(Experiment)
        .filter(Experiment.campaign_id == campaign.id)
        .order_by(Experiment.campaign_order)
        .all()
    )
    unfinished = [exp for exp in experiments if exp.status not in ("completed", "skipped", "aborted")]
    if not unfinished:
        campaign.status = "completed"
        campaign.current_experiment_id = None
    else:
        campaign.status = "running"
        for exp in unfinished:
            if exp.status in ("queued", "ready", "planned", "paused"):
                exp.status = "running"
                exp.control_command = "run"
        _set_campaign_pointer(db, campaign)
    db.commit()
    return serialize_campaign(campaign, db)


@router.post("/{campaign_id}/pause")
def pause_campaign(campaign_id: str, db: Session = Depends(get_db)):
    campaign = db.query(Campaign).filter_by(campaign_id=campaign_id).first()
    if not campaign or campaign.status != "running":
        raise HTTPException(409, "Only a running campaign can be paused.")
    experiments = db.query(Experiment).filter_by(campaign_id=campaign.id).all()
    for exp in experiments:
        if exp.status == "running":
            exp.status = "paused"
    campaign.status = "paused"
    _set_campaign_pointer(db, campaign)
    db.commit()
    return serialize_campaign(campaign, db)


@router.post("/{campaign_id}/resume")
def resume_campaign(campaign_id: str, db: Session = Depends(get_db)):
    campaign = db.query(Campaign).filter_by(campaign_id=campaign_id).first()
    if not campaign or campaign.status != "paused":
        raise HTTPException(409, "Only a paused campaign can be resumed.")
    experiments = db.query(Experiment).filter_by(campaign_id=campaign.id).all()
    for exp in experiments:
        if exp.status == "paused":
            exp.status = "running"
            exp.control_command = "resume"
    campaign.status = "running"
    _set_campaign_pointer(db, campaign)
    db.commit()
    return serialize_campaign(campaign, db)


@router.post("/{campaign_id}/stop")
def stop_campaign(campaign_id: str, db: Session = Depends(get_db)):
    campaign = db.query(Campaign).filter_by(campaign_id=campaign_id).first()
    if not campaign:
        raise HTTPException(404, "Campaign not found.")
    if campaign.status in ("completed", "stopped"):
        raise HTTPException(409, f"Campaign is already {campaign.status}.")
    campaign.status = "stopped"
    campaign.stop_reason = "Stopped by operator."
    experiments = db.query(Experiment).filter_by(campaign_id=campaign.id).all()
    for exp in experiments:
        if exp.status not in ("completed", "skipped", "aborted"):
            exp.status = "aborted"
            exp.control_command = "abort"
    campaign.current_experiment_id = None
    db.commit()
    return serialize_campaign(campaign, db)


@router.post("/{campaign_id}/experiments/{experiment_id}/retry")
def retry_experiment(campaign_id: str, experiment_id: str, db: Session = Depends(get_db)):
    campaign = db.query(Campaign).filter_by(campaign_id=campaign_id).first()
    exp = db.query(Experiment).filter_by(
        experiment_id=experiment_id,
        campaign_id=campaign.id if campaign else -1,
    ).first()
    if not campaign or not exp or exp.status != "needs_attention":
        raise HTTPException(404, "Campaign experiment needing attention not found.")
    if campaign.status != "needs_attention":
        raise HTTPException(409, "The campaign must be awaiting operator attention before retrying.")
    failed_task = db.query(Task).filter(Task.experiment_id == exp.id).order_by(Task.id.desc()).first()
    if not failed_task or failed_task.status not in ("failed", "blocked", "cancelled"):
        raise HTTPException(409, "No failed task is available to retry.")

    # A blocked attempt is explicitly abandoned when the operator requests a retry.
    # Keep its history as a cancelled attempt so it no longer holds the instrument.
    if failed_task.status == "blocked":
        failed_task.status = "cancelled"
    db.add(TaskEvent(
        task_id=failed_task.id,
        event_type="retry_requested",
        message="Operator requested retry; a new task ID will be issued for the same workflow step.",
    ))
    exp.retry_step_index = max(0, exp.current_step_index - 1)
    exp.status = "running"
    for other in db.query(Experiment).filter_by(campaign_id=campaign.id).all():
        if other.status == "paused":
            other.status = "running"
            other.control_command = "resume"
    campaign.status = "running"
    campaign.current_experiment_id = exp.experiment_id
    db.commit()
    return serialize_campaign(campaign, db)


@router.post("/{campaign_id}/experiments/{experiment_id}/skip")
def skip_experiment(campaign_id: str, experiment_id: str, db: Session = Depends(get_db)):
    campaign = db.query(Campaign).filter_by(campaign_id=campaign_id).first()
    exp = db.query(Experiment).filter_by(
        experiment_id=experiment_id,
        campaign_id=campaign.id if campaign else -1,
    ).first()
    if not campaign or not exp or exp.status != "needs_attention":
        raise HTTPException(404, "Campaign experiment needing attention not found.")
    if campaign.status != "needs_attention":
        raise HTTPException(409, "The campaign must be awaiting operator attention before skipping.")
    failed_task = db.query(Task).filter(Task.experiment_id == exp.id).order_by(Task.id.desc()).first()
    if failed_task:
        if failed_task.status == "blocked":
            failed_task.status = "cancelled"
        db.add(TaskEvent(
            task_id=failed_task.id,
            event_type="experiment_skipped",
            message="Operator chose to skip this experiment and continue the campaign.",
        ))
    exp.status = "skipped"

    remaining_failure = (
        db.query(Experiment)
        .filter(Experiment.campaign_id == campaign.id, Experiment.status == "needs_attention")
        .first()
    )
    if remaining_failure is not None:
        campaign.status = "needs_attention"
        campaign.current_experiment_id = remaining_failure.experiment_id
    else:
        for other in db.query(Experiment).filter_by(campaign_id=campaign.id).all():
            if other.status == "paused":
                other.status = "running"
                other.control_command = "resume"
        unfinished = db.query(Experiment).filter(
            Experiment.campaign_id == campaign.id,
            Experiment.status.notin_(["completed", "skipped", "aborted"]),
        ).first()
        if unfinished is None:
            campaign.status = "completed"
            campaign.current_experiment_id = None
        else:
            campaign.status = "running"
            _set_campaign_pointer(db, campaign)
    db.commit()
    return serialize_campaign(campaign, db)


@router.get("/{campaign_id}/experiments")
def campaign_experiments(campaign_id: str, offset: int = 0, limit: int = 10, db: Session = Depends(get_db)):
    campaign = db.query(Campaign).filter_by(campaign_id=campaign_id).first()
    if not campaign: raise HTTPException(404, "Campaign not found.")
    query = db.query(Experiment).filter(Experiment.campaign_id == campaign.id).order_by(Experiment.campaign_order)
    limit = max(1, min(limit, 100))
    offset = max(0, offset)
    items = query.offset(offset).limit(limit).all()
    return {"total": query.count(), "offset": offset, "limit": limit,
            "experiments": [{"experiment_id": e.experiment_id, "source_experiment_id": e.source_experiment_id,
                             "name": e.name, "status": e.status, "campaign_order": e.campaign_order}
                            for e in items]}

@router.get("/{campaign_id}/experiments/{experiment_id}")
def get_campaign_experiment(campaign_id: str, experiment_id: str, db: Session = Depends(get_db)):
    campaign = db.query(Campaign).filter_by(campaign_id=campaign_id).first()
    exp = db.query(Experiment).filter_by(experiment_id=experiment_id, campaign_id=campaign.id if campaign else -1).first()
    if not campaign or not exp: raise HTTPException(404, "Campaign experiment not found.")
    return _experiment_payload(exp, db)
