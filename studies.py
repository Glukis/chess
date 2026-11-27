# -*- coding: utf-8 -*-
"""studies.py — локальная база шахматных этюдов: чтение, проверка и выбор.

Откуда данные. Файл `Данные\\этюды.pgn` собран из публичных PGN-файлов награждённых
конкурсов этюдов на arves.org (ассоциация ARVES, Нидерланды). Каждый конкурс даёт
несколько этюдов с авторами, годом, заявленным итогом («1-0» — белые выигрывают,
«1/2-1/2» — ничья) и полным решением с основными вариантами. Имена авторов и
названия конкурсов сохраняются как в источнике.

Что делает модуль:
  * читает PGN и оставляет только то, что действительно этюд: оба короля, только
    обычные шахматные фигуры, позиция принимает обычный Stockfish, решение играется
    по нашим правилам ход за ходом, итог заявлен;
  * складывает отобранные этюды в `Данные\\этюды.jsonl` — по строке на этюд;
  * даёт готовые этюды окну: список, фильтр по слову и по типу, разбивка на страницы,
    и сверку сыгранной партии с решением этюда.

Запуск проверки базы:  cd chess-py; py -X utf8 studies.py отчёт
Собрать базу заново:   py -X utf8 Данные\\собрать-этюды.py
"""

from __future__ import annotations

import dataclasses
import json
import pathlib
import re
import sys

import rules

PROJECT_DIR = pathlib.Path(__file__).resolve().parent
DATA_DIR = PROJECT_DIR / "Данные"
#: исходные PGN конкурсов (одним файлом, с тегами Source — от какой он страницы)
RAW_PGN_FILE = DATA_DIR / "этюды.pgn"
#: собранный список этюдов: по одному JSON на строку
INDEX_FILE = DATA_DIR / "этюды.jsonl"
#: ссылки, из которых собран исходник (для перезагрузки)
SOURCES_FILE = DATA_DIR / "источники.txt"
SOURCE_NOTE = "arves.org — публичные PGN награждённых конкурсов этюдов (ассоциация ARVES)"

#: сколько полуходов должно быть в решении, чтобы этюд был интересен
MIN_PLIES = 3
MAX_PLIES = 90
#: «лёгкий» этюд: не больше фигур — такой разобрать несложно и он хорошо влезает в редактор
LIGHT_PIECES = 8

_RESULT_TAGS = ("1-0", "0-1", "1/2-1/2")
_RESULT_TOKENS = frozenset(("1-0", "0-1", "1/2-1/2", "*"))
_TOKEN_RE = re.compile(r"[A-Za-z0-9+#=@x:/-]+")
_MOVE_NUMBER_RE = re.compile(r"^\d+(\.\.\.|\.)")
_PURE_NUMBER_RE = re.compile(r"^\d+$")

#: как заявленный итог этюда объяснить по-русски
RESULT_PHRASE = {
    "1-0": "белые выигрывают",
    "0-1": "чёрные выигрывают",
    "1/2-1/2": "ничья",
}


