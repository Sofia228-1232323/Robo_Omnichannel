import os
from dataclasses import dataclass, field
from dotenv import load_dotenv

# Эта строка говорит: "Прочитай файл .env и загрузи переменные в память"
load_dotenv()

@dataclass
class Config:
    # Читаем токен бота
    BOT_TOKEN: str = os.getenv("BOT_TOKEN")
    
    # ID для уведомлений об ошибках
    ADMIN_ID: int = int(os.getenv("ADMIN_ID", 0))

    # Список ID администраторов (заполняется в __post_init__)
    ADMIN_IDS: list = field(default_factory=list)

    # Прокси
    PROXY_URL: str = os.getenv("PROXY_URL", "")

    # Зеркало Telegram Bot API (если пусто - используется api.telegram.org)
    TELEGRAM_API_URL: str = os.getenv("TELEGRAM_API_URL", "")

    # Заглушки для HelpDesk
    HELPDESK_API_URL: str = os.getenv("HELPDESK_API_URL", "")
    HELPDESK_API_KEY: str = os.getenv("HELPDESK_API_KEY", "")

    # Путь к SQLite файлу базы данных
    SQLITE_PATH: str = os.getenv("SQLITE_PATH", "bot.db")

    # Этот метод автоматически вызывается сразу после создания объекта Config
    def __post_init__(self):
        # Парсим строку из .env и превращаем её в список чисел
        ids_str = os.getenv("ADMIN_IDS", "")
        self.ADMIN_IDS = [int(x.strip()) for x in ids_str.split(",") if x.strip()]

    # Вычисляемое свойство для строки подключения к БД
    @property
    def database_url(self) -> str:
        """Возвращает строку подключения к SQLite"""
        return f"sqlite+aiosqlite:///{self.SQLITE_PATH}"

# Создаем один глобальный объект config, который мы будем импортировать во всем проекте
config = Config()