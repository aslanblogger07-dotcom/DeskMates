"""Direct routing for Antigravity & Claude mascots with:
  - Dedicated home folders: ./Antigravity & ./Claude
  - One persistent managed session per mascot (with 'создай новую сессию' command)
  - Shared memory log: ./shared_memory/MEMORY.md & history.jsonl
  - Hands-free voice permission approval ('Разрешаю' / 'Запрещаю') via Windows UI Automation
  - Passive state polling ('permission' / 'thinking' / 'idle') for mascot thought bubbles
"""
import ctypes
import datetime
import json
import os
import pathlib
import re
import subprocess
import threading
import time
import urllib.request
from ctypes import wintypes

import numpy as np
from PIL import Image, ImageGrab

u32 = ctypes.windll.user32
k32 = ctypes.windll.kernel32

APP_DIR = pathlib.Path(__file__).resolve().parent
MASCOT_ROOT = APP_DIR.parent
ANTIGRAVITY_DIR = MASCOT_ROOT / "Antigravity"
CLAUDE_DIR = MASCOT_ROOT / "Claude"
SHARED_MEM_DIR = MASCOT_ROOT / "shared_memory"
MEMORY_MD = SHARED_MEM_DIR / "MEMORY.md"
HISTORY_JSONL = SHARED_MEM_DIR / "history.jsonl"
ENV_CACHE = APP_DIR / "antigravity_env.json"
SESSIONS_PATH = APP_DIR / "sessions.json"

CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002
VK_CONTROL = 0x11
VK_MENU = 0x12
VK_RETURN = 0x0D
VK_V = 0x56
VK_N = 0x4E
KEYEVENTF_KEYUP = 0x0002


def _ensure_dirs():
    for d in (ANTIGRAVITY_DIR, CLAUDE_DIR, SHARED_MEM_DIR):
        d.mkdir(parents=True, exist_ok=True)


def log_shared_memory(target: str, text: str, status: str = "sent"):
    """Append every voice task to shared_memory so both Antigravity and Claude stay in sync."""
    _ensure_dirs()
    ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    label = "Antigravity" if target == "antigravity" else "Claude"
    try:
        with HISTORY_JSONL.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"time": ts, "mascot": label, "text": text, "status": status}, ensure_ascii=False) + "\n")
    except Exception:
        pass
    try:
        if MEMORY_MD.exists():
            lines = MEMORY_MD.read_text(encoding="utf-8").splitlines()
        else:
            lines = ["# Общая память маскотов (Antigravity & Claude)", "", "## Последние голосовые поручения"]
        lines.append(f"- [{ts}] **{label}**: {text}")
        # Keep MEMORY.md lean (header + last 40 entries)
        if len(lines) > 65:
            marker = next((i for i, l in enumerate(lines) if l.startswith("## Последние голосовые")), None)
            if marker is not None:
                lines = lines[: marker + 1] + lines[-40:]
        MEMORY_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")
    except Exception:
        pass


