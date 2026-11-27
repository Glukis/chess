# -*- coding: utf-8 -*-
"""Тесты правил шахмат: FEN, легальность ходов, perft, SAN/PGN, итоги партии.

Запуск:
    py -X utf8 test_rules.py
Глубокий perft (до глубины 5, несколько минут):
    $env:CHESS_DEEP_PERFT="1"; py -X utf8 test_rules.py
"""
from __future__ import annotations

import os
import unittest

import rules

DEEP_PERFT = os.environ.get("CHESS_DEEP_PERFT") == "1"
#: какие глубины проверяем без env-флага (быстро) для каждой эталонной позиции
SHALLOW_DEPTH = {
    "startpos": 4,
    "kiwipete": 3,
    "pos3": 4,
    "pos4": 4,
    "pos5": 3,
    "pos6": 3,
}
#: глубины для глубокого прогона (kiwipete на глубине 5 в чистом Python слишком долог)
DEEP_DEPTH = {
    "startpos": 5,
    "kiwipete": 4,
    "pos3": 5,
    "pos4": 5,
    "pos5": 4,
    "pos6": 4,
}


def name_and_fen(entry: str) -> tuple[str, str]:
    """Записи PERFT_POSITIONS выглядят как «имя FEN» — разделяем."""
    name, fen = entry.split(" ", 1)
    return name, fen


# ---------------------------------------------------------------------------
# FEN
# ---------------------------------------------------------------------------

class TestFen(unittest.TestCase):
    def test_начальная_позиция_round_trip(self):
        pos = rules.Position.starting()
        self.assertEqual(pos.fen(), rules.START_POSITION_FEN)
        self.assertTrue(pos.white_to_move)
        self.assertEqual(set(pos.castling), {"WK", "WQ", "BK", "BQ"})

    def test_рокировка_в_fen_буквами_KQkq(self):
        pos = rules.Position.starting()
        fen = pos.fen().split(" ")[2]
        self.assertEqual(fen, "KQkq")
        self.assertNotIn("WK", fen)

    def test_частичные_права_рокировки(self):
        pos = rules.parse_fen("4k2q/8/8/8/8/8/8/R3K3 b Q - 0 1")
        self.assertEqual(set(pos.castling), {"WQ"})
        self.assertEqual(pos.fen().split(" ")[2], "Q")
        self.assertFalse(pos.white_to_move)

    def test_пустая_доска(self):
        pos = rules.Position.empty()
        self.assertEqual(pos.fen(), rules.EMPTY_BOARD_FEN)
        self.assertEqual(pos.legal_moves(), [])

    def test_можно_опустить_последние_поля(self):
        pos = rules.parse_fen("4k3/8/8/8/8/8/8/4K3 w")
        self.assertEqual(pos.halfmove, 0)
        self.assertEqual(pos.fullmove, 1)
        self.assertIsNone(pos.ep)

    def test_плохой_fen_вызывает_ошибку(self):
        for bad in ("не fen", "8/8/8/8/8/8/8 w - - 0 1", "9/8/8/8/8/8/8/8 w - - 0 1",
                    "8/8/8/8/8/8/8/8 x - - 0 1", "8/8/8/8/8/8/8/8 w KQxq - 0 1"):
            with self.assertRaises(ValueError, msg=bad):
                rules.parse_fen(bad)

    def test_взятие_на_проходе_в_fen(self):
        pos = rules.parse_fen("4k3/8/8/3pP3/8/8/8/4K3 w - d6 0 1")
        self.assertEqual(pos.ep, rules.name_to_sq("d6"))
        self.assertEqual(pos.fen().split(" ")[3], "d6")


# ---------------------------------------------------------------------------
# Ходы и легальность
# ---------------------------------------------------------------------------

