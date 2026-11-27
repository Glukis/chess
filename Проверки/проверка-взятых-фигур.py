# -*- coding: utf-8 -*-
"""проверка-взятых-фигур.py — ряды маленьких взятых фигур у краёв доски и перевес в пешках

Над доской и под доской стоят маленькие фигуры — трофеи стороны, что играет у этого края:
у своего края человек видит фигуры, взятые им самим (у белых, которые стоят снизу, они в
нижнем ряду). Рядом с рядом — число,
перевес по материалу в пешках (пешка 1, конь и слон 3, ладья 5, ферзь 9); его показывает
та сторона, у которой материал лучше, и стоит оно в её же ряду, рядом с её трофеями. Ряды считаются по фактическим ходам партии, а не по
разнице с начальным набором фигур: поэтому верно выходит и взятие на проходе, где клетка
назначения пуста, и превращение (пешка, ставшая ферзём, взятой не считается). Ряды
относятся к показанной позиции, поэтому при просмотре истории они такие, какими были в
тот момент партии.

Проверяем пять вещей:
  1) правила: перевес в пешках и буква взятой фигуры — обычное взятие, взятие на проходе,
     взятие с превращением, отсутствие взятия;
  2) партия: ряды растут ровно по сыгранным ходам, уменьшаются при отмене хода и
     соответствуют показанной позиции при просмотре истории;
  3) ряды нарисованы: пиксели верхнего и нижнего ряда ровно те, что отрисовал бы
     graphics.draw_captured_tray для фигур, взятых стороной этого края; пустой ряд пуст и на
     экране, число стоит только у стороны в перевесе;
  4) переворот доски меняет ряды местами; в режиме расстановки рядов не рисуют, но место
     под них остаётся, чтобы доска не прыгала; при крупной клетке ряды отключаются сами;
  5) компактный вид: если фигурок одного достоинства не умещается по одной, ряд рисуется
     одной фигуркой с числом и целиком остаётся в своих границах; порядок фигур не
     зависит от порядка взятий.

Запуск:  cd chess-py; py -X utf8 Проверки\проверка-взятых-фигур.py
"""

from __future__ import annotations

import os
import pathlib
import sys

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import pygame  # noqa: E402

import graphics  # noqa: E402
import gui  # noqa: E402
import rules  # noqa: E402

START = rules.START_POSITION_FEN

#: дебютная линия 1.e4 c5 2.Nf3 e6 3.e5 d5 4.exd6 (взятие на проходе) ... Bxd6:
#: к 7-му полуходу у чёрных отнята пешка и у белых перевес в одну пешку,
#: после 8-го полухода взятые пешки есть у обеих сторон и перевеса нет
LINE = ["e4", "c5", "Nf3", "e6", "e5", "d5", "exd6", "Bxd6"]

#: позиция без истории ходов: ферзь белых против двух пешек чёрных (перевес белых +7)
AHEAD_WHITE_FEN = "4k3/1pp5/8/8/8/8/8/3QK3 w - - 0 1"

#: позиция без истории ходов: ферзь чёрных против голого короля (перевес чёрных +9)
AHEAD_BLACK_FEN = "3qk3/8/8/8/8/8/8/4K3 w - - 0 1"

#: позиция для взятия с превращением: пешка берёт коня и становится ферзём
PROMO_FEN = "2nk4/1P6/8/8/8/8/8/3K4 w - - 0 1"

#: позиция со взятием на проходе (чёрные только что сыграли d7-d5, поле взятия d6)
EP_FEN = "4k3/8/8/3pP3/8/8/8/4K3 w - d6 0 1"

#: столько пешек у ряда, сколько бывает в партии, если все пешки взяты
MANY_PAWNS = "P" * 8


def fresh_app(cell: int = 72, fen: str | None = None) -> gui.App:
    """Окно с известными настройками; движок не запускается, ряды взятых работают всегда."""
    settings = dict(gui.DEFAULT_SETTINGS)
    settings.update(cell=cell, control="both", level="club", movetime_ms=1000,
                    threads=2, hash_mb=64, multipv=3, marks=False, arrows=False,
                    stockfish_path="", fairy_path="")
    gui.SETTINGS_FILE = OUT / "настройки-проверка.json"
    app = gui.App(settings)
    if fen:
        app.set_position(rules.parse_fen(fen))
    return app


