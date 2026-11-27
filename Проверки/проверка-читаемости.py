# -*- coding: utf-8 -*-
"""проверка-читаемости.py — служебная проверка: подписи не бледные и влезают.

Для каждой темы проверяет контраст приглушённого текста (подсказки клавиш,
подпись «оценка», строки о движке, FEN в шапке) и сохраняет кадр окна.

Запуск:  cd chess-py; py -X utf8 Проверки\проверка-читаемости.py
"""

from __future__ import annotations

import os
import pathlib
import sys

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

import pygame  # noqa: E402

import контрастность  # noqa: E402
import graphics  # noqa: E402
import gui  # noqa: E402

OUT = pathlib.Path(__file__).resolve().parent
MIN_RATIO = 4.5      # обычный текст, WCAG AA для размера 12 px


def shot(theme_key: str) -> list[str]:
    settings = dict(gui.DEFAULT_SETTINGS)
    settings["cell"] = 72
    settings["theme"] = theme_key
    settings["movetime_ms"] = 250
    gui.SETTINGS_FILE = OUT / "настройки-проверка.json"
    app = gui.App(settings)
    app.message = ("выберите фигуру или включите анализ", "info")
    app.update()
    app.draw()
    theme = app.theme
    name = "читаемость-%s.png" % theme_key
    pygame.image.save(app.screen, str(OUT / name))

    problems = []
    pairs = (("подсказки клавиш", theme.text, theme.background),
             ("ход и FEN в шапке", theme.text, theme.background),
             ("цифра оценки", theme.text, theme.background),
             ("строки о движке", theme.text, theme.panel),
             ("ходов пока нет", theme.text, theme.panel),
             ("плейсхолдер поля", theme.text_muted, theme.panel),
             ("неактивная кнопка", theme.text_muted, theme.button),
             ("подпись кнопки", theme.button_text, theme.button),
             ("подпись кнопки на панели", theme.text, theme.panel))
    for label, fg, bg in pairs:
        ratio = контрастность.ratio(fg, bg)
        if ratio < MIN_RATIO:
            problems.append("%s: контраст %.2f" % (label, ratio))
    smallest = min(app.assets.font(size).get_height() for size in (12,))
    print("%-8s контрасты: %s | самая мелкая строка %d px | %s"
          % (theme_key,
             " ".join("%.2f" % контрастность.ratio(fg, bg) for _, fg, bg in pairs),
             smallest, "OK" if not problems else "; ".join(problems)))
    if graphics.MIN_FONT < 12:
        problems.append("минимальный шрифт %d px" % graphics.MIN_FONT)
    app.running = False
    return problems


def main() -> int:
    bad = 0
    for key in graphics.THEMES:
        bad += len(shot(key))
    print("итог:", "OK" if bad == 0 else "проблем: %d" % bad)
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
