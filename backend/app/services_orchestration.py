from __future__ import annotations
import json, uuid, os, logging
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any
import yaml
from sqlalchemy.orm import Session
from app.core.config import (APP_CONFIG, SHARED_ROOT, HEARTBEAT_STALE_SECONDS, MONITOR_INTERVAL_SECONDS, INSTRUCTION_DIRECTORY, STATUS_DIRECTORY, HEARTBEAT_DIRECTORY, EXPERIMENTS_DIRECTORY, OUTPUT_DIRECTORY)
from app.database.session import SessionLocal
from app.models import Campaign, Experiment, Task, TaskEvent, Machine, Instrument


def utcnow(): return datetime.now(timezone.utc)
def iso(dt): return dt.isoformat() if dt else None

def load_config():
    # Loaded once at application startup from orchestration_config.yaml.
    return APP_CONFIG

def _routes():
    cfg=load_config(); return cfg.get('routes', {})

def _station_dirs():
    cfg=load_config(); return cfg.get('stations', {})

def _normal(s: str) -> str:
    return ''.join(c.lower() if c.isalnum() else '_' for c in s).strip('_')


ACTIVE_TASK_STATUSES = ('pending', 'waiting_for_operator', 'running', 'blocked')


def _instrument_is_available(db: Session, instrument_id: str | None, machine_id: int) -> bool:
    """Return whether a physical instrument can accept another task.

    An issued task reserves its instrument while it is pending, awaiting an
    operator, running, or blocked. Completed, failed, and cancelled tasks no
    longer hold the reservation.

    Older task records may not contain instrument_id. Such a task conservatively
    reserves every instrument on its machine until its status becomes terminal.
    An unresolved instrument assignment is treated the same way: it may run only
    when the target machine has no other active task.
    """
    requested_id = _normal(str(instrument_id)) if instrument_id else None
    active_tasks = db.query(Task).filter(Task.status.in_(ACTIVE_TASK_STATUSES)).all()

    for active in active_tasks:
        active_id = _normal(str(active.instrument_id)) if active.instrument_id else None
        if requested_id and active_id and active_id == requested_id:
            return False
        # A legacy task with no instrument identity reserves its whole machine.
        # If even its machine is unknown, fail closed and treat it as global.
        if active_id is None and (active.machine_id is None or active.machine_id == machine_id):
            return False
        # If the requested instrument cannot be resolved, reserve the target
        # machine rather than allowing an unsafe concurrent operation.
        if requested_id is None and active.machine_id == machine_id:
            return False

    return True

def build_steps(doc: dict[str, Any]) -> list[dict[str, Any]]:
    cfg=load_config(); routes=cfg.get('routes', {}); operation_names=cfg.get('operations', {}); steps=[]; materials=doc.get('materials', {})
    synthesis=doc.get('synthesis', {})
    dep=synthesis.get('deposition') or {}
    if dep.get('enabled'):
        machine=routes.get('sputtering', 'DEPOSITION-PC')
        method=str(dep.get('method') or 'sputtering')
        params={'materials':materials, 'deposition':dep}
        steps.append({'step_id':'DEPOSITION','name':f"Deposition ({method})",'machine_id':machine,'operation':operation_names.get('sputtering', _normal(method)),'parameters':params})
    post=synthesis.get('post_processing') or {}
    if post.get('enabled'):
        method=str(post.get('method') or 'post_processing')
        machine=routes.get(_normal(method), routes.get('sulfurization','SULFURIZATION-PC'))
        steps.append({'step_id':'POST_PROCESSING','name':f"Post-processing ({method})",'machine_id':machine,'operation':operation_names.get('sulfurization', _normal(method)),'parameters':{'materials':materials,'post_processing':post}})
    for item in doc.get('characterization') or []:
        if not item or not item.get('enabled', True): continue
        technique=str(item.get('technique') or '').strip()
        if not technique: continue
        key=_normal(technique)
        route_key = 'thorcam' if key == 'thorlabs_camera' else key
        demo_machine_override = (
            item.get('machine_id')
            if key.startswith('demo_') and cfg.get('settings', {}).get('demo_mode_enabled', False)
            else None
        )
        machine=demo_machine_override or routes.get(route_key) or routes.get(key)
        if not machine:
            raise ValueError(f"No station route configured for characterization technique '{technique}'. Add it to routes in orchestration_config.yaml.")
        params={k:v for k,v in item.items() if k not in ('technique','enabled', 'machine_id', 'experiment_name', 'experiment_type', 'sample_id', 'operator_instructions', 'instrument_id')}
        if key in ('thorcam', 'thorlabs_camera'):
            # ThorCam captures RGB images; its station consumes exposure_ms and gain.
            params.setdefault('exposure_ms', 500.0)
            params.setdefault('gain', 0)
        else:
            params.update({'materials':materials})
            if doc.get('measurement_coordinates') is not None: params['measurement_coordinates']=doc.get('measurement_coordinates')
        # Keep the instrument/technique type separate from a measurement mode
        # or user-facing experiment name. This controls the shared data folder suffix.
        experiment_type = str(
            item.get('experiment_type') or
            ('rgb' if key in ('thorcam', 'thorlabs_camera') else technique.lower())
        )
        experiment_name = (
            item.get('experiment_name') or item.get('name') or
            doc.get('experiment_name') or experiment_type
        )
        steps.append({
            'step_id':key.upper(),
            'name':f"{technique.replace('_',' ').title()} characterization",
            'machine_id':machine,
            'instrument_id':item.get('instrument_id'),
            'experiment_type':experiment_type,
            'experiment_name':str(experiment_name),
            'sample_id':item.get('sample_id') or doc.get('sample_id'),
            'operator_instructions':item.get('operator_instructions') or doc.get('operator_instructions'),
            'operation':operation_names.get(key, operation_names.get(route_key, 'camera.capture' if key == 'thorlabs_camera' else key)),
            'parameters':params,
        })
    return steps

