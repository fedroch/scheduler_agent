from kernel import run_agent, serialize, MODEL
import asyncio
import time
import telebot
import os
from telebot.async_telebot import AsyncTeleBot
from telebot import types
from dotenv import load_dotenv
from database import get_session, init_models
from schemas import add_user, get_user, add_message, get_messages_by_user_batch, add_summary, get_summary_by_user_batch
from models import *
from sqlalchemy import select, func, update
load_dotenv()

TELEGRAM_BOT_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
GROUP_FREQ = 50

bot = AsyncTeleBot(TELEGRAM_BOT_TOKEN)


def _reply_author(message):
    """Автор сообщения, на которое отвечают (или None, если это не ответ)."""
    r = getattr(message, "reply_to_message", None)
    if not r:
        return None
    if r.from_user:
        return r.from_user.username or r.from_user.first_name
    if getattr(r, "sender_chat", None):
        return r.sender_chat.title
    return None


def _msg_line(m, unknown="аноним"):
    """Форматирует сообщение для промпта: [автор → в ответ X]: текст."""
    who = m.forward_from or unknown
    reply = f" → в ответ {m.reply_to}" if m.reply_to else ""
    return f"[{who}{reply}]: {m.text}"


async def set_commands():
    common = [
        types.BotCommand("start", "Запустить бота"),
        types.BotCommand("help", "Помощь"),
    ]
    private = common + [
        types.BotCommand("last_summary", "Последнее саммари для твоих сообщений"),
    ]
    # дефолтный scope (в т.ч. группы) — только start/help;
    # в личке дополнительно показываем last_summary
    await bot.set_my_commands(common)
    await bot.set_my_commands(private, scope=types.BotCommandScopeAllPrivateChats())


@bot.message_handler(commands=['start'])
async def send_welcome(message):
    await bot.reply_to(message, "Привет! Перешли мне сообщения из чатов и каналов, а я схаваю их и сделаю саммари, если добавить меня в группу я буду делать саммари каждые 50 сообщений, если они будут осмысленными конечно (пока что я очень тупой, так что не обижайся, если что-то пойдёт не так)")

@bot.message_handler(commands=['help'])
async def send_welcome(message):
    await bot.reply_to(message, "Привет! Перешли мне сообщения из чатов и каналов, а я схаваю их и сделаю саммари, если добавить меня в группу я буду делать саммари каждые 50 сообщений, если они будут осмысленными конечно (пока что я очень тупой, так что не обижайся, если что-то пойдёт не так)")

@bot.message_handler(commands=['last_summary'], chat_types=["private"])
async def last_summary(message):
    """Возвращает саммари для последнего батча пользователя (только в личке)."""
    user_id = message.from_user.id
    async with get_session() as session:
        query = select(func.max(messages.batch_id)).where(messages.user_id == user_id)
        max_batch = (await session.execute(query)).scalar_one_or_none()
    if max_batch is None:
        await bot.send_message(message.chat.id, "Нет сообщений для суммаризации.")
        return
    summary = await get_summary_by_user_batch(user_id, max_batch)
    if summary is None:
        await bot.send_message(message.chat.id, "Саммари для последнего батча ещё не готово.")
        return
    await bot.send_message(message.chat.id, f"Саммари для последних сообщений:\n\n{summary.summary_text}")

BATCH_WINDOW_SECONDS = 3

_open_batches: dict[int, dict] = {}


async def get_batch_id(message) -> int:
    """Возвращает batch_id для сообщения, группируя близкие по времени сообщения.

    Если предыдущее сообщение пользователя пришло не позже BATCH_WINDOW_SECONDS
    назад — переиспользуем тот же batch_id. Иначе открываем новый батч, взяв
    следующий номер после максимального в БД для этого пользователя (чтобы номера
    не пересекались после перезапуска бота).
    """
    user_id = message.from_user.id
    now = time.monotonic()
    entry = _open_batches.get(user_id)
    if entry and now - entry["last_seen"] <= BATCH_WINDOW_SECONDS:
        entry["last_seen"] = now
        return entry["batch_id"]
    async with get_session() as session:
        query = select(func.max(messages.batch_id)).where(messages.user_id == user_id)
        max_batch = (await session.execute(query)).scalar_one_or_none()
    new_batch_id = (max_batch or 0) + 1

    _open_batches[user_id] = {"batch_id": new_batch_id, "last_seen": now}
    return new_batch_id


_debounce_tasks: dict[int, asyncio.Task] = {}


def _schedule_summary(user_id: int, batch_id: int, chat_id: int) -> None:
    """(Пере)запускает таймер тишины для пользователя.

    Каждое новое сообщение отменяет предыдущий таймер, поэтому саммари стартует
    только когда поток сообщений прекратился на BATCH_WINDOW_SECONDS секунд.
    """
    old = _debounce_tasks.get(user_id)
    if old and not old.done():
        old.cancel()
    _debounce_tasks[user_id] = asyncio.create_task(
        _finalize_batch(user_id, batch_id, chat_id)
    )


