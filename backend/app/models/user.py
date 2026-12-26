from sqlalchemy import Column, Integer, String, Boolean, DateTime, func
from app.database.session import Base

class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True, index=True)
    username = Column(String(100), unique=True, nullable=False)
    display_name = Column(String(200), nullable=True)
    email = Column(String(255), unique=True, nullable=True)
    role = Column(String(30), nullable=False, default="researcher")
    password_hash = Column(String(255), nullable=True)
    is_active = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
