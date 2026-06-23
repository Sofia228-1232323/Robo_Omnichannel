from aiogram import Router, F
from aiogram.filters import Command
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton
from sqlalchemy import select, delete
from datetime import datetime, timedelta
import logging
import aiohttp

from app.database.models import ChatBinding, Log
from app.database.db import async_session_factory
from app.config import config
from app.helpdesk.client import helpdesk_client

router = Router()
logger = logging.getLogger("robo_support_bot")

# ==========================================
# ВСПОМОГАТЕЛЬНЫЕ ФУНКЦИИ ДЛЯ МЕНЮ
# ==========================================

def get_main_menu_keyboard() -> InlineKeyboardMarkup:
    """Главное меню администратора"""
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="Статистика", callback_data="menu_stats"),
            InlineKeyboardButton(text="Заявки", callback_data="menu_tickets"),
        ],
        [
            InlineKeyboardButton(text="Объекты", callback_data="menu_objects"),
            InlineKeyboardButton(text="Логи", callback_data="menu_logs"),
        ],
        [
            InlineKeyboardButton(text="Справочники", callback_data="menu_catalogs_info"),
        ],
    ])

def get_back_keyboard() -> InlineKeyboardMarkup:
    """Кнопка 'Назад в главное меню'"""
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="Назад", callback_data="menu_main")]
    ])

MAIN_MENU_TEXT = (
    "<b>Robo_Omnichannel</b>\n"
    "<i>Система технической поддержки</i>\n\n"
    "Выберите раздел:\n\n"
    "<i>Примечание:</i> Команды /attach и /unbind выполняются в группах.\n"
    "<i>Справочники</i> (организации, объекты, роботы) управляются напрямую через Helpdesk."
)

async def safe_delete(message: Message):
    """Удаляет сообщение только если это группа"""
    if message.chat.type in ["group", "supergroup"]:
        try:
            await message.delete()
        except Exception:
            pass

# ==========================================
# ГЛАВНОЕ МЕНЮ
# ==========================================
@router.message(Command("menu"))
async def cmd_menu(message: Message, is_admin: bool):
    if not is_admin:
        await safe_delete(message)
        return
    await safe_delete(message)
    await message.bot.send_message(
        message.from_user.id,
        MAIN_MENU_TEXT,
        reply_markup=get_main_menu_keyboard(),
        parse_mode="HTML"
    )

@router.callback_query(F.data == "menu_main")
async def cb_menu_main(query: CallbackQuery, is_admin: bool):
    if not is_admin:
        await query.answer("Нет прав", show_alert=True)
        return
    await query.message.edit_text(MAIN_MENU_TEXT, reply_markup=get_main_menu_keyboard(), parse_mode="HTML")
    await query.answer()

@router.callback_query(F.data == "menu_catalogs_info")
async def cb_menu_catalogs_info(query: CallbackQuery, is_admin: bool):
    if not is_admin:
        await query.answer("Нет прав", show_alert=True)
        return
    await query.message.edit_text(
        "<b>Справочники</b>\n"
        "━━━━━━━━━━━━━━━━━━━━━\n\n"
        "Управление организациями, объектами и роботами теперь осуществляется напрямую через веб-интерфейс Helpdesk.\n"
        "Бот автоматически подтягивает актуальные данные при привязке чатов.",
        reply_markup=get_back_keyboard(),
        parse_mode="HTML"
    )
    await query.answer()