class TestMoves(unittest.TestCase):
    def test_в_startpos_20_ходов(self):
        self.assertEqual(len(rules.Position.starting().legal_moves()), 20)

    def test_двойной_ход_пешки_задаёт_поле_взятия(self):
        pos = rules.Position.starting().make_move("e2e4")
        self.assertEqual(pos.ep, rules.name_to_sq("e3"))
        self.assertEqual(pos.piece(rules.name_to_sq("e4")), "P")
        self.assertEqual(pos.piece(rules.name_to_sq("e2")), "")
        pos2 = pos.make_move("d7d5")
        self.assertEqual(pos2.ep, rules.name_to_sq("d6"))

    def test_взятие_на_проходе_снимает_пешку(self):
        pos = rules.parse_fen("4k3/8/8/3pP3/8/8/8/4K3 w - d6 0 1")
        after = pos.make_move("e5d6")
        self.assertEqual(after.piece(rules.name_to_sq("d6")), "P")
        self.assertEqual(after.piece(rules.name_to_sq("d5")), "")
        move = pos.resolve("e5d6")
        self.assertTrue(move.is_ep)
        self.assertEqual(move.captured, "p")   # взята чёрная пешка

    def test_рокировка_обе_стороны_и_перестановка_ладьи(self):
        pos = rules.parse_fen("4k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1")
        kingside = pos.resolve("e1g1")
        queenside = pos.resolve("e1c1")
        self.assertTrue(kingside.castle and queenside.castle)
        short = pos.make_move(kingside)
        self.assertEqual(short.piece(rules.name_to_sq("g1")), "K")
        self.assertEqual(short.piece(rules.name_to_sq("f1")), "R")
        self.assertEqual(short.piece(rules.name_to_sq("e1")), "")
        self.assertEqual(short.piece(rules.name_to_sq("h1")), "")
        long = pos.make_move(queenside)
        self.assertEqual(long.piece(rules.name_to_sq("c1")), "K")
        self.assertEqual(long.piece(rules.name_to_sq("d1")), "R")
        self.assertEqual(set(short.castling), {"BK", "BQ"})
        self.assertEqual(set(long.castling), {"BK", "BQ"})

    def test_черные_тоже_рокируются(self):
        pos = rules.parse_fen("4k2r/8/8/8/8/8/8/R3K2R b KQkq - 0 1").make_move("e8g8")
        self.assertEqual(pos.piece(rules.name_to_sq("g8")), "k")
        self.assertEqual(pos.piece(rules.name_to_sq("f8")), "r")

    def test_рокировка_невозможна_через_атакованное_поле(self):
        pos = rules.parse_fen("4k2r/8/8/8/8/8/5r2/R3K2R w KQ - 0 1")
        self.assertNotIn("e1g1", [m.uci() for m in pos.legal_moves()])
        self.assertIn("e1c1", [m.uci() for m in pos.legal_moves()])

    def test_рокировка_невозможна_если_король_уже_ходил(self):
        pos = rules.parse_fen("4k2r/8/8/8/8/8/8/R3K2R w - - 0 1")
        self.assertNotIn("e1g1", [m.uci() for m in pos.legal_moves()])

    def test_рокировка_теряется_при_ходе_ладьи(self):
        pos = rules.parse_fen("r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1")
        after = pos.make_move("h1h4")
        self.assertNotIn("WK", set(after.castling))
        self.assertIn("WQ", set(after.castling))

    def test_взятие_ладьи_отнимает_право_рокировки(self):
        pos = rules.parse_fen("r3k2r/8/8/8/8/8/8/R3K2R b KQkq - 0 1")
        after = pos.make_move("a8a1")
        self.assertNotIn("WQ", set(after.castling))   # белая ладья a1 побита
        self.assertNotIn("BQ", set(after.castling))   # чёрная ладья ушла с a8
        self.assertIn("WK", set(after.castling))
        self.assertIn("BK", set(after.castling))

    def test_связанный_конь_не_может_двигаться(self):
        pos = rules.parse_fen("4r2k/8/8/8/8/8/4N3/4K3 w - - 0 1")
        legal = [m.uci() for m in pos.legal_moves()]
        pseudo = [m.uci() for m in pos.generate_moves() if m.from_ == rules.name_to_sq("e2")]
        self.assertTrue(pseudo)                       # конь ходит, но...
        self.assertFalse([uci for uci in legal if uci.startswith("e2")])   # ...он связан
        self.assertIn("e1d2", legal)                  # король может уйти

    def test_нельзя_оставить_короля_под_боем(self):
        pos = rules.parse_fen("4k3/8/8/8/8/8/6r1/6K1 w - - 0 1")
        names = [rules.sq_name(m.to) for m in pos.legal_moves() if m.from_ == rules.name_to_sq("g1")]
        self.assertNotIn("f2", names)
        self.assertNotIn("h2", names)
        self.assertIn("g2", names)   # ладью без защиты можно взять

    def test_превращение_даёт_четыре_варианта(self):
        pos = rules.parse_fen("8/P7/8/8/8/8/8/k6K w - - 0 1")
        promo = [m for m in pos.legal_moves() if m.is_promo]
        self.assertEqual(len(promo), 4)
        self.assertEqual(sorted(m.promo for m in promo), ["B", "N", "Q", "R"])
        after = pos.make_move("a7a8q")
        self.assertEqual(after.piece(rules.name_to_sq("a8")), "Q")
        self.assertEqual(after.material_count()["P"], 0)

    def test_превращение_со_взятием(self):
        pos = rules.parse_fen("1q5k/P7/8/8/8/8/8/K7 w - - 0 1")
        move = pos.resolve("a7b8q")
        self.assertTrue(move.is_promo and move.is_capture)
        self.assertEqual(pos.san(move), "axb8=Q+")
        after = pos.make_move(move)
        self.assertEqual(after.piece(rules.name_to_sq("b8")), "Q")
        self.assertEqual(after.material_count()["Q"], 1)

    def test_мат_по_последней_горизонтали(self):
        pos = rules.parse_fen("6k1/5ppp/8/8/8/8/8/R5K1 w - - 0 1")
        self.assertEqual(pos.san(pos.resolve("a1a8")), "Ra8#")
        mated = pos.make_move("a1a8")
        self.assertTrue(mated.is_checkmate())
        self.assertEqual(mated.game_result(), "1-0")

    def test_шах_обязывает_отвечать(self):
        pos = rules.parse_fen("4k3/8/8/4R3/8/8/8/4K3 b - - 0 1")
        self.assertTrue(pos.in_check())
        names = sorted(rules.sq_name(m.to) for m in pos.legal_moves())
        self.assertEqual(names, ["d7", "d8", "f7", "f8"])
        self.assertNotIn("e7", names)   # остаться на линии шаха нельзя

    def test_uci_round_trip(self):
        pos = rules.Position.starting()
        for move in pos.legal_moves():
            self.assertEqual(rules.Move.from_uci(move.uci()), move)
        pos = rules.parse_fen("8/P6k/8/8/8/8/8/K7 w - - 0 1")
        for move in pos.legal_moves():
            self.assertEqual(rules.Move.from_uci(move.uci()), move)

    def test_resolve_принимает_строку_и_отвергает_чушь(self):
        pos = rules.Position.starting()
        self.assertEqual(pos.resolve("e2e4").uci(), "e2e4")
        self.assertEqual(pos.resolve("e4").uci(), "e2e4")     # SAN тоже understood
        with self.assertRaises(ValueError):
            pos.resolve("e2e5")

    def test_позиция_неизменяема(self):
        pos = rules.Position.starting()
        before = pos.fen()
        after = pos.make_move("d2d4")
        self.assertEqual(pos.fen(), before)
        self.assertNotEqual(after.fen(), before)
        self.assertEqual(after.material_count()["P"], pos.material_count()["P"])


