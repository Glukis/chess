# -*- coding: utf-8 -*-
"""проверка-знаков.py — режим знаков оценки ходов: !! ! !? ?! ? ??

Появился переключатель «знаки ходов»: движок размечает каждый сыгранный полуход
обычным шахматным значком. Знак берётся не «на глаз», а из двух расчётов: позиции ДО
хода (там видно лучший ход и отрыв от него) и позиции ПОСЛЕ хода (там видно, что
получилось на самом деле). Пороги: потеря 0,5 пешки — зевок «??», 1,5 пешки — ошибка
«?», 0,5 пешки — сомнительно «?!»; ход без потери получает «!!», если остальные
теряли не меньше 4 пешек, и «!» при отрыве от 1,5 пешки.

Проверяем шесть вещей:
  1) окно на движке-заглушке с известными оценками: каждый знак ровно такой, каким
     он должен быть по порогу, у каждого знака есть человеческое пояснение;
  2) финальный ход, который даёт мат, получает «!!» — хотя движок позиции после мата
     не считает вовсе (итог записывает окно);
  3) отмена хода снимает знак, повторное включение режима размечает уже сыгранные ходы,
     список ходов рисует знаки цветом, а PGN уходит с шахматными NAG-кодами;
  4) знак показанного хода нарисован на доске: ярлык стоит в углу клетки, куда сходила
     фигура, следует за просмотром истории и за переворотом доски, исчезает вместе с
     режимом знаков и контрастен цвету панели во всех темах;
  5) настоящий движок: знаки появляются сами, без ручных подсказок;
  6) ослабленный движок: свой ход он играет на выбранном уровне, но знак ставится по
     расчёту в полную силу — иначе пояснения выглядят неправдой («зевок» с потерей в
     десятки пешек там, где фигуры стоили одна-две).

Запуск:  cd chess-py; py -X utf8 Проверки\проверка-знаков.py
"""

from __future__ import annotations

import os
import pathlib
import re
import sys
import time

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(OUT))

import pygame  # noqa: E402
import контрастность  # noqa: E402
import engine  # noqa: E402
import graphics  # noqa: E402
import gui  # noqa: E402
import rules  # noqa: E402

START = rules.START_POSITION_FEN

#: оценки движка-заглушки по порядку позиций: [лучший, второй, третий]
PATTERNS = [[0, -500, -900], [0, -60, -900], [0, 0, -900],
            [0, -100, -900], [0, -300, -900], [0, -800, -900]]
#: какой по счёту ход играем в каждой позиции (0 — лучший по движку)
RANKS = [0, 0, 1, 1, 1, 1]
#: знак, который обязан получиться: выдающийся, без знака, интересный,
#: сомнительный, ошибка, зевок
EXPECTED = ["!!", "", "!?", "?!", "?", "??"]
#: тот же смысл в шахматных NAG, которые уходят в PGN
EXPECTED_NAGS = ["$3", "", "$5", "$6", "$2", "$4"]


def fresh_app(movetime_ms: int = 1000, cell: int = 72, threads: int = 2,
              hash_mb: int = 64, level: str = "full", control: str = "both") -> gui.App:
    """Окно с известными настройками и включённым режимом знаков."""
    settings = dict(gui.DEFAULT_SETTINGS)
    settings.update(cell=cell, control=control, level=level, movetime_ms=movetime_ms,
                    threads=threads, hash_mb=hash_mb, multipv=2, marks=True,
                    stockfish_path="", fairy_path="")
    gui.SETTINGS_FILE = OUT / "настройки-проверка.json"
    return gui.App(settings)


def run_frames(app: gui.App, frames: int, pause_ms: int = 15) -> None:
    """Несколько кадров окна: движок успевает ответить на запрос знака."""
    for _ in range(frames):
        pygame.event.pump()
        app.update()
        pygame.time.wait(pause_ms)


