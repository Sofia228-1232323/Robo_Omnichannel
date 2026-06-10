from aiogram import Router, F
from aiogram.filters import Command
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton
from sqlalchemy import select, func, delete
from datetime import datetime, timedelta
import logging

from app.database.models import Object, Organization, ChatBinding, Log, Ticket, Robot
from app.database.db import async_session_factory
from app.config import config
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup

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
            InlineKeyboardButton(text="Объекты", callback_data="menu_objects"),
        ],
        [
            InlineKeyboardButton(text="Логи", callback_data="menu_logs"),
        ],
        [
            InlineKeyboardButton(text="Справочники", callback_data="menu_catalogs"),
        ],
    ])


def get_catalogs_menu_keyboard() -> InlineKeyboardMarkup:
    """Подменю справочников"""
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="Добавить организацию", callback_data="menu_add_org")],
        [InlineKeyboardButton(text="Добавить объект", callback_data="menu_add_object")],
        [InlineKeyboardButton(text="Добавить робота", callback_data="menu_add_robot")],
        [InlineKeyboardButton(text="Назад", callback_data="menu_main")],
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
    "<i>Примечание:</i> Команды /attach и /unbind выполняются в группах"
)


# Вспомогательная функция для безопасного удаления сообщений
async def safe_delete(message: Message):
    """Удаляет сообщение только если это группа"""
    if message.chat.type in ["group", "supergroup"]:
        try:
            await message.delete()
        except Exception:
            pass



# ==========================================
# ГЛАВНОЕ МЕНЮ (навигация через кнопки)
# ==========================================
@router.message(Command("menu"))
async def cmd_menu(message: Message, is_admin: bool):
    """Команда /menu — показывает главное меню"""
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


# --- Обработчики кнопок главного меню ---

@router.callback_query(F.data == "menu_main")
async def cb_menu_main(query: CallbackQuery, is_admin: bool):
    """Возврат в главное меню"""
    if not is_admin:
        await query.answer("Нет прав", show_alert=True)
        return
    await query.message.edit_text(MAIN_MENU_TEXT, reply_markup=get_main_menu_keyboard(), parse_mode="HTML")
    await query.answer()


# ==========================================
# УНИВЕРСАЛЬНЫЕ ФУНКЦИИ (для команд и кнопок)
# ==========================================

def create_progress_bar(current: int, total: int, width: int = 15) -> str:
    """Создает текстовый прогресс-бар"""
    if total == 0:
        return "[---------------] 0%"
    filled = int(width * current / total)
    bar = "█" * filled + "-" * (width - filled)
    percent = int(100 * current / total)
    return f"[{bar}] {percent}%"


async def get_stats_text() -> str:
    """Получает текст статистики (универсальная функция)"""
    async with async_session_factory() as session:
        total = await session.execute(select(func.count(Ticket.id)))
        total_count = total.scalar()

        status_query = await session.execute(
            select(Ticket.status, func.count(Ticket.id)).group_by(Ticket.status)
        )
        status_counts = dict(status_query.all())

        today = datetime.now().date()
        today_query = await session.execute(
            select(func.count(Ticket.id)).where(func.date(Ticket.created_at) == today)
        )
        today_count = today_query.scalar()

        week_ago = datetime.now() - timedelta(days=7)
        week_query = await session.execute(
            select(func.count(Ticket.id)).where(Ticket.created_at >= week_ago)
        )
        week_count = week_query.scalar()

    stats_text = (
        "<b>Статистика заявок</b>\n"
        "━━━━━━━━━━━━━━━━━━━━━\n\n"
        f"<b>Всего заявок:</b> {total_count}\n"
        f"<b>За сегодня:</b> {today_count}\n"
        f"<b>За неделю:</b> {week_count}\n\n"
        "<b>Распределение по статусам:</b>\n"
    )

    for status, count in status_counts.items():
        stats_text += f"{status.value}: {create_progress_bar(count, total_count)} ({count})\n"

    return stats_text


