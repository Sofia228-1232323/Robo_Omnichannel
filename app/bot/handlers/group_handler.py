from email import message

from aiogram import Router, F, Bot
from aiogram.types import Message, InlineKeyboardMarkup, InlineKeyboardButton, CallbackQuery
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from sqlalchemy import select
from datetime import datetime, timedelta
import logging
import asyncio

from app.database.models import ChatBinding, Log
from app.database.db import async_session_factory
from app.config import config
from app.helpdesk.client import helpdesk_client

router = Router()
logger = logging.getLogger("robo_support_bot")


# 🔥 FSM для выбора робота
class RobotSelection(StatesGroup):
    waiting_for_robot = State()


# ==========================================
# 🔥 НОВАЯ ФУНКЦИЯ ПРОВЕРКИ ДУБЛЕЙ ЧЕРЕЗ HELPDESK
# ==========================================
async def check_duplicate_in_helpdesk(description: str, facility_id: int | None = None, minutes: int = 10) -> bool:
    """
    Проверяет дубли в Helpdesk API.
    Возвращает True, если найдена заявка с таким описанием за последние N минут
    на том же объекте (facility_id).
    """
    recent_tickets = await helpdesk_client.get_recent_tickets(limit=20)
    ten_minutes_ago = datetime.now() - timedelta(minutes=minutes)
    
    for ticket in recent_tickets:
        # Получаем facility_id заявки
        ticket_facility_id = ticket.get('facility')
        
        # Если facility_id указан, проверяем, что это тот же объект
        if facility_id and ticket_facility_id != facility_id:
            continue  # Пропускаем заявки с других объектов
        
        # Если content есть в списке — используем его (быстрее)
        if "content" in ticket:
            ticket_content = ticket.get("content", "")
            ticket_created = ticket.get("created")
        else:
            # Иначе получаем детали заявки
            ticket_id = ticket.get("id")
            if not ticket_id:
                continue
            ticket_details = await helpdesk_client.get_ticket_details(ticket_id)
            if not ticket_details:
                continue
            ticket_content = ticket_details.get("content", "")
            ticket_created = ticket_details.get("created")
        
        # Сравниваем описание
        if ticket_content == description and ticket_created:
            try:
                # Парсим дату из ISO формата (2024-01-15T10:30:00Z)
                created_dt = datetime.fromisoformat(ticket_created.replace('Z', '+00:00'))
                # Убираем timezone для сравнения
                if created_dt.tzinfo:
                    created_dt = created_dt.replace(tzinfo=None)
                
                if created_dt >= ten_minutes_ago:
                    logger.info(f"Найден дубль заявки: {ticket.get('number')} с описанием '{description[:50]}' на объекте {facility_id}")
                    return True
            except (ValueError, AttributeError) as e:
                logger.warning(f"Ошибка парсинга даты заявки {ticket.get('id')}: {e}")
                continue
    
    return False


async def get_default_ticket_type_id() -> int:
    """Получает ID типа 'Инцидент' или первый доступный"""
    ticket_types = await helpdesk_client.get_ticket_types()
    
    if not ticket_types:
        raise ValueError("Не удалось получить типы заявок из Helpdesk.")
    
    # Ищем тип "Инцидент" (регистронезависимо)
    for ticket_type in ticket_types:
        name = ticket_type.get("name", "").lower()
        if "инцидент" in name or "incident" in name:
            logger.info(f"Найден тип заявки: {ticket_type.get('name')} (ID: {ticket_type.get('id')})")
            return ticket_type.get("id")
    
    # Если не нашли — берём первый
    logger.warning("Тип 'Инцидент' не найден, используем первый доступный")
    return ticket_types[0].get("id")


