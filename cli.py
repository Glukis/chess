# -*- coding: utf-8 -*-
"""Терминальная ша́хматная доска: партия с Stockfish, perft и разбор FEN.

Запуск (из папки chess-py):
    py -X utf8 cli.py                          — партия белыми, уровень «клубный»
    py -X utf8 cli.py --fen "4k3/8/8/8/8/8/8/R3K3 w - - 0 1"
    py -X utf8 cli.py --side black --level novice --time 300
    py -X utf8 cli.py --time 0                   — движок думает без ограничения времени,
                                                   свой ход он делает по второму «движок»
    py -X utf8 cli.py --setup                    — расстановка фигур текстом, затем партия
    py -X utf8 cli.py --analyze --fen "..."      — оценка позиции движком
    py -X utf8 cli.py --perft 4                  — эталонные проверки перебора
    py -X utf8 cli.py --ascii --no-color         — вывод без юникода и красок
    py -X utf8 cli.py --studies                  — отчёт по базе этюдов (arves.org)
    py -X utf8 cli.py --study 12                 — играть этюд №12 из базы
    py -X utf8 cli.py --study случайный --study-wish light
                                                 — случайный этюд попроще
    py -X utf8 cli.py --study случайный --study-search "Pervakov 2010"

Ход в партии пишут шахматной нотацией (e4, exd5, O-O, e8=Q) или UCI (e2e4, e7e8q).
Команды в партии: help, ходы, fen, движок, подсказка, анализ, отменить, новый,
расстановка, этюды, этюд, решение, снять этюд, pgn, выход.
"""
from __future__ import annotations

import argparse
import os
import sys
import time

import engine
import rules
import studies

PIECE_GLYPHS = {
    "K": "\u2654", "Q": "\u2655", "R": "\u2656", "B": "\u2657", "N": "\u2658", "P": "\u2659",
    "k": "\u265a", "q": "\u265b", "r": "\u265c", "b": "\u265d", "n": "\u265e", "p": "\u265f",
}
PIECE_ASCII = {
    "K": "K", "Q": "Q", "R": "R", "B": "B", "N": "N", "P": "P",
    "k": "k", "q": "q", "r": "r", "b": "b", "n": "n", "p": "p",
}

RESET = "\x1b[0m"
COLOR_WHITE = "\x1b[97m"
COLOR_BLACK = "\x1b[38;5;244m"
COLOR_DIM = "\x1b[38;5;246m"
COLOR_WARN = "\x1b[38;5;208m"
COLOR_GOOD = "\x1b[38;5;78m"


def set_color(enabled: bool) -> None:
    """Выключить ANSI, если консоль их не рисует или попросили --no-color."""
    global RESET, COLOR_WHITE, COLOR_BLACK, COLOR_DIM, COLOR_WARN, COLOR_GOOD
    if not enabled:
        RESET = COLOR_WHITE = COLOR_BLACK = COLOR_DIM = COLOR_WARN = COLOR_GOOD = ""


def clean_input(text: str) -> str:
    """Снять пробелы и случайный BOM (бывает при перенаправлении ввода)."""
    return text.replace("\ufeff", "").strip()


# ---------------------------------------------------------------------------
# Вывод доски
# ---------------------------------------------------------------------------

def unicode_ok() -> bool:
    """Может ли текущая консоль нарисовать шахматные символы."""
    encoding = getattr(sys.stdout, "encoding", "") or ""
    try:
        "\u265a".encode(encoding)
    except (UnicodeEncodeError, LookupError):
        return False
    return True


class Renderer:
    """Текстовая доска: юникод или латиница, с красками или без."""

    def __init__(self, use_unicode: bool):
        self.glyphs = PIECE_GLYPHS if use_unicode else PIECE_ASCII

    def _paint(self, letter: str, text: str) -> str:
        if not letter:
            return text
        code = COLOR_WHITE if letter.isupper() else COLOR_BLACK
        return code + text + RESET

    def board(self, pos: rules.Position, *, flipped: bool = False) -> str:
        """Доска в рамке: ранги сверху вниз, буквы файлов снизу."""
        ranks = range(7, -1, -1) if not flipped else range(0, 8)
        files = range(7, -1, -1) if flipped else range(0, 8)
        border = "  +" + "---+" * 8
        labels = "    " + " ".join(rules.FILES[fl] for fl in files)
        out: list[str] = [border]
        for rank in ranks:
            cells: list[str] = []
            for fl in files:
                letter = pos.board[rules.sq_of(fl, rank)]
                if letter:
                    cells.append(" " + self._paint(letter, self.glyphs[letter]) + " ")
                else:
                    cells.append("   ")
            out.append(f"{rank + 1} |" + "|".join(cells) + "|")
        out.append(border)
        out.append(labels)
        return "\n".join(out)


