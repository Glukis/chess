# -*- coding: utf-8 -*-
"""проверка-интерфейса.py — служебная проверка интерфейса без окна (SDL dummy).

Прогоняет типовые сценарии: ход пешки, ответ Stockfish, отмена, переходы по
истории, режим расстановки (палитра, перетаскивание, FEN, зеркало, проверка
нелегальности) и сохраняет кадры в эту же папку «Проверки».

Запуск:  cd chess-py; py -X utf8 Проверки\проверка-интерфейса.py
"""

from __future__ import annotations

import json
import os
import pathlib
import sys
import time

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

import pygame  # noqa: E402

import gui  # noqa: E402
import rules  # noqa: E402

OUT = pathlib.Path(__file__).resolve().parent
OUT.mkdir(exist_ok=True)

log: list[str] = []


def step(title: str) -> None:
    log.append("--- " + title)
    print("--- " + title)


def render(app: gui.App, name: str) -> None:
    app.update()
    app.draw()
    pygame.image.save(app.screen, str(OUT / name))
    log.append("кадр: " + name)
    print("кадр: " + name)


def click(app: gui.App, sq: int, button: int = 1) -> None:
    view = app.board_view()
    pixel = view.center_of(sq)
    app.on_mouse_down(pixel, button)
    app.on_mouse_up(pixel)


def drag(app: gui.App, from_sq: int, to_sq: int) -> None:
    view = app.board_view()
    app.on_mouse_down(view.center_of(from_sq), 1)
    app.on_mouse_up(view.center_of(to_sq))


