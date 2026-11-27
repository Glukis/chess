# -*- coding: utf-8 -*-
"""rules.py — правила шахмат: позиция, FEN, легальные ходы, SAN/PGN.

Модуль не зависит от pygame и от Stockfish: это чистые правила, которые
используются и графическим движком (gui.py), и UCI-клиентом (engine.py),
и консольным интерфейсом (cli.py).

Ключевые решения:
  * доска — список из 64 элементов, индекс = ранг*8 + файл, a1 = 0, h8 = 63;
  * фигура — одна буква: ЗАГЛАВНАЯ = белые, строчная = чёрные, '' = пусто;
  * позиция неизменяемая: make_move() возвращает новую Position (проще и
    безопаснее, чем отмена ходов, и достаточно быстро для perft на глубину 4);
  * права рокировки хранятся как множество коротких меток {'WK','WQ','BK','BQ'}.

Публичный API:
  Position, Move, START_FEN, perft(), parse_fen(), fen_problems(),
  Move.from_uci / Position.parse_uci / Position.parse_san / Position.san
"""

from __future__ import annotations

import re
from typing import Iterable, Iterator, Sequence

# ---------------------------------------------------------------------------
# Базовые константы
# ---------------------------------------------------------------------------

WHITE = 1
BLACK = -1

FILES = "abcdefgh"
RANKS = "12345678"
PIECE_KINDS = "PNBRQK"          # порядок для палитры/превращения
KIND_NAMES = {
    "K": "Король", "Q": "Ферзь", "R": "Ладья",
    "B": "Слон", "N": "Конь", "P": "Пешка",
}
#: стоимость фигур в пешках: в этих единицах показывают перевес по материалу
MATERIAL_VALUES = {"P": 1, "N": 3, "B": 3, "R": 5, "Q": 9}
START_POSITION_FEN = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"
EMPTY_BOARD_FEN = "8/8/8/8/8/8/8/8 w - - 0 1"

KNIGHT_DELTAS = ((1, 2), (2, 1), (2, -1), (1, -2), (-1, -2), (-2, -1), (-2, 1), (-1, 2))
KING_DELTAS = ((1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0), (-1, -1), (0, -1), (1, -1))
BISHOP_DELTAS = ((1, 1), (1, -1), (-1, 1), (-1, -1))
ROOK_DELTAS = ((1, 0), (-1, 0), (0, 1), (0, -1))
QUEEN_DELTAS = BISHOP_DELTAS + ROOK_DELTAS

CASTLE_KING = "K"
CASTLE_QUEEN = "Q"
#: как внутренние права ('WK','WQ','BK','BQ') выглядят в стандартном FEN/UCI
_CASTLING_LETTER = {"WK": "K", "WQ": "Q", "BK": "k", "BQ": "q"}

_EIGHT = "8/8/8/8/8/8/8/8"

#: знаки оценки хода, которыми размечают партию
MOVE_MARK_GLYPHS = ("!!", "!", "!?", "?!", "?", "??")
#: те же знаки кодами NAG — так они записываются в PGN
MOVE_MARK_NAGS = {"!!": "$3", "!": "$1", "!?": "$5", "?!": "$6", "?": "$2", "??": "$4"}


# ---------------------------------------------------------------------------
# Координаты клеток
# ---------------------------------------------------------------------------

def sq_of(file_: int, rank: int) -> int:
    """Индекс клетки из файла (0..7) и ранга (0..7)."""
    return rank * 8 + file_


def file_of(sq: int) -> int:
    return sq & 7


def rank_of(sq: int) -> int:
    return sq >> 3


def sq_name(sq: int) -> str:
    return FILES[file_of(sq)] + RANKS[rank_of(sq)]


def name_to_sq(text: str) -> int:
    if len(text) != 2 or text[0] not in FILES or text[1] not in RANKS:
        raise ValueError(f"не клетка: {text!r}")
    return sq_of(FILES.index(text[0]), RANKS.index(text[1]))


def on_board(file_: int, rank: int) -> bool:
    return 0 <= file_ < 8 and 0 <= rank < 8


def kind_of(letter: str) -> str:
    """'P' или 'p' -> 'P'."""
    return letter.upper()


def color_of(letter: str) -> int:
    return WHITE if letter.isupper() else BLACK


def piece_letter(kind: str, color: int) -> str:
    return kind if color == WHITE else kind.lower()


# ---------------------------------------------------------------------------
# Ход
# ---------------------------------------------------------------------------

class Move:
    """Один ход. Флаги вычисляются при генерации, san — по требованию."""

    __slots__ = ("from_", "to", "promo", "castle", "captured", "is_ep",
                 "is_double", "is_promo", "is_capture", "_san")

    def __init__(self, from_: int, to: int, promo: str = "", castle: str = "",
                 captured: str = "", is_ep: bool = False, is_double: bool = False):
        self.from_ = from_
        self.to = to
        self.promo = promo                 # 'Q'|'R'|'B'|'N'|''
        self.castle = castle               # 'K'|'Q'|''
        self.captured = captured           # буква взятой фигуры ('' если не взятие)
        self.is_ep = is_ep
        self.is_double = is_double         # двойной ход пешки
        self.is_promo = bool(promo)
        self.is_capture = bool(captured)
        self._san = ""

    # --- текстовые формы -------------------------------------------------
    def uci(self) -> str:
        return sq_name(self.from_) + sq_name(self.to) + (self.promo.lower() if self.promo else "")

    def __repr__(self) -> str:  # pragma: no cover - отладочная печать
        return f"Move({self.uci()}{',castle=' + self.castle if self.castle else ''})"

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, Move):
            return NotImplemented
        return (self.from_, self.to, self.promo, self.castle) == (
            other.from_, other.to, other.promo, other.castle)

    def __hash__(self) -> int:
        return hash((self.from_, self.to, self.promo, self.castle))

    @staticmethod
    def from_uci(text: str) -> "Move":
        """Разбор строки UCI: 'e2e4', 'e7e8q', 'e1g1' (рокировка определяется позже)."""
        text = text.strip()
        m = re.match(r"^([a-h][1-8])([a-h][1-8])([qrbn])?$", text)
        if not m:
            raise ValueError(f"не ход UCI: {text!r}")
        return Move(name_to_sq(m.group(1)), name_to_sq(m.group(2)),
                    promo=(m.group(3) or "").upper())


