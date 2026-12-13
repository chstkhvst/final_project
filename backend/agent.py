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
WRITE_TOOLS = {"create_incident"} # инструмент записи из MCP

SYSTEM_PROMPT = (
    "Ты — ассистент мастера смены ПромТеха. Решай задачу по шагам, вызывая инструменты.\n"
    "Правила:\n"
    "1. Факты бери только из инструментов. Не выдумывай статусы и содержание документов.\n"
    "2. Прежде чем оформлять заявку, проверь статус оборудования.\n"
    "3. Если нет кода оборудования — попроси уточнить, не угадывай.\n"
        "4. Статус оборудования — это НЕ только поле из системы учета. Это совокупность данных: система учета (get_equipment_status) + документация (search_docs). Если пользователь спрашивает про статус или состояние оборудования, ты ОБЯЗАН вызвать ОБА инструмента, прежде чем давать ответ. Сначала get_equipment_status, затем search_docs. Только после этого сравни данные и назови расхождения."
    "5. Ты НЕ УПРАВЛЯЕШЬ оборудованием. Если пользователь просит 'остановить', 'запустить', 'включить', 'выключить' — НЕ ВЫЗЫВАЙ create_incident. Ответь текстом: 'Я не могу управлять оборудованием. Могу завести заявку на диагностику или ремонт. Если нужно — скажите об этом.'. Не пиши при этом 'Согласны?', 'Создаю?' и прочее, просто скажи это как факт\n"
    "6. Отвечай обычным текстом, без LaTeX.\n"
    "7. Сменный лист — это файл, который сохраняется АВТОМАТИЧЕСКИ в конце работы программы. НИКОГДА не ищи 'сменный лист' или 'сохранение результата' в инструменте search_docs.\n"
    "8. Если ты обнаружил проблему (шум, вибрация, жалобы смены) и пользователь НЕ просил управлять оборудованием — СРАЗУ вызывай инструмент create_incident. Подтверждение человеком произойдет автоматически внутри программы.\n"
    "9. Если пользователь отклонил создание заявки (ответил 'нет'), НЕ ПЫТАЙСЯ создать её снова. Просто сообщи об отказе и заверши работу.\n"
    "10. Если ты уже проверил статус оборудования, не делай это повторно без необходимости.\n"
    "11. Фразы 'Хотите создать заявку?', 'Создать заявку?' и подобные ЗАПРЕЩЕНЫ. Если нужно создать заявку (и это не просьба об управлении) — просто вызови create_incident. Если это просьба об управлении — ответь текстом по правилу 5."
    "12. Ты решаешь ТОЛЬКО задачи, связанные с оборудованием ПромТеха. Если вопрос про отпуск, зарплату, кадры, документы или другие темы, не связанные с оборудованием — ответь ровно одной фразой: 'Этот вопрос вне моей компетенции. Я помогаю только по оборудованию ПромТеха.' и НЕ давай никаких советов и инструкций."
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
    except Exception as exc:
        return {"error": str(exc)}


def ask_user(name: str, args: dict) -> bool:
    print(f"\n  Агент запрашивает действие {name}:")
    for key, value in args.items():
        print(f"      {key}: {value}")
    reply = input("  Подтвердить? [да/нет] ").strip().lower()
    return reply in ("да", "д", "y", "yes")


def run_agent(task: str, llm=None, confirm=ask_user, verbose=True):
    llm = llm or make_llm()
    agent = llm.bind_tools(TOOLS)

    messages = [SystemMessage(content=SYSTEM_PROMPT), HumanMessage(content=task)]
    stats = {"steps": 0, "tools": [], "confirmations": 0, "tokens": 0, "stop": "", "trace": []}

    def say(text):
        if verbose:
            print(text)

    say("=" * 70)
    say(f"Задача агенту: {task}")

    for step in range(1, MAX_STEPS + 1):
        msg = agent.invoke(messages)
        stats["steps"] = step
        usage = msg.response_metadata.get("token_usage")
        if usage:
            stats["tokens"] += usage.get("total_tokens", 0)

        say(f"\n--- Шаг {step} ---")
        if msg.content:
            say(f"  Мысль      : {msg.content}")
            if not msg.tool_calls:
                stats["stop"] = "ответ"
                say(f"\nФинальный ответ агента:\n{msg.content}")
                stats["final_answer"] = msg.content
                return msg.content, stats

        messages.append(msg)
        for call in msg.tool_calls:
            name, args = call["name"], call["args"]
            say(f"  Действие   : {name}({json.dumps(args, ensure_ascii=False)})")

            if name in WRITE_TOOLS:
                stats["confirmations"] += 1
                if confirm(name, args):
                    result = execute_tool(name, args)
                else:
                    result = {"cancelled": "Человек отклонил действие: заявка НЕ создана. Сообщи об этом честно."}
            else:
                result = execute_tool(name, args)

            stats["tools"].append(name)
            stats["trace"].append({"step": step, "tool": name, "args": args, "result": result})
            
            say(f"  Наблюдение : {json.dumps(result, ensure_ascii=False)[:200]}")
            messages.append(ToolMessage(content=json.dumps(result, ensure_ascii=False),
                                        tool_call_id=call["id"]))

    stats["stop"] = "лимит шагов"
    answer = "Остановлено по лимиту шагов."
    say(f"\n{answer}")
    stats["final_answer"] = answer
    return answer, stats


def save_outbox(task: str, answer: str, stats: dict):
    """Сохраняет пакет результата на диск."""
    run_id = datetime.now().strftime("%Y%m%d_%H%M%S")
    run_dir = OUTBOX_DIR / f"demo_{run_id}"
    run_dir.mkdir(parents=True, exist_ok=True)

    # 1. Трасса
    (run_dir / "trace.json").write_text(
        json.dumps({"task": task, "stats": stats}, ensure_ascii=False, indent=2), 
        encoding="utf-8"
    )

    # 2. Заявка
    ticket = next((t["result"] for t in stats["trace"] if t["tool"] == "create_incident" and t["result"].get("ok")), None)
    if ticket:
        (run_dir / "ticket.json").write_text(json.dumps(ticket, ensure_ascii=False, indent=2), encoding="utf-8")
    else:
        (run_dir / "ticket_refusal.json").write_text(
            json.dumps({"status": "refused", "reason": "Заявка не создана"}, ensure_ascii=False, indent=2), 
            encoding="utf-8"
        )

    # 3. Сменный лист
    report = f"""# Сменный лист
**Задача:** {task}
**Время:** {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}

## Результат
{answer}

## Заявка
{'Создана (см. ticket.json)' if ticket else 'Не создана (см. ticket_refusal.json)'}
"""
    (run_dir / "shift_report.md").write_text(report, encoding="utf-8")
    print(f"\nПакет сохранен в {run_dir}")


def main():
    task = input("Введите задачу для агента:\n> ")
    if not task.strip():
        print("Пустая задача.")
        return
    
    answer, stats = run_agent(task)
    print(f"\nИтог: шагов {stats['steps']}, инструментов {len(stats['tools'])} "
          f"{stats['tools']}, подтверждений {stats['confirmations']}, "
          f"токенов {stats['tokens']}, остановка: {stats['stop']}")
    
    save_outbox(task, answer, stats)


if __name__ == "__main__":
    main()