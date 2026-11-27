# -*- coding: utf-8 -*-
"""engine.py — UCI-клиент для Stockfish (и любого UCI-движка).

Мы не реализуем шахматный поиск: мы запускаем внешний движок по протоколу UCI
как обычный процесс, следим за строками info/bestmove и превращаем их в
оценку позиции, вариант (PV) и лучший ход.

Как это работает:
  * движок запускается отдельным процессом (stdout/stdin — PIPE);
  * отдельный поток-читатель складывает строки в очередь, чтобы интерфейс
    никогда не ждал движок и оставался отзывчивым;
  * gui.py за каждый кадр опрашивает очередь (poll) и обновляет оценку,
    глубину, узлы и вариант;
  * перед новым поиском всегда отправляется stop, иначе движок продолжает
    старый поиск (частая ошибка самописных UCI-обвязок).

Важно: quit отправляем только после bestmove — если закрыть stdin сразу,
движок оборвёт поиск на глубине 1.
"""

from __future__ import annotations

import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Sequence

import rules

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

# candidate paths for the binary (bin/stockfish.exe ships with the project)
PROJECT_DIR = Path(__file__).resolve().parent


class EngineError(RuntimeError):
    """Движок не найден, не ответил или завершил работу."""


# ---------------------------------------------------------------------------
# Уровни силы (Skill Level в Stockfish: 0..20; плюс ограничение по ELO,
# если движок поддерживает UCI_Elo)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Level:
    key: str
    name: str
    skill: int | None          # Skill Level, None = без ограничения
    movetime_ms: int           # базовое время хода
    depth: int | None = None   # альтернативное ограничение по глубине
    elo: int | None = None     # UCI_Elo, если движок умеет

    @property
    def label(self) -> str:
        if self.skill is None:
            return f"{self.name} (без ограничения)"
        return f"{self.name} (уровень {self.skill})"


LEVELS: list[Level] = [
    Level("novice", "Новичок", 1, 120, elo=1350),
    Level("beginner", "Любитель", 4, 200, elo=1500),
    Level("club", "Клубный", 8, 400, elo=1800),
    Level("fms", "Разрядник", 11, 700, elo=2100),
    Level("cms", "КМС", 14, 1000, elo=2350),
    Level("master", "Мастер", 17, 1500, elo=2600),
    Level("gm", "Гроссмейстер", 20, 2500),
    Level("full", "Stockfish целиком", None, 3000),
]

LEVEL_BY_KEY = {level.key: level for level in LEVELS}

#: Уровень без ограничений силы. Знаки оценки ходов имеют смысл только по полным
#: расчётам: на слабых уровнях движок сознательно ошибается, и его оценка уже не мерка.
FULL_LEVEL_KEY = "full"

#: Время хода 0 означает «думать без ограничения»: движок считает, пока его
#: явно не позовут (в окне — кнопка «Ход движка», в консоли — команда «движок»).
UNLIMITED_MOVE_TIME_MS = 0

TIME_PRESETS: list[tuple[str, int]] = [
    ("0.2 с", 200),
    ("0.5 с", 500),
    ("1 с", 1000),
    ("2 с", 2000),
    ("5 с", 5000),
    ("10 с", 10000),
    ("до кнопки", UNLIMITED_MOVE_TIME_MS),
]


def unlimited_move_time(movetime_ms: int | None) -> bool:
    """Ноль в настройке времени — это не «ноль миллисекунд», а расчёт без лимита."""
    return movetime_ms is None or int(movetime_ms) <= 0


def level_by_key(key: str) -> Level:
    return LEVEL_BY_KEY.get(key, LEVEL_BY_KEY["club"])


# ---------------------------------------------------------------------------
# Поиск бинарника
# ---------------------------------------------------------------------------

#: где взять движок: обычные шахматы и движок для вариантов
ENGINE_DOWNLOADS = {
    "stockfish": "https://stockfishchess.org/download/",
    "fairy": "https://fairy-stockfish.github.io/download/",
}
#: в каком поле настроек лежит явный путь для каждого вида движка
ENGINE_PATH_KEYS = {"stockfish": "stockfish_path", "fairy": "fairy_path"}


def engine_names(kind: str = "stockfish") -> tuple[str, ...]:
    """Имена бинарника: 'stockfish' или 'fairy-stockfish', на Windows ещё с .exe."""
    base = "fairy-stockfish" if kind == "fairy" else "stockfish"
    return (base + ".exe", base) if os.name == "nt" else (base,)


