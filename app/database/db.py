from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from typing import AsyncGenerator
from sqlalchemy.orm import sessionmaker, declarative_base

from app.config import config

# 1. ДВИЖОК (Engine)
# Это "мост" между Python и SQLite.
# echo=False означает, что мы не хотим видеть все SQL-запросы в консоли.
# Для SQLite важна настройка check_same_thread=False для асинхронной работы
engine = create_async_engine(
    config.database_url,
    echo=False,
    future=True,
    connect_args={"check_same_thread": False}
)

# 2. ФАБРИКА СЕССИЙ (Sessionmaker)
# Сессия - это наш "сеанс связи" с базой данных. Через неё мы добавляем, меняем или читаем данные.
# expire_on_commit=False очень важен для асинхронной работы, чтобы данные не "пропадали" после сохранения.
async_session_factory = sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False
)

# 3. БАЗОВЫЙ КЛАСС (Base)
# Это фундамент. Все наши будущие таблицы (модели) будут наследоваться от этого класса.
Base = declarative_base()

# 4. ФУНКЦИЯ ДЛЯ ПОЛУЧЕНИЯ СЕССИИ
# Мы будем использовать её в обработчиках сообщений, чтобы безопасно работать с БД.
async def get_db() -> AsyncGenerator[AsyncSession, None]:
    async with async_session_factory() as session:
        yield session

# 5. ФУНКЦИЯ СОЗДАНИЯ ТАБЛИЦ
# Она проверит базу данных и создаст все таблицы, которые мы опишем в моделях, если их там еще нет.
async def create_db_and_tables():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)