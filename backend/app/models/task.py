from sqlalchemy import Column, Integer, String, Text, DateTime, ForeignKey, func, JSON
from sqlalchemy.orm import relationship
from app.database.session import Base

class Task(Base):
    __tablename__ = "tasks"
    id = Column(Integer, primary_key=True, index=True)
    task_id = Column(String(120), unique=True, nullable=True, index=True)
    step_id = Column(String(120), nullable=True)
    name = Column(String(200), nullable=False)
    task_type = Column(String(100), nullable=True)
    status = Column(String(30), nullable=False, default="queued")
    machine_id = Column(Integer, ForeignKey("machines.id"), nullable=True)
    # Logical process identity, distinct from the physical computer identity.
    station_id = Column(String(100), nullable=True, index=True)
    # Legacy compatibility column. New tasks mirror station_id here; it is not
    # an independent instrument identity and is not part of the file protocol.
    instrument_id = Column(String(100), nullable=True, index=True)
    experiment_id = Column(Integer, ForeignKey("experiments.id"), nullable=True)
    operation = Column(String(120), nullable=True)
    parameters = Column(JSON, nullable=True)
    destination = Column(Text, nullable=True)
    output_files = Column(JSON, nullable=True)
    error = Column(Text, nullable=True)
    started_at = Column(DateTime(timezone=True), nullable=True)
    completed_at = Column(DateTime(timezone=True), nullable=True)
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    machine = relationship("Machine")
    experiment = relationship("Experiment")

class TaskEvent(Base):
    __tablename__ = "task_events"
    id = Column(Integer, primary_key=True, index=True)
    task_id = Column(Integer, ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False)
    event_type = Column(String(100), nullable=False)
    message = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
