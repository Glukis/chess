# -*- coding: utf-8 -*-
"""проверка-ожидания-движка.py — почему движок не ходит, должно быть написано словами.

После ручной расстановки движок иногда молчит по законной причине: очередь хода не того
цвета, позиция уже пат или «мало материала», включён разбор, листаем историю.
Каждая такая причина обязана появляться в строке сообщений — иначе выглядит как
зависание. Проверка собирает позиции-ловушки и смотрит, что именно написано.
Отдельный случай — невозможная расстановка («лишняя фигура»): у стороны больше 16
фигур или 8 пешек. Такую позицию не принимает шахматный движок, и молчание было бы
хуже отказа. Дальше два сценария: без Fairy-Stockfish в игру не пускаем и говорим,
где взять движок для таких позиций; с Fairy-Stockfish та же расстановка обычная.

Запуск:  cd chess-py; py -X utf8 Проверки\проверка-ожидания-движка.py
"""

from __future__ import annotations

import os
import pathlib
import sys

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import engine  # noqa: E402
import gui  # noqa: E402
import rules  # noqa: E402

OUT = pathlib.Path(__file__).resolve().parent

START = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"
STALEMATE = "7k/5Q2/6K1/8/8/8/8/8 b - - 0 1"
BARE_KINGS = "4k3/8/8/8/8/8/8/4K3 w - - 0 1"
FIFTY = "4k3/8/8/8/8/8/4K3/3Q4 w - - 100 80"
BLACK_TO_MOVE = "4k3/8/8/8/8/8/4K3/3Q4 b - - 0 1"
# Расстановка «лишняя фигура»: у белых 17 фигур. Так не бывает, и шахматный
# движок такую позицию не принимает — молча, без хода. Окно обязано сказать это само.
TOO_MANY_PIECES = "Qrbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"
TOO_MANY_PAWNS = "4k3/pppppppp/4p3/8/8/8/8/4K3 b - - 0 1"


def fresh(control: str) -> gui.App:
    """Приложение без живого движка: проверка про тексты, а не про UCI."""
    settings = dict(gui.DEFAULT_SETTINGS)
    settings["cell"] = 72
    settings["control"] = control
    settings["stockfish_path"] = ""
    settings["fairy_path"] = ""
    gui.SETTINGS_FILE = OUT / "настройки-проверка.json"
    return gui.App(settings)


def play_from(fen: str, control: str) -> gui.App:
    """Тот же путь, что и кнопка «Играть эту позицию»: редактор → игра."""
    app = fresh(control)
    app.enter_edit()
    app.load_fen(fen)
    app.enter_play()
    return app


def check(what: str, message: str, needle: str, failures: list) -> None:
    if needle in message:
        print("  ok   %-32s %s" % (what, message))
    else:
        failures.append(what)
        print("  FAIL %-32s хотели «%s», а написали «%s»" % (what, needle, message))


def check_silent(what: str, reason: str, failures: list) -> None:
    if reason:
        failures.append(what)
        print("  FAIL %-32s движок должен ходить сам, а объясняем: %s" % (what, reason))
    else:
        print("  ok   %-32s движок ходит сам" % what)


def finished_cases(failures: list) -> None:
    print("оконченная позиция из расстановки:")
    cases = ((STALEMATE, "игра окончена: пат", "пат"),
             (BARE_KINGS, "мало материала для мата", "голые короли"))
    for fen, needle, label in cases:
        app = play_from(fen, "engine")
        check(label, app.message[0], needle, failures)
        if app.message[1] != "warn":
            failures.append(label + " — окраска сообщения")
        # Ручные кнопки обязаны объяснять, а не молча искать несуществующий ход.
        app.engine_move_now()
        check(label + " · «Ход движка»", app.message[0], "двигать нечего", failures)
        app.show_hint()
        check(label + " · «Подсказка»", app.message[0], "подсказывать нечего", failures)
        if app.engine is not None:
            failures.append(label + " — движок зря запущен")
        app.running = False

    # Расстановка сознательно не хранит счётчики из FEN: они появляются только в
    # партии, поэтому «пятьдесят ходов» проверяем сразу по позиции из строки.
    app = fresh("engine")
    check("пятьдесят ходов без взятий", app.finish_phrase(rules.parse_fen(FIFTY)),
          "пятьдесят ходов", failures)
    check("финал в строке о ходе", app._status_text(rules.parse_fen(STALEMATE)), "пат", failures)
    app.running = False