async def _upload_photo_background(
    ticket_id: int,
    ticket_number: str,
    photo_file_id: str,
    photo_bytes: bytes | None,
    bot: Bot
):
    """
    Фоновая загрузка фото (не блокирует ответ пользователю)
    """
    try:
        from app.helpdesk.attachments import upload_photo_to_helpdesk, download_photo_from_telegram
        
        logger.info(f"[ФОН] Начинаю загрузку фото в заявку {ticket_number}...")
        
        # Скачиваем фото из Telegram
        if photo_bytes is None:
            photo_bytes = await download_photo_from_telegram(bot, photo_file_id)
        
        if photo_bytes:
            # Загружаем в Helpdesk
            attachment = await upload_photo_to_helpdesk(
                ticket_id,
                photo_bytes,
                filename=f"ticket_{ticket_number}.jpg",
                content_type="image/jpeg"
            )
            
            if attachment:
                logger.info(f"[ФОН] ✅ Фото загружено в заявку {ticket_number}")
            else:
                logger.warning(f"[ФОН] ️ Не удалось загрузить фото в заявку {ticket_number}")
        else:
            logger.warning(f"[ФОН] ⚠️ Не удалось скачать фото из Telegram")
    
    except Exception as e:
        logger.error(f"[ФОН] ❌ Ошибка при фоновой загрузке фото: {e}", exc_info=True)


async def create_ticket_in_helpdesk(
    chat_id: int,
    chat_title: str,
    description: str,
    photo_file_id: str | None,
    photo_bytes: bytes | None,
    binding_org_id: int | None,
    binding_fac_id: int | None,
    device_id: int | None,
    user_id: int,
    username: str | None,
    robot_name: str | None = None,
    bot: Bot | None = None
):
    """Создаёт заявку в Helpdesk и сохраняет в локальную БД"""
    
    # Получаем названия для логирования
    org_name = "Неизвестная организация"
    fac_name = "Неизвестный объект"
    
    if binding_org_id:
        orgs = await helpdesk_client.get_organizations()
        org = next((o for o in orgs if o.get("id") == binding_org_id), None)
        if org:
            org_name = org.get("name", org_name)

    if binding_fac_id:
        facs = await helpdesk_client.get_facilities(organization_id=binding_org_id)
        fac = next((f for f in facs if f.get("id") == binding_fac_id), None)
        if fac:
            fac_name = fac.get("name", fac_name)
    
    # Получаем тип заявки
    try:
        default_ticket_type_id = await get_default_ticket_type_id()
    except ValueError as e:
        logger.error(e)
        return None, "❌ Ошибка: Не удалось определить тип заявки."
    
    # Формируем payload
    ticket_payload = {
        "title": f"Заявка из Telegram: {chat_title}",
        "content": description,
        "ticket_type": default_ticket_type_id,
        "priority": "critical",
    }
    
    if binding_org_id:
        ticket_payload["organization"] = binding_org_id
    if binding_fac_id:
        ticket_payload["facility"] = binding_fac_id
    
    # 🔥 Используем fms_device_internal_number вместо device!
    if device_id:
        ticket_payload["fms_device_internal_number"] = device_id
    
    # 🔥 ЛОГИРОВАНИЕ PAYLOAD
    logger.info(f"Отправка заявки в Helpdesk: {ticket_payload}")
    
    # Отправляем в Helpdesk
    helpdesk_response = await helpdesk_client.create_ticket(ticket_payload)
    
    if not helpdesk_response:
        return None, "❌ Не удалось создать заявку в Helpdesk."
    
    hd_ticket_id = helpdesk_response.get("id")
    hd_ticket_number = helpdesk_response.get("number", f"T-{hd_ticket_id}")
    
    # 🔥 Загружаем фото в фоне (если есть)
    if photo_file_id and bot:
        logger.info(f"Запускаем загрузку фото в заявку {hd_ticket_number} в фоне...")
        asyncio.create_task(
            _upload_photo_background(
                hd_ticket_id,
                hd_ticket_number,
                photo_file_id,
                photo_bytes,
                bot
            )
        )
    
    # Сохраняем лог в БД
    async with async_session_factory() as session:
        robot_info = f" (Робот: {robot_name})" if robot_name else " (Робот не указан)"
        photo_info = " (+ фото)" if photo_file_id else ""
        log_details = (
            f"Создана заявка {hd_ticket_number} в Helpdesk для {org_name}/{fac_name}{robot_info}{photo_info}. "
            f"Описание: {description[:100]}{'...' if len(description) > 100 else ''}"
        )
        log_entry = Log(
            action_type="create_ticket",
            user_id=user_id,
            chat_id=chat_id,
            details=log_details
        )
        session.add(log_entry)
        await session.commit()
    
    return hd_ticket_number, None


