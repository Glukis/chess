# -*- coding: utf-8 -*-
"""проверка-хода-по-кнопке.py — вариант времени «до кнопки»: движок думает без ограничения.

В переключателе времени появился седьмой вариант: движок начинает обдумывать ход и
не останавливается сам. Ход он делает только когда нажато «Ход движка» — тогда
окно просит его закончить расчёт и играет лучшее найденное. Watchdog при этом
молчит: рвать мысль через полминуты незачем.

Проверяем три вещи:
  1) окно (на движке-заглушке): бесконечный расчёт стартует сам, ход без запроса
     не появляется, кнопка завершает обдумывание, «Стоп» снимает расчёт без хода,
     а смена варианта времени посреди расчёта переводит движок на обычный режим;
  2) настоящий движок: «go infinite» сам не завершается и отвечает только на stop;
  3) окно с настоящим движком: пока кнопку не нажали — хода нет.

Запуск:  cd chess-py; py -X utf8 Проверки\проверка-хода-по-кнопке.py
"""

from __future__ import annotations

import os
import pathlib
import sys
import time

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import pygame  # noqa: E402
import engine  # noqa: E402
import gui  # noqa: E402
import rules  # noqa: E402

OUT = pathlib.Path(__file__).resolve().parent
START = rules.START_POSITION_FEN
OPEN_OPTION = "до кнопки"


def fresh_app(movetime_ms: int, cell: int = 72, threads: int = 2,
              hash_mb: int = 64, level: str = "full") -> gui.App:
    """Окно с известными настройками, своя файловая запись — чтобы не трогать рабочие."""
    settings = dict(gui.DEFAULT_SETTINGS)
    settings.update(cell=cell, control="engine", level=level, movetime_ms=movetime_ms,
                    threads=threads, hash_mb=hash_mb, multipv=2,
                    stockfish_path="", fairy_path="")
    gui.SETTINGS_FILE = OUT / "настройки-проверка.json"
    return gui.App(settings)