def play(app: gui.App, sans: list[str]) -> None:
    """Сыграть в окне заранее известную линию ходов (SAN)."""
    for san in sans:
        app.apply_move(app.live().parse_san(san))


def check(label: str, ok: bool, failures: list, note: str = "") -> None:
    if ok:
        print("  ok   %-44s %s" % (label, note))
    else:
        failures.append(label)
        print("  FAIL %-44s %s" % (label, note))


def describe(pairs: tuple[list[str], list[str]]) -> str:
    return "у белых взято: %s | у чёрных взято: %s" % (
        " ".join(pairs[0]) or "ничего", " ".join(pairs[1]) or "ничего")


def tray_stats(read: callable, area: pygame.Rect, theme: graphics.Theme) -> tuple[int, int]:
    """(сколько пикселей ряда чем-то занято, из них сколько похоже на светлую фигуру).

    read(x, y) возвращает цвет пикселя ряда в координатах самого ряда.
    """
    ink = 0
    light = 0
    for x in range(area.width):
        for y in range(area.height):
            color = read(x, y)[:3]
            if color == theme.background:
                continue
            ink += 1
            near_light = min(abs(c - w) for c, w in zip(color, theme.piece_white))
            near_dark = min(abs(c - b) for c, b in zip(color, theme.piece_black))
            if near_light < near_dark:
                light += 1
    return ink, light


def window_stats(app: gui.App, rect: pygame.Rect) -> tuple[int, int]:
    """Чем занят ряд на экране окна."""
    return tray_stats(lambda x, y: app.screen.get_at((rect.x + x, rect.y + y)),
                      pygame.Rect(0, 0, rect.width, rect.height), app.theme)


def unit_stats(app: gui.App, rect: pygame.Rect, pieces: list[str], color: int,
               advantage: int) -> tuple[int, int]:
    """Чем занял бы ряд эталонный graphics.draw_captured_tray на чистом холме."""
    canvas = pygame.Surface((rect.width, rect.height))
    canvas.fill(app.theme.background)
    graphics.draw_captured_tray(canvas, canvas.get_rect(), app.assets, app.theme,
                                pieces, color, advantage)
    return tray_stats(lambda x, y: canvas.get_at((x, y)), canvas.get_rect(), app.theme)


def ink_box(canvas: pygame.Surface, theme: graphics.Theme) -> pygame.Rect | None:
    """Габариты всего нарисованного на холме (None, если холм пуст)."""
    left = top = None
    right = bottom = -1
    for x in range(canvas.get_width()):
        for y in range(canvas.get_height()):
            if canvas.get_at((x, y))[:3] != theme.background:
                left = x if left is None else min(left, x)
                top = y if top is None else min(top, y)
                right = max(right, x)
                bottom = max(bottom, y)
    return None if left is None else pygame.Rect(left, top, right - left + 1,
                                                 bottom - top + 1)


def same_pixels(a: pygame.Surface, b: pygame.Surface) -> bool:
    """Одинаковые ли ряды нарисованы на двух холмах одного размера."""
    if a.get_size() != b.get_size():
        return False
    for x in range(a.get_width()):
        for y in range(a.get_height()):
            if a.get_at((x, y))[:3] != b.get_at((x, y))[:3]:
                return False
    return True


def save_bands(app: gui.App, name: str) -> None:
    """Кадр из двух рядов сразу: верхний над доской и нижний под доской."""
    top, bottom = app.captured_rects
    if top is None:
        return
    strip = pygame.Surface((top.width, top.height + bottom.height + 8))
    strip.fill(app.theme.background)
    strip.blit(app.screen, (0, 0), top)
    strip.blit(app.screen, (0, top.height + 8), bottom)
    pygame.image.save(strip, str(OUT / name))


