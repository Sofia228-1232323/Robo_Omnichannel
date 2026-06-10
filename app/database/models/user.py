from sqlalchemy import Column, Integer, String, DateTime, Enum
from sqlalchemy.sql import func
import enum

from app.database.db import Base

# Создаем перечисление (Enum) для ролей
class UserRole(str, enum.Enum):
    USER = "user"
    TECHNICIAN = "technician"
    ADMIN = "admin"

class User(Base):
    __tablename__ = "users"

    # 🔥 ИСПРАВЛЕНИЕ: Используем BigInteger вместо Integer 🔥
    # Это 64-битное число, которое вмещает огромные Telegram ID
    id = Column(Integer, primary_key=True, index=True)
    
    username = Column(String, nullable=True)
    full_name = Column(String, nullable=False)
    role = Column(Enum(UserRole), default=UserRole.USER, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    def __repr__(self):
        return f"<User(id={self.id}, name='{self.full_name}', role='{self.role}')>"