# ==========================================
# СТАТИСТИКА ИЗ HELPDESK API
# ==========================================
async def get_helpdesk_stats_text() -> str:
    """Получает статистику из Helpdesk API"""
    try:
        async with aiohttp.ClientSession() as session:
            headers = {"Authorization": f"Token {config.HELPDESK_API_KEY}"}
            url = f"{config.HELPDESK_API_URL}/api/v1/tickets/?limit=1000"
            
            async with session.get(url, headers=headers) as response:
                if response.status == 200:
                    data = await response.json()
                    tickets = data.get("results", [])
                    
                    total = len(tickets)
                    
                    # Считаем по статусам
                    status_counts = {}
                    for ticket in tickets:
                        status = ticket.get('status', 'unknown')
                        status_counts[status] = status_counts.get(status, 0) + 1
                    
                    # Считаем за сегодня
                    today = datetime.now().date()
                    today_count = 0
                    for ticket in tickets:
                        created = ticket.get('created', '')
                        if created:
                            try:
                                created_dt = datetime.fromisoformat(created.replace('Z', '+00:00'))
                                if created_dt.date() == today:
                                    today_count += 1
                            except:
                                pass
                    
                    text = (
                        f"<b>📊 Статистика заявок (Helpdesk)</b>\n"
                        "━━━━━━━━━━━━━━━━━━━━━\n\n"
                        f"<b>Всего заявок:</b> {total}\n"
                        f"<b>За сегодня:</b> {today_count}\n\n"
                        f"<b>По статусам:</b>\n"
                    )
                    
                    status_emoji = {
                        'new': '🆕',
                        'pending': '⏳',
                        'in_progress': '🔧',
                        'assigned': '👤',
                        'resolved': '✅',
                        'closed': '🔒',
                        'cancelled': '❌'
                    }
                    
                    for status, count in sorted(status_counts.items()):
                        emoji = status_emoji.get(status, '❓')
                        text += f"{emoji} {status}: {count}\n"
                    
                    return text
                else:
                    return f"❌ Ошибка API: {response.status}"
    
    except Exception as e:
        logger.error(f"Ошибка при получении статистики: {e}")
        return f"❌ Ошибка: {str(e)}"


@router.message(Command("stats"))
async def cmd_stats(message: Message, is_admin: bool):
    """Показать статистику из Helpdesk"""
    if not is_admin:
        await safe_delete(message)
        return
    await safe_delete(message)
    
    await message.bot.send_message(
        message.from_user.id,
        "⏳ Загружаю статистику из Helpdesk...",
        parse_mode="HTML"
    )
    
    stats_text = await get_helpdesk_stats_text()
    
    await message.bot.send_message(
        message.from_user.id,
        stats_text,
        reply_markup=get_back_keyboard(),
        parse_mode="HTML"
    )


@router.callback_query(F.data == "menu_stats")
async def cb_menu_stats(query: CallbackQuery, is_admin: bool):
    if not is_admin:
        await query.answer("Нет прав", show_alert=True)
        return
    
    await query.answer("Загрузка статистики...")
    
    stats_text = await get_helpdesk_stats_text()
    
    await query.message.edit_text(
        stats_text,
        reply_markup=get_back_keyboard(),
        parse_mode="HTML"
    )


# ==========================================
# ЛОГИ
# ==========================================
async def get_logs_text() -> str:
    async with async_session_factory() as session:
        result = await session.execute(select(Log).order_by(Log.id.desc()).limit(5))
        logs = result.scalars().all()

    if not logs:
        return "Логи пусты."

    text = "<b>Последние 5 действий в системе</b>\n━━━━━━━━━━━━━━━━━━━━━\n\n"
    for log in logs:
        time = log.timestamp.strftime("%d.%m %H:%M")
        text += f"[{time}] {log.action_type}\n"
        if log.details:
            text += f"   {log.details}\n"
        text += "\n"
    return text

@router.message(Command("logs"))
async def cmd_logs(message: Message, is_admin: bool):
    if not is_admin:
        await safe_delete(message)
        return
    await safe_delete(message)
    await message.bot.send_message(
        message.from_user.id,
        await get_logs_text(),
        reply_markup=get_back_keyboard(),
        parse_mode="HTML"
    )

@router.callback_query(F.data == "menu_logs")
async def cb_menu_logs(query: CallbackQuery, is_admin: bool):
    if not is_admin:
        await query.answer("Нет прав", show_alert=True)
        return
    await query.message.edit_text(await get_logs_text(), reply_markup=get_back_keyboard(), parse_mode="HTML")
    await query.answer()