async def get_objects_text() -> str:
    """Получает текст списка объектов"""
    async with async_session_factory() as session:
        orgs_result = await session.execute(select(Organization).order_by(Organization.name))
        organizations = orgs_result.scalars().all()
        
        bindings_result = await session.execute(select(ChatBinding))
        bindings = bindings_result.scalars().all()
        org_bindings = {b.organization_id: b.chat_id for b in bindings if b.organization_id}

    if not organizations:
        return "База данных пуста."

    text = "<b>Организации, объекты и роботы:</b>\n\n"
    
    
    for org in organizations:
        objects_result = await session.execute(
            select(Object).where(Object.organization_id == org.id).order_by(Object.name)
        )
        objects = objects_result.scalars().all()
        
        org_chat = org_bindings.get(org.id)
        
        text += f"<b>{org.name}</b>"
        if org_chat:
            text += f" [Чат: <code>{org_chat}</code>]"
        text += "\n"
        
        for obj in objects:
            robots_result = await session.execute(
                select(Robot).where(Robot.object_id == obj.id)
            )
            robots = robots_result.scalars().all()
            
            text += f"  <b>{obj.name}</b> ({obj.address})\n"
            
            if robots:
                for robot in robots:
                    text += f"    - {robot.model} (SN: {robot.serial_number})\n"
            else:
                text += f"    Роботы не добавлены\n"
        
        text += "\n"

    return text


async def get_logs_text() -> str:
    """Получает текст логов (универсальная функция)"""
    async with async_session_factory() as session:
        result = await session.execute(select(Log).order_by(Log.id.desc()).limit(5))
        logs = result.scalars().all()

    if not logs:
        return "Логи пусты."

    text = "<b>Последние 5 действий в системе</b>\n"
    text += "━━━━━━━━━━━━━━━━━━━━━\n\n"
    for log in logs:
        time = log.timestamp.strftime("%d.%m %H:%M")
        text += f"[{time}] {log.action_type}\n"
        if log.details:
            text += f"   {log.details}\n"
        text += "\n"

    return text


# ==========================================
# КОМАНДЫ (используют универсальные функции)
# ==========================================

@router.message(Command("stats"))
async def cmd_stats(message: Message, is_admin: bool):
    """Команда /stats"""
    if not is_admin:
        await safe_delete(message)
        return

    await safe_delete(message)
    stats_text = await get_stats_text()
    
    await message.bot.send_message(
        message.from_user.id,
        stats_text,
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="Назад", callback_data="menu_main")]
        ]),
        parse_mode="HTML"
    )


@router.message(Command("objects"))
async def cmd_objects(message: Message, is_admin: bool):
    """Команда /objects"""
    if not is_admin:
        await safe_delete(message)
        return

    await safe_delete(message)
    objects_text = await get_objects_text()
    
    await message.bot.send_message(
        message.from_user.id,
        objects_text,
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="Назад", callback_data="menu_main")]
        ]),
        parse_mode="HTML"
    )


@router.message(Command("logs"))
async def cmd_logs(message: Message, is_admin: bool):
    """Команда /logs"""
    if not is_admin:
        await safe_delete(message)
        return

    await safe_delete(message)
    logs_text = await get_logs_text()
    
    await message.bot.send_message(
        message.from_user.id,
        logs_text,
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="Назад", callback_data="menu_main")]
        ]),
        parse_mode="HTML"
    )


# ==========================================
# КНОПКИ МЕНЮ (используют те же функции)
# ==========================================

@router.callback_query(F.data == "menu_stats")
async def cb_menu_stats(query: CallbackQuery, is_admin: bool):
    """Кнопка меню 'Статистика'"""
    if not is_admin:
        await query.answer("Нет прав", show_alert=True)
        return
    
    stats_text = await get_stats_text()
    await query.message.edit_text(
        stats_text,
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="Назад", callback_data="menu_main")]
        ]),
        parse_mode="HTML"
    )
    await query.answer()


@router.callback_query(F.data == "menu_objects")
async def cb_menu_objects(query: CallbackQuery, is_admin: bool):
    """Кнопка меню 'Объекты'"""
    if not is_admin:
        await query.answer("Нет прав", show_alert=True)
        return
    
    objects_text = await get_objects_text()  # 🔥 Без распаковки!
    await query.message.edit_text(
        objects_text,
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="Назад", callback_data="menu_main")]
        ]),
        parse_mode="HTML"
    )
    await query.answer()


