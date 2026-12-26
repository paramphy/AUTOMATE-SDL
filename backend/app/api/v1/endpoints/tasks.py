from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session, joinedload

from app.core.config import HEARTBEAT_STALE_SECONDS
from app.database.session import get_db
from app.models import Instrument, Task, TaskEvent
from app.services_orchestration import _heartbeat_is_fresh, _parse_dt, utcnow

router = APIRouter()


class MarkTaskFailedRequest(BaseModel):
    instrument_checked: bool
    note: str = Field(min_length=3, max_length=1000)


@router.get('')
def list_tasks(db: Session = Depends(get_db)):
    rows = (
        db.query(Task)
        .options(joinedload(Task.machine), joinedload(Task.experiment))
        .order_by(Task.id.desc())
        .all()
    )
    return [
        {
            'id': t.id,
            'task_id': t.task_id,
            'experiment_id': t.experiment.experiment_id if t.experiment else None,
            'step_id': t.step_id,
            'name': t.name,
            'operation': t.operation or t.task_type,
            'status': t.status,
            'machine_id': t.machine.machine_id if t.machine else None,
            'machine_name': t.machine.name if t.machine else None,
            'instrument_id': t.instrument_id,
            'destination': t.destination,
            'output_files': t.output_files,
            'error': t.error,
            'created_at': t.created_at.isoformat() if t.created_at else None,
            'started_at': t.started_at.isoformat() if t.started_at else None,
            'completed_at': t.completed_at.isoformat() if t.completed_at else None,
        }
        for t in rows
    ]


@router.post('/{task_id}/mark-failed')
def mark_task_failed(
    task_id: str,
    payload: MarkTaskFailedRequest,
    db: Session = Depends(get_db),
):
    """Manually fail a stranded running task after the operator checks the instrument."""
    if not payload.instrument_checked:
        raise HTTPException(
            400,
            "Confirm that the instrument was inspected and is no longer executing.",
        )

    task = db.query(Task).filter_by(task_id=task_id).first()
    if task is None:
        raise HTTPException(404, "Task not found.")
    if task.status != "running":
        raise HTTPException(
            409,
            f"Only a running task can be manually failed (current status: {task.status}).",
        )
    if not task.instrument_id:
        raise HTTPException(
            409,
            "The task has no instrument identity; inspect and resolve it manually.",
        )

    instrument = (
        db.query(Instrument)
        .filter_by(instrument_id=task.instrument_id)
        .first()
    )
    if instrument is None:
        raise HTTPException(409, "The task's instrument is not registered.")
    heartbeat_time = _parse_dt(instrument.last_heartbeat)
    if heartbeat_time and _heartbeat_is_fresh(
        heartbeat_time, utcnow(), HEARTBEAT_STALE_SECONDS
    ):
        raise HTTPException(
            409,
            "The instrument heartbeat is still fresh. Do not release its reservation while the station may be active.",
        )

    task.status = "failed"
    task.completed_at = utcnow()
    task.error = f"Manually marked failed after instrument inspection: {payload.note.strip()}"
    db.add(
        TaskEvent(
            task_id=task.id,
            event_type="manually_marked_failed",
            message=task.error,
        )
    )
    db.commit()
    return {
        "task_id": task.task_id,
        "status": task.status,
        "error": task.error,
        "message": "Task marked failed. Its instrument reservation is now released.",
    }