# ==========================================
# ЗАЯВКИ ИЗ HELPDESK
# ==========================================
async def get_helpdesk_tickets_text(limit: int = 10) -> str:
    """Получает список последних заявок из Helpdesk API"""
    try:
        async with aiohttp.ClientSession() as session:
            headers = {"Authorization": f"Token {config.HELPDESK_API_KEY}"}
            url = f"{config.HELPDESK_API_URL}/api/v1/tickets/?limit={limit}&ordering=-created"
            
            async with session.get(url, headers=headers) as response:
                if response.status == 200:
                    data = await response.json()
                    tickets = data.get("results", [])
                    
                    if not tickets:
                        return "❌ Заявок пока нет"
                    
                    text = f"📋 <b>Последние заявки из Helpdesk (всего: {data.get('count', 0)}):</b>\n━━━━━━━━━━━━━━━━━━━━━\n\n"
                    
                    for ticket in tickets[:limit]:
                        number = ticket.get('number', '?')
                        title = ticket.get('title', 'Без заголовка')
                        status = ticket.get('status', 'unknown')
                        priority = ticket.get('priority', 'medium')
                        created = ticket.get('created', '')
                        
                        # Информация о роботе
                        device_name = ticket.get('device_name')
                        robot_info = f"🤖 {device_name}" if device_name else "🤖 Робот не указан"
                        
                        # Форматируем дату
                        if created:
                            try:
                                created_dt = datetime.fromisoformat(created.replace('Z', '+00:00'))
                                created = created_dt.strftime("%d.%m.%Y %H:%M")
                            except:
                                created = "Не указана"
                        else:
                            created = "Не указана"
                        
                        # Перевод статусов
                        status_translate = {
                            'new': 'Новая',
                            'pending': 'В ожидании',
                            'in_progress': 'В работе',
                            'assigned': 'Назначена',
                            'resolved': 'Решена',
                            'closed': 'Закрыта',
                            'cancelled': 'Отменена'
                        }
                        status_ru = status_translate.get(status, status)
                        
                        # Перевод приоритетов
                        priority_translate = {
                            'critical': 'Критический',
                            'high': 'Высокий',
                            'medium': 'Средний',
                            'low': 'Низкий'
                        }
                        priority_ru = priority_translate.get(priority, priority)
                        
                        # Эмодзи
                        status_emoji = {
                            'new': '🆕',
                            'pending': '⏳',
                            'in_progress': '🔧',
                            'assigned': '👤',
                            'resolved': '✅',
                            'closed': '🔒',
                            'cancelled': '❌'
                        }.get(status, '❓')
                        
                        priority_emoji = {
                            'critical': '🔴',
                            'high': '🟠',
                            'medium': '🟡',
                            'low': '🟢'
                        }.get(priority, '⚪')
                        
                        text += f"{status_emoji} <b>{number}</b>\n"
                        text += f"📝 {title[:50]}{'...' if len(title) > 50 else ''}\n"
                        text += f"{robot_info}\n"
                        text += f"⚡ Приоритет: {priority_emoji} {priority_ru}\n"
                        text += f"📊 Статус: {status_ru}\n"
                        text += f"🕐 Дата: {created}\n\n"
                    
                    return text
                else:
                    return f"❌ Ошибка API: {response.status}"
    
    except Exception as e:
        logger.error(f"Ошибка при получении заявок: {e}")
        return f"❌ Ошибка: {str(e)}"


@router.message(Command("tickets"))
async def cmd_tickets(message: Message, is_admin: bool):
    """Показать последние заявки из Helpdesk"""
    if not is_admin:
        await safe_delete(message)
        return
    await safe_delete(message)
    
    await message.bot.send_message(
        message.from_user.id,
        "⏳ Загружаю заявки из Helpdesk...",
        parse_mode="HTML"
    )
    
    tickets_text = await get_helpdesk_tickets_text()
    
    await message.bot.send_message(
        message.from_user.id,
        tickets_text,
        reply_markup=get_back_keyboard(),
        parse_mode="HTML"
    )


