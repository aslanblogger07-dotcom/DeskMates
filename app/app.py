"""DeskMates — AI Taskbar Mascots (Antigravity & Claude + extensible via MCP).
Features:
  - Pixel-art mascots (~1x1 cm / 48x48 px) walking along the Windows taskbar
  - Normal & New Year themes (Santa hats, scarf, snowflakes)
  - Random parabolic snowball fights between mascots (+ manual throw & double-click joy hop)
  - Local high-accuracy Whisper (large-v3-turbo on CUDA / CPU) with auto-stop on silence
  - Global hotkeys (any layout RU/EN/KZ): Right Ctrl + Ю (.) -> Antigravity, Right Ctrl + ? (/) -> Claude
  - Automatic comic thought/permission bubbles + hands-free 'Разрешаю' / 'Запрещаю' voice approval
  - Dynamic hot-reload of custom mascots from mascots_registry.json & MCP commands.jsonl
"""
import ctypes
import json
import math
import pathlib
import random
import sys
import threading
import time
import tkinter as tk
from ctypes import wintypes
from PIL import Image, ImageTk

from sprites import SIZE, render_mascot, render_snowball
from voice import VoiceEngine
from tts import MascotSpeaker
import speaker_id
import team
from router import (
    save_antigravity_env_if_present,
    send_to_antigravity,
    send_to_claude,
    parse_permission_intent,
    parse_mascot_action,
    click_permission_button,
    poll_app_state,
    start_voice_call,
    stop_voice_call,
)
from hotkeys import GlobalHotkeyListener

APP_DIR = pathlib.Path(__file__).resolve().parent
MASCOT_ROOT = APP_DIR.parent
CONFIG_PATH = APP_DIR / "config.json"
REGISTRY_PATH = MASCOT_ROOT / "mascots_registry.json"
COMMANDS_PATH = APP_DIR / "commands.jsonl"

TRANSPARENT_HEX = "#010203"
TRANSPARENT_RGB = (1, 2, 3)

user32 = ctypes.windll.user32
user32.SetProcessDPIAware()

GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000
WS_EX_TOPMOST = 0x00000008


def load_config() -> dict:
    defaults = {
        "theme": "newyear",       # 'normal' or 'newyear'
        "walking": True,
        "snowballs": True,
        "wake_word": True,        # Hands-free wake: 'Гравити' / 'Клод' / 'Маскоты'
        "voice_alerts": True,     # Speak alerts out loud instead of popping noisy text
        "voice_mode": "call",     # 'call' (background live voice call) or 'dictate' (Whisper)
        "claude_mode": "cli",     # 'cli' (dedicated folder session) or 'desktop'
        "claude_new_chat": False,
        "language": "ru",         # 'ru' or 'auto'
    }
    if CONFIG_PATH.exists():
        try:
            defaults.update(json.loads(CONFIG_PATH.read_text(encoding="utf-8")))
        except Exception:
            pass
    return defaults


def save_config(cfg: dict):
    try:
        CONFIG_PATH.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


def load_registry() -> list[dict]:
    if REGISTRY_PATH.exists():
        try:
            data = json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))
            if isinstance(data.get("mascots"), list):
                return data["mascots"]
        except Exception:
            pass
    return [
        {"id": "antigravity", "name": "Antigravity", "renderer": "antigravity", "zone": "left", "color": "#3b82f6", "builtin": True},
        {"id": "claude", "name": "Claude", "renderer": "claude", "zone": "right", "color": "#f97316", "builtin": True},
    ]


def get_taskbar_y(screen_h: int) -> int:
    hwnd = user32.FindWindowW("Shell_TrayWnd", None)
    if hwnd:
        rect = wintypes.RECT()
        if user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            if rect.top < screen_h - 6 and rect.bottom <= screen_h + 4:
                return max(0, rect.top - SIZE + 4)
    return screen_h - SIZE


def pil_to_tk_transparent(img: Image.Image) -> ImageTk.PhotoImage:
    rgba = img.convert("RGBA")
    out = Image.new("RGB", rgba.size, TRANSPARENT_RGB)
    px_in = rgba.load()
    px_out = out.load()
    w, h = rgba.size
    for y in range(h):
        for x in range(w):
            r, g, b, a = px_in[x, y]
            if a >= 128:
                if (r, g, b) == TRANSPARENT_RGB:
                    r = 2
                px_out[x, y] = (r, g, b)
    return ImageTk.PhotoImage(out)


def apply_overlay_flags(win: tk.Toplevel | tk.Tk):
    win.update_idletasks()
    hwnd = user32.GetParent(win.winfo_id()) or win.winfo_id()
    style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
    style |= WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE | WS_EX_TOPMOST
    user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style)


