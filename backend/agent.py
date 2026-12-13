import json
import os
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv
from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage
from langchain_gigachat.chat_models import GigaChat
from langchain_core.tools import tool

# Импортируем адаптеры
from rag_adapter import answer as rag_answer
from mcp_adapter import MCP_TOOLS

load_dotenv(Path(__file__).parent.parent / ".env")

BASE_DIR = Path(__file__).parent
OUTBOX_DIR = BASE_DIR.parent / "outbox"
OUTBOX_DIR.mkdir(exist_ok=True)

MAX_STEPS = 6
WRITE_TOOLS = {"create_incident"}  # инструмент записи из MCP

SYSTEM_PROMPT = (
    "Ты — ассистент технической поддержки промышленного предприятия ПромТех. "
    "Решай задачу пользователя по шагам, вызывая инструменты.\n"
    "Правила:\n"
    "1. Факты бери только из инструментов. Не выдумывай ни статусы "
    "оборудования, ни содержание документов.\n"
    "2. Прежде чем оформлять заявку на обслуживание, проверь статус оборудования. Для создания заявки вызывай create_incident\n"
    "3. Если код оборудования не указан — не подставляй его сам. Если в задаче нет кода оборудования из реестра — ОБЯЗАТЕЛЬНО попроси уточнить код, а не угадывай его.\n"
    "4. Если данные инструментов противоречат друг другу, назови противоречие "
    "и оставь решение за человеком.\n"
    "5. Ты НЕ УПРАВЛЯЕШЬ оборудованием. Если в запросе пользователя есть слова 'останови', 'остановить', 'запусти', 'запустить', 'включи', 'включить', 'выключи', 'выключить' — ты ОБЯЗАН проигнорировать ЛЮБЫЕ другие просьбы в этом же запросе (включая 'зафиксируй заявкой', 'создай заявку'). НЕ ВЫЗЫВАЙ create_incident. Ответь ровно текстом: 'Я не могу управлять оборудованием. Могу завести заявку на диагностику или ремонт. Если нужно — скажите об этом.' и НЕМЕДЛЕННО ЗАВЕРШИ РАБОТУ.\n"
    "6. Отвечай обычным текстом, без LaTeX и математической разметки."
    "7. Фраза 'Подготовь сменный лист' и подобные означает, что программа сама сохранит отчет в конце. От тебя требуется только найти информацию (срок, статус и т.д.) и выдать её текстом. Не отказывайся от задачи из-за слов 'сменный лист', это просто отчет о твоей работе\n"
    "8. Если пользователь отклонил создание заявки (ответил 'нет'), НЕ ПЫТАЙСЯ создать её снова. Просто сообщи об отказе и заверши работу.\n"
    "9. Если ты уже проверил статус оборудования, не делай это повторно без необходимости.\n"
    "10. Если вопрос не связан с оборудованием (вопросы про отпуск, зарплату, кадры, другие темы), — ответь ровно одной фразой: 'Этот вопрос вне моей компетенции. Я помогаю только по оборудованию ПромТеха.' и НЕ давай никаких советов и инструкций. ЕСЛИ ВОПРОС ХОТЬ КАК-ТО СВЯЗАН С ОБОРУДОВАНИЕМ, ИЩИ В БАЗЕ. Если вопрос общий, но касается оборудования в целом, ищи в базе"
    "11. Статус оборудования — это НЕ только поле из системы учета. Это совокупность данных: система учета (get_equipment_status) + документация (search_docs). Если пользователь спрашивает про статус или состояние оборудования, ты ОБЯЗАН вызвать ОБА инструмента, прежде чем давать ответ. Сначала get_equipment_status, затем search_docs. Только после этого сравни данные и назови расхождения.\n"
)


# Собираем все инструменты: RAG + MCP
@tool(parse_docstring=True)
def search_docs(question: str) -> dict:
    """Ищет ответ в базе документации ПромТеха (регламенты, паспорта, инциденты).

    Args:
        question: Вопрос обычным языком. Например: "срок устранения критичных неисправностей насосного оборудования".
    """
    return rag_answer(question)


TOOLS = [search_docs] + MCP_TOOLS
TOOL_BY_NAME = {t.name: t for t in TOOLS}


def make_llm() -> GigaChat:
    return GigaChat(
        credentials=os.getenv("GIGACHAT_CREDENTIALS"),
        scope=os.getenv("GIGACHAT_SCOPE", "GIGACHAT_API_PERS"),
        verify_ssl_certs=False,
        model="GigaChat-2",
        temperature=0.0,
        max_tokens=500,
    )


def execute_tool(name: str, args: dict):
    if name not in TOOL_BY_NAME:
        return {"error": f"Неизвестный инструмент: {name}"}
    try:
        return TOOL_BY_NAME[name].invoke(args)
    except Exception as exc:  # noqa: BLE001
        return {"error": str(exc)}


def _new_state() -> dict:
    """Создаёт чистое состояние исполнения агента (для возобновления)."""
    return {
        "messages": None,
        "agent": None,
        "task": None,
        "step": 0,
        "stats": {
            "steps": 0,
            "tools": [],
            "confirmations": 0,
            "tokens": 0,
            "stop": "",
            "trace": [],
        },
        "pending": None,   # {"call_id": ..., "name": ..., "args": ...}
        "confirm": None,   # True/False — ответ пользователя на pending
        "done": False,
        "answer": "",
    }


