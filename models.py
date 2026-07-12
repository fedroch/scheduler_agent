from datetime import datetime
from sqlalchemy import BigInteger, TIMESTAMP, CheckConstraint, ForeignKey, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column
from database import Base

# структура базы данных
# лист 1 (users): 
# user_id      BIGINT PRIMARY KEY   -- telegram user id
# username     TEXT
# created_at   TIMESTAMP
# лист 2 (messages):
# id                BIGSERIAL PRIMARY KEY
# user_id           BIGINT REFERENCES users(user_id)  -- кто переслал боту
# chat_id           BIGINT                            -- где идёт диалог с ботом
# reply_to          STR         -- кому ответил пользователь
# forward_from      TEXT        -- автор оригинала (может быть NULL/скрыт)
# forward_date      TIMESTAMP   -- когда было написано оригинальное сообщение
# text              TEXT        -- содержимое
# received_at       TIMESTAMP   -- когда бот получил
# batch_id          BIGINT      -- к какой «сессии пересылки» относится
# summarized        BOOLEAN DEFAULT FALSE  
# 
# лист 3 (summaries):
# id            BIGSERIAL PRIMARY KEY
# user_id       BIGINT REFERENCES users(user_id)
# batch_id      BIGINT
# summary_text  TEXT
# created_at    TIMESTAMP
# model         TEXT     -- какой моделью сделано, полезно для отладки


class users(Base):
    __tablename__ = "users"
    user_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    username: Mapped[str] = mapped_column(nullable=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())

class messages(Base):
    __tablename__ = "messages"
    message_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    # без FK на users: авторы групп не заводятся в users (id участника — просто число)
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    chat_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    reply_to: Mapped[str] = mapped_column(nullable=True)
    forward_from: Mapped[str] = mapped_column(nullable=True)
    forward_date: Mapped[datetime] = mapped_column(nullable=True)
    text: Mapped[str] = mapped_column(nullable=False)
    received_at: Mapped[datetime] = mapped_column(nullable=False)
    batch_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    summarized: Mapped[bool] = mapped_column(default=False)

class summaries(Base):
    __tablename__ = "summaries"
    summary_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    batch_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    summary_text: Mapped[str] = mapped_column(nullable=False)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    model: Mapped[str] = mapped_column(nullable=False)