# ---------------------------------------------------------------------------
# perft — сверка с известными значениями
# ---------------------------------------------------------------------------

class TestPerft(unittest.TestCase):
    def test_эталоны(self):
        table = DEEP_DEPTH if DEEP_PERFT else SHALLOW_DEPTH
        for entry, max_depth, counts in rules.PERFT_POSITIONS:
            name, fen = name_and_fen(entry)
            depth = min(table.get(name, 3), max_depth)
            for index in range(depth):
                got = rules.perft(rules.parse_fen(fen), index + 1)
                self.assertEqual(got, counts[index], f"{name}: глубина {index + 1}")

    def test_perft_глубина_1_равен_числу_легальных_ходов(self):
        for entry, _, _ in rules.PERFT_POSITIONS:
            _, fen = name_and_fen(entry)
            pos = rules.parse_fen(fen)
            self.assertEqual(rules.perft(pos, 1), len(pos.legal_moves()))

    def test_startpos_глубина_5(self):
        if not DEEP_PERFT:
            self.skipTest("поставьте CHESS_DEEP_PERFT=1 для глубокого perft")
        counts = rules.PERFT_POSITIONS[0][2]
        self.assertEqual(rules.perft(rules.Position.starting(), 5), counts[4])


# ---------------------------------------------------------------------------
# SAN и PGN
# ---------------------------------------------------------------------------