def print_status(pos: rules.Position) -> None:
    side = "белые" if pos.white_to_move else "чёрные"
    marks: list[str] = [f"ход: {side}"]
    if pos.in_check():
        marks.append(COLOR_WARN + "шах!" + RESET)
    kings = (pos.king_square(rules.WHITE) >= 0 and pos.king_square(rules.BLACK) >= 0)
    result = pos.game_result() if kings else None
    if result:
        marks.append(COLOR_GOOD + f"итог: {result_text(result)}" + RESET)
    castling = " ".join(sorted(pos.castling)) or "нет"
    marks.append(f"рокировки: {castling}")
    if pos.ep is not None:
        marks.append(f"взятие на проходе: {rules.sq_name(pos.ep)}")
    print(" · ".join(marks))
    print(COLOR_DIM + f"FEN: {pos.fen()}" + RESET)


def result_text(result: str) -> str:
    return {"1-0": "победили белые", "0-1": "победили чёрные",
            "1/2-1/2": "ничья (материала недостаточно, пат или 50 ходов)"}.get(result, result)


# ---------------------------------------------------------------------------
# Чтение хода
# ---------------------------------------------------------------------------

def read_move(pos: rules.Position, raw: str) -> rules.Move | None:
    """Превратить строку пользователя в легальный ход (или объяснить ошибку)."""
    text = clean_input(raw)
    if not text:
        return None
    try:
        move = pos.resolve(text)
    except ValueError:
        print(COLOR_WARN + f"  «{text}» — не получается. Нужен ход вроде e4, exd5, O-O, "
                           f"e8=Q или e2e4." + RESET)
        return None
    if move not in pos.legal_moves():
        print(COLOR_WARN + f"  {pos.san(move)} невозможен: так нельзя." + RESET)
        return None
    return move


def print_moves(pos: rules.Position) -> None:
    legal = pos.legal_moves()
    if not legal:
        print("  легальных ходов нет.")
        return
    sans = sorted(pos.san(move) for move in legal)
    for i in range(0, len(sans), 8):
        print("  " + "  ".join(sans[i:i + 8]))


# ---------------------------------------------------------------------------
# Движок
# ---------------------------------------------------------------------------

class EngineSession:
    """Движок запускается один раз и живёт до конца партии."""

    def __init__(self, args: argparse.Namespace):
        self.args = args
        self.eng: engine.Stockfish | None = None
        self.level_key = args.level
        self.time_ms = args.time
        #: --time 0 — вариант «до кнопки»: движок думает без ограничения, пока его
        #: не позовут второй раз (команда «движок» или Enter в свой ход)
        self.open_time = engine.unlimited_move_time(args.time)
        #: для анализа и подсказки нужен конкретный срок — «до кнопки» там не годится
        self.asked_time_ms = self.time_ms if not self.open_time else 2000
        #: знаки оценки требуют второй вариант, поэтому движку ставим >=2 MPV,
        #: когда режим знаков включён (иначе просим ровно один вариант — быстрее)
        self.wide_multipv = max(2, self.args.multipv) if getattr(args, "marks", False) else 1
        #: позиция, по которой движок сейчас думает без ограничения (пусто — не думает)
        self.thinking_fen = ""
        #: куда сообщать о каждом завершённом поиске (нужно знакам оценки ходов)
        self.on_status: Callable[[engine.EngineStatus], None] | None = None

    def client(self) -> engine.Stockfish:
        if self.eng is None:
            fairy = bool(getattr(self.args, "fairy", False))
            kind = "fairy" if fairy else "stockfish"
            path = engine.find_engine(self.args.stockfish, kind=kind)
            self.eng = engine.Stockfish(path, threads=self.args.threads,
                                        hash_mb=self.args.hash, multipv=max(1, self.args.multipv),
                                        movetime_ms=self.asked_time_ms, level_key=self.level_key,
                                        fairy=fairy)
            self.eng.start()
            limit = ("думает без ограничения" if self.open_time
                     else f"{self.asked_time_ms} мс на ход")
            print(f"движок: {self.eng.engine_name()} · уровень {self.eng.level.name} · "
                  f"{limit} · {self.eng.threads} поток(а) · {self.eng.hash_mb} МБ")
        return self.eng

    def search(self, pos: rules.Position, *, multipv: int | None = None) -> engine.EngineStatus:
        eng = self.client()
        eng.search(pos.fen(), movetime_ms=self.asked_time_ms, multipv=multipv)
        eng.wait_bestmove(timeout=max(30.0, self.asked_time_ms / 1000.0 * 6))
        status = eng.poll()
        if self.on_status is not None:
            self.on_status(status)      # строки поиска нужны для знаков оценки ходов
        return status

    # --- расчёт без ограничения времени ---------------------------------
    def drop_thinking(self) -> None:
        """Позиция изменилась — незавершённый расчёт больше не нужен."""
        if self.eng is not None and self.thinking_fen:
            self.eng.stop()
            self.eng.wait_bestmove(timeout=8.0)
            self.eng.poll()
        self.thinking_fen = ""

    def start_open_thinking(self, pos: rules.Position) -> None:
        self.thinking_fen = pos.fen()
        self.client().search(pos.fen(), infinite=True, multipv=max(1, self.wide_multipv))

    def finish_open_thinking(self, pos: rules.Position) -> engine.EngineStatus:
        """Попросить движка закончить обдумывание и дождаться его хода."""
        eng = self.client()
        self.thinking_fen = ""
        eng.stop()
        eng.wait_bestmove(timeout=25.0)
        status = eng.poll()
        if self.on_status is not None:
            self.on_status(status)      # строки этого расчёта закрывают знак хода движка
        return status

    def engine_turn(self, pos: rules.Position) -> rules.Move | None:
        """Команда «движок»: в режиме без лимита первая — начать думать, вторая — сыграть."""
        if not self.open_time:
            return self.bestmove(pos)
        if self.thinking_fen != pos.fen():
            self.drop_thinking()
            self.start_open_thinking(pos)
            print("  движок думает без ограничения времени — напиши «движок» ещё раз, "
                  "чтобы он сыграл найденное")
            return None
        status = self.finish_open_thinking(pos)
        if not status.best:
            print(COLOR_WARN + "  движок не назвал ход" + RESET)
            return None
        try:
            return pos.resolve(status.best)
        except ValueError:
            print(COLOR_WARN + f"  движок предложил невозможный ход {status.best}" + RESET)
            return None

    def bestmove(self, pos: rules.Position) -> rules.Move | None:
        status = self.search(pos, multipv=max(1, self.wide_multipv))
        if not status.best:
            print(COLOR_WARN + "  движок не назвал ход" + RESET)
            return None
        try:
            return pos.resolve(status.best)
        except ValueError:
            print(COLOR_WARN + f"  движок предложил невозможный ход {status.best}" + RESET)
            return None

    def analyze(self, pos: rules.Position) -> None:
        status = self.search(pos, multipv=max(2, self.args.multipv))
        side = pos.side_to_move()
        primary = engine.score_phrase(status.primary, side) if status.primary else "—"
        print(f"  оценка (взгляд белых): {primary} · глубина {status.depth} · "
              f"узлов {status.nodes:,} · {status.nps:,} узлов/с".replace(",", " "))
        for index, line in enumerate(status.lines, 1):
            variant = engine.san_pv(pos, line.pv)
            print(f"  {index}. {engine.score_phrase(line, side):<26} {variant}")

    def quit(self) -> None:
        if self.eng is not None:
            self.eng.quit()
            self.eng = None