def find_engine(explicit: str | os.PathLike | None = None, *,
                kind: str = "stockfish") -> str:
    """Найти исполняемый файл движка.

    Порядок поиска: явный путь из настроек -> bin/<движок>(.exe) в проекте ->
    PATH -> типовые каталоги установки. Если ничего не найдено — понятная
    ошибка с инструкцией, где взять движок.

    kind="fairy" ищет Fairy-Stockfish: он играет позиции, которые обычный
    шахматный Stockfish не принимает (больше 16 фигур или 8 пешек у стороны).
    """
    label = "Fairy-Stockfish" if kind == "fairy" else "Stockfish"
    tried: list[str] = []
    if explicit:
        path = Path(explicit).expanduser()
        if path.is_file():
            return str(path)
        tried.append(str(path))

    for name in engine_names(kind):
        local = PROJECT_DIR / "bin" / name
        if local.is_file():
            return str(local)
        tried.append(str(local))
        sibling = PROJECT_DIR / name
        if sibling.is_file():
            return str(sibling)
        tried.append(str(sibling))

    for name in engine_names(kind):
        which = shutil.which(name)
        if which:
            return which
    tried.append("PATH/" + engine_names(kind)[-1])

    if kind != "fairy":
        for candidate in ("C:/Program Files/Stockfish/stockfish.exe",
                          "C:/Program Files (x86)/Stockfish/stockfish.exe",
                          os.path.expanduser("~/Stockfish/stockfish")):
            if os.path.isfile(candidate):
                return candidate
            tried.append(candidate)

    raise EngineError(
        f"не найден движок {label}. Проверенные пути: " + "; ".join(tried) +
        f". Скачайте сборку с {ENGINE_DOWNLOADS[kind]} и укажите путь "
        f"в настройках (поле {ENGINE_PATH_KEYS[kind]}) или положите exe в chess-py/bin/.")


def find_fairy(explicit: str | os.PathLike | None = None) -> str:
    """Путь к Fairy-Stockfish — движку для позиций вне стандартных шахмат."""
    return find_engine(explicit, kind="fairy")


def fairy_ready(explicit: str | os.PathLike | None = None) -> bool:
    """Установлен ли Fairy-Stockfish: им можно играть невозможные расстановки."""
    try:
        find_engine(explicit, kind="fairy")
    except EngineError:
        return False
    return True


# ---------------------------------------------------------------------------
# Разбор ответов движка
# ---------------------------------------------------------------------------

@dataclass
class InfoLine:
    """Одна строка info: глубина, оценка, вариант, статистика."""
    depth: int = 0
    seldepth: int = 0
    multipv: int = 1
    score_cp: int | None = None
    score_mate: int | None = None
    nodes: int = 0
    nps: int = 0
    time_ms: int = 0
    pv: list[str] = field(default_factory=list)
    lowerbound: bool = False
    upperbound: bool = False
    wdl: tuple[int, int, int] | None = None

    @property
    def score_text(self) -> str:
        if self.score_mate is not None:
            return f"мат в {abs(self.score_mate)}" if self.score_mate > 0 else f"мат в {abs(self.score_mate)} (нам)"
        if self.score_cp is None:
            return "—"
        value = self.score_cp / 100.0
        prefix = "+" if value > 0 else ("-" if value < 0 else "=")
        return f"{prefix}{abs(value):.2f}"

    def centipawns(self) -> int | None:
        """Оценка в сантипешках с точки зрения стороны, которой ходить."""
        if self.score_mate is not None:
            return 100000 * (1 if self.score_mate > 0 else -1)
        return self.score_cp


def score_phrase(line: InfoLine, side_to_move: int) -> str:
    """Оценка одной строкой «в глазах белых»: плюс — перевес белых, минус — чёрных.

    Stockfish считает скор от имени стороны, которой ходить, поэтому знак
    поправляется здесь: строка оценки не меняет смысл при передаче хода.
    """
    sign = 1 if side_to_move > 0 else -1
    mate = line.score_mate
    if mate is not None:
        signed = sign * mate
        moves = abs(signed)
        word = "ходов"
        if moves % 100 not in range(11, 15):
            if moves % 10 == 1:
                word = "ход"
            elif 2 <= moves % 10 <= 4:
                word = "хода"
        if signed > 0:
            return "мат чёрным за %d %s" % (moves, word)
        return "мат белым за %d %s" % (moves, word)
    centipawns = line.centipawns()
    if centipawns is None:
        return line.score_text
    signed = sign * centipawns
    if abs(signed) < 5:
        return "0.00 · равновесие"
    if signed > 0:
        return "+%.2f · перевес белых" % (signed / 100.0)
    return "%.2f · перевес чёрных" % (signed / 100.0)


