# Claude Mascot Workspace

This folder is the dedicated home directory for the **Claude** taskbar mascot.

## Guidelines
1. Read shared memory before acting: `../shared_memory/MEMORY.md` (and `../shared_memory/history.jsonl` if present).
2. After completing notable tasks, append a concise summary to `../shared_memory/MEMORY.md` so other mascots stay in sync.
3. When the user asks to create a new session, start a clean session inside this directory.
4. Prefer fast, non-intrusive computer control tools (`cua-driver`, browser CLI, batched scripts) to minimize latency.