class TestSan(unittest.TestCase):
    def test_фигуры_и_взятия(self):
        start = rules.Position.starting()
        self.assertEqual(start.san(start.resolve("e2e4")), "e4")
        self.assertEqual(start.san(start.resolve("g1f3")), "Nf3")
        self.assertEqual(start.san(start.resolve("d2d4")), "d4")
        after = start.make_move("e2e4").make_move("d7d5")
        self.assertEqual(after.san(after.resolve("e4d5")), "exd5")
        self.assertEqual(after.make_move("e4d5").piece(rules.name_to_sq("d5")), "P")

    def test_различение_по_файлу(self):
        pos = rules.parse_fen("4k3/8/8/8/8/4K3/8/R6R w - - 0 1")   # ладьи a1 и h1 бьют d1
        self.assertEqual(pos.san(pos.resolve("a1d1")), "Rad1")

    def test_различение_по_рангу(self):
        pos = rules.parse_fen("R7/8/6k1/8/8/8/R7/7K w - - 0 1")
        self.assertEqual(pos.san(pos.resolve("a2a4")), "R2a4")

    def test_различение_коней(self):
        pos = rules.parse_fen("4k3/8/8/8/8/4N3/8/N6K w - - 0 1")
        self.assertEqual(pos.san(pos.resolve("a1c2")), "Nac2")

    def test_рокировка_в_san(self):
        pos = rules.parse_fen("4k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1")
        self.assertEqual(pos.san(pos.resolve("e1g1")), "O-O")
        self.assertEqual(pos.san(pos.resolve("e1c1")), "O-O-O")
        black = rules.parse_fen("4k2r/8/8/8/8/8/8/R3K2R b KQkq - 0 1")
        self.assertEqual(black.san(black.resolve("e8g8")), "O-O")

    def test_шах_и_мат_символы(self):
        pos = rules.parse_fen("7k/8/8/8/8/8/8/R5K1 w - - 0 1")
        self.assertEqual(pos.san(pos.resolve("a1a8")), "Ra8+")
        self.assertTrue(pos.make_move("a1a8").in_check())

    def test_parse_san_возвращает_тот_же_ход(self):
        pos = rules.Position.starting()
        for text in ("e4", "Nf3", "d4", "a4", "b3", "Nh3", "Nc3"):
            move = pos.parse_san(text)
            self.assertEqual(pos.san(move), text)

    def test_длинная_партия_через_parse_san(self):
        line = ["e4", "c5", "Nf3", "d6", "d4", "Bg4", "d5", "Nf6", "Bb5+", "Nbd7"]
        pos = rules.Position.starting()
        for text in line:
            move = pos.parse_san(text)
            pos = pos.make_move(move)
        self.assertEqual(pos.fullmove, 6)
        self.assertTrue(pos.white_to_move)   # после 10 полуходов ход у белых

    def test_parse_san_отвергает_невозможный_ход(self):
        pos = rules.Position.starting()
        for bad in ("e5", "Ke4", "Nxe4", "O-O", "Qd3"):
            with self.assertRaises(ValueError, msg=bad):
                pos.parse_san(bad)

    def test_pgn_обычная_партия(self):
        pgn = rules.Position.starting().to_pgn(["e4", "c5", "Nf3", "d6"], "*")
        self.assertIn('[Result] "*"', pgn)
        self.assertIn("1. e4 c5", pgn)
        self.assertIn("2. Nf3 d6", pgn)
        self.assertNotIn("[FEN]", pgn)

    def test_pgn_пользовательская_позиция(self):
        pos = rules.parse_fen("4k3/8/8/8/8/8/8/R3K3 w - - 0 1")
        pgn = pos.to_pgn(["Ra4"], "*", {"White": "Аня", "Black": "Боря"})
        self.assertIn('[FEN] "4k3/8/8/8/8/8/8/R3K3 w - - 0 1"', pgn)
        self.assertIn('[SetUp] "1"', pgn)
        self.assertIn('[White] "Аня"', pgn)

    def test_pgn_со_знаками_хода(self):
        marks = ("!!", "", "?!", "??")
        pgn = rules.Position.starting().to_pgn(["e4", "c5", "Nf3", "d6"], "*", marks=marks)
        # знаки в PGN живут кодами NAG: !! = $3, ?! = $6, ?? = $4
        self.assertIn("1. e4 $3 c5", pgn)
        self.assertIn("2. Nf3 $6", pgn)
        self.assertIn("d6 $4", pgn)
        # без знаков текст тот же, что и раньше
        plain = rules.Position.starting().to_pgn(["e4", "c5", "Nf3", "d6"], "*")
        self.assertNotIn("$", plain)

    def test_pgn_знаков_больше_чем_ходов(self):
        # лишние знаки молча игнорируются: PGN не должен съехать в пустоту
        pgn = rules.Position.starting().to_pgn(["e4"], "*", marks=("!", "!!", "?"))
        self.assertIn("1. e4 $1", pgn)
        self.assertNotIn("$3", pgn)

    def test_знаки_известны_и_согласованы(self):
        self.assertEqual(len(rules.MOVE_MARK_GLYPHS), 6)
        self.assertEqual(sorted(rules.MOVE_MARK_NAGS), sorted(rules.MOVE_MARK_GLYPHS))
        self.assertEqual(rules.MOVE_MARK_NAGS["!!"], "$3")
        self.assertEqual(rules.MOVE_MARK_NAGS["??"], "$4")