def taken_by(color: int) -> int:
    """Сторона, которой достались фигуры этого цвета."""
    return rules.BLACK if color == rules.WHITE else rules.WHITE


def compare_band(app: gui.App, label: str, rect: pygame.Rect, color: int, pieces: list[str],
                 failures: list, note: str = "") -> tuple[int, int]:
    """Ряд на экране должен совпасть с тем, что нарисовал бы эталонный рисовальщик."""
    got = window_stats(app, rect)
    want = unit_stats(app, rect, pieces, color, app.shown().material_balance(taken_by(color)))
    check(label, got == want, failures,
          note or "пикселей %d из %d, светлых %d из %d" % (got[0], want[0], got[1], want[1]))
    return got


# ---------------------------------------------------------------------------
# 1) правила: перевес в пешках и буква взятой фигуры
# ---------------------------------------------------------------------------
def rules_flow(failures: list) -> None:
    print("перевес по материалу и взятые фигуры по правилам:")
    pos = rules.parse_fen(START)
    check("в начале партии перевеса нет", pos.material_balance() == 0, failures, "0 пешек")
    only_kings = rules.parse_fen("4k3/8/8/8/8/8/8/4K3 w - - 0 1")
    check("короли в перевес не входят", only_kings.material_balance() == 0, failures,
          "0 пешек")
    ahead = rules.parse_fen(AHEAD_WHITE_FEN)
    check("ферзь против двух пешек: для белых перевес +7", ahead.material_balance() == 7,
          failures, "%+d пешек" % ahead.material_balance())
    check("тот же перевес: для чёрных -7", ahead.material_balance(rules.BLACK) == -7, failures,
          "%+d пешек" % ahead.material_balance(rules.BLACK))
    behind = rules.parse_fen(AHEAD_BLACK_FEN)
    check("голый король против ферзя: перевес -9 для белых", behind.material_balance() == -9,
          failures, "%+d пешек" % behind.material_balance())

    capture = rules.parse_fen("4k3/8/8/3p4/4P3/8/8/4K3 w - - 0 1")
    letter = capture.captured_of(capture.parse_san("exd5"))
    check("обычное взятие: буква взятой пешки",
          rules.kind_of(letter) == "P" and rules.color_of(letter) == rules.BLACK, failures,
          letter)
    start = rules.parse_fen(START)
    check("ход без взятия взятой фигуры не даёт", start.captured_of(start.parse_san("e4")) == "",
          failures, "пусто")

    ep_pos = rules.parse_fen(EP_FEN)
    ep = [m for m in ep_pos.legal_moves() if m.is_ep]
    check("взятие на проходе легально доступно", bool(ep), failures,
          " ".join(m.uci() for m in ep) or "нет таких ходов")
    if ep:
        letter = ep_pos.captured_of(ep[0])
        check("взятие на проходе: пешка стоит за клеткой назначения",
              rules.kind_of(letter) == "P" and rules.color_of(letter) == rules.BLACK,
              failures, letter)
        # ход, пришедший от движка, подписи взятия не несёт — берём её из позиции
        foreign = rules.Move(rules.name_to_sq("e5"), rules.name_to_sq("d6"), is_ep=True)
        letter = ep_pos.captured_of(foreign)
        check("ход без подписи взятия опознаётся по позиции",
              rules.kind_of(letter) == "P" and rules.color_of(letter) == rules.BLACK,
              failures, letter)

    promo = rules.parse_fen(PROMO_FEN)
    move = promo.parse_san("bxc8=Q")
    letter = promo.captured_of(move)
    check("взятие с превращением: взят конь",
          rules.kind_of(letter) == "N" and rules.color_of(letter) == rules.BLACK, failures,
          letter)
    after = promo.make_move(move)
    check("превращение меняет материал позиции", after.material_balance() == 9, failures,
          "%+d пешек" % after.material_balance())
    check("превратившаяся пешка взятой не считается",
          after.material_count()["Q"] == 1 and after.material_count()["P"] == 0, failures,
          "у белых ферзь вместо пешки")


