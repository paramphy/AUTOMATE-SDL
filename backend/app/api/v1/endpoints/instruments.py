from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session, joinedload
from app.database.session import get_db
from app.models.instrument import Instrument
router=APIRouter()
@router.get("")
def list_instruments(db:Session=Depends(get_db)):
    rows=db.query(Instrument).options(joinedload(Instrument.machine)).order_by(Instrument.id).all()
    return [{"id":i.id,"instrument_id":i.instrument_id,"name":i.name,"instrument_type":i.instrument_type,"type":i.instrument_type,"description":i.description,"status":i.status,"is_alive":i.is_alive,"last_heartbeat":i.last_heartbeat.isoformat() if i.last_heartbeat else None,"heartbeat_message":i.heartbeat_message,"machine_id":i.machine_id,"machine_name":i.machine.name if i.machine else None,"machine":{"id":i.machine.id,"name":i.machine.name} if i.machine else None} for i in rows]