# ---------------------------------------------------------------------------
# Расстановка фигур в терминале
# ---------------------------------------------------------------------------

class TextSetup:
    """Редактор позиции командами: `e4 Q`, `e7 k`, `d5 -`, `e2 e4`, `цвет e4`, `рокировка wk`, `ок`."""

    def __init__(self, pos: rules.Position, renderer: Renderer):
        self.board = list(pos.board)
        self.white_to_move = pos.white_to_move
        self.castling = set(pos.castling)
        self.renderer = renderer

    def position(self) -> rules.Position:
        return rules.Position(board=list(self.board), white_to_move=self.white_to_move,
                              castling=frozenset(self.castling))

    @staticmethod
    def as_square(name: str) -> int | None:
        """Если слово похоже на клетку доски — вернуть её индекс."""
        try:
            return rules.name_to_sq(name)
        except ValueError:
            return None

    def move_piece(self, source: int, target: int) -> None:
        """Перенести фигуру; то, что стояло на целевой клетке, убирается."""
        letter = self.board[source]
        if self.board[target]:
            print(f"  на {rules.sq_name(target)} уже стояла {self.board[target]} — она убрана")
        self.board[source] = ""
        self.board[target] = letter

    def show(self) -> None:
        print(self.renderer.board(self.position()))
        print_status(self.position())

    def apply(self, raw: str) -> bool:
        parts = raw.split()
        command = parts[0].lower()
        if command in ("ok", "готово", "играть"):
            return False
        if command in ("start", "начало"):
            start = rules.parse_fen(rules.START_POSITION_FEN)
            self.board = list(start.board)
            self.white_to_move, self.castling = True, set(start.castling)
            return True
        if command in ("clear", "очистить"):
            self.board = list(rules.Position.empty().board)
            self.castling = set()
            return True
        if command in ("turn", "ход"):
            side = parts[1].lower() if len(parts) > 1 else ""
            self.white_to_move = side not in ("b", "black", "ч", "чёрные", "черные")
            return True
        if command in ("рокировка", "castle"):
            for tag in parts[1:]:
                key = tag.lower()
                full = {"wk": "WK", "wq": "WQ", "bk": "BK", "bq": "BQ"}.get(key)
                if full is None:
                    print(f"  непонятная рокировка «{tag}»: нужно wk, wq, bk или bq")
                    return True
                if full in self.castling:
                    self.castling.discard(full)
                else:
                    self.castling.add(full)
            return True
        if command in ("infer", "auto"):
            self.castling = set(rules.infer_castling(self.position()))
            print("  права рокировки определены по расположению королей и ладей")
            return True
        if command in ("move", "перенести", "сдвинуть"):
            if len(parts) < 3:
                print("  перенос: e2 e4 (или перенести e2 e4)")
                return True
            try:
                source, target = rules.name_to_sq(parts[1]), rules.name_to_sq(parts[2])
            except ValueError:
                print(f"  нужно два поля доски, вроде: {parts[1]} {parts[2]}")
                return True
            if not self.board[source]:
                print(f"  на {parts[1]} нет фигуры")
                return True
            self.move_piece(source, target)
            return True
        if command in ("color", "цвет"):
            if len(parts) < 2:
                print("  смена цвета: цвет e4")
                return True
            try:
                sq = rules.name_to_sq(parts[1])
            except ValueError:
                print(f"  «{parts[1]}» — не поле доски (нужно вроде e4)")
                return True
            letter = self.board[sq]
            if not letter:
                print(f"  на {parts[1]} нет фигуры")
                return True
            self.board[sq] = letter.swapcase()
            return True
        if len(parts) >= 2:
            try:
                sq = rules.name_to_sq(parts[0])
            except ValueError:
                print(f"  «{parts[0]}» — не поле доски (нужно вроде e4)")
                return True
            piece = parts[1]
            if piece in ("-", "x", "."):
                self.board[sq] = ""
                return True
            target = self.as_square(piece)
            if target is not None:
                # вторая клетка — это перенос фигуры: e2 e4
                if not self.board[sq]:
                    print(f"  на {parts[0]} нет фигуры")
                    return True
                self.move_piece(sq, target)
                return True
            kind = piece.upper()
            if kind not in rules.PIECE_KINDS or len(piece) != 1:
                print("  фигура: K Q R B N P (прописная — белая, строчная — чёрная), "
                      "«-» чтобы убрать, вторая клетка (e2 e4) чтобы перенести")
                return True
            self.board[sq] = kind if piece.isupper() else kind.lower()
            return True
        print("  команды: e4 Q · e7 k · d5 - · e2 e4 (перенести) · цвет e4 (сменить цвет) · "
              "ход b · рокировка wk · auto · start · clear · ок")
        return True


