import json
import uuid
from datetime import datetime, timezone
from pathlib import Path

from mcp.server.mcpserver import MCPServer

BASE_DIR = Path(__file__).parent
REGISTRY_PATH = BASE_DIR / "data" / "equipment_registry.json"
STATUS_PATH = BASE_DIR / "data" / "equipment_status.json"
INCIDENTS_PATH = BASE_DIR / "data" / "incidents.json"
AUDIT_LOG_PATH = BASE_DIR / "data" / "audit_log.jsonl"

ALLOWED_TO_CREATE_INCIDENT = {"engineer", "admin"}
ALLOWED_PRIORITIES = {"low", "medium", "high", "critical"}

NEW_EQUIPMENT = {
    "id": "CONV-09",
    "name": "Транспортёрная лента ТЛ-9",
    "type": "конвейер",
    "location": "Цех дробления",
    "status": "в работе",
    "last_service_date": "2026-02-10",
}

class CorporateSystemUnavailable(Exception):
    pass

SIMULATE_OUTAGE = False
OUTAGE_FLAG_PATH = BASE_DIR / "data" / "simulate_outage.flag"

def outage_is_on() -> bool:
    return SIMULATE_OUTAGE or OUTAGE_FLAG_PATH.exists()

def set_simulate_outage(on: bool) -> None:
    global SIMULATE_OUTAGE
    SIMULATE_OUTAGE = bool(on)
    if on:
        OUTAGE_FLAG_PATH.parent.mkdir(parents=True, exist_ok=True)
        OUTAGE_FLAG_PATH.write_text("1", encoding="utf-8")
    elif OUTAGE_FLAG_PATH.exists():
        OUTAGE_FLAG_PATH.unlink()

def _load_equipment() -> dict:
    """Собирает данные из двух файлов: справочник + живой статус."""
    registry = json.loads(REGISTRY_PATH.read_text(encoding="utf-8-sig"))
    statuses = json.loads(STATUS_PATH.read_text(encoding="utf-8-sig"))
    
    # Делаем словарь статусов по ID для быстрого поиска
    status_by_id = {item["id"]: item for item in statuses["equipment"]}
    
    result = {}
    for item in registry["equipment"]:
        eq_id = item["id"]
        status_info = status_by_id.get(eq_id, {})
        
        # Склеиваем данные
        result[eq_id] = {
            "id": eq_id,
            "name": item["name"],
            "status": status_info.get("status", "неизвестно"),
            "location": status_info.get("location", "не указана"),
            "last_service_date": status_info.get("last_service", "нет данных"),
            "note": status_info.get("note", "")
        }
    
    # Добавляем новое оборудование 
    result[NEW_EQUIPMENT["id"]] = NEW_EQUIPMENT
    return result

EQUIPMENT = _load_equipment()

def _load_incidents() -> list:
    if not INCIDENTS_PATH.exists():
        return []
    return json.loads(INCIDENTS_PATH.read_text(encoding="utf-8-sig"))

def _save_incident(incident: dict) -> None:
    incidents = _load_incidents()
    incidents.append(incident)
    INCIDENTS_PATH.parent.mkdir(parents=True, exist_ok=True)
    INCIDENTS_PATH.write_text(
        json.dumps(incidents, ensure_ascii=False, indent=2), encoding="utf-8"
    )

def log_action(action: str, params: dict, result: dict) -> None:
    entry = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "action": action,
        "params": params,
        "ok": bool(result.get("ok")),
    }
    with AUDIT_LOG_PATH.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")

def _simulate_corporate_lookup(equipment_id: str) -> None:
    if outage_is_on():
        raise CorporateSystemUnavailable(
            "Корпоративная система ПромТеха недоступна (имитация сбоя)"
        )

app = MCPServer(
    name="promtech-equipment",
    instructions="Учебный MCP-сервер ПромТеха: статус оборудования и инциденты.",
)

@app.resource("equipment://list")
def list_equipment() -> str:
    return json.dumps(list(EQUIPMENT.values()), ensure_ascii=False, indent=2)

@app.tool()
def get_equipment_status(equipment_id: str) -> dict:
    if equipment_id not in EQUIPMENT:
        result = {"ok": False, "error": f"Оборудование {equipment_id} не найдено в учёте"}
        log_action("get_equipment_status", {"equipment_id": equipment_id}, result)
        return result

    try:
        _simulate_corporate_lookup(equipment_id)
    except CorporateSystemUnavailable as exc:
        result = {"ok": False, "error": str(exc)}
        log_action("get_equipment_status", {"equipment_id": equipment_id}, result)
        return result
    
    item = EQUIPMENT[equipment_id]
    result = {
        "ok": True,
        "equipment_id": item["id"],
        "name": item["name"],
        "status": item["status"],
        "location": item["location"],
        "last_service_date": item["last_service_date"],
        "note": item.get("note", "")
    }
    log_action("get_equipment_status", {"equipment_id": equipment_id}, result)
    return result

@app.tool()
def create_incident(
    equipment_id: str,
    description: str,
    priority: str,
    role: str = "viewer",
) -> dict:
    if role not in ALLOWED_TO_CREATE_INCIDENT:
        result = {"ok": False, "error": f"Роль {role!r} не имеет прав"}
        log_action("create_incident", {"equipment_id": equipment_id, "role": role}, result)
        return result

    if equipment_id not in EQUIPMENT:
        result = {"ok": False, "error": f"Оборудование {equipment_id} не найдено в учёте"}
        log_action("create_incident", {"equipment_id": equipment_id, "role": role}, result)
        return result

    if priority not in ALLOWED_PRIORITIES:
        result = {"ok": False, "error": f"Недопустимый приоритет {priority!r}"}
        log_action("create_incident", {"equipment_id": equipment_id, "priority": priority, "role": role}, result)
        return result

    incident = {
        "id": uuid.uuid4().hex[:8],
        "equipment_id": equipment_id,
        "description": description,
        "priority": priority,
        "status": "open",
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    _save_incident(incident)
    result = {"ok": True, "incident": incident}
    log_action("create_incident", {"equipment_id": equipment_id, "priority": priority, "role": role}, result)
    return result

if __name__ == "__main__":
    app.run(transport="stdio")