def parse_experiment_yaml(text: str):
    doc=yaml.safe_load(text)
    if not isinstance(doc, dict): raise ValueError('Experiment YAML must contain a mapping at its root.')
    experiment_id=str(doc.get('experiment_id') or '').strip()
    if not experiment_id: raise ValueError('experiment_id is required in the YAML.')
    steps=build_steps(doc)
    if not steps: raise ValueError('The experiment contains no enabled deposition, post-processing or characterization steps.')
    return doc, steps

def _atomic_json(path: Path, payload: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp=path.with_suffix(path.suffix+'.tmp')
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding='utf-8')
    os.replace(tmp, path)


def _atomic_yaml(path: Path, payload: dict):
    """Atomically publish an experiment progress snapshot as YAML."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(
        yaml.safe_dump(payload, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )
    os.replace(tmp, path)

def _event(db, task, event_type, message=None):
    db.add(TaskEvent(task_id=task.id, event_type=event_type, message=message))


OUTPUT_CONFLICT_PREFIX = "OUTPUT_CONFLICT:"


def has_output_conflict_marker(task: Task | None) -> bool:
    return bool(
        task
        and isinstance(task.error, str)
        and task.error.startswith(OUTPUT_CONFLICT_PREFIX)
    )


def is_output_conflict_task(task: Task | None) -> bool:
    return bool(task and task.status == "waiting_for_operator" and has_output_conflict_marker(task))


def output_conflict_message(task: Task | None) -> str | None:
    if not has_output_conflict_marker(task):
        return None
    return str(task.error)[len(OUTPUT_CONFLICT_PREFIX):].strip()


def _experiment_data_root(exp: Experiment) -> Path:
    """Resolve the experiment's configured output root inside shared storage."""
    configured = Path(exp.data_path) if exp.data_path else Path(OUTPUT_DIRECTORY) / exp.experiment_id
    if not configured.is_absolute():
        configured = SHARED_ROOT / configured
    root = Path(SHARED_ROOT).resolve()
    resolved = configured.resolve()
    if resolved == root or root not in resolved.parents:
        raise ValueError(f"Experiment data_path escapes shared_root: {configured}")
    return resolved


def _task_output_destination(exp: Experiment, experiment_type: str) -> str:
    """Build the legacy station output layout under this run's selected data root.

    A re-import may deliberately reuse a previous experiment's data root while
    retaining a new runtime experiment ID. The destination is therefore based
    on data_path, not on the new runtime ID.
    """
    data_root = _experiment_data_root(exp)
    relative_root = data_root.relative_to(Path(SHARED_ROOT).resolve())
    return (relative_root / f"{data_root.name}_{experiment_type}").as_posix()



_PROGRESS_FILE_NAME = "experiment_progress.yaml"
_PROGRESS_ACTIVE_TASK_STATUSES = {"pending", "waiting_for_operator", "running", "blocked"}


def _progress_iso(value):
    return value.isoformat() if value else None


def _progress_datetime_key(value):
    """Return a comparable timestamp for naive or timezone-aware datetimes."""
    if value is None:
        return float("-inf")
    normalized = value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    return normalized.timestamp()


def _progress_task_state(status: str) -> str:
    """Translate station task states into readable progress states."""
    if status == "running":
        return "in_progress"
    if status in {
        "pending",
        "waiting_for_operator",
        "completed",
        "failed",
        "blocked",
        "cancelled",
    }:
        return status
    return "unknown"


def _progress_task_record(task: Task) -> dict[str, Any]:
    return {
        "task_id": task.task_id,
        "step_id": task.step_id,
        "name": task.name,
        "operation": task.operation or task.task_type,
        "station_status": task.status,
        "status": _progress_task_state(task.status),
        "machine_id": task.machine.machine_id if task.machine else None,
        "instrument_id": task.instrument_id,
        "destination": task.destination,
        "output_files": task.output_files,
        "error": output_conflict_message(task) or task.error,
        "created_at": _progress_iso(task.created_at),
        "started_at": _progress_iso(task.started_at),
        "completed_at": _progress_iso(task.completed_at),
    }