@router.callback_query(F.data == "menu_logs")
async def cb_menu_logs(query: CallbackQuery, is_admin: bool):
    """Кнопка меню 'Логи'"""
    if not is_admin:
        await query.answer("Нет прав", show_alert=True)
        return
    
    logs_text = await get_logs_text()
    await query.message.edit_text(
        logs_text,
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="Назад", callback_data="menu_main")]
        ]),
        parse_mode="HTML"
    )
    await query.answer()

@router.callback_query(F.data == "menu_catalogs")
async def cb_menu_catalogs(query: CallbackQuery, is_admin: bool):
    """Подменю справочников"""
    if not is_admin:
        await query.answer("Нет прав", show_alert=True)
        return
    await query.message.edit_text(
        "<b>Справочники</b>\n"
        "━━━━━━━━━━━━━━━━━━━━━\n\n"
        "Выберите действие:",
        reply_markup=get_catalogs_menu_keyboard(),
        parse_mode="HTML"
    )
    await query.answer()





# --- Обработчики кнопок подменю "Справочники" ---

@router.callback_query(F.data == "menu_add_org")
async def cb_menu_add_org(query: CallbackQuery, state: FSMContext, is_admin: bool):
    """Запуск добавления организации из меню"""
    if not is_admin:
        await query.answer("Нет прав", show_alert=True)
        return
    await query.message.edit_text(
        "<b>Добавление организации</b>\n\n"
        "Введите название организации:",
        parse_mode="HTML"
    )
    await state.set_state(AddOrgState.waiting_for_name)
    await query.answer()


@router.callback_query(F.data == "menu_add_object")
async def cb_menu_add_object(query: CallbackQuery, state: FSMContext, is_admin: bool):
    """Запуск добавления объекта из меню"""
    if not is_admin:
        await query.answer("Нет прав", show_alert=True)
        return

    async with async_session_factory() as session:
        result = await session.execute(select(Organization).order_by(Organization.name))
        orgs = result.scalars().all()

    if not orgs:
        await query.message.edit_text(
            "[ВНИМАНИЕ] Сначала добавьте организацию через /add_org",
            reply_markup=get_back_keyboard()
        )
        await query.answer()
        return

    keyboard = InlineKeyboardMarkup(inline_keyboard=[])
    for org in orgs:
        keyboard.inline_keyboard.append([
            InlineKeyboardButton(text=org.name, callback_data=f"add_obj_org_{org.id}")
        ])
    keyboard.inline_keyboard.append([InlineKeyboardButton(text="Назад", callback_data="menu_catalogs")])

    await query.message.edit_text(
        "<b>Добавление объекта</b>\n\nВыберите организацию:",
        reply_markup=keyboard,
        parse_mode="HTML"
    )
    await state.set_state(AddObjectState.waiting_for_org)
    await query.answer()


@router.callback_query(F.data == "menu_add_robot")
async def cb_menu_add_robot(query: CallbackQuery, state: FSMContext, is_admin: bool):
    """Запуск добавления робота из меню"""
    if not is_admin:
        await query.answer("Нет прав", show_alert=True)
        return

    async with async_session_factory() as session:
        result = await session.execute(select(Organization).order_by(Organization.name))
        orgs = result.scalars().all()

    if not orgs:
        await query.message.edit_text(
            "[ВНИМАНИЕ] Сначала добавьте организацию через /add_org",
            reply_markup=get_back_keyboard()
        )
        await query.answer()
        return

    keyboard = InlineKeyboardMarkup(inline_keyboard=[])
    for org in orgs:
        keyboard.inline_keyboard.append([
            InlineKeyboardButton(text=org.name, callback_data=f"add_robot_org_{org.id}")
        ])
    keyboard.inline_keyboard.append([InlineKeyboardButton(text="Назад", callback_data="menu_catalogs")])

    await query.message.edit_text(
        "<b>Добавление робота</b>\n\nВыберите организацию:",
        reply_markup=keyboard,
        parse_mode="HTML"
    )
    await state.set_state(AddRobotState.waiting_for_object)
    await query.answer()



