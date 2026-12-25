"""Autonomous Team Coordinator ('Маскоты' mode).
When the user says 'Маскоты, <task>', Antigravity and Claude connect via
`shared_memory/team_board.json`, automatically choose optimal model tiers
for the task complexity, split responsibilities autonomously, execute in
parallel in the background, and report results by voice + sleek popup cards.
"""
import datetime
import json
import pathlib
import re
import threading

APP_DIR = pathlib.Path(__file__).resolve().parent
MASCOT_ROOT = APP_DIR.parent
SHARED_DIR = MASCOT_ROOT / "shared_memory"
BOARD_PATH = SHARED_DIR / "team_board.json"


def select_models_for_task(task: str) -> dict:
    """Autonomously pick model tiers for Antigravity & Claude based on task complexity."""
    t = (task or "").lower()
    heavy_kw = (
        "архитектур", "приложен", "сайт", "3d", "игр", "рефактор", "перепиши",
        "исправь баг", "отлад", "сервер", "база данных", "полностью", "с нуля",
        "architecture", "build", "refactor", "debug", "fullstack", "system",
    )
    is_heavy = len(t) > 110 or any(k in t for k in heavy_kw)
    if is_heavy:
        return {"tier": "pro", "antigravity_model": "pro", "claude_model": "sonnet"}
    return {"tier": "fast", "antigravity_model": "flash", "claude_model": "haiku"}


def split_task_roles(task: str) -> tuple[str, str]:
    """Build complementary autonomous briefs so Antigravity & Claude divide and conquer."""
    board_ref = str(BOARD_PATH)
    ag_brief = (
        f"[АВТОНОМНАЯ КОМАНДА «МАСКОТЫ» — Твоя роль: Antigravity (Координатор / UI / Браузер / Исследование)]\n"
        f"Общая задача от пользователя: {task}\n"
        f"Доска команды (читай и обновляй статус): {board_ref}\n"
        f"1. Проанализируй задачу, возьми на себя часть по планированию, интерфейсу/визуалу, браузеру, поиску и проверке.\n"
        f"2. Не дублируй работу Claude — он параллельно делает код/скрипты/тесты и пишет свой прогресс в {board_ref} и shared_memory/MEMORY.md.\n"
        f"3. Заверши свою часть автономно и выдай короткий итог в 2–4 строки."
    )
    cl_brief = (
        f"[АВТОНОМНАЯ КОМАНДА «МАСКОТЫ» — Твоя роль: Claude (Инженер / Код / Скрипты / Тесты)]\n"
        f"Общая задача от пользователя: {task}\n"
        f"Доска команды (читай и обновляй статус): {board_ref}\n"
        f"1. Возьми на себя реализацию кода, автоматизацию, файлы, тесты и верификацию.\n"
        f"2. Координируйся с Antigravity через {board_ref} и shared_memory/MEMORY.md, чтобы не конфликтовать по файлам.\n"
        f"3. Доведи свою часть до рабочего результата и выдай короткий итог в 2–4 строки."
    )
    return ag_brief, cl_brief


def init_team_board(task: str, models: dict) -> dict:
    SHARED_DIR.mkdir(parents=True, exist_ok=True)
    board = {
        "created_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "task": task,
        "models": models,
        "status": "running",
        "members": {
            "antigravity": {"role": "Coordinator / UI / Research / Browser", "status": "working", "result": ""},
            "claude": {"role": "Engineer / Code / Scripts / Tests", "status": "working", "result": ""},
        },
        "messages": [],
    }
    BOARD_PATH.write_text(json.dumps(board, indent=2, ensure_ascii=False), encoding="utf-8")
    return board


def update_team_member(member: str, status: str, result: str = ""):
    if not BOARD_PATH.exists():
        return
    try:
        board = json.loads(BOARD_PATH.read_text(encoding="utf-8"))
        if member in board.get("members", {}):
            board["members"][member]["status"] = status
            if result:
                board["members"][member]["result"] = result[:1500]
        if all(m.get("status") == "done" for m in board.get("members", {}).values()):
            board["status"] = "done"
        BOARD_PATH.write_text(json.dumps(board, indent=2, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


def post_team_message(sender: str, text: str):
    SHARED_DIR.mkdir(parents=True, exist_ok=True)
    board = {}
    if BOARD_PATH.exists():
        try:
            board = json.loads(BOARD_PATH.read_text(encoding="utf-8"))
        except Exception:
            board = {}
    msgs = board.setdefault("messages", [])
    msgs.append({
        "time": datetime.datetime.now().strftime("%H:%M:%S"),
        "from": sender,
        "text": text[:500],
    })
    board["messages"] = msgs[-30:]
    BOARD_PATH.write_text(json.dumps(board, indent=2, ensure_ascii=False), encoding="utf-8")