def run_setup(renderer: Renderer, *, fairy: bool = False) -> rules.Position | None:
    print("Расстановка. Примеры: e4 Q (белый ферзь на e4), e7 k (чёрный король), d5 - (убрать), "
          "e2 e4 (перенести), цвет e4 (сменить цвет), ход b, рокировка wk, auto, start, clear, ок.")
    editor = TextSetup(rules.Position.starting(), renderer)
    editor.show()
    while True:
        try:
            raw = clean_input(input("фигуры> "))
        except EOFError:
            return None
        if not raw:
            editor.show()
            continue
        if not editor.apply(raw):
            break
        editor.show()
    pos = editor.position()
    problems = rules.fen_hard_problems(pos.fen(), fairy=fairy)
    if problems:
        print(COLOR_WARN + "позиция не годится для партии:" + RESET)
        for problem in problems:
            print(f"  — {problem}")
        if rules.over_standard_limits(pos.fen()):
            print("  это играет Fairy-Stockfish: запусти с --fairy, "
                  + engine.ENGINE_DOWNLOADS["fairy"])
        return None
    return pos


# ---------------------------------------------------------------------------
# База этюдов (модуль studies, собрание arves.org)
# ---------------------------------------------------------------------------

#: ключи отбора этюдов: ключ → подпись для вывода
STUDY_WISHES = dict(studies.WISH_OPTIONS)


class StudyBook:
    """Доступ к базе этюдов из терминальной партии: отбор, список, взятие этюда."""

    def __init__(self, search: str = "", wish: str = "any") -> None:
        self.search = search
        self.wish = wish if wish in STUDY_WISHES else "any"
        self._pool: list[studies.Study] | None = None
        self.error = ""

    def pool(self) -> list[studies.Study]:
        if self._pool is None:
            try:
                self._pool = studies.load_studies()
            except (OSError, ValueError) as exc:
                self.error = str(exc)
                self._pool = []
        return self._pool

    def items(self) -> list[studies.Study]:
        return studies.filter_studies(self.pool(), text=self.search, wish=self.wish)

    def complain(self) -> None:
        print(COLOR_WARN + "  база этюдов недоступна: "
              + (self.error or "нет файла " + studies.INDEX_FILE.name) + RESET)
        print("  собери её: py -X utf8 Данные\\собрать-этюды.py")

    def show(self, limit: int = 20) -> None:
        if not self.pool():
            self.complain()
            return
        items = self.items()
        print("этюдов в базе %d · отобрано %d (%s)%s" % (
            len(self.pool()), len(items), STUDY_WISHES[self.wish],
            (" · поиск: " + self.search) if self.search else ""))
        for study in studies.page_of(items, 0, limit):
            print("  %s — %s" % (study.row_label(), study.row_note()))
        if len(items) > limit:
            print("  ... ещё %d; взять этюд: «этюд <номер>» или «этюд случайный»"
                  % (len(items) - limit))

    def take(self, argument: str) -> studies.Study | None:
        """Взять этюд по номеру из базы или случайный из текущего отбора."""
        if not self.pool():
            self.complain()
            return None
        text = argument.strip().lower()
        if not text or text in ("случайный", "random", "рандом"):
            return studies.random_study(self.pool(), text=self.search, wish=self.wish)
        try:
            number = int(text)
        except ValueError:
            return None
        return studies.study_by_number(self.pool(), number)


