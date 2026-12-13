import asyncio
import json
import sys
import threading
import time
from pathlib import Path

from langchain_core.tools import tool
from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

BASE_DIR = Path(__file__).parent
SERVER_SCRIPT = BASE_DIR / "mcp_server_basic.py"

# Глобальные переменные
_session = None
_loop = None
_thread = None
_start_lock = threading.Lock()
_start_error = None


async def _maintain_session():
    """Держит MCP-сессию открытой в бесконечном цикле."""
    global _session
    server_params = StdioServerParameters(
        command=sys.executable,
        args=[str(SERVER_SCRIPT)],
    )

    async with stdio_client(server_params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            _session = session
            print("[MCP] Сервер подключен и готов к работе.")
            # Бесконечное ожидание, чтобы сессия не закрылась
            while True:
                await asyncio.sleep(3600)


def _start_mcp_thread():
    """Запускает цикл событий в отдельном потоке. Безопасен для повторных вызовов."""
    global _loop, _thread, _start_error
    with _start_lock:
        if _thread is not None:
            return

        def run_loop():
            global _loop, _start_error
            try:
                _loop = asyncio.new_event_loop()
                asyncio.set_event_loop(_loop)
                _loop.run_until_complete(_maintain_session())
            except Exception as e:  # noqa: BLE001
                _start_error = e
                print(f"[MCP] Ошибка запуска: {e}")

        _thread = threading.Thread(target=run_loop, daemon=True)
        _thread.start()

        # Ждем, пока сессия инициализируется (с таймаутом)
        deadline = time.time() + 30
        while _session is None and _start_error is None and time.time() < deadline:
            time.sleep(0.1)

        if _session is None:
            raise RuntimeError(
                f"MCP-сессия не инициализирована: {_start_error or 'таймаут 30с'}"
            )


def _call_mcp_tool(name: str, args: dict) -> dict:
    """Вызывает инструмент в фоновом цикле и ждет результата."""
    _start_mcp_thread()  # Убеждаемся, что поток запущен

    async def _call():
        res = await _session.call_tool(name, args)
        return json.loads(res.content[0].text)

    # Отправляем задачу в фоновый цикл и ждем результат
    future = asyncio.run_coroutine_threadsafe(_call(), _loop)
    return future.result(timeout=60)


# --- ИНСТРУМЕНТЫ ДЛЯ LANGCHAIN ---

@tool(parse_docstring=True)
def get_equipment_status(equipment_id: str) -> dict:
    """Возвращает статус оборудования из системы учета ПромТеха.

    Args:
        equipment_id: Код оборудования (например, КМ-101 или НМ-205).
    """
    try:
        return _call_mcp_tool("get_equipment_status", {"equipment_id": equipment_id})
    except Exception as e:
        return {"ok": False, "error": f"Ошибка MCP: {e}"}


@tool(parse_docstring=True)
def create_incident(equipment_id: str, description: str, priority: str, role: str = "engineer") -> dict:
    """Создает заявку (инцидент) на обслуживание оборудования.

    Args:
        equipment_id: Код оборудования.
        description: Описание проблемы.
        priority: Приоритет (low, medium, high, critical).
        role: Роль пользователя (engineer по умолчанию).
    """
    try:
        return _call_mcp_tool("create_incident", {
            "equipment_id": equipment_id,
            "description": description,
            "priority": priority,
            "role": role,
        })
    except Exception as e:
        return {"ok": False, "error": f"Ошибка MCP: {e}"}


MCP_TOOLS = [get_equipment_status, create_incident]