def ticks(app: gui.App, seconds: float) -> None:
    """Несколько кадров: окно живёт, движок думает."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        pygame.event.pump()
        app.update()
        pygame.time.wait(25)


def check(label: str, ok: bool, failures: list, note: str = "") -> None:
    if ok:
        print("  ok   %-34s %s" % (label, note))
    else:
        failures.append(label)
        print("  FAIL %-34s %s" % (label, note))


class PatientEngine:
    """Заглушка: расчёт без ограничения даёт ход только после stop(), как настоящий."""

    kind = "stockfish"

    def __init__(self) -> None:
        self.status = engine.EngineStatus()
        self.alive = True
        self.threads = 2
        self.hash_mb = 64
        self.calls: list[dict] = []
        self.stops = 0

    def engine_name(self) -> str:
        return "движок-терпение"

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

    def _finish(self) -> None:
        position = rules.parse_fen(self.status.search_fen)
        legal = position.legal_moves()
        self.status.thinking = False
        self.status.best = legal[0].uci() if legal else ""

    def search(self, fen: str, moves=(), *, movetime_ms=None, depth=None,
               infinite=False, multipv=None) -> None:
        self.status = engine.EngineStatus()
        self.status.thinking = True
        self.status.search_fen = fen
        self.status.search_side = rules.parse_fen(fen).side_to_move()
        self.status.depth, self.status.nodes, self.status.nps = 14, 61000, 1200000
        self.calls.append(dict(fen=fen, movetime_ms=movetime_ms, infinite=infinite))
        if not infinite:
            self._finish()      # обычный поиск по времени сам называет ход

    def stop(self) -> None:
        self.stops += 1
        if self.status.thinking:
            self._finish()


def freeze(app: gui.App) -> None:
    """Не давать окну самому запускать следующий расчёт — чтобы считать ходы честно."""
    app.auto_move_after = time.monotonic() + 30.0


def note_fits(app: gui.App, failures: list, what: str) -> None:
    """Строка сообщений рисуется под доской и не должна обрезаться многоточием."""
    width = app.assets.font(14, bold=True).size(app.message[0])[0]
    room = 8 * app.cell
    check("сообщение целиком: %s" % what, width <= room, failures,
          "%d px в %d px: %s" % (width, room, app.message[0]))


def window_flow(failures: list) -> None:
    print("окно на движке-заглушке:")
    app = fresh_app(0)
    stub = PatientEngine()
    app.engine = stub
    app.load_fen(START)

    last_index = len(engine.TIME_PRESETS) - 1
    check("вариант «до кнопки» в переключателе",
          app.time_segment.options[last_index][1] == OPEN_OPTION and
          app.time_segment.options[last_index][0] == "0",
          failures, app.time_segment.options[last_index][1])
    check("настройка movetime_ms = 0 выбрана в окне",
          app.time_segment.selected == last_index and app.thinks_until_asked(),
          failures, app.move_time_label())
    info = [text for text, _ in app.engine_info_lines(stub.status)]
    check("строка сведений о движке",
          any(text.endswith("· до кнопки") for text in info) and
          any("таблицы" in text for text in info), failures, " | ".join(info[:2]))

    app.auto_move_after = 0.0
    app.maybe_engine_move()
    call = stub.calls[-1] if stub.calls else {}
    check("свой ход движок начал сам", bool(call) and call.get("infinite") and
          call.get("movetime_ms") is None, failures, "go infinite" if call else "нет запуска")
    check("задача хода поставлена", app.engine_task == "move", failures, app.engine_task)
    check("watchdog не ставится", app.search_deadline == 0.0, failures,
          "срок %s" % app.search_deadline)
    check("окно объясняет режим", "без ограничения" in app.message[0], failures,
          app.message[0])
    note_fits(app, failures, "ожидание кнопки")

    ticks(app, 1.2)
    freeze(app)
    check("расчёт не оборвался сам собой", app.engine_task == "move" and stub.status.thinking,
          failures, "глубина %d, %d узлов" % (stub.status.depth, stub.status.nodes))
    check("хода без запроса нет", not app.sans, failures, " ".join(app.sans) or "пусто")

    stops_before, calls_before = stub.stops, len(stub.calls)
    app.act("engine_move")
    check("кнопка попросила закончить обдумывание", stub.stops == stops_before + 1,
          failures, app.message[0])
    note_fits(app, failures, "завершение обдумывания")
    ticks(app, 0.9)
    freeze(app)
    check("после кнопки сыграли ровно один ход", len(app.sans) == 1, failures,
          " ".join(app.sans) or "хода нет")
    check("следующий ход движок опять думает сам", len(stub.calls) > calls_before and
          stub.calls[-1]["infinite"], failures, app.message[0])

    stops_before = stub.stops
    app.act("stop")
    ticks(app, 0.7)
    freeze(app)
    check("«Стоп» снимает расчёт", not app.engine_task and stub.stops >= stops_before + 1,
          failures, app.message[0])
    check("снятый расчёт хода не даёт", len(app.sans) == 1, failures,
          " ".join(app.sans))

    app.time_segment.selected = 2                      # обычный вариант «1 с»
    app.on_segmented(app.time_segment)
    app.time_segment.selected = last_index             # обратно «до кнопки»
    app.on_segmented(app.time_segment)
    note_fits(app, failures, "выбор варианта «до кнопки»")
    check("вариант «до кнопки» выбирается на лету",
          app.thinks_until_asked() and app.settings["movetime_ms"] == 0, failures,
          app.message[0])

    app.auto_move_after = 0.0
    app.maybe_engine_move()
    calls_before, plies_before = len(stub.calls), len(app.sans)
    app.time_segment.selected = 2          # «1 с»
    app.on_segmented(app.time_segment)
    check("смена времени посреди расчёта снимает его", not app.engine_task,
          failures, app.message[0])
    note_fits(app, failures, "смена варианта времени")
    check("настройка времени сохранена", app.settings["movetime_ms"] == 1000,
          failures, str(app.settings["movetime_ms"]))
    app.auto_move_after = 0.0
    app.maybe_engine_move()
    timed = stub.calls[-1] if len(stub.calls) > calls_before else {}
    check("после смены варианта движок играет по времени",
          bool(timed) and not timed["infinite"] and timed["movetime_ms"] == 1000,
          failures, "1 с" if timed else "поиска нет")
    ticks(app, 1.4)
    freeze(app)
    check("обычный режим ходит сам, как раньше", len(app.sans) > plies_before, failures,
          " ".join(app.sans[plies_before:]))
    app.running = False
    app.shutdown()


def live_engine(failures: list) -> None:
    print("настоящий движок:")
    try:
        client = engine.Stockfish(movetime_ms=200, threads=2, hash_mb=64, level_key="full")
        client.start()
    except engine.EngineError as exc:
        print("  пропуск: движок не запустился (%s)" % exc)
        return
    try:
        client.search(START, infinite=True, multipv=1)
        time.sleep(2.0)
        mid = client.poll()
        check("go infinite сам не завершается", mid.thinking and not mid.best, failures,
              "глубина %d, %s узлов" % (mid.depth, "{:,}".format(mid.nodes).replace(",", " ")))
        client.stop()
        client.wait_bestmove(timeout=25.0)
        done = client.poll()
        check("ответ приходит на stop", bool(done.best) and not done.thinking, failures,
              "ход %s" % (done.best or "нет"))
    finally:
        client.quit()


def live_window(failures: list) -> None:
    print("окно с настоящим движком:")
    app = fresh_app(0, level="gm", threads=8, hash_mb=1024)
    app.load_fen(START)
    deadline = time.monotonic() + 40.0
    while time.monotonic() < deadline:
        pygame.event.pump()
        app.update()
        pygame.time.wait(30)
        if app.engine_task == "move" and app.engine is not None and app.engine.status.thinking:
            break
    check("движок начал думать без запроса", app.engine_task == "move" and
          app.engine is not None and not app.sans, failures,
          app.message[0] if app.engine is None else app.engine.engine_name())
    if app.engine is None:
        failures.append("движок так и не поднялся")
        print("  FAIL %s" % app.engine_error)
        app.running = False
        app.shutdown()
        return
    ticks(app, 2.0)
    status = app.engine.status
    check("думает и не играет сам", app.engine_task == "move" and not app.sans, failures,
          "глубина %d, %s узлов" % (status.depth, "{:,}".format(status.nodes).replace(",", " ")))
    app.draw()
    pygame.image.save(app.screen, str(OUT / "ход-по-кнопке-думаю.png"))
    app.act("engine_move")
    deadline = time.monotonic() + 30.0
    while time.monotonic() < deadline and not app.sans:
        pygame.event.pump()
        app.update()
        pygame.time.wait(30)
    check("кнопка завершает обдумывание ходом", bool(app.sans), failures,
          " ".join(app.sans) or app.message[0])
    pygame.event.pump()
    app.update()
    pygame.time.wait(60)
    app.draw()
    pygame.image.save(app.screen, str(OUT / "ход-по-кнопке-сыграл.png"))
    app.running = False
    app.shutdown()


def layout_fit(failures: list) -> None:
    """Подписи времени не обрезаются, а строки о движке целиком влезают в панель."""
    print("подписи в окне:")
    for cell, level in ((72, "gm"), (84, "gm"), (72, "full"), (84, "full")):
        timed = fresh_app(10000, cell, level=level, threads=24, hash_mb=4096)
        timed_label = timed.move_time_label()
        timed_lines = timed.engine_info_lines(engine.EngineStatus())
        timed.running = False
        timed.shutdown()

        app = fresh_app(0, cell, level=level, threads=24, hash_mb=4096)
        seg = app.time_segment
        bold = app.assets.font(13, bold=True)
        plain = app.assets.font(13, bold=False)
        cut = []
        for index, (_, label) in enumerate(seg.options):
            room = seg._part_rect(index).width - 8
            if min(bold.size(label)[0], plain.size(label)[0]) > room:
                cut.append(label)
        last = len(seg.options) - 1
        tag = "cell=%d, %s" % (cell, level)
        check("подписи не обрезаются (%s)" % tag, not cut, failures,
              "%d вариантов, самая широкая «%s» %d px в %d px" %
              (len(seg.options), seg.options[last][1], bold.size(seg.options[last][1])[0],
               seg._part_rect(last).width - 8))
        font = app.assets.font(14, bold=True)
        open_lines = app.engine_info_lines(engine.EngineStatus())
        rows = len(app.info_rows)
        widest = 0
        too_long: list[str] = []
        for index, (text, _) in enumerate(open_lines[:rows]):
            room = app.info_rows[index][0].width
            widest = max(widest, font.size(text)[0])
            if font.size(text)[0] > room:
                too_long.append(text)
        room = app.info_rows[0][0].width
        check("строки о движке целиком (%s)" % tag, not too_long, failures,
              "%d строки, самая широкая %d px в %d px: %s" %
              (min(len(open_lines), rows), widest, room, open_lines[0][0]))
        check("строк о движке не прибавилось (%s)" % tag,
              len(open_lines) <= len(timed_lines) + 1, failures,
              "%d строки вместо %d (панель %d px)" % (len(open_lines), len(timed_lines), room))
        check("вариант «до кнопки» подписан коротко (%s)" % tag,
              font.size(app.move_time_label())[0] <= font.size(timed_label)[0],
              failures,
              "«%s» %d px против «%s» %d px" %
              (app.move_time_label(), font.size(app.move_time_label())[0],
               timed_label, font.size(timed_label)[0]))
        app.running = False
        app.shutdown()


def main() -> int:
    failures: list = []
    window_flow(failures)
    layout_fit(failures)
    live_engine(failures)
    live_window(failures)
    print("итог: " + ("OK — движок ждёт кнопки" if not failures
                      else "есть промахи: " + ", ".join(failures)))
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