def format_robot_button(device: dict) -> str:
    """Форматирует текст кнопки для робота с учётом серийника и локации"""
    device_name = device.get("name", "Без названия")
    serial_number = device.get("serial_number")
    location = device.get("location") or device.get("address")
    
    parts = [f"🤖 {device_name}"]
    
    if location:
        parts.append(f"({location})")
    elif serial_number:
        sn_short = serial_number[-4:] if len(serial_number) > 4 else serial_number
        parts.append(f"[{sn_short}]")
    
    button_text = " ".join(parts)
    
    if len(button_text) > 50:
        button_text = button_text[:47] + "..."
    
    return button_text


# ==========================================
# ОБРАБОТЧИК ТЕКСТОВЫХ СООБЩЕНИЙ
# ==========================================
@router.message(F.chat.type.in_({"group", "supergroup"}), F.text)
async def handle_group_message(message: Message, bot: Bot, state: FSMContext):
    if '#проблема' not in message.text.lower():
        return

    parts = message.text.split('#проблема', 1)
    description = parts[1].strip() if len(parts) > 1 else ""
    
    if len(description) < 3:
        await message.reply(
            "⚠️ Слишком короткое описание проблемы.\n\n"
            "Пожалуйста, опишите проблему подробнее (минимум 3 символа).\n"
            "Пример: #проблема Робот не едет и мигает красным индикатором"
        )
        return

    chat_id = message.chat.id
    chat_title = message.chat.title or "Без названия"

    photo_file_id = None

    async with async_session_factory() as session:
        binding_result = await session.execute(
            select(ChatBinding).where(ChatBinding.chat_id == chat_id)
        )
        binding = binding_result.scalars().first()
        
        if not binding or (not binding.helpdesk_organization_id and not binding.helpdesk_facility_id):
            logger.warning(f"Чат {chat_title} ({chat_id}) не привязан к Helpdesk!")
            try:
                await bot.send_message(
                    config.ADMIN_ID,
                    f"⚠️ <b>Внимание!</b>\n\n"
                    f"В группе <b>{chat_title}</b> (ID: {chat_id}) написано '#проблема',\n"
                    f"но чат не привязан к организации/объекту в Helpdesk!\n\n"
                    f"Текст: {description}",
                    parse_mode="HTML"
                )
            except Exception as e:
                logger.error(f"Не удалось уведомить админа: {e}")
            return

        # 🔥 ПРОВЕРКА ДУБЛЕЙ ЧЕРЕЗ HELPDESK API (с учётом объекта)
        # ВАЖНО: внутри блока async with, пока binding доступен!
        if await check_duplicate_in_helpdesk(description, facility_id=binding.helpdesk_facility_id, minutes=10):
            await message.reply("⚠️ Заявка с таким описанием уже зарегистрирована в последние 10 минут.")
            return

        devices = await helpdesk_client.get_devices(facility_id=binding.helpdesk_facility_id) if binding.helpdesk_facility_id else []
        
        logger.info(f"=== РОБОТЫ НА ОБЪЕКТЕ {binding.helpdesk_facility_id} ===")
        logger.info(f"Всего роботов: {len(devices)}")
        for i, device in enumerate(devices):
            logger.info(f"  Робот {i+1}: Name={device.get('name')}")
        logger.info(f"===========================================")
        
        # Сохраняем значения binding для использования вне блока
        binding_org_id = binding.helpdesk_organization_id
        binding_fac_id = binding.helpdesk_facility_id
    
    if len(devices) == 0:
        ticket_number, error = await create_ticket_in_helpdesk(
            chat_id=chat_id,
            chat_title=chat_title,
            description=description,
            photo_file_id=photo_file_id,
            photo_bytes=None,
            binding_org_id=binding_org_id,
            binding_fac_id=binding_fac_id,
            device_id=None,
            user_id=message.from_user.id,
            username=message.from_user.username,
            robot_name=None,
            bot=bot
        )
        
        if error:
            await message.reply(error)
            return
        
        response_text = (
            f"✅ <b>Обращение зарегистрировано.</b>\n\n"
            f"📋 <b>Номер заявки:</b> {ticket_number}\n"
            f"📊 <b>Статус:</b> Новая\n"
            f"🤖 <b>Робот:</b> Не указан\n\n"
            f"Ваше обращение передано инженеру."
        )
        await message.reply(response_text, parse_mode="HTML")
        return
    
    elif len(devices) == 1:
        device = devices[0]
        device_id = device.get('fms_internal_number')
        robot_name = device.get('name', 'Неизвестный')
        
        ticket_number, error = await create_ticket_in_helpdesk(
            chat_id=chat_id,
            chat_title=chat_title,
            description=description,
            photo_file_id=photo_file_id,
            photo_bytes=None,
            binding_org_id=binding_org_id,
            binding_fac_id=binding_fac_id,
            device_id=device_id,
            user_id=message.from_user.id,
            username=message.from_user.username,
            robot_name=robot_name,
            bot=bot
        )
        
        if error:
            await message.reply(error)
            return
        
        response_text = (
            f"✅ <b>Обращение зарегистрировано.</b>\n\n"
            f"📋 <b>Номер заявки:</b> {ticket_number}\n"
            f"📊 <b>Статус:</b> Новая\n"
            f"🤖 <b>Робот:</b> {robot_name}\n\n"
            f"Ваше обращение передано инженеру."
        )
        await message.reply(response_text, parse_mode="HTML")
        return
    
    else:
        await state.update_data(
            chat_id=chat_id,
            chat_title=chat_title,
            description=description,
            photo_file_id=photo_file_id,
            binding_org_id=binding_org_id,
            binding_fac_id=binding_fac_id,
            devices=[{
                "name": d.get("name", "Без названия"),
                "serial_number": d.get("serial_number"),
                "fms_internal_number": d.get("fms_internal_number"),
                "facility_name": d.get("facility_name"),
                "location": d.get("location") or d.get("address") or d.get("facility_name")
            } for d in devices],
            user_id=message.from_user.id,
            username=message.from_user.username
        )
        
        keyboard_buttons = []
        
        for idx, device in enumerate(devices[:5]):
            button_text = format_robot_button(device)
            
            fms_number = device.get("fms_internal_number")
            if fms_number:
                callback_id = f"fms_{fms_number}"
            else:
                callback_id = f"idx_{idx}"
            
            keyboard_buttons.append([
                InlineKeyboardButton(
                    text=button_text,
                    callback_data=f"select_robot:{callback_id}:{chat_id}"
                )
            ])
        
        keyboard_buttons.append([
            InlineKeyboardButton(
                text="❓ Не знаю / Пропустить",
                callback_data=f"skip_robot:{chat_id}"
            )
        ])
        
        keyboard = InlineKeyboardMarkup(inline_keyboard=keyboard_buttons)
        
        await message.reply(
            f"⚠️ <b>На объекте несколько роботов.</b>\n\n"
            f"Если знаете, с каким роботом проблема — выберите его.\n"
            f"Если не знаете — нажмите <b>«Не знаю»</b>, и мы создадим заявку без привязки к конкретному роботу.",
            reply_markup=keyboard,
            parse_mode="HTML"
        )
        await state.set_state(RobotSelection.waiting_for_robot)
        return


