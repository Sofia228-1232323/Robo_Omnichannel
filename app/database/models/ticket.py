from sqlalchemy import Column, Integer, String, DateTime, Enum, Text, ForeignKey, Boolean
from sqlalchemy.sql import func
import enum

from app.database.db import Base

class TicketStatus(str, enum.Enum):
    NEW = "Новая"
    ASSIGNED = "Назначена"
    ACCEPTED = "Принята"
    IN_PROGRESS = "В работе"
    PAUSED = "Приостановлена"
    RESOLVED = "Решена"
    CLOSED = "Закрыта"
    CANCELLED = "Отменена"

class Priority(str, enum.Enum):
    LOW = "Низкий"
    MEDIUM = "Средний"
    HIGH = "Высокий"
    CRITICAL = "Критический"

class Ticket(Base):
    __tablename__ = "tickets"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    
    # 🔥 НОВОЕ ПОЛЕ: ID заявки во внешней системе (HelpDesk) 🔥
    external_ticket_id = Column(String, nullable=True)  # Например: "T-847"
    
    chat_id = Column(Integer, nullable=False, index=True)
    object_id = Column(Integer, ForeignKey('objects.id'), nullable=True)
    
    organization = Column(String, nullable=False)
    address = Column(String, nullable=False)
    
    robot_model = Column(String, nullable=True)
    serial_number = Column(String, nullable=True)
    
    # 🔥 НОВОЕ ПОЛЕ: Флаг необходимости уточнения робота 🔥
    need_robot_clarification = Column(Boolean, default=False, nullable=False)
    
    problem_type = Column(String, nullable=True)
    description = Column(Text, nullable=False)
    photo_file_id = Column(String, nullable=True)
    
    user_id = Column(Integer, nullable=True)
    username = Column(String, nullable=True)
    
    priority = Column(
        Enum(Priority, values_callable=lambda x: [e.value for e in x]), 
        default=Priority.CRITICAL, 
        nullable=False
    )
    
    status = Column(
        Enum(TicketStatus, values_callable=lambda x: [e.value for e in x]), 
        default=TicketStatus.NEW, 
        nullable=False
    )

    def __repr__(self):
        return f"<Ticket(id={self.id}, chat_id={self.chat_id}, status='{self.status}')>"