@router.message(Command("ticket"))
async def cmd_ticket_detail(message: Message, is_admin: bool):
    """Показать детали конкретной заявки"""
    if not is_admin:
        await safe_delete(message)
        return
    
    args = message.text.split(maxsplit=1)
    if len(args) < 2:
        await message.answer(
            "Использование: /ticket <номер>\n"
            "Пример: /ticket T-013"
        )
        return
    
    ticket_number = args[1].strip()
    await message.answer(f"⏳ Ищу заявку {ticket_number}...")
    
    try:
        async with aiohttp.ClientSession() as session:
            headers = {"Authorization": f"Token {config.HELPDESK_API_KEY}"}
            
            # Шаг 1: Получаем ВСЕ заявки и ищем по номеру
            url = f"{config.HELPDESK_API_URL}/api/v1/tickets/?limit=1000"
            
            async with session.get(url, headers=headers) as response:
                if response.status == 200:
                    data = await response.json()
                    all_tickets = data.get("results", [])
                    
                    # Ищем нужную заявку по номеру
                    found_ticket = next((t for t in all_tickets if t.get("number") == ticket_number), None)
                    
                    if not found_ticket:
                        await message.answer(f"❌ Заявка {ticket_number} не найдена")
                        return
                    
                    ticket_id = found_ticket.get('id')
                    logger.info(f"Найдена заявка {ticket_number}: ID={ticket_id}")
                    
                    # Шаг 2: Получаем ПОЛНУЮ информацию по ID
                    async with session.get(
                        f"{config.HELPDESK_API_URL}/api/v1/tickets/{ticket_id}/",
                        headers=headers
                    ) as detail_response:
                        if detail_response.status == 200:
                            ticket = await detail_response.json()
                        else:
                            ticket = found_ticket
                    
                    # Перевод статусов
                    status_translate = {
                        'new': 'Новая',
                        'pending': 'В ожидании',
                        'in_progress': 'В работе',
                        'assigned': 'Назначена',
                        'resolved': 'Решена',
                        'closed': 'Закрыта',
                        'cancelled': 'Отменена'
                    }
                    status = ticket.get('status', 'unknown')
                    status_ru = status_translate.get(status, status)
                    
                    # Перевод приоритетов
                    priority_translate = {
                        'critical': 'Критический',
                        'high': 'Высокий',
                        'medium': 'Средний',
                        'low': 'Низкий'
                    }
                    priority = ticket.get('priority', 'medium')
                    priority_ru = priority_translate.get(priority, priority)
                    
                    # Форматируем даты
                    created = ticket.get('created', '')
                    modified = ticket.get('modified', '')
                    
                    if created:
                        try:
                            created_dt = datetime.fromisoformat(created.replace('Z', '+00:00'))
                            created = created_dt.strftime("%d.%m.%Y %H:%M")
                        except:
                            created = "Не указана"
                    else:
                        created = "Не указана"
                    
                    if modified:
                        try:
                            modified_dt = datetime.fromisoformat(modified.replace('Z', '+00:00'))
                            modified = modified_dt.strftime("%d.%m.%Y %H:%M")
                        except:
                            modified = "Не указана"
                    else:
                        modified = "Не указана"
                    
                    # Получаем описание (content)
                    description = ticket.get('content')
                    if description is None or (isinstance(description, str) and description.strip() == ''):
                        description = 'Нет описания'
                    else:
                        description = str(description)
                        if len(description) > 500:
                            description = description[:497] + "..."
                    
                    # Информация о роботе
                    device_name = ticket.get('device_name')
                    device_serial = ticket.get('device_serial')
                    device_model = ticket.get('device_model')
                    device_manufacturer = ticket.get('device_manufacturer')
                    device_url = ticket.get('device_url')
                    
                    # Формируем блок про робота
                    if device_name:
                        robot_block = (
                            f"🤖 <b>Робот:</b>\n"
                            f"   • Имя: {device_name}\n"
                        )
                        if device_model:
                            robot_block += f"   • Модель: {device_model}\n"
                        if device_serial:
                            robot_block += f"   • Серийный номер: {device_serial}\n"
                        if device_manufacturer:
                            robot_block += f"   • Производитель: {device_manufacturer}\n"
                        if device_url:
                            robot_block += f"   • 🔗 <a href=\"{device_url}\">Ссылка на FMS</a>\n"
                    else:
                        robot_block = "🤖 <b>Робот:</b> Не указан\n"
                    
                    # Информация об объекте
                    org_name = ticket.get('organization_name', 'Не указана')
                    facility_name = ticket.get('facility_name', 'Не указан')
                    facility_address = ticket.get('facility_address', '')
                    
                    # Информация о фото
                    attachments = ticket.get('attachments', [])
                    photo_block = f"📎 <b>Фото:</b> {len(attachments)} шт.\n" if attachments else ""
                    
                    # Формируем подробную информацию
                    text = (
                        f"📋 <b>Заявка {ticket.get('number')}</b>\n"
                        "━━━━━━━━━━━━━━━━━━━━━\n\n"
                        f"📝 <b>Заголовок:</b> {ticket.get('title', 'Без заголовка')}\n"
                        f"📄 <b>Описание:</b> {description}\n\n"
                        f"📊 <b>Статус:</b> {status_ru}\n"
                        f"⚡ <b>Приоритет:</b> {priority_ru}\n\n"
                        f"{robot_block}\n"
                    )
                    
                    if photo_block:
                        text += photo_block
                    
                    text += (
                        f"\n🏢 <b>Организация:</b> {org_name}\n"
                        f"📍 <b>Объект:</b> {facility_name}\n"
                    )
                    
                    if facility_address:
                        text += f"🗺 <b>Адрес:</b> {facility_address}\n"
                    
                    text += (
                        f"\n🕐 <b>Создана:</b> {created}\n"
                        f"🔄 <b>Обновлена:</b> {modified}"
                    )
                    
                    await message.answer(text, parse_mode="HTML", disable_web_page_preview=True)
                else:
                    await message.answer(f"❌ Ошибка API: {response.status}")
    
    except Exception as e:
        logger.error(f"Ошибка при получении заявки: {e}", exc_info=True)
        await message.answer(f"❌ Ошибка: {str(e)}")


