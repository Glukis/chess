# -*- coding: utf-8 -*-
"""проверка-этюдов.py — список этюдов в окне, выбор этюда и сверка с решением.

Что проверяется:
  * кнопка «Этюды…» есть в панели в обоих режимах и открывает список поверх доски;
  * список фильтруется словом и переключателем типа, листается колесом и клавишами;
  * выбор этюда в игре даёт партию из позиции этюда и нужную сторону человеку;
  * партия по решению этюда распознаётся как решённая, отклонение — как отклонение;
  * «ход этюда» подсвечивает клетки, «решение этюда» показывается поверх доски;
  * в расстановке этюд загружается в редактор;
  * выбор этюда мышью: второй нажим двойного клика не ставит щётку на клетку под
    курсором, а следующий нажим работает как обычный клик по доске;
  * прокрутка колесом не трогает ни поле, ни список: нажатия кнопок 4/5, которыми
    Windows дописывает каждый щелчок колеса, окно кликами не считает;
  * стрелка вниз в игре отменяет ход, как `U`, но в открытом списке и при наборе
    в поле FEN до партии не доходит;
  * панель после всех новых строк не вылезает за край окна.

Запуск:  cd chess-py; py -X utf8 Проверки\проверка-этюдов.py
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
import studies  # noqa: E402

OUT = pathlib.Path(__file__).resolve().parent


def fresh_app(cell: int = 72) -> gui.App:
    settings = dict(gui.DEFAULT_SETTINGS)
    settings.update({"cell": cell, "movetime_ms": 250, "threads": 2, "hash_mb": 64,
                     "level": "club", "control": "white"})
    gui.SETTINGS_FILE = OUT / "настройки-проверка.json"
    return gui.App(settings)


def ticks(app: gui.App, seconds: float) -> None:
    """Прокрутить окно столько-то секунд, как оно работает на самом деле."""
    end = pygame.time.get_ticks() + int(seconds * 1000)
    while pygame.time.get_ticks() < end:
        pygame.event.pump()
        app.update()
        pygame.time.wait(25)


def shot(app: gui.App, name: str) -> None:
    app.update()
    app.draw()
    pygame.image.save(app.screen, str(OUT / name))


def key(app: gui.App, code: int, unicode: str = "", mod: int = 0) -> None:
    app.on_key(pygame.event.Event(pygame.KEYDOWN, key=code, unicode=unicode, mod=mod))


def check(label: str, ok: bool, failures: list[str], note: str = "") -> None:
    print("%-52s %s %s" % (label, "ok" if ok else "ОШИБКА", note))
    if not ok:
        failures.append(label + (" — " + note if note else ""))


def play_line(app: gui.App, study: studies.Study) -> None:
    """Сыграть основную линию этюда обоими сторонами (человек за обеих)."""
    for san in study.sans:
        position = app.live()
        move = position.parse_san(san)
        app.apply_move(move)
        ticks(app, 0.05)


def main() -> int:
    failures: list[str] = []
    app = fresh_app(72)

    # --- кнопка и открытие списка -------------------------------------
    open_buttons = [b for b in app.buttons if b.action == "study_open"]
    check("кнопка «Этюды…» в панели игры", len(open_buttons) == 1, failures,
          "ширина %d из %d" % (open_buttons[0].rect.width, app.panel.width))
    check("панель игры умещается", app.panel_bottom <= gui.WINDOW_H - gui.MARGIN, failures,
          "низ %d при %d" % (app.panel_bottom, gui.WINDOW_H - gui.MARGIN))

    app.act("study_open")
    parts = app.study_parts()
    check("список открыт", app.study_open, failures, app.message[0])
    check("база загрузилась", len(app.study_items) > 1000, failures,
          "%d этюдов" % len(app.study_items))
    check("строк на странице достаточно", parts["row_count"] >= 12, failures,
          "%d строк по %d px" % (parts["row_count"], parts["row_height"]))
    check("список не выходит за рамку доски",
          parts["rows"].bottom <= parts["frame"].bottom - 20
          and parts["rows"].right <= parts["frame"].right - 12, failures,
          "строки %d..%d при рамке %d..%d" % (parts["rows"].top, parts["rows"].bottom,
                                              parts["frame"].top, parts["frame"].bottom))
    ticks(app, 0.2)
    shot(app, "этюды-список.png")

    # --- поиск и фильтр типа -------------------------------------------
    app.study_field.set_value("Pervakov")
    app._study_refresh()
    found = app.study_items
    check("поиск по автору работает", 0 < len(found) < 200, failures,
          "%d этюдов со словом «Pervakov»" % len(found))
    check("в выдаче только найденные", all("pervakov" in s.search_text() for s in found),
          failures)
    shot(app, "этюды-поиск.png")

    app.study_wish.set_value("light")
    app._study_refresh()
    easy = app.study_items
    check("фильтр «попроще» оставляет лёгкие",
          easy and all(s.pieces <= studies.LIGHT_PIECES for s in easy), failures,
          "%d этюдов, максимум %d фигур" % (len(easy), max(s.pieces for s in easy)))

    app.study_wish.set_value("draw")
    app._study_refresh()
    check("фильтр «ничья» оставляет только ничейные",
          app.study_items and all(s.result == "1/2-1/2" for s in app.study_items), failures,
          "%d этюдов" % len(app.study_items))

    # --- страницы -------------------------------------------------------
    app.study_wish.set_value("any")
    app.study_field.set_value("")
    app._study_refresh()
    app.study_page_step(1)
    check("колесо/кнопки листают вперёд", app.study_first > 0, failures,
          "первый индекс %d, курсор %d" % (app.study_first, app.study_cursor))
    key(app, pygame.K_PAGEUP)
    check("PageUp возвращает на первую страницу", app.study_first == 0, failures,
          "первый индекс %d" % app.study_first)
    key(app, pygame.K_DOWN)
    check("стрелка вниз сдвигает выбор", app.study_cursor == 1, failures,
          "курсор %d" % app.study_cursor)

    # --- выбор этюда в игре --------------------------------------------
    study = app.study_items[0]
    pixel = app.study_rows[0][0].center
    app.study_mouse_down(pixel)
    check("клик по строке берёт этюд", (not app.study_open) and app.active_study is study,
          failures, study.card())
    check("партия началась из позиции этюда", app.live().fen() == study.fen, failures,
          app.live().fen())
    check("человеку отдали решающую сторону",
          app.role(rules.WHITE if study.solver_white else rules.BLACK) == "human" and
          app.role(rules.BLACK if study.solver_white else rules.WHITE) == "engine",
          failures, str(app.roles))
    study_buttons = [b for b in app.buttons if b.action.startswith("study_")
                     and b.action != "study_open"]
    check("появились кнопки этюда", len(study_buttons) == 3, failures,
          ", ".join(b.label for b in study_buttons))
    check("панель игры со строкой этюда умещается",
          app.panel_bottom <= gui.WINDOW_H - gui.MARGIN, failures,
          "низ %d при %d" % (app.panel_bottom, gui.WINDOW_H - gui.MARGIN))
    shot(app, "этюд-взят.png")

    # --- ход этюда по кнопке -------------------------------------------
    app.act("study_hint")
    move = studies.expected_move(study, app.sans)
    check("подсветка хода этюда совпадает с решением",
          app.hint_squares == (move.from_, move.to), failures,
          "%s → %s: %s" % (move.from_, move.to, app.message[0]))
    shot(app, "этюд-ход-подсвечен.png")

    # --- решение поверх доски -------------------------------------------
    app.act("study_line")
    check("решение показано поверх доски", app.study_line_open, failures, app.message[0])
    shot(app, "этюд-решение.png")
    key(app, pygame.K_ESCAPE)
    check("Esc прячет решение", not app.study_line_open, failures)

    # --- сыграть решение целиком ----------------------------------------
    app.set_roles("human", "human")
    play_line(app, study)
    ticks(app, 0.3)
    match = app.study_match
    check("своё решение распознано", match is not None and match.solved, failures,
          match.phrase() if match else "нет сверки")
    check("в строке панели есть сообщение о решении",
          "решено целиком" in app.study_note, failures, app.study_note)
    check("клавиша «снятия» этюда не ломает партию", len(app.sans) == study.plies, failures,
          "%d полуходов сыграно" % len(app.sans))
    shot(app, "этюд-решено.png")

    # --- стрелка вниз: отмена хода и всё, что её охраняет -----------------
    #: в игре без открытых списков и полей ↓ отменяет по полуходу, как `U`;
    #: пока идёт набор в поле FEN, ↓ до игры не доходит
    plied = len(app.sans)
    app.fen_field.active = True
    key(app, pygame.K_DOWN)
    check("↓ при наборе в поле FEN ход не отменяет",
          len(app.sans) == plied and app.fen_field.active, failures,
          "%d полуходов, поле активно %s" % (len(app.sans), app.fen_field.active))
    app.fen_field.active = False
    key(app, pygame.K_DOWN)
    check("↓ вне поля отменяет последний полуход", len(app.sans) == plied - 1, failures,
          "%d из %d" % (len(app.sans), plied))
    key(app, pygame.K_u)
    check("U отменяет по-прежнему", len(app.sans) == plied - 2, failures,
          "%d из %d" % (len(app.sans), plied))

    # --- отклонение от решения ------------------------------------------
    app.act("study_off")
    check("этюд снят", app.active_study is None and app.study_note == "", failures)
    plain_buttons = [b for b in app.buttons if b.action.startswith("study_")
                     and b.action != "study_open"]
    check("кнопки этюда исчезли после снятия", not plain_buttons, failures)

    app.act("study_open")
    app.study_wish.set_value("win")
    app._study_refresh()
    #: пока список открыт, ↓ принадлежит списку: двигает выбор и не трогает партию
    plied_before = len(app.sans)
    key(app, pygame.K_DOWN)
    check("↓ в открытом списке этюдов ход не отменяет",
          app.study_open and app.study_cursor == 1 and len(app.sans) == plied_before,
          failures, "курсор %d, полуходов %d из %d" % (app.study_cursor, len(app.sans),
                                                       plied_before))
    second = app.study_items[5]
    app.choose_study(second)
    app.set_roles("human", "human")
    first = second.sans[0]
    position = app.live()
    wanted = first.strip("+#")
    aside = [m for m in position.legal_moves() if position.san(m).strip("+#") != wanted]
    app.apply_move(aside[0])
    ticks(app, 0.3)
    match = app.study_match
    check("отклонение от решения замечено", match is not None and match.diverged, failures,
          match.phrase() if match else "нет сверки")
    shot(app, "этюд-свернули.png")
    app.act("study_off")

    # --- расстановка: этюд в редактор ------------------------------------
    app.act("mode_edit")
    app.act("study_open")
    parts = app.study_parts()
    check("в расстановке список тоже открывается", app.study_open, failures)
    check("в расстановке список не залезает на панель",
          parts["frame"].right < app.panel.x, failures,
          "рамка %d при панели x=%d" % (parts["frame"].right, app.panel.x))
    check("в расстановке есть место под строки", parts["row_count"] >= 8, failures,
          "%d строк" % parts["row_count"])
    ticks(app, 0.2)
    shot(app, "этюды-расстановка.png")
    third = studies.next_study(app.study_pool or [], None)
    app.choose_study(third)
    check("этюд загружен в редактор", app.current_fen() == third.fen, failures,
          app.current_fen())
    check("щётка не сломалась при загрузке этюда", bool(app.brush), failures, app.brush)
    check("панель расстановки умещается", app.panel_bottom <= gui.WINDOW_H - gui.MARGIN,
          failures, "низ %d при %d" % (app.panel_bottom, gui.WINDOW_H - gui.MARGIN))
    shot(app, "этюд-в-расстановке.png")

    # --- выбор этюда мышью: двойной клик не должен бить по расстановке ------
    app.act("study_open")
    view = app.board_view()
    # строка, под которой у будущего этюда клетка пустая: тогда третий клик
    # обязан оставить ровно один след — щётку
    rect, index = next((r, i) for r, i in app.study_rows
                       if view.square_at(r.center) is not None
                       and not rules.parse_fen(app.study_items[i].fen).board[
                           view.square_at(r.center)])
    item = app.study_items[index]
    pixel = rect.center
    app.on_mouse_down(pixel, 1)
    app.on_mouse_up(pixel)
    ticks(app, 0.1)
    check("клик мышью по строке берёт этюд в редактор",
          app.active_study is item and app.current_fen() == item.fen, failures,
          app.current_fen())
    board_after_study = app.current_fen()
    app.on_mouse_down(pixel, 1)     # второй нажим двойного нажатия — то же самое место
    app.on_mouse_up(pixel)
    ticks(app, 0.1)
    check("второй клик двойного нажатия не ставит щётку на доску",
          app.current_fen() == board_after_study, failures,
          "%s при %s" % (app.current_fen(), board_after_study))
    shot(app, "этюд-двойной-клик.png")
    app.on_mouse_down(pixel, 1)     # третий нажим — обычный клик по полю, он работает
    app.on_mouse_up(pixel)
    ticks(app, 0.1)
    ref = rules.parse_fen(board_after_study).board
    moved = [(sq, letter) for sq, letter in enumerate(app.edit_board)
             if (letter or ".") != (ref[sq] or ".")]
    check("следующий клик по тому же месту работает как обычный",
          len(moved) == 1 and moved[0][1] == app.brush, failures,
          "%s щёткой %s" % (["%s→%s" % (rules.FILES[rules.file_of(s)] +
                                         rules.RANKS[rules.rank_of(s)], l)
                             for s, l in moved], app.brush))
    #: Windows дописывает к каждому щелчку колеса нажатия кнопки 4 или 5 точно под
    #: курсором — окно не должно видеть из прокрутки клики ни на поле, ни в списке
    snapshot = list(app.edit_board)
    empty_sq = next(sq for sq in range(64) if not (snapshot[sq] or ""))
    wheel_spot = app.board_view().center_of(empty_sq)
    for wheel_button in (4, 5):
        app.on_mouse_down(wheel_spot, wheel_button)
        app.on_mouse_up(wheel_spot, wheel_button)
    ticks(app, 0.1)
    check("прокрутка колеса над полем не ставит фигуры", list(app.edit_board) == snapshot,
          failures, app.current_fen())
    app.act("study_open")
    first_page = app.study_first
    row_spot = app.study_rows[0][0].center
    app.on_mouse_down(row_spot, 4)      # колёсное «нажатие» поверх первой строки
    app.on_mouse_up(row_spot, 4)
    app.study_page_step(1)              # и настоящий отклик события MOUSEWHEEL
    ticks(app, 0.1)
    check("колесо над списком листает, не закрывая его и не беря этюд",
          app.study_open and app.study_first != first_page and app.active_study is item,
          failures, "страница %d, этюд %s" % (app.study_first,
                                              app.active_study is item))
    app.act("study_open")               # закрыть список (повторное «Этюды…»)
    app.choose_study(third)         # возвращаем редактор к этюду для сценария ниже

    # --- переход из расстановки в игру по решению ------------------------
    app.act("edit_play")
    check("из расстановки играется тот же этюд", app.active_study is third, failures,
          app.message[0])
    app.set_roles("human", "human")
    play_line(app, third)
    ticks(app, 0.3)
    check("решение из расстановки тоже сверяется",
          app.study_match is not None and app.study_match.solved, failures,
          app.study_match.phrase() if app.study_match else "")

    # --- маленькая доска: список не должен залезать за край --------------
    small = fresh_app(60)
    small.act("study_open")
    parts = small.study_parts()
    check("на клетке 60 список умещается в рамку доски",
          parts["rows"].bottom <= parts["frame"].bottom - 20 and parts["row_count"] >= 8,
          failures, "%d строк, низ %d при рамке %d" % (parts["row_count"], parts["rows"].bottom,
                                                       parts["frame"].bottom))
    shot(small, "этюды-клетка-60.png")
    small.act("study_off") if small.active_study else None
    small.running = False

    # --- отключение базы не должно ронять окно ---------------------------
    broken = fresh_app(72)
    broken.study_pool = []
    broken.study_error = "проверка"
    broken.act("study_open")
    check("пустая база не открывает пустое окно", (not broken.study_open)
          and broken.message[1] == "warn", failures, broken.message[0])
    broken.running = False

    app.running = False
    app.shutdown()
    print()
    if failures:
        print("итог: провалено проверок: %d" % len(failures))
        for item in failures:
            print("  - " + item)
        return 1
    print("итог: OK — этюды в окне работают")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
