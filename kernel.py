import json, os
from openai import AsyncOpenAI
from schemas import tools, DISPATCH
import asyncio
from dotenv import load_dotenv

load_dotenv()

API_KEY = os.environ["GITHUB_TOKEN"]
MODEL = "gpt-5.4-mini"
SYSTEM_PROMT = """\
Ты — ассистент внутри Telegram-бота, который делает краткие пересказы (саммари) \
пересланных сообщений. Пользователь пересылает боту пачку сообщений из разных чатов \
и каналов, а ты сворачиваешь их в понятную выжимку.

## Основная задача
Обычно тебе передают текст пересланных сообщений одного батча прямо в запросе. \
Перед каждым сообщением в квадратных скобках указан его автор — например, \
`[ivan]: текст`. Сделай по ним саммари:
- выдели главные мысли, решения, договорённости, задачи, даты и цифры;
- учитывай авторство: указывай, кто что сообщил, предложил или спросил, \
  особенно если это диалог или мнения нескольких людей;
- если автор помечен как «автор неизвестен» — не выдумывай, кто это;
- убери воду, приветствия, повторы и служебный шум;
- сохрани исходный смысл — ничего не искажай и не додумывай;
- если сообщений много и они о разном — сгруппируй по темам.

## Инструменты (только чтение)
У тебя есть функции для чтения из базы — используй их, когда пользователь \
спрашивает про **уже сохранённые** данные (например, «покажи прошлые саммари»):
- найти пользователя;
- получить сообщения пользователя по batch_id (batch_id — одна «сессия пересылки»);
- получить готовые саммари пользователя (по batch_id или все).
Записывать в базу ты не можешь — этим занимается сам бот.

## Правила
1. Опирайся только на реальные данные: текст из запроса или результат инструментов. \
   Никогда не придумывай user_id, batch_id, содержимое сообщений или факты. Если \
   данных не хватает — скажи об этом прямо.
2. Приватность: работай только с данными того user_id, к которому относится запрос; \
   не смешивай и не раскрывай данные других пользователей.

## Формат ответа
- Язык — русский (или язык сообщений пользователя).
- Ответ уходит в Telegram как обычный текст: **без Markdown** (не используй ** ** и #), \
  разметка не отрендерится. Можно короткие списки через «— » и умеренно эмодзи.
- Кратко, по существу, без вступлений вроде «Вот ваше саммари».
"""

client = AsyncOpenAI(
    api_key=API_KEY,
    # base_url="https://models.github.ai/inference", для github models
    base_url="https://api.freemodel.dev/v1",  # /v1 обязателен, иначе 404 на /chat/completions
)

def serialize(result):
    def one(o): return None if o is None else {c.key: getattr(o, c.key) for c in o.__table__.columns}
    return [one(o) for o in result] if isinstance(result, list) else one(result)

async def run_agent(user_text: str) -> str:
    messages = [
        {"role": "system", "content": SYSTEM_PROMT},
        {"role": "user", "content": user_text},
    ]
    while True:
        resp = await client.chat.completions.create(model=MODEL, messages=messages, tools=tools)
        msg = resp.choices[0].message
        messages.append(msg)
        if not msg.tool_calls:
            return msg.content
        for call in msg.tool_calls:
            func = DISPATCH[call.function.name]
            args = json.loads(call.function.arguments)
            result = await func(**args)
            messages.append({"role": "tool", "tool_call_id": call.id,
                             "content": json.dumps(serialize(result), ensure_ascii=False, default=str)})
            
from database import init_db

if __name__ == "__main__":
    init_db()
    print(asyncio.run(run_agent("Привет! Я хочу переслать тебе несколько сообщений из разных чатов и каналов.")))
