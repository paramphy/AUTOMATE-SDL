from pydantic import BaseModel, ConfigDict
from typing import Optional

class MachineCreate(BaseModel):
    machine_id: str
    name: str
    hostname: Optional[str] = None
    description: Optional[str] = None
    location: Optional[str] = None

class MachineRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    machine_id: str
    name: str
    hostname: Optional[str] = None
    description: Optional[str] = None
    location: Optional[str] = None
    status: str
    is_online: Optional[bool] = None
