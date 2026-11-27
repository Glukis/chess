# -*- coding: utf-8 -*-
"""проверка-стрелок.py — стрелки лучших посчитанных ходов на доске

На доске появляются стрелки: самая заметная — лучший ход посчитанной позиции, прозрачнее
— второй и третий варианты. Стрелки берутся из того же расчёта в полную силу, что и знаки
оценки ходов: ослабленный движок играет с намеренными ошибками, и по его ходам нельзя
сказать, какой ход действительно лучший. Поэтому на ослабленных уровнях окно само
досчитывает позицию в полную силу коротким расчётом — только когда очередь хода за
человеком и эта позиция ещё не посчитана. Стрелок не больше трёх (graphics.ARROW_LIMIT),
первый вариант самый заметный, остальные прозрачнее.

Проверяем шесть вещей:
  1) на движке-заглушке с известными вариантами стрелки ровно те, что обещаны: от клетки
     фигуры к клетке назначения, остриё внутри клетки назначения, порядок по силе;
  2) стрелки нарисованы: пиксели в их габаритах отличаются от доски без стрелок, цвет —
     цвет темы; стрелка коня идёт дугой, стрелка пешки — прямо;
  3) стрелки живут расчётом: непосчитанная позиция без стрелок, при просмотре истории
     стрелки про показанную позицию, выключенные стрелки не гоняют движка;
  4) совет не мешает: ход человека снимает расчёт ради стрелок, на ходу движка отдельный
     совет не запускается, непосчитанную позицию досчитывают не больше двух раз;
  5) стрелки не мешают рисованию: их нет во время анимации хода, при перетаскивании
     фигуры и в режиме расстановки; на перевёрнутой доске они у тех же клеток; галка
     чекбокса следует за режимом, в расстановке клавиша B по-прежнему выбирает слона;
  6) настоящий движок: стрелки появляются сами, без подсказок, их не больше трёх и остриё
     каждой указывает на легальное поле назначения.

Запуск:  cd chess-py; py -X utf8 Проверки\проверка-стрелок.py
"""

from __future__ import annotations

import os
import pathlib
import sys
import time

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(OUT))

import pygame  # noqa: E402
import engine  # noqa: E402
import graphics  # noqa: E402
import gui  # noqa: E402
import rules  # noqa: E402

START = rules.START_POSITION_FEN

#: позиция, где заведомо есть и прямая стрелка (пешка), и две дугой (конь)
MIXED_FEN = "4k3/8/5n2/3N4/8/8/6P1/4K3 w - - 0 1"
#: варианты движка-заглушки: лучший ход пешкой и два хода конём
MIXED_PVS = ["g2g4", "d5f6", "d5e7"]
#: оценки этих вариантов в сотых пешки (первый — лучший)
MIXED_SCORES = [60, 30, 5]
#: обычное дебютное положение для проверки настоящим движком (итальянская партия, ход чёрных)
DEBUT_FEN = "r1bqk1nr/pppp1ppp/2n5/2b1p3/2B1P3/5N2/PPPP1PPP/RNBQK2R b KQkq - 6 4"


def fresh_app(arrows: bool = True, marks: bool = False, level: str = "club",
              control: str = "both", movetime_ms: int = 1000, cell: int = 72,
              threads: int = 2, hash_mb: int = 64, multipv: int = 3) -> gui.App:
    """Окно с известными настройками и включённым режимом стрелок."""
    settings = dict(gui.DEFAULT_SETTINGS)
    settings.update(cell=cell, control=control, level=level, movetime_ms=movetime_ms,
                    threads=threads, hash_mb=hash_mb, multipv=multipv,
                    marks=marks, arrows=arrows, stockfish_path="", fairy_path="")
    gui.SETTINGS_FILE = OUT / "настройки-проверка.json"
    return gui.App(settings)