def main() -> int:
    settings = dict(gui.DEFAULT_SETTINGS)
    settings["movetime_ms"] = 250
    settings["multipv"] = 2
    settings["threads"] = 12
    settings["hash_mb"] = 1024
    # проверка не должна трогать настоящие настройки пользователя
    gui.SETTINGS_FILE = OUT / "настройки-проверка.json"
    app = gui.App(settings)
    view = app.board_view()
    print("панель: x=%d ширина=%d, низ=%d из %d" % (app.panel.x, app.panel.width,
                                                    app.panel_bottom, gui.WINDOW_H))
    render(app, "gui-01-start.png")

    # --- человек ходит, движок отвечает --------------------------------
    step("ход e2-e4 мышью")
    click(app, rules.name_to_sq("e2"))
    log.append("выбрано: %s, целей: %d" % (app.selected, len(app.choices)))
    render(app, "gui-02-selected.png")
    click(app, rules.name_to_sq("e4"))
    log.append("после клика e4 ходов: %d (%s), view=%d" % (len(app.moves),
              " ".join(app.sans), app.view))
    render(app, "gui-03-after-e4.png")

    step("ожидание ответа Stockfish")
    deadline = time.monotonic() + 25.0
    while len(app.moves) < 2 and time.monotonic() < deadline:
        app.update()
        app.draw()
    log.append("ходов после ответа движка: %d (%s)" % (len(app.moves), " ".join(app.sans)))
    log.append("оценка белых: %s, мат: %s" % (app._last_eval_cp, app._last_eval_mate))
    render(app, "gui-04-engine-reply.png")

    step("анализ включён (Space)")
    app.toggle_analysis()
    deadline = time.monotonic() + 6.0
    while time.monotonic() < deadline:
        app.update()
    app.draw()
    if app.engine is not None:
        log.append("движок: %s, глубина %s, строк %d" % (app.engine.engine_name(),
                   app.engine.status.depth, len(app.engine.status.lines)))
        log.append("PV: " + " | ".join(app.engine.status.pv_texts[:2]))
    render(app, "gui-05-analysis.png")
    app.toggle_analysis()
    app.act("stop")

    step("подсказка движка")
    app.show_hint()
    deadline = time.monotonic() + 20.0
    while app.engine_task == "hint" and time.monotonic() < deadline:
        app.update()
    hint = tuple(rules.sq_name(s) for s in app.hint_squares)
    log.append("подсказка: " + str(hint))
    render(app, "gui-06-hint.png")

    step("отмена хода и переходы по истории")
    app.undo()
    log.append("после undo ходов: %d (%s)" % (len(app.moves), " ".join(app.sans)))
    app.jump(-1)
    app.jump(+1)
    log.append("view=%d из %d" % (app.view, len(app.positions)))
    render(app, "gui-07-history.png")
    app.jump(+1)
    app.undo(1)

    step("превращение пешки")
    app.set_position(rules.parse_fen("8/P7/8/8/8/8/8/k6K w - - 0 1"))
    click(app, rules.name_to_sq("a7"))
    click(app, rules.name_to_sq("a8"))
    log.append("диалог превращения: %s" % (app.promotion is not None))
    if app.promotion is not None:
        render(app, "gui-08-promotion.png")
        app.apply_move(app.promotion["options"][0])
        app.promotion = None
    log.append("после превращения FEN: " + app.live().fen())
    render(app, "gui-09-promoted.png")

    step("мат и результат")
    app.set_position(rules.parse_fen("6k1/5ppp/8/8/8/8/5PPP/R5K1 w - - 0 1"))
    click(app, rules.name_to_sq("a1"))
    click(app, rules.name_to_sq("a8"))
    log.append("результат: %r, сообщение: %s" % (app.live().game_result(), app.message[0]))
    render(app, "gui-10-mate.png")

    # --- режим расстановки --------------------------------------------
    step("режим расстановки")
    app.enter_edit()
    render(app, "gui-11-edit.png")
    app.act("brush:" + rules.piece_letter("Q", rules.BLACK))
    click(app, rules.name_to_sq("d5"))
    app.act("brush:" + rules.piece_letter("N", rules.WHITE))
    click(app, rules.name_to_sq("b4"))
    click(app, rules.name_to_sq("f4"))
    drag(app, rules.name_to_sq("d5"), rules.name_to_sq("d6"))
    app.edit_clear(rules.name_to_sq("g8"))
    log.append("FEN после правок: " + app.current_fen())
    log.append("блокирующих проблем: %s" % app.blocked)
    render(app, "gui-12-edit-pieces.png")

    step("инструменты: вставка, замена на месте, цвет, щётка, удаление")
    app.act("brush:" + rules.piece_letter("R", rules.WHITE))
    click(app, rules.name_to_sq("h6"))                    # ставим белую ладью на пустую клетку
    log.append("h6 после вставки: %r" % app.edit_board[rules.name_to_sq("h6")])
    app.act("brush:" + rules.piece_letter("B", rules.BLACK))
    click(app, rules.name_to_sq("h6"))                    # замена фигуры на месте одним кликом
    log.append("h6 после замены: %r" % app.edit_board[rules.name_to_sq("h6")])
    app.act("brush:" + gui.BRUSH_COLOR)
    click(app, rules.name_to_sq("h6"))                    # сменить цвет, не меняя род
    log.append("h6 после смены цвета: %r" % app.edit_board[rules.name_to_sq("h6")])
    app.act("brush:" + gui.BRUSH_PICK)
    click(app, rules.name_to_sq("h6"))                    # взять фигуру с клетки в щётку
    log.append("щётка после инструмента «щётка»: %r" % app.brush)
    click(app, rules.name_to_sq("a6"))                    # та же фигура в другом месте
    log.append("a6: %r" % app.edit_board[rules.name_to_sq("a6")])
    click(app, rules.name_to_sq("h6"), button=2)          # колесо/средняя кнопка — снова взять в щётку
    log.append("щётка: %r | сообщение: %s" % (app.brush, app.message[0]))
    app.on_key(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_b, mod=pygame.KMOD_SHIFT))
    log.append("щётка после Shift+B: %r" % app.brush)
    app.on_key(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_p, mod=0))
    log.append("щётка после P: %r" % app.brush)
    app.on_key(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_d, mod=0))
    log.append("щётка после D: %r" % app.brush)
    app.act("brush:" + gui.BRUSH_ERASE)
    click(app, rules.name_to_sq("a6"))                    # щётка «стереть» по клику
    log.append("a6 после стирания: %r" % app.edit_board[rules.name_to_sq("a6")])
    app.act("brush:" + rules.piece_letter("P", rules.WHITE))
    click(app, rules.name_to_sq("e5"))
    drag(app, rules.name_to_sq("e5"), rules.name_to_sq("e6"))   # перенос фигуры мышью
    log.append("e6 после переноса: %r | e5: %r" % (app.edit_board[rules.name_to_sq("e6")],
                                                   app.edit_board[rules.name_to_sq("e5")]))
    click(app, rules.name_to_sq("d6"), button=3)          # правый клик — убрать фигуру
    log.append("d6 после правого клика: %r" % app.edit_board[rules.name_to_sq("d6")])
    log.append("FEN после инструментов: " + app.current_fen())
    render(app, "gui-22-edit-tools.png")

    step("что видно под курсором: фигура, «стереть», «цвет»")
    view = app.board_view()
    pygame.mouse.set_pos(view.center_of(rules.name_to_sq("c3")))
    app.act("brush:" + rules.piece_letter("N", rules.BLACK))
    render(app, "gui-23-cursor-piece.png")
    app.act("brush:" + gui.BRUSH_ERASE)
    render(app, "gui-24-cursor-erase.png")
    app.act("brush:" + gui.BRUSH_COLOR)
    render(app, "gui-25-cursor-color.png")

    step("зеркальное отражение")
    app.edit_mirror()
    log.append("после зеркала: " + app.current_fen())
    render(app, "gui-13-edit-mirror.png")

    step("ввод FEN из поля")
    app.load_fen("8/2p5/3p4/KP5r/1R3p1k/8/4P1P1/8 w - - 0 1")
    log.append("FEN: " + app.current_fen() + " | проблемы: " + str(app.soft_problems))
    render(app, "gui-14-edit-fen.png")

    step("нелегальная позиция блокирует игру")
    app.load_fen("8/8/8/8/8/8/8/k7 b - - 0 1")
    log.append("blocked: " + str(app.blocked))
    app.act("edit_play")
    log.append("режим после попытки играть: %s" % app.mode)
    render(app, "gui-15-edit-illegal.png")

    step("расстановка и переход к игре")
    app.edit_clear_board()
    app.edit_set(rules.name_to_sq("e1"), rules.piece_letter("K", rules.WHITE))
    app.edit_set(rules.name_to_sq("e8"), rules.piece_letter("K", rules.BLACK))
    app.edit_set(rules.name_to_sq("a1"), rules.piece_letter("R", rules.WHITE))
    app.edit_set(rules.name_to_sq("h8"), rules.piece_letter("Q", rules.BLACK))
    app.edit_set(rules.name_to_sq("h2"), rules.piece_letter("P", rules.WHITE))
    app.edit_castling = set(rules.infer_castling(app.edit_position()))
    app._after_edit()
    log.append("расставлено: " + app.current_fen())
    render(app, "gui-16-edit-custom.png")
    app.act("edit_play")
    log.append("режим: %s | позиция: %s" % (app.mode, app.live().fen()))
    render(app, "gui-17-play-custom.png")

    step("ход движка по кнопке")
    app.act("engine_move")
    deadline = time.monotonic() + 20.0
    while app.engine_task and time.monotonic() < deadline:
        app.update()
    log.append("после хода движка: %s" % (" ".join(app.sans) or "нет хода"))
    render(app, "gui-18-engine-move.png")

    step("обе стороны у движка")
    app.set_position(rules.Position.starting())
    app.set_roles("engine", "engine")
    app.time_segment.selected = 0
    deadline = time.monotonic() + 25.0
    while len(app.moves) < 4 and time.monotonic() < deadline:
        app.update()
    app.draw()
    log.append("движок сыграл сам: %s" % (" ".join(app.sans)))
    render(app, "gui-19-engine-vs-engine.png")

    step("длинная партия: список ходов и окно истории")
    app.set_roles("human", "human")
    app.set_position(rules.Position.starting())
    for san in ("e4", "e5", "Nf3", "Nc6", "Bc4", "Bc5", "c3", "Nf6", "d3", "d6",
                "Be3", "a6", "a4", "Ba7", "Nbd2", "O-O"):
        position = app.live()
        try:
            move = position.parse_san(san)
        except ValueError:
            move = None
        if move is None:
            log.append("не удалось разыграть %s в %s" % (san, position.fen()))
            break
        app.apply_move(move)
    log.append("полуходов: %d | %s" % (len(app.sans), " ".join(app.sans)))
    log.append("низ панели: %d из %d" % (app.panel_bottom, gui.WINDOW_H))
    render(app, "gui-20-long-game.png")
    for _ in range(9):
        app.jump(-1)
    log.append("после 9 шагов назад: view=%d из %d, отмечен: %s"
               % (app.view, len(app.positions), app.sans[app.view - 1] if app.view else "-"))
    render(app, "gui-21-history-window.png")
    while app.view < len(app.positions) - 1:
        app.jump(+1)
    log.append("вернулись к текущей: view=%d fen=%s" % (app.view, app.shown().fen()))

    step("буфер обмена FEN")
    app.copy_to_clipboard(app.current_fen())
    log.append("сообщение: " + app.message[0])

    step("PGN")
    log.append("PGN: " + app.pgn_text().replace("\n", " | ")[:220])

    step("оценка не переворачивается при передаче хода")
    saved_roles = (app.role(rules.WHITE), app.role(rules.BLACK))
    if app.engine is not None and app.engine.alive:
        app.set_roles("engine", "human")   # человек за чёрных: движок сам не сходит
        app.analyzing = False
        app.engine_stop()
        app.set_position(rules.parse_fen("4k3/8/8/8/8/8/1P6/Q3K3 w - - 0 1"))
        app.analyzing = True
        app._start_analysis()                 # поиск от имени белых
        for _ in range(80):
            time.sleep(0.1)
            app.update()
            if app._last_eval_cp is not None or app._last_eval_mate is not None:
                break
        first = app._last_eval_cp
        log.append("ход белых: оценка %s, мат %s, относится к %s"
                   % (first, app._last_eval_mate, app._last_eval_fen))
        render(app, "gui-26-eval-white-to-move.png")

        app.analyzing = False
        app._stop_analysis_search()
        app.apply_move(app.live().resolve("a1a8"), by_engine=True)
        for _ in range(12):
            app.update()                      # хвост info от завершившегося поиска
        after_tail = app._last_eval_cp
        log.append("сразу после хода 1.Qa8+: оценка %s, мат %s, относится к %s"
                   % (after_tail, app._last_eval_mate, app._last_eval_fen))
        render(app, "gui-27-eval-after-move.png")

        app.analyzing = True
        app._start_analysis()                 # тот же перевес, но поиск от имени чёрных
        for _ in range(80):
            time.sleep(0.1)
            app.update()
            if app._last_eval_fen == app.live().fen() and (
                    app._last_eval_cp is not None or app._last_eval_mate is not None):
                break
        second = app._last_eval_cp
        log.append("ход чёрных: оценка %s, мат %s, относится к %s"
                   % (second, app._last_eval_mate, app._last_eval_fen))
        log.append("знак сохранился (перевес белых в обоих поисках): %s"
                   % (first is not None and second is not None and first * second > 0))
        render(app, "gui-28-eval-black-to-move.png")
        app.analyzing = False
        app._stop_analysis_search()
    else:
        log.append("движок недоступен — шаг пропущен")
    app.set_roles(*saved_roles)

    step("ресурсы движка: переключатели потоков и таблиц")
    saved_threads = int(app.settings["threads"])
    saved_hash = int(app.settings["hash_mb"])
    log.append("было: потоки %d, таблицы %d МБ" % (saved_threads, saved_hash))
    log.append("варианты потоков: " + ", ".join(label for _, label in app.threads_segment.options))
    log.append("варианты таблиц: " + ", ".join(label for _, label in app.hash_segment.options))

    def click_segment(widget, value: str) -> None:
        """Клик по нужному делению переключателя — как это делает мышью человек."""
        index = next(i for i, (key, _) in enumerate(widget.options) if key == value)
        part = widget._part_rect(index)
        app.on_mouse_down((part.centerx, part.centery), 1)
        app.update()

    def settings_file() -> dict:
        return json.loads(gui.SETTINGS_FILE.read_text(encoding="utf-8"))

    click_segment(app.threads_segment, "8")
    click_segment(app.hash_segment, "2048")
    live = settings_file()
    log.append("после кликов мышью: в окне потоки %s, таблицы %s МБ; у движка %s / %s; в файле %s / %s"
               % (app.settings["threads"], app.settings["hash_mb"],
                  app.engine.threads if app.engine is not None else "-",
                  app.engine.hash_mb if app.engine is not None else "-",
                  live.get("threads"), live.get("hash_mb")))
    render(app, "gui-29-resources.png")

    click_segment(app.threads_segment, str(saved_threads))
    click_segment(app.hash_segment, str(saved_hash))
    back = settings_file()
    log.append("вернули как было: в файле потоки %s, таблицы %s МБ"
               % (back.get("threads"), back.get("hash_mb")))
    # к обычному раскладу возвращаемся и после автоматического шага в настройках
    app.set_roles("human", "engine")

    if app.engine is not None:
        log.append("движок tail: " + " | ".join(app.engine.tail_log(4)))
    app.shutdown()

    (OUT / "gui-snapshot.log").write_text("\n".join(log), encoding="utf-8")
    print("\n".join(log))
    return 0


if __name__ == "__main__":
    try:
        code = main()
    finally:
        (OUT / "gui-snapshot.log").write_text("\n".join(log), encoding="utf-8")
    raise SystemExit(code)
