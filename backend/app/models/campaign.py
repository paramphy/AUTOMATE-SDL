from sqlalchemy import Column, Integer, String, Text, DateTime, func
from sqlalchemy.orm import relationship
from app.database.session import Base

class Campaign(Base):
    __tablename__ = "campaigns"
    id = Column(Integer, primary_key=True, index=True)
    campaign_id = Column(String(100), unique=True, nullable=False, index=True)
    # campaign_id identifies one execution; source_campaign_id links reruns to the source Campaign Manager campaign.
    source_campaign_id = Column(String(100), nullable=True, index=True)
    run_number = Column(Integer, nullable=False, default=1, server_default="1")
    name = Column(String(200), nullable=False)
    description = Column(Text, nullable=True)
    yaml_path = Column(Text, nullable=True)
    status = Column(String(30), nullable=False, default="imported")
    owner = Column(String(100), nullable=True)
    execution_order = Column(Text, nullable=True)
    current_experiment_id = Column(String(140), nullable=True)
    failure_policy = Column(String(30), nullable=False, default="pause")
    stop_reason = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    experiments = relationship("Experiment", backref="campaign", order_by="Experiment.campaign_order")
