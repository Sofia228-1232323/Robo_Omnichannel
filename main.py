import asyncio
import logging
import os

from aiogram import Bot, Dispatcher
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.client.telegram import TelegramAPIServer
from aiogram.filters import CommandStart, Command
from aiogram.types import Message, BotCommand
from aiohttp import web

from app.config import config
from app.database.db import create_db_and_tables

from app.database.db import async_session_factory
from app.utils.logger import setup_logger
from app.bot.middlewares.admin_middleware import AdminMiddleware

# Импорты роутеров
from app.bot.handlers.group_handler import router as group_router
from app.bot.handlers.admin import router as admin_router

from app.helpdesk.client import helpdesk_client

logger = setup_logger()
dp = Dispatcher()

# Подключаем middleware
dp.message.middleware(AdminMiddleware())
dp.callback_query.middleware(AdminMiddleware())


# Обработчик команды /start (только для личных сообщений)
@dp.message(CommandStart())
async def cmd_start(message: Message):
    await message.answer(
        f"Здравствуйте, {message.from_user.full_name}!\n\n"
        f"Я бот технической поддержки Robo_Omnichannel.\n\n",
        parse_mode="HTML"
    )


# Обработчик команды /help
@dp.message(Command("help"))
async def cmd_help(message: Message):
    await message.answer(
        "<b>Помощь по боту Robo_Omnichannel</b>\n\n"
        "<b>Для пользователей:</b>\n"
        "В группе напиши: #проблема + описание неисправности\n"
        "Пример: #проблема Робот не едет и мигает красным\n\n",
        parse_mode="HTML"
    )


# 🔥 НОВОЕ: Health-check endpoint для Render
async def health_check(request):
    """Health-check endpoint для Render (чтобы бот не засыпал)"""
    return web.Response(text="OK")


async def start_health_check_server():
    """Запускает HTTP-сервер для health-check"""
    app = web.Application()
    app.router.add_get('/health', health_check)
    
    # Render даёт порт через переменную окружения PORT
    port = int(os.environ.get('PORT', 10000))
    
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, '0.0.0.0', port)
    await site.start()
    logger.info(f"Health-check сервер запущен на порту {port}")

async def main():
    logger.info("=== ЗАПУСК БОТА ===")
    
    await start_health_check_server()

    # 🔥 Создаём бота ОДИН РАЗ, используя SOCKS-прокси
    if config.PROXY_URL:
        logger.info(f"Подключение через SOCKS прокси: {config.PROXY_URL}")
        proxy_session = AiohttpSession(proxy=config.PROXY_URL)
        bot = Bot(token=config.BOT_TOKEN, session=proxy_session)
    else:
        logger.info("Подключение напрямую к api.telegram.org")
        bot = Bot(token=config.BOT_TOKEN)

    # 🔥 НАСТРОЙКА КОМАНД
    try:
        # Команды для обычных пользователей
        await bot.set_my_commands([
            BotCommand(command="start", description="Главное меню"),
            BotCommand(command="help", description="Помощь"),
        ])
        
        # Команды для администраторов
        from aiogram.types import BotCommandScopeChat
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
                BotCommand(command="tickets", description="📋 Заявки из Helpdesk"),
                BotCommand(command="ticket", description="📄 Детали заявки (пример: /ticket T-013)"),
            ],
            scope=BotCommandScopeChat(chat_id=config.ADMIN_ID)
        )
        
        logger.info("Команды меню настроены")
    except Exception as e:
        logger.warning(f"Не удалось установить команды бота: {e}")
        logger.warning("Бот продолжит работу, команды можно настроить позже")
    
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
        # ✅ Закрываем сессию Helpdesk API
        await helpdesk_client.close()
        # Закрываем сессию Telegram бота
        await bot.session.close()
        logger.info("=== БОТ ОСТАНОВЛЕН ===")


if __name__ == "__main__":
    asyncio.run(main())