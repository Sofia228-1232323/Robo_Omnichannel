from sqlalchemy import Column, Integer, String, ForeignKey
from app.database.db import Base

class Robot(Base):
    __tablename__ = "robots"
    id = Column(Integer, primary_key=True, autoincrement=True)
    model = Column(String, nullable=False)
    serial_number = Column(String, unique=True, nullable=False)
    object_id = Column(Integer, ForeignKey('objects.id'), nullable=False)