def write_experiment_progress(db: Session, exp: Experiment) -> Path:
    """Write the complete imported experiment definition plus live progress.

    Every source YAML key and nested value is retained at the document root.
    Only the orchestrator-managed progress section is added or refreshed.
    """
    data_root = _experiment_data_root(exp)
    progress_path = data_root / _PROGRESS_FILE_NAME

    source_doc, planned_steps = parse_experiment_yaml(exp.source_yaml or "")
    # Keep the entire source definition, not a reduced reconstruction of it.
    document = dict(source_doc)

    tasks = (
        db.query(Task)
        .filter(Task.experiment_id == exp.id)
        .order_by(Task.id.asc())
        .all()
    )
    tasks_by_step: dict[str, list[Task]] = {}
    for task in tasks:
        tasks_by_step.setdefault(str(task.step_id or ""), []).append(task)

    now = utcnow()
    previous_document = None
    previous_progress: dict[str, Any] = {}
    if progress_path.is_file():
        try:
            previous_document = yaml.safe_load(
                progress_path.read_text(encoding="utf-8")
            ) or {}
            if isinstance(previous_document, dict):
                previous_progress = previous_document.get("progress") or {}
                if not isinstance(previous_progress, dict):
                    previous_progress = {}
            else:
                previous_document = None
        except (OSError, yaml.YAMLError):
            previous_document = None
            previous_progress = {}

    previous_status = previous_progress.get("status")
    status_changed_at = (
        previous_progress.get("status_changed_at")
        if previous_status == exp.status
        else now.isoformat()
    )

    # Retain the time of the last Stop even after the experiment is reopened.
    stopped_at = previous_progress.get("stopped_at")
    if exp.status == "stopped" and previous_status != "stopped":
        stopped_at = now.isoformat()

    started_tasks = [
        task for task in tasks
        if task.started_at is not None or task.status in {"running", "completed"}
    ]
    started_at_values = [task.started_at for task in tasks if task.started_at]
    if not started_at_values:
        # Older station status records may omit started_at. In that case the
        # task creation timestamp is the best available approximation.
        started_at_values = [
            task.created_at for task in started_tasks if task.created_at
        ]
    started_at = (
        min(started_at_values, key=_progress_datetime_key).isoformat()
        if started_at_values
        else previous_progress.get("started_at")
    )
    started = bool(started_tasks) or bool(previous_progress.get("started"))

    completed_task_times = [task.completed_at for task in tasks if task.completed_at]
    done_at = (
        max(completed_task_times, key=_progress_datetime_key).isoformat()
        if exp.status == "completed" and completed_task_times
        else (
            previous_progress.get("done_at")
            if exp.status == "completed"
            else None
        )
    )

    step_records = []
    for step_index, step in enumerate(planned_steps, start=1):
        step_id = str(step["step_id"])
        attempts = tasks_by_step.get(step_id, [])
        latest = attempts[-1] if attempts else None
        step_status = _progress_task_state(latest.status) if latest else "not_started"
        step_done = bool(latest and latest.status == "completed")

        step_started_tasks = [
            task for task in attempts
            if task.started_at is not None or task.status in {"running", "completed"}
        ]
        step_started_values = [
            task.started_at for task in attempts if task.started_at
        ]
        if not step_started_values:
            step_started_values = [
                task.created_at for task in step_started_tasks if task.created_at
            ]
        step_started_at = (
            min(step_started_values, key=_progress_datetime_key).isoformat()
            if step_started_values
            else None
        )
        step_done_at = (
            latest.completed_at.isoformat()
            if step_done and latest and latest.completed_at
            else None
        )
        # This means the orchestrator workflow was stopped before this step
        # was completed. station_status remains authoritative for a task
        # already issued which may still be running locally.
        step_stopped = bool(exp.status == "stopped" and not step_done)
        step_has_active_station_task = any(
            task.status in _PROGRESS_ACTIVE_TASK_STATUSES for task in attempts
        )

        step_records.append({
            "order": step_index,
            "step_id": step_id,
            "name": step.get("name"),
            "operation": step.get("operation"),
            "experiment_type": step.get("experiment_type"),
            "machine_id": step.get("machine_id"),
            "instrument_id": step.get("instrument_id"),
            "status": step_status,
            "started": bool(step_started_tasks),
            "started_at": step_started_at,
            "stopped": step_stopped,
            "stopped_at": stopped_at if step_stopped else None,
            "done": step_done,
            "done_at": step_done_at,
            "station_task_may_continue_after_stop": bool(
                step_stopped and step_has_active_station_task
            ),
            "attempt_count": len(attempts),
            "attempts": [_progress_task_record(task) for task in attempts],
        })

    status_counts = {
        state: sum(1 for step in step_records if step["status"] == state)
        for state in (
            "completed",
            "in_progress",
            "pending",
            "waiting_for_operator",
            "failed",
            "blocked",
            "cancelled",
            "not_started",
        )
    }
    total_steps = len(step_records)
    completed_steps = status_counts["completed"]
    current_step = next(
        (
            step for step in step_records
            if step["status"] in {
                "pending",
                "waiting_for_operator",
                "in_progress",
                "failed",
                "blocked",
                "cancelled",
            }
        ),
        None,
    )
    if current_step is None and exp.status in {"running", "paused", "stopped", "needs_attention"}:
        current_step = next(
            (step for step in step_records if step["status"] == "not_started"),
            None,
        )

    campaign_record = None
    if exp.campaign is not None:
        campaign = exp.campaign
        campaign_record = {
            "source_campaign_id": campaign.source_campaign_id or campaign.campaign_id,
            "execution_campaign_id": campaign.campaign_id,
            "campaign_name": campaign.name,
            "run_number": campaign.run_number or 1,
            "campaign_status": campaign.status,
            "experiment_order": exp.campaign_order,
        }

    active_station_tasks = [
        task for task in tasks if task.status in _PROGRESS_ACTIVE_TASK_STATUSES
    ]
    progress = {
        "schema_version": "1.0",
        "status": exp.status,
        "control_command": exp.control_command,
        "status_changed_at": status_changed_at,
        "updated_at": None,
        "started": started,
        "started_at": started_at,
        "stopped": exp.status == "stopped",
        "stopped_at": stopped_at,
        "done": exp.status == "completed",
        "done_at": done_at,
        "requires_attention": exp.status == "needs_attention",
        "resumable": exp.status in {"stopped", "paused"},
        "experiment": {
            "runtime_experiment_id": exp.experiment_id,
            "source_experiment_id": (
                exp.source_experiment_id
                or source_doc.get("experiment_id")
                or exp.experiment_id
            ),
            "name": exp.name,
            "created_at": _progress_iso(exp.created_at),
            "data_root": str(data_root),
        },
        "campaign": campaign_record,
        "summary": {
            "total_steps": total_steps,
            "completed_steps": completed_steps,
            "in_progress_steps": status_counts["in_progress"],
            "pending_steps": status_counts["pending"],
            "waiting_for_operator_steps": status_counts["waiting_for_operator"],
            "failed_steps": status_counts["failed"],
            "blocked_steps": status_counts["blocked"],
            "cancelled_steps": status_counts["cancelled"],
            "not_started_steps": status_counts["not_started"],
            "progress_percent": (
                round(100.0 * completed_steps / total_steps, 1)
                if total_steps
                else 0.0
            ),
            "active_station_tasks": len(active_station_tasks),
            "station_tasks_may_continue_after_stop": bool(
                exp.status == "stopped" and active_station_tasks
            ),
        },
        "current_step": (
            {
                "step_id": current_step["step_id"],
                "name": current_step["name"],
                "status": current_step["status"],
            }
            if current_step
            else None
        ),
        "steps": step_records,
        "task_history": [_progress_task_record(task) for task in tasks],
    }
    document["progress"] = progress

    # Avoid rewriting the shared file every monitor cycle. updated_at changes
    # only when the actual setup/progress content changes.
    if previous_document is not None:
        old_compare = dict(previous_document)
        old_progress_compare = dict(previous_progress)
        old_progress_compare.pop("updated_at", None)
        old_compare["progress"] = old_progress_compare

        new_compare = dict(document)
        new_progress_compare = dict(progress)
        new_progress_compare.pop("updated_at", None)
        new_compare["progress"] = new_progress_compare
        if old_compare == new_compare:
            return progress_path

    progress["updated_at"] = now.isoformat()
    _atomic_yaml(progress_path, document)
    return progress_path