class ThoughtBubble:
    """Comic-style floating thought/message bubble attached above a mascot."""

    def __init__(self, root: tk.Tk, on_click=None):
        self.win = tk.Toplevel(root)
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        self.win.attributes("-transparentcolor", TRANSPARENT_HEX)
        self.win.configure(bg=TRANSPARENT_HEX)

        self.frame = tk.Frame(
            self.win,
            bg="#181b26",
            highlightthickness=1,
            highlightbackground="#3b82f6",
        )
        self.frame.pack(padx=2, pady=(0, 2))

        self.label = tk.Label(
            self.frame,
            text="",
            bg="#181b26",
            fg="#f1f5f9",
            font=("Segoe UI", 8, "bold"),
            padx=8,
            pady=4,
            justify="left",
            cursor="hand2" if on_click else "",
        )
        self.label.pack()

        self.tail = tk.Canvas(
            self.win,
            width=26,
            height=10,
            bg=TRANSPARENT_HEX,
            highlightthickness=0,
            bd=0,
        )
        self.tail.pack()
        self.dot1 = self.tail.create_oval(9, 0, 16, 7, fill="#181b26", outline="#3b82f6", width=1)
        self.dot2 = self.tail.create_oval(12, 6, 16, 10, fill="#181b26", outline="#3b82f6", width=1)

        if on_click:
            self.label.bind("<Button-1>", lambda _e: on_click())
            self.frame.bind("<Button-1>", lambda _e: on_click())

        self.win.withdraw()
        self.visible = False
        self._text = ""
        self._border = "#3b82f6"
        self._hide_after = None

    def show(self, text: str, x: int, y: int, border_color: str = "#3b82f6", bg: str = "#181b26", auto_hide_ms: int = 0):
        if self._hide_after:
            self.win.after_cancel(self._hide_after)
            self._hide_after = None

        changed = (text != self._text) or (border_color != self._border) or (not self.visible)
        if changed:
            self._text = text
            self._border = border_color
            self.frame.configure(bg=bg, highlightbackground=border_color)
            self.label.configure(text=text, bg=bg)
            self.tail.itemconfigure(self.dot1, fill=bg, outline=border_color)
            self.tail.itemconfigure(self.dot2, fill=bg, outline=border_color)
            self.win.update_idletasks()

        self.reposition(x, y)
        if not self.visible:
            self.visible = True
            self.win.deiconify()
            apply_overlay_flags(self.win)

        if auto_hide_ms > 0:
            self._hide_after = self.win.after(auto_hide_ms, self.hide)

    def reposition(self, x: int, y: int):
        bw = self.win.winfo_reqwidth()
        bh = self.win.winfo_reqheight()
        sw = self.win.winfo_screenwidth()
        bx = max(8, min(sw - bw - 8, int(x) + SIZE // 2 - bw // 2))
        by = max(8, int(y) - bh - 2)
        self.win.geometry(f"+{bx}+{by}")
        self.win.attributes("-topmost", True)

    def hide(self):
        if self._hide_after:
            self.win.after_cancel(self._hide_after)
            self._hide_after = None
        if self.visible:
            self.visible = False
            self.win.withdraw()

    def destroy(self):
        self.hide()
        try:
            self.win.destroy()
        except Exception:
            pass


class ResultPopup:
    """Compact sleek result card styled like the native Antigravity or Claude Desktop app.
    Dismissible by saying 'Всё' / 'Стоп' or clicking the × button.
    """

    THEMES = {
        "claude": {
            "bg": "#1e1b18",
            "card_bg": "#26221e",
            "accent": "#d97757",
            "fg": "#f3ece4",
            "muted": "#a89f94",
            "badge": "✳ Claude",
            "font_title": ("Georgia", 11, "bold"),
            "font_body": ("Segoe UI", 9),
        },
        "antigravity": {
            "bg": "#0e121b",
            "card_bg": "#151b29",
            "accent": "#4285f4",
            "fg": "#eef2ff",
            "muted": "#94a3b8",
            "badge": "✦ Antigravity",
            "font_title": ("Segoe UI", 11, "bold"),
            "font_body": ("Segoe UI", 9),
        },
    }

    def __init__(self, root: tk.Tk, kind: str, title: str, body: str, on_close):
        self.root = root
        self.on_close = on_close
        st = self.THEMES.get(kind, self.THEMES["antigravity"])

        self.win = tk.Toplevel(root)
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        self.win.configure(bg=st["accent"])

        sw = root.winfo_screenwidth()
        sh = root.winfo_screenheight()
        pw, ph = 370, 235
        px = 20 if kind == "antigravity" else max(20, sw - pw - 20)
        py = max(20, get_taskbar_y(sh) - ph - 14)
        self.win.geometry(f"{pw}x{ph}+{px}+{py}")

        inner = tk.Frame(self.win, bg=st["bg"])
        inner.pack(fill="both", expand=True, padx=1, pady=1)

        # Top colored signature bar
        tk.Frame(inner, bg=st["accent"], height=3).pack(fill="x")

        # Header
        hdr = tk.Frame(inner, bg=st["bg"])
        hdr.pack(fill="x", padx=12, pady=(8, 4))
        tk.Label(hdr, text=st["badge"], bg=st["bg"], fg=st["accent"], font=st["font_title"]).pack(side="left")
        tk.Label(hdr, text=f"  {title.replace(kind.title(), '').strip(' —-')}", bg=st["bg"], fg=st["muted"], font=("Segoe UI", 9)).pack(side="left")
        tk.Button(
            hdr,
            text="✕",
            command=self.close,
            bg=st["bg"],
            fg=st["muted"],
            activebackground=st["card_bg"],
            activeforeground=st["fg"],
            bd=0,
            font=("Segoe UI", 10, "bold"),
            cursor="hand2",
        ).pack(side="right")

        # Scrollable response body
        body_wrap = tk.Frame(inner, bg=st["card_bg"])
        body_wrap.pack(fill="both", expand=True, padx=10, pady=(2, 6))
        txt = tk.Text(
            body_wrap,
            wrap="word",
            bg=st["card_bg"],
            fg=st["fg"],
            font=st["font_body"],
            bd=0,
            padx=8,
            pady=6,
            highlightthickness=0,
            insertbackground=st["fg"],
        )
        txt.insert("1.0", body.strip()[:3000])
        txt.configure(state="disabled")
        txt.pack(fill="both", expand=True)

        # Footer hint
        tk.Label(
            inner,
            text="Скажи «Всё» или «Стоп», чтобы закрыть",
            bg=st["bg"],
            fg=st["muted"],
            font=("Segoe UI", 8),
        ).pack(anchor="w", padx=12, pady=(0, 7))

        apply_overlay_flags(self.win)

    def close(self):
        try:
            self.win.destroy()
        except Exception:
            pass
        if self.on_close:
            self.on_close(self)


class SnowballProjectile:
    """Parabolic pixel snowball thrown from one mascot to another."""

    def __init__(self, root: tk.Tk, x0: float, y0: float, x1: float, y1: float, on_hit):
        self.root = root
        self.x0, self.y0 = x0, y0
        self.x1, self.y1 = x1, y1
        self.on_hit = on_hit
        self.step = 0
        self.total_steps = 28
        self.arc_height = min(220, max(90, abs(x1 - x0) * 0.16))

        self.win = tk.Toplevel(root)
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        self.win.attributes("-transparentcolor", TRANSPARENT_HEX)
        self.win.configure(bg=TRANSPARENT_HEX)
        self.win.geometry(f"14x14+{int(x0)}+{int(y0)}")

        self.photo = pil_to_tk_transparent(render_snowball())
        lbl = tk.Label(self.win, image=self.photo, bg=TRANSPARENT_HEX, bd=0)
        lbl.pack()
        apply_overlay_flags(self.win)
        self._animate()

    def _animate(self):
        if self.step >= self.total_steps:
            try:
                self.win.destroy()
            except Exception:
                pass
            if self.on_hit:
                self.on_hit()
            return

        t = self.step / self.total_steps
        x = self.x0 + (self.x1 - self.x0) * t
        y = self.y0 + (self.y1 - self.y0) * t - 4 * self.arc_height * t * (1 - t)
        try:
            self.win.geometry(f"14x14+{int(x)}+{int(y)}")
            self.win.attributes("-topmost", True)
        except Exception:
            return
        self.step += 1
        self.root.after(22, self._animate)


class MascotWindow:
    def __init__(self, root: tk.Tk, spec: dict, min_x: int, max_x: int, start_x: int, app):
        self.spec = spec
        self.kind = spec["id"]
        self.name = spec.get("name", self.kind)
        self.color = spec.get("color", "#8b5cf6")
        self.app = app
        self.min_x = min_x
        self.max_x = max_x
        self.x = float(start_x)
        self.y = get_taskbar_y(root.winfo_screenheight())
        self.hop_y = 0
        self.vx = 1.6 if spec.get("zone") == "left" else -1.6
        self.facing_right = self.vx > 0
        self.state = "walk"
        self.passive_state = ("idle", "")
        self.voice_busy = False
        self.frame = 0
        self._photo = None
        self._pause_until = 0.0
        self._click_timer = None

        self.win = tk.Toplevel(root)
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        self.win.attributes("-transparentcolor", TRANSPARENT_HEX)
        self.win.configure(bg=TRANSPARENT_HEX)
        self.win.geometry(f"{SIZE}x{SIZE}+{int(self.x)}+{self.y}")

        self.canvas = tk.Canvas(
            self.win,
            width=SIZE,
            height=SIZE,
            bg=TRANSPARENT_HEX,
            highlightthickness=0,
            bd=0,
            cursor="hand2",
        )
        self.canvas.pack()
        self.img_item = self.canvas.create_image(0, 0, anchor="nw")

        self.canvas.bind("<Button-1>", self._on_left_click)
        self.canvas.bind("<Double-Button-1>", self._on_double_click)
        self.canvas.bind("<Button-3>", self._on_right_click)
        apply_overlay_flags(self.win)

        self.bubble = ThoughtBubble(root, on_click=lambda: self.app.trigger_voice(self.kind))
        self.redraw()

    def _on_left_click(self, _event):
        # Short delay so double-click triggers joy hop instead of starting voice
        if self._click_timer:
            self.win.after_cancel(self._click_timer)
            self._click_timer = None
            return
        self._click_timer = self.win.after(220, self._fire_single_click)

    def _fire_single_click(self):
        self._click_timer = None
        self.app.trigger_voice(self.kind)

    def _on_double_click(self, _event):
        if self._click_timer:
            self.win.after_cancel(self._click_timer)
            self._click_timer = None
        self.joy_hop(random.choice(["✨ Привет!", "♥ На связи!", "⚡ Готов!"]))

    def _on_right_click(self, event):
        self.app.show_context_menu(event.x_root, event.y_root)

    def joy_hop(self, text: str = "✨", color: str | None = None):
        offsets = [-10, -14, -8, -2, 0]

        def step(i=0):
            if i >= len(offsets):
                self.hop_y = 0
                return
            self.hop_y = offsets[i]
            self.win.geometry(f"{SIZE}x{SIZE}+{int(self.x)}+{self.y + self.hop_y}")
            self.win.after(55, lambda: step(i + 1))

        step(0)
        if not self.voice_busy and self.passive_state[0] != "permission":
            self.bubble.show(text, int(self.x), self.y - 10, border_color=color or self.color, auto_hide_ms=1700)

    def redraw(self):
        theme = self.app.cfg.get("theme", "newyear")
        visual_state = self.state
        if not self.voice_busy and self.passive_state[0] == "permission":
            visual_state = "listen"
        elif not self.voice_busy and self.passive_state[0] == "thinking":
            visual_state = "send"
        pil_img = render_mascot(self.spec, theme=theme, state=visual_state, frame=self.frame, facing_right=self.facing_right)
        self._photo = pil_to_tk_transparent(pil_img)
        self.canvas.itemconfigure(self.img_item, image=self._photo)

    def update_passive_bubble(self):
        if self.voice_busy:
            return
        p_kind, p_detail = self.passive_state
        # When voice alerts are enabled, call the user by voice instead of popping noisy text!
        if self.app.cfg.get("voice_alerts", True):
            if not self.bubble._hide_after:
                self.bubble.hide()
            return
        hotkey = self.spec.get("hotkey_label", "Клик")
        if p_kind == "permission":
            msg = f"🔐 Прошу разрешение ({p_detail})\n{hotkey} → скажи «Разрешаю»"
            self.bubble.show(msg, int(self.x), self.y, border_color="#f59e0b", bg="#241c12")
        elif p_kind == "thinking":
            dots = "." * ((self.frame % 3) + 1)
            self.bubble.show(f"💭 Думаю{dots}", int(self.x), self.y, border_color=self.color, bg="#181b26")
        else:
            if not self.bubble._hide_after:
                self.bubble.hide()

    def tick(self, screen_h: int, now: float):
        self.frame = (self.frame + 1) % 12
        target_y = get_taskbar_y(screen_h)
        if target_y != self.y:
            self.y = target_y

        should_walk = (
            self.state == "walk"
            and not self.voice_busy
            and self.passive_state[0] != "permission"
            and self.app.cfg.get("walking", True)
        )
        if should_walk and now >= self._pause_until:
            self.x += self.vx * 3.0
            if self.x <= self.min_x:
                self.x = float(self.min_x)
                self.vx = abs(self.vx)
                self.facing_right = True
                self._pause_until = now + random.uniform(0.7, 2.0)
            elif self.x >= self.max_x:
                self.x = float(self.max_x)
                self.vx = -abs(self.vx)
                self.facing_right = False
                self._pause_until = now + random.uniform(0.7, 2.0)
            elif random.random() < 0.004 and not self.bubble.visible:
                # Occasional cute idle moment (yawn or wave)
                self._pause_until = now + 2.2
                emote = random.choice(["💤 zZz...", "👋", "☕"])
                self.bubble.show(emote, int(self.x), self.y, border_color=self.color, auto_hide_ms=1600)

        self.win.geometry(f"{SIZE}x{SIZE}+{int(self.x)}+{self.y + self.hop_y}")
        self.win.attributes("-topmost", True)
        self.redraw()

        self.update_passive_bubble()
        if self.bubble.visible:
            self.bubble.reposition(int(self.x), self.y + self.hop_y)

    def destroy(self):
        self.bubble.destroy()
        try:
            self.win.destroy()
        except Exception:
            pass


class DeskMatesApp:
    def __init__(self):
        save_antigravity_env_if_present()
        self.cfg = load_config()
        self.active_target = None
        self._stop_poller = threading.Event()
        self._last_reg_mtime = 0.0
        self._next_snowball_at = time.monotonic() + random.uniform(22, 50)

        self.root = tk.Tk()
        self.root.withdraw()

        self.voice = VoiceEngine(language=self.cfg.get("language", "ru"))
        self.speaker = MascotSpeaker()
        self._last_announced_perm: dict[str, str] = {}
        self.mascots: dict[str, MascotWindow] = {}
        self.result_popups: list[ResultPopup] = []
        self._sync_registry(force=True)

        self.menu = tk.Menu(self.root, tearoff=0)
        self._build_menu()

        self.hotkeys = GlobalHotkeyListener(
            on_trigger=lambda tgt, md: self.root.after(0, lambda: self.trigger_voice(tgt, mode_override=md)),
        )
        self.hotkeys.start()

        threading.Thread(target=self._poll_states_loop, daemon=True).start()
        threading.Thread(
            target=self.voice.run_wake_word_loop,
            args=(
                self._stop_poller,
                lambda: bool(self.cfg.get("wake_word", True)),
                lambda: self.active_target is not None or self.voice.is_recording or self.speaker.is_speaking,
                lambda tgt, rem: self.root.after(0, lambda: self._on_wake_word(tgt, rem)),
                lambda: len(self.result_popups) > 0,
                lambda: self.root.after(0, self.dismiss_all_popups),
            ),
            daemon=True,
        ).start()
        self._loop()

    def show_result_popup(self, kind: str, title: str, body: str):
        if self.cfg.get("voice_alerts", True):
            who = "Гравити" if kind == "antigravity" else "Клод"
            first_line = (body or "").strip().splitlines()[0] if body else "Готово."
            self.speaker.speak(kind, f"{who} завершил задачу. {first_line[:160]}")

        def _open():
            for p in list(self.result_popups):
                if getattr(p, "_kind", None) == kind:
                    p.close()

            def _on_closed(popup):
                if popup in self.result_popups:
                    self.result_popups.remove(popup)

            card = ResultPopup(self.root, kind, title, body, on_close=_on_closed)
            card._kind = kind
            self.result_popups.append(card)

        self.root.after(0, _open)

    def dismiss_all_popups(self):
        for p in list(self.result_popups):
            p.close()
        self.result_popups.clear()

    def _on_wake_word(self, target: str, remainder: str):
        if self.active_target is not None:
            return

        # Unified wake word: "Маскоты" -> assign task to BOTH Antigravity & Claude!
        if target == "both":
            rem_clean = (remainder or "").strip()
            if rem_clean:
                act = parse_mascot_action(rem_clean)
                if act is not None:
                    for mid in ("antigravity", "claude"):
                        if mid in self.mascots:
                            reply = self._perform_mascot_action(mid, act)
                            m = self.mascots[mid]
                            m.bubble.show(f"✓ {reply}", int(m.x), m.y, border_color=m.color, auto_hide_ms=2200)
                    return
                self._dispatch_to_both(rem_clean)
                return
            self.trigger_both_voice()
            return

        if target not in self.mascots:
            return
        m = self.mascots[target]
        rem_low = (remainder or "").strip().lower()
        if rem_low:
            act = parse_mascot_action(remainder)
            if act is not None:
                reply = self._perform_mascot_action(target, act)
                m.bubble.show(f"✓ {reply}", int(m.x), m.y, border_color=m.color, auto_hide_ms=2200)
                return
            perm = parse_permission_intent(remainder)
            if perm is not None:
                ok, msg = click_permission_button(target, perm)
                m.bubble.show(f"🔐 {msg}", int(m.x), m.y, border_color="#22c55e" if ok else "#f59e0b", auto_hide_ms=2400)
                return
            if any(w in rem_low for w in ("звонок", "позвони", "созвон", "call")):
                self.trigger_voice(target, mode_override="call")
                return
            # Direct spoken task right after name (e.g. "Клод, напиши функцию...") -> background run + styled popup!
            if len(rem_low.split()) >= 2:
                self._dispatch_single_bg(target, remainder)
                return
        self.trigger_voice(target)

    def _dispatch_single_bg(self, target: str, text: str):
        m = self.mascots.get(target)
        if m:
            m.bubble.show(f"💭 {m.name}: выполняю...", int(m.x), m.y, border_color=m.color, auto_hide_ms=3000)
        if target == "antigravity":
            threading.Thread(
                target=lambda: send_to_antigravity(text, on_result=lambda t, b: self.show_result_popup("antigravity", t, b)),
                daemon=True,
            ).start()
        elif target == "claude":
            threading.Thread(
                target=lambda: send_to_claude(
                    text,
                    mode=self.cfg.get("claude_mode", "cli"),
                    on_result=lambda t, b: self.show_result_popup("claude", t, b),
                ),
                daemon=True,
            ).start()

    def _dispatch_to_both(self, text: str):
        """Autonomous team mode ('Маскоты'): connect Antigravity & Claude via team_board.json,
        auto-select models, split roles, execute in parallel, and report by voice + cards.
        """
        models = team.select_models_for_task(text)
        team.init_team_board(text, models)
        ag_brief, cl_brief = team.split_task_roles(text)

        if self.cfg.get("voice_alerts", True):
            self.speaker.speak(
                "antigravity",
                "Принято! Мы с Клодом разделили задачу, выбрали модели и начинаем автономную работу.",
            )

        def on_ag_done(title, body):
            team.update_team_member("antigravity", "done", body)
            self.show_result_popup("antigravity", title, body)

        def on_cl_done(title, body):
            team.update_team_member("claude", "done", body)
            self.show_result_popup("claude", title, body)

        threading.Thread(
            target=lambda: send_to_antigravity(ag_brief, on_result=on_ag_done, model=models["antigravity_model"]),
            daemon=True,
        ).start()
        threading.Thread(
            target=lambda: send_to_claude(
                cl_brief,
                mode=self.cfg.get("claude_mode", "cli"),
                on_result=on_cl_done,
                model=models["claude_model"],
            ),
            daemon=True,
        ).start()

    def trigger_both_voice(self):
        """Listen once and send the spoken task in parallel to BOTH Antigravity & Claude."""
        if self.active_target is not None:
            if self.voice.is_recording:
                self.voice.stop()
            return
        self.active_target = "both"
        for mid in ("antigravity", "claude"):
            if mid in self.mascots:
                m = self.mascots[mid]
                m.voice_busy = True
                m.state = "listen"
                m.redraw()
                m.bubble.show("🎙 Маскоты: слушаем обоих...", int(m.x), m.y, border_color="#a855f7")

        def worker():
            try:
                audio = self.voice.record_until_silence()
                if audio is None:
                    self._finish_both("Тишина — отменено", "#64748b")
                    return
                text = self.voice.transcribe(audio)
                from voice import is_stop_command
                if not text or is_stop_command(text):
                    self._finish_both("⏹ Отменено", "#64748b")
                    return
                self._finish_both(f"✓ Задача обоим: {text[:28]}...", "#22c55e")
                self._dispatch_to_both(text)
            except Exception as exc:
                self._finish_both(f"Ошибка: {str(exc)[:30]}", "#ef4444")

        threading.Thread(target=worker, daemon=True).start()

    def _finish_both(self, msg: str, color: str):
        def done():
            for mid in ("antigravity", "claude"):
                if mid in self.mascots:
                    m = self.mascots[mid]
                    m.state = "walk"
                    m.voice_busy = False
                    m.redraw()
                    m.bubble.show(msg, int(m.x), m.y, border_color=color, auto_hide_ms=2500)
            self.active_target = None

        self.root.after(0, done)

    def _zone_bounds(self, zone: str) -> tuple[int, int, int]:
        sw = self.root.winfo_screenwidth()
        if zone == "left":
            return 14, min(380, sw // 3), 64
        if zone == "right":
            return max(sw - 380, sw * 2 // 3), sw - SIZE - 14, sw - SIZE - 64
        # center zone for dynamically added mascots
        c0 = sw // 3 + 30
        c1 = sw * 2 // 3 - SIZE - 30
        return c0, max(c0 + 80, c1), (c0 + c1) // 2

    def _sync_registry(self, force: bool = False):
        mtime = REGISTRY_PATH.stat().st_mtime if REGISTRY_PATH.exists() else 0.0
        if not force and mtime == self._last_reg_mtime:
            return
        self._last_reg_mtime = mtime
        specs = load_registry()
        wanted_ids = {s["id"] for s in specs}

        # Remove deleted custom mascots
        for mid in list(self.mascots.keys()):
            if mid not in wanted_ids:
                self.mascots[mid].destroy()
                del self.mascots[mid]

        # Add new mascots
        for s in specs:
            mid = s["id"]
            if mid not in self.mascots:
                mn, mx, sx = self._zone_bounds(s.get("zone", "center"))
                self.mascots[mid] = MascotWindow(self.root, s, mn, mx, sx, self)
            else:
                self.mascots[mid].spec = s

    def _consume_mcp_commands(self):
        if not COMMANDS_PATH.exists():
            return
        try:
            lines = COMMANDS_PATH.read_text(encoding="utf-8").splitlines()
            COMMANDS_PATH.write_text("", encoding="utf-8")
        except Exception:
            return
        for raw in lines:
            raw = raw.strip()
            if not raw:
                continue
            try:
                cmd = json.loads(raw)
            except Exception:
                continue
            ctype = cmd.get("type")
            if ctype == "say":
                m = self.mascots.get(cmd.get("id"))
                if m and not m.voice_busy:
                    ms = int(float(cmd.get("seconds", 4)) * 1000)
                    m.bubble.show(cmd.get("text", ""), int(m.x), m.y, border_color=m.color, auto_hide_ms=ms)
            elif ctype == "snowball":
                self.launch_snowball(cmd.get("from_id"), cmd.get("to_id"), allow_reply=True)

    def launch_snowball(self, from_id: str | None = None, to_id: str | None = None, allow_reply: bool = True):
        ids = list(self.mascots.keys())
        if len(ids) < 2:
            return
        if from_id not in self.mascots or to_id not in self.mascots or from_id == to_id:
            from_id, to_id = random.sample(ids, 2)

        src = self.mascots[from_id]
        dst = self.mascots[to_id]
        if src.voice_busy or dst.voice_busy:
            return

        src.facing_right = dst.x >= src.x
        src._pause_until = time.monotonic() + 1.0
        src.redraw()

        def on_hit():
            if to_id not in self.mascots:
                return
            target_m = self.mascots[to_id]
            target_m.joy_hop(random.choice(["❄️ Эй!", "❄️ Ха-ха!", "❄️ Лови в ответ!"]), color="#93c5fd")
            if allow_reply and random.random() < 0.65:
                self.root.after(1400, lambda: self.launch_snowball(to_id, from_id, allow_reply=False))

        SnowballProjectile(self.root, src.x + SIZE // 2, src.y + 12, dst.x + SIZE // 2, dst.y + 16, on_hit)

    def _poll_states_loop(self):
        while not self._stop_poller.is_set():
            for kind in ("antigravity", "claude"):
                if self._stop_poller.is_set():
                    break
                if self.active_target == kind or kind not in self.mascots:
                    continue
                st = poll_app_state(kind)
                self.mascots[kind].passive_state = st
                # Speak permission request once instead of popping noisy text!
                if st[0] == "permission":
                    sig = f"{kind}:{st[1]}"
                    if self._last_announced_perm.get(kind) != sig and self.cfg.get("voice_alerts", True):
                        self._last_announced_perm[kind] = sig
                        who = "Гравити" if kind == "antigravity" else "Клод"
                        self.speaker.speak(kind, f"{who} просит разрешение. Скажи разрешаю или запрещаю.")
                else:
                    self._last_announced_perm.pop(kind, None)
            self._stop_poller.wait(2.8)

    def _build_menu(self):
        self.menu.delete(0, "end")
        is_ny = self.cfg.get("theme") == "newyear"
        is_walk = self.cfg.get("walking", True)
        is_snow = self.cfg.get("snowballs", True)
        v_mode = self.cfg.get("voice_mode", "call")
        c_mode = self.cfg.get("claude_mode", "cli")
        lang = self.cfg.get("language", "ru")

        self.menu.add_command(
            label="Стиль: Обычный" if is_ny else "Стиль: Новогодний (шапки + снег)",
            command=self._toggle_theme,
        )
        self.menu.add_command(label="❄️ Кинуть снежок сейчас!", command=lambda: self.launch_snowball())
        self.menu.add_command(
            label="Снежки: Вкл ✓" if is_snow else "Снежки: Выкл",
            command=self._toggle_snowballs,
        )
        self.menu.add_command(
            label="Остановить ходьбу" if is_walk else "Включить ходьбу",
            command=self._toggle_walking,
        )
        is_wake = self.cfg.get("wake_word", True)
        has_voiceprint = speaker_id.load_owner_profile() is not None
        is_alerts = self.cfg.get("voice_alerts", True)
        self.menu.add_command(
            label="🔊 Зовут голосом (без лишнего текста): Вкл ✓" if is_alerts else "🔊 Зовут голосом (без лишнего текста): Выкл",
            command=self._toggle_voice_alerts,
        )
        self.menu.add_command(
            label="🎤 По имени («Гравити» / «Клод» / «Маскоты»): Вкл ✓" if is_wake else "🎤 По имени («Гравити» / «Клод» / «Маскоты»): Выкл",
            command=self._toggle_wake_word,
        )
        self.menu.add_command(
            label="🛡 Калибровка моего голоса (активно ✓ — обновить)" if has_voiceprint else "🛡 Калибровка моего голоса (только я, 3 фразы)",
            command=self._open_voice_calibration,
        )
        if has_voiceprint:
            self.menu.add_command(label="🗑 Сбросить голосовой профиль", command=self._reset_voiceprint)
        self.menu.add_separator()
        self.menu.add_command(
            label=f"Режим клика: {'📞 Звонок (10с / Стоп) ✓' if v_mode == 'call' else '📞 Звонок (10с / Стоп)'}",
            command=lambda: self._set_voice_mode("call"),
        )
        self.menu.add_command(
            label=f"Режим клика: {'🎙 Диктовка Whisper ✓' if v_mode == 'dictate' else '🎙 Диктовка Whisper'}",
            command=lambda: self._set_voice_mode("dictate"),
        )
        self.menu.add_separator()
        self.menu.add_command(
            label=f"Язык речи: {'Русский ✓' if lang == 'ru' else 'Русский'}",
            command=lambda: self._set_lang("ru"),
        )
        self.menu.add_command(
            label=f"Язык речи: {'Авто (RU/KZ/EN) ✓' if lang == 'auto' else 'Авто (RU/KZ/EN)'}",
            command=lambda: self._set_lang("auto"),
        )
        self.menu.add_separator()
        self.menu.add_command(
            label=f"Claude: {'Единая сессия CLI (Mascot/Claude) ✓' if c_mode == 'cli' else 'Единая сессия CLI (Mascot/Claude)'}",
            command=lambda: self._set_claude_mode("cli"),
        )
        self.menu.add_command(
            label=f"Claude: {'Desktop (окно) ✓' if c_mode == 'desktop' else 'Desktop (окно)'}",
            command=lambda: self._set_claude_mode("desktop"),
        )
        self.menu.add_separator()
        self.menu.add_command(label=f"Whisper: {self.voice.model_info}", state="disabled")
        self.menu.add_command(label="RCtrl + Ю / ? → Whisper диктовка", state="disabled")
        self.menu.add_command(label="RCtrl + Shift + Ю / ? → 📞 Звонок", state="disabled")
        self.menu.add_separator()
        self.menu.add_command(label="Выход", command=self.quit)

    def show_context_menu(self, x: int, y: int):
        self._build_menu()
        try:
            self.menu.tk_popup(x, y)
        finally:
            self.menu.grab_release()

    def _toggle_theme(self):
        self.cfg["theme"] = "normal" if self.cfg.get("theme") == "newyear" else "newyear"
        save_config(self.cfg)
        for m in self.mascots.values():
            m.redraw()

    def _toggle_walking(self):
        self.cfg["walking"] = not self.cfg.get("walking", True)
        save_config(self.cfg)

    def _toggle_snowballs(self):
        self.cfg["snowballs"] = not self.cfg.get("snowballs", True)
        save_config(self.cfg)

    def _toggle_wake_word(self):
        self.cfg["wake_word"] = not self.cfg.get("wake_word", True)
        save_config(self.cfg)

    def _toggle_voice_alerts(self):
        self.cfg["voice_alerts"] = not self.cfg.get("voice_alerts", True)
        save_config(self.cfg)

    def _reset_voiceprint(self):
        speaker_id.clear_owner_profile()
        m = self.mascots.get("antigravity")
        if m:
            m.bubble.show("Голосовой профиль сброшен", int(m.x), m.y, border_color="#64748b", auto_hide_ms=2200)

    def _open_voice_calibration(self):
        """Interactive 3-phrase owner voiceprint calibration dialog."""
        phrases = [
            "«Гравити, привет, это мой голос»",
            "«Клод, слушай только меня»",
            "«Гравити, Клод, начинаем работу»",
        ]
        win = tk.Toplevel(self.root)
        win.title("DeskMates — Калибровка голоса владельца")
        win.attributes("-topmost", True)
        win.configure(bg="#141824")
        win.geometry("420x230+740+380")
        win.resizable(False, False)

        tk.Label(
            win,
            text="🛡 Калибровка твоего голоса",
            bg="#141824",
            fg="#f8fafc",
            font=("Segoe UI", 13, "bold"),
        ).pack(pady=(14, 4))

        step_lbl = tk.Label(
            win,
            text="Нажми «Записать» и произнеси 3 фразы —\nмаскоты будут откликаться ТОЛЬКО на твой голос.",
            bg="#141824",
            fg="#94a3b8",
            font=("Segoe UI", 9),
            justify="center",
        )
        step_lbl.pack(pady=(0, 8))

        phrase_lbl = tk.Label(
            win,
            text=f"Фраза 1/3: {phrases[0]}",
            bg="#1e2538",
            fg="#93c5fd",
            font=("Segoe UI", 11, "bold"),
            padx=12,
            pady=8,
        )
        phrase_lbl.pack(fill="x", padx=20, pady=6)

        status_lbl = tk.Label(win, text="", bg="#141824", fg="#86efac", font=("Segoe UI", 9))
        status_lbl.pack(pady=(4, 4))

        samples = []
        state = {"idx": 0, "busy": False}

        def record_step():
            if state["busy"]:
                return
            state["busy"] = True
            self.active_target = "__calibrating__"
            btn.configure(state="disabled", text="🎙 Говори (3 сек)...")
            status_lbl.configure(text="Запись...", fg="#fbbf24")

            def worker():
                try:
                    import sounddevice as sd
                    import numpy as np
                    rec = sd.rec(int(3.2 * 16000), samplerate=16000, channels=1, dtype="float32")
                    sd.wait()
                    audio = rec[:, 0].copy()
                    emb = speaker_id.extract_voice_embedding(audio)
                    if emb is None:
                        raise ValueError("Слишком тихо — попробуй сказать чуть громче")
                    samples.append(audio)
                    state["idx"] += 1

                    def on_ok():
                        state["busy"] = False
                        self.active_target = None
                        if state["idx"] < len(phrases):
                            phrase_lbl.configure(text=f"Фраза {state['idx']+1}/3: {phrases[state['idx']]}")
                            btn.configure(state="normal", text="🎙 Записать следующую фразу")
                            status_lbl.configure(text=f"✓ Фраза {state['idx']}/3 записана!", fg="#86efac")
                        else:
                            prof = speaker_id.save_owner_profile(samples)
                            status_lbl.configure(
                                text=f"✓ Готово! Профиль сохранён (порог {prof['threshold']})",
                                fg="#22c55e",
                            )
                            btn.configure(state="normal", text="Готово — закрыть", command=win.destroy)

                    win.after(0, on_ok)
                except Exception as exc:
                    def on_err():
                        state["busy"] = False
                        self.active_target = None
                        btn.configure(state="normal", text="🎙 Повторить запись")
                        status_lbl.configure(text=f"✗ {exc}", fg="#f87171")
                    win.after(0, on_err)

            threading.Thread(target=worker, daemon=True).start()

        btn = tk.Button(
            win,
            text="🎙 Записать фразу 1/3",
            command=record_step,
            bg="#3b82f6",
            fg="#ffffff",
            font=("Segoe UI", 10, "bold"),
            relief="flat",
            padx=14,
            pady=6,
            cursor="hand2",
        )
        btn.pack(pady=(6, 10))

        def on_close():
            if self.active_target == "__calibrating__":
                self.active_target = None
            win.destroy()

        win.protocol("WM_DELETE_WINDOW", on_close)

    def _set_claude_mode(self, mode: str):
        self.cfg["claude_mode"] = mode
        save_config(self.cfg)

    def _set_voice_mode(self, mode: str):
        self.cfg["voice_mode"] = mode
        save_config(self.cfg)

    def _set_lang(self, lang: str):
        self.cfg["language"] = lang
        self.voice.language = lang
        save_config(self.cfg)

    def _perform_mascot_action(self, target: str, action: str) -> str:
        m = self.mascots[target]
        sw = self.root.winfo_screenwidth()

        def glide_to(dest_x: float, pause_sec: float = 8.0):
            m.facing_right = dest_x >= m.x
            m._pause_until = time.monotonic() + pause_sec
            steps = 12
            start_x = m.x

            def step(i=1):
                t = i / steps
                m.x = start_x + (dest_x - start_x) * t
                m.win.geometry(f"{SIZE}x{SIZE}+{int(m.x)}+{m.y}")
                if i < steps:
                    self.root.after(28, lambda: step(i + 1))

            step(1)

        if action == "move_right":
            dest = min(sw - SIZE - 14, max(m.max_x, m.x + 180))
            m.max_x = max(m.max_x, int(dest))
            self.root.after(0, lambda: glide_to(dest, 10.0))
            return "Отхожу правее →"
        if action == "move_left":
            dest = max(14, min(m.min_x, m.x - 180))
            m.min_x = min(m.min_x, int(dest))
            self.root.after(0, lambda: glide_to(dest, 10.0))
            return "← Отхожу левее"
        if action == "move_away":
            # Move to far outer corner of the screen and pause there
            dest = 10 if target == "antigravity" else sw - SIZE - 10
            self.root.after(0, lambda: glide_to(dest, 15.0))
            return "Отошёл в угол, не мешаю!"
        if action == "stop_walk":
            self.cfg["walking"] = False
            save_config(self.cfg)
            return "Стою на месте"
        if action == "start_walk":
            self.cfg["walking"] = True
            save_config(self.cfg)
            m._pause_until = 0.0
            return "Снова гуляю!"
        if action == "jump":
            self.root.after(0, lambda: m.joy_hop("✨ Прыг!"))
            return "Прыг!"
        if action == "snowball":
            self.root.after(0, lambda: self.launch_snowball(from_id=target, allow_reply=True))
            return "❄️ Кидаю снежок!"
        if action == "theme_newyear":
            self.cfg["theme"] = "newyear"
            save_config(self.cfg)
            self.root.after(0, lambda: [x.redraw() for x in self.mascots.values()])
            return "🎄 Новогодний стиль!"
        if action == "theme_normal":
            self.cfg["theme"] = "normal"
            save_config(self.cfg)
            self.root.after(0, lambda: [x.redraw() for x in self.mascots.values()])
            return "Обычный стиль!"
        return "Готово"

    def trigger_voice(self, target: str, mode_override: str | None = None):
        if target not in self.mascots:
            return
        if self.active_target is not None:
            if self.voice.is_recording:
                self.voice.stop()
            return

        self.active_target = target
        mascot = self.mascots[target]
        mascot.voice_busy = True
        accent = mascot.color
        label = mascot.name
        mascot.state = "listen"
        mascot.redraw()

        effective_mode = mode_override or self.cfg.get("voice_mode", "call")
        if effective_mode == "call" and target in ("antigravity", "claude"):
            mascot.bubble.show(f"📞 {label}: звоню...", int(mascot.x), mascot.y, border_color=accent)

            def call_worker():
                try:
                    ok, msg = start_voice_call(target)
                    if not ok:
                        self._finish(target, f"✗ {msg}", "#ef4444", 2600)
                        return

                    self.root.after(
                        0,
                        lambda: mascot.bubble.show(
                            f"📞 {label}: в звонке\nСкажи «Стоп» или молчи 10с",
                            int(mascot.x),
                            mascot.y,
                            border_color="#22c55e",
                        ),
                    )

                    def handle_mid_call_cmd(txt: str):
                        act = parse_mascot_action(txt)
                        if act is not None:
                            reply = self._perform_mascot_action(target, act)
                            self.root.after(
                                0,
                                lambda: mascot.bubble.show(reply, int(mascot.x), mascot.y, border_color=accent),
                            )
                            return
                        perm = parse_permission_intent(txt)
                        if perm is not None:
                            p_ok, p_msg = click_permission_button(target, perm)
                            if p_ok:
                                self.root.after(
                                    0,
                                    lambda: mascot.bubble.show(
                                        f"🔐 {p_msg}",
                                        int(mascot.x),
                                        mascot.y,
                                        border_color="#22c55e",
                                    ),
                                )

                    reason = self.voice.monitor_call_until_stop(on_permission=handle_mid_call_cmd)
                    stop_voice_call(target)
                    end_msg = {
                        "stop_word": "📞 Стоп — звонок завершён",
                        "silence_10s": "📞 10с тишины — звонок завершён",
                    }.get(reason, "📞 Звонок завершён")
                    self._finish(target, end_msg, "#64748b", 2200)
                except Exception as exc:
                    self._finish(target, f"Ошибка: {str(exc)[:40]}", "#ef4444", 3000)

            threading.Thread(target=call_worker, daemon=True).start()
            return

        # Whisper Dictation mode (RCtrl + Ю / ? OR click when mode='dictate')
        mascot.bubble.show(f"🎙 {label}: слушаю... (10с тишины / «Стоп»)", int(mascot.x), mascot.y, border_color=accent)

        def worker():
            try:
                audio = self.voice.record_until_silence()
                if audio is None:
                    self._finish(target, "Тишина — отменено", "#64748b", 1800)
                    return

                self.root.after(0, lambda: self._set_sending(target, f"⏳ {label}: распознаю...", accent))
                text = self.voice.transcribe(audio)
                if not text:
                    self._finish(target, "Речь не распознана", "#f59e0b", 2000)
                    return

                from voice import is_stop_command
                if is_stop_command(text):
                    self._finish(target, "⏹ Стоп — отменено", "#64748b", 1800)
                    return

                act = parse_mascot_action(text)
                if act is not None:
                    reply = self._perform_mascot_action(target, act)
                    self._finish(target, f"✓ {reply}", accent, 2200)
                    return

                perm = parse_permission_intent(text)
                if perm is not None and target in ("antigravity", "claude"):
                    action_txt = "разрешаю..." if perm == "allow" else "отклоняю..."
                    self.root.after(0, lambda: self._set_sending(target, f"🔐 {label}: {action_txt}", accent))
                    ok, msg = click_permission_button(target, perm)
                    self._finish(target, f"✓ {msg}" if ok else f"✗ {msg}", "#22c55e" if ok else "#f59e0b", 2600)
                    return

                preview = text if len(text) <= 36 else text[:33] + "..."
                self.root.after(0, lambda: self._set_sending(target, f"→ {label}: {preview}", accent))

                if target == "antigravity":
                    ok, msg = send_to_antigravity(
                        text,
                        on_result=lambda t, b: self.show_result_popup("antigravity", t, b),
                    )
                elif target == "claude":
                    ok, msg = send_to_claude(
                        text,
                        mode=self.cfg.get("claude_mode", "cli"),
                        new_chat=self.cfg.get("claude_new_chat", False),
                        on_result=lambda t, b: self.show_result_popup("claude", t, b),
                    )
                else:
                    ok, msg = send_to_antigravity(
                        f"[{label}] {text}",
                        on_result=lambda t, b: self.show_result_popup("antigravity", t, b),
                    )
                self._finish(target, f"✓ {msg}" if ok else f"✗ {msg}", "#22c55e" if ok else "#ef4444", 2600)
            except Exception as exc:
                self._finish(target, f"Ошибка: {str(exc)[:40]}", "#ef4444", 3000)

        threading.Thread(target=worker, daemon=True).start()

    def _set_sending(self, target: str, msg: str, accent: str):
        if target not in self.mascots:
            return
        m = self.mascots[target]
        m.state = "send"
        m.redraw()
        m.bubble.show(msg, int(m.x), m.y, border_color=accent)

    def _finish(self, target: str, msg: str, color: str, hide_ms: int):
        def done():
            if target in self.mascots:
                m = self.mascots[target]
                m.state = "walk"
                m.voice_busy = False
                m.redraw()
                m.bubble.show(msg, int(m.x), m.y, border_color=color, auto_hide_ms=hide_ms)
            self.active_target = None

        self.root.after(0, done)

    def _loop(self):
        sh = self.root.winfo_screenheight()
        now = time.monotonic()

        self._sync_registry()
        self._consume_mcp_commands()

        for m in list(self.mascots.values()):
            m.tick(sh, now)

        # Random snowball fights between mascots!
        if self.cfg.get("snowballs", True) and now >= self._next_snowball_at:
            self._next_snowball_at = now + random.uniform(30, 80)
            if self.active_target is None and len(self.mascots) >= 2:
                self.launch_snowball()

        self.root.after(180, self._loop)

    def quit(self):
        self._stop_poller.set()
        self.hotkeys.stop()
        self.root.destroy()

    def run(self):
        self.root.mainloop()


if __name__ == "__main__":
    mutex = ctypes.windll.kernel32.CreateMutexW(None, False, "DeskMates_Taskbar_Mascots")
    if ctypes.windll.kernel32.GetLastError() == 183:
        sys.exit(0)
    DeskMatesApp().run()
