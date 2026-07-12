from models import *
from database import Base, get_session, engine
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
import asyncio
from datetime import datetime


async def add_user(user_id: int, username: str, created_at):
    """Добавляет пользователя, если его ещё нет (идемпотентно, без ошибки на дубликат)."""
    async with get_session() as session:
        stmt = (
            pg_insert(users)
            .values(user_id=user_id, username=username, created_at=created_at)
            .on_conflict_do_nothing()
        )
        await session.execute(stmt)
        await session.commit()

async def get_user(user_id: int):
    """Возвращает пользователя по его user_id."""
    async with get_session() as session:
        query = select(users).where(users.user_id == user_id)
        result = await session.execute(query)
        return result.scalar_one_or_none()

async def add_message(user_id: int, chat_id: int, reply_to: str, forward_from: str, forward_date: datetime, text: str, received_at: datetime, batch_id: int):
    """Добавляет новое сообщение в базу данных."""
    async with get_session() as session:
        message = messages(user_id=user_id, chat_id=chat_id, reply_to=reply_to,
                           forward_from=forward_from, forward_date=forward_date,
                           text=text, received_at=received_at, batch_id=batch_id)
        session.add(message)
        await session.commit()
        return message

async def get_messages_by_user_batch(user_id: int, batch_id: int):
    """Возвращает все сообщения пользователя по его user_id и batch_id."""
    async with get_session() as session:
        query = select(messages).where(messages.user_id == user_id, messages.batch_id == batch_id)
        messages_list = await session.execute(query)
        # messages_list = await session.query(messages).filter(messages.user_id == user_id, messages.batch_id == batch_id).all()
        return messages_list.scalars().all()

async def add_summary(user_id: int, batch_id: int, summary_text: str, model: str):
    """Добавляет новый summary в базу данных."""
    async with get_session() as session:
        # summary_applicants = await session.query(messages).filter(messages.user_id == user_id, messages.batch_id == batch_id).all()
        # for applicant in summary_applicants:
        #     applicant.summarized = True
        query = select(messages).where(messages.user_id == user_id, messages.batch_id == batch_id)
        summary_applicants = await session.execute(query)
        for applicant in summary_applicants.scalars():
            applicant.summarized = True
        summary = summaries(user_id=user_id, batch_id=batch_id, summary_text=summary_text, model=model)
        session.add(summary)
        await session.commit()
        return summary

async def get_summary_by_user_batch(user_id: int, batch_id: int):
    """Возвращает summary пользователя по его user_id и batch_id."""
    async with get_session() as session:
        query = select(summaries).where(summaries.user_id == user_id, summaries.batch_id == batch_id)
        summary = await session.execute(query)
        return summary.scalars().first()  # первое саммари батча или None

async def get_summary_by_user(user_id: int):
    """Возвращает все summary пользователя по его user_id"""
    async with get_session() as session:
        query = select(summaries).where(summaries.user_id == user_id)
        summary = await session.execute(query)
        # summary = await session.query(summaries).filter(summaries.user_id == user_id).all()
        return summary.scalars().all()


async def get_messages_by_chat_batch(chat_id: int, batch_id: int):
    """Возвращает все сообщения группового чата по chat_id и batch_id (весь чанк, все авторы)."""
    async with get_session() as session:
        query = select(messages).where(messages.chat_id == chat_id, messages.batch_id == batch_id)
        result = await session.execute(query)
        return result.scalars().all()


# Pydantic схемы для tools
import openai
from pydantic import BaseModel, Field

class add_user_schema(BaseModel):
    """Добавляет нового пользователя в базу данных."""
    user_id: int = Field(..., description="Telegram user id")
    username: str = Field(..., description="Username of the user")
    created_at: datetime = Field(..., description="Creation timestamp")

class get_user_schema(BaseModel):
    """Возвращает пользователя по его user_id."""
    user_id: int = Field(..., description="Telegram user id")

class add_message_schema(BaseModel):
    """Добавляет новое сообщение в базу данных."""
    user_id: int = Field(..., description="Telegram user id")
    chat_id: int = Field(..., description="Chat id where the message was sent")
    reply_to: str | None = Field(None, description="Author of the message this one replies to, or None")
    forward_from: str = Field(..., description="Original author of the message")
    forward_date: datetime = Field(..., description="Timestamp when the original message was sent")
    text: str = Field(..., description="Content of the message")
    received_at: datetime = Field(..., description="Timestamp when the bot received the message")
    batch_id: int = Field(..., description="Batch id to which the message belongs")

class get_messages_by_user_batch_schema(BaseModel):
    """Возвращает все сообщения пользователя по его user_id и batch_id."""
    user_id: int = Field(..., description="Telegram user id")
    batch_id: int = Field(..., description="Batch id to which the messages belong")

class add_summary_schema(BaseModel):
    """Добавляет новый summary в базу данных."""
    user_id: int = Field(..., description="Telegram user id")
    batch_id: int = Field(..., description="Batch id to which the summary belongs")
    summary_text: str = Field(..., description="Content of the summary")
    model: str = Field(..., description="Model used to generate the summary")

class get_summary_by_user_batch_schema(BaseModel):
    """Возвращает summary пользователя по его user_id и batch_id."""
    user_id: int = Field(..., description="Telegram user id")
    batch_id: int = Field(..., description="Batch id to which the summary belongs")

class get_summary_by_user_schema(BaseModel):
    """Возвращает все summary пользователя по его user_id."""
    user_id: int = Field(..., description="Telegram user id")

class get_messages_by_chat_batch_schema(BaseModel):
    """Возвращает сообщения группового чата по chat_id и номеру чанка batch_id — для контекста предыдущих сообщений группы."""
    chat_id: int = Field(..., description="Telegram chat id группы")
    batch_id: int = Field(..., description="Номер чанка (batch_id) сообщений в этом чате")


_REGISTRY = [
    (get_user, get_user_schema),
    (get_messages_by_user_batch, get_messages_by_user_batch_schema),
    (get_summary_by_user_batch, get_summary_by_user_batch_schema),
    (get_summary_by_user, get_summary_by_user_schema),
    (get_messages_by_chat_batch, get_messages_by_chat_batch_schema),
]

tools = [openai.pydantic_function_tool(schema) for _, schema in _REGISTRY]
# print("tools:", tools)

DISPATCH = {schema.__name__: func for func, schema in _REGISTRY}
# print("DISPATCH:", DISPATCH)