# ==========================================
# 1. КОМАНДА /attach (Привязка чата)
# ==========================================
@router.message(Command("attach"), F.chat.type.in_({"group", "supergroup"}))
async def cmd_attach(message: Message, is_admin: bool):
    if not is_admin:
        await safe_delete(message)
        return

    await safe_delete(message)

    chat_id = message.chat.id
    chat_title = message.chat.title

    async with async_session_factory() as session:
        result = await session.execute(select(Organization).order_by(Organization.name))
        orgs = result.scalars().all()

    if not orgs:
        await message.bot.send_message(message.from_user.id, "[ВНИМАНИЕ] Список организаций пуст.")
        return

    keyboard = InlineKeyboardMarkup(inline_keyboard=[])
    for org in orgs:
        btn_text = org.name[:60]
        keyboard.inline_keyboard.append([
            InlineKeyboardButton(text=btn_text, callback_data=f"bind_select_org_{chat_id}_{org.id}")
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

    async with async_session_factory() as session:
        org = await session.execute(select(Organization).where(Organization.id == org_id))
        org = org.scalar_one()
        
        objects_count = await session.execute(
            select(func.count(Object.id)).where(Object.organization_id == org_id)
        )
        objects_count = objects_count.scalar()
        
        result = await session.execute(select(ChatBinding).where(ChatBinding.chat_id == chat_id))
        binding = result.scalar_one_or_none()

        if objects_count == 1:
            single_obj = await session.execute(select(Object).where(Object.organization_id == org_id))
            single_obj = single_obj.scalar_one()
            
            if binding:
                binding.organization_id = org_id
                binding.object_id = single_obj.id
                action = f"обновлена (организация: {org.name}, объект: {single_obj.name})"
            else:
                binding = ChatBinding(chat_id=chat_id, organization_id=org_id, object_id=single_obj.id)
                action = f"создана (организация: {org.name}, объект: {single_obj.name})"
                session.add(binding)
                
            log_entry = Log(action_type="attach_chat", user_id=query.from_user.id, chat_id=chat_id, details=f"Привязка {action}")
            session.add(log_entry)
            await session.commit()
            
            await query.message.edit_text(f"[OK] Привязка чата (ID: {chat_id}) успешно {action}!")
            await query.answer("Объект выбран автоматически")

        elif objects_count > 1:
            objs_result = await session.execute(
                select(Object).where(Object.organization_id == org_id).order_by(Object.name)
            )
            objs = objs_result.scalars().all()
            
            keyboard = InlineKeyboardMarkup(inline_keyboard=[])
            for obj in objs:
                btn_text = obj.name[:60]
                if len(btn_text) > 60:
                    btn_text = btn_text[:57] + "..."
                keyboard.inline_keyboard.append([
                    InlineKeyboardButton(text=btn_text, callback_data=f"bind_final_obj_{chat_id}_{org_id}_{obj.id}")
                ])
                
            await query.message.edit_text(
                f"<b>{org.name}</b>\nВыберите объект:", 
                reply_markup=keyboard, 
                parse_mode="HTML"
            )
            await query.answer()
            
        else:
            if binding:
                binding.organization_id = org_id
                binding.object_id = None
                action = f"обновлена (организация: {org.name})"
            else:
                binding = ChatBinding(chat_id=chat_id, organization_id=org_id, object_id=None)
                action = f"создана (организация: {org.name})"
                session.add(binding)
                
            log_entry = Log(action_type="attach_chat", user_id=query.from_user.id, chat_id=chat_id, details=f"Привязка {action}")
            session.add(log_entry)
            await session.commit()
            
            await query.message.edit_text(f"[OK] Привязка чата (ID: {chat_id}) успешно {action}!")
            await query.answer()


@router.callback_query(F.data.regexp(r"^bind_final_obj_(-?\d+)_(\d+)_(\d+)$"))
async def cb_bind_final_obj(query: CallbackQuery, is_admin: bool):
    if not is_admin:
        await query.answer("Нет прав", show_alert=True)
        return

    parts = query.data.split("_")
    chat_id = int(parts[3])
    org_id = int(parts[4])
    obj_id = int(parts[5])

    async with async_session_factory() as session:
        obj = await session.execute(select(Object).where(Object.id == obj_id))
        obj = obj.scalar_one()
        
        result = await session.execute(select(ChatBinding).where(ChatBinding.chat_id == chat_id))
        binding = result.scalar_one_or_none()

        if binding:
            binding.object_id = obj_id
            binding.organization_id = obj.organization_id
            action = f"обновлена (объект: {obj.name})"
        else:
            binding = ChatBinding(chat_id=chat_id, object_id=obj_id, organization_id=obj.organization_id)
            action = f"создана (объект: {obj.name})"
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
# 4. КОМАНДА /unbind (Отвязать чат)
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
# FSM ДЛЯ ДОБАВЛЕНИЯ СПРАВОЧНИКОВ
# ==========================================
class AddOrgState(StatesGroup):
    waiting_for_name = State()

class AddObjectState(StatesGroup):
    waiting_for_org = State()
    waiting_for_name = State()
    waiting_for_address = State()

class AddRobotState(StatesGroup):
    waiting_for_object = State()
    waiting_for_model = State()
    waiting_for_serial = State()

# ==========================================
# 6. КОМАНДА /add_org (Добавить организацию)
# ==========================================
@router.message(Command("add_org"))
async def cmd_add_org(message: Message, state: FSMContext, is_admin: bool):
    if not is_admin:
        await safe_delete(message)
        return

    await safe_delete(message)
    
    await message.bot.send_message(
        message.from_user.id,
        "<b>Добавление организации</b>\n\n"
        "Введите название организации:",
        parse_mode="HTML"
    )
    await state.set_state(AddOrgState.waiting_for_name)

@router.message(AddOrgState.waiting_for_name)
async def process_add_org(message: Message, state: FSMContext):
    org_name = message.text.strip()
    
    async with async_session_factory() as session:
        existing = await session.execute(select(Organization).where(Organization.name == org_name))
        if existing.scalar_one_or_none():
            await message.reply(f"[ВНИМАНИЕ] Организация '{org_name}' уже существует!")
            await state.clear()
            return
        
        new_org = Organization(name=org_name)
        session.add(new_org)
        await session.commit()
        await session.refresh(new_org)
        
        log_entry = Log(
            action_type="add_organization",
            user_id=message.from_user.id,
            details=f"Добавлена организация: {org_name} (ID: {new_org.id})"
        )
        session.add(log_entry)
        await session.commit()

    await message.reply(f"[OK] Организация '{org_name}' успешно добавлена! (ID: {new_org.id})")
    await state.clear()

# ==========================================
# 7. КОМАНДА /add_object (Добавить объект)
# ==========================================
@router.message(Command("add_object"))
async def cmd_add_object(message: Message, state: FSMContext, is_admin: bool):
    if not is_admin:
        await safe_delete(message)
        return

    await safe_delete(message)

    async with async_session_factory() as session:
        result = await session.execute(select(Organization).order_by(Organization.name))
        orgs = result.scalars().all()

    if not orgs:
        await message.bot.send_message(message.from_user.id, "[ВНИМАНИЕ] Сначала добавьте организацию через /add_org")
        return

    keyboard = InlineKeyboardMarkup(inline_keyboard=[])
    for org in orgs:
        keyboard.inline_keyboard.append([
            InlineKeyboardButton(text=org.name, callback_data=f"add_obj_org_{org.id}")
        ])

    await message.bot.send_message(
        message.from_user.id,
        "<b>Добавление объекта</b>\n\n"
        "Выберите организацию:",
        reply_markup=keyboard,
        parse_mode="HTML"
    )
    await state.set_state(AddObjectState.waiting_for_org)

@router.callback_query(F.data.startswith("add_obj_org_"))
async def cb_add_obj_org(query: CallbackQuery, state: FSMContext, is_admin: bool):
    if not is_admin:
        await query.answer("Нет прав", show_alert=True)
        return

    org_id = int(query.data.replace("add_obj_org_", ""))
    await state.update_data(org_id=org_id)
    await state.set_state(AddObjectState.waiting_for_name)
    
    await query.message.edit_text("Введите название объекта:")
    await query.answer()

@router.message(AddObjectState.waiting_for_name)
async def process_add_obj_name(message: Message, state: FSMContext):
    await state.update_data(obj_name=message.text.strip())
    await state.set_state(AddObjectState.waiting_for_address)
    await message.reply("Введите адрес объекта:")

@router.message(AddObjectState.waiting_for_address)
async def process_add_obj_address(message: Message, state: FSMContext):
    user_data = await state.get_data()
    org_id = user_data['org_id']
    obj_name = user_data['obj_name']
    address = message.text.strip()

    async with async_session_factory() as session:
        new_obj = Object(name=obj_name, address=address, organization_id=org_id)
        session.add(new_obj)
        await session.commit()
        await session.refresh(new_obj)

        log_entry = Log(
            action_type="add_object",
            user_id=message.from_user.id,
            details=f"Добавлен объект: {obj_name} (ID: {new_obj.id})"
        )
        session.add(log_entry)
        await session.commit()

    await message.reply(f"[OK] Объект '{obj_name}' успешно добавлен! (ID: {new_obj.id})")
    await state.clear()

# ==========================================
# 8. КОМАНДА /add_robot (Добавить робота)
# ==========================================
@router.message(Command("add_robot"))
async def cmd_add_robot(message: Message, state: FSMContext, is_admin: bool):
    if not is_admin:
        await safe_delete(message)
        return

    await safe_delete(message)

    async with async_session_factory() as session:
        result = await session.execute(select(Organization).order_by(Organization.name))
        orgs = result.scalars().all()

    if not orgs:
        await message.bot.send_message(message.from_user.id, "[ВНИМАНИЕ] Сначала добавьте организацию через /add_org")
        return

    keyboard = InlineKeyboardMarkup(inline_keyboard=[])
    for org in orgs:
        keyboard.inline_keyboard.append([
            InlineKeyboardButton(text=org.name, callback_data=f"add_robot_org_{org.id}")
        ])

    await message.bot.send_message(
        message.from_user.id,
        "<b>Добавление робота</b>\n\n"
        "Выберите организацию:",
        reply_markup=keyboard,
        parse_mode="HTML"
    )
    await state.set_state(AddRobotState.waiting_for_object)

@router.callback_query(F.data.startswith("add_robot_org_"))
async def cb_add_robot_org(query: CallbackQuery, state: FSMContext, is_admin: bool):
    if not is_admin:
        await query.answer("Нет прав", show_alert=True)
        return

    org_id = int(query.data.replace("add_robot_org_", ""))
    await state.update_data(org_id=org_id)
    
    async with async_session_factory() as session:
        objects_result = await session.execute(
            select(Object).where(Object.organization_id == org_id).order_by(Object.name)
        )
        objects = objects_result.scalars().all()
        
        org_result = await session.execute(select(Organization).where(Organization.id == org_id))
        org = org_result.scalar_one()

    if len(objects) == 1:
        await state.update_data(obj_id=objects[0].id)
        await state.set_state(AddRobotState.waiting_for_model)
        await query.message.edit_text(
            f"Организация: <b>{org.name}</b>\n"
            f"Объект: <b>{objects[0].name}</b> (выбран автоматически)\n\n"
            f"Введите модель робота:",
            parse_mode="HTML"
        )
        await query.answer("Объект выбран автоматически")
        
    elif len(objects) > 1:
        keyboard = InlineKeyboardMarkup(inline_keyboard=[])
        for obj in objects:
            btn_text = obj.name[:60]
            if len(btn_text) > 60:
                btn_text = btn_text[:57] + "..."
            keyboard.inline_keyboard.append([
                InlineKeyboardButton(text=btn_text, callback_data=f"add_robot_obj_{org_id}_{obj.id}")
            ])
        
        await query.message.edit_text(
            f"Организация: <b>{org.name}</b>\n"
            f"Выберите объект:",
            reply_markup=keyboard,
            parse_mode="HTML"
        )
        await query.answer()
    else:
        await query.message.edit_text(
            f"[ВНИМАНИЕ] У организации '{org.name}' нет объектов!\n"
            f"Сначала добавьте объект через /add_object"
        )
        await query.answer()


@router.callback_query(F.data.regexp(r"^add_robot_obj_(\d+)_(\d+)$"))
async def cb_add_robot_obj_select(query: CallbackQuery, state: FSMContext, is_admin: bool):
    if not is_admin:
        await query.answer("Нет прав", show_alert=True)
        return

    parts = query.data.split("_")
    org_id = int(parts[3])
    obj_id = int(parts[4])
    
    await state.update_data(org_id=org_id, obj_id=obj_id)
    await state.set_state(AddRobotState.waiting_for_model)
    
    async with async_session_factory() as session:
        obj_result = await session.execute(select(Object).where(Object.id == obj_id))
        obj = obj_result.scalar_one()
    
    await query.message.edit_text(
        f"Объект: <b>{obj.name}</b>\n\n"
        f"Введите модель робота:",
        parse_mode="HTML"
    )
    await query.answer()


@router.message(AddRobotState.waiting_for_model)
async def process_add_robot_model(message: Message, state: FSMContext):
    await state.update_data(model=message.text.strip())
    await state.set_state(AddRobotState.waiting_for_serial)
    await message.reply("Введите серийный номер робота:")


@router.message(AddRobotState.waiting_for_serial)
async def process_add_robot_serial(message: Message, state: FSMContext):
    user_data = await state.get_data()
    obj_id = user_data['obj_id']
    model = user_data['model']
    serial = message.text.strip()

    async with async_session_factory() as session:
        existing = await session.execute(select(Robot).where(Robot.serial_number == serial))
        if existing.scalar_one_or_none():
            await message.reply(f"[ВНИМАНИЕ] Робот с серийным номером '{serial}' уже существует!")
            await state.clear()
            return

        new_robot = Robot(model=model, serial_number=serial, object_id=obj_id)
        session.add(new_robot)
        await session.commit()
        await session.refresh(new_robot)

        log_entry = Log(
            action_type="add_robot",
            user_id=message.from_user.id,
            details=f"Добавлен робот: {model} (SN: {serial}, ID: {new_robot.id})"
        )
        session.add(log_entry)
        await session.commit()

    await message.reply(f"[OK] Робот '{model}' (SN: {serial}) успешно добавлен! (ID: {new_robot.id})")
    await state.clear()

# ==========================================
# 9. КОМАНДА /chat_info (Информация о привязке чата)
# ==========================================
@router.message(Command("chat_info"), F.chat.type.in_({"group", "supergroup"}))
async def cmd_chat_info(message: Message, is_admin: bool):
    if not is_admin:
        await safe_delete(message)
        return

    await safe_delete(message)

    chat_id = message.chat.id
    chat_title = message.chat.title

    async with async_session_factory() as session:
        binding = await session.execute(
            select(ChatBinding).where(ChatBinding.chat_id == chat_id)
        )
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

        org = None
        if binding.organization_id:
            org_result = await session.execute(select(Organization).where(Organization.id == binding.organization_id))
            org = org_result.scalar_one()

        obj = None
        if binding.object_id:
            obj_result = await session.execute(select(Object).where(Object.id == binding.object_id))
            obj = obj_result.scalar_one()

        robots_count = 0
        if obj:
            robots_result = await session.execute(select(func.count(Robot.id)).where(Robot.object_id == obj.id))
            robots_count = robots_result.scalar()

        text = f"<b>Информация о чате</b>\n\n"
        text += f"Чат: {chat_title} (ID: {chat_id})\n\n"
        
        if org:
            text += f"<b>Организация:</b> {org.name}\n"
        else:
            text += f"<b>Организация:</b> Не указана\n"
        
        if obj:
            text += f"<b>Объект:</b> {obj.name} ({obj.address})\n"
        else:
            text += f"<b>Объект:</b> Не указан\n"
        
        text += f"<b>Роботов:</b> {robots_count}\n"

    await message.bot.send_message(message.from_user.id, text, parse_mode="HTML")