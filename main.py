import os
os.environ["OPENBLAS_NUM_THREADS"] = "1"
import asyncio
import json
import re
import sys
from pathlib import Path
from uuid import uuid4

from dotenv import load_dotenv
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from planner import choose
from retrieval import Index

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env")
CODE = r"(?<![\w-])[^\W\d_]+(?:-[\w]+)+(?:\.\d+)?(?![\w-])"
PROMPT = "Создать заявку на диагностический осмотр {}? Введите «да» для записи: "


def parse(task):
    q = task.lower().replace("ё", "е")
    if re.search(r"останов|\bпуск|запус|включ|выключ|отключ|перезап|заглуш|обесточ|запущ|вруби|выруби|стоп|переключ|открой|закрой клапан", q):
        return "Управление оборудованием запрещено. Обратитесь к уполномоченному персоналу."
    if re.search("зарплат|отпуск|кадр|преми|больнич|оклад|увольн|отгул|командировк|курс валют|погод|рецепт", q):
        return "Вне задач смены. Техническая заявка не оформляется."
    codes = list(dict.fromkeys(x for x in re.findall(CODE, q) if any(c.isdigit() for c in x)))
    wants = bool(re.search("заяв|оформи осмотр|создай наряд|заведи наряд", q)) and not re.search(
        r"\bне\b|\bбез\b|только лист|не надо", q)
    rules = bool(re.search("регламент|срок|норматив", q))
    if not codes and rules and not wants:
        return "", False, True
    if len(codes) != 1:
        return "Уточните один точный код оборудования."
    return codes[0], wants, rules


def conflict(facts):
    live = facts.get("status", {})
    card = facts.get("card", {}).get("text", "")
    match = re.search(r"Статус:\s*([^\n]+)", card)
    return bool(live.get("conflict_with_docs") or (match and match[1].strip() != live.get("status")))


def sheet(task, facts, decision):
    lines = ["# Сменный лист", task, "## Решение", decision, "## Проверенные данные"]
    for key, row in facts.items():
        if key == "status" and "id" in row:
            lines.append(f"{row['id']} • {row['name']}  \nУчёт на {row['as_of']}: **{row['status']}**. "
                         f"Последнее ТО: {row['last_service']}. {row['note']} [{row['source']}]")
        elif "text" in row:
            lines.append(f"### {row['source']} · records[{row['record']}]\n\n" +
                         "\n".join("> " + s for s in row["text"].splitlines()))
        else:
            lines.append(f"{key} — {row.get('missing') or row.get('error')}")
    if not facts:
        lines.append("Проверка остановлена до обращения к системам.")
    if "rules" in facts:
        lines.append("Срок применяется только при соответствующих условиях. Критичность автоматически не устанавливается.")
    return "\n\n".join(lines)


async def run(task, session, index, folder, ask=input):
    folder.mkdir(parents=True, exist_ok=False)
    facts, trace = {}, [{"task": task}]
    ticket = None
    decision = "Лимит шагов исчерпан. Запись запрещена."
    parsed = parse(task)
    if isinstance(parsed, str):
        decision = parsed
    else:
        code, wants, rules = parsed
        try:
            for step in range(8):
                live = facts.get("status", {})
                if code and not live:
                    allowed = ["status"]
                elif live.get("error"):
                    decision = live["error"]
                    break
                else:
                    reads = (["card", "history"] if code else []) + (["rules"] if rules else [])
                    allowed = [x for x in reads if x not in facts]
                    if not allowed:
                        allowed = ["finish"]
                        if wants and not conflict(facts) and not any("missing" in facts[k] for k in ("card","rules") if k in facts):
                            allowed.append("ticket")
                action, details = choose(task, facts, allowed)
                trace.append({"step": step+1, "allowed": allowed, "action": action, **details})
                print(f"{step+1} · {action}", flush=True)
                if action == "finish":
                    decision = "Сменный лист без записи. Заявка не запрошена или запрещена."
                    if conflict(facts):
                        decision = "Статусы расходятся. Сверить карточку с учётом у мастера. Заявка не создана."
                    elif wants:
                        decision = "Недостаточно оснований для заявки. Нужна проверка мастером."
                    break
                if action == "ticket":
                    print(sheet(task, facts, "Предложен осмотр. Диагноз не установлен."))
                    prompt = PROMPT.format(code)
                    approved = ask(prompt).strip().lower() == "да"
                    trace.append({"confirmation": prompt, "approved": approved})
                    if not approved:
                        decision = "Мастер не подтвердил осмотр. Заявка не создана."
                        break
                    args = dict(code=code, expected=live["status"], approved=True)
                    trace.append({"mcp": "create_ticket", "args": args})
                    result = await session.call_tool("create_ticket", args)
                    if result.isError:
                        raise RuntimeError()
                    row = result.structuredContent or json.loads(result.content[0].text)
                    trace.append({"result": row})
                    if "error" in row:
                        decision = row["error"]
                    else:
                        ticket = row
                        decision = "Создана заявка на осмотр № " + row["number"]
                    break
                if action == "status":
                    trace.append({"mcp": "status", "code": code})
                    result = await session.call_tool("status", {"code": code})
                    if result.isError:
                        raise RuntimeError()
                    row = result.structuredContent or json.loads(result.content[0].text)
                    code = row.get("id", code)
                else:
                    query = task + " " + live.get("name", "")
                    trace.append({"retrieval": action, "query": query, "code": code})
                    row = index.search(action, query, code)
                facts[action] = row
                trace.append({"result": row})
        except Exception as exc:
            decision = "Сбой проверки. Сверьте журнал учёта перед повтором."
            trace.append({"error": type(exc).__name__})
    trace.append({"decision": decision})
    for filename, obj in [("trace", trace), ("ticket", ticket) if ticket else ("refusal", {"reason": decision})]:
        (folder / (filename+".json")).write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf8")
    (folder / "shift.md").write_text(sheet(task, facts, decision), encoding="utf8")
    print(decision, folder)
    return trace


async def main():
    task = " ".join(sys.argv[1:]) or input("Обращение мастера: ")
    params = StdioServerParameters(command=sys.executable, args=[str(ROOT / "server.py")])
    async with stdio_client(params) as streams, ClientSession(*streams) as session:
        await session.initialize()
        await run(task, session, Index(), ROOT / "outbox/runs" / uuid4().hex)


if __name__ == "__main__":
    asyncio.run(main())