# ==========================================
# ОБРАБОТЧИК ФОТО С ПОДПИСЬЮ
# ==========================================
@router.message(F.chat.type.in_({"group", "supergroup"}), F.photo)
async def handle_group_photo(message: Message, bot: Bot, state: FSMContext):
    """Обработка фото с хэштегом #проблема"""
    
    caption = message.caption or ""
    if '#проблема' not in caption.lower():
        return

    parts = caption.split('#проблема', 1)
    description = parts[1].strip() if len(parts) > 1 else ""
    
    if len(description) < 3:
        await message.reply(
            "⚠️ Слишком короткое описание проблемы.\n\n"
            "Пожалуйста, опишите проблему подробнее (минимум 3 символа).\n"
            "Пример: #проблема Робот не едет и мигает красным индикатором"
        )
        return

    chat_id = message.chat.id
    chat_title = message.chat.title or "Без названия"

    photo = message.photo[-1]
    photo_file_id = photo.file_id
    
    logger.info(f"Получено фото: file_id={photo_file_id}, размер={photo.file_size} байт")

    async with async_session_factory() as session:
        binding_result = await session.execute(
            select(ChatBinding).where(ChatBinding.chat_id == chat_id)
        )
        binding = binding_result.scalars().first()
        
        if not binding or (not binding.helpdesk_organization_id and not binding.helpdesk_facility_id):
            logger.warning(f"Чат {chat_title} ({chat_id}) не привязан к Helpdesk!")
            try:
                await bot.send_message(
                    config.ADMIN_ID,
                    f"⚠️ <b>Внимание!</b>\n\n"
                    f"В группе <b>{chat_title}</b> (ID: {chat_id}) отправлено фото с #проблема,\n"
                    f"но чат не привязан к организации/объекту в Helpdesk!\n\n"
                    f"Описание: {description}",
                    parse_mode="HTML"
                )
            except Exception as e:
                logger.error(f"Не удалось уведомить админа: {e}")
            return

        # 🔥 ПРОВЕРКА ДУБЛЕЙ ЧЕРЕЗ HELPDESK API (с учётом объекта)
        if await check_duplicate_in_helpdesk(description, facility_id=binding.helpdesk_facility_id, minutes=10):
            await message.reply("⚠️ Заявка с таким описанием уже зарегистрирована в последние 10 минут.")
            return

        devices = await helpdesk_client.get_devices(facility_id=binding.helpdesk_facility_id) if binding.helpdesk_facility_id else []
        
        logger.info(f"=== РОБОТЫ НА ОБЪЕКТЕ {binding.helpdesk_facility_id} ===")
        logger.info(f"Всего роботов: {len(devices)}")
        for i, device in enumerate(devices):
            logger.info(f"  Робот {i+1}: Name={device.get('name')}")
        logger.info(f"===========================================")
    
    if len(devices) == 0:
        ticket_number, error = await create_ticket_in_helpdesk(
            chat_id=chat_id,
            chat_title=chat_title,
            description=description,
            photo_file_id=photo_file_id,
            photo_bytes=None,
            binding_org_id=binding.helpdesk_organization_id,
            binding_fac_id=binding.helpdesk_facility_id,
            device_id=None,
            user_id=message.from_user.id,
            username=message.from_user.username,
            robot_name=None,
            bot=bot
        )
        
        if error:
            await message.reply(error)
            return
        
        response_text = (
            f"✅ <b>Обращение зарегистрировано.</b>\n\n"
            f"📋 <b>Номер заявки:</b> {ticket_number}\n"
            f"📊 <b>Статус:</b> Новая\n"
            f"🤖 <b>Робот:</b> Не указан\n"
            f"📎 <b>Фото:</b> Прикреплено\n\n"
            f"Ваше обращение передано инженеру."
        )
        await message.reply(response_text, parse_mode="HTML")
        return
    
    elif len(devices) == 1:
        device = devices[0]
        device_id = device.get('fms_internal_number')
        robot_name = device.get('name', 'Неизвестный')
        
        ticket_number, error = await create_ticket_in_helpdesk(
            chat_id=chat_id,
            chat_title=chat_title,
            description=description,
            photo_file_id=photo_file_id,
            photo_bytes=None,
            binding_org_id=binding.helpdesk_organization_id,
            binding_fac_id=binding.helpdesk_facility_id,
            device_id=device_id,
            user_id=message.from_user.id,
            username=message.from_user.username,
            robot_name=robot_name,
            bot=bot
        )
        
        if error:
            await message.reply(error)
            return
        
        response_text = (
            f"✅ <b>Обращение зарегистрировано.</b>\n\n"
            f"📋 <b>Номер заявки:</b> {ticket_number}\n"
            f"📊 <b>Статус:</b> Новая\n"
            f"🤖 <b>Робот:</b> {robot_name}\n"
            f"📎 <b>Фото:</b> Прикреплено\n\n"
            f"Ваше обращение передано инженеру."
        )
        await message.reply(response_text, parse_mode="HTML")
        return
    
    else:
        await state.update_data(
            chat_id=chat_id,
            chat_title=chat_title,
            description=description,
            photo_file_id=photo_file_id,
            binding_org_id=binding.helpdesk_organization_id,
            binding_fac_id=binding.helpdesk_facility_id,
            devices=[{
                "name": d.get("name", "Без названия"),
                "serial_number": d.get("serial_number"),
                "fms_internal_number": d.get("fms_internal_number"),
                "facility_name": d.get("facility_name"),
                "location": d.get("location") or d.get("address") or d.get("facility_name")
            } for d in devices],
            user_id=message.from_user.id,
            username=message.from_user.username
        )
        
        keyboard_buttons = []
        
        for idx, device in enumerate(devices[:5]):
            button_text = format_robot_button(device)
            
            fms_number = device.get("fms_internal_number")
            if fms_number:
                callback_id = f"fms_{fms_number}"
            else:
                callback_id = f"idx_{idx}"
            
            keyboard_buttons.append([
                InlineKeyboardButton(
                    text=button_text,
                    callback_data=f"select_robot:{callback_id}:{chat_id}"
                )
            ])
        
        keyboard_buttons.append([
            InlineKeyboardButton(
                text="❓ Не знаю / Пропустить",
                callback_data=f"skip_robot:{chat_id}"
            )
        ])
        
        keyboard = InlineKeyboardMarkup(inline_keyboard=keyboard_buttons)
        
        await message.reply(
            f"⚠️ <b>На объекте несколько роботов.</b>\n\n"
            f"Если знаете, с каким роботом проблема — выберите его.\n"
            f"Если не знаете — нажмите <b>«Не знаю»</b>, и мы создадим заявку без привязки к конкретному роботу.",
            reply_markup=keyboard,
            parse_mode="HTML"
        )
        await state.set_state(RobotSelection.waiting_for_robot)
        return


