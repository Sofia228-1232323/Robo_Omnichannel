from sqlalchemy import Column, Integer, ForeignKey, CheckConstraint
from sqlalchemy.sql import func
from app.database.db import Base

class ChatBinding(Base):
    __tablename__ = "chat_bindings"
    
    chat_id = Column(Integer, primary_key=True)
    organization_id = Column(Integer, ForeignKey('organizations.id'), nullable=True)
    object_id = Column(Integer, ForeignKey('objects.id'), nullable=True)
    
    # Проверка: хотя бы одно из полей должно быть заполнено
    __table_args__ = (
        CheckConstraint('organization_id IS NOT NULL OR object_id IS NOT NULL', name='check_binding_exists'),
    )