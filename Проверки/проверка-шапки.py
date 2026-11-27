# -*- coding: utf-8 -*-
"""проверка-шапки.py — служебная проверка: ничего не перекрыто рамкой доски.

Проверяет зазоры между подписями окна, рамкой доски, полосой оценки и
рядами взятых фигур для разных размеров клетки и сохраняет кадры.

Запуск:  cd chess-py; py -X utf8 Проверки\проверка-шапки.py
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

import graphics  # noqa: E402
import gui  # noqa: E402
import rules  # noqa: E402

OUT = pathlib.Path(__file__).resolve().parent


def shot(cell: int, name: str, edit: bool = False) -> list[str]:
    settings = dict(gui.DEFAULT_SETTINGS)
    settings["cell"] = cell
    settings["movetime_ms"] = 250
    gui.SETTINGS_FILE = OUT / "настройки-проверка.json"
    app = gui.App(settings)
    if edit:
        app.enter_edit()
    # позиция с оценкой, чтобы полоса и её подписи были нарисованы
    app._last_eval_cp = -85
    app._last_eval_mate = None
    app._last_eval_fen = app.shown().fen()
    app._last_eval_side = rules.WHITE
    app.update()
    app.draw()

    view = app.board_view()
    frame = app.board_frame(view)
    header = app.header_bottom()
    bar = app.eval_bar_rect(view)
    label_h = app.assets.font(13, bold=True).get_height()
    caption_h = app.assets.font(12).get_height()
    hot_lines = app.assets.font(14, bold=True).get_linesize()
    notes = app.notes_base(view)                        # отсчёт после нижнего ряда фигур
    hot_bottom = notes + 34 + 2 * hot_lines             # подсказки клавиш в две строки
    top_tray, bottom_tray = app.captured_tray_rects(view)
    # подпись «оценка» под полосой шире самой полосы и свисает влево за её левый край
    caption_left = bar.centerx - app.assets.font(12, bold=True).size(
        graphics.EVAL_CAPTION)[0] // 2
    problems = []
    if frame.top - header < 4:
        problems.append("рамка доски впритык к заголовку")
    if bar.top - label_h - 5 < header:
        problems.append("цифра над полосой лезет в строку заголовка")
    if bar.right > app.panel.x - 1:
        problems.append("полоса под панелью")
    if bar.left < frame.right:
        problems.append("полоса на рамке доски")
    if frame.bottom + caption_h + 5 > gui.WINDOW_H:
        problems.append("подпись «оценка» не влезает по высоте")
    if top_tray is not None:
        if top_tray.top - header < 2:
            problems.append("верхний ряд взятых фигур залез на заголовок")
        if frame.top - top_tray.bottom < 2:
            problems.append("верхний ряд взятых фигур впритык к рамке доски")
        if top_tray.right > bar.left - 1:
            problems.append("верхний ряд взятых фигур залез на полосу оценки")
        if top_tray.right > caption_left - 2:
            problems.append("верхний ряд взятых фигур залез под подпись «оценка»")
        if bottom_tray is None:
            problems.append("верхний ряд взятых фигур есть, а нижнего нет")
        elif bottom_tray.top - frame.bottom < 2:
            problems.append("нижний ряд взятых фигур впритык к рамке доски")
        if bottom_tray is not None and bottom_tray.right > caption_left - 2:
            problems.append("нижний ряд взятых фигур залез под подпись «оценка»")
    if hot_bottom > gui.WINDOW_H:
        problems.append("подсказки клавиш не влезают по высоте")
    if app.panel_bottom > gui.WINDOW_H - gui.MARGIN:
        problems.append("панель ниже края окна: %d" % app.panel_bottom)
    tray_info = "рядов нет" if top_tray is None else "%d px" % top_tray.height
    bottom_note = app.panel_bottom
    if edit:
        # абзац с подсказкой про инструменты: строки после строки о позиции
        hint_bottom = (app.setup_note_top + 20 +
                       app.setup_hint_lines * app.assets.font(13).get_linesize())
        bottom_note = max(bottom_note, hint_bottom)
        if hint_bottom > gui.WINDOW_H - gui.MARGIN:
            problems.append("подсказка расстановки ниже края окна: %d" % hint_bottom)
    print("%s cell=%d: заголовок низ=%d | рамка top=%d bottom=%d right=%d | полоса %d..%d "
          "(метка сверху от %d, подпись снизу до %d) | панель x=%d ширина=%d низ=%d | "
          "клавиши низ=%d из %d | ряды взятых: %s -> %s"
          % ("расстановка" if edit else "партия     ", cell, header, frame.top, frame.bottom,
             frame.right, bar.left, bar.right, bar.top - label_h - 5,
             bar.bottom + caption_h + 5, app.panel.x, app.panel.width, bottom_note,
             hot_bottom, gui.WINDOW_H, tray_info, "OK" if not problems else "; ".join(problems)))
    pygame.image.save(app.screen, str(OUT / name))
    crop = pygame.Surface((gui.WINDOW_W, 110))
    crop.blit(app.screen, (0, 0), (0, 0, gui.WINDOW_W, 110))
    pygame.image.save(crop, str(OUT / (name[:-4] + "-top.png")))
    crop_top = bottom_tray.top if bottom_tray is not None else frame.bottom
    crop = pygame.Surface((gui.WINDOW_W, gui.WINDOW_H - crop_top))
    crop.blit(app.screen, (0, 0), (0, crop_top, gui.WINDOW_W, gui.WINDOW_H - crop_top))
    pygame.image.save(crop, str(OUT / (name[:-4] + "-bottom.png")))
    crop = pygame.Rect(frame.right - 40, 0, 260, gui.WINDOW_H)
    strip = pygame.Surface(crop.size)
    strip.blit(app.screen, (0, 0), crop)
    pygame.image.save(strip, str(OUT / (name[:-4] + "-bar.png")))
    app.running = False
    return problems


def main() -> int:
    bad = 0
    runs = [(72, "шапка-72.png", False), (60, "шапка-60.png", False),
            (84, "шапка-84.png", False), (72, "расстановка-72.png", True),
            (84, "расстановка-84.png", True)]
    for cell, name, edit in runs:
        bad += len(shot(cell, name, edit))
    print("итог:", "OK" if bad == 0 else "проблем: %d" % bad)
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