INFO_RE_HEAD = re.compile(r"^info\s+depth\s+(\d+)")


def parse_info(line: str) -> InfoLine | None:
    """Разобрать строку 'info depth ... score cp ... pv ...'."""
    if line.startswith("info string") or not INFO_RE_HEAD.match(line):
        return None
    tokens = line.split()
    info = InfoLine()
    i = 1
    while i < len(tokens):
        token = tokens[i]
        try:
            if token == "depth":
                info.depth = int(tokens[i + 1]); i += 2
            elif token == "seldepth":
                info.seldepth = int(tokens[i + 1]); i += 2
            elif token == "multipv":
                info.multipv = int(tokens[i + 1]); i += 2
            elif token == "score":
                kind, value = tokens[i + 1], tokens[i + 2]
                if kind == "cp":
                    info.score_cp = int(value)
                elif kind == "mate":
                    info.score_mate = int(value)
                i += 3
            elif token == "nodes":
                info.nodes = int(tokens[i + 1]); i += 2
            elif token == "nps":
                info.nps = int(tokens[i + 1]); i += 2
            elif token == "time":
                info.time_ms = int(tokens[i + 1]); i += 2
            elif token == "wdl":
                info.wdl = (int(tokens[i + 1]), int(tokens[i + 2]), int(tokens[i + 3])); i += 4
            elif token == "lowerbound":
                info.lowerbound = True; i += 1
            elif token == "upperbound":
                info.upperbound = True; i += 1
            elif token == "pv":
                info.pv = [t for t in tokens[i + 1:] if re.match(r"^[a-h][1-8][a-h][1-8][qrbn]?$", t)]
                break
            else:
                i += 1
        except (ValueError, IndexError):
            return None
    if info.depth == 0:
        return None
    return info


@dataclass
class EngineStatus:
    """Текущее состояние поиска — то, что показывает интерфейс."""
    thinking: bool = False
    depth: int = 0
    nodes: int = 0
    nps: int = 0
    time_ms: int = 0
    lines: list[InfoLine] = field(default_factory=list)   # по multipv, лучшие сверху
    best: str = ""          # UCI-ход
    ponder: str = ""
    last_error: str = ""
    search_fen: str = ""    # позиция этого поиска: скор относится именно к ней
    search_side: int = 0    # кому ходить в ней (rules.WHITE / rules.BLACK)

    @property
    def primary(self) -> InfoLine | None:
        return self.lines[0] if self.lines else None

    @property
    def eval_text(self) -> str:
        line = self.primary
        return line.score_text if line else "—"

    @property
    def pv_texts(self) -> list[str]:
        return [" ".join(line.pv) for line in self.lines if line.pv]

    def clear_search(self) -> None:
        """Сброс перед новым поиском: ни строк, ни хода, ни прежней жалобы."""
        self.thinking = False
        self.depth = 0
        self.nodes = 0
        self.nps = 0
        self.time_ms = 0
        self.lines = []
        self.best = ""
        self.ponder = ""
        self.last_error = ""
        self.refused = ""


#: Stockfish пишет на плохую позицию «info string CRITICAL ERROR: ...».
#: Переводим его жалобы человеческим языком — иначе в окне вечное молчание.
COMPLAINT_PHRASES: tuple[tuple[str, str], ...] = (
    ("too many pieces for white", "движок не принял позицию: у белых больше 16 фигур"),
    ("too many pieces for black", "движок не принял позицию: у чёрных больше 16 фигур"),
    ("too many pawns", "движок не принял позицию: больше 8 пешек у одной стороны"),
    ("too many pieces", "движок не принял позицию: на доске больше 32 фигур"),
    ("no legal move", "у позиции нет легальных ходов — искать нечего"),
    ("illegal move", "движок отказался выполнять нелегальный ход"),
)