def announce_study(study: studies.Study) -> None:
    """Карточка взятого этюда и то, что от человека требуется."""
    print(COLOR_GOOD + study.card() + RESET)
    print("цель этюда: %s · решают %s · FEN: %s"
          % (study.wish_phrase(), "белые" if study.solver_white else "чёрные", study.fen))
    print("решение не подсказываем: команда «решение» покажет линию, если зашёл тупик")


def study_command(raw: str, *words: str) -> str | None:
    """Аргумент команды этюдов: «этюд 12» → «12», голое «этюд» → «», иное → None."""
    text = raw.strip()
    head = text.lower().split(" ", 1)[0]
    if head not in words:
        return None
    return text[len(head):].strip()


def print_study_progress(study: studies.Study, game: rules.GameRecord, seen: dict) -> None:
    """Сообщить об изменении сверки партии с решением этюда."""
    if not game.sans:
        return
    match = studies.match_line(study, game.sans)
    key = (match.matched, match.diverged, match.solved)
    if seen.get("key") == key:
        return
    seen["key"] = key
    print((COLOR_WARN if match.diverged else COLOR_GOOD) + "этюд: " + match.phrase() + RESET)


# ---------------------------------------------------------------------------
# Партия
# ---------------------------------------------------------------------------

HELP = """ход — e4, exd5, O-O, O-O-O, e8=Q, e2e4 (нужен легальный ход)
ходы        — список легальных ходов
fen <текст> — загрузить позицию из FEN
движок      — сходить за сторону, которой сейчас ходить
              (при --time 0: первый «движок» начинает бесконечный расчёт,
               второй завершает обдумывание и играется найденное)
подсказка   — показать варианты движка, но ходить самому
анализ      — оценка и несколько вариантов
отменить    — отменить последний ход (и ответ движка)
знаки       — включить/выключить знаки оценки ходов (!!  !  !?  ?!  ?  ??);
              при включении разметить уже сыгранные ходы движком
новый       — начать заново с той же позиции
расстановка — заново расставить фигуры
этюды [слово] — список этюдов (собрание arves.org); слово «все» снимает поиск
этюд <номер|случайный> — начать партию из позиции этюда (решает нужная сторона)
решение      — показать решение взятого этюда целиком
снять этюд   — продолжить эту же позицию без сверки с этюдом
pgn         — показать партию в нотации PGN
выход       — завершить партию"""


class MoveMarks:
    """Знаки оценки сыгранных ходов в консоли: !! ! !? ?! ? ??

    Знаку нужны строки info обеих позиций — до хода и после него. Класс запоминает
    строки каждого поиска движка: одна позиция закрывает «после» предыдущего полухода
    и «до» следующего, поэтому на полуход приходится один расчёт, а не два.
    """

    def __init__(self, session: EngineSession, enabled: bool) -> None:
        self.session = session
        self.enabled = enabled
        #: fen -> строки info самого глубокого поиска этой позиции
        self.seen: dict[str, list[engine.InfoLine]] = {}
        self.session.on_status = self.note

    def note(self, status: engine.EngineStatus) -> None:
        """Запомнить строки завершённого поиска, если он был полным и глубоким."""
        lines = list(status.lines[:3])
        if not self.enabled or not lines or lines[0].depth < engine.MARK_MIN_DEPTH:
            return
        if not self.strong_now():
            return        # расчёт ослабленного движка меркой качества хода не является
        keep = self.seen.get(status.search_fen)
        if keep is not None and (keep[0].depth > lines[0].depth
                                 or (keep[0].depth == lines[0].depth and len(keep) >= len(lines))):
            return
        self.seen[status.search_fen] = lines
        while len(self.seen) > engine.MARK_CACHE_SIZE:
            self.seen.pop(next(iter(self.seen)))

    def strong_now(self) -> bool:
        """Движок сейчас играет в полную силу (именно так и оценивают сыгранные ходы)."""
        return bool(self.session.eng and self.session.eng.level.key == engine.FULL_LEVEL_KEY)

    def search_full(self, pos: rules.Position) -> None:
        """Досчитать позицию в полную силу и вернуть настройку силы обратно."""
        eng = self.session.client()
        previous = eng.level.key
        eng.set_level(engine.FULL_LEVEL_KEY)
        try:
            self.session.search(pos, multipv=max(2, self.session.args.multipv))
        finally:
            eng.set_level(previous)

    def lines(self, pos: rules.Position) -> list[engine.InfoLine]:
        """Строки info позиции: из памяти, а если их нет — досчитать у движка."""
        fen = pos.fen()
        found = self.seen.get(fen)
        if found is not None and len(found) > 1:
            return found
        if not self.enabled:
            return found or []
        self.search_full(pos)
        return self.seen.get(fen, [])

    def terminal(self, pos: rules.Position) -> engine.InfoLine | None:
        """Оценка позиции, где уже нет ходов: движок такую отвергает, ставим оценку сами."""
        if pos.game_result() is None:
            return None
        if pos.in_check():
            return engine.InfoLine(depth=engine.MARK_MIN_DEPTH, multipv=1, score_mate=-1)
        return engine.InfoLine(depth=engine.MARK_MIN_DEPTH, multipv=1, score_cp=0)

    def judge(self, before: rules.Position, move: rules.Move,
              after: rules.Position) -> engine.Judgement:
        """Знак сыгранного хода по строкам info обеих позиций."""
        if not self.enabled:
            return engine.Judgement()
        before_lines = self.lines(before)
        closed = self.terminal(after)
        after_lines = [] if closed is not None else self.lines(after)
        after_line = closed if closed is not None else (after_lines[0] if after_lines else None)
        if not before_lines or after_line is None:
            return engine.Judgement(note="нужен расчёт обеих позиций: до хода и после него")
        return engine.judge_move(before_lines, after_line, move.uci())

    def remark(self, game: rules.GameRecord) -> list[str]:
        """Разметить заново уже сыгранную партию (после команды «знаки»)."""
        glyphs: list[str] = []
        pos = rules.parse_fen(game.start_fen)
        for move in game.moves:
            glyphs.append(self.judge(pos, move, pos.make_move(move)).glyph)
            pos = pos.make_move(move)
        game.marks = list(glyphs)
        return glyphs