# ==========================================
# CALLBACK: ВЫБОР РОБОТА
# ==========================================
@router.callback_query(RobotSelection.waiting_for_robot, F.data.startswith("select_robot:"))
async def process_robot_selection(callback: CallbackQuery, state: FSMContext):
    """Обработка выбора робота пользователем"""
    await callback.answer()
    
    parts = callback.data.split(":")
    if len(parts) != 3:
        await callback.message.edit_text("❌ Ошибка: некорректный формат данных.")
        await state.clear()
        return
    
    _, device_id_str, chat_id_str = parts
    
    data = await state.get_data()
    if not data:
        await callback.message.edit_text("❌ Ошибка: данные заявки потеряны.")
        await state.clear()
        return
    
    chat_id = int(chat_id_str)
    devices = data.get("devices", [])
    
    if device_id_str.startswith("fms_"):
        fms_number = device_id_str.replace("fms_", "")
        device_id = fms_number
        
        selected_robot = next((d for d in devices if d.get("fms_internal_number") == fms_number), None)
        robot_name = selected_robot.get("name", "Неизвестный") if selected_robot else "Неизвестный"
        
        logger.info(f"Выбран робот по fms_internal_number {fms_number}: {robot_name}")
        
    elif device_id_str.startswith("idx_"):
        try:
            idx = int(device_id_str.replace("idx_", ""))
        except ValueError:
            await callback.message.edit_text("❌ Ошибка: некорректный индекс.")
            await state.clear()
            return
        
        if idx >= len(devices):
            await callback.message.edit_text("❌ Ошибка: робот не найден.")
            await state.clear()
            return
        
        selected_robot = devices[idx]
        robot_name = selected_robot.get("name", "Неизвестный")
        device_id = selected_robot.get("fms_internal_number")
        
        logger.info(f"Выбран робот по индексу {idx}: {robot_name}")
        
    else:
        await callback.message.edit_text("❌ Ошибка: неизвестный формат.")
        await state.clear()
        return
    
    ticket_number, error = await create_ticket_in_helpdesk(
        chat_id=chat_id,
        chat_title=data.get("chat_title"),
        description=data.get("description"),
        photo_file_id=data.get("photo_file_id"),
        photo_bytes=None,
        binding_org_id=data.get("binding_org_id"),
        binding_fac_id=data.get("binding_fac_id"),
        device_id=device_id,
        user_id=data.get("user_id"),
        username=data.get("username"),
        robot_name=robot_name,
        bot=callback.bot
    )
    
    if error:
        await callback.message.edit_text(error)
        await state.clear()
        return
    
    response_text = (
        f"✅ <b>Обращение зарегистрировано.</b>\n\n"
        f"📋 <b>Номер заявки:</b> {ticket_number}\n"
        f"📊 <b>Статус:</b> Новая\n"
        f"🤖 <b>Робот:</b> {robot_name}\n\n"
        f"Ваше обращение передано инженеру."
    )
    
    await callback.message.edit_text(response_text, parse_mode="HTML")
    await state.clear()