# ---------------------------------------------------------------------------
# Итоги партии
# ---------------------------------------------------------------------------

class TestGameResult(unittest.TestCase):
    def test_мат(self):
        pos = rules.parse_fen("6k1/5ppp/8/8/8/8/8/R5K1 w - - 0 1").make_move("a1a8")
        self.assertEqual(pos.game_result(), "1-0")

    def test_мат_белых(self):
        pos = rules.parse_fen("r5k1/5ppp/8/8/8/8/5PPP/6K1 b - - 0 1").make_move("a8a1")
        self.assertEqual(pos.game_result(), "0-1")

    def test_пат(self):
        pos = rules.parse_fen("7k/5K2/6Q1/8/8/8/8/8 b - - 0 1")
        self.assertFalse(pos.in_check())
        self.assertTrue(pos.is_stalemate())
        self.assertEqual(pos.game_result(), "1/2-1/2")

    def test_недостаточно_материала(self):
        cases = (("4k3/8/8/8/8/8/8/4K3 w - - 0 1", True),      # K vs K
                 ("4k3/8/8/8/8/8/8/4KB2 w - - 0 1", True),     # K+B vs K
                 ("4k3/8/8/8/8/8/8/4KN2 w - - 0 1", True),     # K+N vs K
                 ("2b1k3/8/8/8/8/8/8/3BK3 w - - 0 1", True),   # слоны на клетках одного цвета
                 ("2b1k3/8/8/8/8/8/8/2B1K3 w - - 0 1", False),  # слоны на разных цветах клеток
                 ("4k3/8/8/8/8/8/8/3KNN2 w - - 0 1", False),    # два коня — мат поставить можно
                 ("4k3/8/8/8/8/8/8/R3K3 w - - 0 1", False),    # ладья
                 ("4k3/8/8/8/8/8/4P3/4K3 w - - 0 1", False))   # пешка
        for fen, expected in cases:
            self.assertEqual(rules.parse_fen(fen).is_insufficient_material(), expected, fen)

    def test_правило_50_ходов(self):
        pos = rules.parse_fen("4k3/8/8/8/8/8/8/R3K3 w - - 100 90")
        self.assertEqual(pos.game_result(), "1/2-1/2")

    def test_игра_продолжается(self):
        self.assertIsNone(rules.Position.starting().game_result())