def complaint_text(line: str) -> str:
    """Жалоба движка в служебной строке — человеческими словами ('' — не жалоба)."""
    lowered = line.lower()
    if "error" not in lowered and "unsupported" not in lowered:
        return ""
    reason = line.split("Reason:", 1)[-1].strip().rstrip(". ")
    for needle, phrase in COMPLAINT_PHRASES:
        if needle in reason.lower():
            return phrase
    return "движок не принял позицию: " + (reason or line.strip())[:80]


# ---------------------------------------------------------------------------
# Знаки оценки хода: !!  !  !?  ?!  ?  ??
# ---------------------------------------------------------------------------

#: Сколько дать движку времени на короткий расчёт ради знака одного хода (мс)
MARK_SEARCH_MS = 600
#: Глубина, строки которой уже годятся, чтобы сравнить ход с лучшим продолжением
MARK_MIN_DEPTH = 5
#: Сколько позиций-снимков держать в памяти интерфейса (ходы партии плюс запас)
MARK_CACHE_SIZE = 48

#: Пороги разметки в сантипешках, где 100 = одна пешка
MARK_DUBIOUS_CP = 50          # «?!» — потеря от полпешки
MARK_MISTAKE_CP = 150         # «?»  — потеря от полутора пешек
MARK_BLUNDER_CP = 500         # «??» — потеря от пяти пешек
MARK_GOOD_GAP_CP = 150        # «!»  — лучший ход, а остальные теряли от полутора пешек
MARK_BRILLIANT_GAP_CP = 400   # «!!» — остальные теряли от четырёх пешек

#: как знаки называются человеческими словами
MARK_NAMES = {"!!": "выдающийся ход", "!": "хороший ход", "!?": "интересный ход",
              "?!": "сомнительный ход", "?": "ошибка", "??": "зевок"}

#: порядок от худшего знака к лучшему — нужен для легенд и подсчётов
MARK_ORDER = ("??", "?", "?!", "!?", "!", "!!")

#: знаки, которые означают удачный ход, а не ошибку (цвет и пояснение берутся отсюда)
MARK_GOOD_GLYPHS = ("!!", "!", "!?")

#: те же знаки в нотации PGN (коды NAG)
MARK_NAGS = rules.MOVE_MARK_NAGS

#: короткая легенда для подсказки в окне
MARK_LEGEND = "!! выдающийся · ! хороший · !? интересный · ?! сомнительный · ? ошибка · ?? зевок"


def pawns_phrase(centipawns: int) -> str:
    """Сколько пешек потеряно, человеческими словами с правильным окончанием."""
    value = round(abs(int(centipawns)) / 100.0, 2)
    whole = int(value)
    number = ("%.2f" % value).rstrip("0").rstrip(".").replace(".", ",")
    if abs(value - whole) > 0.001:
        word = "пешки"
    else:
        tail, tenth = whole % 10, whole % 100
        if 11 <= tenth <= 14:
            word = "пешек"
        elif tail == 1:
            word = "пешка"
        elif 2 <= tail <= 4:
            word = "пешки"
        else:
            word = "пешек"
    return number + " " + word


@dataclass
class Judgement:
    """Что движок сказал о сыгранном ходе: знак и почему именно такой."""
    glyph: str = ""
    loss_cp: int | None = None      # сколько потеряно по сравнению с лучшим ходом
    gap_cp: int | None = None       # насколько второй по оценке ход был хуже лучшего
    note: str = ""

    @property
    def nag(self) -> str:
        """Код NAG этого знака для PGN ('' — знака нет)."""
        return MARK_NAGS.get(self.glyph, "")

    @property
    def phrase(self) -> str:
        """Знак с пояснением одной строкой."""
        if not self.glyph:
            return self.note or "знака нет"
        return "%s — %s: %s" % (self.glyph, MARK_NAMES[self.glyph], self.note)