# ==========================================
# CALLBACK: ПРОПУСК ВЫБОРА РОБОТА
# ==========================================
@router.callback_query(F.data.startswith("skip_robot:"))
async def process_skip_robot(callback: CallbackQuery, state: FSMContext):
    """Обработка пропуска выбора робота"""
    await callback.answer()
    
    parts = callback.data.split(":")
    if len(parts) != 2:
        await callback.message.edit_text("❌ Ошибка: некорректный формат данных.")
        await state.clear()
        return
    
    _, chat_id_str = parts
    chat_id = int(chat_id_str)
    
    data = await state.get_data()
    
    if not data:
        await callback.message.edit_text("❌ Ошибка: данные заявки потеряны. Создайте заявку заново.")
        await state.clear()
        return
    
    ticket_number, error = await create_ticket_in_helpdesk(
        chat_id=chat_id,
        chat_title=data.get("chat_title"),
        description=data.get("description"),
        photo_file_id=data.get("photo_file_id"),
        photo_bytes=None,
        binding_org_id=data.get("binding_org_id"),
        binding_fac_id=data.get("binding_fac_id"),
        device_id=None,
        user_id=data.get("user_id"),
        username=data.get("username"),
        robot_name=None,
        bot=callback.bot
    )
    
    if error:
        await callback.message.edit_text(error)
        await state.clear()
        return
    
    response_text = (
        f"✅ <b>Обращение зарегистрировано.</b>\n\n"
        f"📋 <b>Номер заявки:</b> {ticket_number}\n"
        f"📊 <b>Статус:</b> Новая\n"
        f"🤖 <b>Робот:</b> Не указан\n\n"
        f"Ваше обращение передано инженеру."
    )
    
    await callback.message.edit_text(response_text, parse_mode="HTML")
    await state.clear()