# ---------------------------------------------------------------------------
# Проверки корректности расставленной позиции
# ---------------------------------------------------------------------------

class TestPositionChecks(unittest.TestCase):
    def test_начальная_позиция_чистая(self):
        self.assertEqual(rules.fen_problems(rules.START_POSITION_FEN), [])
        self.assertEqual(rules.fen_hard_problems(rules.START_POSITION_FEN), [])

    def test_нет_королей(self):
        problems = rules.fen_hard_problems(rules.EMPTY_BOARD_FEN)
        self.assertTrue(problems)

    def test_нет_белого_короля(self):
        problems = rules.fen_hard_problems("8/8/8/8/8/8/8/k7 w - - 0 1")
        self.assertTrue(any("белого короля" in p for p in problems))

    def test_два_белых_короля(self):
        problems = rules.fen_hard_problems("4k3/8/8/8/8/8/8/K1K5 w - - 0 1")
        self.assertTrue(any("ровно по одному королю" in p for p in problems))

    def test_король_под_боем_у_той_стороны_что_не_ходит(self):
        problems = rules.fen_hard_problems("4k3/8/8/8/4R3/8/8/4K3 w - - 0 1")
        self.assertTrue(any("очередь хода" in p for p in problems))
        # а если ходит та сторона, что под боем — всё в порядке
        self.assertEqual(rules.fen_hard_problems("4k3/8/8/8/4R3/8/8/4K3 b - - 0 1"), [])

    def test_короли_вплотную(self):
        problems = rules.fen_hard_problems("8/8/8/8/8/8/6K1/7k w - - 0 1")
        self.assertTrue(any("вплотную" in p for p in problems))

    def test_мягкие_замечания_не_мешают_играть(self):
        fen = "4k3/8/8/8/8/8/8/R3K3 w KQkq - 0 1"     # права есть, ладей уже нет
        self.assertTrue(rules.fen_problems(fen))
        self.assertEqual(rules.fen_hard_problems(fen), [])

    def test_лишняя_пешка_на_последней_горизонтали(self):
        fen = "P3k3/8/8/8/8/8/8/4K3 w - - 0 1"
        self.assertTrue(rules.fen_problems(fen))

    def test_лишняя_фигура_у_белых(self):
        # ручной расстановки так не бывает: лишняя ладья стала белым ферзём,
        # у белых 17 фигур, и Stockfish отвергает позицию молча
        fen = "Qrbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"
        problems = rules.fen_hard_problems(fen)
        self.assertTrue(any("у белых" in p and "максимум 16" in p for p in problems))

    def test_лишняя_пешка_у_чёрных(self):
        fen = "4k3/pppppppp/4p3/8/8/8/8/4K3 b - - 0 1"
        problems = rules.fen_hard_problems(fen)
        self.assertTrue(any("у чёрных" in p and "максимум 8" in p for p in problems))

    def test_полный_набор_из_16_фигур_нормален(self):
        fen = "4k3/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"   # 16 белых, 16 чёрных
        self.assertEqual(rules.fen_hard_problems(fen), [])

    def test_с_fairy_лишние_фигуры_не_помеха(self):
        # Fairy-Stockfish играет позиции за пределами шахматных лимитов: для него
        # эти замечания оставляем, но играть они не мешают.
        extra_queen = "Qrbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"
        ninth_pawn = "4k3/pppppppp/4p3/8/8/8/8/4K3 b - - 0 1"
        for fen in (extra_queen, ninth_pawn):
            self.assertTrue(rules.fen_problems(fen))          # замечание видно
            self.assertTrue(rules.fen_hard_problems(fen))     # без Fairy играть нельзя
            self.assertEqual(rules.fen_hard_problems(fen, fairy=True), [])

    def test_с_fairy_прочие_беды_остаются(self):
        # Fairy снимает только лимиты фигур: без короля, с королями вплотную или с
        # разбитым FEN он играть не будет.
        still_bad = ("4k3/8/8/8/8/8/8/8 w - - 0 1",        # нет белого короля
                     "8/8/8/8/8/8/6K1/7k w - - 0 1",       # короли вплотную
                     "не fen")                             # строку не разобрать
        for fen in still_bad:
            self.assertTrue(rules.fen_hard_problems(fen, fairy=True), fen)
        # а замечания вроде «право рокировки есть, а ладьи нет» не мешают и ему
        self.assertEqual(rules.fen_hard_problems("4k3/8/8/8/8/8/8/R3K3 w KQkq - 0 1",
                                                 fairy=True), [])

    def test_невозможность_позиции_узнаёт_только_лимиты(self):
        self.assertFalse(rules.over_standard_limits(rules.START_POSITION_FEN))
        self.assertFalse(rules.over_standard_limits(
            "4k3/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w - - 0 1"))
        self.assertTrue(rules.over_standard_limits(
            "Qrbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"))
        # нелегальное по другим причинам невозможной позицией не считается
        self.assertFalse(rules.over_standard_limits("4k3/8/8/8/8/8/8/8 w - - 0 1"))

    def test_разбитый_fen_в_hard_problems(self):
        self.assertTrue(rules.fen_hard_problems("не fen"))