def run_frames(app: gui.App, frames: int, pause_ms: int = 15) -> None:
    """Несколько кадров окна: движок-заглушка успевает ответить на запрос расчёта."""
    for _ in range(frames):
        pygame.event.pump()
        app.update()
        pygame.time.wait(pause_ms)


def wait_arrows(app: gui.App, seconds: float) -> None:
    """Кадрить и рисовать окно, пока стрелки не появятся (для настоящего движка)."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        pygame.event.pump()
        app.update()
        app.draw()
        pygame.time.wait(30)
        if app.board_arrows:
            return


def check(label: str, ok: bool, failures: list, note: str = "") -> None:
    if ok:
        print("  ok   %-38s %s" % (label, note))
    else:
        failures.append(label)
        print("  FAIL %-38s %s" % (label, note))


class AdviceEngine:
    """Заглушка: на любой запрос выдаёт заранее известные варианты позиции.

    Варианты известны тесту заранее, поэтому заранее известно и то, какими обязаны
    выйти стрелки. reply=False имитирует движка, который позицию не досчитал.
    """

    kind = "stockfish"

    def __init__(self, pvs: list[str] | None = None, scores: list[int] | None = None,
                 depth: int = 24, reply: bool = True) -> None:
        self.status = engine.EngineStatus()
        self.alive = True
        self.threads = 2
        self.hash_mb = 64
        self.level = engine.level_by_key(engine.FULL_LEVEL_KEY)
        self.pvs = list(pvs or [])
        self.scores = list(scores or [])
        self.depth = depth
        self.reply = reply
        self.levels: list[str] = []
        self.searches: list[dict] = []
        self.stops = 0

    def engine_name(self) -> str:
        return "движок-стрелки"

    def new_game(self) -> None:
        pass

    def set_level(self, key: str) -> None:
        self.levels.append(key)
        self.level = engine.level_by_key(key)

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
        self.stops += 1
        self.status.thinking = False

    def search(self, fen: str, moves=(), *, movetime_ms=None, depth=None,
               infinite=False, multipv=None) -> None:
        self.searches.append(dict(fen=fen, movetime_ms=movetime_ms, multipv=multipv))
        self.status = engine.EngineStatus()
        self.status.search_fen = fen
        pos = rules.parse_fen(fen)
        self.status.search_side = pos.side_to_move()
        if not self.reply:
            self.status.thinking = True          # ответа нет: позиция не посчитана
            return
        self.status.depth, self.status.nodes, self.status.nps = self.depth, 60000, 3000000
        pvs = self.pvs or [move.uci() for move in pos.legal_moves()[:3]]
        lines: list[engine.InfoLine] = []
        for index, uci in enumerate(pvs[:graphics.ARROW_LIMIT]):
            score = self.scores[index] if index < len(self.scores) else 40 - 15 * index
            lines.append(engine.InfoLine(depth=self.depth, multipv=index + 1,
                                         score_cp=score, pv=[uci]))
        self.status.lines = lines
        self.status.best = pvs[0]


def square_of(view: graphics.BoardView, sq: int) -> pygame.Rect:
    """Клетка доски в пикселях окна."""
    x, y = view.pixel_of(sq)
    return pygame.Rect(x, y, view.cell, view.cell)


def describe(app: gui.App) -> str:
    """Человеческое описание стрелок последнего кадра: «d5→f6 (ранг 1)» и так далее."""
    return " · ".join("%s→%s (ранг %d)" % (rules.sq_name(a.from_square),
                                            rules.sq_name(a.to_square), a.rank)
                      for a in app.board_arrows) or "нет стрелок"


def board_snapshot(app: gui.App) -> pygame.Surface:
    """Снимок доски без стрелок — с ним сравнивается кадр со стрелками."""
    view = app.board_view()
    return app.screen.subsurface(view.rect).copy()


def changed_pixels(app: gui.App, base: pygame.Surface, rect: pygame.Rect,
                   view: graphics.BoardView) -> int:
    """Сколько пикселей в габаритах стрелки отличается от доски без стрелок."""
    found = 0
    left, right = max(rect.x, view.rect.x), min(rect.right, view.rect.right)
    top, bottom = max(rect.y, view.rect.y), min(rect.bottom, view.rect.bottom)
    for x in range(left, right):
        for y in range(top, bottom):
            if app.screen.get_at((x, y)) != base.get_at((x - view.rect.x, y - view.rect.y)):
                found += 1
    return found


def theme_pixels(app: gui.App, rect: pygame.Rect, color: tuple[int, int, int],
                 tolerance: int = 60) -> int:
    """Сколько пикселей габаритов стрелки близки к цвету темы (стрелка полупрозрачна)."""
    found = 0
    for x in range(rect.x, rect.right):
        for y in range(rect.y, rect.bottom):
            r, g, b = app.screen.get_at((x, y))[:3]
            if max(abs(r - color[0]), abs(g - color[1]), abs(b - color[2])) <= tolerance:
                found += 1
    return found


def path_bend(renderer: graphics.BoardRenderer, view: graphics.BoardView,
              from_sq: int, to_sq: int) -> float:
    """Насколько сильно путь стрелки отклоняется от прямой между клетками."""
    path = renderer.arrow_path(view, from_sq, to_sq)
    x0, y0 = view.center_of(from_sq)
    x1, y1 = view.center_of(to_sq)
    dx, dy = x1 - x0, y1 - y0
    length = (dx * dx + dy * dy) ** 0.5
    if length < 1:
        return 0.0
    worst = 0.0
    for px, py in path:
        worst = max(worst, abs(dy * (px - x0) - dx * (py - y0)) / length)
    return worst


def legal_pairs(pos: rules.Position) -> set:
    """Все легальные ходы позиции как пары (откуда, куда)."""
    return {(move.from_, move.to) for move in pos.legal_moves()}


def arrows_on_board(app: gui.App, failures: list) -> None:
    """Стрелки на доске: откуда идут, куда указывают и как нарисованы."""
    print("стрелки на доске по посчитанным вариантам:")
    app.animation = None
    app.arrows_on = False
    app.draw()
    base = board_snapshot(app)             # доска без стрелок — точка сравнения
    app.arrows_on = True
    app.draw()
    arrows = app.board_arrows
    view = app.board_view()
    check("на доске появились стрелки", bool(arrows), failures, describe(app))
    check("стрелок не больше обещанных", len(arrows) <= graphics.ARROW_LIMIT, failures,
          "%d из %d" % (len(arrows), graphics.ARROW_LIMIT))
    check("стрелки ровно по обещанным вариантам",
          [(rules.sq_name(a.from_square), rules.sq_name(a.to_square)) for a in arrows]
          == [(uci[:2], uci[2:4]) for uci in MIXED_PVS], failures, describe(app))
    check("порядок стрелок — по силе варианта",
          [a.rank for a in arrows] == list(range(len(arrows))), failures,
          "ранги " + " ".join(str(a.rank) for a in arrows))
    for arrow in arrows:
        uci = rules.sq_name(arrow.from_square) + rules.sq_name(arrow.to_square)
        source, target = square_of(view, arrow.from_square), square_of(view, arrow.to_square)
        check("стрелка %s начинается у клетки фигуры" % uci,
              arrow.rect.colliderect(source), failures, "%s и %s" % (arrow.rect, source))
        check("стрелка %s указывает в клетку назначения" % uci,
              target.collidepoint(arrow.tip), failures,
              "остриё (%d, %d) в %s" % (arrow.tip[0], arrow.tip[1], target))
        check("остриё стрелки %s попало в нужную клетку" % uci,
              view.square_at(arrow.tip) == arrow.to_square, failures,
              rules.sq_name(arrow.to_square))
        xs = [source.x, source.right, target.x, target.right]
        ys = [source.y, source.bottom, target.y, target.bottom]
        bound = pygame.Rect(min(xs), min(ys), max(xs) - min(xs),
                            max(ys) - min(ys)).inflate(view.cell, view.cell)
        check("стрелка %s не уходит дальше своих клеток" % uci,
              bound.contains(arrow.rect), failures, "габарит %s в %s" % (arrow.rect, bound))
    painted = sum(changed_pixels(app, base, a.rect, view) for a in arrows)
    check("стрелки меняют вид доски", painted >= 3 * 40, failures,
          "%d пикселей под стрелками" % painted)
    accent = sum(theme_pixels(app, a.rect, app.theme.accent) for a in arrows)
    check("стрелки раскрашены цветом темы", accent >= 3 * 30, failures,
          "%d пикселей цвета %s" % (accent, app.theme.accent))
    app.arrows_on = False
    app.draw()
    clean = sum(changed_pixels(app, base, a.rect, view) for a in arrows)
    check("без стрелок доска остаётся чистой", clean == 0, failures,
          "%d изменённых пикселей" % clean)
    app.arrows_on = True

    renderer = app.renderer
    pawn = path_bend(renderer, view, rules.name_to_sq("g2"), rules.name_to_sq("g4"))
    knight = path_bend(renderer, view, rules.name_to_sq("d5"), rules.name_to_sq("f6"))
    check("стрелка пешки идёт прямо", pawn < 1.0, failures, "отклонение %.1f px" % pawn)
    check("стрелка коня идёт дугой", knight > view.cell * 0.10, failures,
          "отклонение %.1f px при клетке %d" % (knight, view.cell))

    app.flipped = not app.flipped
    app.draw()
    view = app.board_view()
    check("на перевёрнутой доске стрелки у тех же клеток",
          len(app.board_arrows) == len(MIXED_PVS)
          and all(view.square_at(a.tip) == a.to_square for a in app.board_arrows),
          failures, describe(app))
    app.flipped = not app.flipped
    app.draw()
    pygame.image.save(app.screen, str(OUT / "стрелки-заглушка.png"))


def stub_flow(failures: list) -> gui.App:
    """Окно на движке-заглушке: стрелки ровно те, что обещаны расчётом."""
    print("движок-заглушка с известными вариантами:")
    app = fresh_app(arrows=True, marks=False, level="club", control="both")
    stub = AdviceEngine(pvs=MIXED_PVS, scores=MIXED_SCORES)
    app.engine = stub
    app.load_fen(MIXED_FEN)
    run_frames(app, 24)

    arrows_boxes = [c for c in app.checks if getattr(c, "action", "") == "arrows"]
    marks_boxes = [c for c in app.checks if getattr(c, "action", "") == "marks"]
    boxes = marks_boxes + arrows_boxes
    check("переключатель стрелок есть в панели", bool(arrows_boxes), failures,
          arrows_boxes[0].label if arrows_boxes else "нет чекбокса")
    check("чекбокс знаков на месте", bool(marks_boxes), failures,
          "%d чекбоксов режима партии" % len(boxes))
    check("все чекбоксы умещаются в панели",
          all(app.panel.contains(box.rect) for box in boxes), failures,
          " ".join(str(box.rect) for box in boxes))
    check("чекбоксы не налезают друг на друга",
          all(not a.rect.colliderect(b.rect) for i, a in enumerate(boxes)
              for b in boxes[i + 1:]),
          failures, " ".join(str(box.rect) for box in boxes))
    check("панель не распёрлась из-за второй строки",
          app.panel_bottom <= app.panel.bottom, failures,
          "низ панели %d из %d" % (app.panel_bottom, app.panel.bottom))
    check("стрелки включены настройкой окна", app.arrows_on and app.settings["arrows"],
          failures, "arrows=" + str(app.settings.get("arrows")))
    check("расчёт ради стрелок заказан в полную силу", "full" in stub.levels, failures,
          "уровни: " + " ".join(stub.levels))
    check("расчёт ради стрелок не однострочный",
          bool(stub.searches) and (stub.searches[0]["multipv"] or 0) >= 2, failures,
          "multipv " + str(stub.searches[0]["multipv"] if stub.searches else "нет"))
    check("стрелки досчитывают именно текущую позицию",
          bool(stub.searches) and stub.searches[0]["fen"] == MIXED_FEN, failures,
          stub.searches[0]["fen"] if stub.searches else "нет запроса")
    asked = sum(1 for call in stub.searches if call["fen"] == MIXED_FEN)
    check("после расчёта совет не повторяется", asked == 1, failures,
          "%d запрос(ов) на эту позицию" % asked)
    arrows_on_board(app, failures)
    return app


def fresh_position_flow(app: gui.App, failures: list) -> None:
    """Стрелки живут расчётом: новая позиция их ждёт, а не показывает заранее."""
    print("стрелки появляются, когда позиция досчитана:")
    # движок без заранее заданных вариантов: он отвечает на любой запрос легальными ходами
    app.engine = AdviceEngine()
    move = app.live().resolve(MIXED_PVS[0])
    app.apply_move(move)
    app.animation = None
    app.draw()
    check("свежая позиция без стрелок: её ещё не считали", not app.board_arrows, failures,
          describe(app))
    wait_arrows(app, 8.0)
    check("через несколько кадров стрелки досчитываются сами", bool(app.board_arrows),
          failures, describe(app))
    best = app.engine.status.best or ""
    shown = app.shown()
    expected = (rules.name_to_sq(best[:2]), rules.name_to_sq(best[2:4])) if len(best) >= 4 else None
    first = app.board_arrows[0] if app.board_arrows else None
    check("стрелка номер один — именно лучший вариант расчёта",
          first is not None and expected is not None
          and (first.from_square, first.to_square) == expected, failures,
          describe(app) + " · best " + best)
    check("стрелки показывают легальные ходы этой позиции",
          all((a.from_square, a.to_square) in legal_pairs(shown) for a in app.board_arrows),
          failures, describe(app))

    app.view = 0                                   # просмотр истории: начальная позиция
    app.draw()
    earlier = app.shown()
    check("при просмотре истории стрелки про показанную позицию",
          bool(app.board_arrows) and all((a.from_square, a.to_square) in legal_pairs(earlier)
                                         for a in app.board_arrows), failures,
          describe(app) + " в " + earlier.fen().split()[0])
    app.view = len(app.sans)
    app.draw()
    check("возврат к живой позиции тоже со стрелками", bool(app.board_arrows), failures,
          describe(app))

    app.act("arrows")                              # выключить: как клик по чекбоксу или B
    app.draw()
    check("выключенные стрелки исчезли с доски", not app.board_arrows, failures,
          "arrows=" + str(app.settings["arrows"]))
    check("галка чекбокса следует за режимом",
          all(c.checked == app.arrows_on for c in app.checks
              if getattr(c, "action", "") == "arrows"), failures,
          "галка " + str([c.checked for c in app.checks
                          if getattr(c, "action", "") == "arrows"]))
    app.load_fen(DEBUT_FEN)                        # позицию никто не считал — запроса не будет
    calls_before = len(app.engine.searches)
    run_frames(app, 14)
    check("выключенные стрелки не гоняют движка",
          len(app.engine.searches) == calls_before, failures,
          "%d новых запросов" % (len(app.engine.searches) - calls_before))
    app.act("arrows")                              # включить обратно
    run_frames(app, 24)
    app.draw()
    check("включённые стрелки вернулись", bool(app.board_arrows) and app.arrows_on, failures,
          describe(app))
    check("режим стрелок сохранён в настройках", app.settings["arrows"] is True, failures,
          str(app.settings.get("arrows")))
    app.on_key(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_b, mod=0))
    check("клавиша B переключает стрелки", not app.arrows_on, failures,
          "после B: arrows=" + str(app.arrows_on))
    app.on_key(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_b, mod=0))
    run_frames(app, 24)
    app.draw()
    check("повторное нажатие B возвращает стрелки", bool(app.board_arrows), failures,
          describe(app))


def look_flow(app: gui.App, failures: list) -> None:
    """Стрелки не мешают рисованию хода, перетаскиванию и расстановке."""
    print("стрелки не мешают: анимация хода, перетаскивание, расстановка:")
    app.engine = AdviceEngine(pvs=MIXED_PVS, scores=MIXED_SCORES)
    app.load_fen(MIXED_FEN)
    run_frames(app, 20)
    app.draw()
    shown = len(app.board_arrows)
    check("перед анимацией стрелки есть", shown == graphics.ARROW_LIMIT, failures,
          describe(app))
    app.animation = {"start": pygame.time.get_ticks() - 1, "duration": 600,
                     "letter": "N", "from": rules.name_to_sq("d5"),
                     "to": rules.name_to_sq("f6")}
    app.draw()
    check("во время анимации хода стрелок нет", not app.board_arrows, failures,
          "%d стрелок до анимации" % shown)
    app.animation = None
    app.drag = {"from": rules.name_to_sq("d5"), "letter": "N",
                "pixel": app.board_view().center_of(rules.name_to_sq("d5"))}
    app.draw()
    check("при перетаскивании фигуры стрелок нет", not app.board_arrows, failures,
          describe(app))
    app.drag = None
    app.draw()
    check("после перетаскивания стрелки вернулись", len(app.board_arrows) == shown,
          failures, describe(app))

    app.enter_edit()
    app.draw()
    check("в режиме расстановки стрелок нет", not app.board_arrows, failures,
          describe(app))
    state = app.arrows_on
    app.on_key(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_b, mod=0))
    check("в расстановке клавиша B по-прежнему выбирает слона",
          app.arrows_on == state and app.brush.upper() == "B", failures,
          "щётка %r · стрелки %s" % (app.brush, app.arrows_on))
    app.act("edit_play")
    app.load_fen(MIXED_FEN)
    run_frames(app, 20)
    app.draw()
    check("возврат из расстановки не сломал стрелки", bool(app.board_arrows), failures,
          describe(app))

    narrow = fresh_app(arrows=True, cell=92)
    narrow_boxes = [c for c in narrow.checks if getattr(c, "action", "") in ("marks", "arrows")]
    check("в узкой панели стрелки встали отдельной строкой",
          len(narrow_boxes) == 2 and all(narrow.panel.contains(c.rect) for c in narrow_boxes)
          and narrow.panel_bottom <= narrow.panel.bottom, failures,
          "панель шириной %d · низ %d из %d · %s" % (narrow.panel.width,
                                                     narrow.panel_bottom, gui.WINDOW_H,
                                                     " ".join(str(c.rect) for c in narrow_boxes)))
    narrow.running = False
    narrow.shutdown()


def cancel_flow(failures: list) -> None:
    """Совет ради стрелок не должен ждать ни хода движка, ни чего-либо ещё."""
    print("ход человека снимает расчёт ради стрелок:")
    app = fresh_app(arrows=True, control="both")
    stub = AdviceEngine(reply=False)
    app.engine = stub
    app.load_fen(START)
    run_frames(app, 10)
    app.draw()
    check("пока человек думает, совет ищет", app.engine_task == "advice", failures,
          "задача движка: " + (app.engine_task or "нет"))
    check("пока расчёт не закончен, стрелок на доске нет", not app.board_arrows, failures,
          describe(app))
    app.apply_move(app.live().legal_moves()[0])
    check("ход человека снял задачу совета", app.engine_task == "", failures,
          "задача движка: " + (app.engine_task or "нет"))
    check("движок получил остановку совета", stub.stops >= 1, failures,
          "остановок: %d" % stub.stops)
    check("окно не ждёт bestmove снятого совета", app.search_deadline == 0.0, failures,
          "дедлайн %.1f" % app.search_deadline)
    run_frames(app, 20)
    fen = app.live().fen()
    calls = len(stub.searches)
    for _ in range(4):
        app.engine_task = ""                  # как «Стоп»: снимаем задачу и зовём совет снова
        app.tick_arrows()
    check("непосчитанную позицию досчитывают не больше двух раз",
          app.advice_tries.get(fen, 0) <= 2 and len(stub.searches) - calls <= 2, failures,
          "%d попыток · %s" % (app.advice_tries.get(fen, 0), fen.split()[0]))
    app.running = False
    app.shutdown()

    print("на ходу движка отдельный совет не лезет вперёд:")
    app2 = fresh_app(arrows=True, control="white")
    stub2 = AdviceEngine()
    app2.engine = stub2
    app2.load_fen(START)
    run_frames(app2, 10)
    app2.apply_move(app2.live().legal_moves()[0])   # теперь очередь за чёрными — за движком
    calls = len(stub2.searches)
    app2.engine_task = ""
    app2.tick_arrows()
    check("отдельного расчёта ради стрелок на ходу движка нет",
          len(stub2.searches) == calls, failures,
          "%d новых запросов" % (len(stub2.searches) - calls))
    check("и чужой задачи у движка не появляется", app2.engine_task != "advice", failures,
          "задача движка: " + (app2.engine_task or "нет"))
    check("на ослабленном уровне ход движка стрелок не даёт",
          not app2.arrow_moves(app2.live()), failures,
          "уровень %s · стрелок: %d" % (app2.settings["level"],
                                        len(app2.arrow_moves(app2.live()))))
    app2.running = False
    app2.shutdown()


def live_flow(failures: list) -> None:
    """Настоящий движок: стрелки появляются сами, без заглушки и без подсказок."""
    print("настоящий движок:")
    app = fresh_app(arrows=True, marks=False, level="full", control="both",
                    movetime_ms=1000, threads=2, hash_mb=64)
    app.load_fen(DEBUT_FEN)
    app.ensure_engine()
    end = time.monotonic() + 20.0
    while app.engine is None and time.monotonic() < end:
        pygame.event.pump()
        app.update()
        pygame.time.wait(30)
    if app.engine is None:
        failures.append("движок для проверки стрелок")
        print("  FAIL %-38s движок не запустился" % "движок для проверки стрелок")
        app.running = False
        app.shutdown()
        return
    wait_arrows(app, 45.0)
    arrows = app.board_arrows
    pos = app.shown()
    view = app.board_view()
    check("стрелки появились без подсказок", bool(arrows), failures, describe(app))
    check("стрелок не больше трёх", len(arrows) <= graphics.ARROW_LIMIT, failures,
          "%d стрелок" % len(arrows))
    check("каждая стрелка — легальный ход этой позиции",
          all((a.from_square, a.to_square) in legal_pairs(pos) for a in arrows), failures,
          describe(app))
    check("остриё каждой стрелки в клетке назначения",
          all(square_of(view, a.to_square).collidepoint(a.tip) for a in arrows), failures,
          " ".join(rules.sq_name(a.to_square) for a in arrows))
    check("стрелки взяты из расчёта в полную силу", app.level_full(), failures,
          "уровень " + str(app.settings.get("level")))
    pygame.image.save(app.screen, str(OUT / "стрелки-лучших-ходов.png"))
    app.running = False
    app.shutdown()


def main() -> int:
    failures: list = []
    app = stub_flow(failures)
    fresh_position_flow(app, failures)
    look_flow(app, failures)
    app.running = False
    app.shutdown()
    cancel_flow(failures)
    live_flow(failures)
    print("итог: " + ("OK — стрелки лучших ходов рисуются по посчитанным вариантам"
                      if not failures else "есть промахи: " + ", ".join(failures)))
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