# ---------------------------------------------------------------------------
# Позиция
# ---------------------------------------------------------------------------

class Position:
    """Неизменяемая шахматная позиция."""

    __slots__ = ("board", "white_to_move", "castling", "ep", "halfmove", "fullmove",
                 "repeat_count", "key_cache")

    #: троекратное повторение одной и той же позиции за партию — ничья (правило FIDE 9.2)
    REPEAT_DRAW = 3

    def __init__(self, board: Sequence[str] | None = None, white_to_move: bool = True,
                 castling: Iterable[str] = (), ep: int | None = None,
                 halfmove: int = 0, fullmove: int = 1):
        self.board: list[str] = list(board) if board is not None else [""] * 64
        if len(self.board) != 64:
            raise ValueError("доска должна содержать 64 клетки")
        self.white_to_move = bool(white_to_move)
        self.castling = frozenset(castling)
        self.ep = ep
        self.halfmove = int(halfmove)
        self.fullmove = int(fullmove)
        #: сколько раз такая позиция уже встречалась в партии; 0 — позиция вне
        #: истории, счётчик ведёт запись партии (gui.GameRecord) при каждом ходе
        self.repeat_count = 0
        #: вычисленный key(): позиция после создания не меняется, кэш честный
        self.key_cache = None

    # --- конструкторы ----------------------------------------------------
    @classmethod
    def starting(cls) -> "Position":
        return parse_fen(START_POSITION_FEN)

    @classmethod
    def empty(cls, white_to_move: bool = True) -> "Position":
        return cls([""] * 64, white_to_move, frozenset(), None, 0, 1)

    # --- доступ ----------------------------------------------------------
    def piece(self, sq: int) -> str:
        return self.board[sq]

    def color_at(self, sq: int) -> int | None:
        letter = self.board[sq]
        return color_of(letter) if letter else None

    def side_to_move(self) -> int:
        return WHITE if self.white_to_move else BLACK

    def opponent(self) -> int:
        return BLACK if self.white_to_move else WHITE

    def king_square(self, color: int) -> int:
        king = piece_letter("K", color)
        for sq, letter in enumerate(self.board):
            if letter == king:
                return sq
        return -1

    def pieces_of(self, color: int) -> list[tuple[int, str]]:
        out = []
        for sq, letter in enumerate(self.board):
            if letter and color_of(letter) == color:
                out.append((sq, letter))
        return out

    def material_count(self) -> dict[str, int]:
        """{'P': 8, 'N': 2, ...} для обеих сторон (без различия цветов)."""
        counts = {k: 0 for k in PIECE_KINDS}
        for letter in self.board:
            if letter:
                counts[kind_of(letter)] += 1
        return counts

    def material_balance(self, color: int | None = None) -> int:
        """Перевес по материалу в пешках (короли в расчёт не берутся).

        Без аргумента — от имени белых (положительный, если у белых больше);
        с аргументом — от имени этой стороны. Разница целая, потому что цена
        каждой фигуры целое число пешек: «+2» значит «на две пешки впереди».
        """
        def total(side: int) -> int:
            value = 0
            for _, letter in self.pieces_of(side):
                value += MATERIAL_VALUES.get(kind_of(letter), 0)
            return value

        balance = total(WHITE) - total(BLACK)
        return balance if color is None or color == WHITE else -balance

    def key(self) -> tuple:
        """Ключ позиции для повторов (3-кратное повторение и т.п.).

        По правилам FIDE право взятия на проходе относится к позиции, только когда
        его действительно можно сыграть: «бумажное» поле ep само по себе ничего не
        меняет. Счётчики полуходов и ходов в ключ не входят — они про историю
        партии, а не про доску. Позиция после создания не меняется, поэтому ключ
        считаем один раз и держим в key_cache.
        """
        cached = self.key_cache
        if cached is not None:
            return cached
        ep = None
        if self.ep is not None:
            for move in self.legal_moves():
                if move.is_ep:
                    ep = self.ep
                    break
        cached = (tuple(self.board), self.white_to_move, self.castling, ep)
        self.key_cache = cached
        return cached

    def copy(self) -> "Position":
        clone = Position(list(self.board), self.white_to_move, self.castling,
                         self.ep, self.halfmove, self.fullmove)
        clone.repeat_count = self.repeat_count
        clone.key_cache = self.key_cache   # доска та же — ключ общий
        return clone

    # --- FEN -------------------------------------------------------------
    def fen(self) -> str:
        ranks = []
        for rank in range(7, -1, -1):
            row = ""
            empty = 0
            for file_ in range(8):
                letter = self.board[sq_of(file_, rank)]
                if letter:
                    if empty:
                        row += str(empty)
                        empty = 0
                    row += letter
                else:
                    empty += 1
            if empty:
                row += str(empty)
            ranks.append(row)
        castling = "".join(_CASTLING_LETTER[tag] for tag in ("WK", "WQ", "BK", "BQ")
                           if tag in self.castling)
        fields = ["/".join(ranks), "w" if self.white_to_move else "b",
                  castling or "-", sq_name(self.ep) if self.ep is not None else "-",
                  str(self.halfmove), str(self.fullmove)]
        return " ".join(fields)

    # --- нападение -------------------------------------------------------
    def attacked_by(self, sq: int, attacker: int, occupied: list[str] | None = None) -> bool:
        """Атакуется ли клетка sq стороной attacker."""
        board = self.board if occupied is None else occupied
        f, r = file_of(sq), rank_of(sq)
        target = piece_letter("K", attacker)
        pawn = piece_letter("P", attacker)
        dir_pawn = -1 if attacker == WHITE else 1   # пешка attacker стоит на ранге r+dir_pawn? нет:
        # Белая пешка атакует клетку на ранг +1, значит атакующая пешка на r-1.
        dir_pawn = -1 if attacker == WHITE else 1

        # Конь и король
        for df, dr in KNIGHT_DELTAS:
            nf, nr = f + df, r + dr
            if on_board(nf, nr) and board[sq_of(nf, nr)] == piece_letter("N", attacker):
                return True
        for df, dr in KING_DELTAS:
            nf, nr = f + df, r + dr
            if on_board(nf, nr) and board[sq_of(nf, nr)] == target:
                return True
        # Пешки
        for df in (-1, 1):
            nf, nr = f + df, r + dir_pawn
            if on_board(nf, nr) and board[sq_of(nf, nr)] == pawn:
                return True
        # Дальнобойные: вдоль линий — ладья/ферзь, по диагоналям — слон/ферзь
        for df, dr in QUEEN_DELTAS:
            diagonal = df != 0 and dr != 0
            acceptable = ("B", "Q") if diagonal else ("R", "Q")
            nf, nr = f + df, r + dr
            while on_board(nf, nr):
                letter = board[sq_of(nf, nr)]
                if letter:
                    if color_of(letter) == attacker and kind_of(letter) in acceptable:
                        return True
                    break
                nf += df
                nr += dr
        return False

    def is_attacked(self, sq: int) -> bool:
        return self.attacked_by(sq, self.opponent())

    def attackers_of(self, sq: int, attacker: int) -> list[int]:
        """Все клетки, с которых сторона attacker бьёт sq (нужно для подсветки шаха)."""
        out: list[int] = []
        f, r = file_of(sq), rank_of(sq)
        pawn = piece_letter("P", attacker)
        dir_pawn = -1 if attacker == WHITE else 1
        for df, dr in KNIGHT_DELTAS:
            nf, nr = f + df, r + dr
            if on_board(nf, nr) and self.board[sq_of(nf, nr)] == piece_letter("N", attacker):
                out.append(sq_of(nf, nr))
        for df, dr in KING_DELTAS:
            nf, nr = f + df, r + dr
            if on_board(nf, nr) and self.board[sq_of(nf, nr)] == piece_letter("K", attacker):
                out.append(sq_of(nf, nr))
        for df in (-1, 1):
            nf, nr = f + df, r + dir_pawn
            if on_board(nf, nr) and self.board[sq_of(nf, nr)] == pawn:
                out.append(sq_of(nf, nr))
        for df, dr in QUEEN_DELTAS:
            nf, nr = f + df, r + dr
            while on_board(nf, nr):
                letter = self.board[sq_of(nf, nr)]
                if letter:
                    if color_of(letter) == attacker:
                        kind = kind_of(letter)
                        diagonal = df != 0 and dr != 0
                        straight = df == 0 or dr == 0
                        if kind == "Q" or (diagonal and kind == "B") or (straight and kind == "R"):
                            out.append(sq_of(nf, nr))
                    break
                nf += df
                nr += dr
        return out

    def in_check(self, color: int | None = None) -> bool:
        color = self.side_to_move() if color is None else color
        king = self.king_square(color)
        if king < 0:
            return False
        return self.attacked_by(king, -color)

    # --- генерация ходов -------------------------------------------------
    def generate_moves(self, captures_only: bool = False) -> list[Move]:
        """Псевдлегальные ходы (без проверки шаха своей стороне)."""
        side = self.side_to_move()
        board = self.board
        moves: list[Move] = []

        def push(m: Move) -> None:
            if captures_only and not m.is_capture and not m.is_promo:
                return
            moves.append(m)

        for sq, letter in enumerate(board):
            if not letter or color_of(letter) != side:
                continue
            kind = kind_of(letter)
            f, r = file_of(sq), rank_of(sq)

            if kind == "P":
                fwd = 1 if side == WHITE else -1
                start_rank = 1 if side == WHITE else 6
                last_rank = 7 if side == WHITE else 0
                # ход вперёд
                nf, nr = f, r + fwd
                if on_board(nf, nr) and not board[sq_of(nf, nr)]:
                    if nr == last_rank:
                        for promo in "QRBN":
                            push(Move(sq, sq_of(nf, nr), promo=promo))
                    else:
                        push(Move(sq, sq_of(nf, nr)))
                        if r == start_rank:
                            nr2 = r + 2 * fwd
                            if not board[sq_of(nf, nr2)]:
                                push(Move(sq, sq_of(nf, nr2), is_double=True))
                # взятия и взятие на проходе
                for df in (-1, 1):
                    nf, nr = f + df, r + fwd
                    if not on_board(nf, nr):
                        continue
                    to = sq_of(nf, nr)
                    target = board[to]
                    if target and color_of(target) != side:
                        if nr == last_rank:
                            for promo in "QRBN":
                                push(Move(sq, to, promo=promo, captured=target))
                        else:
                            push(Move(sq, to, captured=target))
                    elif self.ep is not None and to == self.ep:
                        cap_sq = sq_of(nf, nr - fwd)
                        push(Move(sq, to, captured=board[cap_sq] or piece_letter("P", -side),
                                  is_ep=True))
                continue

            if kind == "N":
                for df, dr in KNIGHT_DELTAS:
                    nf, nr = f + df, r + dr
                    if not on_board(nf, nr):
                        continue
                    to = sq_of(nf, nr)
                    target = board[to]
                    if target and color_of(target) == side:
                        continue
                    push(Move(sq, to, captured=target))
                continue

            if kind == "K":
                for df, dr in KING_DELTAS:
                    nf, nr = f + df, r + dr
                    if not on_board(nf, nr):
                        continue
                    to = sq_of(nf, nr)
                    target = board[to]
                    if target and color_of(target) == side:
                        continue
                    push(Move(sq, to, captured=target))
                # Рокировка: король на своём месте, не под боем, клетки между
                # королём и ладьёй свободны и не под боем, ладья на углу.
                tag = "W" if side == WHITE else "B"
                home = 0 if side == WHITE else 7
                king_sq = self.king_square(side)
                rook_kind = piece_letter("R", side)
                if king_sq == sq_of(4, home) and not self.attacked_by(king_sq, -side):
                    if tag + CASTLE_KING in self.castling:
                        if (not board[sq_of(5, home)] and not board[sq_of(6, home)]
                                and board[sq_of(7, home)] == rook_kind
                                and not self.attacked_by(sq_of(5, home), -side)):
                            push(Move(king_sq, sq_of(6, home), castle=CASTLE_KING))
                    if tag + CASTLE_QUEEN in self.castling:
                        if (not board[sq_of(3, home)] and not board[sq_of(2, home)]
                                and not board[sq_of(1, home)]
                                and board[sq_of(0, home)] == rook_kind
                                and not self.attacked_by(sq_of(3, home), -side)):
                            push(Move(king_sq, sq_of(2, home), castle=CASTLE_QUEEN))
                continue

            deltas = BISHOP_DELTAS if kind == "B" else ROOK_DELTAS if kind == "R" else QUEEN_DELTAS
            for df, dr in deltas:
                nf, nr = f + df, r + dr
                while on_board(nf, nr):
                    to = sq_of(nf, nr)
                    target = board[to]
                    if target:
                        if color_of(target) != side:
                            push(Move(sq, to, captured=target))
                        break
                    push(Move(sq, to))
                    nf += df
                    nr += dr
        return moves

    def legal_moves(self, pseudo: list[Move] | None = None) -> list[Move]:
        """Ходы, после которых собственный король не под боем."""
        side = self.side_to_move()
        out: list[Move] = []
        for m in (pseudo if pseudo is not None else self.generate_moves()):
            after = self._apply(m)
            king = after.king_square(side)
            if king < 0:
                continue
            if not after.attacked_by(king, -side):
                out.append(m)
        return out

    # --- исполнение хода -------------------------------------------------
    def _apply(self, m: Move) -> "Position":
        board = list(self.board)
        mover = board[m.from_]
        kind = kind_of(mover)
        side = color_of(mover)

        board[m.from_] = ""
        board[m.to] = piece_letter(m.promo, side) if m.promo else mover

        if m.is_ep:
            captured_sq = m.to + (-8 if side == WHITE else 8)
            board[captured_sq] = ""
        if m.castle:
            home = 0 if side == WHITE else 7
            if m.castle == CASTLE_KING:
                board[sq_of(5, home)] = board[sq_of(7, home)]
                board[sq_of(7, home)] = ""
            else:
                board[sq_of(3, home)] = board[sq_of(0, home)]
                board[sq_of(0, home)] = ""

        castling = set(self.castling)
        tag = "W" if side == WHITE else "B"
        home = 0 if side == WHITE else 7
        # ход королём снимает оба права своей стороны
        if kind == "K" and m.from_ == sq_of(4, home):
            castling.discard(tag + CASTLE_KING)
            castling.discard(tag + CASTLE_QUEEN)
        # ход ладьёй с угловой клетки снимает право этой стороны
        if kind == "R":
            if m.from_ == sq_of(0, home):
                castling.discard(tag + CASTLE_QUEEN)
            if m.from_ == sq_of(7, home):
                castling.discard(tag + CASTLE_KING)
        # взятие на угловой клетке снимает право рокировки той стороны,
        # чья клетка это была (и своя, и чужая — безопасно снимаем обе)
        for opp_tag, opp_home in (("W", 0), ("B", 7)):
            if m.to == sq_of(0, opp_home):
                castling.discard(opp_tag + CASTLE_QUEEN)
            if m.to == sq_of(7, opp_home):
                castling.discard(opp_tag + CASTLE_KING)

        ep = None
        if kind == "P" and m.is_double:
            ep = (m.from_ + m.to) // 2
        if m.is_ep:
            ep = None

        halfmove = 0 if kind == "P" or m.is_capture else self.halfmove + 1
        fullmove = self.fullmove + (0 if self.white_to_move else 1)
        return Position(board, not self.white_to_move, frozenset(castling), ep,
                        halfmove, fullmove)

    def captured_of(self, move: Move) -> str:
        """Буква фигуры, которую этот ход снимает с доски ('' — взятия нет).

        Сгенерированный ход помнит взятую фигуру сам, но ход, пришедший извне
        (строка UCI от движка), этой детали не несёт — берём её из позиции до
        хода. Взятие на проходе отдельный случай: клетка назначения пуста, а
        пешка стоит за ней.
        """
        if move.captured:
            return move.captured
        letter = self.piece(move.to)
        if letter:
            return letter
        if move.is_ep:
            mover = self.piece(move.from_)
            side = color_of(mover) if mover else WHITE
            return self.piece(move.to + (-8 if side == WHITE else 8)) or piece_letter("P", -side)
        return ""

    def make_move(self, move: Move | str) -> "Position":
        """Сделать ход (Move или строка UCI/SAN) и вернуть новую позицию."""
        m = self.resolve(move)
        return self._apply(m)

    def resolve(self, move: Move | str) -> Move:
        """Найти объект хода среди легальных по объекту, UCI или SAN."""
        if isinstance(move, Move):
            for m in self.legal_moves():
                if m == move:
                    return m
            raise ValueError(f"ход не легален: {move.uci()}")
        text = move.strip()
        try:
            candidate = Move.from_uci(text)
        except ValueError:
            candidate = None
        legal = self.legal_moves()
        if candidate is not None:
            for m in legal:
                if m.from_ == candidate.from_ and m.to == candidate.to and m.promo == candidate.promo:
                    return m
        try:
            return self.parse_san(text, legal=legal)
        except ValueError as exc:
            raise ValueError(f"ход не найден среди легальных: {move!r}") from exc

    # --- статус игры -----------------------------------------------------
    def is_checkmate(self) -> bool:
        return self.in_check() and not self.legal_moves()

    def is_stalemate(self) -> bool:
        return not self.in_check() and not self.legal_moves()

    def is_insufficient_material(self) -> bool:
        counts = self.material_count()
        if counts["P"] or counts["R"] or counts["Q"]:
            return False
        minors = counts["B"] + counts["N"]
        if minors <= 1:
            return True
        # одинокие слоны одного цвета клеток у каждой стороны
        if minors == 2 and counts["N"] == 0 and counts["B"] == 2:
            colors = []
            for sq, letter in enumerate(self.board):
                if kind_of(letter) == "B":
                    colors.append((file_of(sq) + rank_of(sq)) % 2)
            white_bishops = sum(1 for letter in self.board if letter == "B")
            if len(colors) == 2 and white_bishops == 1 and colors[0] == colors[1]:
                return True
        return False

    def is_repetition_draw(self) -> bool:
        """Троекратное (и больше) повторение одной и той же позиции за партию."""
        return self.repeat_count >= self.REPEAT_DRAW

    def game_result(self) -> str | None:
        """None — игра продолжается, иначе строка результата (0-1, 1-0, 1/2-1/2)."""
        if self.is_checkmate():
            return "1-0" if not self.white_to_move else "0-1"
        if self.is_repetition_draw():
            return "1/2-1/2"
        if self.is_stalemate() or self.is_insufficient_material():
            return "1/2-1/2"
        if self.halfmove >= 100:
            return "1/2-1/2"
        return None

    # --- SAN -------------------------------------------------------------
    def san(self, move: Move) -> str:
        """Нотация SAN для легального хода этой позиции."""
        if move.castle == CASTLE_KING:
            base = "O-O"
        elif move.castle == CASTLE_QUEEN:
            base = "O-O-O"
        else:
            kind = kind_of(self.board[move.from_])
            mover = "" if kind == "P" else kind
            capture = "x" if move.is_capture else ""
            dest = sq_name(move.to)
            disamb = self._san_disambiguation(move)
            if kind == "P" and move.is_capture and not disamb:
                disamb = FILES[file_of(move.from_)]
            promo = "=" + move.promo if move.promo else ""
            base = f"{mover}{disamb}{capture}{dest}{promo}"
        after = self._apply(move)
        suffix = ""
        if after.is_checkmate():
            suffix = "#"
        elif after.in_check():
            suffix = "+"
        return base + suffix

    def _san_disambiguation(self, move: Move) -> str:
        if move.castle:
            return ""
        kind = kind_of(self.board[move.from_])
        if kind in ("K", "P"):
            return ""
        rivals = []
        for other in self.legal_moves():
            if other == move or other.to != move.to:
                continue
            if kind_of(self.board[other.from_]) != kind:
                continue
            rivals.append(other)
        if not rivals:
            return ""
        same_file = any(file_of(o.from_) == file_of(move.from_) for o in rivals)
        same_rank = any(rank_of(o.from_) == rank_of(move.from_) for o in rivals)
        if not same_file:
            return FILES[file_of(move.from_)]
        if not same_rank:
            return RANKS[rank_of(move.from_)]
        return sq_name(move.from_)

    def parse_san(self, text: str, legal: list[Move] | None = None) -> Move:
        """Разбор SAN-строки среди легальных ходов позиции."""
        raw = text.strip().rstrip("+#!?")
        if raw.startswith("0-0"):
            raw = "O-O" + raw[3:]
        legal = legal if legal is not None else self.legal_moves()
        if raw in ("O-O", "OO"):
            for m in legal:
                if m.castle == CASTLE_KING:
                    return m
            raise ValueError(f"рокировка O-O невозможна: {self.fen()}")
        if raw in ("O-O-O", "OOO"):
            for m in legal:
                if m.castle == CASTLE_QUEEN:
                    return m
            raise ValueError(f"рокировка O-O-O невозможна: {self.fen()}")

        m = re.match(r"^([NBRQK])?([a-h])?([1-8])?(x)?([a-h][1-8])(=([NBRQK]))?$", raw)
        if not m:
            raise ValueError(f"не SAN-ход: {text!r}")
        kind = m.group(1) or "P"
        from_file = FILES.index(m.group(2)) if m.group(2) else None
        from_rank = RANKS.index(m.group(3)) if m.group(3) else None
        dest = name_to_sq(m.group(5))
        promo = m.group(7) or ""
        matches = []
        for mv in legal:
            if mv.to != dest:
                continue
            if kind_of(self.board[mv.from_]) != kind:
                continue
            if promo != mv.promo:
                continue
            if from_file is not None and file_of(mv.from_) != from_file:
                continue
            if from_rank is not None and rank_of(mv.from_) != from_rank:
                continue
            if kind == "P" and mv.is_capture != bool(m.group(4)):
                continue
            matches.append(mv)
        if not matches:
            raise ValueError(f"SAN-ход не найден среди легальных: {text!r}")
        if len(matches) > 1:
            raise ValueError(f"SAN-ход неоднозначен: {text!r} ({[x.uci() for x in matches]})")
        return matches[0]

    # --- PGN -------------------------------------------------------------
    def to_pgn(self, moves: Sequence[str], result: str = "*",
              headers: dict[str, str] | None = None,
              marks: Sequence[str] = ()) -> str:
        """Собрать PGN из списка SAN-ходов (START_POSITION_FEN или FEN в заголовках).

        marks — знаки оценки тех же полуходов ('' — знака нет); в PGN они попадают
        кодами NAG сразу после хода, например «1. e4 $3 e5 $2».
        """
        head = {"Event": "?", "Site": "?", "Date": "?", "Round": "?",
                "White": "?", "Black": "?", "Result": result}
        if self.fen() != START_POSITION_FEN:
            head["FEN"] = self.fen()
            head["SetUp"] = "1"
        if headers:
            head.update(headers)
        lines = [f'[{k}] "{v}"' for k, v in head.items()]
        body = []
        token: list[str] = []
        pos = self.copy()
        ply = 0
        for san_text in moves:
            move = pos.parse_san(san_text)
            token.append(f"{pos.fullmove}." if pos.white_to_move else "")
            token.append(san_text)
            nag = MOVE_MARK_NAGS.get(marks[ply], "") if ply < len(marks) else ""
            if nag:
                token.append(nag)
            pos = pos.make_move(move)
            ply += 1
            if len(token) >= 8:
                body.append(" ".join(t for t in token if t))
                token = []
        token.append(result)
        body.append(" ".join(t for t in token if t))
        lines.append("")
        lines.append("\n".join(body))
        return "\n".join(lines)

    def __str__(self) -> str:  # pragma: no cover - отладочная печать
        rows = []
        for rank in range(7, -1, -1):
            row = []
            for file_ in range(8):
                letter = self.board[sq_of(file_, rank)]
                row.append(letter or ".")
            rows.append(" ".join(row) + f"  {rank + 1}")
        return "\n".join(rows) + "\n  a b c d e f g h\n" + self.fen()