@dataclasses.dataclass
class Study:
    """Один этюд: позиция, авторы, заявленный итог и решение основной линией."""

    number: int                  #: постоянный номер в списке (1, 2, 3 ...)
    fen: str
    white_to_move: bool
    composers: str
    year: int
    tourney: str
    prize: str
    result: str                  #: "1-0", "0-1" или "1/2-1/2"
    sans: list[str]              #: решение: полуходы в записи SAN
    uci: list[str]               #: те же полуходы в записи UCI — для сверки с ходом
    pieces: int                  #: всего фигур на доске, считая королей
    pawns: int                   #: всего пешек
    source: str                  #: из какого файла конкурса этюд

    @property
    def plies(self) -> int:
        return len(self.sans)

    @property
    def solver_white(self) -> bool:
        """Какая сторона в этюде «решает»: та, которой заявлен выигрыш, а при ничьей — та, которой ход."""
        if self.result == "1-0":
            return True
        if self.result == "0-1":
            return False
        return self.white_to_move

    @property
    def light(self) -> bool:
        return self.pieces <= LIGHT_PIECES

    def wish_phrase(self) -> str:
        return RESULT_PHRASE.get(self.result, "итог не указан")

    def first_move(self) -> str:
        return self.sans[0] if self.sans else ""

    def solution_phrase(self, limit: int = 10) -> str:
        """Начало решения человекочитаемой строкой: «1.Nf5 Qxf5 2.Qb7+ ...»."""
        out: list[str] = []
        for index, san in enumerate(self.sans[:limit]):
            if index % 2 == 0:
                out.append("%d." % (index // 2 + 1))
            out.append(san)
        tail = " ..." if self.plies > limit else ""
        return " ".join(out) + tail

    def card(self) -> str:
        """Короткая карточка этюда для строки сообщений."""
        parts = ["этюд №%d" % self.number,
                 self.composers or "автор не указан",
                 "(%d)" % self.year if self.year else "",
                 self.wish_phrase(),
                 "%d полуходов" % self.plies,
                 "%d фигур" % self.pieces]
        return " · ".join(part for part in parts if part)

    def brief(self) -> str:
        """Самая короткая строка этюда (для панели): номер, автор, цель и длина решения."""
        author = (self.composers or "автор не указан").split(",")[0].strip()
        if len(author) > 24:
            author = author[:24].rstrip() + "…"
        return "этюд №%d · %s · %s · %d полуходов" % (
            self.number, author, self.wish_phrase(), self.plies)

    def search_text(self) -> str:
        """По какому тексту ищется этюд в окне."""
        return " ".join((str(self.number), self.composers, str(self.year), self.tourney,
                         self.prize, self.wish_phrase(), self.source)).lower()

    def row_label(self) -> str:
        """Левая часть строки списка в окне: номер, авторы, год."""
        who = self.composers or "автор не указан"
        return "%d. %s%s" % (self.number, who, (" (%d)" % self.year) if self.year else "")

    def row_note(self) -> str:
        """Правая часть строки списка: итог и материал."""
        return "%s · %d фигур" % (self.wish_phrase(), self.pieces)

    def to_json(self) -> dict:
        return {
            "number": self.number, "fen": self.fen, "white_to_move": self.white_to_move,
            "composers": self.composers, "year": self.year, "tourney": self.tourney,
            "prize": self.prize, "result": self.result, "sans": self.sans,
            "uci": self.uci, "pieces": self.pieces, "pawns": self.pawns,
            "source": self.source,
        }

    @staticmethod
    def from_json(raw: dict) -> "Study":
        return Study(number=int(raw["number"]), fen=raw["fen"],
                     white_to_move=bool(raw["white_to_move"]),
                     composers=raw.get("composers", ""), year=int(raw.get("year") or 0),
                     tourney=raw.get("tourney", ""), prize=raw.get("prize", ""),
                     result=raw.get("result", ""), sans=list(raw.get("sans", [])),
                     uci=list(raw.get("uci", [])), pieces=int(raw.get("pieces") or 0),
                     pawns=int(raw.get("pawns") or 0), source=raw.get("source", ""))


# ---------------------------------------------------------------------------
# чтение PGN
# ---------------------------------------------------------------------------

#: метки просмотра с сайтов (HHdb/arves), которые попадают в тело записей
_VIEW_MARK_RE = re.compile(r"\[/pgn\]|\[pgn[^\]\n]{0,60}\]|\[diagram\]|\[#\]"
                           r"|\[%[a-z]{3}[^\]\n]{0,300}\]", re.IGNORECASE)
_TAG_SPAN_RE = re.compile(r'\[(\w+)\s+"([^"]*)"\]')


def iter_pgn_records(text: str):
    """По очереди: (теги, тело) каждой записи PGN. Тело — строка решения.

    Записи arves склеены без аккуратных переносов: теги следующей партии могут
    стоять в той же строке, что и последнее решение, а между партиями встречаются
    служебные метки вида [/pgn]. Поэтому записями считаем блоки тегов, а всё, что
    между блоком тегов и следующим блоком, — решением текущей партии.
    """
    text = _VIEW_MARK_RE.sub(" ", text)
    spans = list(_TAG_SPAN_RE.finditer(text))
    cursor = 0
    while cursor < len(spans):
        tags: dict[str, str] = {}
        end = None
        while cursor < len(spans):
            span = spans[cursor]
            if end is not None and text[end:span.start()].strip():   # между тегами есть текст — это решение
                break
            tags.setdefault(span.group(1), span.group(2))
            end = span.end()
            cursor += 1
        body = (text[end:spans[cursor].start()] if cursor < len(spans) else text[end:]).strip()
        if tags and body:
            yield tags, body


def main_line_tokens(movetext: str) -> list[str]:
    """Полуходы основной линии: без комментариев {}, побочных вариантов () и значков $1."""
    tokens: list[str] = []
    depth = 0
    index = 0
    while index < len(movetext):
        char = movetext[index]
        if char == "{":
            while index < len(movetext) and movetext[index] != "}":
                index += 1
            index += 1
            continue
        if char == "(":
            depth += 1
            index += 1
            continue
        if char == ")":
            depth = max(0, depth - 1)
            index += 1
            continue
        if char == "*":                        # «*» — тоже итог партии: линия кончается здесь
            break
        if char == "$":                      # значки красоты и двойников: $1, $2 ...
            index += 1
            while index < len(movetext) and movetext[index].isdigit():
                index += 1
            continue
        if depth:                            # побочный вариант — не основная линия
            index += 1
            continue
        hit = _TOKEN_RE.match(movetext, index)
        if not hit:
            index += 1
            continue
        token = hit.group(0)
        index = hit.end()
        if token in _RESULT_TOKENS:          # итог заканчивает основную линию
            break
        tokens.append(token)
    return tokens


def san_tokens(tokens: list[str]) -> list[str]:
    """Из токеной строки решения оставить только полуходы в записи SAN.

    Номера ходов в записях arves бывают без точки: «1 Kc2 Bf5+ 2 Kc1 ...».
    Поэтому отбрасываем то, что выглядит как номер хода, а не как ход.
    """
    sans: list[str] = []
    for token in tokens:
        bare = token.strip("!?")
        bare = _MOVE_NUMBER_RE.sub("", bare)
        bare = bare.strip("!?")
        if not bare or bare in _RESULT_TOKENS or _PURE_NUMBER_RE.match(bare):
            continue
        sans.append(bare)
    return sans


def composer_names(tags: dict[str, str]) -> str:
    """Авторы этюда из тега White: «Gromov=M, Pervakov=O» -> «Gromov M., Pervakov O.»."""
    raw = tags.get("White", "") or tags.get("Annotator", "")
    if not raw or raw.startswith("("):
        return ""
    names: list[str] = []
    for chunk in raw.split(","):
        chunk = chunk.strip()
        if not chunk or chunk.startswith("("):
            continue
        if "=" in chunk:
            surname, initial = chunk.split("=", 1)
            initial = initial.strip()
            names.append("%s %s." % (surname.strip(), initial) if initial else surname.strip())
        else:
            names.append(chunk)
    return ", ".join(names)


def tourney_name(tags: dict[str, str]) -> tuple[str, str]:
    """Из тега Event получить название конкурса и место в нём: «1-2 prize, X JT»."""
    event = (tags.get("Event") or "").strip()
    if not event:
        return "", ""
    if "," in event:
        prize, name = event.split(",", 1)
        return name.strip(), prize.strip()
    return event, ""


def board_counts(fen: str) -> tuple[int, int]:
    """Сколько всего фигур и сколько пешек в позиции."""
    board = fen.split()[0]
    letters = [char for char in board if char.isalpha()]
    return len(letters), sum(1 for char in letters if char in "Pp")


def solution_moves(fen: str, sans: list[str]) -> tuple[list[str], list[str], rules.Position] | None:
    """Прогнать решение по нашим правилам. Ничего не вернёт, если линия не играется."""
    position = rules.parse_fen(fen)
    uci: list[str] = []
    clean: list[str] = []
    for san in sans:
        try:
            move = position.parse_san(san)
        except ValueError:
            return None
        uci.append(move.uci())
        clean.append(position.san(move))
        position = position.make_move(move)
    return uci, clean, position


def claim_conflicts(result: str, finish: rules.Position) -> str:
    """Проверить, что конец решения не противоречит заявленному итогу этюда."""
    mate_for = None
    if finish.is_checkmate():
        # в матованной позиции ход у той стороны, которой мат
        mate_for = "белых" if finish.white_to_move else "чёрных"
    if result == "1-0" and mate_for == "белых":
        return "заявлен выигрыш белых, но в конце решения мат белым"
    if result == "0-1" and mate_for == "чёрных":
        return "заявлен выигрыш чёрных, но в конце решения мат чёрным"
    if result == "1/2-1/2" and mate_for is not None:
        return "заявлена ничья, но в конце решения мат"
    if result in ("1-0", "0-1") and finish.is_stalemate():
        return "заявлен выигрыш, но в конце решения пат"
    return ""


def study_from_record(tags: dict[str, str], movetext: str, source: str,
                      number: int) -> tuple[Study | None, str]:
    """Одна запись PGN -> этюд, либо причина, почему запись не подходит."""
    fen = (tags.get("FEN") or "").strip()
    if not fen:
        return None, "нет FEN"
    result = (tags.get("Result") or "").strip()
    if result not in _RESULT_TAGS:
        return None, "итог не заявлен (%s)" % (result or "пусто")
    try:
        position = rules.parse_fen(fen)
    except ValueError as exc:
        return None, "FEN: %s" % exc
    hard = rules.fen_hard_problems(position.fen())
    if hard:
        return None, "позиция: " + hard[0]
    sans = san_tokens(main_line_tokens(movetext))
    if len(sans) < MIN_PLIES:
        return None, "решение короче %d полуходов" % MIN_PLIES
    if len(sans) > MAX_PLIES:
        return None, "решение длиннее %d полуходов" % MAX_PLIES
    played = solution_moves(position.fen(), sans)
    if played is None:
        return None, "решение не играется по правилам"
    uci, clean, finish = played
    conflict = claim_conflicts(result, finish)
    if conflict:
        return None, conflict
    tourney, prize = tourney_name(tags)
    try:
        year = int((tags.get("Date") or "").strip()[:4])
    except ValueError:
        year = 0
    pieces, pawns = board_counts(position.fen())
    return Study(number=number, fen=position.fen(), white_to_move=position.white_to_move,
                 composers=composer_names(tags), year=year, tourney=tourney, prize=prize,
                 result=result, sans=clean, uci=uci, pieces=pieces, pawns=pawns,
                 source=source), ""


def build_studies(pgn_text: str) -> tuple[list[Study], list[tuple[str, str]]]:
    """PGN конкурсов -> список годных этюдов и список того, что пришлось отбросить."""
    studies: list[Study] = []
    skipped: list[tuple[str, str]] = []
    seen: set[tuple[str, tuple[str, ...]]] = set()
    for tags, movetext in iter_pgn_records(pgn_text):
        source = tags.get("Source") or tags.get("Site") or ""
        study, reason = study_from_record(tags, movetext, source, len(studies) + 1)
        if study is None:
            skipped.append((source, reason))
            continue
        fingerprint = (study.fen, tuple(study.sans))
        if fingerprint in seen:
            skipped.append((source, "повтор уже есть"))
            continue
        seen.add(fingerprint)
        studies.append(study)
    return studies, skipped


def save_index(studies: list[Study], path: pathlib.Path = INDEX_FILE) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [json.dumps(study.to_json(), ensure_ascii=False) for study in studies]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


_CACHE: list[Study] | None = None


def load_studies(path: pathlib.Path = INDEX_FILE, *, refresh: bool = False) -> list[Study]:
    """Список этюдов из локального файла (держим в памяти: файл читается один раз)."""
    global _CACHE
    if _CACHE is not None and not refresh:
        return _CACHE
    try:
        raw = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        _CACHE = []
        return _CACHE
    studies: list[Study] = []
    for line in raw:
        line = line.strip()
        if not line:
            continue
        try:
            studies.append(Study.from_json(json.loads(line)))
        except (ValueError, KeyError, TypeError):
            continue
    _CACHE = studies
    return studies


def studies_available(path: pathlib.Path = INDEX_FILE) -> bool:
    """Есть ли в проекте собранная база этюдов."""
    return bool(load_studies(path))


# ---------------------------------------------------------------------------
# выбор этюда: фильтр и страницы
# ---------------------------------------------------------------------------

WISH_OPTIONS = (("any", "все этюды"), ("win", "выигрыш"), ("draw", "ничья"),
                ("light", "попроще"))


def filter_studies(studies: list[Study], *, text: str = "", wish: str = "any") -> list[Study]:
    """Список этюдов, отобранный по слову и по типу; порядок — по номеру."""
    needle = " ".join(text.strip().lower().split())
    out: list[Study] = []
    for study in studies:
        if wish == "win" and study.result not in ("1-0", "0-1"):
            continue
        if wish == "draw" and study.result != "1/2-1/2":
            continue
        if wish == "light" and not study.light:
            continue
        if needle and needle not in study.search_text():
            continue
        out.append(study)
    return out


def random_study(studies: list[Study], *, text: str = "", wish: str = "any",
                 pick: float | None = None) -> Study | None:
    """Случайный этюд из отобранных (pick — число от 0 до 1, для предсказуемой проверки)."""
    import random

    pool = filter_studies(studies, text=text, wish=wish)
    if not pool:
        return None
    value = random.random() if pick is None else max(0.0, min(0.999999, float(pick)))
    return pool[int(value * len(pool))]


def page_of(items: list[Study], start: int, size: int) -> list[Study]:
    """Окно списка: от start штук size (start подгоняем под границы)."""
    if not items or size <= 0:
        return []
    first = max(0, min(int(start), len(items) - 1))
    first = min(first, max(0, len(items) - size))
    return items[first:first + size]


def study_by_number(studies: list[Study], number: int) -> Study | None:
    for study in studies:
        if study.number == int(number):
            return study
    return None


def next_study(studies: list[Study], study: Study | None) -> Study | None:
    """Этюд, следующий по номеру (по кругу)."""
    if not studies:
        return None
    if study is None:
        return studies[0]
    for index, item in enumerate(studies):
        if item.number == study.number:
            return studies[(index + 1) % len(studies)]
    return studies[0]


def previous_study(studies: list[Study], study: Study | None) -> Study | None:
    if not studies:
        return None
    if study is None:
        return studies[-1]
    for index, item in enumerate(studies):
        if item.number == study.number:
            return studies[(index - 1) % len(studies)]
    return studies[-1]


# ---------------------------------------------------------------------------
# сверка сыгранной партии с решением этюда
# ---------------------------------------------------------------------------

@dataclasses.dataclass
class Match:
    """Насколько сыгранные полуходы совпали с решением этюда."""

    played: int                  #: сколько полуходов сыграно
    matched: int                 #: сколько из них совпали с решением подряд
    total: int                   #: полуходов в решении этюда
    diverged: bool               #: было ли расхождение
    solver_white: bool           #: какая сторона в этюде решает

    @property
    def solved(self) -> bool:
        """Решение этюда сыграно целиком."""
        return self.total > 0 and self.matched >= self.total

    @property
    def complete(self) -> bool:
        return self.played >= self.total

    def phrase(self) -> str:
        if not self.total:
            return ""
        if self.solved:
            return "решение этюда сыграно целиком: %d полуходов" % self.total
        if self.diverged:
            return "с решения этюда свернули на %d-м полуходу (в решении %d)" % (
                self.matched + 1, self.total)
        return "по решению этюда: %d из %d полуходов" % (self.matched, self.total)

    def short(self) -> str:
        """Тот же смысл короче — для строки панели, где мало места."""
        if not self.total:
            return ""
        if self.solved:
            return "решено целиком (%d)" % self.total
        if self.diverged:
            return "свернули на %d-м полуходу" % (self.matched + 1)
        return "сыграно %d из %d" % (self.matched, self.total)


def match_line(study: Study, sans: list[str], *, solver_white: bool | None = None) -> Match:
    """Сравнить партию с решением: совпадение считается с начала и до первого расхождения."""
    who = study.solver_white if solver_white is None else solver_white
    matched = 0
    diverged = False
    for index, san in enumerate(sans):
        if index >= study.plies:
            break
        if san.strip("+#") == study.sans[index].strip("+#"):
            matched += 1
            continue
        diverged = True
        break
    return Match(played=len(sans), matched=matched, total=study.plies,
                 diverged=diverged, solver_white=who)


def expected_san(study: Study, sans: list[str]) -> str:
    """Какой полуход этюда ожидается следующим (пусто — решение уже сыграно)."""
    if len(sans) >= study.plies:
        return ""
    return study.sans[len(sans)]


def expected_move(study: Study, sans: list[str]) -> rules.Move | None:
    """Ожидаемый полуход как ход в текущей позиции — для подсветки на доске."""
    san = expected_san(study, sans)
    if not san:
        return None
    position = rules.parse_fen(study.fen)
    for played in sans:
        try:
            position = position.make_move(position.parse_san(played))
        except ValueError:
            return None
    try:
        return position.parse_san(san)
    except ValueError:
        return None


# ---------------------------------------------------------------------------
# отчёт по базе (py -X utf8 studies.py отчёт)
# ---------------------------------------------------------------------------

def report(path: pathlib.Path = INDEX_FILE) -> int:
    studies = load_studies(path, refresh=True)
    if not studies:
        print("база этюдов не собрана: нет %s" % path)
        print("собери её: py -X utf8 Данные\\собрать-этюды.py")
        return 1
    wins = sum(1 for study in studies if study.result == "1-0")
    black_wins = sum(1 for study in studies if study.result == "0-1")
    draws = sum(1 for study in studies if study.result == "1/2-1/2")
    light = sum(1 for study in studies if study.light)
    plies = sorted(study.plies for study in studies)
    pieces = sorted(study.pieces for study in studies)
    authors = sorted({study.composers for study in studies if study.composers})
    years = sorted({study.year for study in studies if study.year})
    print("этюдов в базе: %d" % len(studies))
    print("  выигрыш белых: %d · выигрыш чёрных: %d · ничьи: %d" % (wins, black_wins, draws))
    print("  попроще (до %d фигур): %d" % (LIGHT_PIECES, light))
    print("  полуходов в решении: от %d до %d, обычно %d"
          % (plies[0], plies[-1], plies[len(plies) // 2]))
    print("  фигур в позиции: от %d до %d" % (pieces[0], pieces[-1]))
    print("  авторы: %d разных, годы %d-%d" % (len(authors), years[0] if years else 0,
                                                years[-1] if years else 0))
    print("источник: %s" % SOURCE_NOTE)
    print("\nпервые пять этюдов:")
    for study in studies[:5]:
        print("  " + study.card())
        print("      %s" % study.fen)
        print("      %s" % study.solution_phrase(8))
    return 0


def main(argv: list[str]) -> int:
    command = argv[0] if argv else "отчёт"
    if command in ("отчёт", "report"):
        return report()
    if command in ("показать", "show") and len(argv) > 1:
        study = study_by_number(load_studies(), int(argv[1]))
        if study is None:
            print("нет этюда с таким номером")
            return 1
        print(study.card())
        print("конкурс: %s %s" % (study.tourney, study.prize))
        print("FEN: %s" % study.fen)
        print("решение: %s" % study.solution_phrase(30))
        return 0
    print("не понимаю команду: %s" % command)
    print("умею: отчёт · показать <номер>")
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
