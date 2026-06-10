from sqlalchemy import Column, Integer, String, DateTime, Text
from sqlalchemy.sql import func
from app.database.db import Base

class Log(Base):
    __tablename__ = "logs"
    id = Column(Integer, primary_key=True, autoincrement=True)
    timestamp = Column(DateTime(timezone=True), server_default=func.now())
    action_type = Column(String, nullable=False) # 'create_ticket', 'attach_chat', 'error'
    user_id = Column(Integer, nullable=True)
    chat_id = Column(Integer, nullable=True)
    details = Column(Text, nullable=True) # JSON или текст с деталями