class TestInferCastling(unittest.TestCase):
    def test_полные_права(self):
        pos = rules.parse_fen("r3k2r/8/8/8/8/8/8/R3K2R w - - 0 1")
        self.assertEqual(set(rules.infer_castling(pos)), {"WK", "WQ", "BK", "BQ"})

    def test_прав_нет(self):
        pos = rules.parse_fen("4k3/8/8/8/8/8/8/4K3 w - - 0 1")
        self.assertEqual(set(rules.infer_castling(pos)), set())

    def test_ладья_не_на_своем_углу(self):
        pos = rules.parse_fen("4k2r/8/8/8/8/8/8/R3K3 w - - 0 1")
        self.assertEqual(set(rules.infer_castling(pos)), {"BK", "WQ"})


class TestGameRecord(unittest.TestCase):
    def test_запись_и_откат(self):
        record = rules.GameRecord(rules.Position.starting())
        record.apply(rules.Position.starting().resolve("e2e4"))
        self.assertEqual(record.position.piece(rules.name_to_sq("e4")), "P")
        self.assertEqual(record.sans, ["e4"])
        record.undo()
        self.assertEqual(record.position.fen(), rules.START_POSITION_FEN)
        self.assertEqual(record.sans, [])

    def test_запись_со_знаками(self):
        pos = rules.Position.starting()
        record = rules.GameRecord(pos)
        record.apply(pos.resolve("e2e4"), mark="!")
        record.apply(record.position.resolve("e7e5"), mark="??")
        self.assertEqual(record.marks, ["!", "??"])
        self.assertIn("1. e4 $1 e5 $4", record.pgn("1-0"))
        record.undo()
        self.assertEqual(record.marks, ["!"])          # знак тоже откатывается
        self.assertEqual(record.sans, ["e4"])
        record.apply(record.position.resolve("d7d5"), mark="?!")
        self.assertEqual(record.marks, ["!", "?!"])
        self.assertIn("e4 $1 d5 $6", record.pgn())