def _load_sessions() -> dict:
    if SESSIONS_PATH.exists():
        try:
            return json.loads(SESSIONS_PATH.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {"antigravity_id": "", "claude_started": False}


def _save_sessions(data: dict):
    try:
        SESSIONS_PATH.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


def save_antigravity_env_if_present():
    addr = os.environ.get("ANTIGRAVITY_LS_ADDRESS", "").strip()
    csrf = os.environ.get("ANTIGRAVITY_CSRF_TOKEN", "").strip()
    if addr and csrf:
        try:
            ENV_CACHE.write_text(json.dumps({"address": addr, "csrf": csrf}, indent=2), encoding="utf-8")
        except Exception:
            pass


def _load_antigravity_env():
    addr = os.environ.get("ANTIGRAVITY_LS_ADDRESS", "").strip()
    csrf = os.environ.get("ANTIGRAVITY_CSRF_TOKEN", "").strip()
    if addr and csrf:
        return addr, csrf
    if ENV_CACHE.exists():
        try:
            d = json.loads(ENV_CACHE.read_text(encoding="utf-8"))
            return d.get("address", ""), d.get("csrf", "")
        except Exception:
            pass
    return "", ""


def _set_clipboard(text: str):
    u32.OpenClipboard(0)
    try:
        u32.EmptyClipboard()
        data = (text + "\0").encode("utf-16-le")
        h_mem = k32.GlobalAlloc(GMEM_MOVEABLE, len(data))
        ptr = k32.GlobalLock(h_mem)
        ctypes.memmove(ptr, data, len(data))
        k32.GlobalUnlock(h_mem)
        u32.SetClipboardData(CF_UNICODETEXT, h_mem)
    finally:
        u32.CloseClipboard()


def _send_key_combo(*vks):
    for vk in vks:
        u32.keybd_event(vk, 0, 0, 0)
        time.sleep(0.02)
    for vk in reversed(vks):
        u32.keybd_event(vk, 0, KEYEVENTF_KEYUP, 0)
        time.sleep(0.02)


def _find_window(matcher):
    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def enum_cb(hwnd, _):
        if not u32.IsWindowVisible(hwnd):
            return True
        buf = ctypes.create_unicode_buffer(300)
        u32.GetWindowTextW(hwnd, buf, 300)
        title = buf.value
        if title and matcher(title):
            found.append((hwnd, title))
        return True

    u32.EnumWindows(enum_cb, 0)
    return found[0][0] if found else None


def _bring_to_front(hwnd) -> bool:
    if not hwnd:
        return False
    u32.ShowWindow(hwnd, 9 if u32.IsIconic(hwnd) else 5)
    u32.keybd_event(VK_MENU, 0, 0, 0)
    u32.SetForegroundWindow(hwnd)
    u32.keybd_event(VK_MENU, 0, KEYEVENTF_KEYUP, 0)
    time.sleep(0.25)
    return True


def _paste_and_enter(text: str):
    _set_clipboard(text)
    time.sleep(0.08)
    _send_key_combo(VK_CONTROL, VK_V)
    time.sleep(0.12)
    _send_key_combo(VK_RETURN)


_NEW_SESSION_RE = re.compile(
    r"(создай|создайте|открой|начни|новую|новая)\s+(новую\s+)?сесси[юя]|new\s+session",
    re.I,
)


def wants_new_session(text: str) -> bool:
    return bool(_NEW_SESSION_RE.search(text or ""))


def _wrap_with_memory_hint(target: str, text: str) -> str:
    home = ANTIGRAVITY_DIR if target == "antigravity" else CLAUDE_DIR
    return (
        f"[Голос через маскота | папка: {home} | общая память: {MEMORY_MD}]\n"
        f"{text}"
    )


def send_to_antigravity(text: str, on_result=None, model: str | None = None) -> tuple[bool, str]:
    """Run Antigravity task silently in the background (no big window switch!) and
    deliver the final result summary to `on_result(title, body)` for the sleek popup card.
    """
    _ensure_dirs()
    sessions = _load_sessions()
    need_new = wants_new_session(text) or not sessions.get("antigravity_id")
    wrapped = _wrap_with_memory_hint("antigravity", text)
    log_shared_memory("antigravity", text)

    addr, csrf = _load_antigravity_env()
    if addr and csrf:
        try:
            url = f"http://{addr}/product.v1.ConversationService/CreateConversation"
            body_obj = {
                "title": text[:60] if need_new else "Маскот Antigravity",
                "tags": ["mascot-antigravity"],
                "prompt": [{"text": wrapped}],
            }
            if model:
                body_obj["model"] = model
            payload = json.dumps(body_obj).encode("utf-8")
            req = urllib.request.Request(
                url,
                data=payload,
                method="POST",
                headers={
                    "Content-Type": "application/json",
                    "Connect-Protocol-Version": "1",
                    "x-antigravity-csrf-token": csrf,
                },
            )
            with urllib.request.urlopen(req, timeout=6) as resp:
                if 200 <= resp.status < 300:
                    data = json.loads(resp.read().decode("utf-8"))
                    cid = data.get("conversation", {}).get("id", "")
                    if cid:
                        sessions["antigravity_id"] = cid
                        _save_sessions(sessions)
                        if on_result:
                            threading.Thread(
                                target=_watch_antigravity_result,
                                args=(addr, csrf, cid, text, on_result),
                                daemon=True,
                            ).start()
                    return True, "Antigravity работает в фоне"
        except Exception:
            pass

    # Fallback only if local ConversationService isn't reachable
    prev_hwnd = u32.GetForegroundWindow()
    hwnd = _find_window(lambda t: "Antigravity" in t or t.endswith("Antigravity"))
    if hwnd and _bring_to_front(hwnd):
        if need_new:
            _send_key_combo(VK_CONTROL, VK_N)
            time.sleep(0.35)
        _paste_and_enter(wrapped)
        if prev_hwnd and prev_hwnd != hwnd:
            time.sleep(0.1)
            _bring_to_front(prev_hwnd)
        return True, "Отправлено в Antigravity"

    return False, "Не найдено окно или сервер Antigravity"


def _watch_antigravity_result(addr: str, csrf: str, cid: str, prompt_text: str, on_result):
    """Poll GetConversation silently until Antigravity finishes, then read its final response."""
    import threading as _th
    time.sleep(2.5)
    summary = ""
    for _ in range(90):  # up to ~3 minutes
        try:
            url = f"http://{addr}/product.v1.ConversationService/GetConversation"
            req = urllib.request.Request(
                url,
                data=json.dumps({"conversationId": cid}).encode("utf-8"),
                method="POST",
                headers={
                    "Content-Type": "application/json",
                    "Connect-Protocol-Version": "1",
                    "x-antigravity-csrf-token": csrf,
                },
            )
            with urllib.request.urlopen(req, timeout=4) as resp:
                d = json.loads(resp.read().decode("utf-8"))
                st = d.get("state") or d.get("conversation", {}).get("state") or {}
                summary = st.get("summary") or summary
                if st.get("runState") == "RUN_STATE_IDLE":
                    break
        except Exception:
            break
        time.sleep(2.0)

    # Try reading latest assistant reply from local Antigravity transcript
    reply = ""
    transcript = pathlib.Path(os.environ.get("USERPROFILE", "")) / ".gemini" / "antigravity" / "brain" / cid / ".system_generated" / "logs" / "transcript.jsonl"
    if transcript.exists():
        try:
            for line in reversed(transcript.read_text(encoding="utf-8", errors="ignore").splitlines()):
                obj = json.loads(line)
                if obj.get("type") == "PLANNER_RESPONSE" and obj.get("content"):
                    reply = str(obj["content"]).strip()
                    break
        except Exception:
            pass

    body = reply or summary or f"Задача «{prompt_text[:60]}» выполнена."
    log_shared_memory("antigravity", f"[Итог] {body[:220]}", status="done")
    on_result("Antigravity — Готово", body)


def send_to_claude(text: str, mode: str = "cli", new_chat: bool = False, on_result=None, model: str | None = None) -> tuple[bool, str]:
    """Run Claude completely in the background (zero big window popup!) inside ./Claude
    and show its finished response in the sleek Claude-styled popup card.
    """
    _ensure_dirs()
    sessions = _load_sessions()
    need_new = new_chat or wants_new_session(text)
    wrapped = _wrap_with_memory_hint("claude", text)
    log_shared_memory("claude", text)

    if mode == "cli":
        claude_exe = pathlib.Path(os.environ.get("USERPROFILE", "")) / ".local" / "bin" / "claude.exe"
        cmd = str(claude_exe) if claude_exe.exists() else "claude"
        use_continue = bool(sessions.get("claude_started")) and not need_new
        args = [cmd]
        if use_continue:
            args.append("-c")
        if model:
            args.extend(["--model", model])
        args.extend(["-p", wrapped])
        try:
            sessions["claude_started"] = True
            _save_sessions(sessions)

            def _run_bg():
                try:
                    proc = subprocess.run(
                        args,
                        cwd=str(CLAUDE_DIR),
                        capture_output=True,
                        text=True,
                        encoding="utf-8",
                        errors="replace",
                        timeout=240,
                        creationflags=subprocess.CREATE_NO_WINDOW,
                    )
                    out = (proc.stdout or "").strip() or (proc.stderr or "").strip() or "Готово (пустой ответ)."
                    log_shared_memory("claude", f"[Итог] {out[:220]}", status="done")
                    if on_result:
                        on_result("Claude — Готово", out)
                except Exception as exc:
                    if on_result:
                        on_result("Claude — Ошибка", str(exc))

            threading.Thread(target=_run_bg, daemon=True).start()
            return True, "Claude работает в фоне"
        except Exception as e:
            return False, f"Ошибка Claude Code: {str(e)[:35]}"

    # Claude Desktop fallback — paste & immediately restore user's previous window
    prev_hwnd = u32.GetForegroundWindow()
    hwnd = _find_window(lambda t: t == "Claude" or t.endswith("— Claude") or t.endswith("- Claude"))
    if not hwnd:
        try:
            subprocess.Popen(["explorer.exe", "claude://claude.ai/new"])
        except Exception:
            return False, "Не удалось открыть Claude Desktop"
        for _ in range(30):
            time.sleep(0.25)
            hwnd = _find_window(lambda t: t == "Claude" or t.endswith("— Claude") or t.endswith("- Claude"))
            if hwnd:
                break

    if not hwnd:
        return False, "Окно Claude не найдено"

    _bring_to_front(hwnd)
    if need_new:
        _send_key_combo(VK_CONTROL, VK_N)
        time.sleep(0.3)
    _paste_and_enter(wrapped)
    if prev_hwnd and prev_hwnd != hwnd:
        time.sleep(0.1)
        _bring_to_front(prev_hwnd)
    return True, "Новая сессия Claude" if need_new else "Отправлено в Claude"


_ALLOW_RE = re.compile(
    r"^(разрешаю|разрешить|разреши|одобряю|одобрить|подтверждаю|подтвердить|"
    r"принять|принимаю|давай|ок|окей|да|рұқсат|allow|approve|accept|yes|ok|confirm|proceed)$",
    re.I,
)
_DENY_RE = re.compile(
    r"^(запрещаю|запретить|не разрешаю|отклоняю|отклонить|отмена|отменить|нет|"
    r"deny|reject|decline|cancel|no)$",
    re.I,
)


def parse_permission_intent(text: str) -> str | None:
    cleaned = re.sub(r"[^\w\s]+", " ", (text or "").strip().lower())
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if not cleaned:
        return None
    words = cleaned.split()
    if len(words) > 3:
        return None
    if _ALLOW_RE.match(cleaned) or (len(words) <= 2 and any(_ALLOW_RE.match(w) for w in words) and "не" not in words):
        return "allow"
    if _DENY_RE.match(cleaned) or (len(words) <= 2 and any(_DENY_RE.match(w) for w in words)):
        return "deny"
    return None


def parse_mascot_action(text: str) -> str | None:
    """Detect direct physical taskbar commands addressed to the mascot itself.
    Returns one of: 'move_right', 'move_left', 'move_away', 'stop_walk', 'start_walk',
    'jump', 'snowball', 'theme_newyear', 'theme_normal', or None.
    """
    t = re.sub(r"[^\w\s]+", " ", (text or "").strip().lower())
    t = re.sub(r"\s+", " ", t).strip()
    if not t or len(t.split()) > 6:
        return None
    if re.search(r"(правее|направо|вправо|в\s+правый|move\s+right)", t):
        return "move_right"
    if re.search(r"(левее|налево|влево|в\s+левый|move\s+left)", t):
        return "move_left"
    if re.search(r"(отойди|подвинься|уйди|в\s+сторону|не\s+мешай|спрячься|скройся|move\s+away|hide)", t):
        return "move_away"
    if re.search(r"(замри|не\s+ходи|остановись|стой\s+на\s+месте|хватит\s+ходить|pause\s+walk)", t):
        return "stop_walk"
    if re.search(r"(ходи|гуляй|иди\s+гуляй|побежали|возобнови\s+ходьбу|walk)", t):
        return "start_walk"
    if re.search(r"(прыгни|подпрыгни|прыгай|jump|hop)", t):
        return "jump"
    if re.search(r"(снежок|снежком|снежки|кинь\s+снег|snowball)", t):
        return "snowball"
    if re.search(r"(новогодн|новый\s+год|надень\s+шапк|шапочк|new\s+year)", t):
        return "theme_newyear"
    if re.search(r"(обычный\s+стиль|сними\s+шапк|normal\s+theme)", t):
        return "theme_normal"
    return None


def click_permission_button(target: str, intent: str = "allow") -> tuple[bool, str]:
    if target == "antigravity":
        hwnd = _find_window(lambda t: "Antigravity" in t or t.endswith("Antigravity"))
    else:
        hwnd = _find_window(lambda t: t == "Claude" or t.endswith("— Claude") or t.endswith("- Claude"))

    if not hwnd:
        return False, f"Окно {'Antigravity' if target == 'antigravity' else 'Claude'} не найдено"

    _bring_to_front(hwnd)

    if intent == "allow":
        pattern = r"(?i)^(allow(\s+once|\s+always|\s+for\s+this\s+chat)?|approve|accept(\s+all)?|confirm|proceed|run(\s+command)?|continue|yes|разрешить(\s+всегда|\s+один\s+раз)?|одобрить|принять(\s+все)?|подтвердить|выполнить|продолжить|да)$"
    else:
        pattern = r"(?i)^(deny|reject|decline|cancel|no|запретить|отклонить|отмена|отменить|нет)$"

    ps_script = f"""
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
$root = [System.Windows.Automation.AutomationElement]::FromHandle([IntPtr]{int(hwnd)})
if (-not $root) {{ Write-Output "NO_ROOT"; exit 0 }}
$cond = New-Object System.Windows.Automation.PropertyCondition(
  [System.Windows.Automation.AutomationElement]::ControlTypeProperty,
  [System.Windows.Automation.ControlType]::Button
)
$btns = $root.FindAll([System.Windows.Automation.TreeScope]::Descendants, $cond)
$pat = '{pattern}'
$match = $null
for ($i = $btns.Count - 1; $i -ge 0; $i--) {{
  $b = $btns[$i]
  $name = ($b.Current.Name -as [string])
  if (-not $name) {{ continue }}
  $name = $name.Trim()
  if ($name -match $pat -and -not $b.Current.IsOffscreen -and $b.Current.IsEnabled) {{
    $match = $b
    break
  }}
}}
if (-not $match) {{ Write-Output "NOT_FOUND"; exit 0 }}
$n = $match.Current.Name.Trim()
$inv = $null
if ($match.TryGetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern, [ref]$inv)) {{
  $inv.Invoke()
  Write-Output "INVOKED:$n"
}} else {{
  $r = $match.Current.BoundingRectangle
  $cx = [int]($r.Left + $r.Width / 2)
  $cy = [int]($r.Top + $r.Height / 2)
  Write-Output "CLICK:$cx,$cy:$n"
}}
"""
    try:
        res = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_script],
            capture_output=True,
            text=True,
            timeout=6,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        out = (res.stdout or "").strip().splitlines()
        line = out[-1].strip() if out else ""
        if line.startswith("INVOKED:"):
            btn_name = line.split(":", 1)[1]
            return True, f"Разрешено ({btn_name})" if intent == "allow" else f"Отклонено ({btn_name})"
        if line.startswith("CLICK:"):
            _, coords, btn_name = line.split(":", 2)
            cx, cy = map(int, coords.split(","))
            old = wintypes.POINT()
            u32.GetCursorPos(ctypes.byref(old))
            u32.SetCursorPos(cx, cy)
            u32.mouse_event(2, 0, 0, 0, 0)
            u32.mouse_event(4, 0, 0, 0, 0)
            time.sleep(0.05)
            u32.SetCursorPos(old.x, old.y)
            return True, f"Разрешено ({btn_name})" if intent == "allow" else f"Отклонено ({btn_name})"
    except Exception as e:
        return False, f"Ошибка UIA: {str(e)[:35]}"

    return False, "Запрос разрешения не найден на экране"


