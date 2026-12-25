# Contributing to DeskMates

Contributions are welcome! Here are a few quick ways to extend DeskMates:

## Adding a Custom Mascot Shape
1. Add a renderer function in `app/sprites.py` returning a `48x48` RGBA `PIL.Image`.
2. Register your shape inside `render_mascot()` and `app/mcp_server.py`.
3. Add a unit test in `tests/test_deskmates.py`.

## Running Tests Locally
```powershell
python -m py_compile app/sprites.py app/voice.py app/router.py app/hotkeys.py app/app.py app/mcp_server.py
python -m unittest discover -s tests -v
```