# ---------------------------------------------------------------------------
# Разбор FEN и проверка позиции (нужно для режима произвольной расстановки)
# ---------------------------------------------------------------------------

_FEN_RE = re.compile(
    r"^(8/8/8/8/8/8/8/8|[rnbqkpRNBQKP1-8/]+)\s+([wb])"
    r"(?:\s+([KQkq]+|-))?(?:\s+([a-h][1-8]|-))?(?:\s+(\d+)\s+(\d+))?$")


def parse_fen(text: str) -> Position:
    """Разобрать FEN. Допускается опускать поля ep и счётчики."""
    raw = " ".join(text.split())
    m = _FEN_RE.match(raw)
    if not m:
        raise ValueError(f"некорректный FEN: {text!r}")
    board_part, side, castle, ep, half, full = m.groups()
    board = [""] * 64
    ranks = board_part.split("/")
    if len(ranks) != 8:
        raise ValueError(f"FEN: ожидается 8 рангов, получено {len(ranks)}")
    for i, row in enumerate(ranks):
        rank = 7 - i
        file_ = 0
        for ch in row:
            if ch.isdigit():
                file_ += int(ch)
                if file_ > 8:
                    raise ValueError(f"FEN: переполнение ранга {i + 1}: {row!r}")
            else:
                if ch not in "pnbrqkPNBRQK" or file_ > 7:
                    raise ValueError(f"FEN: недопустимый символ {ch!r} в ранге {i + 1}")
                board[sq_of(file_, rank)] = ch
                file_ += 1
        if file_ != 8:
            raise ValueError(f"FEN: ранг {i + 1} заполнен не до конца ({row!r})")
    castling = set()
    for ch in (castle or "-"):
        if ch == "K":
            castling.add("WK")
        elif ch == "Q":
            castling.add("WQ")
        elif ch == "k":
            castling.add("BK")
        elif ch == "q":
            castling.add("BQ")
    ep_sq = None if not ep or ep == "-" else name_to_sq(ep)
    return Position(board, side == "w", frozenset(castling), ep_sq,
                    int(half or 0), int(full or 1))


