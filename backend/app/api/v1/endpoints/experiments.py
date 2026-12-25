from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session, joinedload
from app.database.session import get_db
from app.models import Experiment, Task
from app.services_orchestration import (
    parse_experiment_yaml,
    SHARED_ROOT,
    backup_existing_output,
    output_conflict_details,
    utcnow,
    _event,
)

router = APIRouter()

class ExperimentImport(BaseModel):
    yaml_text: str

def serialize(e: Experiment, db: Session):
    tasks = db.query(Task).options(joinedload(Task.machine)).filter(Task.experiment_id == e.id).order_by(Task.id).all()
    try:
        _, planned = parse_experiment_yaml(e.source_yaml or "")
        planned_steps = [{"step_id": s["step_id"], "name": s["name"], "operation": s["operation"], "machine_id": s["machine_id"]} for s in planned]
    except Exception:
        planned_steps = []
    latest_task = tasks[-1] if tasks else None
    output_conflict = output_conflict_details(latest_task) if e.status == "needs_attention" else None
    return {
        "id": e.id, "experiment_id": e.experiment_id, "source_experiment_id": e.source_experiment_id,
        "campaign_id": e.campaign.campaign_id if e.campaign else None,
        "campaign_order": e.campaign_order, "name": e.name, "status": e.status,
        "control_command": e.control_command, "current_step_index": e.current_step_index,
        "created_at": e.created_at.isoformat() if e.created_at else None,
        "output_conflict": output_conflict,
        "current_failure": ({
            "task_id": latest_task.task_id,
            "task_name": latest_task.name,
            "error": latest_task.error,
            "status": latest_task.status,
        } if e.status == "needs_attention" and latest_task else None),
        "planned_steps": planned_steps,
        "tasks": [{
            "id": t.id, "task_id": t.task_id, "step_id": t.step_id, "name": t.name,
            "operation": t.operation or t.task_type, "status": t.status,
            "machine_id": t.machine.machine_id if t.machine else None,
            "machine_name": t.machine.name if t.machine else None, "instrument_id": t.instrument_id, "destination": t.destination,
            "output_files": t.output_files, "error": t.error,
            "created_at": t.created_at.isoformat() if t.created_at else None,
            "started_at": t.started_at.isoformat() if t.started_at else None,
            "completed_at": t.completed_at.isoformat() if t.completed_at else None
        } for t in tasks]
    }

@router.get("")
def list_experiments(offset: int = 0, limit: int = 10, db: Session = Depends(get_db)):
    query = db.query(Experiment).order_by(Experiment.id.desc())
    limit = max(1, min(limit, 100))
    offset = max(0, offset)
    items = query.offset(offset).limit(limit).all()
    return {"total": query.count(), "offset": offset, "limit": limit,
            "experiments": [serialize(e, db) for e in items]}

@router.post("/import", status_code=201)
def import_experiment(payload: ExperimentImport, db: Session = Depends(get_db)):
    try:
        doc, _ = parse_experiment_yaml(payload.yaml_text)
    except Exception as exc:
        raise HTTPException(422, str(exc))
    experiment_id = str(doc["experiment_id"])
    if db.query(Experiment).filter_by(experiment_id=experiment_id).first():
        raise HTTPException(409, f"Experiment {experiment_id} already exists.")
    exp = Experiment(
        experiment_id=experiment_id, name=str(doc.get("description") or experiment_id),
        status="ready", source_yaml=payload.yaml_text,
        data_path=str(SHARED_ROOT / "data" / experiment_id), control_command="run", current_step_index=0
    )
    db.add(exp)
    db.commit()
    db.refresh(exp)
    return serialize(exp, db)

@router.post("/{experiment_id}/start")
def start(experiment_id: str, db: Session = Depends(get_db)):
    e = db.query(Experiment).filter_by(experiment_id=experiment_id).first()
    if not e: raise HTTPException(404, "Experiment not found")
    if e.campaign_id is not None: raise HTTPException(409, "Start the parent campaign to preserve its execution order.")
    if e.status not in ("ready", "planned"): raise HTTPException(409, f"Cannot start experiment in state {e.status}.")
    e.status = "running"; e.control_command = "run"; db.commit(); return serialize(e, db)

@router.post("/{experiment_id}/pause")
def pause(experiment_id: str, db: Session = Depends(get_db)):
    e = db.query(Experiment).filter_by(experiment_id=experiment_id).first()
    if not e: raise HTTPException(404, "Experiment not found")
    if e.campaign_id is not None: raise HTTPException(409, "Pause the parent campaign to preserve its execution order.")
    if e.status != "running": raise HTTPException(409, "Only a running experiment can be paused.")
    e.status = "paused"; e.control_command = "pause"; db.commit(); return serialize(e, db)

@router.post("/{experiment_id}/resume")
def resume(experiment_id: str, db: Session = Depends(get_db)):
    e = db.query(Experiment).filter_by(experiment_id=experiment_id).first()
    if not e: raise HTTPException(404, "Experiment not found")
    if e.campaign_id is not None: raise HTTPException(409, "Resume the parent campaign to preserve its execution order.")
    if e.status != "paused": raise HTTPException(409, "Only a paused experiment can be resumed. Aborted experiments cannot be resumed.")
    e.status = "running"; e.control_command = "resume"; db.commit(); return serialize(e, db)