def _update_all_experiment_progress(db: Session) -> None:
    """Refresh progress snapshots without allowing a file-write issue to stop scheduling."""
    for exp in db.query(Experiment).all():
        try:
            write_experiment_progress(db, exp)
        except Exception:
            logging.exception(
                "Could not update progress.yaml for experiment %s",
                exp.experiment_id,
            )


def _destination_path(destination: str) -> Path:
    """Resolve a relative station output destination inside the shared root."""
    relative = Path(destination)
    if relative.is_absolute() or any(part in {"", ".", ".."} for part in relative.parts):
        raise ValueError(f"Unsafe task output destination: {destination!r}")
    root = Path(SHARED_ROOT).resolve()
    resolved = (root / relative).resolve()
    if resolved == root or root not in resolved.parents:
        raise ValueError(f"Task output destination escapes shared_root: {destination!r}")
    return resolved


def _instruction_payload(exp: Experiment, task: Task) -> dict:
    doc, steps = parse_experiment_yaml(exp.source_yaml or "")
    step = next((item for item in steps if item["step_id"] == task.step_id), None)
    if step is None:
        raise ValueError(f"Could not find workflow step {task.step_id!r} for task {task.task_id}.")

    experiment_type = str(
        step.get("experiment_type")
        or ("rgb" if str(task.operation or "").lower() == "camera.capture" else task.step_id.lower())
    )
    parameters = dict(task.parameters or {})
    if str(task.operation or "").lower() != "camera.capture":
        parameters.setdefault("output_path", task.destination)
    machine_id = task.machine.machine_id if task.machine else step["machine_id"]
    return {
        "protocol_version": "1.0",
        "task_id": task.task_id,
        "machine_id": machine_id,
        "instrument_id": task.instrument_id,
        "experiment_name": str(step.get("experiment_name") or experiment_type),
        "experiment_type": experiment_type,
        "source_experiment_id": exp.source_experiment_id or exp.experiment_id,
        "campaign_id": (exp.campaign.source_campaign_id or exp.campaign.campaign_id) if exp.campaign else None,
        "campaign_run_id": exp.campaign.campaign_id if exp.campaign else None,
        "experiment_id": exp.experiment_id,
        "sample_id": step.get("sample_id") or doc.get("sample_id"),
        "step_id": task.step_id,
        "operation": task.operation or task.task_type,
        "operator_instructions": (
            step.get("operator_instructions")
            or doc.get("operator_instructions")
            or f"Prepare the sample for {step['name']}, check the instrument, then press Ready / Start."
        ),
        "parameters": parameters,
        "destination": task.destination,
        "created_at": utcnow().isoformat(),
    }