# ---------------------------------------------------------------------------
# 2) ряды растут по ходам партии
# ---------------------------------------------------------------------------
def game_flow(failures: list) -> None:
    print("ряды по фактическим ходам партии:")
    app = fresh_app()
    check("до первого хода взятых фигур нет", app.captured_kinds() == ([], []), failures,
          describe(app.captured_kinds()))
    expected = {1: ([], []), 2: ([], []), 3: ([], []), 4: ([], []), 5: ([], []),
                6: ([], []), 7: ([], ["P"]), 8: (["P"], ["P"])}
    balances = {7: 1, 8: 0}
    for ply, san in enumerate(LINE, start=1):
        app.apply_move(app.live().parse_san(san))
        got = app.captured_kinds()
        want = expected[ply]
        check("после %d-го полухода (%s) ряды ожидаемые" % (ply, san),
              got == (list(want[0]), list(want[1])), failures, describe(got))
        if ply in balances:
            balance = app.shown().material_balance()
            check("перевес после %d-го полухода в пешках" % ply, balance == balances[ply],
                  failures, "%+d пешек" % balance)

    last = app.view
    app.view = 0
    app.draw()
    check("при показе начала партии взятых нет", app.captured_kinds(0) == ([], []), failures,
          describe(app.captured_kinds(0)))
    empty = [window_stats(app, rect) for rect in app.captured_rects]
    check("показ начала партии: ряды пустые", all(ink == 0 for ink, _ in empty), failures,
          str(empty))
    app.view = 6
    app.draw()
    check("при показе 6-го полухода взятых ещё нет", app.captured_kinds(6) == ([], []),
          failures, describe(app.captured_kinds(6)))
    app.view = 3
    app.draw()
    empty = [window_stats(app, rect) for rect in app.captured_rects]
    check("при показе 3-го полухода ряды пустые", all(ink == 0 for ink, _ in empty), failures,
          str(empty))
    app.view = last
    app.draw()
    tops = [window_stats(app, rect) for rect in app.captured_rects]
    check("при показе конца партии ряды снова с фигурами",
          all(ink > 0 for ink, _ in tops), failures,
          "верх %d px | низ %d px" % (tops[0][0], tops[1][0]))
    app.undo()
    check("отмена хода укорачивает ряды", app.captured_kinds() == ([], ["P"]), failures,
          describe(app.captured_kinds()))