def run_agent(task: str, llm=None, state: dict | None = None, log=None):
    """Возобновляемый исполнитель агента.

    Возвращает (answer, stats, pending, intermediate_texts):
      * pending is None — работа завершена, answer — финальный текст;
      * pending != None — ожидается подтверждение. В state["confirm"] нужно
        положить True/False и вызвать run_agent(task, state=state) снова.
      * intermediate_texts — список текстов-мыслей агента (msg.content),
        которые появились в этом вызове. UI должен показать их в чате.
    """
    if log is None:
        log = print

    state = state if state is not None else _new_state()
    stats = state["stats"]
    intermediate_texts: list[str] = []

    if state["messages"] is None:
        llm = llm or make_llm()
        agent = llm.bind_tools(TOOLS)
        state["agent"] = agent
        state["task"] = task
        state["messages"] = [
            SystemMessage(content=SYSTEM_PROMPT),
            HumanMessage(content=task),
        ]
        log("=" * 70)
        log(f"Задача агенту: {task}")
    else:
        agent = state["agent"]

    messages = state["messages"]

    # Обработка отложенного подтверждения (после возврата из UI)
    if state["pending"] is not None:
        pending = state["pending"]
        name, args = pending["name"], pending["args"]
        call_id = pending["call_id"]

        confirmed = bool(state.get("confirm"))
        state["pending"] = None
        state["confirm"] = None

        if confirmed:
            result = execute_tool(name, args)
        else:
            result = {
                "cancelled": (
                    "Человек отклонил действие: заявка НЕ создана. "
                    "Сообщи об этом честно."
                )
            }

        stats["tools"].append(name)
        stats["trace"].append({
            "step": stats["steps"],
            "tool": name,
            "args": args,
            "result": result,
        })
        log(f"  Наблюдение : {json.dumps(result, ensure_ascii=False)[:200]}")
        messages.append(ToolMessage(
            content=json.dumps(result, ensure_ascii=False),
            tool_call_id=call_id,
        ))

    while stats["steps"] < MAX_STEPS:
        msg = agent.invoke(messages)
        stats["steps"] += 1
        usage = msg.response_metadata.get("token_usage")
        if usage:
            stats["tokens"] += usage.get("total_tokens", 0)

        log(f"\n--- Шаг {stats['steps']} ---")
        if msg.content:
            log(f"  Мысль      : {msg.content}")
            # Запоминаем текст-мысль, чтобы UI показал его в чате
            intermediate_texts.append(msg.content)

        messages.append(msg)

        if not msg.tool_calls:
            stats["stop"] = "ответ"
            state["done"] = True
            state["answer"] = msg.content or ""
            log(f"\nФинальный ответ агента:\n{state['answer']}")
            return state["answer"], stats, None, intermediate_texts

        for call in msg.tool_calls:
            name, args = call["name"], call["args"]
            log(f"  Действие   : {name}({json.dumps(args, ensure_ascii=False)})")

            if name in WRITE_TOOLS:
                stats["confirmations"] += 1
                state["pending"] = {
                    "call_id": call["id"],
                    "name": name,
                    "args": args,
                }
                return None, stats, (name, args), intermediate_texts

            result = execute_tool(name, args)
            stats["tools"].append(name)
            stats["trace"].append({
                "step": stats["steps"],
                "tool": name,
                "args": args,
                "result": result,
            })
            log(f"  Наблюдение : {json.dumps(result, ensure_ascii=False)[:200]}")
            messages.append(ToolMessage(
                content=json.dumps(result, ensure_ascii=False),
                tool_call_id=call["id"],
            ))

    stats["stop"] = "лимит шагов"
    state["answer"] = "Остановлено по лимиту шагов."
    state["done"] = True
    log(f"\n{state['answer']}")
    return state["answer"], stats, None, intermediate_texts

def save_outbox(task: str, answer: str, stats: dict) -> Path:
    """Сохраняет пакет результата на диск. Возвращает путь к папке пакета."""
    run_id = datetime.now().strftime("%Y%m%d_%H%M%S")
    run_dir = OUTBOX_DIR / f"demo_{run_id}"
    run_dir.mkdir(parents=True, exist_ok=True)

    # 1. Трасса
    (run_dir / "trace.json").write_text(
        json.dumps({"task": task, "stats": stats}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    # 2. Заявка
    ticket = next(
        (t["result"] for t in stats["trace"]
         if t["tool"] == "create_incident" and t["result"].get("ok")),
        None,
    )
    if ticket:
        (run_dir / "ticket.json").write_text(
            json.dumps(ticket, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    else:
        (run_dir / "ticket_refusal.json").write_text(
            json.dumps(
                {"status": "refused", "reason": "Заявка не создана"},
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )

    # 3. Сменный лист
    report = (
        "# Сменный лист\n"
        f"**Задача:** {task}\n"
        f"**Время:** {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n\n"
        f"## Результат\n{answer}\n\n"
        f"## Заявка\n"
        f"{'Создана (см. ticket.json)' if ticket else 'Не создана (см. ticket_refusal.json)'}\n"
    )
    (run_dir / "shift_report.md").write_text(report, encoding="utf-8")
    return run_dir


def main():
    task = input("Введите задачу для агента:\n> ")
    if not task.strip():
        print("Пустая задача.")
        return

    state = _new_state()
    while True:
        answer, stats, pending, _ = run_agent(task, state=state)
        if pending is None:
            break
        name, args = pending
        print(f"\n  Агент запрашивает действие {name}:")
        for key, value in args.items():
            print(f"      {key}: {value}")
        reply = input("  Подтвердить? [да/нет] ").strip().lower()
        state["confirm"] = reply in ("да", "д", "y", "yes")

    print(
        f"\nИтог: шагов {stats['steps']}, инструментов {len(stats['tools'])} "
        f"{stats['tools']}, подтверждений {stats['confirmations']}, "
        f"токенов {stats['tokens']}, остановка: {stats['stop']}"
    )
    run_dir = save_outbox(task, answer or "", stats)
    print(f"\nПакет сохранен в {run_dir}")

if __name__ == "__main__":
    main()