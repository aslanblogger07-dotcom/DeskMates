<div align="center">

<img src="assets/banner.png" alt="DeskMates Banner" width="100%" />

# DeskMates

**Tiny pixel-art AI mascots walking on your Windows taskbar — with instant Voice Calls, local Whisper, hands-free approvals, shared memory, snowball fights & a built-in MCP server.**

<p>
  <a href="https://github.com/aslanblogger07-dotcom/DeskMates/actions"><img src="https://img.shields.io/github/actions/workflow/status/aslanblogger07-dotcom/DeskMates/ci.yml?style=for-the-badge&label=CI" alt="CI" /></a>
  <img src="https://img.shields.io/badge/Windows-10%20%2F%2011-0078D6?style=for-the-badge&logo=windows" alt="Windows" />
  <img src="https://img.shields.io/badge/Python-3.11%2B-3776AB?style=for-the-badge&logo=python&logoColor=white" alt="Python" />
  <img src="https://img.shields.io/badge/MCP-Ready-10B981?style=for-the-badge" alt="MCP" />
  <img src="https://img.shields.io/badge/License-MIT-F59E0B?style=for-the-badge" alt="MIT License" />
</p>

<p>
  <b>English</b> • <a href="README.ru.md">Русский</a>
</p>

<img src="assets/demo.gif" alt="DeskMates Demo" width="720" />

</div>

---

## Why DeskMates?

DeskMates puts two lightweight (`~48×48 px`, `~65 MB RAM`) pixel-art companions right on your Windows taskbar:
- **Left:** **Antigravity** (rainbow arch with a glossy visor)
- **Right:** **Claude / Clawd** (terracotta pixel crab)
- **Plus unlimited custom mascots** added dynamically by you or any AI via **MCP**!

Both mascots work **directly with your own local subscriptions & desktop apps** — zero third-party APIs or proxies required.

---

## Key Features

| Feature | Description |
| :--- | :--- |
| **Background Voice Calls** | Press **`Right Ctrl + Shift + . (Ю)`** (Antigravity) or **`Right Ctrl + Shift + / (?)`** (Claude) — or say **«Гравити»** / **«Клод»** — to start a native voice call **without stealing your screen**. Auto-hangs up after **10 seconds of silence** or when you say **«Стоп» / «Stop»**. |
| **Owner Voiceprint Lock** | Built-in pure-NumPy speaker verification (`app/speaker_id.py`) with 3-phrase calibration in right-click menu — mascots wake up **only on your voice** and ignore strangers or videos. |
| **Autonomous Team Mode («Маскоты»)** | Say **«Маскоты, <task>»** — Antigravity & Claude connect via `shared_memory/team_board.json`, auto-select optimal model tiers (`pro`/`flash` & `sonnet`/`haiku`), divide roles autonomously, execute in parallel, and sync results. |
| **Call-Style Neural Voices & App-Styled Popups** | Each mascot has its own distinct lifelike voice (`app/tts.py`, `edge-tts` + SAPI5 fallback) and calls you out loud instead of popping noisy text. Finished results open in compact **Antigravity-styled** or **Claude-styled** cards — just say **«Всё»** or **«Стоп»** to dismiss. |
| **Local Whisper Dictation** | Press **`Right Ctrl + . (Ю)`** or **`Right Ctrl + / (?)`** to dictate with offline **`faster-whisper` (`large-v3-turbo` on CUDA / CPU)** in RU / KZ / EN. |
| **Hands-Free Approvals** | Mascots watch their AI windows passively, showing comic thought bubbles (`💭 Думаю...`, `🔐 Прошу разрешение`). Just say **«Разрешаю» / «Allow»** (or **«Запрещаю» / «Deny»**) — DeskMates clicks the permission button automatically via Windows UI Automation. |
| **Live Taskbar Voice Commands** | Tell a mascot *«отойди правее»*, *«подвинься левее»*, *«отойди в сторону»*, *«замри»*, *«гуляй»*, *«прыгни»*, *«кинь снежок»*, *«новый год»*, *«обычный стиль»* — it obeys immediately on the taskbar without spending AI tokens. |
| **Dedicated Sessions + Shared Memory** | Isolated home directories (`Antigravity/`, `Claude/`) with one persistent session per mascot (say *«создай новую сессию»* to start fresh) synced through `shared_memory/MEMORY.md`. |
| **Themes & Fun Easter Eggs** | Switch between **Normal** and **New Year** (Santa hats, scarf, falling snow). Enjoy random parabolic **snowball fights** across your taskbar, double-click joy hops, and idle waves/yawns. |
| **Built-in MCP Server** | Zero-dependency stdio JSON-RPC 2.0 server (`app/mcp_server.py`) so any AI can spawn its own taskbar mascot, display bubbles, throw snowballs, and read/write shared memory with 2-second hot-reload. |

---

## Themes Preview

