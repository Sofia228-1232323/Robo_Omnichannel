from sqlalchemy import Column, Integer, CheckConstraint
from app.database.db import Base

class ChatBinding(Base):
    __tablename__ = "chat_bindings"
    
    chat_id = Column(Integer, primary_key=True)
    
    # 🔥 ТЕПЕРЬ ХРАНИМ ID ИЗ HELPDESK 🔥
    helpdesk_organization_id = Column(Integer, nullable=True)
    helpdesk_facility_id = Column(Integer, nullable=True)
    
    # Проверка: хотя бы одно из полей должно быть заполнено
    __table_args__ = (
        CheckConstraint('helpdesk_organization_id IS NOT NULL OR helpdesk_facility_id IS NOT NULL', name='check_binding_exists'),
    )