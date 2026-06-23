import aiohttp
import logging
from typing import Optional, List, Dict, Any
from datetime import datetime, timedelta
from app.config import config

logger = logging.getLogger("robo_support_bot")


class HelpdeskClient:
    """Асинхронный клиент для Helpdesk API"""
    
    def __init__(self):
        # Убираем лишние слеши в конце URL, чтобы корректно склеивать пути
        self.base_url = config.HELPDESK_API_URL.rstrip('/')
        self.api_key = config.HELPDESK_API_KEY
        self._cache = {}
        self._cache_ttl = 300  # Кэш живет 5 минут
        self._session = None  # Добавляем поле для сессии
    
    def _get_headers(self) -> Dict[str, str]:
        """Получить заголовки для запроса"""
        return {
            "Authorization": f"Token {self.api_key}",  # ✅ Token, не Bearer!
            "Content-Type": "application/json"
        }
    
    async def _get_session(self) -> aiohttp.ClientSession:
        """Получить или создать сессию"""
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(headers=self._get_headers())
        return self._session
    
    async def close(self):
        """Закрыть сессию при завершении"""
        if self._session and not self._session.closed:
            await self._session.close()
    
    def _get_from_cache(self, key: str) -> Optional[Any]:
        """Получить данные из кэша, если они не устарели"""
        if key in self._cache:
            data, timestamp = self._cache[key]
            if datetime.now() - timestamp < timedelta(seconds=self._cache_ttl):
                return data
            else:
                del self._cache[key]
        return None
    
    def _save_to_cache(self, key: str, data: Any):
        """Сохранить данные в кэш"""
        self._cache[key] = (data, datetime.now())
    
    async def _request(self, method: str, endpoint: str, **kwargs) -> Optional[Dict]:
        """Выполнить HTTP запрос к API"""
        url = f"{self.base_url}{endpoint}"
        
        try:
            session = await self._get_session()
            async with session.request(method, url, **kwargs) as response:
                if response.status in [200, 201]:
                    return await response.json()
                else:
                    error_text = await response.text()
                    logger.error(f"Helpdesk API error: {response.status} - {error_text}")
                    return None
        except Exception as e:
            logger.error(f"Helpdesk API request failed: {e}")
            return None
    
    async def get_organizations(self) -> List[Dict]:
        """Получить список организаций"""
        cached = self._get_from_cache("organizations")
        if cached:
            return cached
        
        result = await self._request("GET", "/api/v1/organizations/?limit=1000")
        if result and "results" in result:
            self._save_to_cache("organizations", result["results"])
            return result["results"]
        return []
    
    async def get_facilities(self, organization_id: Optional[int] = None) -> List[Dict]:
        """Получить список объектов (facilities)"""
        cache_key = f"facilities_{organization_id}"
        cached = self._get_from_cache(cache_key)
        if cached:
            return cached
        
        params = "?limit=1000"
        if organization_id:
            params += f"&organization={organization_id}"
        
        result = await self._request("GET", f"/api/v1/facilities/{params}")
        if result and "results" in result:
            self._save_to_cache(cache_key, result["results"])
            return result["results"]
        return []
    
    async def get_devices(self, facility_id: Optional[int] = None) -> List[Dict]:
        """Получить список устройств (роботов)"""
        cache_key = f"devices_{facility_id}"
        cached = self._get_from_cache(cache_key)
        if cached:
            return cached
        
        params = "?limit=1000"
        if facility_id:
            params += f"&facility={facility_id}"
        
        result = await self._request("GET", f"/api/v1/devices/{params}")
        if result and "results" in result:
            self._save_to_cache(cache_key, result["results"])
            return result["results"]
        return []
    
    async def get_ticket_types(self) -> List[Dict]:
        """Получить список типов заявок"""
        cached = self._get_from_cache("ticket_types")
        if cached:
            return cached
        
        result = await self._request("GET", "/api/v1/ticket-types/")
        if result:
            # API может вернуть список напрямую или в ключе "results"
            if isinstance(result, list):
                self._save_to_cache("ticket_types", result)
                return result
            elif isinstance(result, dict) and "results" in result:
                self._save_to_cache("ticket_types", result["results"])
                return result["results"]
        return []
    
    async def create_ticket(self, ticket_data: Dict) -> Optional[Dict]:
        """Создать заявку в Helpdesk"""
        result = await self._request("POST", "/api/v1/tickets/", json=ticket_data)
        if result:
            logger.info(f"Ticket created in Helpdesk: ID={result.get('id')}, Number={result.get('number')}")
        return result
    
    # ==========================================
    # 🔥 НОВЫЕ МЕТОДЫ ДЛЯ ПРОВЕРКИ ДУБЛЕЙ
    # ==========================================
    
    async def get_recent_tickets(self, limit: int = 20) -> List[Dict]:
        """Получить последние заявки (без кэша для проверки дублей)"""
        result = await self._request("GET", f"/api/v1/tickets/?limit={limit}")
        if result and "results" in result:
            return result["results"]
        elif isinstance(result, list):
            return result
        return []
    
    async def get_ticket_details(self, ticket_id: int) -> Optional[Dict]:
        """Получить полную информацию о заявке по ID"""
        return await self._request("GET", f"/api/v1/tickets/{ticket_id}/")


# Глобальный экземпляр клиента (импортируем и используем его везде)
helpdesk_client = HelpdeskClient()