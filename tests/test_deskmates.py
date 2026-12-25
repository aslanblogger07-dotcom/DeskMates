"""Automated tests for DeskMates (sprites, intent parser, MCP server)."""
import json
import pathlib
import subprocess
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
APP = ROOT / "app"
sys.path.insert(0, str(APP))

import sprites  # noqa: E402
import router   # noqa: E402


class TestSprites(unittest.TestCase):
    def test_builtin_and_custom_sizes(self):
        for theme in ("normal", "newyear"):
            for state in ("walk", "idle", "listen", "send"):
                img_ag = sprites.render_antigravity(theme=theme, state=state, frame=1)
                img_cl = sprites.render_claude(theme=theme, state=state, frame=1)
                self.assertEqual(img_ag.size, (sprites.SIZE, sprites.SIZE))
                self.assertEqual(img_cl.size, (sprites.SIZE, sprites.SIZE))

        custom = sprites.render_mascot(
            {"id": "codex", "color": "#10b981", "shape": "cat"},
            theme="newyear",
            state="walk",
            frame=0,
            facing_right=True,
        )
        self.assertEqual(custom.size, (sprites.SIZE, sprites.SIZE))
        self.assertEqual(sprites.render_snowball().size, (14, 14))


class TestRouterParsing(unittest.TestCase):
    def test_permission_intents(self):
        self.assertEqual(router.parse_permission_intent("Разрешаю!"), "allow")
        self.assertEqual(router.parse_permission_intent("давай"), "allow")
        self.assertEqual(router.parse_permission_intent("allow"), "allow")
        self.assertEqual(router.parse_permission_intent("Запрещаю"), "deny")
        self.assertEqual(router.parse_permission_intent("не разрешаю"), "deny")
        self.assertIsNone(router.parse_permission_intent("да, сделай мне новый сайт на React"))

    def test_new_session_detection(self):
        self.assertTrue(router.wants_new_session("создай новую сессию пожалуйста"))
        self.assertTrue(router.wants_new_session("start a new session"))
        self.assertFalse(router.wants_new_session("открой браузер"))

    def test_mascot_actions_and_stop(self):
        import voice
        self.assertTrue(voice.is_stop_command("Стоп!"))
        self.assertTrue(voice.is_stop_command("stop"))
        self.assertFalse(voice.is_stop_command("сделай стоп-кадр в видео"))
        self.assertEqual(router.parse_mascot_action("отойди правее"), "move_right")
        self.assertEqual(router.parse_mascot_action("подвинься левее"), "move_left")
        self.assertEqual(router.parse_mascot_action("отойди в сторону"), "move_away")
        self.assertEqual(router.parse_mascot_action("кинь снежок"), "snowball")
        self.assertEqual(router.parse_mascot_action("замри"), "stop_walk")
        self.assertEqual(router.parse_mascot_action("прыгни"), "jump")
        self.assertIsNone(router.parse_mascot_action("напиши скрипт на python для анализа логов сервера"))

    def test_wake_word_and_speaker_id(self):
        import numpy as np
        import voice
        import speaker_id

        self.assertEqual(voice.parse_wake_word("Гравити, открой хром"), ("antigravity", "открой хром"))
        self.assertEqual(voice.parse_wake_word("Эй Клод позвони"), ("claude", "позвони"))
        self.assertEqual(voice.parse_wake_word("Маскоты сделайте сайт"), ("both", "сделайте сайт"))
        self.assertEqual(voice.parse_wake_word("просто текст"), (None, ""))
        self.assertTrue(voice.is_dismiss_command("Всё"))
        self.assertTrue(voice.is_dismiss_command("Стоп!"))
        self.assertFalse(voice.is_dismiss_command("покажи все файлы проекта"))

        import team
        import tts
        self.assertEqual(team.select_models_for_task("сделай архитектуру сайта с нуля")["tier"], "pro")
        self.assertEqual(team.select_models_for_task("который час")["tier"], "fast")
        self.assertEqual(tts.clean_for_speech("**Готово!** https://example.com `code`"), "Готово! code")

        # Synthetic voiced signal should extract a stable embedding matching itself
        t = np.linspace(0, 1.5, 24000, dtype=np.float32)
        sig = (0.5 * np.sin(2 * np.pi * 150 * t) + 0.25 * np.sin(2 * np.pi * 300 * t) + 0.1 * np.sin(2 * np.pi * 600 * t)).astype(np.float32)
        emb = speaker_id.extract_voice_embedding(sig)
        self.assertIsNotNone(emb)
        prof = {"centroid": emb["vec"], "samples": [emb["vec"]], "f0_median": emb["f0_median"], "threshold": 0.78}
        ok, score = speaker_id.verify_owner(sig, profile=prof)
        self.assertTrue(ok)
        self.assertGreaterEqual(score, 0.95)


class TestMCPServer(unittest.TestCase):
    def test_mcp_initialize_and_tools_list(self):
        reqs = "\n".join([
            json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}),
            json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}),
            json.dumps({"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "list_mascots", "arguments": {}}}),
        ]) + "\n"
        proc = subprocess.run(
            [sys.executable, str(APP / "mcp_server.py")],
            input=reqs,
            capture_output=True,
            text=True,
            timeout=10,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        lines = [json.loads(line) for line in proc.stdout.strip().splitlines()]
        self.assertEqual(len(lines), 3)
        self.assertEqual(lines[0]["result"]["serverInfo"]["name"], "deskmates-mcp")
        tool_names = {t["name"] for t in lines[1]["result"]["tools"]}
        self.assertTrue({"list_mascots", "add_mascot", "remove_mascot", "mascot_say", "throw_snowball"}.issubset(tool_names))


if __name__ == "__main__":
    unittest.main()
