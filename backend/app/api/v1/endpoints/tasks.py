from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session, joinedload
from app.database.session import get_db
from app.models import Task
router=APIRouter()
@router.get('')
def list_tasks(db:Session=Depends(get_db)):
    rows=db.query(Task).options(joinedload(Task.machine),joinedload(Task.experiment)).order_by(Task.id.desc()).all()
    return [{'id':t.id,'task_id':t.task_id,'experiment_id':t.experiment.experiment_id if t.experiment else None,'step_id':t.step_id,'name':t.name,'operation':t.operation or t.task_type,'status':t.status,'machine_id':t.machine.machine_id if t.machine else None,'machine_name':t.machine.name if t.machine else None,'instrument_id':t.instrument_id,'destination':t.destination,'output_files':t.output_files,'error':t.error,'created_at':t.created_at.isoformat() if t.created_at else None} for t in rows]