def _publish_task_instruction(db: Session, exp: Experiment, task: Task) -> None:
    instruction_path = _instruction_file(task)
    if instruction_path.exists():
        raise FileExistsError(
            f"Instruction file already exists for task {task.task_id}: {instruction_path}"
        )
    _atomic_json(instruction_path, _instruction_payload(exp, task))
    _event(db, task, "issued", "Task instruction published; awaiting station execution/sample confirmation.")


def resolve_output_conflict(db: Session, exp: Experiment, decision: str) -> Task:
    """Resolve an output collision without silently overwriting previous data.

    Replace moves the existing output directory to a sibling backup folder before
    publishing the already-reserved task. Stop cancels the unissued task and
    leaves the experiment stopped and recoverable.
    """
    if decision not in {"replace", "stop"}:
        raise ValueError("Decision must be 'replace' or 'stop'.")

    task = (
        db.query(Task)
        .filter(Task.experiment_id == exp.id)
        .order_by(Task.id.desc())
        .first()
    )
    if not is_output_conflict_task(task):
        raise ValueError("This experiment has no unresolved output-directory conflict.")

    destination = _destination_path(task.destination or "")
    if decision == "stop":
        task.status = "cancelled"
        task.completed_at = utcnow()
        exp.retry_step_index = max(0, exp.current_step_index - 1)
        exp.status = "stopped"
        exp.control_command = "stop"
        _event(
            db,
            task,
            "output_conflict_stopped",
            f"Operator stopped the experiment because output already existed: {destination}",
        )
        return task

    backup_path = None
    if destination.exists():
        backup_path = destination.with_name(f"{destination.name}.replaced-{task.task_id}")
        if backup_path.exists():
            raise FileExistsError(f"Output backup already exists; refusing to overwrite it: {backup_path}")
        destination.rename(backup_path)

    try:
        task.status = "pending"
        task.error = None
        task.started_at = None
        task.completed_at = None
        _publish_task_instruction(db, exp, task)
    except Exception:
        # Restore the original folder if the task could not be safely re-issued.
        task.status = "waiting_for_operator"
        task.error = f"{OUTPUT_CONFLICT_PREFIX}{destination}"
        if backup_path is not None and backup_path.exists() and not destination.exists():
            backup_path.rename(destination)
        raise

    if backup_path is not None:
        _event(
            db,
            task,
            "output_replaced",
            f"Previous output preserved at {backup_path}; new task will write to {destination}.",
        )
    exp.status = "running"
    exp.control_command = "run"
    return task


def _status_file(task: Task) -> Path:
    cfg=load_config(); status_dir=STATUS_DIRECTORY
    return SHARED_ROOT / status_dir / str(task.machine.machine_id if task.machine else '') / f'{task.task_id}.json'

def _instruction_file(task: Task) -> Path:
    cfg=load_config(); instruction_dir=INSTRUCTION_DIRECTORY
    return SHARED_ROOT / instruction_dir / str(task.machine.machine_id if task.machine else '') / f'{task.task_id}.json'

def _read_json(path: Path):
    try: return json.loads(path.read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError): return None

def _parse_dt(value):
    if not value: return None
    try:
        dt=value if isinstance(value, datetime) else datetime.fromisoformat(str(value).replace('Z','+00:00'))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except (ValueError, TypeError): return None

def _alive_value(value):
    """Interpret legacy boolean heartbeat fields."""
    if isinstance(value, str):
        return value.strip().lower() in {'alive', 'true', 'online', 'yes', '1'}
    return value is True or value == 1


def _heartbeat_state(data: dict[str, Any], *, instrument: bool) -> bool | None:
    """Read both legacy alive flags and the state values published by stations."""
    if 'alive' in data:
        return _alive_value(data['alive'])
    if 'is_alive' in data:
        return _alive_value(data['is_alive'])

    state = str(data.get('state') or '').strip().lower()
    if not state:
        return None
    if state in {'offline', 'disconnected', 'stopped', 'unavailable'}:
        return False
    if state in {'online', 'alive', 'ready', 'idle', 'available', 'connected',
                 'busy', 'running', 'waiting_for_operator', 'starting'}:
        return True
    return None


def _instrument_status(alive: bool | None, state: str, fresh: bool, has_timestamp: bool) -> str:
    """Keep station liveness distinct from the physical instrument's readiness."""
    if not fresh:
        return 'offline' if has_timestamp else 'unknown'
    if state == 'unavailable':
        return 'unavailable'
    if state in {'fault', 'error'}:
        return 'error'
    if alive is False:
        return 'offline'
    if alive is True:
        return 'online'
    return 'unknown'