def marked_movetext(game: rules.GameRecord) -> str:
    """Партия текстом, где после полухода стоит его оценочный знак, если он есть."""
    out: list[str] = []
    pos = rules.parse_fen(game.start_fen)
    for index, san in enumerate(game.sans):
        if pos.white_to_move:
            out.append(f"{pos.fullmove}.")
        glyph = game.marks[index] if index < len(game.marks) else ""
        out.append(san + glyph)
        pos = pos.make_move(pos.parse_san(san))
    return " ".join(out)


def play(args: argparse.Namespace, renderer: Renderer, start: rules.Position,
         study: studies.Study | None = None, book: StudyBook | None = None) -> int:
    session = EngineSession(args)
    game = rules.GameRecord(start)
    marks = MoveMarks(session, bool(getattr(args, "marks", False)))
    if marks.enabled:
        print("знаки ходов включены: " + engine.MARK_LEGEND)
    human = rules.BLACK if args.side == "black" else rules.WHITE
    flipped = args.flip or args.side == "black"
    book = book or StudyBook(getattr(args, "study_search", ""), getattr(args, "study_wish", "any"))
    progress: dict = {}
    if study is not None and not study.solver_white and args.side == "white":
        human = rules.BLACK
        flipped = not flipped
        print("в этом этюде решают чёрные: играешь чёрными "
              "(верни себе белых: запусти с --side white)")

    def push(before: rules.Position, move: rules.Move, san: str) -> None:
        """Сделать полуход и тут же назвать его оценочный знак, если режим знаков включён."""
        verdict = marks.judge(before, move, before.make_move(move))
        game.apply(move, san, verdict.glyph)
        if verdict.glyph:
            color = COLOR_GOOD if verdict.glyph in engine.MARK_GOOD_GLYPHS else COLOR_WARN
            print(f"  {COLOR_DIM}знак хода:{RESET} {color}{san} {verdict.phrase}{RESET}")

    try:
        while True:
            pos = game.position
            if session.thinking_fen and session.thinking_fen != pos.fen():
                session.drop_thinking()      # позиция изменилась — расчёт снимаем
            print()
            print(renderer.board(pos, flipped=flipped))
            if game.moves:
                last = game.moves[-1]
                glyph = game.marks[-1] if len(game.marks) == len(game.moves) else ""
                print(COLOR_DIM + f"последний ход: {game.last_san()}{glyph} "
                                  f"({rules.sq_name(last.from_)}->{rules.sq_name(last.to)})" + RESET)
            print_status(pos)
            if study is not None:
                print_study_progress(study, game, progress)
            result = pos.game_result()
            if result:
                print(COLOR_GOOD + f"партия окончена: {result_text(result)}" + RESET)
                break
            if pos.side_to_move() != human:
                if session.open_time:
                    session.start_open_thinking(pos)
                    try:
                        answer = clean_input(input(
                            "движок думает без ограничения — нажми Enter, "
                            "чтобы он сыграл найденное (стоп — отменить расчёт)> "))
                    except EOFError:
                        break
                    if answer.lower() in ("стоп", "stop", "выход", "quit", "exit", "q"):
                        session.drop_thinking()
                        if answer.lower() in ("выход", "quit", "exit", "q"):
                            break
                        continue
                    status = session.finish_open_thinking(pos)
                    move = None
                    if status.best:
                        try:
                            move = pos.resolve(status.best)
                        except ValueError:
                            print(COLOR_WARN + "  движок предложил невозможный ход " +
                                  status.best + RESET)
                    if move is None:
                        print(COLOR_WARN + "  движок не назвал ход" + RESET)
                        break
                    san = pos.san(move)
                    print(f"движок играет {COLOR_GOOD}{san}{RESET}")
                    push(pos, move, san)
                    continue
                move = session.bestmove(pos)
                if move is None:
                    break
                san = pos.san(move)
                print(f"движок играет {COLOR_GOOD}{san}{RESET}")
                push(pos, move, san)
                continue
            try:
                raw = clean_input(input("ваш ход> "))
            except EOFError:
                break
            command = raw.lower()
            if command in ("выход", "quit", "exit", "q"):
                break
            if command in ("help", "помощь", "?"):
                print(HELP)
                continue
            if command in ("ходы", "moves"):
                print_moves(pos)
                continue
            if command in ("fen", "фен"):
                text = raw[len(command):].strip()
                if not text:
                    continue
                try:
                    loaded = rules.parse_fen(text)
                except ValueError as exc:
                    print(COLOR_WARN + f"  {exc}" + RESET)
                    continue
                problems = rules.fen_hard_problems(text, fairy=session.args.fairy)
                if problems:
                    print(COLOR_WARN + "  " + "; ".join(problems) + RESET)
                    continue
                game = rules.GameRecord(loaded)
                continue
            if command in ("новый", "new"):
                game = rules.GameRecord(rules.parse_fen(game.start_fen))
                continue
            if command in ("отменить", "undo"):
                undone = 0
                while undone < 2 and game.undo() is not None:
                    undone += 1
                continue
            if command in ("знаки", "marks"):
                marks.enabled = not marks.enabled
                #: второй вариант нужен движку, только когда знаки включены
                session.wide_multipv = max(2, args.multipv) if marks.enabled else 1
                if marks.enabled:
                    print("знаки ходов включены: " + engine.MARK_LEGEND)
                    marks.remark(game)
                else:
                    game.marks = ["" for _ in game.sans]
                    print("знаки ходов выключены")
                print("  " + (marked_movetext(game) or "ходов пока нет"))
                continue
            if command in ("pgn",):
                print(game.pgn(pos.game_result() or "*"))
                continue
            if command in ("расстановка", "setup"):
                fresh = run_setup(renderer, fairy=session.args.fairy)
                if fresh is not None:
                    game = rules.GameRecord(fresh)
                continue
            if command in ("анализ", "analyze"):
                session.analyze(pos)
                continue
            if command in ("движок", "engine"):
                move = session.engine_turn(pos)
                if move is None and session.thinking_fen == pos.fen():
                    continue      # движок начал думать: команда ещё раз — и он сыграет
                if move is None:
                    break
                san = pos.san(move)
                print(f"движок играет {COLOR_GOOD}{san}{RESET}")
                push(pos, move, san)
                continue
            if command in ("подсказка", "hint"):
                session.analyze(pos)
                continue
            wanted = study_command(raw, "этюды", "studies")
            if wanted is not None:
                if wanted:
                    book.search = "" if wanted.lower() in ("все", "all") else wanted
                book.show()
                continue
            wanted = study_command(raw, "этюд", "study")
            if wanted is not None:
                taken = book.take(wanted)
                if taken is None:
                    print(COLOR_WARN + "  этюд не найден: «этюды» покажет список" + RESET)
                    continue
                study = taken
                progress = {}
                game = rules.GameRecord(rules.parse_fen(taken.fen))
                human = rules.BLACK if args.side == "black" else (
                    rules.WHITE if taken.solver_white else rules.BLACK)
                flipped = args.flip or (human == rules.BLACK)
                if not taken.solver_white and args.side == "white":
                    print("в этом этюде решают чёрные: играешь чёрными "
                          "(верни себе белых: запусти с --side white)")
                announce_study(taken)
                continue
            if command in ("решение", "solution"):
                if study is None:
                    print("этюд не взят: «этюд случайный» возьмёт первый попавшийся")
                else:
                    print(study.card())
                    print("решение: " + study.solution_phrase(200))
                continue
            if command in ("снять этюд", "unstudy"):
                study = None
                progress = {}
                print("этюд снят: играем эту позицию без сверки с решением")
                continue
            move = read_move(pos, raw)
            if move is None:
                continue
            push(pos, move, pos.san(move))
    except KeyboardInterrupt:
        print("\nпрервано")
    finally:
        session.quit()

    final = game.position.game_result() or "*"
    print()
    print("партия: " + (marked_movetext(game) or "не было сделано ни одного хода"))
    print(f"итог: {final} · FEN: {game.position.fen()}")
    return 0