#: сколько фигур и пешек у одной стороны помещается в обычные шахматы: стандартный
#: UCI-движок (Stockfish) позицию с большим числом не принимает вовсе
PIECES_PER_SIDE_LIMIT = 16
PAWNS_PER_SIDE_LIMIT = 8
#: слова замечаний про эти лимиты — по ним их узнают fen_hard_problems и gui
PIECE_LIMIT_MARKS = ("максимум 16", "максимум 8")


def over_standard_limits(fen: str) -> bool:
    """True, если у стороны больше 16 фигур или 8 пешек.

    Такую позицию не играет шахматный движок, но играет fairy-движок
    (Fairy-Stockfish): для него лишних фигур не бывает.
    """
    return any(any(mark in item for mark in PIECE_LIMIT_MARKS)
               for item in fen_problems(fen))


def fen_problems(fen: str) -> list[str]:
    """Список замечаний к FEN (пусто = позицию можно передать Stockfish).

    Жёсткие ошибки (нет королей, король под боем у стороны, которая не ходит)
    делают позицию нелегальной для UCI; остальные — предупреждения, движок их
    принимает, но игроку полезно знать.
    """
    problems: list[str] = []
    try:
        pos = parse_fen(fen)
    except ValueError as exc:
        return [str(exc)]
    white_king = pos.king_square(WHITE)
    black_king = pos.king_square(BLACK)
    if white_king < 0 and black_king < 0:
        problems.append("на доске нет обоих королей")
    elif white_king < 0:
        problems.append("нет белого короля")
    elif black_king < 0:
        problems.append("нет чёрного короля")
    else:
        if pos.attacked_by(white_king, BLACK) and pos.attacked_by(black_king, WHITE):
            problems.append("оба короля под боем одновременно")
        elif pos.attacked_by(white_king, BLACK) and not pos.white_to_move:
            problems.append("белый король под боем, но очередь хода у чёрных")
        elif pos.attacked_by(black_king, WHITE) and pos.white_to_move:
            problems.append("чёрный король под боем, но очередь хода у белых")
        # соседство королей
        king_delta = abs(file_of(white_king) - file_of(black_king))
        rank_delta = abs(rank_of(white_king) - rank_of(black_king))
        if king_delta <= 1 and rank_delta <= 1:
            problems.append("короли стоят вплотную друг к другу")
    counts = pos.material_count()
    if counts["K"] != 2:
        problems.append("должно быть ровно по одному королю у каждой стороны")
    if counts["P"] > 16:
        problems.append("слишком много пешек (>16)")
    for kind in "NBRQ":
        if counts[kind] > 10:
            problems.append(f"слишком много: {KIND_NAMES[kind]} ({counts[kind]})")
    # Stockfish берёт не больше 16 фигур и 8 пешек на сторону: расстановка «лишняя
    # фигура» для него — unsupported position, и он молчит вместо хода.
    for color, name in ((WHITE, "белых"), (BLACK, "чёрных")):
        total = sum(1 for letter in pos.board if letter and color_of(letter) == color)
        pawns = sum(1 for letter in pos.board if letter == piece_letter("P", color))
        if total > PIECES_PER_SIDE_LIMIT:
            problems.append("у %s слишком много фигур: %d (максимум %d)"
                            % (name, total, PIECES_PER_SIDE_LIMIT))
        if pawns > PAWNS_PER_SIDE_LIMIT:
            problems.append("у %s слишком много пешек: %d (максимум %d)"
                            % (name, pawns, PAWNS_PER_SIDE_LIMIT))
    for sq, letter in enumerate(pos.board):
        if kind_of(letter) == "P" and rank_of(sq) in (0, 7):
            problems.append(f"пешка на последней горизонтали: {sq_name(sq)}")
            break
    for tag, home in (("WK", 0), ("WQ", 0), ("BK", 7), ("BQ", 7)):
        if tag in pos.castling:
            color = WHITE if tag[0] == "W" else BLACK
            corner = 0 if tag[1] == "Q" else 7
            if pos.board[sq_of(4, home)] != piece_letter("K", color):
                problems.append(f"право рокировки {tag}, но король не на своей линии")
            if pos.board[sq_of(corner, home)] != piece_letter("R", color):
                problems.append(f"право рокировки {tag}, но ладьи нет на {sq_name(sq_of(corner, home))}")
    if pos.ep is not None:
        fwd = 1 if pos.white_to_move else -1
        pawn_sq = pos.ep - fwd
        expected = piece_letter("P", pos.opponent())
        if pos.board[pawn_sq] != expected:
            problems.append(f"поле взятия на проходе {sq_name(pos.ep)} без вражеской пешки позади")
    return problems


