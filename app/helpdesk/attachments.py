import aiohttp
import logging
from app.config import config

logger = logging.getLogger("robo_support_bot")


async def upload_photo_to_helpdesk(ticket_id: int, photo_bytes: bytes, filename: str = "photo.jpg", content_type: str = "image/jpeg") -> dict | None:
    """
    Загружает фото в Helpdesk и прикрепляет к заявке
    
    Workflow:
    1. Получаем presigned URL от Helpdesk
    2. Загружаем файл на S3 через presigned URL
    3. Создаём attachment к заявке
    
    Args:
        ticket_id: ID заявки в Helpdesk
        photo_bytes: Байты фотографии
        filename: Имя файла
        content_type: MIME тип файла
    
    Returns:
        dict: Информация об attachment или None при ошибке
    """
    try:
        headers = {"Authorization": f"Token {config.HELPDESK_API_KEY}"}
        file_size = len(photo_bytes)
        
        # 🔥 Шаг 1: Получаем presigned URL
        logger.info(f"Шаг 1: Получаем presigned URL для файла {filename} ({file_size} байт)")
        
        presign_payload = {
            "filename": filename,
            "content_type": content_type,
            "size": file_size,
            "context": "ticket"
        }
        
        async with aiohttp.ClientSession() as session:
            async with session.post(
                f"{config.HELPDESK_API_URL.rstrip('/')}/api/v1/uploads/presign/",
                json=presign_payload,
                headers=headers
            ) as response:
                if response.status not in [200, 201]:
                    error_text = await response.text()
                    logger.error(f"❌ Ошибка получения presigned URL: {response.status} - {error_text}")
                    return None
                
                presign_data = await response.json()
                presigned_url = presign_data.get("presigned_url")
                file_url = presign_data.get("file_url")
                
                if not presigned_url or not file_url:
                    logger.error(f"❌ Не получен presigned_url или file_url")
                    return None
                
                logger.info(f"✅ Presigned URL получен: {file_url}")
                
                # 🔥 Шаг 2: Загружаем файл на S3
                logger.info(f"Шаг 2: Загружаем файл на S3...")
                
                async with session.put(
                    presigned_url,
                    data=photo_bytes,
                    headers={"Content-Type": content_type}
                ) as s3_response:
                    if s3_response.status not in [200, 201, 204]:
                        error_text = await s3_response.text()
                        logger.error(f"❌ Ошибка загрузки на S3: {s3_response.status} - {error_text}")
                        return None
                    
                    logger.info(f"✅ Файл загружен на S3 (status: {s3_response.status})")
                
                # 🔥 Шаг 3: Создаём attachment к заявке
                logger.info(f"Шаг 3: Создаём attachment к заявке {ticket_id}...")
                
                attachment_payload = {
                    "file_url": file_url,
                    "file_name": filename,
                    "file_type": content_type,
                    "file_size": file_size
                }
                
                async with session.post(
                    f"{config.HELPDESK_API_URL.rstrip('/')}/api/v1/tickets/{ticket_id}/attachments/",
                    json=attachment_payload,
                    headers=headers
                ) as attachment_response:
                    if attachment_response.status not in [200, 201]:
                        error_text = await attachment_response.text()
                        logger.error(f"❌ Ошибка создания attachment: {attachment_response.status} - {error_text}")
                        return None
                    
                    attachment_data = await attachment_response.json()
                    logger.info(f"✅ Attachment создан! ID: {attachment_data.get('id')}, URL: {attachment_data.get('file_url')}")
                    
                    return attachment_data
    
    except Exception as e:
        logger.error(f"❌ Критическая ошибка при загрузке фото: {e}", exc_info=True)
        return None


async def download_photo_from_telegram(bot, file_id: str) -> bytes | None:
    """
    Скачивает фото из Telegram (через SOCKS5 прокси)
    
    Args:
        bot: Экземпляр бота
        file_id: ID файла в Telegram
    
    Returns:
        bytes: Байты фото или None при ошибке
    """
    try:
        file = await bot.get_file(file_id)
        file_path = file.file_path
        
        # Формируем URL для скачивания
        file_url = f"https://api.telegram.org/file/bot{config.BOT_TOKEN}/{file_path}"
        
        logger.info(f"Скачиваем фото из Telegram: {file_url}")
        
        # 🔥 ИСПОЛЬЗУЕМ ПРОКСИ для скачивания!
        from aiohttp_socks import ProxyConnector
        
        proxy_url = config.PROXY_URL  # socks5://127.0.0.1:10808
        
        if proxy_url:
            # Создаём коннектор с SOCKS5 прокси
            connector = ProxyConnector.from_url(proxy_url)
            timeout = aiohttp.ClientTimeout(total=30)
            
            async with aiohttp.ClientSession(connector=connector, timeout=timeout) as session:
                async with session.get(file_url) as response:
                    if response.status == 200:
                        photo_bytes = await response.read()
                        logger.info(f"✅ Фото скачано через прокси: {len(photo_bytes)} байт")
                        return photo_bytes
                    else:
                        logger.error(f"❌ Ошибка скачивания фото: {response.status}")
                        return None
        else:
            # Если прокси не настроен, пробуем напрямую
            timeout = aiohttp.ClientTimeout(total=30)
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.get(file_url) as response:
                    if response.status == 200:
                        photo_bytes = await response.read()
                        logger.info(f"✅ Фото скачано напрямую: {len(photo_bytes)} байт")
                        return photo_bytes
                    else:
                        logger.error(f"❌ Ошибка скачивания фото: {response.status}")
                        return None
    
    except Exception as e:
        logger.error(f"❌ Ошибка при скачивании фото из Telegram: {e}", exc_info=True)
        return None