def poll_app_state(target: str) -> tuple[str, str]:
    """Background passive check (no focus change) for permission prompts or thinking state."""
    if target == "antigravity":
        hwnd = _find_window(lambda t: "Antigravity" in t or t.endswith("Antigravity"))
    else:
        hwnd = _find_window(lambda t: t == "Claude" or t.endswith("— Claude") or t.endswith("- Claude"))

    if hwnd:
        allow_pat = r"(?i)^(allow(\s+once|\s+always|\s+for\s+this\s+chat)?|approve|accept(\s+all)?|confirm|proceed|run(\s+command)?|разрешить(\s+всегда|\s+один\s+раз)?|одобрить|принять(\s+все)?|подтвердить|выполнить)$"
        stop_pat = r"(?i)^(stop(\s+generating|\s+response)?|cancel\s+generation|остановить(\s+генерацию)?)$"
        ps_script = f"""
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
$root = [System.Windows.Automation.AutomationElement]::FromHandle([IntPtr]{int(hwnd)})
if (-not $root) {{ exit 0 }}
$cond = New-Object System.Windows.Automation.PropertyCondition(
  [System.Windows.Automation.AutomationElement]::ControlTypeProperty,
  [System.Windows.Automation.ControlType]::Button
)
$btns = $root.FindAll([System.Windows.Automation.TreeScope]::Descendants, $cond)
$allowPat = '{allow_pat}'
$stopPat = '{stop_pat}'
$thinking = $false
for ($i = $btns.Count - 1; $i -ge 0; $i--) {{
  $b = $btns[$i]
  $name = ($b.Current.Name -as [string])
  if (-not $name) {{ continue }}
  $name = $name.Trim()
  if ($b.Current.IsOffscreen -or -not $b.Current.IsEnabled) {{ continue }}
  if ($name -match $allowPat) {{
    Write-Output "PERM:$name"
    exit 0
  }}
  if ($name -match $stopPat) {{
    $thinking = $true
  }}
}}
if ($thinking) {{ Write-Output "THINKING" }}
"""
        try:
            res = subprocess.run(
                ["powershell", "-NoProfile", "-Command", ps_script],
                capture_output=True,
                text=True,
                timeout=3,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            out = (res.stdout or "").strip().splitlines()
            line = out[-1].strip() if out else ""
            if line.startswith("PERM:"):
                return "permission", line.split(":", 1)[1]
            if line == "THINKING":
                return "thinking", ""
        except Exception:
            pass

    if target == "antigravity":
        addr, csrf = _load_antigravity_env()
        if addr and csrf:
            try:
                url = f"http://{addr}/product.v1.ConversationService/ListConversations"
                req = urllib.request.Request(
                    url,
                    data=b'{"pageSize": 5, "includeArchived": false}',
                    method="POST",
                    headers={
                        "Content-Type": "application/json",
                        "Connect-Protocol-Version": "1",
                        "x-antigravity-csrf-token": csrf,
                    },
                )
                with urllib.request.urlopen(req, timeout=2) as resp:
                    if 200 <= resp.status < 300:
                        data = json.loads(resp.read().decode("utf-8"))
                        for conv in data.get("conversations", []):
                            if conv.get("state", {}).get("runState") == "RUN_STATE_RUNNING":
                                return "thinking", ""
            except Exception:
                pass

    return "idle", ""


def _click_point_preserve_cursor(x: int, y: int):
    old = wintypes.POINT()
    u32.GetCursorPos(ctypes.byref(old))
    u32.SetCursorPos(int(x), int(y))
    u32.mouse_event(2, 0, 0, 0, 0)
    u32.mouse_event(4, 0, 0, 0, 0)
    time.sleep(0.05)
    u32.SetCursorPos(old.x, old.y)


def _locate_template_bottom(tpl_path: pathlib.Path, threshold: float = 0.86) -> tuple[int, int] | None:
    """Fast normalized cross-correlation search in the bottom third of the screen."""
    if not tpl_path.exists():
        return None
    try:
        tpl = np.asarray(Image.open(tpl_path).convert("L"), np.float32)
        if tpl.std() < 8:
            return None
        shot = ImageGrab.grab().convert("L")
        top = shot.height * 2 // 3
        img = np.asarray(shot, np.float32)[top:]
        h, w = tpl.shape
        if img.shape[0] < h or img.shape[1] < w:
            return None
        view = np.lib.stride_tricks.sliding_window_view(img, (h, w))
        order = np.argsort(tpl, axis=None)
        mask = np.ones(view.shape[:2], bool)
        step = max(1, len(order) // 6)
        for idx in list(order[-6:]) + list(order[::step]):
            dy, dx = divmod(int(idx), w)
            mask &= np.abs(img[dy:dy + mask.shape[0], dx:dx + mask.shape[1]] - tpl[dy, dx]) < 34
        ys, xs = np.nonzero(mask)
        if not len(ys):
            return None
        found = view[ys, xs]
        a = found - found.mean(axis=(1, 2), keepdims=True)
        b = tpl - tpl.mean()
        score = (a * b).sum(axis=(1, 2)) / np.sqrt((a * a).sum(axis=(1, 2)) * (b * b).sum() + 1e-9)
        best = int(score.argmax())
        if float(score[best]) >= threshold:
            return (int(xs[best]) + w // 2, top + int(ys[best]) + h // 2)
    except Exception:
        pass
    return None


def _click_call_uia(hwnd: int, stop: bool = False) -> bool:
    pat = (
        r"(?i)(end\s*call|hang\s*up|stop\s*voice|stop\s*live|leave\s*voice|завершить|остановить\s*голос)"
        if stop
        else r"(?i)(voice|live\s*voice|start\s*voice|talk|call|голосовой|звонок|начать\s*разговор)"
    )
    ps_script = f"""
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
$root = [System.Windows.Automation.AutomationElement]::FromHandle([IntPtr]{int(hwnd)})
if (-not $root) {{ exit 0 }}
$cond = New-Object System.Windows.Automation.PropertyCondition(
  [System.Windows.Automation.AutomationElement]::ControlTypeProperty,
  [System.Windows.Automation.ControlType]::Button
)
$btns = $root.FindAll([System.Windows.Automation.TreeScope]::Descendants, $cond)
for ($i = $btns.Count - 1; $i -ge 0; $i--) {{
  $b = $btns[$i]
  $name = ($b.Current.Name -as [string])
  if (-not $name) {{ continue }}
  if ($name -match '{pat}' -and -not $b.Current.IsOffscreen -and $b.Current.IsEnabled) {{
    $inv = $null
    if ($b.TryGetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern, [ref]$inv)) {{
      $inv.Invoke()
      Write-Output "OK"
      exit 0
    }}
  }}
}}
"""
    try:
        res = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_script],
            capture_output=True,
            text=True,
            timeout=4,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        return "OK" in (res.stdout or "")
    except Exception:
        return False


def _locate_antigravity_stop_red() -> tuple[int, int] | None:
    """Locate the red circular hang-up/stop button next to Live Voice in Antigravity."""
    try:
        shot = ImageGrab.grab().convert("RGB")
        top = shot.height * 3 // 4
        arr = np.asarray(shot)[top:]
        rmask = (arr[:, :, 0] > 185) & (arr[:, :, 1] < 75) & (arr[:, :, 2] < 75)
        ys, xs = np.nonzero(rmask)
        if len(xs) >= 30:
            # Take rightmost cluster in input bar area
            x_med = int(np.median(xs[xs > shot.width // 2])) if np.any(xs > shot.width // 2) else int(np.median(xs))
            sel = np.abs(xs - x_med) < 35
            if np.any(sel):
                return (int(np.mean(xs[sel])), top + int(np.mean(ys[sel])))
    except Exception:
        pass
    return None


def start_voice_call(target: str) -> tuple[bool, str]:
    """Start native Voice Call in Antigravity or Claude WITHOUT leaving the user's current screen.
    1) First tries completely silent background UIA Invoke (zero window flash).
    2) Falls back to brief template click and immediately restores the user's previous foreground window.
    """
    prev_hwnd = u32.GetForegroundWindow()

    def _restore_prev():
        if prev_hwnd and prev_hwnd != hwnd:
            time.sleep(0.08)
            _bring_to_front(prev_hwnd)

    if target == "antigravity":
        hwnd = _find_window(lambda t: "Antigravity" in t or t.endswith("Antigravity"))
        if not hwnd:
            return False, "Окно Antigravity не открыто"
        # 1) Pure background UIA invoke — never switches screen
        if _click_call_uia(hwnd, stop=False):
            return True, "Звонок Antigravity (в фоне)"
        # 2) Quick template click + immediate return to user's window
        _bring_to_front(hwnd)
        time.sleep(0.18)
        pt = _locate_template_bottom(APP_DIR / "antigravity_call_btn.png", threshold=0.84)
        if pt:
            _click_point_preserve_cursor(*pt)
            _restore_prev()
            return True, "Звонок Antigravity начат"
        _restore_prev()
        return False, "Кнопка звонка Antigravity не найдена"

    # Claude Desktop native voice call (background-first, restores user's window immediately)
    hwnd = _find_window(lambda t: t == "Claude" or t.endswith("— Claude") or t.endswith("- Claude"))
    if not hwnd:
        try:
            subprocess.Popen(["explorer.exe", "claude://claude.ai/new"])
        except Exception:
            return False, "Не удалось открыть Claude Desktop"
        for _ in range(30):
            time.sleep(0.25)
            hwnd = _find_window(lambda t: t == "Claude" or t.endswith("— Claude") or t.endswith("- Claude"))
            if hwnd:
                break
    if not hwnd:
        return False, "Окно Claude не найдено"

    # 1) Try silent background UIA invoke first (no window switch at all)
    if _click_call_uia(hwnd, stop=False):
        return True, "Звонок Claude (в фоне)"

    # 2) Template locate + click + immediately restore previous screen
    _bring_to_front(hwnd)
    time.sleep(0.22)
    tpl = APP_DIR / "claude_call_btn.png"
    for _ in range(10):
        pt = _locate_template_bottom(tpl, threshold=0.86)
        if pt:
            _click_point_preserve_cursor(*pt)
            _restore_prev()
            return True, "Звонок Claude начат"
        time.sleep(0.12)
    _restore_prev()
    return False, "Кнопка звонка Claude не найдена"


def stop_voice_call(target: str) -> tuple[bool, str]:
    """End an active native voice call in Antigravity or Claude without stealing the user's screen."""
    prev_hwnd = u32.GetForegroundWindow()

    def _restore_prev(hwnd):
        if prev_hwnd and prev_hwnd != hwnd:
            time.sleep(0.08)
            _bring_to_front(prev_hwnd)

    if target == "antigravity":
        hwnd = _find_window(lambda t: "Antigravity" in t or t.endswith("Antigravity"))
        if not hwnd:
            return False, "Окно Antigravity не найдено"
        if _click_call_uia(hwnd, stop=True):
            return True, "Звонок Antigravity завершён"
        _bring_to_front(hwnd)
        time.sleep(0.15)
        pt = _locate_antigravity_stop_red() or _locate_template_bottom(APP_DIR / "antigravity_call_btn.png", threshold=0.84)
        if pt:
            _click_point_preserve_cursor(*pt)
            _restore_prev(hwnd)
            return True, "Звонок Antigravity завершён"
        _restore_prev(hwnd)
        return False, "Не найдена кнопка завершения звонка"

    hwnd = _find_window(lambda t: t == "Claude" or t.endswith("— Claude") or t.endswith("- Claude"))
    if not hwnd:
        return False, "Окно Claude не найдено"
    if _click_call_uia(hwnd, stop=True):
        return True, "Звонок Claude завершён"
    _bring_to_front(hwnd)
    time.sleep(0.15)
    pt = _locate_template_bottom(APP_DIR / "claude_call_btn.png", threshold=0.84)
    if pt:
        _click_point_preserve_cursor(*pt)
        _restore_prev(hwnd)
        return True, "Звонок Claude завершён"
    _restore_prev(hwnd)
    return False, "Не найдена кнопка завершения звонка"