# ---------------------------------------------------------------------------
# Оценочные режимы
# ---------------------------------------------------------------------------

def run_analyze(args: argparse.Namespace) -> int:
    try:
        pos = rules.parse_fen(args.fen)
    except ValueError as exc:
        print(f"FEN не разобран: {exc}")
        return 2
    for problem in rules.fen_problems(args.fen):
        print(f"замечание: {problem}")
    session = EngineSession(args)
    try:
        session.analyze(pos)
    finally:
        session.quit()
    return 0


def run_perft(args: argparse.Namespace) -> int:
    depth_limit = max(1, args.perft)
    total_time = 0.0
    failures = 0
    for entry, max_depth, expected in rules.PERFT_POSITIONS:
        name, fen = entry.split(" ", 1)
        pos = rules.parse_fen(fen)
        for depth in range(1, min(depth_limit, max_depth) + 1):
            started = time.perf_counter()
            found = rules.perft(pos, depth)
            spent = time.perf_counter() - started
            total_time += spent
            want = expected[depth - 1]
            ok = found == want
            failures += 0 if ok else 1
            print(f"{name:<10} глубина {depth}: {found:>12,} "
                  f"{'OK' if ok else f'ОЖИДАЛОСЬ {want:,}'} "
                  f"({spent:.2f} с, {int(found / max(spent, 1e-9)):,} узлов/с)".replace(",", " "))
    print(f"\nитог: {'всё сошлось' if not failures else f'{failures} несовпадений'}, "
          f"{total_time:.1f} с")
    return 0 if not failures else 1