# ---------------------------------------------------------------------------
# 3) ряды нарисованы ровно там, где должны быть
# ---------------------------------------------------------------------------
def drawing_flow(failures: list) -> None:
    print("рисование рядов у краёв доски:")
    app = fresh_app()
    play(app, LINE[:7])          # чёрным отняли пешку, белые в перевесе на одну пешку
    app.animation = None
    app.draw()
    top, bottom = app.captured_rects
    check("ряды есть при обычной клетке", top is not None and bottom is not None, failures,
          "высота ряда %d px" % app.tray_height())
    white_lost, black_lost = app.captured_kinds()
    upper, lower = app.tray_colors()
    check("у верхнего края фигуры, взятые чёрными (потери белых)", upper == rules.WHITE,
          failures, "верхний ряд про %s" % ("белых" if upper == rules.WHITE else "чёрных"))
    check("у нижнего края фигуры, взятые белыми (потери чёрных)", lower == rules.BLACK,
          failures, "нижний ряд про %s" % ("белых" if lower == rules.WHITE else "чёрных"))
    compare_band(app, "верхний ряд пуст: у чёрных трофеев пока нет", top, upper, white_lost,
                 failures)
    compare_band(app, "нижний ряд — взятая белыми фигура и их перевес числом", bottom, lower,
                 black_lost, failures)
    number = window_stats(app, bottom)
    check("число перевеса стоит в ряду взявшей стороны",
          number[0] > 0 and unit_stats(app, bottom, [], rules.BLACK, 0)[0] == 0, failures,
          "перевес %+d → %d пикселей числа" % (app.shown().material_balance(rules.WHITE),
                                               number[0]))
    save_bands(app, "взятые-перевес-ряды.png")

    play(app, LINE[7:])          # взятые пешки у обеих сторон, перевеса нет
    app.animation = None
    app.draw()
    top, bottom = app.captured_rects
    upper, lower = app.tray_colors()
    for label, rect, color in (("верхний", top, upper), ("нижний", bottom, lower)):
        got = compare_band(app, "%s ряд без числа при равном материале" % label, rect, color,
                           ["P"], failures)
        check("%s ряд при равном материале чем-то занят" % label, got[0] > 0, failures,
              "%d пикселей" % got[0])

    # позиция без истории ходов: фигур в ряду нет, но число перевеса есть у нужного края
    for who, fen, strong in (("белых", AHEAD_WHITE_FEN, rules.WHITE),
                             ("чёрных", AHEAD_BLACK_FEN, rules.BLACK)):
        app2 = fresh_app(fen=fen)
        app2.draw()
        top2, bottom2 = app2.captured_rects
        check("в позиции без истории ходов взятых фигур нет (%s в перевесе)" % who,
              app2.captured_kinds() == ([], []), failures, describe(app2.captured_kinds()))
        upper2, lower2 = app2.tray_colors()
        # число перевеса стоит в ряду взявшей стороны, то есть у её же края доски
        for own, rect, sprite, edge in ((rules.WHITE, bottom2, lower2, "ниж"),
                                        (rules.BLACK, top2, upper2, "верх")):
            balance = app2.shown().material_balance(own)
            got = window_stats(app2, rect)
            want = unit_stats(app2, rect, [], sprite, balance)
            check("перевес %s на %sнем краю: %s"
                  % (who, edge, "показан числом" if balance > 0 else "без числа"),
                  got == want and (got[0] > 0) == (balance > 0), failures,
                  "перевес %+d → %d пикселей" % (balance, got[0]))
        if strong == rules.WHITE:
            save_bands(app2, "взятые-перевес-без-истории.png")

    # взятие с превращением: взятого коня и число +9 видно у края белых, то есть снизу
    app3 = fresh_app(fen=PROMO_FEN)
    app3.draw()
    before = [window_stats(app3, rect) for rect in app3.captured_rects]
    app3.apply_move(app3.live().parse_san("bxc8=Q"))
    app3.animation = None
    app3.draw()
    top3, bottom3 = app3.captured_rects
    check("взятие с превращением попало в ряд", app3.captured_kinds() == ([], ["N"]), failures,
          describe(app3.captured_kinds()))
    white_lost, black_lost = app3.captured_kinds()
    upper3, lower3 = app3.tray_colors()
    got_top = compare_band(app3, "верхний ряд после превращения пуст (у чёрных трофеев нет)",
                           top3, upper3, white_lost, failures)
    got_bottom = compare_band(app3, "нижний ряд — взятый конь и перевес белых числом", bottom3,
                              lower3, black_lost, failures)
    check("трофей и число стоят у края взявшей стороны", got_top[0] == 0 and got_bottom[0] > 0,
          failures, "верх %d px (было %d) | низ %d px (было %d)"
          % (got_top[0], before[0][0], got_bottom[0], before[1][0]))
    save_bands(app3, "взятые-превращение-ряды.png")
    pygame.image.save(app3.screen, str(OUT / "взятые-превращение.png"))


