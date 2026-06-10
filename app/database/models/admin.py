from sqlalchemy import Column, Integer, String
from app.database.db import Base

class Admin(Base):
    __tablename__ = "admins"
    telegram_id = Column(Integer, primary_key=True)
    username = Column(String, nullable=True)