@router.callback_query(F.data == "menu_tickets")
async def cb_menu_tickets(query: CallbackQuery, is_admin: bool):
    """Кнопка меню 'Заявки'"""
    if not is_admin:
        await query.answer("Нет прав", show_alert=True)
        return
    
    await query.answer("Загрузка заявок...")
    
    tickets_text = await get_helpdesk_tickets_text()
    
    await query.message.edit_text(
        tickets_text,
        reply_markup=get_back_keyboard(),
        parse_mode="HTML"
    )

# ==========================================
# СПИСОК ОБЪЕКТОВ ИЗ HELPDESK
# ==========================================
async def get_objects_text() -> str:
    """Получает красивый список объектов из Helpdesk API"""
    facilities = await helpdesk_client.get_facilities()
    
    if not facilities:
        return "⚠️ Не удалось получить список объектов из Helpdesk.\nПроверьте подключение и API ключ."

    text = "<b>Список объектов (из Helpdesk):</b>\n━━━━━━━━━━━━━━━━━━━━━\n\n"
    
    # Показываем первые 15 объектов
    display_limit = 15
    for fac in facilities[:display_limit]:
        org_name = fac.get("organization_name", "Неизвестная организация")
        fac_name = fac.get("name", "Без названия")
        address = fac.get("address", "Адрес не указан")
        
        text += f"🏢 <b>{org_name}</b>\n"
        text += f"   📍 <i>{fac_name}</i> ({address})\n\n"
        
    if len(facilities) > display_limit:
        text += f"<i>... и ещё {len(facilities) - display_limit} объектов.</i>\n"
        
    text += "\n<i>Полный список доступен в веб-интерфейсе Helpdesk.</i>"
    return text


@router.message(Command("objects"))
async def cmd_objects(message: Message, is_admin: bool):
    """Команда /objects"""
    if not is_admin:
        await safe_delete(message)
        return
    await safe_delete(message)
    
    await message.bot.send_message(
        message.from_user.id,
        "<b>Загрузка списка объектов...</b>\n Пожалуйста, подождите.",
        parse_mode="HTML"
    )
    
    objects_text = await get_objects_text()
    
    await message.bot.send_message(
        message.from_user.id,
        objects_text,
        reply_markup=get_back_keyboard(),
        parse_mode="HTML"
    )


@router.callback_query(F.data == "menu_objects")
async def cb_menu_objects(query: CallbackQuery, is_admin: bool):
    """Кнопка меню 'Объекты'"""
    if not is_admin:
        await query.answer("Нет прав", show_alert=True)
        return
    
    await query.answer("Загрузка данных...")
    
    await query.message.edit_text(
        "<b>Загрузка списка объектов...</b>\n⏳ Пожалуйста, подождите.",
        parse_mode="HTML"
    )
    
    objects_text = await get_objects_text()
    
    await query.message.edit_text(
        objects_text,
        reply_markup=get_back_keyboard(),
        parse_mode="HTML"
    )

