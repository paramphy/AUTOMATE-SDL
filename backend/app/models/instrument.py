from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Integer, String, Text, func
from sqlalchemy.orm import relationship
from app.database.session import Base

class Instrument(Base):
    __tablename__ = "instruments"
    id = Column(Integer, primary_key=True, index=True)
    instrument_id = Column(String(100), unique=True, nullable=True, index=True)
    name = Column(String(200), nullable=False)
    instrument_type = Column(String(100), nullable=True)
    description = Column(Text, nullable=True)
    status = Column(String(30), nullable=False, default="unknown")
    is_alive = Column(Boolean, nullable=True, default=None)
    last_heartbeat = Column(DateTime(timezone=True), nullable=True)
    heartbeat_message = Column(Text, nullable=True)
    machine_id = Column(Integer, ForeignKey("machines.id", ondelete="CASCADE"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    machine = relationship("Machine", back_populates="instruments")