@router.post("/{experiment_id}/stop")
def stop(experiment_id: str, db: Session = Depends(get_db)):
    """Stop issuing new tasks while retaining the standalone experiment's progress."""
    e = db.query(Experiment).filter_by(experiment_id=experiment_id).first()
    if not e:
        raise HTTPException(404, "Experiment not found")
    if e.campaign_id is not None:
        raise HTTPException(409, "Stop the parent campaign to preserve its execution order.")
    if e.status in ("completed", "stopped", "aborted"):
        raise HTTPException(409, f"Experiment is already {e.status}.")
    e.status = "stopped"
    e.control_command = "stop"
    db.commit()
    return serialize(e, db)


@router.post("/{experiment_id}/reopen")
def reopen(experiment_id: str, db: Session = Depends(get_db)):
    """Reopen a stopped or previously aborted experiment without resetting its task history."""
    e = db.query(Experiment).filter_by(experiment_id=experiment_id).first()
    if not e:
        raise HTTPException(404, "Experiment not found")
    if e.campaign_id is not None:
        raise HTTPException(409, "Reopen the parent campaign to preserve its execution order.")
    if e.status not in ("stopped", "aborted"):
        raise HTTPException(409, f"Only a stopped or aborted experiment can be reopened (current state: {e.status}).")

    latest_task = db.query(Task).filter(Task.experiment_id == e.id).order_by(Task.id.desc()).first()
    if latest_task and latest_task.status in ("failed", "blocked", "cancelled"):
        e.status = "needs_attention"
    elif latest_task is None:
        e.status = "paused"
    else:
        e.status = "paused"
    e.control_command = "resume"
    db.commit()
    return serialize(e, db)


@router.post("/{experiment_id}/retry")
def retry(experiment_id: str, db: Session = Depends(get_db)):
    """Retry a failed standalone workflow step after an explicit operator decision."""
    e = db.query(Experiment).filter_by(experiment_id=experiment_id).first()
    if not e:
        raise HTTPException(404, "Experiment not found")
    if e.campaign_id is not None:
        raise HTTPException(409, "Retry the experiment from its parent campaign.")
    if e.status != "needs_attention":
        raise HTTPException(409, "Only an experiment needing attention can be retried.")

    latest_task = db.query(Task).filter(Task.experiment_id == e.id).order_by(Task.id.desc()).first()
    if not latest_task or latest_task.status not in ("failed", "blocked", "cancelled"):
        raise HTTPException(409, "No failed task is available to retry.")
    if output_conflict_details(latest_task):
        raise HTTPException(409, "Resolve the existing output conflict using the Replace or Stop decision.")

    if latest_task.status == "blocked":
        latest_task.status = "cancelled"
    _event(db, latest_task, "retry_requested", "Operator requested a retry of this standalone workflow step.")
    e.retry_step_index = max(0, e.current_step_index - 1)
    e.status = "running"
    e.control_command = "run"
    db.commit()
    return serialize(e, db)


class OutputConflictResolution(BaseModel):
    task_id: str
    action: str


@router.post("/{experiment_id}/resolve-output")
def resolve_standalone_output_conflict(
    experiment_id: str,
    payload: OutputConflictResolution,
    db: Session = Depends(get_db),
):
    e = db.query(Experiment).filter_by(experiment_id=experiment_id).first()
    if not e:
        raise HTTPException(404, "Experiment not found")
    if e.campaign_id is not None:
        raise HTTPException(409, "Resolve output conflicts from the parent campaign.")
    if e.status != "needs_attention":
        raise HTTPException(409, "The experiment must be awaiting an output-conflict decision.")

    task = (
        db.query(Task)
        .filter(Task.experiment_id == e.id, Task.task_id == payload.task_id)
        .order_by(Task.id.desc())
        .first()
    )
    conflict = output_conflict_details(task)
    if conflict is None:
        raise HTTPException(409, "The selected task is not awaiting an output-conflict decision.")
    if payload.action not in ("replace", "stop"):
        raise HTTPException(422, "Action must be 'replace' or 'stop'.")

    backup_destination = None
    if payload.action == "replace":
        try:
            backup_destination = backup_existing_output(task.destination or "", task.task_id or "")
        except Exception as exc:
            raise HTTPException(409, f"Could not preserve the existing output before replacement: {exc}")
        task.status = "cancelled"
        task.completed_at = utcnow()
        _event(
            db,
            task,
            "output_replacement_approved",
            f"Existing output moved to backup: {backup_destination or 'No existing path remained to back up.'}",
        )
        e.retry_step_index = int(conflict.get("step_index", max(0, e.current_step_index - 1)))
        e.status = "running"
        e.control_command = "run"
    else:
        task.status = "cancelled"
        task.completed_at = utcnow()
        e.status = "stopped"
        e.control_command = "stop"
        _event(db, task, "output_conflict_stopped", "Operator stopped this experiment instead of replacing its existing output.")

    db.commit()
    return {"experiment": serialize(e, db), "backup_destination": backup_destination}


@router.post("/{experiment_id}/abort")
def abort(experiment_id: str, db: Session = Depends(get_db)):
    """Permanent abort marker retained for explicit legacy/API use."""
    e = db.query(Experiment).filter_by(experiment_id=experiment_id).first()
    if not e:
        raise HTTPException(404, "Experiment not found")
    if e.campaign_id is not None:
        raise HTTPException(409, "Stop the parent campaign to preserve its execution order.")
    if e.status in ("completed", "aborted"):
        raise HTTPException(409, f"Experiment is already {e.status}.")
    e.status = "aborted"
    e.control_command = "abort"
    db.commit()
    return serialize(e, db)