def _sync_station_registry(db: Session) -> None:
    """Synchronise configured stations/instruments into SQLite without deleting records.

    orchestration_config.yaml is the registration source of truth. Heartbeat files
    only report liveness; they do not implicitly register arbitrary unknown IDs.
    """
    stations = _station_dirs()
    for machine_id, station in stations.items():
        if not isinstance(station, dict):
            continue
        machine_id = str(machine_id).strip()
        if not machine_id:
            continue

        machine = db.query(Machine).filter_by(machine_id=machine_id).first()
        machine_name = str(station.get('name') or machine_id.replace('-', ' ').title())
        if machine is None:
            machine = Machine(
                machine_id=machine_id,
                name=machine_name,
                description='SDL instrument station',
                location='Laboratory',
                status='unknown',
                is_online=None,
            )
            db.add(machine)
            db.flush()
        else:
            machine.name = machine_name

        configured_instruments = station.get('instruments') or []
        if isinstance(configured_instruments, dict):
            instrument_items = list(configured_instruments.items())
        else:
            instrument_items = [(item, {}) for item in configured_instruments]

        for item in instrument_items:
            if isinstance(item, tuple) and len(item) == 2:
                instrument_id, details = item
            else:
                instrument_id, details = item, {}
            if not isinstance(instrument_id, str):
                continue
            instrument_id = instrument_id.strip()
            if not instrument_id:
                continue
            details = details if isinstance(details, dict) else {}
            instrument = db.query(Instrument).filter_by(instrument_id=instrument_id).first()
            instrument_name = str(
                details.get('name') or instrument_id.replace('_', ' ').replace('-', ' ').title()
            )
            if instrument is None:
                instrument = Instrument(
                    instrument_id=instrument_id,
                    name=instrument_name,
                    instrument_type=details.get('instrument_type') or details.get('type'),
                    status='unknown',
                    machine_id=machine.id,
                )
                db.add(instrument)
            else:
                instrument.name = instrument_name
                if details.get('instrument_type') or details.get('type'):
                    instrument.instrument_type = details.get('instrument_type') or details.get('type')
                instrument.machine_id = machine.id


def _apply_heartbeat(db: Session):
    hbroot = SHARED_ROOT / HEARTBEAT_DIRECTORY
    stale = int(HEARTBEAT_STALE_SECONDS)
    now = utcnow()
    combined = _read_json(hbroot / 'heartbeat.json') or _read_json(hbroot / 'status.json') or {}
    machine_map = combined.get('machines', {}) if isinstance(combined, dict) else {}
    instrument_map = combined.get('instruments', {}) if isinstance(combined, dict) else {}

    for machine in db.query(Machine).all():
        data = (
            _read_json(hbroot / 'machines' / f'{machine.machine_id}.json')
            or _read_json(hbroot / f'{machine.machine_id}.json')
            or machine_map.get(machine.machine_id)
        )
        if not isinstance(data, dict):
            previous = _parse_dt(machine.last_heartbeat)
            if previous:
                machine.is_online = now - previous <= timedelta(seconds=stale)
                machine.status = 'online' if machine.is_online else 'offline'
            continue

        ts = _parse_dt(data.get('timestamp') or data.get('last_seen') or data.get('updated_at'))
        alive = _heartbeat_state(data, instrument=False)
        fresh = bool(ts and timedelta(0) <= now - ts <= timedelta(seconds=stale))
        machine.last_heartbeat = ts
        machine.is_online = bool(alive is True and fresh)
        machine.status = 'online' if machine.is_online else ('offline' if alive is not None or ts else 'unknown')
        if data.get('hostname'):
            machine.hostname = str(data['hostname'])

    for instrument in db.query(Instrument).all():
        if not instrument.instrument_id:
            continue
        data = (
            _read_json(hbroot / 'instruments' / f'{instrument.instrument_id}.json')
            or _read_json(hbroot / f'{instrument.instrument_id}.json')
            or instrument_map.get(instrument.instrument_id)
        )
        if not isinstance(data, dict) and instrument.machine:
            station_data = (
                _read_json(hbroot / 'machines' / f'{instrument.machine.machine_id}.json')
                or _read_json(hbroot / f'{instrument.machine.machine_id}.json')
            )
            if station_data and isinstance(station_data.get('instruments'), dict):
                data = station_data['instruments'].get(instrument.instrument_id)

        if not isinstance(data, dict):
            previous = _parse_dt(instrument.last_heartbeat)
            if previous:
                instrument.is_alive = now - previous <= timedelta(seconds=stale)
                instrument.status = 'online' if instrument.is_alive else 'offline'
            continue

        ts = _parse_dt(data.get('timestamp') or data.get('last_seen') or data.get('updated_at'))
        alive = _heartbeat_state(data, instrument=True)
        fresh = bool(ts and timedelta(0) <= now - ts <= timedelta(seconds=stale))
        instrument.last_heartbeat = ts
        instrument.is_alive = bool(alive is True and fresh)
        instrument.heartbeat_message = str(data.get('message') or '').strip() or None
        state = str(data.get('state') or '').strip().lower()

        # A fresh station heartbeat and an available instrument are separate
        # facts. Preserve the station-reported health state instead of turning
        # a live agent with an unavailable camera into an "offline" instrument.
        instrument.status = _instrument_status(alive, state, fresh, ts is not None)

