from sqlalchemy import Boolean, Column, DateTime, Integer, String, Text, func
from sqlalchemy.orm import relationship
from app.database.session import Base

class Machine(Base):
    __tablename__ = "machines"
    id = Column(Integer, primary_key=True, index=True)
    machine_id = Column(String(100), unique=True, nullable=False, index=True)
    name = Column(String(200), nullable=False)
    hostname = Column(String(200), nullable=True)
    description = Column(Text, nullable=True)
    location = Column(String(200), nullable=True)
    status = Column(String(30), nullable=False, default="unknown")
    is_online = Column(Boolean, nullable=True, default=None)
    last_heartbeat = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())
    instruments = relationship("Instrument", back_populates="machine", cascade="all, delete-orphan")
