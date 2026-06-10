import logging
from logging.handlers import RotatingFileHandler
import os

def setup_logger():
    """Настраивает логирование: вывод в консоль и запись в файл с ротацией"""
    
    # Создаем папку logs, если её нет
    log_dir = "logs"
    if not os.path.exists(log_dir):
        os.makedirs(log_dir)

    # Получаем корневой логгер нашего приложения
    logger = logging.getLogger("robo_support_bot")
    logger.setLevel(logging.INFO)

    # 1. Обработчик для файла (максимум 5 МБ, храним 10 старых файлов)
    file_handler = RotatingFileHandler(
        f"{log_dir}/bot.log", 
        maxBytes=5 * 1024 * 1024, 
        backupCount=10, 
        encoding="utf-8"
    )
    file_handler.setLevel(logging.INFO)

    # 2. Обработчик для консоли (чтобы видеть логи в VS Code)
    console_handler = logging.StreamHandler()
    console_handler.setLevel(logging.INFO)

    # Формат сообщений
    formatter = logging.Formatter(
        "%(asctime)s - %(name)s - %(levelname)s - %(message)s"
    )
    file_handler.setFormatter(formatter)
    console_handler.setFormatter(formatter)

    # Добавляем обработчики к логгеру
    logger.addHandler(file_handler)
    logger.addHandler(console_handler)

    return logger