def _sync_task_status(db: Session, task: Task):
    path=_status_file(task); data=_read_json(path)
    if not data or data.get('task_id') != task.task_id: return False
    if data.get('machine_id') and task.machine and data['machine_id'] != task.machine.machine_id: return False
    # Stations currently publish task lifecycle under "status"; accept both
    # "state" (legacy/future protocol) and "status" to keep the file contract compatible.
    state=str(data.get('state') or data.get('status') or '').strip().lower()
    if state not in {'pending','waiting_for_operator','running','blocked','completed','failed','cancelled'}: return False
    # A task attempt is immutable once terminal. This prevents a stale status
    # file from resurrecting an attempt after the operator has retried or skipped it.
    if task.status in {'completed', 'failed', 'cancelled'} and state != task.status:
        return False
    changed=state != task.status
    if changed:
        old=task.status; task.status=state; _event(db,task,f'{old}_to_{state}',data.get('detail') or data.get('message'))
    if state=='running' and not task.started_at: task.started_at=_parse_dt(data.get('started_at')) or utcnow()
    if state in {'completed','failed'}:
        task.completed_at=_parse_dt(data.get('completed_at')) or _parse_dt(data.get('updated_at')) or utcnow()
    outputs=data.get('output_files') or data.get('output_paths')
    if outputs is not None: task.output_files=outputs
    if data.get('error') is not None: task.error=json.dumps(data.get('error')) if not isinstance(data.get('error'),str) else data.get('error')
    return changed

def _create_next_task(db: Session, exp: Experiment):
    if exp.status != "running":
        return
    doc, steps = parse_experiment_yaml(exp.source_yaml or "")
    existing = db.query(Task).filter(Task.experiment_id == exp.id).order_by(Task.id).all()
    if exp.retry_step_index is not None:
        next_index = exp.retry_step_index
    else:
        if existing and existing[-1].status != "completed":
            return
        next_index = exp.current_step_index
    if next_index >= len(steps):
        exp.status = "completed"
        return

    step = steps[next_index]
    machine = db.query(Machine).filter_by(machine_id=step["machine_id"]).first()
    if not machine:
        machine = Machine(
            machine_id=step["machine_id"],
            name=step["machine_id"].replace("-", " ").title(),
            status="unknown",
        )
        db.add(machine)
        db.flush()

    experiment_type = str(
        step.get("experiment_type")
        or ("rgb" if str(step.get("operation") or "").lower() == "camera.capture" else step["step_id"].lower())
    )
    destination = _task_output_destination(exp, experiment_type)
    destination_path = _destination_path(destination)
    task_id = f"task-{exp.experiment_id}-{next_index + 1:03d}-{uuid.uuid4().hex[:8]}"

    instrument_id = step.get("instrument_id")
    if not instrument_id and _normal(str(step.get("step_id", ""))) == "thorlabs_camera":
        instrument_id = "THORCAM"
    if not instrument_id:
        configured = _station_dirs().get(step["machine_id"], {}).get("instruments", [])
        configured_ids = list(configured.keys()) if isinstance(configured, dict) else list(configured)
        matching = [
            value for value in configured_ids
            if _normal(str(value)) == _normal(str(step.get("step_id", "")))
        ]
        if not matching:
            matching = [
                value for value in configured_ids
                if _normal(str(value)) == _normal(str(step.get("operation", "")))
            ]
        if len(matching) == 1:
            instrument_id = matching[0]
        elif len(configured_ids) == 1:
            instrument_id = configured_ids[0]

    # Check instrument reservation before creating either a normal task or an
    # output-conflict decision. The conflict task itself then reserves the
    # physical instrument while the operator decides what to do.
    if not _instrument_is_available(db, instrument_id, machine.id):
        return

    parameters = dict(step.get("parameters") or {})
    if str(step.get("operation") or "").lower() != "camera.capture":
        parameters.setdefault("output_path", destination)

    output_exists = destination_path.exists()
    task = Task(
        task_id=task_id,
        step_id=step["step_id"],
        name=step["name"],
        task_type=step["operation"],
        operation=step["operation"],
        parameters=parameters,
        destination=destination,
        status="waiting_for_operator" if output_exists else "pending",
        error=f"{OUTPUT_CONFLICT_PREFIX}{destination_path}" if output_exists else None,
        machine_id=machine.id,
        instrument_id=instrument_id,
        experiment_id=exp.id,
    )
    db.add(task)
    db.flush()
    exp.current_step_index = max(exp.current_step_index, next_index + 1)
    exp.retry_step_index = None

    if output_exists:
        message = f"Output directory already exists: {destination_path}"
        _event(db, task, "output_conflict", message)
        exp.status = "needs_attention"
        if exp.campaign is not None:
            exp.campaign.status = "needs_attention"
            exp.campaign.current_experiment_id = exp.experiment_id
        return

    _publish_task_instruction(db, exp, task)