# ---------------------------------------------------------------------------
# 4) переворот доски, расстановка и крупная клетка
# ---------------------------------------------------------------------------
def layout_flow(failures: list) -> None:
    print("переворот доски, расстановка и размер клетки:")
    app = fresh_app()
    play(app, LINE)
    app.animation = None
    app.draw()
    plain = [window_stats(app, rect) for rect in app.captured_rects]
    frame_top = app.board_frame(app.board_view()).top
    app.flipped = True
    app.draw()
    flipped = [window_stats(app, rect) for rect in app.captured_rects]
    upper, lower = app.tray_colors()
    check("переворот меняет ряды местами", (upper, lower) == (rules.BLACK, rules.WHITE),
          failures, "верхний ряд про %s" % ("белых" if upper == rules.WHITE else "чёрных"))
    check("на перевороте содержание рядов поменялось местами",
          flipped[0] == plain[1] and flipped[1] == plain[0] and flipped[0][0] > 0,
          failures, "верх %d px | низ %d px" % (flipped[0][0], flipped[1][0]))
    view = app.board_view()
    top, bottom = app.captured_rects
    frame = app.board_frame(view)
    bar = app.eval_bar_rect(view)
    check("верхний ряд не залез на рамку доски", top.bottom <= frame.top - 2, failures,
          "ряд до %d, рамка от %d" % (top.bottom, frame.top))
    check("нижний ряд не залез на рамку доски", bottom.top >= frame.bottom + 2, failures,
          "ряд от %d, рамка до %d" % (bottom.top, frame.bottom))
    # подписи «кто играет» стоят в своих полосах у краёв рамки: ряды обязаны их обойти
    label_font = app.assets.font(13, bold=True)
    band = app.player_label_band()
    upper_label = pygame.Rect(frame.left, frame.top - band + 2, frame.width,
                              label_font.get_height())
    lower_label = pygame.Rect(frame.left, frame.bottom + 4, frame.width,
                              label_font.get_height())
    check("верхний ряд не залез на имя игрока над доской", top.bottom <= upper_label.top - 2,
          failures, "ряд до %d, имя от %d" % (top.bottom, upper_label.top))
    check("нижний ряд не залез на имя игрока под доской", bottom.top >= lower_label.bottom + 2,
          failures, "имя до %d, ряд от %d" % (lower_label.bottom, bottom.top))
    check("имена игроков умещаются между доской и рядами",
          upper_label.bottom <= frame.top and lower_label.top >= frame.bottom, failures,
          "верх %d..%d при рамке от %d, низ %d..%d при рамке до %d"
          % (upper_label.top, upper_label.bottom, frame.top,
             lower_label.top, lower_label.bottom, frame.bottom))
    check("ряды не залезли на полосу оценки", top.right <= bar.left - 1
          and bottom.right <= bar.left - 1, failures,
          "ряд до %d, полоса от %d" % (bottom.right, bar.left))
    caption_left = bar.centerx - app.assets.font(12, bold=True).size(
        graphics.EVAL_CAPTION)[0] // 2
    check("ряды не залезли на подпись «оценка» под полосой",
          top.right <= caption_left - 2 and bottom.right <= caption_left - 2, failures,
          "ряд до %d, подпись от %d" % (bottom.right, caption_left))
    check("подсказки клавиш остались под нижним рядом", app.notes_base(view) >= bottom.bottom,
          failures, "низ ряда %d, отсчёт подписей %d" % (bottom.bottom, app.notes_base(view)))
    check("нижний ряд с подписями не вышел за окно",
          app.notes_base(view) + 34 + 2 * app.assets.font(14, bold=True).get_linesize()
          <= gui.WINDOW_H, failures, "низ окна %d px" % gui.WINDOW_H)
    save_bands(app, "взятые-партия-ряды.png")
    pygame.image.save(app.screen, str(OUT / "взятые-партия.png"))

    app.enter_edit()
    app.draw()
    edited = [window_stats(app, rect) for rect in app.captured_rects]
    check("в режиме расстановки ряды не рисуются", all(ink == 0 for ink, _ in edited), failures,
          str(edited))
    check("в расстановке доска не прыгает",
          app.board_frame(app.board_view()).top == frame_top, failures,
          "рамка сверху на %d px в обоих режимах" % frame_top)

    big = fresh_app(cell=84)
    big.draw()
    check("при крупной клетке ряды отключаются сами",
          big.captured_rects == (None, None) and big.tray_height() == 0, failures,
          "высота ряда %d px" % big.tray_height())
    frame = big.board_frame(big.board_view())
    check("без рядов крупная доска не вылезла за окно", frame.bottom < gui.WINDOW_H, failures,
          "рамка до %d при окне %d" % (frame.bottom, gui.WINDOW_H))