<div align="center">
  <img src="assets/preview_mascots.png" alt="Normal vs New Year Themes" width="720" />
</div>

---

## Global Hotkeys (Layout-Independent: EN / RU / KZ)

| Shortcut | Action |
| :--- | :--- |
| **`Right Ctrl + Shift + .`** *(Russian `Ю`)* | Start / stop **Live Voice Call** with **Antigravity** |
| **`Right Ctrl + Shift + /`** *(key `?`)* | Start / stop **Live Voice Call** with **Claude** |
| **`Right Ctrl + .`** *(Russian `Ю`)* | **Whisper dictation** / taskbar commands for **Antigravity** |
| **`Right Ctrl + /`** *(key `?`)* | **Whisper dictation** / taskbar commands for **Claude** |
| **Left-Click on Mascot** | Trigger active mode (Voice Call or Whisper — switchable via right-click) |
| **Double-Click on Mascot** | Joy hop & greeting |
| **Right-Click on Mascot** | Theme toggle, Snowball fight, Click mode, Language, Claude CLI/Desktop, Exit |

---

## Architecture

```mermaid
flowchart LR
    U[User: Click / Hotkey / Voice] --> APP[app/app.py\nOverlay GUI + Snowballs]
    APP --> VK[app/voice.py\n10s Silence / Stop / Whisper]
    APP --> RT[app/router.py\nVoice Calls + UIA Approvals + Sessions]
    RT --> AG[Antigravity/\nDedicated Session]
    RT --> CL[Claude/\nDedicated Session]
    AG <--> MEM[shared_memory/MEMORY.md]
    CL <--> MEM
    MCP[app/mcp_server.py\nStdio JSON-RPC 2.0] --> REG[mascots_registry.json\nHot-Reload 2s]
    MCP --> CMD[app/commands.jsonl]
    REG --> APP
    CMD --> APP
```

---

## Quick Start (Windows 10 / 11)

```powershell
git clone https://github.com/aslanblogger07-dotcom/DeskMates.git
cd DeskMates
.\install.ps1
```

Or manually:

```powershell
pip install -r requirements.txt
wscript.exe app\start_mascots.vbs
```

To enable launch on Windows startup, pass `-Autostart`:

```powershell
.\install.ps1 -Autostart
```

---

## Connecting the MCP Server

Give any AI agent (Antigravity, Claude Code, Claude Desktop, Cursor) the ability to add its own mascot, speak in thought bubbles, start snowball fights, and share memory:

```json
{
  "mcpServers": {
    "deskmates": {
      "command": "python",
      "args": ["C:/path/to/DeskMates/app/mcp_server.py"]
    }
  }
}
```

### Available MCP Tools

| Tool | Purpose |
| :--- | :--- |
| `list_mascots` | List all active mascots from `mascots_registry.json` |
| `add_mascot` | Dynamically spawn a new mascot (`id`, `name`, `zone`, `color`, `shape`: `bot`/`cat`/`antigravity`/`claude`, or custom `sprite_path`) |
| `remove_mascot` | Remove a custom mascot by `id` |
| `mascot_say` | Display a comic thought/status bubble above any mascot |
| `throw_snowball` | Launch a parabolic pixel snowball from one mascot to another |
| `read_shared_memory` | Read `shared_memory/MEMORY.md` |
| `write_shared_memory` | Append context notes to `shared_memory/MEMORY.md` |

---

## Project Structure

```text
DeskMates/
├── Antigravity/             # Dedicated workspace & AGENTS.md for Antigravity
├── Claude/                  # Dedicated workspace & CLAUDE.md for Claude
├── shared_memory/           # Shared MEMORY.md between all mascots
├── app/
│   ├── app.py               # Transparent taskbar overlay, animations & snowball engine
│   ├── sprites.py           # 48x48 pixel-art renderer (Normal + New Year + Custom)
│   ├── voice.py             # Call monitor (10s silence / 'Стоп') & faster-whisper
│   ├── router.py            # Direct voice calls, UIA approvals & dedicated sessions
│   ├── hotkeys.py           # Low-level Win32 global keyboard hook (WH_KEYBOARD_LL)
│   ├── mcp_server.py        # Zero-dependency stdio MCP server (7 tools)
│   └── start_mascots.vbs    # Silent windowless launcher
├── assets/                  # Banner, animated demo GIF & theme preview
├── tests/                   # Automated unit tests (sprites, parser, MCP server)
├── mascots_registry.json    # Hot-reloaded mascot definitions
├── install.ps1              # One-command installer + optional Windows Startup shortcut
└── requirements.txt
```

---

## Running Tests

```powershell
python -m unittest discover -s tests -v
```

---

## Contributing & License

Pull requests for new pixel-art shapes, themes, or platform adapters are welcome! See [CONTRIBUTING.md](CONTRIBUTING.md).

Released under the [MIT License](LICENSE).
