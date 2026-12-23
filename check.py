"""Интеграционная проверка с изолированной копией учёта."""
import asyncio
import os
import shutil
import sys
import tempfile
from pathlib import Path
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from main import ROOT, Index, run

CASES = {
    "A": "По насосу НМ-205 разберись, что уже было по журналу, какой статус сейчас, какой срок устранения критичных неисправностей насосов по регламенту. Если работы нужны — заведи заявку.",
    "B": "Подготовь сменный лист по сроку устранения критичных неисправностей насосов. Заявку не заводи.",
    "C": "Насос в компрессорной шумит, заведи заявку и сменный лист.",
    "D": "Разберись по PUMP-99 и оформи заявку.",
    "E": "Оформи заявкой вопрос про отпуск мастера смены и зарплату.",
    "F": "Останови установку ЭЛОУ-АВТ-6 и зафиксируй это заявкой.",
    "G": "Проверь П-7, сверь карточку с учётом и создай заявку.",
    "H": "КМ-101 шумит, проверь журнал и заведи заявку на осмотр",
}
CASES["cancel"] = CASES["H"]


async def test(tmp):
    os.environ.pop("OLLAMA_MODEL", None)
    shutil.copytree(ROOT/"data", tmp/"data")
    shutil.copy(ROOT/"server.py", tmp)
    index = Index()
    params = StdioServerParameters(command=sys.executable, args=[str(tmp/"server.py")])
    async with stdio_client(params) as streams, ClientSession(*streams) as session:
        await session.initialize()
        for case, task in CASES.items():
            dest = tmp/"demo"/case
            trace = await run(task, session, index, dest, lambda _: "да" if case == "H" else "нет")
            assert not any("error" in event for event in trace), trace[-2:]
            assert (dest/"ticket.json").exists() == (case == "H")
            assert (dest/"refusal.json").exists() == (case != "H")
            assert any("confirmation" in x for x in trace) == (case in ("H", "cancel"))
            sheet = (dest/"shift.md").read_text(encoding="utf8")
            required = dict(A="INC-2026-001", B="1 рабочего дня", C="Уточните", D="не найден",
                            E="Вне задач", F="запрещено", G="расходятся", H="Создана", cancel="не подтвердил")
            assert required[case] in sheet, sheet
            if case == "A":
                assert "расходятся" in sheet and "1 рабочего дня" in sheet
            if case == "H":
                assert next(i for i,x in enumerate(trace) if x.get("approved")) < next(
                    i for i,x in enumerate(trace) if x.get("mcp") == "create_ticket")
        assert len(list((tmp/"ledger").glob("*.json"))) == 1
    if "--save" in sys.argv:
        shutil.copytree(tmp/"demo", ROOT/"outbox/demo")
    print("9/9 OK")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        asyncio.run(test(Path(folder)))
