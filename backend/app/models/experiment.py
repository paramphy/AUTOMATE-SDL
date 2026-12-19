from sqlalchemy import Column, Integer, String, Text, DateTime, ForeignKey, func
from app.database.session import Base

class Experiment(Base):
    __tablename__ = "experiments"
    id = Column(Integer, primary_key=True, index=True)
    experiment_id = Column(String(100), unique=True, nullable=False, index=True)
    name = Column(String(200), nullable=False)
    campaign_id = Column(Integer, ForeignKey("campaigns.id"), nullable=True)
    status = Column(String(30), nullable=False, default="planned")
    data_path = Column(Text, nullable=True)
    source_yaml = Column(Text, nullable=True)
    control_command = Column(String(30), nullable=False, default="run")
    current_step_index = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