class TestRepetition(unittest.TestCase):
    """Троекратное повторение позиции: ключ, встречаемость и итог партии."""

    #: кони туда-обратно два раза: после восьмого полухода начальная позиция
    #: встаёт в третий раз — это ничья по правилу FIDE 9.2
    KNIGHT_DANCE = ["Nf3", "Nf6", "Ng1", "Ng8", "Nf3", "Nf6", "Ng1", "Ng8"]

    def play(self, sans):
        pos = rules.Position.starting()
        seen = [pos.key()]
        for san in sans:
            pos = pos.make_move(pos.parse_san(san))
            seen.append(pos.key())
        return pos, seen

    def test_ключ_не_считает_ходовые_счётчики(self):
        a = rules.parse_fen("4k3/8/8/8/8/8/8/4K3 w - - 32 99")
        b = rules.parse_fen("4k3/8/8/8/8/8/8/4K3 w - - 0 1")
        self.assertEqual(a.key(), b.key())

    def test_ключ_различает_очередь_хода(self):
        a = rules.parse_fen("4k3/8/8/8/8/8/8/4K3 w - - 0 1")
        b = rules.parse_fen("4k3/8/8/8/8/8/8/4K3 b - - 0 1")
        self.assertNotEqual(a.key(), b.key())

    def test_ключ_помнит_о_правах_рокировки(self):
        with_rights = rules.Position.starting()
        lost = rules.parse_fen("rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w - - 0 1")
        self.assertNotEqual(with_rights.key(), lost.key())

    def test_взятие_на_проходе_в_ключе_только_воплотимое(self):
        # чёрная пешка e4 может сыграть exd3 — право взятия реально и позицию меняет
        pushed = rules.parse_fen("4k3/8/8/8/4p3/8/3P4/4K3 w - - 0 1")
        after = pushed.make_move(pushed.resolve("d2d4"))
        without = rules.Position(list(after.board), after.white_to_move, after.castling,
                                 None, after.halfmove, after.fullmove)
        self.assertNotEqual(after.key(), without.key())
        # чёрная пешка e3 поле d3 взять не может: «бумажный» ep позицию не меняет
        pushed = rules.parse_fen("4k3/8/8/8/8/4p3/3P4/4K3 w - - 0 1")
        after = pushed.make_move(pushed.resolve("d2d4"))
        without = rules.Position(list(after.board), after.white_to_move, after.castling,
                                 None, after.halfmove, after.fullmove)
        self.assertEqual(after.key(), without.key())

    def test_танец_коней_третий_раз_становится_ничьей(self):
        pos, seen = self.play(self.KNIGHT_DANCE)
        self.assertEqual(seen.count(pos.key()), 3)
        self.assertIsNone(pos.game_result())       # счётчик не выставлен — игра идёт
        pos.repeat_count = seen.count(pos.key())
        self.assertTrue(pos.is_repetition_draw())
        self.assertEqual(pos.game_result(), "1/2-1/2")

    def test_на_второй_встрече_партия_идёт(self):
        pos, seen = self.play(self.KNIGHT_DANCE[:4])
        self.assertEqual(seen.count(pos.key()), 2)
        pos.repeat_count = seen.count(pos.key())
        self.assertFalse(pos.is_repetition_draw())
        self.assertIsNone(pos.game_result())

    def test_запись_партии_считает_повторы_и_откат(self):
        record = rules.GameRecord(rules.Position.starting())
        for san in self.KNIGHT_DANCE[:4]:
            record.apply(record.position.parse_san(san))
        self.assertEqual(record.position.repeat_count, 2)
        self.assertIsNone(record.position.game_result())
        for san in self.KNIGHT_DANCE[4:]:
            record.apply(record.position.parse_san(san))
        self.assertEqual(record.position.repeat_count, 3)
        self.assertEqual(record.position.game_result(), "1/2-1/2")
        record.undo()
        self.assertEqual(record.position.repeat_count, 2)   # откатил — остался второй раз
        self.assertIsNone(record.position.game_result())

    def test_копия_несёт_счётчик_и_ключ(self):
        pos = rules.Position.starting()
        pos.repeat_count = 3
        clone = pos.copy()
        self.assertEqual(clone.repeat_count, 3)
        self.assertEqual(clone.key(), pos.key())
        clone.repeat_count = 5
        self.assertEqual(pos.repeat_count, 3)      # копия живёт отдельно от оригинала


if __name__ == "__main__":
    unittest.main(verbosity=2)