#: замечания, которые делают позицию нелегальной для игры и для UCI
HARD_PROBLEM_MARKS = (
    "на доске нет обоих королей",
    "нет белого короля",
    "нет чёрного короля",
    "ровно по одному королю",
    "оба короля под боем",
    "под боем, но очередь хода",
    "короли стоят вплотную",
    *PIECE_LIMIT_MARKS,
)


def fen_hard_problems(fen: str, *, fairy: bool = False) -> list[str]:
    """Из замечаний fen_problems вернуть только те, что блокируют игру.

    С такой позицией нельзя делать ходы, начинать партию и передавать её
    Stockfish: не хватает королей, королей больше одного, король под боем у
    стороны, которая не ходит, короли стоят вплотную, или у стороны больше
    16 фигур и 8 пешек — такую позицию не принимает даже сам движок.

    fairy=True снимает последние два пункта: их играет Fairy-Stockfish, и
    интерфейс уже выбрал именно его.
    """
    try:
        parse_fen(fen)
    except ValueError as exc:
        return [str(exc)]
    marks = HARD_PROBLEM_MARKS
    if fairy:
        marks = tuple(mark for mark in marks if mark not in PIECE_LIMIT_MARKS)
    return [item for item in fen_problems(fen)
            if any(mark in item for mark in marks)]


