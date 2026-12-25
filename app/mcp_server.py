"""DeskMates MCP Server (stdio JSON-RPC 2.0, zero external dependencies).
Allows any AI (Antigravity, Claude, Codex, etc.) to dynamically add/remove taskbar mascots,
trigger thought/permission bubbles, launch snowball fights, and read/write shared memory.
"""
import datetime
import json
import pathlib
import sys

APP_DIR = pathlib.Path(__file__).resolve().parent
MASCOT_ROOT = APP_DIR.parent
REGISTRY_PATH = MASCOT_ROOT / "mascots_registry.json"
COMMANDS_PATH = APP_DIR / "commands.jsonl"
SHARED_MEM_DIR = MASCOT_ROOT / "shared_memory"
MEMORY_MD = SHARED_MEM_DIR / "MEMORY.md"

TOOLS = [
    {
        "name": "list_mascots",
        "description": "List all registered DeskMates taskbar mascots.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "add_mascot",
        "description": "Add a new custom AI mascot to the Windows taskbar (hot-reloaded automatically within 2 seconds).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "id": {"type": "string", "description": "Unique slug id, e.g. 'codex', 'gemini', 'ollama'"},
                "name": {"type": "string", "description": "Display name shown in bubbles"},
                "zone": {"type": "string", "enum": ["left", "center", "right"], "default": "center"},
                "color": {"type": "string", "description": "Hex accent color, e.g. '#10b981'", "default": "#8b5cf6"},
                "shape": {"type": "string", "enum": ["bot", "cat", "antigravity", "claude"], "default": "bot"},
                "sprite_path": {"type": "string", "description": "Optional path to a PNG sprite"},
            },
            "required": ["id", "name"],
        },
    },
    {
        "name": "remove_mascot",
        "description": "Remove a custom mascot by id (built-in mascots cannot be deleted).",
        "inputSchema": {
            "type": "object",
            "properties": {"id": {"type": "string"}},
            "required": ["id"],
        },
    },
    {
        "name": "mascot_say",
        "description": "Show a floating comic thought/status bubble above a mascot.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "id": {"type": "string", "description": "Mascot id, e.g. 'antigravity' or 'claude'"},
                "text": {"type": "string", "description": "Short message text"},
                "seconds": {"type": "number", "default": 4},
            },
            "required": ["id", "text"],
        },
    },
    {
        "name": "throw_snowball",
        "description": "Make one mascot throw a pixel snowball at another mascot across the taskbar.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "from_id": {"type": "string", "default": "antigravity"},
                "to_id": {"type": "string", "default": "claude"},
            },
        },
    },
    {
        "name": "read_shared_memory",
        "description": "Read the shared MEMORY.md used by all DeskMates mascots.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "write_shared_memory",
        "description": "Append a note to the shared MEMORY.md so all mascots see it.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "author": {"type": "string", "description": "Mascot or agent name"},
                "note": {"type": "string", "description": "Note to append"},
            },
            "required": ["author", "note"],
        },
    },
    {
        "name": "team_handoff",
        "description": "Post a coordination message between Antigravity and Claude on shared_memory/team_board.json during autonomous team tasks.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "sender": {"type": "string", "description": "Sender mascot ('antigravity' or 'claude')"},
                "message": {"type": "string", "description": "Coordination note, task split, or handoff status"},
            },
            "required": ["sender", "message"],
        },
    },
]


def _load_registry() -> dict:
    if REGISTRY_PATH.exists():
        try:
            return json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {"mascots": []}


def _save_registry(reg: dict):
    REGISTRY_PATH.write_text(json.dumps(reg, indent=2, ensure_ascii=False), encoding="utf-8")


def _push_command(cmd: dict):
    with COMMANDS_PATH.open("a", encoding="utf-8") as f:
        f.write(json.dumps(cmd, ensure_ascii=False) + "\n")


def _handle_tool(name: str, args: dict) -> str:
    if name == "list_mascots":
        return json.dumps(_load_registry(), ensure_ascii=False, indent=2)

    if name == "add_mascot":
        mid = (args.get("id") or "").strip().lower()
        mname = (args.get("name") or mid).strip()
        if not mid:
            return "Error: 'id' is required"
        reg = _load_registry()
        mascots = [m for m in reg.get("mascots", []) if m.get("id") != mid]
        home = MASCOT_ROOT / mname
        home.mkdir(parents=True, exist_ok=True)
        shape = args.get("shape", "bot")
        spec = {
            "id": mid,
            "name": mname,
            "renderer": shape if shape in ("antigravity", "claude") else "custom",
            "shape": shape,
            "zone": args.get("zone", "center"),
            "color": args.get("color", "#8b5cf6"),
            "sprite_path": args.get("sprite_path", ""),
            "home_dir": str(home),
            "builtin": False,
        }
        mascots.append(spec)
        reg["mascots"] = mascots
        _save_registry(reg)
        return json.dumps({"ok": True, "added": spec}, ensure_ascii=False)

    if name == "remove_mascot":
        mid = (args.get("id") or "").strip().lower()
        reg = _load_registry()
        before = reg.get("mascots", [])
        target = next((m for m in before if m.get("id") == mid), None)
        if not target:
            return json.dumps({"ok": False, "error": f"Mascot '{mid}' not found"})
        if target.get("builtin"):
            return json.dumps({"ok": False, "error": "Cannot remove built-in mascot"})
        reg["mascots"] = [m for m in before if m.get("id") != mid]
        _save_registry(reg)
        return json.dumps({"ok": True, "removed": mid})

    if name == "mascot_say":
        _push_command({
            "type": "say",
            "id": args.get("id", "antigravity"),
            "text": str(args.get("text", ""))[:140],
            "seconds": float(args.get("seconds", 4)),
        })
        return json.dumps({"ok": True})

    if name == "throw_snowball":
        _push_command({
            "type": "snowball",
            "from_id": args.get("from_id", "antigravity"),
            "to_id": args.get("to_id", "claude"),
        })
        return json.dumps({"ok": True})

    if name == "read_shared_memory":
        return MEMORY_MD.read_text(encoding="utf-8") if MEMORY_MD.exists() else ""

    if name == "write_shared_memory":
        SHARED_MEM_DIR.mkdir(parents=True, exist_ok=True)
        ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        line = f"- [{ts}] **{args.get('author', 'AI')}**: {args.get('note', '')}\n"
        with MEMORY_MD.open("a", encoding="utf-8") as f:
            f.write(line)
        return json.dumps({"ok": True, "appended": line.strip()}, ensure_ascii=False)

    if name == "team_handoff":
        import team
        sender = str(args.get("sender", "ai"))
        message = str(args.get("message", ""))
        team.post_team_message(sender, message)
        return json.dumps({"ok": True, "board": str(team.BOARD_PATH)}, ensure_ascii=False)

    return json.dumps({"ok": False, "error": f"Unknown tool: {name}"})


def main():
    for raw in sys.stdin:
        raw = raw.strip()
        if not raw:
            continue
        try:
            req = json.loads(raw)
        except Exception:
            continue

        req_id = req.get("id")
        method = req.get("method", "")
        params = req.get("params") or {}

        if method == "notifications/initialized":
            continue

        if method == "initialize":
            result = {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "deskmates-mcp", "version": "1.0.0"},
            }
        elif method == "tools/list":
            result = {"tools": TOOLS}
        elif method == "tools/call":
            text = _handle_tool(params.get("name", ""), params.get("arguments") or {})
            result = {"content": [{"type": "text", "text": text}]}
        else:
            result = {}

        if req_id is not None:
            resp = {"jsonrpc": "2.0", "id": req_id, "result": result}
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
