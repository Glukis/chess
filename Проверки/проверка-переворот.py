# -*- coding: utf-8 -*-
"""проверка-переворот.py — кадр перевёрнутой доски с оценкой (служебная проверка).

Запуск:  cd chess-py; py -X utf8 Проверки\проверка-переворот.py
"""

from __future__ import annotations

import os
import pathlib
import sys

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import pygame  # noqa: E402

import gui  # noqa: E402
import rules  # noqa: E402

OUT = pathlib.Path(__file__).resolve().parent


def main() -> int:
    settings = dict(gui.DEFAULT_SETTINGS)
    settings["cell"] = 72
    settings["movetime_ms"] = 250
    gui.SETTINGS_FILE = OUT / "настройки-проверка.json"
    app = gui.App(settings)
    app.flipped = True
    app._last_eval_cp = 130
    app._last_eval_fen = app.shown().fen()
    app._last_eval_side = rules.WHITE
    app.update()
    app.draw()
    pygame.image.save(app.screen, str(OUT / "переворот-72.png"))
    print("перевёрнутая доска сохранена; полоса x=%d..%d, верх=%d низ=%d"
          % (app.eval_bar_rect(app.board_view()).x,
             app.eval_bar_rect(app.board_view()).right,
             app.eval_bar_rect(app.board_view()).top,
             app.eval_bar_rect(app.board_view()).bottom))
    app.running = False
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