def waiting_cases(failures: list) -> None:
    print("живая позиция, но автоход не положен:")
    app = play_from(START, "both")
    check("режим «Я за обеих»", app.message[0], "ты играешь за обе стороны", failures)
    app.running = False

    app = play_from(START, "white")
    check("«Я за белых», ход белых", app.message[0], "сейчас твой ход (белые)", failures)
    app.running = False

    app = play_from(BLACK_TO_MOVE, "white")
    check("«Я за белых», ход чёрных", app.message[0], "играем из расставленной позиции", failures)
    check_silent("тот же случай", app.engine_idle_reason(), failures)
    app.running = False

    app = play_from(START, "engine")
    app.analyzing = True
    check("включён разбор", app.engine_idle_reason(), "включён разбор", failures)
    app.analyzing = False
    app.apply_move(app.live().resolve("e2e4"))
    app.jump(-1)
    check("листаем историю", app.engine_idle_reason(), "смотришь историю", failures)
    app.jump(+1)
    check_silent("вернулись к последней", app.engine_idle_reason(), failures)
    app.running = False


class no_fairy:
    """На время проверки делаем вид, что Fairy-Stockfish не установлен."""

    def __enter__(self):
        self.real = engine.fairy_ready
        engine.fairy_ready = lambda *a, **k: False
        return self

    def __exit__(self, *exc):
        engine.fairy_ready = self.real
        return False


def impossible_without_fairy(failures: list) -> None:
    """Без движка для вариантов невозможная расстановка закрыта, причина видна."""
    print("невозможная расстановка («лишняя фигура»), Fairy-Stockfish не установлен:")
    with no_fairy():
        app = fresh("engine")
        app.enter_edit()
        app.load_fen(TOO_MANY_PIECES)
        check("редактор предупреждает", app.message[0], "максимум 16", failures)
        check("и подсказывает, кто такое играет", app.message[0], "Fairy-Stockfish", failures)
        app.enter_play()
        check("в игру не пускает", app.message[0], "нельзя играть", failures)
        if app.mode != gui.MODE_EDIT:
            failures.append("пустили играть с 17 белыми фигурами")
        app.running = False

        app = fresh("engine")
        app.load_fen(TOO_MANY_PAWNS)
        check("FEN в игре тоже виден", app.message[0], "нелегальна", failures)
        check("причина — лишние пешки", app.engine_idle_reason(), "максимум 8", failures)
        app.maybe_engine_move()
        if app.engine_task or app.engine is not None:
            failures.append("движок получил позицию, которую заведомо отвергает")
        else:
            print("  ok   движок не гоняет поиск впустую")
        app.running = False


def impossible_with_fairy(failures: list) -> None:
    """С Fairy-Stockfish та же расстановка — обычная позиция: играем."""
    if not engine.fairy_ready():
        print("  пропуск: Fairy-Stockfish не найден (нужен bin\\fairy-stockfish.exe)")
        return
    print("та же расстановка, но Fairy-Stockfish установлен:")
    app = fresh("engine")
    app.enter_edit()
    app.load_fen(TOO_MANY_PIECES)
    if app.blocked:
        failures.append("редактор всё ещё блокирует невозможную позицию")
    else:
        print("  ok   редактор разблокировал лишнюю фигуру")
    app.enter_play()
    if app.mode != gui.MODE_PLAY:
        failures.append("не пустил в игру позицию, которую играет Fairy-Stockfish")
    else:
        print("  ok   пустил в игру: %s" % app.message[0])
    if app.engine_kind_for(app.live().fen()) != "fairy":
        failures.append("для 17 белых фигур выбран не Fairy-Stockfish")
    else:
        print("  ok   для лишней фигуры выбран Fairy-Stockfish")
    # Обычная позиция остаётся у шахматного движка: Fairy берём только когда надо.
    if app.engine_kind_for(START) != "stockfish":
        failures.append("стартовая позиция ушла к Fairy-Stockfish без причины")
    else:
        print("  ok   обычная позиция остаётся за Stockfish")
    app.running = False


def main() -> int:
    failures: list = []
    finished_cases(failures)
    waiting_cases(failures)
    impossible_without_fairy(failures)
    impossible_with_fairy(failures)
    print("итог: " + ("OK — движок объясняет себя сам" if not failures
                      else "есть промахи: " + ", ".join(failures)))
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
