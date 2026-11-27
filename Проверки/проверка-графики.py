# -*- coding: utf-8 -*-
"""проверка-графики.py — служебный прогон: рендер фигур и доски в PNG (без окна).

Нужен, чтобы глазами проверить геометрию векторных фигур и подобрать
цвет/толщину контура. Запуск:  cd chess-py; py -X utf8 Проверки\проверка-графики.py
Картинки пишутся в эту же папку «Проверки».
"""

from __future__ import annotations

import os
import pathlib
import sys

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

import pygame  # noqa: E402

import graphics  # noqa: E402
import rules  # noqa: E402

OUT = pathlib.Path(__file__).resolve().parent
OUT.mkdir(exist_ok=True)

CELL = 96
PAD = 10


def sheet_pieces(theme: graphics.Theme, path: pathlib.Path) -> None:
    kinds = ["K", "Q", "R", "B", "N", "P"]
    width = (CELL + PAD) * len(kinds) + PAD
    height = (CELL + PAD) * 2 + PAD + 34
    surf = pygame.Surface((width, height))
    surf.fill(theme.background)
    assets = graphics.Assets(theme)
    font = assets.font(16, bold=True)
    for row, color in enumerate((rules.WHITE, rules.BLACK)):
        for col, kind in enumerate(kinds):
            x = PAD + col * (CELL + PAD)
            y = PAD + 22 + row * (CELL + PAD)
            shade = theme.light if (row + col) % 2 == 0 else theme.dark
            pygame.draw.rect(surf, shade, (x, y, CELL, CELL))
            pygame.draw.rect(surf, theme.panel_line, (x, y, CELL, CELL), 1)
            sprite = assets.piece(kind, color, CELL)
            surf.blit(sprite, (x, y))
            label = "%s %s" % (kind, "бел." if color == rules.WHITE else "чёр.")
            graphics.draw_text(surf, assets.font(12), label, (x + 2, y + CELL - 16),
                               theme.text_muted)
    graphics.draw_text(surf, font, "Фигуры: " + theme.name + " (клетка %d px)" % CELL,
                       (PAD, 4), theme.text)
    pygame.image.save(surf, str(path))
    print("saved", path)


def sheet_board(theme: graphics.Theme, path: pathlib.Path) -> None:
    board = pygame.Surface((CELL * 8 + 40, CELL * 8 + 60))
    board.fill(theme.background)
    assets = graphics.Assets(theme)
    renderer = graphics.BoardRenderer(assets)
    view = graphics.BoardView(origin=(20, 30), cell=CELL, flipped=False)
    renderer.draw_field(board, view, theme)

    start = rules.Position.starting()
    renderer.draw_pieces(board, view, start)
    graphics.draw_text(board, assets.font(15, bold=True),
                       "начальная позиция: " + start.fen(),
                       (20, 8), theme.text, board.get_width() - 40)
    pygame.image.save(board, str(path))
    print("saved", path)

    # доска с подсветками: взятие, боевые цели, шаховый король, последний ход
    board2 = pygame.Surface((CELL * 8 + 40, CELL * 8 + 40))
    board2.fill(theme.background)
    view2 = graphics.BoardView(origin=(20, 10), cell=CELL, flipped=True)
    renderer.draw_field(board2, view2, theme)
    pos = rules.parse_fen("rnbqkb1r/pppp1ppp/5n2/4p3/2B1P3/5P2/PPP3PP/RNBQK1NR b KQkq - 0 4")
    renderer.draw_pieces(board2, view2, pos)
    renderer.paint_overlay(board2, view2, theme, selected=rules.name_to_sq("e5"),
                          targets=(rules.name_to_sq("e4"), rules.name_to_sq("d4")),
                          capturing=(rules.name_to_sq("f3"),),
                          last_move=(rules.name_to_sq("g8"), rules.name_to_sq("f6")),
                          hint=(rules.name_to_sq("d8"), rules.name_to_sq("h4")))
    pygame.image.save(board2, str(path.with_name("board-overlays.png")))
    print("saved", path.with_name("board-overlays.png"))


def main() -> int:
    pygame.init()
    for key, theme in graphics.THEMES.items():
        sheet_pieces(theme, OUT / ("pieces-%s.png" % key))
    sheet_board(graphics.THEMES["classic"], OUT / "board-classic.png")
    sheet_board(graphics.THEMES["dark"], OUT / "board-dark.png")
    pygame.quit()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