def judge_move(before_lines: Sequence[InfoLine], after_line: InfoLine | None,
               played_uci: str) -> Judgement:
    """Знак сыгранного хода по строкам info движка.

    before_lines — строки расчёта позиции ДО хода: первые строки лучшие, скор от
    имени того, кто ходил. after_line — лучшая строка расчёта позиции ПОСЛЕ
    сыгранного хода; её скор относится к противнику, поэтому знак разворачиваем.
    played_uci — ход, который реально сыграли.

    Мат считаем не «по красоте», а по факту: ±мат в сантипешках огромен (см.
    InfoLine.centipawns), поэтому зевок, ведущий к мату, сам падает в «??».
    """
    before = [line for line in before_lines if line.centipawns() is not None]
    if not played_uci or not before or after_line is None:
        return Judgement(note="нужен расчёт обеих позиций: до хода и после него")
    best = before[0]
    best_cp = best.centipawns()
    rank = next((index for index, line in enumerate(before)
                 if line.pv and line.pv[0] == played_uci), -1)
    after_cp = None if after_line.centipawns() is None else -after_line.centipawns()
    played_cp = before[rank].centipawns() if rank >= 0 else after_cp
    if played_cp is None:
        return Judgement(note="движок не назвал оценку сыгранного хода")

    loss = max(0, best_cp - played_cp)
    gap = 0 if len(before) < 2 else best_cp - before[1].centipawns()
    mate_was_available = best.score_mate is not None and best.score_mate > 0
    mate_delivered = ((after_line.score_mate is not None and after_line.score_mate < 0) or
                      (rank >= 0 and before[rank].score_mate is not None and
                       before[rank].score_mate > 0))
    mate_looked = ((after_line.score_mate is not None and after_line.score_mate > 0) or
                   (rank >= 0 and before[rank].score_mate is not None and
                    before[rank].score_mate < 0))
    mate_was_forced = best.score_mate is not None and best.score_mate < 0

    if mate_delivered and not mate_was_available:
        return Judgement("!!", loss, gap, "мат, которого раньше не было")
    if mate_delivered:
        return Judgement("!", loss, gap, "мат найден и сыгран")
    if mate_looked and not mate_was_forced:
        return Judgement("??", loss, gap, "после этого хода матуют нас")
    if mate_looked:
        return Judgement("", loss, gap, "мат неизбежен при лучшей игре — знака нет")
    if loss >= MARK_BLUNDER_CP:
        return Judgement("??", loss, gap, "потеря " + pawns_phrase(loss))
    if loss >= MARK_MISTAKE_CP:
        return Judgement("?", loss, gap, "потеря " + pawns_phrase(loss))
    if loss >= MARK_DUBIOUS_CP:
        return Judgement("?!", loss, gap, "потеря " + pawns_phrase(loss))
    if loss > 0:
        return Judgement("", loss, gap, "мелкая неточность: потеря " + pawns_phrase(loss))
    if rank == 0:
        if gap >= MARK_BRILLIANT_GAP_CP:
            return Judgement("!!", loss, gap,
                             "остальные теряли не меньше %s" % pawns_phrase(gap))
        if gap >= MARK_GOOD_GAP_CP:
            return Judgement("!", loss, gap, "остальные теряли %s" % pawns_phrase(gap))
        return Judgement("", loss, gap, "лучший по оценке, но выбор был не сложнее")
    return Judgement("!?", loss, gap, "движок держал другой ход первым, но потеря та же")


# ---------------------------------------------------------------------------
# Сам движок
# ---------------------------------------------------------------------------