def _refresh_demo_heartbeats():
    if not load_config().get('settings', {}).get('demo_mode_enabled', False): return
    now=utcnow().isoformat(); hb=SHARED_ROOT / HEARTBEAT_DIRECTORY
    _atomic_json(hb/'machines'/'DEMO-PC.json', {'timestamp': now, 'alive': True})
    for instrument_id in ('DEMO-INSTRUMENT', 'DEMO-INSTRUMENT-A', 'DEMO-INSTRUMENT-B'):
        _atomic_json(
            hb/'instruments'/f'{instrument_id}.json',
            {'timestamp': now, 'alive': True},
        )

def _select_campaign_current(campaign: Campaign, ordered: list[Experiment]):
    """Keep the legacy current-experiment pointer useful with multiple active experiments.

    A failed experiment takes priority so the existing campaign failure panel and
    retry/skip actions continue to refer to the experiment needing operator input.
    Otherwise, point to the earliest unfinished experiment.
    """
    current = next((exp for exp in ordered if exp.status == 'needs_attention'), None)
    if current is None:
        current = next(
            (exp for exp in ordered if exp.status not in ('completed', 'skipped', 'stopped', 'aborted')),
            None,
        )
    campaign.current_experiment_id = current.experiment_id if current else None
    return current


def _campaign_failed_experiment(db: Session, ordered: list[Experiment]):
    """Return and mark the first experiment whose latest task needs intervention."""
    for exp in ordered:
        if exp.status == 'needs_attention':
            return exp
        if exp.status not in ('running', 'paused') or exp.retry_step_index is not None:
            continue
        latest = (
            db.query(Task)
            .filter(Task.experiment_id == exp.id)
            .order_by(Task.id.desc())
            .first()
        )
        if latest and latest.status in ('failed', 'blocked', 'cancelled'):
            exp.status = 'needs_attention'
            return exp
    return None


def orchestration_tick():
    _refresh_demo_heartbeats()
    db=SessionLocal()
    try:
        _sync_station_registry(db)
        _apply_heartbeat(db)
        tasks=db.query(Task).all()
        for task in tasks:
            _sync_task_status(db, task)

        # SessionLocal uses autoflush=False. Persist synchronized terminal task
        # states to the transaction before checking instrument reservations,
        # otherwise SQL reservation queries still see the previous active state.
        db.flush()

        campaigns = db.query(Campaign).filter(Campaign.status.in_(['running', 'paused'])).all()
        campaign_experiment_ids = set()
        for campaign in campaigns:
            ordered = (
                db.query(Experiment)
                .filter(Experiment.campaign_id == campaign.id)
                .order_by(Experiment.campaign_order)
                .all()
            )
            campaign_experiment_ids.update(item.id for item in ordered)

            # A paused campaign continues monitoring already-issued station tasks,
            # but never issues the next workflow step.
            if campaign.status == 'paused':
                failed = _campaign_failed_experiment(db, ordered)
                if failed is not None:
                    campaign.status = 'needs_attention'
                _select_campaign_current(campaign, ordered)
                continue

            # Preserve the campaign's conservative failure policy: detect a task
            # failure before issuing any new work for any experiment in this campaign.
            failed = _campaign_failed_experiment(db, ordered)
            if failed is not None:
                campaign.status = 'needs_attention'
                campaign.current_experiment_id = failed.experiment_id
                continue

            # Each experiment advances independently but sequentially. The shared
            # instrument reservation guard decides which next steps can be issued.
            for exp in ordered:
                if exp.status in ('queued', 'ready', 'planned'):
                    exp.status = 'running'
                if exp.status == 'running':
                    _create_next_task(db, exp)
                # A conflict discovered during this tick is an operator gate for
                # the whole campaign. Do not issue later experiment tasks in this tick.
                if campaign.status == 'needs_attention':
                    break

            if all(exp.status in ('completed', 'skipped', 'stopped', 'aborted') for exp in ordered):
                campaign.status = 'completed'
                campaign.current_experiment_id = None
            else:
                _select_campaign_current(campaign, ordered)

        for exp in db.query(Experiment).all():
            if exp.campaign_id is not None or exp.id in campaign_experiment_ids:
                continue
            if exp.status == 'running':
                exp_tasks = db.query(Task).filter(Task.experiment_id == exp.id).order_by(Task.id).all()
                latest = exp_tasks[-1] if exp_tasks else None
                if latest and latest.status in ('failed', 'blocked', 'cancelled') and exp.retry_step_index is None:
                    exp.status = 'needs_attention'
                else:
                    _create_next_task(db, exp)
        db.commit()
        _update_all_experiment_progress(db)
    except Exception:
        db.rollback(); raise
    finally:
        db.close()

def start_monitor():
    import asyncio, logging
    async def runner():
        while True:
            try: await asyncio.to_thread(orchestration_tick)
            except Exception: logging.exception('Orchestration/heartbeat polling cycle failed')
            await asyncio.sleep(MONITOR_INTERVAL_SECONDS)
    return runner()
