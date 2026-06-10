import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.filters import CommandStart, Command
from aiogram.types import Message, BotCommand
from aiogram.client.session.aiohttp import AiohttpSession

from app.config import config
from app.database.db import create_db_and_tables
from app.database.models import User
from app.database.db import async_session_factory
from app.utils.logger import setup_logger
from app.bot.middlewares.admin_middleware import AdminMiddleware

# Импорты роутеров
from app.bot.handlers.group_handler import router as group_router
from app.bot.handlers.admin import router as admin_router

logger = setup_logger()
dp = Dispatcher()

# Подключаем middleware
dp.message.middleware(AdminMiddleware())
dp.callback_query.middleware(AdminMiddleware())

# Обработчик команды /start (только для личных сообщений)
@dp.message(CommandStart())
async def cmd_start(message: Message):
    async with async_session_factory() as session:
        result = await session.execute(
            User.__table__.select().where(User.id == message.from_user.id)
        )
        existing_user = result.fetchone()

        if not existing_user:
            new_user = User(
                id=message.from_user.id,
                username=message.from_user.username,
                full_name=message.from_user.full_name or "Неизвестный пользователь"
            )
            session.add(new_user)
            await session.commit()
            logger.info(f"Новый пользователь: {message.from_user.full_name} (ID: {message.from_user.id})")
    
    # Простой текст для всех пользователей
    await message.answer(
        f"Здравствуйте, {message.from_user.full_name}!\n\n"
        f"Я бот технической поддержки Robo_Omnichannel.\n\n",
        parse_mode="HTML"
    )

# Обработчик команды /help
@dp.message(Command("help"))
async def cmd_help(message: Message):
    await message.answer(
        "<b>Помощь по боту Robo Support</b>\n\n"
        "<b>Для пользователей:</b>\n"
        "В группе напиши: #проблема + описание неисправности\n"
        "Пример: #проблема Робот не едет и мигает красным\n\n",
        parse_mode="HTML"
    )

async def main():
    logger.info("=== ЗАПУСК БОТА ===")
    
    if config.PROXY_URL:
        logger.info(f" Подключение через прокси: {config.PROXY_URL}")
        proxy_session = AiohttpSession(proxy=config.PROXY_URL)
        bot = Bot(token=config.BOT_TOKEN, session=proxy_session)
    else:
        logger.info(" Подключение напрямую (без прокси)")
        bot = Bot(token=config.BOT_TOKEN)
    
    # 🔥 НАСТРОЙКА КОМАНД ДЛЯ РАЗНЫХ ГРУПП ПОЛЬЗОВАТЕЛЕЙ 🔥
    
    # Команды для обычных пользователей (видят все)
    await bot.set_my_commands([
        BotCommand(command="start", description="Главное меню"),
        BotCommand(command="help", description="Помощь"),
    ])
    
    # Команды для администраторов (видят только они)
    from aiogram.types import BotCommandScopeChat
    # Команды для администраторов
    await bot.set_my_commands(
        [
            BotCommand(command="menu", description="Главное меню"),
            BotCommand(command="start", description="Перезапустить бота"),
            BotCommand(command="help", description="Помощь"),
            BotCommand(command="attach", description="Привязать чат"),
            BotCommand(command="unbind", description="Отвязать чат"),
            BotCommand(command="chat_info", description="Информация о чате"),
            BotCommand(command="objects", description="Список объектов"),
            BotCommand(command="stats", description="Статистика"),
            BotCommand(command="logs", description="Логи системы"),
            BotCommand(command="add_org", description="Добавить организацию"),
            BotCommand(command="add_object", description="Добавить объект"),
            BotCommand(command="add_robot", description="Добавить робота"),
        ],
        scope=BotCommandScopeChat(chat_id=config.ADMIN_ID)
    )
    
    logger.info("Команды меню настроены")
    
    await create_db_and_tables()
    logger.info("База данных проверена и обновлена.")

    # Регистрируем роутеры (admin_router ПЕРЕД group_router!)
    dp.include_router(admin_router)
    dp.include_router(group_router)

    try:
        await dp.start_polling(bot)
    except Exception as e:
        logger.critical(f"Бот аварийно остановлен: {e}")
    finally:
        await bot.session.close()
        logger.info("=== БОТ ОСТАНОВЛЕН ===")

if __name__ == "__main__":
    asyncio.run(main())