# ---------------------------------------------------------------------------
# 5) компактный ряд и порядок фигур
# ---------------------------------------------------------------------------
def compact_flow(failures: list) -> None:
    print("компактный ряд и порядок фигур:")
    theme = graphics.theme_by_key("classic")
    assets = graphics.Assets(theme)
    height = 29

    wide = pygame.Surface((600, height))
    wide.fill(theme.background)
    graphics.draw_captured_tray(wide, wide.get_rect(), assets, theme, list(MANY_PAWNS),
                                rules.WHITE, 3)
    box = ink_box(wide, theme)
    check("восемь пешек по одной остались в границах ряда",
          box is not None and box.right <= wide.get_width(), failures, str(box))
    check("ряд по одной фигурке использует почти всю ширину",
          box is not None and box.width > len(MANY_PAWNS) * (height - 2) * 0.8, failures,
          "ширина %d px из %d" % (box.width, wide.get_width()) if box else "ряд пуст")

    narrow = pygame.Surface((210, height))
    narrow.fill(theme.background)
    graphics.draw_captured_tray(narrow, narrow.get_rect(), assets, theme, list(MANY_PAWNS),
                                rules.WHITE, 3)
    compact = ink_box(narrow, theme)
    check("компактный ряд целиком умещается в отведённое место",
          compact is not None and compact.right <= narrow.get_width(), failures, str(compact))
    check("компактный ряд короче полного и не пуст",
          compact is not None and box is not None and 0 < compact.width < box.width, failures,
          "%d px вместо %d px" % (compact.width, box.width) if compact and box else "?")

    first = pygame.Surface((300, height))
    first.fill(theme.background)
    second = pygame.Surface((300, height))
    second.fill(theme.background)
    graphics.draw_captured_tray(first, first.get_rect(), assets, theme,
                                ["P", "N", "Q", "R", "B"], rules.BLACK, 0)
    graphics.draw_captured_tray(second, second.get_rect(), assets, theme,
                                ["Q", "R", "B", "N", "P"], rules.BLACK, 0)
    check("порядок фигур в ряду не зависит от порядка взятий", same_pixels(first, second),
          failures, "взятия вразнобой дают тот же ряд")
    grouped = graphics.tray_groups(["P", "N", "Q", "R", "B", "P"])
    check("фигуры собраны от тяжёлой к лёгкой",
          grouped == [("Q", 1), ("R", 1), ("B", 1), ("N", 1), ("P", 2)], failures, str(grouped))

    nothing = pygame.Surface((300, height))
    nothing.fill(theme.background)
    graphics.draw_captured_tray(nothing, nothing.get_rect(), assets, theme, ["K"], rules.WHITE, 0)
    check("короли в ряды не попадают и пустой ряд пуст", ink_box(nothing, theme) is None,
          failures, "холм пуст")
    number_only = pygame.Surface((300, height))
    number_only.fill(theme.background)
    graphics.draw_captured_tray(number_only, number_only.get_rect(), assets, theme, [],
                                rules.WHITE, 2)
    check("перевес без взятых фигур показан числом", ink_box(number_only, theme) is not None,
          failures, str(ink_box(number_only, theme)))
    tiny = pygame.Surface((300, graphics.TRAY_MIN_HEIGHT - 1))
    tiny.fill(theme.background)
    graphics.draw_captured_tray(tiny, tiny.get_rect(), assets, theme, ["Q"], rules.WHITE, 2)
    check("слишком низкий ряд не рисуется вовсе", ink_box(tiny, theme) is None, failures,
          "ряд %d px" % tiny.get_height())

    pair = pygame.Surface((600, height * 2 + 8))
    pair.fill(theme.background)
    pair.blit(wide, (0, 0))
    pair.blit(narrow, (0, height + 8))
    pygame.image.save(pair, str(OUT / "взятые-ряд-пешек.png"))


def main() -> int:
    pygame.init()
    failures: list = []
    rules_flow(failures)
    game_flow(failures)
    drawing_flow(failures)
    layout_flow(failures)
    compact_flow(failures)
    print("итог:", "OK — ряды взятых фигур и перевес в пешках работают"
          if not failures else "провалило проверок: %d" % len(failures))
    pygame.quit()
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