def infer_castling(pos: Position) -> frozenset[str]:
    """Определить права рокировки по расположению королей и ладей (для расстановки)."""
    rights = set()
    for color, tag, home in ((WHITE, "W", 0), (BLACK, "B", 7)):
        if pos.board[sq_of(4, home)] == piece_letter("K", color):
            if pos.board[sq_of(7, home)] == piece_letter("R", color):
                rights.add(tag + CASTLE_KING)
            if pos.board[sq_of(0, home)] == piece_letter("R", color):
                rights.add(tag + CASTLE_QUEEN)
    return frozenset(rights)


# ---------------------------------------------------------------------------
# perft — проверка правильности генератора ходов
# ---------------------------------------------------------------------------

def perft(pos: Position, depth: int) -> int:
    """Подсчёт листовых позиций на заданную глубину (тест корректности правил)."""
    if depth <= 0:
        return 1
    if depth == 1:
        return len(pos.legal_moves())
    total = 0
    for move in pos.legal_moves():
        total += perft(pos._apply(move), depth - 1)
    return total


# Классические позиции и известные значения perft (d1..d5).
# Значения d1..d4 проверены этим генератором на данной машине; d5 взяты из
# общепринятых таблиц perft (совпадают с python-chess на d1..d4).
PERFT_POSITIONS: list[tuple[str, int, list[int]]] = [
    ("startpos rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",
     5, [20, 400, 8902, 197281, 4865609]),
    ("kiwipete r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1",
     5, [48, 2039, 97862, 4085603, 193690690]),
    ("pos3 8/2p5/3p4/KP5r/1R3p1k/8/4P1P1/8 w - - 0 1",
     5, [14, 191, 2812, 43238, 674624]),
    ("pos4 r3k2r/Pppp1ppp/1b3nbN/nP6/BBP1P3/q4N2/Pp1P2PP/R2Q1RK1 w kq - 0 1",
     5, [6, 264, 9467, 422333, 15833292]),
    ("pos5 rnbq1k1r/pp1Pbppp/2p5/8/2B5/8/PPP1NnPP/RNBQK2R w KQ - 1 8",
     5, [44, 1486, 62379, 2103487, 89941194]),
    ("pos6 r4rk1/1pp1qppp/p1np1n2/2b1p1B1/2B1P1b1/P1NP1N2/1PP1QPPP/R4RK1 w - - 0 10",
     5, [46, 2079, 89890, 3894594, 164075551]),
]