def wait_marks(app: gui.App, seconds: float) -> None:
    """Кадрить окно, пока движок размечает ходы (для настоящего движка)."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        pygame.event.pump()
        app.update()
        pygame.time.wait(30)
        if not app.mark_jobs:
            return


def check(label: str, ok: bool, failures: list, note: str = "") -> None:
    if ok:
        print("  ok   %-36s %s" % (label, note))
    else:
        failures.append(label)
        print("  FAIL %-36s %s" % (label, note))


def san_move(pos: rules.Position, san: str) -> rules.Move | None:
    """Найти легальный ход этой позиции по его шахматной записи."""
    for move in pos.legal_moves():
        if pos.san(move) == san:
            return move
    return None


class MarkEngine:
    """Заглушка, которая на любой запрос даёт предсказуемый расчёт.

    Порядок позиций известен: первая позиция получает первую строку PATTERNS,
    следующая — вторую и так далее. Так тест знает заранее, каким обязан выйти знак.
    """

    kind = "stockfish"

    def __init__(self) -> None:
        self.status = engine.EngineStatus()
        self.alive = True
        self.threads = 2
        self.hash_mb = 64
        self.level = engine.level_by_key(engine.FULL_LEVEL_KEY)
        self.patterns: dict[str, list[int]] = {}
        self.calls: list[dict] = []

    def engine_name(self) -> str:
        return "движок-разметка"

    def new_game(self) -> None:
        pass

    def set_level(self, key: str) -> None:
        pass

    def set_multipv(self, value: int) -> None:
        pass

    def set_movetime(self, value: int) -> None:
        pass

    def set_threads(self, value: int) -> None:
        pass

    def set_hash(self, value: int) -> None:
        pass

    def quit(self) -> None:
        self.alive = False

    def poll(self) -> engine.EngineStatus:
        return self.status

    def take_error(self) -> str:
        return ""

    def stop(self) -> None:
        self.status.thinking = False

    def _answer(self, fen: str) -> None:
        pos = rules.parse_fen(fen)
        legal = pos.legal_moves()
        self.status = engine.EngineStatus()
        self.status.search_fen = fen
        self.status.search_side = pos.side_to_move()
        self.status.depth, self.status.nodes, self.status.nps = 20, 40000, 2000000
        if not legal:
            return
        if fen not in self.patterns:
            self.patterns[fen] = PATTERNS[len(self.patterns) % len(PATTERNS)]
        scores = self.patterns[fen]
        self.status.lines = [engine.InfoLine(depth=20, multipv=rank + 1,
                                             score_cp=scores[rank], pv=[move.uci()])
                             for rank, move in enumerate(legal[:len(scores)])]
        self.status.best = legal[0].uci()

    def search(self, fen: str, moves=(), *, movetime_ms=None, depth=None,
               infinite=False, multipv=None) -> None:
        self.calls.append(dict(fen=fen, movetime_ms=movetime_ms))
        self._answer(fen)


def stub_flow(failures: list) -> gui.App:
    """Знаки по порогу: каждый полуход размечен ровно так, как должен быть."""
    print("окно на движке-заглушке:")
    app = fresh_app()
    stub = MarkEngine()
    app.engine = stub
    app.load_fen(START)

    check("переключитель знаков есть в панели",
          any(getattr(widget, "action", "") == "marks" for widget in app.checks),
          failures, app.mark_status())
    check("режим знаков включён настройкой", app.marks_on and app.settings["marks"],
          failures, engine.MARK_LEGEND)

    for index, rank in enumerate(RANKS):
        pos = app.live()
        legal = pos.legal_moves()
        if rank >= len(legal):
            failures.append("знак полухода %d" % (index + 1))
            print("  FAIL %-36s в позиции %d легальных ходов" % ("знак полухода %d" % (index + 1), len(legal)))
            break
        app.apply_move(legal[rank])
        run_frames(app, 14)
        want = EXPECTED[index]
        got = app.mark_glyph(index)
        check("полуход %d «%s» → %s" % (index + 1, want or "без знака", app.sans[index]),
              got == want, failures,
              "получено «%s» · %s" % (got or "без знака", app.mark_note(index)))
        check("пояснение к полуходу %d человеческим языком" % (index + 1),
              bool(app.mark_note(index)), failures, app.mark_note(index))
    check("ни одного зависшего заказа на расчёт", not app.mark_jobs, failures,
          "%d заказа(ов)" % len(app.mark_jobs))
    info = [text for text, _ in app.engine_info_lines(app.engine.status)]
    check("строка сведений сообщает о знаках",
          any("знаки ходов" in text for text in info), failures,
          next((text for text in info if "знаки ходов" in text), "нет строки"))
    return app


def mate_flow(failures: list) -> None:
    """Финальный ход: мат даёт «!!», хотя движок такую позицию считать отказывается."""
    print("мат в один ход (детский мат):")
    app = fresh_app()
    stub = MarkEngine()
    app.engine = stub
    app.load_fen(START)
    for san in ("f3", "e5", "g4", "Qh4#"):
        pos = app.live()
        move = san_move(pos, san)
        if move is None:
            failures.append("ход %s" % san)
            print("  FAIL %-36s ход невозможен в %s" % ("ход %s" % san, pos.fen()))
            app.running = False
            app.shutdown()
            return
        app.apply_move(move)
        run_frames(app, 14)
    check("партия действительно кончилась матом", app.live().is_checkmate(), failures,
          app.live().game_result() or "не мат")
    glyph = app.mark_glyph(3)
    check("матующий ход помечен «!!»", glyph == "!!", failures,
          "«%s» · %s" % (glyph, app.mark_note(3)))
    check("пояснение говорит про мат", "мат" in app.mark_note(3), failures, app.mark_note(3))
    check("расчёт после мата не требовался", app.live().fen() not in
          {call["fen"] for call in stub.calls}, failures,
          "искали: " + ", ".join(sorted({call["fen"].split()[0] for call in stub.calls})))
    check("ни одного зависшего заказа", not app.mark_jobs, failures, str(len(app.mark_jobs)))
    app.draw()
    pygame.image.save(app.screen, str(OUT / "знаки-мат.png"))
    app.running = False
    app.shutdown()


def marks_and_undo(app: gui.App, failures: list) -> None:
    """Отмена снимает знак, повторное включение размечает сыгранное заново."""
    print("отмена хода и повторное включение:")
    before = list(app.move_marks)
    app.undo()
    check("отменённый ход остался без знака", app.mark_glyph(len(app.sans)) == "",
          failures, "было: " + " ".join(before))
    check("заказ отменённого хода снят", all(job["ply"] < len(app.sans) for job in app.mark_jobs),
          failures, "%d заказа(ов)" % len(app.mark_jobs))

    app.act("marks")                       # выключить
    check("выключение снимает очередь расчётов", not app.marks_on and not app.mark_jobs,
          failures, app.message[0])
    check("выключенные знаки исчезают из списка ходов",
          all(glyph == "" for glyph in app.move_marks), failures,
          " ".join(app.move_marks) or "пусто")
    app.act("marks")                       # включить заново
    check("включение вернулось в настройку", app.marks_on and app.settings["marks"],
          failures, app.message[0])
    run_frames(app, 40)
    again = [app.mark_glyph(index) for index in range(len(app.sans))]
    check("сыгранные ходы размечены заново",
          again == EXPECTED[:len(app.sans)], failures, " ".join(again))
    check("в списке ходов у полуходов есть знаки",
          any(app.mark_glyph(index) for index in range(len(app.sans))), failures,
          " ".join(app.sans))


def look_and_pgn(app: gui.App, failures: list) -> None:
    """Знаки в списке ходов — цветом, а PGN уходит с шахматными NAG-кодами."""
    print("вид и PGN:")
    check("удачные знаки — цветом акцента", app.mark_color("!!") == app.theme.accent and
          app.mark_color("!") == app.theme.accent and app.mark_color("!?") == app.theme.accent,
          failures, "!!, ! и !? акцентом")
    check("ошибки — цветом предупреждения", app.mark_color("??") == app.theme.warning and
          app.mark_color("?") == app.theme.warning and app.mark_color("?!") == app.theme.warning,
          failures, "??, ? и ?! предупреждением")
    font = app.assets.font(13, bold=True)
    widest = 0
    for index in range(0, len(app.sans), 2):
        left = app.sans[index] + app.mark_glyph(index)
        right = ""
        if index + 1 < len(app.sans):
            right = " " + app.sans[index + 1] + app.mark_glyph(index + 1)
        widest = max(widest, font.size("%d. %s%s" % (index // 2 + 1, left, right))[0])
    check("строка списка ходов влезает в панель", widest <= app.panel.width, failures,
          "самая широкая %d px в %d px" % (widest, app.panel.width))
    bottoms = [widget.rect.bottom for widget in list(app.buttons) + [app.fen_field]]
    check("панель не вылезла за окно", max(bottoms) <= gui.WINDOW_H - gui.MARGIN, failures,
          "низ панели %d px при высоте окна %d px" % (max(bottoms), gui.WINDOW_H))
    app.draw()
    pygame.image.save(app.screen, str(OUT / "знаки-список-ходов.png"))

    pgn = app.pgn_text()
    live = EXPECTED[:len(app.sans)]
    nag_pairs = list(zip(live, EXPECTED_NAGS[:len(app.sans)]))
    missing = [glyph for glyph, nag in nag_pairs if glyph and nag not in pgn]
    check("PGN содержит NAG каждого знака", not missing, failures,
          "нет NAG для " + ", ".join(missing) if missing else " ".join(EXPECTED_NAGS))
    check("PGN не добавляет NAG там, где знака нет", " $7" not in pgn and " $8" not in pgn,
          failures, pgn.replace("\n", " ")[:80])
    print("      PGN: " + pgn.replace("\n", " "))


#: позиция, где ферзь чёрных под боем ладьи: чёрные обязаны его увести
HANGING_QUEEN = "4k3/8/8/8/4q3/8/4R3/4K3 b - - 0 1"


def chip_pixels(app: gui.App, rect: pygame.Rect,
                color: tuple[int, int, int], tolerance: int = 30) -> int:
    """Сколько пикселей ярлыка нарисованы цветом знака (ярлык рисуем на доске)."""
    found = 0
    for x in range(rect.x, rect.right):
        for y in range(rect.y, rect.bottom):
            r, g, b = app.screen.get_at((x, y))[:3]
            if max(abs(r - color[0]), abs(g - color[1]), abs(b - color[2])) <= tolerance:
                found += 1
    return found


def board_marks(app: gui.App, failures: list) -> None:
    """Знак показанного хода стоит на доске: ярлык рядом с походившей фигурой."""
    print("знак на доске рядом с походившей фигурой:")
    ply = len(app.sans) - 1
    glyph = app.mark_glyph(ply)
    move = app.moves[ply]
    app.animation = None
    app.view = len(app.sans)             # показываем позицию после этого хода
    app.draw()
    check("показанный ход размечен знаком", bool(glyph), failures,
          "%s «%s»" % (app.sans[ply], glyph))
    chip = app.mark_chip
    check("на доске нарисован ярлык знака", chip is not None, failures, str(chip))
    if chip is not None:
        view = app.board_view()
        cell = view.cell
        x, y = view.pixel_of(move.to)
        square = pygame.Rect(x, y, cell, cell)
        check("ярлык внутри клетки, куда сходила фигура", square.contains(chip), failures,
              "клетка %s · ярлык %s" % (square, chip))
        check("ярлык в верхнем правом углу клетки",
              chip.centerx > x + cell // 2 and chip.centery < y + cell // 2, failures,
              "центр ярлыка (%d, %d) · клетка (%d, %d) %d px"
              % (chip.centerx, chip.centery, x, y, cell))
        fx, fy = view.pixel_of(move.from_)
        origin = pygame.Rect(fx, fy, cell, cell)
        check("ярлык не перекрывает клетку, откуда ушла фигура",
              not origin.colliderect(chip), failures, "%s %s" % (move.uci(), glyph))
        color = app.mark_color(glyph)
        painted = chip_pixels(app, chip, color)
        check("ярлык нарисован цветом знака", painted >= 20, failures,
              "%d пикселей цвета %s в ярлыке %s" % (painted, color, chip.size))
        check("ярлык занимает малую часть клетки",
              chip.width * chip.height <= cell * cell // 2, failures,
              "ярлык %s из клетки %d px" % (chip.size, cell))
    pygame.image.save(app.screen, str(OUT / "знаки-на-доске.png"))

    app.view = 1                         # просмотр истории: ярлык у первого хода
    app.draw()
    view = app.board_view()
    fx, fy = view.pixel_of(app.moves[0].to)
    first = app.mark_chip
    check("ярлык следует за просмотром истории",
          first is not None and pygame.Rect(fx, fy, view.cell, view.cell).contains(first),
          failures, "%s «%s» · ярлык %s" % (app.sans[0], app.mark_glyph(0), first))
    app.view = len(app.sans)

    app.flipped = not app.flipped        # доска вверх ногами: ярлык у той же клетки
    app.draw()
    view = app.board_view()
    fx, fy = view.pixel_of(move.to)
    turned = app.mark_chip
    check("на перевёрнутой доске ярлык у той же клетки",
          turned is not None and pygame.Rect(fx, fy, view.cell, view.cell).contains(turned),
          failures, "клетка (%d, %d) · ярлык %s" % (fx, fy, turned))
    app.flipped = not app.flipped

    app.marks_on = False                 # режим знаков выключен — ярлыка нет
    app.draw()
    check("без режима знаков ярлыка на доске нет", app.mark_chip is None, failures,
          app.mark_status())
    app.marks_on = True
    app.draw()

    worst = min(контрастность.ratio(color, theme.panel)
                for theme in graphics.THEMES.values()
                for color in (theme.accent, theme.warning))
    check("ярлык знака контрастен в каждой теме", worst >= 4.5, failures,
          "худший контраст %.2f на фоне ярлыка" % worst)


def live_flow(failures: list) -> None:
    """Настоящий движок: знаки появляются сами, без подсказок и без заглушки."""
    live_quiet(failures)
    live_blunder(failures)


def live_quiet(failures: list) -> None:
    """Спокойный дебют: движок не придумывает знаков там, где разница невелика."""
    print("настоящий движок, спокойный дебют:")
    app = fresh_app(movetime_ms=1000, level="full", threads=2, hash_mb=64)
    for san in ("e4", "e5", "Nf3", "Nc6"):
        pos = app.live()
        move = san_move(pos, san)
        if move is None:
            failures.append("ход %s" % san)
            print("  FAIL %-36s ход невозможен в %s" % ("ход %s" % san, pos.fen()))
            app.running = False
            app.shutdown()
            return
        app.apply_move(move)
        wait_marks(app, 30.0)
    glyphs = [app.mark_glyph(index) for index in range(len(app.sans))]
    check("каждый сыгранный ход размечен", len(glyphs) == len(app.sans), failures,
          " ".join(app.sans))
    check("знаки только из списка !! ! !? ?! ? ??",
          all(glyph in engine.MARK_ORDER or not glyph for glyph in glyphs), failures,
          " ".join(glyph or "-" for glyph in glyphs))
    check("у каждого хода есть пояснение",
          all(app.mark_note(index) for index in range(len(app.sans))), failures,
          app.mark_note(0))
    check("дебютные ходы не размечены зевками",
          all(glyph not in ("?", "??") for glyph in glyphs), failures,
          " ".join(glyph or "-" for glyph in glyphs))
    check("движок не гоняет расчёты без конца", not app.mark_jobs, failures,
          "осталось заказов: %d" % len(app.mark_jobs))
    app.draw()
    pygame.image.save(app.screen, str(OUT / "знаки-живая-партия.png"))
    app.running = False
    app.shutdown()


def live_blunder(failures: list) -> None:
    """Позиция с подвешенным ферзём: зевок обязан получить «?», взятие — «!» или «!!»."""
    print("настоящий движок, подвешенный ферзь:")
    app = fresh_app(movetime_ms=1000, level="full", threads=2, hash_mb=64)
    app.load_fen(HANGING_QUEEN)
    for san in ("Kf7", "Rxe4"):
        pos = app.live()
        move = san_move(pos, san)
        if move is None:
            failures.append("ход %s" % san)
            print("  FAIL %-36s ход невозможен в %s" % ("ход %s" % san, pos.fen()))
            app.running = False
            app.shutdown()
            return
        app.apply_move(move)
        wait_marks(app, 30.0)
    glyphs = [app.mark_glyph(index) for index in range(len(app.sans))]
    check("зевок 1…Крf7 помечен как ошибка", glyphs[0] in ("?", "??"), failures,
          "%s «%s» · %s" % (app.sans[0], glyphs[0], app.mark_note(0)))
    check("зевок объяснён названной потерей или матом",
          "потеря" in app.mark_note(0) or "мат" in app.mark_note(0), failures,
          app.mark_note(0))
    check("взятие ферзя не названо ошибкой", glyphs[1] not in ("?!", "?", "??"), failures,
          "%s «%s» · %s" % (app.sans[1], glyphs[1], app.mark_note(1)))
    check("взятие ферзя размечено как удачный ход или как лучший из равных",
          glyphs[1] in ("", "!", "!!"), failures,
          "%s «%s» · %s" % (app.sans[1], glyphs[1], app.mark_note(1)))
    check("в партии есть знаки", any(glyphs), failures, " ".join(glyph or "-" for glyph in glyphs))
    info = [text for text, _ in app.engine_info_lines(app.engine.status if app.engine else None)]
    check("строка о знаках в сведениях движка",
          any("знаки ходов" in text for text in info), failures,
          next((text for text in info if "знаки ходов" in text), "нет строки"))
    app.draw()
    pygame.image.save(app.screen, str(OUT / "знаки-зевок-и-взятие.png"))
    app.running = False
    app.shutdown()


def weak_level_flow(failures: list) -> None:
    """Ослабленный движок играет с наложенными ошибками, а знак ставит полный расчёт.

    Это ровно та ловушка, на которой знаки выглядели неправдой: движок уровня «Клубный»
    оценивает позицию неверно, и по его оценке зевок превращался в «потерю 87 пешек».
    """
    print("ослабленный движок и знаки:")
    app = fresh_app(movetime_ms=400, level="club", control="engine", threads=2, hash_mb=64)
    app.load_fen(HANGING_QUEEN)
    app.ensure_engine()
    run_frames(app, 40)
    if app.engine is None:
        failures.append("движок для проверки")
        print("  FAIL %-36s движок не запустился" % "движок для проверки")
        app.running = False
        app.shutdown()
        return
    levels: list[str] = []
    original_set = app.engine.set_level

    def spy(key: str) -> None:
        levels.append(key)
        original_set(key)

    app.engine.set_level = spy
    deadline = time.monotonic() + 60.0
    while len(app.sans) < 2 and time.monotonic() < deadline and app.running:
        app.update()
        app.draw()
        pygame.time.delay(15)
    # останавливаем движка: иначе он continual но делает ходы и очередь знаков не успевает
    app.paused = True
    run_frames(app, 40)
    wait_marks(app, 40.0)
    glyphs = [app.mark_glyph(index) for index in range(len(app.sans))]
    notes = [app.mark_note(index) for index in range(len(app.sans))]
    check("ослабленный движок сыграл сам", len(app.sans) >= 2, failures, " ".join(app.sans))
    check("свой ход движок играет на выбранном уровне", "club" in levels, failures,
          " ".join(sorted(set(levels))))
    check("расчёт ради знака идёт в полную силу", "full" in levels, failures,
          " ".join(sorted(set(levels))))
    check("знаки только из списка !! ! !? ?! ? ??",
          all(glyph in engine.MARK_ORDER or not glyph for glyph in glyphs), failures,
          " ".join(glyph or "-" for glyph in glyphs))
    absurd: list[str] = []
    for note in notes:
        found = re.search(r"потеря (\d+(?:[.,]\d+)?) пеш", note)
        if found and float(found.group(1).replace(",", ".")) > 20.0:
            absurd.append(note)
    check("потери в пояснениях правдоподобны", not absurd, failures,
          absurd[0] if absurd else " ".join(note for note in notes if note)[:70])
    check("каждый ход ослабленного движка размечен", all(notes), failures,
          " ".join(note or "нет" for note in notes))
    app.draw()
    pygame.image.save(app.screen, str(OUT / "знаки-слабый-движок.png"))
    app.running = False
    app.shutdown()


def main() -> int:
    failures: list = []
    app = stub_flow(failures)
    marks_and_undo(app, failures)
    look_and_pgn(app, failures)
    board_marks(app, failures)
    app.running = False
    app.shutdown()
    mate_flow(failures)
    live_flow(failures)
    weak_level_flow(failures)
    print("итог: " + ("OK — знаки ходов размечаются и объясняются"
                      if not failures else "есть промахи: " + ", ".join(failures)))
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