# ---------------------------------------------------------------------------
# Аргументы
# ---------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Терминальная игра в шахматы с Stockfish и произвольной позицией.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="Пример: py -X utf8 cli.py --fen \"4k3/8/8/8/8/8/8/R3K3 w - - 0 1\" --level club")
    parser.add_argument("--fen", default=rules.START_POSITION_FEN,
                        help="начальная позиция в FEN (можно задать и в партии командой fen)")
    parser.add_argument("--setup", action="store_true",
                        help="сначала расставить фигуры текстом")
    parser.add_argument("--study", default=None, metavar="НОМЕР|случайный",
                        help="играть этюд из базы (номер этюда или слово «случайный»)")
    parser.add_argument("--study-search", default="", metavar="СЛОВО",
                        help="отбор этюдов по автору, году или конкурсу")
    parser.add_argument("--study-wish", choices=tuple(STUDY_WISHES), default="any",
                        help="какие этюды брать: any — все, win — выигрыш, "
                             "draw — ничья, light — попроще")
    parser.add_argument("--studies", action="store_true",
                        help="показать отчёт по базе этюдов и выйти")
    parser.add_argument("--side", choices=("white", "black"), default="white",
                        help="каким цветом играть (по умолчанию белые)")
    parser.add_argument("--level", default="club",
                        help="уровень силы: " + ", ".join(engine.LEVEL_BY_KEY))
    parser.add_argument("--time", type=int, default=600,
                        help="миллисекунд на ход (0 — думать без ограничения: "
                             "расчёт завершается повторной командой «движок»)")
    parser.add_argument("--multipv", type=int, default=3, help="сколько вариантов показывать")
    parser.add_argument("--marks", action="store_true",
                        help="знаки оценки каждого сыгранного хода (!!  !  !?  ?!  ?  ??): "
                             "движок досчитывает позицию до хода и после него")
    parser.add_argument("--threads", type=int, default=0, help="потоков движка (0 = автоматически)")
    parser.add_argument("--hash", type=int, default=256, help="транспозиционная таблица, МБ")
    parser.add_argument("--stockfish", default=None,
                        help="путь к движку (stockfish или fairy-stockfish)")
    parser.add_argument("--fairy", action="store_true",
                        help="брать Fairy-Stockfish: он играет позиции вне обычных шахмат")
    parser.add_argument("--flip", action="store_true", help="перевернуть доску")
    parser.add_argument("--ascii", action="store_true", help="латынью вместо шахматных символов")
    parser.add_argument("--no-color", action="store_true", help="без цветного вывода")
    parser.add_argument("--analyze", action="store_true", help="только оценить позицию")
    parser.add_argument("--perft", type=int, default=0, help="проверить перебор на эталонах")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if os.name == "nt" and sys.stdout.isatty():
        os.system("")                       # включить ANSI-краски в консоли Windows
    if args.level not in engine.LEVEL_BY_KEY:
        print(f"нет такого уровня: {args.level} (есть {', '.join(engine.LEVEL_BY_KEY)})")
        return 2
    set_color(not args.no_color and sys.stdout.isatty())
    renderer = Renderer(use_unicode=(not args.ascii) and unicode_ok())
    if args.perft:
        return run_perft(args)
    if args.analyze:
        return run_analyze(args)
    if args.studies:
        return studies.main(["отчёт"])
    book = StudyBook(args.study_search, args.study_wish)
    study: studies.Study | None = None
    if args.study is not None:
        study = book.take(args.study)
        if study is None:
            print("этюд не найден: «%s» (справка: py -X utf8 studies.py отчёт)" % args.study)
            return 2
        if args.setup or args.fen != rules.START_POSITION_FEN:
            print("этюда достаточно: --fen и --setup в этом запуске не используются")
        start = rules.parse_fen(study.fen)
        announce_study(study)
        return play(args, renderer, start, study=study, book=book)
    if args.setup:
        start = run_setup(renderer, fairy=args.fairy)
        if start is None:
            return 2
    else:
        try:
            start = rules.parse_fen(args.fen)
        except ValueError as exc:
            print(f"FEN не разобран: {exc}")
            return 2
        problems = rules.fen_hard_problems(args.fen, fairy=args.fairy)
        if problems:
            print("позиция не годится для партии:")
            for problem in problems:
                print(f"  — {problem}")
            if rules.over_standard_limits(args.fen) and not args.fairy:
                print("это играет Fairy-Stockfish: запусти с --fairy, "
                      + engine.ENGINE_DOWNLOADS["fairy"])
            return 2
    return play(args, renderer, start)


if __name__ == "__main__":
    raise SystemExit(main())