# ==========================================
# ПРИВЯЗКА ЧАТОВ
# ==========================================
@router.message(Command("attach"), F.chat.type.in_({"group", "supergroup"}))
async def cmd_attach(message: Message, is_admin: bool):
    if not is_admin:
        await safe_delete(message)
        return
    await safe_delete(message)

    chat_id = message.chat.id
    chat_title = message.chat.title or "Без названия"

    orgs = await helpdesk_client.get_organizations()
    if not orgs:
        await message.bot.send_message(
            message.from_user.id, 
            "[ВНИМАНИЕ] Не удалось получить список организаций из Helpdesk. Проверьте API ключ и URL."
        )
        return

    keyboard = InlineKeyboardMarkup(inline_keyboard=[])
    for org in orgs:
        btn_text = org.get("name", "Без названия")[:60]
        org_id = org.get("id")
        keyboard.inline_keyboard.append([
            InlineKeyboardButton(text=btn_text, callback_data=f"bind_select_org_{chat_id}_{org_id}")
        ])

    await message.bot.send_message(
        message.from_user.id,
        f"<b>Привязка чата</b>\n\n"
        f"Чат: <b>{chat_title}</b>\n"
        f"ID: <code>{chat_id}</code>\n\n"
        f"Выберите организацию:",
        reply_markup=keyboard,
        parse_mode="HTML"
    )


@router.callback_query(F.data.regexp(r"^bind_select_org_(-?\d+)_(\d+)$"))
async def cb_bind_select_org(query: CallbackQuery, is_admin: bool):
    if not is_admin:
        await query.answer("Нет прав", show_alert=True)
        return

    parts = query.data.split("_")
    chat_id = int(parts[3])
    org_id = int(parts[4])

    facilities = await helpdesk_client.get_facilities(organization_id=org_id)
    orgs = await helpdesk_client.get_organizations()
    org_name = next((org.get("name") for org in orgs if org.get("id") == org_id), "Неизвестная организация")

    if len(facilities) == 1:
        facility = facilities[0]
        facility_id = facility.get("id")
        facility_name = facility.get("name", "Без названия")
        
        async with async_session_factory() as session:
            binding = await session.execute(select(ChatBinding).where(ChatBinding.chat_id == chat_id))
            binding = binding.scalar_one_or_none()
            
            if binding:
                binding.helpdesk_organization_id = org_id
                binding.helpdesk_facility_id = facility_id
                action = f"обновлена (орг: {org_name}, объект: {facility_name})"
            else:
                binding = ChatBinding(chat_id=chat_id, helpdesk_organization_id=org_id, helpdesk_facility_id=facility_id)
                action = f"создана (орг: {org_name}, объект: {facility_name})"
                session.add(binding)
                
            log_entry = Log(action_type="attach_chat", user_id=query.from_user.id, chat_id=chat_id, details=f"Привязка {action}")
            session.add(log_entry)
            await session.commit()
        
        await query.message.edit_text(f"[OK] Привязка чата (ID: {chat_id}) успешно {action}!")
        await query.answer("Объект выбран автоматически")
        
    elif len(facilities) > 1:
        keyboard = InlineKeyboardMarkup(inline_keyboard=[])
        for facility in facilities:
            btn_text = facility.get("name", "Без названия")[:60]
            facility_id = facility.get("id")
            keyboard.inline_keyboard.append([
                InlineKeyboardButton(text=btn_text, callback_data=f"bind_final_facility_{chat_id}_{org_id}_{facility_id}")
            ])
        
        await query.message.edit_text(
            f"<b>{org_name}</b>\nВыберите объект:", 
            reply_markup=keyboard, 
            parse_mode="HTML"
        )
        await query.answer()
    else:
        async with async_session_factory() as session:
            binding = await session.execute(select(ChatBinding).where(ChatBinding.chat_id == chat_id))
            binding = binding.scalar_one_or_none()
            
            if binding:
                binding.helpdesk_organization_id = org_id
                binding.helpdesk_facility_id = None
                action = f"обновлена (организация: {org_name})"
            else:
                binding = ChatBinding(chat_id=chat_id, helpdesk_organization_id=org_id, helpdesk_facility_id=None)
                action = f"создана (организация: {org_name})"
                session.add(binding)
                
            log_entry = Log(action_type="attach_chat", user_id=query.from_user.id, chat_id=chat_id, details=f"Привязка {action}")
            session.add(log_entry)
            await session.commit()
        
        await query.message.edit_text(f"[OK] Привязка чата (ID: {chat_id}) успешно {action}!")
        await query.answer()


