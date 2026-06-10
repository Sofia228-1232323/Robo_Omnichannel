from aiogram import Router, F, Bot
from aiogram.types import Message
from sqlalchemy import select, func
from datetime import datetime, timedelta
import logging

from app.database.models import Ticket, ChatBinding, Object, Organization, Robot, Log, Priority, TicketStatus
from app.database.db import async_session_factory
from app.config import config

router = Router()
logger = logging.getLogger("robo_support_bot")

@router.message(F.chat.type.in_({"group", "supergroup"}), F.text)
async def handle_group_message(message: Message, bot: Bot):
    # 1. Проверяем наличие хэштега
    if '#проблема' not in message.text.lower():
        return

    # 2. Парсим описание проблемы
    parts = message.text.split('#проблема', 1)
    description = parts[1].strip() if len(parts) > 1 else ""
    
    # 🔥 НОВОЕ: Проверка минимальной длины описания (10 символов) 
    if len(description) < 3:
        await message.reply(
            "️ Слишком короткое описание проблемы.\n\n"
            "Пожалуйста, опишите проблему подробнее (минимум 3 символов).\n"
            "Пример: #проблема Робот не едет и мигает красным индикатором"
        )
        return

    chat_id = message.chat.id
    chat_title = message.chat.title or "Без названия"

    # 🔥 НОВОЕ: Проверка на дубликаты (последние 10 минут) 🔥
    async with async_session_factory() as session:
        ten_minutes_ago = datetime.now() - timedelta(minutes=10)
        duplicate_check = await session.execute(
            select(Ticket).where(
                Ticket.chat_id == chat_id,
                Ticket.description == description,
                Ticket.created_at >= ten_minutes_ago
            )
        )
        if duplicate_check.scalar_one_or_none():
            await message.reply("⚠️ Заявка с таким описанием уже зарегистрирована в последние 10 минут.")
            return

        # 3. Получаем photo_file_id (если есть фото с подписью)
    photo_file_id = None
    if message.photo:
        photo_file_id = message.photo[-1].file_id
        logger.info(f"Получено фото с подписью #проблема")

    async with async_session_factory() as session:
        # 4. Ищем привязку чата
        binding_result = await session.execute(
            select(ChatBinding).where(ChatBinding.chat_id == chat_id)
        )
        binding = binding_result.scalars().first()  # Безопасный метод
        
        # Логируем для отладки
        if binding:
            logger.info(f"Найдена привязка для чата {chat_id}: org_id={binding.organization_id}, obj_id={binding.object_id}")
        else:
            logger.warning(f"Привязка для чата {chat_id} не найдена")

        if not binding:
            logger.warning(f"Чат {chat_title} ({chat_id}) не привязан к объекту!")
            try:
                await bot.send_message(
                    config.ADMIN_ID,
                    f"⚠️ <b>Внимание!</b>\n\n"
                    f"В группе <b>{chat_title}</b> (ID: {chat_id}) написано '#проблема',\n"
                    f"но чат не привязан к объекту!\n\n"
                    f"Текст: {description}",
                    parse_mode="HTML"
                )
            except Exception as e:
                logger.error(f"Не удалось уведомить админа: {e}")
            return

        # 5. Получаем данные объекта и организации
        obj = None
        obj_name = "Не указан"
        obj_address = "Не указан"
        
        # Сначала загружаем объект, если он привязан
        if binding.object_id:
            obj_result = await session.execute(select(Object).where(Object.id == binding.object_id))
            obj = obj_result.scalar_one()
            obj_name = obj.name
            obj_address = obj.address
            
            # Организацию берём из объекта (так надёжнее)
            org_result = await session.execute(
                select(Organization).where(Organization.id == obj.organization_id)
            )
            org = org_result.scalar_one()
            
        # Если объект не привязан, но привязана организация — берём только организацию
        elif binding.organization_id:
            org_result = await session.execute(
                select(Organization).where(Organization.id == binding.organization_id)
            )
            org = org_result.scalar_one()
            
        else:
            # На всякий случай, если вообще ничего нет (хотя этого быть не должно)
            logger.error(f"Привязка чата {chat_id} повреждена: нет ни объекта, ни организации")
            return

        # 6. Проверяем роботов
        robot_model = None
        serial_number = None
        need_robot_clarification = False
        
        if obj:
            robots = await session.execute(select(Robot).where(Robot.object_id == obj.id))
            robots = robots.scalars().all()

            if len(robots) == 1:
                robot_model = robots[0].model
                serial_number = robots[0].serial_number
                logger.info(f"Автозаполнение: {robot_model} ({serial_number})")
            elif len(robots) > 1:
                # Несколько роботов — ставим флаг 
                need_robot_clarification = True
                logger.info(f"На объекте {len(robots)} роботов — требуется уточнение")

        # 7. Создаем тикет
        new_ticket = Ticket(
            chat_id=chat_id,
            object_id=binding.object_id,
            organization=org.name,
            address=obj_address if obj_address else org.name,
            robot_model=robot_model,
            serial_number=serial_number,
            description=description,
            photo_file_id=photo_file_id,
            user_id=message.from_user.id,
            username=message.from_user.username,
            priority=Priority.CRITICAL,
            status=TicketStatus.NEW,
            need_robot_clarification=need_robot_clarification,
            external_ticket_id=None
        )
        session.add(new_ticket)
        await session.commit()
        await session.refresh(new_ticket)

        # Формируем номер заявки (T-{id})
        ticket_number = f"T-{new_ticket.id}"

        # 8. Записываем в логи (расширенное логирование)
        log_details = (
            f"Создана заявка #{ticket_number} для {org.name}. "
            f"Описание: {description[:100]}{'...' if len(description) > 100 else ''}. "
            f"Робот: {robot_model or 'НЕ ОПРЕДЕЛЕН'}. "
            f"Фото: {'да' if photo_file_id else 'нет'}."
        )
        log_entry = Log(
            action_type="create_ticket",
            user_id=message.from_user.id,
            chat_id=chat_id,
            details=log_details
        )
        session.add(log_entry)
        await session.commit()

    # 9. Отвечаем пользователю
    response_text = (
        f"✅ <b>Обращение зарегистрировано.</b>\n\n"
        f"📋 <b>Номер заявки:</b> {ticket_number}\n"
        f"📊 <b>Статус:</b> Новая\n"
    )
    
    if need_robot_clarification:
        response_text += f"⚠️ <b>Требуется уточнение робота</b> (на объекте несколько роботов)\n"
    
    response_text += f"\nВаше обращение передано инженеру."

    await message.reply(response_text, parse_mode="HTML")