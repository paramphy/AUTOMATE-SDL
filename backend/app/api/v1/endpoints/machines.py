from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from app.database.session import get_db
from app.models.machine import Machine
from app.schemas.machine import MachineCreate
router = APIRouter()
@router.get("")
def list_machines(db: Session = Depends(get_db)):
    rows=db.query(Machine).order_by(Machine.id).all()
    return [{"id":m.id,"machine_id":m.machine_id,"name":m.name,"hostname":m.hostname,"description":m.description,"location":m.location,"status":m.status,"is_online":m.is_online,"last_heartbeat":m.last_heartbeat.isoformat() if m.last_heartbeat else None,"instruments":[{"id":i.id,"instrument_id":i.instrument_id,"name":i.name,"status":i.status,"is_alive":i.is_alive,"last_heartbeat":i.last_heartbeat.isoformat() if i.last_heartbeat else None} for i in m.instruments]} for m in rows]
@router.post("",status_code=status.HTTP_201_CREATED)
def create_machine(payload:MachineCreate,db:Session=Depends(get_db)):
    if db.query(Machine).filter(Machine.machine_id==payload.machine_id).first(): raise HTTPException(409,"Machine ID already exists")
    machine=Machine(**payload.model_dump());db.add(machine);db.commit();db.refresh(machine)
    return {"id":machine.id,"machine_id":machine.machine_id,"name":machine.name,"hostname":machine.hostname,"description":machine.description,"location":machine.location,"status":machine.status,"is_online":machine.is_online}
