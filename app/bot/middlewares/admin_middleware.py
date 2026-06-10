from typing import Callable, Dict, Any, Awaitable
from aiogram import BaseMiddleware
from aiogram.types import TelegramObject, Message, CallbackQuery

from app.config import config

class AdminMiddleware(BaseMiddleware):
    """
    Middleware, который автоматически добавляет флаг is_admin 
    в данные обработчика, если ID пользователя есть в списке ADMIN_IDS.
    """
    async def __call__(
        self,
        handler: Callable[[TelegramObject, Dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: Dict[str, Any]
    ) -> Any:
        # Получаем пользователя из Message (текст) или CallbackQuery (кнопки)
        user = None
        if isinstance(event, Message):
            user = event.from_user
        elif isinstance(event, CallbackQuery):
            user = event.from_user
        
        # Проверяем, есть ли ID пользователя в списке админов
        if user:
            data["is_admin"] = user.id in config.ADMIN_IDS
        else:
            data["is_admin"] = False
        
        # Передаем управление дальше обработчику
        return await handler(event, data)