async def _finalize_batch(user_id: int, batch_id: int, chat_id: int) -> None:
    """Ждёт окно тишины и, если новых сообщений не пришло, делает саммари батча."""
    try:
        await asyncio.sleep(BATCH_WINDOW_SECONDS)
    except asyncio.CancelledError:
        return
    _open_batches.pop(user_id, None)
    _debounce_tasks.pop(user_id, None)

    msgs = await get_messages_by_user_batch(user_id, batch_id)
    if not msgs:
        return
    lines = [_msg_line(m, "автор неизвестен") for m in msgs if m.text]
    joined = "\n\n".join(lines)
    prompt = (
        f"Пользователь user_id={user_id} прислал пачку пересланных сообщений "
        f"(batch_id={batch_id}). Перед каждым сообщением в квадратных скобках указан "
        "его автор; пометка «→ в ответ X» значит, что это ответ на сообщение X — "
        "учитывай, кто что написал и кому отвечал, и отражай это в саммари.\n"
        "Сделай по ним саммари. Если для понимания не хватает контекста, сначала подтяни "
        f"прошлые саммари этого пользователя (user_id={user_id}) соответствующим "
        "инструментом, затем суммируй с их учётом.\n\n"
        f"{joined}"
    )
    try:
        summary = await run_agent(prompt)
    except Exception as e:
        await bot.send_message(chat_id, f"Не получилось сделать саммари: {e}")
        return
    await add_summary(user_id, batch_id, summary, MODEL)
    await bot.send_message(chat_id, summary)


@bot.message_handler(chat_types=["private"], func=lambda message: True)
async def handle_message(message):
    user = await get_user(message.from_user.id)
    if not user:
        await add_user(message.from_user.id, message.from_user.username, datetime.fromtimestamp(message.date))
    batch_id = await get_batch_id(message)
    author = (
    message.forward_from.username if message.forward_from
    else (message.forward_sender_name or
          (message.forward_from_chat.title if message.forward_from_chat else None))
    )
    await add_message(message.from_user.id, message.chat.id, _reply_author(message), author, datetime.fromtimestamp(message.forward_date) if message.forward_date else None, message.text if message.text else "", datetime.fromtimestamp(message.date), batch_id)
    _schedule_summary(message.from_user.id, batch_id, message.chat.id)

_group_busy: set[int] = set()

GROUP_SKIP_TOKEN = "[SKIP]"


async def get_group_batch_id(chat_id: int) -> int:
    """batch_id текущего «открытого» чанка группового чата.

    Пока чанк не засуммирован — все его сообщения лежат под одним batch_id.
    Как только предыдущий чанк засуммирован (все summarized=True), следующее
    сообщение открывает новый чанк = max(batch_id этого чата) + 1.
    """
    async with get_session() as session:
        open_q = select(func.min(messages.batch_id)).where(
            messages.chat_id == chat_id, messages.summarized.is_(False)
        )
        open_batch = (await session.execute(open_q)).scalar_one_or_none()
        if open_batch is not None:
            return open_batch
        max_q = select(func.max(messages.batch_id)).where(messages.chat_id == chat_id)
        max_batch = (await session.execute(max_q)).scalar_one_or_none()
        return (max_batch or 0) + 1


@bot.message_handler(chat_types=["group", "supergroup"], func=lambda message: True)
async def handle_group_message(message):
    """Копит сообщения группы; каждые GROUP_FREQ необработанных запускает агента.

    Агент решает: [SKIP] (бессмысленный флуд) / саммари по этим сообщениям /
    если контекста мало — сначала подтянуть прошлое инструментами, потом саммари.
    """
    if not message.text:
        return

    chat_id = message.chat.id
    # (для анонимных админов from_user=None)
    if message.from_user:
        sender_id = message.from_user.id
        author = message.from_user.username or message.from_user.first_name or "аноним"
    else:
        sender_id = chat_id
        author = message.sender_chat.title if message.sender_chat else "аноним"

    batch_id = await get_group_batch_id(chat_id)
    await add_message(
        sender_id, chat_id, _reply_author(message), author, None,
        message.text, datetime.fromtimestamp(message.date), batch_id,
    )

    async with get_session() as session:
        query = (
            select(messages)
            .where(messages.chat_id == chat_id, messages.summarized.is_(False))
            .order_by(messages.message_id)
        )
        pending = (await session.execute(query)).scalars().all()

    if len(pending) < GROUP_FREQ or chat_id in _group_busy:
        return

    _group_busy.add(chat_id)
    try:
        cur_batch = pending[0].batch_id  # все pending — один открытый чанк
        joined = "\n\n".join(_msg_line(m) for m in pending)
        prompt = (
            f"Групповой чат chat_id={chat_id}. Это чанк №{cur_batch} — последние "
            f"{len(pending)} сообщений. Пометка «→ в ответ X» значит ответ на сообщение X "
            "(учитывай ветки диалога).\n"
            "Реши по ним одно из трёх:\n"
            f"- бессмысленный флуд/спам, суммировать нечего — ответь ровно {GROUP_SKIP_TOKEN} и ничего больше;\n"
            "- контекста в этих сообщениях достаточно — сделай саммари;\n"
            f"- контекста не хватает — сначала подтяни сообщения предыдущих чанков этого "
            f"чата (chat_id={chat_id}, batch_id={cur_batch - 1} и меньше) соответствующим "
            "инструментом, потом саммари.\n\n"
            f"{joined}"
        )
        try:
            result = await run_agent(prompt)
        except Exception as e:
            await bot.send_message(chat_id, f"Не получилось сделать саммари: {e}")
            return

        ids = [m.message_id for m in pending]
        async with get_session() as session:
            await session.execute(
                update(messages).where(messages.message_id.in_(ids)).values(summarized=True)
            )
            await session.commit()
        if GROUP_SKIP_TOKEN in result and len(result) < 20:
            return
        await bot.send_message(chat_id, result)
    finally:
        _group_busy.discard(chat_id)



async def main():
    await init_models()
    await set_commands()
    await bot.infinity_polling()

if __name__ == "__main__":
    asyncio.run(main())


