import os
from contextlib import asynccontextmanager

from dotenv import load_dotenv
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

load_dotenv()  # грузим .env здесь, до чтения DATABASE_URL (движок создаётся при импорте)

# Драйвер asyncpg (асинхронный). Локально — Postgres на localhost; на проде
# строку подставит хостинг (Railway) через переменную окружения DATABASE_URL.
DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql+asyncpg://postgres:postgres@localhost:5432/scheduler",
)

# Railway/Heroku выдают URL со схемой postgres:// или postgresql:// (под sync-драйвер).
# Приводим к async-драйверу asyncpg, иначе SQLAlchemy попробует psycopg и упадёт.
if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql+asyncpg://", 1)
elif DATABASE_URL.startswith("postgresql://"):
    DATABASE_URL = DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://", 1)

# pool_pre_ping=True — проверяет соединение перед использованием; нужно для Neon,
# который рвёт простаивающие коннекты (иначе получите "connection closed").
engine = create_async_engine(DATABASE_URL, pool_pre_ping=True)

# expire_on_commit=False — чтобы объекты можно было читать после commit()
# (иначе обращение к полям после коммита делает новый запрос и падает вне сессии).
SessionLocal = async_sessionmaker(bind=engine, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


@asynccontextmanager
async def get_session():
    """Асинхронный контекст-менеджер: выдаёт AsyncSession и гарантированно закрывает её.

    Использование:
        async with get_session() as session:
            ...
    """
    async with SessionLocal() as session:
        yield session

async def init_models():
    """Создаёт таблицы, если их ещё нет. Для async-контекста (старт бота)."""
    from models import Base  # импорт здесь, чтобы избежать циклического импорта
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


def init_db():
    """Синхронная обёртка над init_models() — для запуска вне event loop (kernel.py)."""
    import asyncio
    asyncio.run(init_models())
