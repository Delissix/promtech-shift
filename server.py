"""Отдельный процесс учёта. Нет интерфейса управления оборудованием."""
import json
from pathlib import Path
from uuid import uuid4
from mcp.server.fastmcp import FastMCP

ROOT = Path(__file__).resolve().parent
server = FastMCP("ПромТех", log_level="ERROR")


def load(name):
    return json.loads((ROOT / "data" / name).read_text(encoding="utf8"))


@server.tool()
def status(code: str) -> dict:
    """Проверить точный код в НСИ и получить оперативный статус."""
    registry = load("equipment_registry.json")
    item = next((x for x in registry["equipment"] if x["id"].casefold() == code.casefold()), None)
    if not item:
        return {"error": "Код не найден в реестре equipment_registry.json"}
    live = load("equipment_status.json")
    row = next((x for x in live["equipment"] if x["id"] == item["id"]), None)
    if not row:
        return {"error": "В учёте нет статуса"}
    return {**item, **row, "as_of": live["updated_at"], "source": "equipment_status.json"}


@server.tool()
def create_ticket(code: str, expected: str, approved: bool) -> dict:
    """Записать только диагностический осмотр после подтверждения в клиенте."""
    current = status(code)
    if not approved or expected != current.get("status") or current.get("conflict_with_docs"):
        return {"error": "Нет согласия или статус требует повторной проверки"}
    ticket = {"number": uuid4().hex, "equipment": current["id"], "state": "новая",
              "work": "Диагностический осмотр", "status_at_creation": expected}
    folder = ROOT / "ledger"
    folder.mkdir(exist_ok=True)
    with (folder / (ticket["number"] + ".json")).open("x", encoding="utf8") as f:
        json.dump(ticket, f, ensure_ascii=False, indent=2)
    return ticket


if __name__ == "__main__":
    server.run(transport="stdio")