class Stockfish:
    """Обёртка над UCI-движком: запуск, настройки, асинхронный поиск."""

    def __init__(self, path: str | os.PathLike | None = None, *, threads: int = 0,
                 hash_mb: int = 256, level_key: str = "club", movetime_ms: int = 500,
                 multipv: int = 2, name_hint: str = "", fairy: bool = False) -> None:
        self.kind = "fairy" if fairy else "stockfish"
        self.fairy = fairy
        self.path = find_engine(path, kind=self.kind)
        self.name_hint = name_hint or ("Fairy-Stockfish" if fairy else "Stockfish")
        self.threads = threads or min(4, (os.cpu_count() or 2))
        self.hash_mb = int(hash_mb)
        self.level = level_by_key(level_key)
        self.movetime_ms = int(movetime_ms)
        self.multipv = max(1, int(multipv))
        self.options: dict[str, str] = {}
        self.option_bounds: dict[str, tuple[int, int]] = {}
        self.engine_id = ""
        self.status = EngineStatus()
        self.process: subprocess.Popen[str] | None = None
        self._queue: queue.Queue[str] = queue.Queue()
        self._reader: threading.Thread | None = None
        self._log: list[str] = []
        self._lock = threading.Lock()
        self._alive = False

    # --- жизненный цикл --------------------------------------------------
    def start(self) -> None:
        if self._alive:
            return
        try:
            self.process = subprocess.Popen(
                [self.path], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, text=True, bufsize=1,
                encoding="utf-8", errors="replace",
                creationflags=CREATE_NO_WINDOW)
        except OSError as exc:
            raise EngineError(f"не удалось запустить {self.path}: {exc}") from exc
        self._alive = True
        self._reader = threading.Thread(target=self._read_loop, daemon=True)
        self._reader.start()
        self.send("uci")
        self._expect(("uciok",), timeout=15.0)
        if self.supports("UCI_Variant"):
            # Fairy-Stockfish умеет варианты: просим самые обычные шахматы.
            self.send("setoption name UCI_Variant value chess")
        self.send("setoption name MultiPV value %d" % max(1, self.multipv))
        self.send(f"setoption name Hash value {self.hash_mb}")
        self.send(f"setoption name Threads value {self.threads}")
        self.send("setoption name Ponder value false")
        self._apply_strength()
        self.send("isready")
        self._expect(("readyok",), timeout=15.0)

    def _read_loop(self) -> None:
        proc = self.process
        if proc is None or proc.stdout is None:
            return
        try:
            for raw in proc.stdout:
                line = raw.rstrip("\r\n")
                if not line:
                    continue
                self._log.append(line)
                if len(self._log) > 4000:
                    del self._log[:2000]
                if line.startswith("option name "):
                    self._remember_option(line)
                elif line.startswith("id "):
                    self._remember_id(line)
                self._queue.put(line)
        except (OSError, ValueError):
            pass
        self._alive = False
        self._queue.put("###engine-closed###")

    def _remember_option(self, line: str) -> None:
        m = re.match(r"^option name (.+?) type (\w+)", line)
        if not m:
            return
        name, kind = m.group(1), m.group(2)
        self.options[name] = kind
        if kind == "spin":
            nums = re.findall(r"(?:default|min|max)\s+(-?\d+)", line)
            if len(nums) >= 3:
                self.option_bounds[name] = (int(nums[1]), int(nums[2]))

    def _remember_id(self, line: str) -> None:
        if line.startswith("id name "):
            self.engine_id = line[len("id name "):].strip()

    @property
    def alive(self) -> bool:
        if self.process is not None and self.process.poll() is not None:
            self._alive = False
        return self._alive

    def send(self, command: str) -> None:
        if not self.alive or self.process is None or self.process.stdin is None:
            raise EngineError("движок не запущен")
        try:
            self.process.stdin.write(command + "\n")
            self.process.stdin.flush()
        except (OSError, ValueError) as exc:
            self._alive = False
            raise EngineError(f"не удалось отправить команду движку: {exc}") from exc

    def _drain(self, timeout: float = 0.0) -> list[str]:
        """Собрать накопившиеся строки движка (не блокируясь сверх timeout)."""
        out: list[str] = []
        deadline = time.monotonic() + max(0.0, timeout)
        while True:
            try:
                if timeout <= 0:
                    line = self._queue.get_nowait()
                else:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        break
                    line = self._queue.get(timeout=remaining)
            except queue.Empty:
                break
            out.append(line)
            if line == "###engine-closed###":
                self._alive = False
                break
        return out

    def _expect(self, tokens: Iterable[str], timeout: float = 20.0) -> list[str]:
        wanted = tuple(tokens)
        seen: list[str] = []
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            for line in self._drain(0.2):
                seen.append(line)
                if any(line.startswith(token) for token in wanted):
                    return seen
        raise EngineError(f"движок не ответил {wanted} (ждём ответ от {self.path})")

    def quit(self) -> None:
        if not self._alive:
            return
        try:
            self.send("quit")
        except EngineError:
            self._alive = False
            return
        if self.process is not None:
            try:
                self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.process.kill()
        self._alive = False

    # --- настройки --------------------------------------------------------
    def _apply_strength(self) -> None:
        level = self.level
        if "Skill Level" in self.options:
            lo, hi = self.option_bounds.get("Skill Level", (0, 20))
            # Максимум Skill Level = играть в полную силу (у Stockfish 20 и есть «без
            # ослабления»; 0 — наоборот, самый слабый). Прежнее значение надо сбрасывать:
            # иначе переход с ослабленного уровня на полный оставляет движок ослабленным.
            self.send("setoption name Skill Level value %d"
                      % (hi if level.skill is None else max(lo, min(hi, level.skill))))
        if "UCI_Elo" in self.options:
            lo, hi = self._elo_bounds()
            # Верхняя граница UCI_Elo = «без ограничения по рейтингу» — тот же смысл,
            # что и уровень без Skill Level.
            self.send("setoption name UCI_Elo value %d"
                      % (hi if not level.elo else max(lo, min(hi, level.elo))))
        if "Slow Mover" in self.options:
            self.send("setoption name Slow Mover value %d" % (0 if level.skill is None else 50))

    def _elo_bounds(self) -> tuple[int, int]:
        return self.option_bounds.get("UCI_Elo", (1350, 3500))

    def set_level(self, level_key: str) -> None:
        self.level = level_by_key(level_key)
        if self.alive:
            self.stop()
            self._apply_strength()

    def set_multipv(self, multipv: int) -> None:
        self.multipv = max(1, int(multipv))
        if self.alive:
            self.send(f"setoption name MultiPV value {self.multipv}")

    def set_movetime(self, movetime_ms: int) -> None:
        if unlimited_move_time(movetime_ms):
            # «до кнопки» — решение окна; собственный лимит движка оставляем прежним,
            # чтобы случайный поиск без явного времени не завис в бесконечном расчёте.
            return
        self.movetime_ms = max(20, int(movetime_ms))

    def set_threads(self, threads: int) -> None:
        """Сколько ядер движку: меняем на лету, процесс тот же.

        Команды идут по порядку: stop -> setoption -> isready, поэтому потоки
        перестраиваются, когда текущий расчёт уже завершён.
        """
        lo, hi = self.option_bounds.get("Threads", (1, 256))
        hi = min(hi, max(1, os.cpu_count() or 1))   # сверх числа ядер движок только тормозит
        self.threads = max(lo, min(hi, int(threads)))
        if self.alive:
            self.stop()
            self.send(f"setoption name Threads value {self.threads}")
            self.send("isready")

    def set_hash(self, hash_mb: int) -> None:
        """Размер транспозиционной таблицы в мегабайтах: это память одного процесса."""
        lo, hi = self.option_bounds.get("Hash", (1, 32768))
        self.hash_mb = max(lo, min(hi, int(hash_mb)))
        if self.alive:
            self.stop()
            self.send(f"setoption name Hash value {self.hash_mb}")
            self.send("isready")

    # --- поиск ------------------------------------------------------------
    def new_game(self) -> None:
        if not self.alive:
            return
        self.send("ucinewgame")
        self.send("isready")
        self._expect(("readyok",), timeout=10.0)
        self.status = EngineStatus()

    def position_command(self, fen: str, moves: Sequence[str] = ()) -> str:
        parts = [f"position fen {fen}"]
        if moves:
            parts.append("moves " + " ".join(moves))
        return " ".join(parts)

    def note_search_position(self, fen: str, moves: Sequence[str] = ()) -> None:
        """Запомнить, для какой позиции движок говорит «info ... score ...».

        Скор Stockfish всегда относится к стороне, которой ходить, поэтому интерфейс
        не может переводить знак «на лету», глядя на текущую доску: строки прошлых
        поисков при этом начинают прыгать от плюса к минусу. Записываем позицию поиска.
        """
        try:
            position = rules.parse_fen(fen)
        except ValueError:
            self.status.search_fen = ""
            self.status.search_side = 0
            return
        for uci in moves:
            try:
                position = position.make_move(position.resolve(uci))
            except ValueError:
                break
        self.status.search_fen = position.fen()
        self.status.search_side = position.side_to_move()

    def search(self, fen: str, moves: Sequence[str] = (), *, movetime_ms: int | None = None,
               depth: int | None = None, infinite: bool = False, multipv: int | None = None) -> None:
        """Запустить поиск; результаты собираются через poll()/status."""
        if not self.alive:
            raise EngineError("движок не запущен")
        with self._lock:
            self.status.clear_search()
            self.status.thinking = True
            self.note_search_position(fen, moves)
            self._drain(0.0)                     # выбрасываем хвост прошлого поиска
            self.send("stop")
            self.send(self.position_command(fen, moves))
            if multipv is not None and multipv != self.multipv:
                self.set_multipv(multipv)
            if infinite:
                self.send("go infinite")
            elif depth is not None:
                self.send(f"go depth {int(depth)}")
            else:
                ms = movetime_ms if movetime_ms is not None else self.movetime_ms
                if unlimited_move_time(ms):
                    # ноль — это «думать без ограничения», а не «ноль миллисекунд»
                    self.send("go infinite")
                elif self.level.skill is None:
                    self.send(f"go movetime {int(ms)}")
                else:
                    # на низких уровнях Skill Level уже ограничивает силу, время держим коротким
                    self.send(f"go movetime {int(max(80, min(ms, 900)))}")
            self.send("isready")

    def stop(self) -> None:
        if not self.alive:
            return
        try:
            self.send("stop")
        except EngineError:
            return

    def poll(self) -> EngineStatus:
        """Обработать всё, что движок уже написал, и вернуть актуальный статус."""
        status = self.status
        for line in self._drain(0.0):
            if line == "###engine-closed###":
                if not status.last_error:
                    # после отвергнутой позиции Stockfish часто выходит — причину не затираем
                    status.last_error = "движок неожиданно завершился"
                status.thinking = False
                continue
            if line.startswith("bestmove"):
                parts = line.split()
                status.best = parts[1] if len(parts) > 1 else ""
                status.ponder = parts[3] if len(parts) > 3 else ""
                status.thinking = False
                continue
            if line.startswith("info "):
                complaint = complaint_text(line)
                if complaint:
                    # движок отверг команду (чаще всего позицию) и хода не будет
                    status.last_error = complaint
                    status.thinking = False
                    continue
                info = parse_info(line)
                if info is not None:
                    self._merge_info(info)
                    status.thinking = True
        return status

    def take_error(self) -> str:
        """Жалоба движка один раз: прочитали — забыли, чтобы окно не повторялось."""
        text, self.status.last_error = self.status.last_error, ""
        return text

    def _merge_info(self, info: InfoLine) -> None:
        lines = self.status.lines
        for index, existing in enumerate(lines):
            if existing.multipv == info.multipv:
                lines[index] = info
                break
        else:
            lines.append(info)
        lines.sort(key=lambda item: item.multipv)
        self.status.depth = max([item.depth for item in lines] + [self.status.depth])
        self.status.nodes = info.nodes or self.status.nodes
        self.status.nps = info.nps or self.status.nps
        self.status.time_ms = info.time_ms or self.status.time_ms

    def wait_bestmove(self, timeout: float = 60.0) -> tuple[str, str]:
        """Дождаться bestmove (блокирующе, но с таймаутом) — удобно для CLI."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            status = self.poll()
            if status.best:
                return status.best, status.ponder
            time.sleep(0.01)
        self.stop()
        status = self.poll()
        return status.best, status.ponder

    def evaluate(self, fen: str, movetime_ms: int = 400) -> InfoLine | None:
        """Быстрая статическая оценка позиции (для полосы оценки в расстановке)."""
        self.search(fen, movetime_ms=movetime_ms, multipv=1)
        deadline = time.monotonic() + movetime_ms / 1000.0 + 4.0
        while time.monotonic() < deadline:
            status = self.poll()
            if status.best and status.lines:
                return status.lines[0]
            time.sleep(0.02)
        self.stop()
        status = self.poll()
        return status.lines[0] if status.lines else None

    # --- утилиты ----------------------------------------------------------
    def engine_name(self) -> str:
        return self.engine_id or self.name_hint

    @property
    def is_fairy(self) -> bool:
        """Fairy-Stockfish ли это: он принимает позиции вне стандартных шахмат."""
        return self.fairy or "fairy" in self.engine_id.lower()

    def supports(self, option: str) -> bool:
        return option in self.options

    def tail_log(self, count: int = 12) -> list[str]:
        return self._log[-count:]


def uci_to_san(position: rules.Position, uci_move: str) -> str:
    """Перевести UCI-ход движка в человекочитаемую SAN-нотацию (для показа PV)."""
    if not uci_move:
        return ""
    try:
        move = position.resolve(uci_move)
    except ValueError:
        return uci_move
    san = position.san(move)
    return san


def san_pv(position: rules.Position, pv: Sequence[str], max_moves: int = 8) -> str:
    """Развернуть PV движка в SAN, двигая копию позиции."""
    out: list[str] = []
    pos = position.copy()
    for uci_move in pv[:max_moves]:
        try:
            move = pos.resolve(uci_move)
        except ValueError:
            break
        out.append(pos.san(move))
        pos = pos.make_move(move)
        if pos.game_result():
            break
    return " ".join(out)