@router.callback_query(F.data.regexp(r"^bind_final_facility_(-?\d+)_(\d+)_(\d+)$"))
async def cb_bind_final_facility(query: CallbackQuery, is_admin: bool):
    if not is_admin:
        await query.answer("Нет прав", show_alert=True)
        return

    parts = query.data.split("_")
    chat_id = int(parts[3])
    org_id = int(parts[4])
    facility_id = int(parts[5])

    orgs = await helpdesk_client.get_organizations()
    org_name = next((org.get("name") for org in orgs if org.get("id") == org_id), "Неизвестная организация")
    
    facilities = await helpdesk_client.get_facilities(organization_id=org_id)
    facility_name = next((f.get("name") for f in facilities if f.get("id") == facility_id), "Неизвестный объект")

    async with async_session_factory() as session:
        binding = await session.execute(select(ChatBinding).where(ChatBinding.chat_id == chat_id))
        binding = binding.scalar_one_or_none()

        if binding:
            binding.helpdesk_organization_id = org_id
            binding.helpdesk_facility_id = facility_id
            action = f"обновлена (объект: {facility_name})"
        else:
            binding = ChatBinding(chat_id=chat_id, helpdesk_organization_id=org_id, helpdesk_facility_id=facility_id)
            action = f"создана (объект: {facility_name})"
            session.add(binding)

        log_entry = Log(
            action_type="attach_chat",
            user_id=query.from_user.id,
            chat_id=chat_id,
            details=f"Привязка {action}"
        )
        session.add(log_entry)
        await session.commit()

    await query.message.edit_text(f"[OK] Привязка чата (ID: {chat_id}) успешно {action}!")
    await query.answer()


# ==========================================
# ОТВЯЗКА ЧАТА
# ==========================================
@router.message(Command("unbind"), F.chat.type.in_({"group", "supergroup"}))
async def cmd_unbind(message: Message, is_admin: bool):
    if not is_admin:
        await safe_delete(message)
        return
    await safe_delete(message)

    chat_id = message.chat.id

    async with async_session_factory() as session:
        result = await session.execute(delete(ChatBinding).where(ChatBinding.chat_id == chat_id))
        await session.commit()
        
        if result.rowcount > 0:
            log_entry = Log(action_type="unbind_chat", user_id=message.from_user.id, chat_id=chat_id, details="Привязка удалена")
            session.add(log_entry)
            await session.commit()
            await message.bot.send_message(message.from_user.id, "[OK] Привязка чата успешно удалена!")
        else:
            await message.bot.send_message(message.from_user.id, "[ВНИМАНИЕ] Этот чат не был привязан.")


# ==========================================
# ИНФОРМАЦИЯ О ПРИВЯЗКЕ
# ==========================================
@router.message(Command("chat_info"), F.chat.type.in_({"group", "supergroup"}))
async def cmd_chat_info(message: Message, is_admin: bool):
    if not is_admin:
        await safe_delete(message)
        return
    await safe_delete(message)

    chat_id = message.chat.id
    chat_title = message.chat.title or "Без названия"

    async with async_session_factory() as session:
        binding = await session.execute(select(ChatBinding).where(ChatBinding.chat_id == chat_id))
        binding = binding.scalar_one_or_none()

        if not binding:
            await message.bot.send_message(
                message.from_user.id,
                f"<b>Информация о чате</b>\n\n"
                f"Чат: {chat_title} (ID: {chat_id})\n\n"
                f"[ОШИБКА] Чат не привязан к организации или объекту.",
                parse_mode="HTML"
            )
            return

        org_name = "Не указана"
        facility_name = "Не указан"

        if binding.helpdesk_organization_id:
            orgs = await helpdesk_client.get_organizations()
            org = next((o for o in orgs if o.get("id") == binding.helpdesk_organization_id), None)
            if org:
                org_name = org.get("name", "Неизвестная организация")

        if binding.helpdesk_facility_id:
            facilities = await helpdesk_client.get_facilities(organization_id=binding.helpdesk_organization_id)
            facility = next((f for f in facilities if f.get("id") == binding.helpdesk_facility_id), None)
            if facility:
                facility_name = facility.get("name", "Неизвестный объект")

        text = f"<b>Информация о чате</b>\n\n"
        text += f"Чат: {chat_title} (ID: {chat_id})\n\n"
        text += f"<b>Организация:</b> {org_name}\n"
        text += f"<b>Объект:</b> {facility_name}\n"

    await message.bot.send_message(message.from_user.id, text, parse_mode="HTML")