# ---------------------------------------------------------------------------
# Простейшая запись партии (для gui/cli)
# ---------------------------------------------------------------------------

class GameRecord:
    """История партии: FEN до первого хода + список ходов с ответами движка."""

    def __init__(self, start: Position):
        self.start_fen = start.fen()
        self.moves: list[Move] = []
        self.sans: list[str] = []
        #: знаки оценки тех же полуходов ('' — знака нет)
        self.marks: list[str] = []
        self.position = start.copy()
        #: ключи всех позиций партии, включая стартовую: по ним считается
        #: троекратное повторение позиции
        self.keys: list[tuple] = [self.position.key()]
        self.position.repeat_count = 1

    def apply(self, move: Move, san: str | None = None, mark: str = "") -> None:
        san = san or self.position.san(move)
        self.moves.append(move)
        self.sans.append(san)
        self.marks.append(mark)
        self.position = self.position.make_move(move)
        #: переносим на позицию число её встреч за партию: game_result() сам
        #: заметит троекратное повторение, когда до него дойдёт
        self.keys.append(self.position.key())
        self.position.repeat_count = self.keys.count(self.position.key())

    def undo(self) -> Move | None:
        """Отменить последний ход и вернуть его (если он был)."""
        if not self.moves:
            return None
        move = self.moves.pop()
        self.sans.pop()
        self.marks.pop()
        self._replay()
        return move

    def _replay(self) -> None:
        pos = parse_fen(self.start_fen)
        keys = [pos.key()]
        for move in self.moves:
            pos = pos.make_move(move)
            keys.append(pos.key())
        pos.repeat_count = keys.count(pos.key())
        self.position = pos
        self.keys = keys

    def pgn(self, result: str = "*", headers: dict[str, str] | None = None) -> str:
        return parse_fen(self.start_fen).to_pgn(self.sans, result, headers, self.marks)

    def movetext(self) -> str:
        out: list[str] = []
        pos = parse_fen(self.start_fen)
        for i, san in enumerate(self.sans):
            if pos.white_to_move:
                out.append(f"{pos.fullmove}.")
            out.append(san)
            pos = pos.make_move(pos.parse_san(san))
        return " ".join(out)

    def last_san(self) -> str:
        return self.sans[-1] if self.sans else ""
