# -*- coding: utf-8 -*-
"""Тесты UCI-клиента: разбор строк движка и живая проверка против Stockfish.

Запуск:
    py -X utf8 test_engine.py
Движок ищет по-настоящему, поэтому тесты занимают несколько секунд.
Свой путь к Stockfish: $env:STOCKFISH_PATH="C:\\путь\\stockfish.exe".
"""
from __future__ import annotations

import os
import time
import unittest

import engine
import rules

STOCKFISH_PATH = os.environ.get("STOCKFISH_PATH") or None
START = rules.START_POSITION_FEN
MATE_IN_ONE = "6k1/5ppp/8/8/8/8/8/R5K1 w - - 0 1"     # Ra8#
UP_ROOK = "4k3/8/8/8/8/8/8/R3K3 w - - 0 1"

_ENGINE: engine.Stockfish | None = None


def stockfish() -> engine.Stockfish:
    """Один общий движок на все тесты (запуск exe — самая дорогая часть)."""
    global _ENGINE
    if _ENGINE is None:
        _ENGINE = engine.Stockfish(STOCKFISH_PATH, threads=8, hash_mb=256,
                                   multipv=2, movetime_ms=350, level_key="full")
        _ENGINE.start()
    return _ENGINE


def tearDownModule() -> None:      # noqa: N802 - имя unittest
    global _ENGINE
    if _ENGINE is not None:
        _ENGINE.quit()
        _ENGINE = None


# ---------------------------------------------------------------------------
# Разбор протокола (без живого движка)
# ---------------------------------------------------------------------------

class TestProtocol(unittest.TestCase):
    def test_строка_info_cp(self):
        info = engine.parse_info(
            "info depth 12 seldepth 18 multipv 1 score cp 38 nodes 123456 nps 200000 "
            "time 341 hashfull 44 pv e2e4 d7d5 g1f3")
        self.assertIsNotNone(info)
        self.assertEqual((info.depth, info.multipv, info.score_cp), (12, 1, 38))
        self.assertEqual(info.pv, ["e2e4", "d7d5", "g1f3"])
        self.assertEqual(info.nodes, 123456)
        self.assertEqual(info.score_text, "+0.38")

    def test_строка_info_mate(self):
        info = engine.parse_info("info depth 4 score mate -2 nodes 900 pv a1a8 g8h8")
        self.assertIsNotNone(info)
        self.assertEqual(info.score_mate, -2)
        self.assertEqual(info.centipawns(), -100000)
        self.assertIn("мат", info.score_text)

    def test_отрицательная_оценка(self):
        info = engine.parse_info("info depth 7 score cp -145 pv d7d5")
        self.assertEqual(info.score_text, "-1.45")

    def test_не_info_игнорируется(self):
        for line in ("info string Hide move information", "bestmove e2e4 ponder e7e5",
                     "option name Hash type spin", "readyok", "info currline 0 : e2e4"):
            self.assertIsNone(engine.parse_info(line), line)

    def test_жалоба_движка_переводится(self):
        line = ("info string CRITICAL ERROR: Command `position fen "
                "Qrbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1` failed. "
                "Reason: Unsupported position. Too many pieces for WHITE.")
        self.assertIn("у белых больше 16 фигур", engine.complaint_text(line))
        self.assertIn("8 пешек", engine.complaint_text(
            "info string CRITICAL ERROR: ... Reason: Unsupported position. Too many pawns."))
        # обычная служебная строка — не жалоба
        self.assertEqual(engine.complaint_text("info string Hide move information"), "")

    def test_жалоба_из_потока_становится_ошибкой(self):
        # движок отверг позицию: bestmove не придёт, и об этом надо сказать, а не молчать
        client = engine.Stockfish.__new__(engine.Stockfish)
        client.status = engine.EngineStatus()
        client._merge_info = lambda info: None      # type: ignore[method-assign]
        client._drain = lambda timeout: [           # type: ignore[method-assign]
            "info string CRITICAL ERROR: Command `position fen ...` failed. "
            "Reason: Unsupported position. Too many pieces for WHITE."]
        status = client.poll()
        self.assertIn("не принял позицию", status.last_error)
        self.assertFalse(status.thinking)
        self.assertIn("16 фигур", client.take_error())
        self.assertEqual(client.take_error(), "")   # один раз показали — и забыли

    def test_статус_формирует_подписи(self):
        status = engine.EngineStatus(depth=5, lines=[engine.InfoLine(depth=5, multipv=1, score_cp=60,
                                                                     pv=["e2e4"]),
                                                     engine.InfoLine(depth=5, multipv=2, score_cp=-20,
                                                                     pv=["d7d5"])])
        self.assertEqual(status.eval_text, "+0.60")
        self.assertEqual(status.pv_texts, ["e2e4", "d7d5"])
        self.assertEqual(status.depth, 5)
        status.clear_search()
        self.assertEqual(status.best, "")
        self.assertEqual(status.lines, [])
        self.assertEqual(status.eval_text, "—")

    def test_uci_to_san_и_san_pv(self):
        pos = rules.Position.starting()
        self.assertEqual(engine.uci_to_san(pos, "e2e4"), "e4")
        self.assertEqual(engine.uci_to_san(pos, "g1f3"), "Nf3")
        self.assertEqual(engine.uci_to_san(pos, ""), "")
        # невозможный ход остаётся в исходном виде — интерфейс его не теряет
        self.assertEqual(engine.uci_to_san(pos, "e1g1"), "e1g1")
        self.assertEqual(engine.san_pv(pos, ["e2e4", "d7d5", "g1f3"]), "e4 d5 Nf3")

    def test_поиск_пути_к_движку(self):
        path = engine.find_engine(STOCKFISH_PATH)
        self.assertTrue(os.path.isfile(path), path)
        self.assertIn("stockfish", os.path.basename(path).lower())
        if STOCKFISH_PATH is None:
            # битого явного пути нет -> берём локальный bin/stockfish.exe, а не падаем
            self.assertEqual(engine.find_engine(r"C:\нет_такого\stockfish.exe"), path)


    def test_имя_fairy_отличается_от_шахматного_движка(self):
        # у Fairy-Stockfish свой бинарник: bin/fairy-stockfish.exe
        fairy = engine.engine_names("fairy")
        self.assertTrue(fairy)
        self.assertTrue(all("fairy" in name.lower() for name in fairy), fairy)
        self.assertNotIn(fairy[0], engine.engine_names("stockfish"))
        self.assertIn("fairy", engine.ENGINE_DOWNLOADS["fairy"])

    def test_клиент_fairy_помнит_кто_он_до_запуска(self):
        # процесс ещё не поднят — а имя движка для сообщений уже известно
        if not engine.fairy_ready():
            self.skipTest("Fairy-Stockfish не установлен")
        fairy = engine.Stockfish(fairy=True)
        self.assertEqual(fairy.kind, "fairy")
        self.assertTrue(fairy.fairy)
        self.assertIn("fairy", fairy.name_hint.lower())
        plain = engine.Stockfish()
        self.assertEqual(plain.kind, "stockfish")
        self.assertFalse(plain.is_fairy)

    def test_fairy_или_его_нет_но_без_падений(self):
        # если бинарника нет, окно должно это узнать спокойно, без исключения
        self.assertIsInstance(engine.fairy_ready(), bool)
        # битый явный путь не ловушка: ищем сами, как с обычным Stockfish
        self.assertEqual(engine.fairy_ready(r"C:\нет_такого\fairy-stockfish.exe"),
                         engine.fairy_ready())
        if engine.fairy_ready():
            self.assertIn("fairy", os.path.basename(engine.find_fairy()).lower())


# ---------------------------------------------------------------------------
# Знаки оценки хода (! !! ? ?? ?! !?)
# ---------------------------------------------------------------------------

def line(score: int | None = None, *, uci: str = "", mate: int | None = None,
         pv: tuple[str, ...] = (), multipv: int = 1, depth: int = 20) -> engine.InfoLine:
    """Строка info для проверки разметки: скор в сантипешках или мат."""
    return engine.InfoLine(depth=depth, multipv=multipv, score_cp=score, score_mate=mate,
                           pv=pv or (uci,), nodes=1000, nps=1000, time_ms=200)


class TestЗнакиХодов(unittest.TestCase):
    def test_зевок_с_большой_потерей(self):
        before = [line(120, uci="d1e2"), line(110, uci="a2a3", multipv=2),
                  line(-520, uci="d1d2", multipv=3)]
        verdict = engine.judge_move(before, line(-480), "d1d2")
        self.assertEqual(verdict.glyph, "??")
        self.assertEqual(verdict.loss_cp, 640)
        self.assertIn("6,4 пешки", verdict.note)

    def test_ошибка_и_промах_мимо_списка(self):
        before = [line(100, uci="a1a2"), line(90, uci="b1b2", multipv=2)]
        # после нашего хода движок даёт +350 уже противнику: значит мы потеряли 450
        verdict = engine.judge_move(before, line(350), "h2h4")
        self.assertEqual(verdict.glyph, "?")
        self.assertEqual(verdict.loss_cp, 450)
        # то же, но потеря через край — уже зевок
        self.assertEqual(engine.judge_move(before, line(500), "h2h4").glyph, "??")

    def test_неточность_от_полпешки(self):
        before = [line(100, uci="a1a2"), line(99, uci="b1b2", multipv=2)]
        verdict = engine.judge_move(before, line(15, uci="c1c1"), "c1c1")
        self.assertEqual(verdict.glyph, "?!")
        self.assertEqual(verdict.loss_cp, 115)

    def test_мелкая_неточность_без_знака(self):
        before = [line(100, uci="a1a2"), line(99, uci="b1b2", multipv=2)]
        verdict = engine.judge_move(before, line(80, uci="b1b2"), "b1b2")
        self.assertEqual(verdict.glyph, "")
        self.assertEqual(verdict.loss_cp, 1)
        self.assertIn("неточность", verdict.note)

    def test_лучший_ход_с_большим_отрывом(self):
        before = [line(400, uci="d1d1"), line(-20, uci="h1h1", multipv=2)]
        verdict = engine.judge_move(before, line(-400), "d1d1")
        self.assertEqual(verdict.glyph, "!!")
        self.assertEqual(verdict.gap_cp, 420)

    def test_лучший_ход_с_умеренным_отрывом(self):
        before = [line(170, uci="d1d1"), line(10, uci="h1h1", multipv=2)]
        verdict = engine.judge_move(before, line(-170), "d1d1")
        self.assertEqual(verdict.glyph, "!")
        self.assertEqual(verdict.gap_cp, 160)

    def test_лучший_ход_но_выбор_несложен(self):
        before = [line(100, uci="d1d1"), line(80, uci="h1h1", multipv=2),
                  line(70, uci="g1g1", multipv=3)]
        verdict = engine.judge_move(before, line(-100), "d1d1")
        self.assertEqual(verdict.glyph, "")
        self.assertIn("не сложнее", verdict.note)

    def test_второй_вариант_без_потери_интересный(self):
        before = [line(100, uci="d1d1"), line(100, uci="h1h1", multipv=2)]
        verdict = engine.judge_move(before, line(-100), "h1h1")
        self.assertEqual(verdict.glyph, "!?")
        self.assertEqual(verdict.loss_cp, 0)

    def test_мат_которого_раньше_не_было(self):
        before = [line(60, uci="d1d1"), line(50, uci="h1h1", multipv=2)]
        verdict = engine.judge_move(before, line(0, mate=-2), "d1d1")
        self.assertEqual(verdict.glyph, "!!")
        self.assertIn("мат", verdict.note)

    def test_мат_который_уже_был_доступен(self):
        before = [line(0, mate=1, uci="d1d1"), line(60, uci="h1h1", multipv=2)]
        verdict = engine.judge_move(before, line(0, mate=-1), "d1d1")
        self.assertEqual(verdict.glyph, "!")

    def test_зевок_ведущий_к_мату_нам(self):
        before = [line(100, uci="d1d1"), line(95, uci="h1h1", multipv=2)]
        verdict = engine.judge_move(before, line(0, mate=3), "h2h3")
        self.assertEqual(verdict.glyph, "??")
        self.assertIn("матуют нас", verdict.note)

    def test_неизбежный_мат_не_зевок(self):
        before = [line(0, mate=-4, uci="d1d1"), line(0, mate=-3, uci="h1h1", multipv=2)]
        verdict = engine.judge_move(before, line(0, mate=2), "d1d1")
        self.assertEqual(verdict.glyph, "")
        self.assertIn("неизбежен", verdict.note)

    def test_без_данных_знака_нет_и_есть_пояснение(self):
        verdict = engine.judge_move([], None, "d1d1")
        self.assertEqual(verdict.glyph, "")
        self.assertIn("расчёт", verdict.phrase)
        before = [line(None, uci="d1d1")]
        self.assertEqual(engine.judge_move(before, line(0), "d1d1").glyph, "")

    def test_знак_знает_свой_код_nag(self):
        self.assertEqual(engine.judge_move([line(400, uci="d1d1")], line(-400), "d1d1").nag, "")
        before = [line(400, uci="d1d1"), line(-20, uci="h1h1", multipv=2)]
        verdict = engine.judge_move(before, line(-400), "d1d1")
        self.assertEqual(verdict.nag, "$3")
        self.assertIn("!!", verdict.phrase)
        self.assertIn("выдающийся", verdict.phrase)

    def test_пороги_идут_от_худшего_к_лучшему(self):
        self.assertLess(engine.MARK_DUBIOUS_CP, engine.MARK_MISTAKE_CP)
        self.assertLess(engine.MARK_MISTAKE_CP, engine.MARK_BLUNDER_CP)
        self.assertLess(engine.MARK_GOOD_GAP_CP, engine.MARK_BRILLIANT_GAP_CP)
        self.assertEqual(len(engine.MARK_ORDER), 6)
        self.assertEqual(sorted(engine.MARK_NAGS), sorted(engine.MARK_NAMES))

    def test_слова_о_потерянных_пешках(self):
        self.assertEqual(engine.pawns_phrase(100), "1 пешка")
        self.assertEqual(engine.pawns_phrase(150), "1,5 пешки")
        self.assertEqual(engine.pawns_phrase(500), "5 пешек")
        self.assertEqual(engine.pawns_phrase(1100), "11 пешек")
        self.assertEqual(engine.pawns_phrase(2100), "21 пешка")
        self.assertEqual(engine.pawns_phrase(1200), "12 пешек")
        self.assertEqual(engine.pawns_phrase(640), "6,4 пешки")
        self.assertEqual(engine.pawns_phrase(-300), "3 пешки")


# ---------------------------------------------------------------------------
# Живой Stockfish
# ---------------------------------------------------------------------------

class TestEngineLive(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.eng = stockfish()

    def test_движок_представляется_и_знает_опции(self):
        self.assertIn("stockfish", self.eng.engine_name().lower())
        self.assertTrue(self.eng.options, "движок не перечислил опции")
        self.assertTrue(self.eng.supports("Hash"))

    def test_поиск_даёт_легальный_bestmove(self):
        self.eng.new_game()
        self.eng.search(START, movetime_ms=350, multipv=2)
        best, ponder = self.eng.wait_bestmove(20.0)
        self.assertTrue(best, f"нет bestmove: {self.eng.tail_log(8)}")
        move = rules.Position.starting().resolve(best)
        self.assertIn(move, rules.Position.starting().legal_moves())
        status = self.eng.poll()
        self.assertFalse(status.thinking)
        self.assertEqual(status.best, best)
        self.assertGreaterEqual(len(status.lines), 1)
        self.assertGreaterEqual(status.depth, 1)
        self.assertGreaterEqual(status.nodes, 1)

    def test_multipv_даёт_несколько_вариантов(self):
        self.eng.search(START, movetime_ms=400, multipv=3)
        best, _ = self.eng.wait_bestmove(20.0)
        self.assertTrue(best)
        lines = self.eng.poll().lines
        self.assertGreaterEqual(len(lines), 2)
        self.assertEqual(sorted(line.multipv for line in lines), list(range(1, len(lines) + 1)))
        for line in lines:
            self.assertTrue(line.pv, "у строки info пустой pv")

    def test_находит_мат_в_один_ход(self):
        self.eng.search(MATE_IN_ONE, depth=12, multipv=1)
        best, _ = self.eng.wait_bestmove(20.0)
        self.assertEqual(best, "a1a8")
        line = self.eng.poll().primary
        self.assertIsNotNone(line)
        self.assertEqual(line.score_mate, 1)
        self.assertEqual(line.score_text, "мат в 1")

    def test_оценка_выигранной_позиции(self):
        line = self.eng.evaluate(UP_ROOK, movetime_ms=300)
        self.assertIsNotNone(line, self.eng.tail_log(8))
        self.assertGreater(line.centipawns(), 400)     # ладья в плюсе

    def test_скор_привязан_к_позиции_поиска(self):
        """Передача хода не должна менять знак: скор относится к позиции поиска."""
        white_to_move = "4k3/8/8/8/8/8/1P6/Q3K3 w - - 0 1"
        position = rules.parse_fen(white_to_move)
        self.eng.new_game()
        self.eng.search(white_to_move, movetime_ms=400, multipv=2)
        best, _ = self.eng.wait_bestmove(20.0)
        status = self.eng.poll()
        self.assertEqual(status.search_fen, white_to_move)
        self.assertEqual(status.search_side, rules.WHITE)
        first = status.primary.centipawns()
        self.assertGreater(first, 400, "первый скор должен быть в пользу белых")

        after = position.make_move(position.resolve(best))
        self.assertEqual(after.side_to_move(), rules.BLACK)
        self.eng.search(after.fen(), movetime_ms=400, multipv=2)
        self.eng.wait_bestmove(20.0)
        status = self.eng.poll()
        self.assertEqual(status.search_fen, after.fen())
        self.assertEqual(status.search_side, rules.BLACK)
        second = status.primary.centipawns()
        # Stockfish говорит от имени очерёдной стороны; интерфейс переводит в «взгляд
        # белых». После хода белых скор чёрных отрицательный, а во взгляде белых —
        # по-прежнему положительный.
        self.assertLess(second, -400, "второй скор должен быть отрицательным для чёрных")
        white_view = -second if status.search_side == rules.BLACK else second
        self.assertGreater(white_view, 400, "перевес белых должен сохраниться")
        phrase = engine.score_phrase(status.primary, status.search_side)
        self.assertTrue("перевес белых" in phrase or "мат чёрным" in phrase, phrase)

    def test_стоп_прерывает_бесконечный_поиск(self):
        self.eng.search(START, infinite=True, multipv=1)
        time.sleep(0.35)
        status = self.eng.poll()
        self.assertTrue(status.thinking)
        self.assertGreaterEqual(status.depth, 1)
        self.eng.stop()
        best, _ = self.eng.wait_bestmove(20.0)
        self.assertTrue(best)
        self.assertIn(self.eng.poll().best, [m.uci() for m in rules.Position.starting().legal_moves()])

    def test_уровни_силы_применяются(self):
        self.eng.set_level("beginner")
        self.assertEqual(self.eng.level.skill, 4)
        self.eng.search(START, movetime_ms=200, multipv=1)
        best, _ = self.eng.wait_bestmove(20.0)
        self.assertIn(best, [m.uci() for m in rules.Position.starting().legal_moves()])
        self.eng.set_level("full")
        self.assertIsNone(self.eng.level.skill)

    def test_полный_уровень_сбрасывает_ослабление(self):
        """Полный уровень обязан снять прежнее ослабление, а не только сменить ярлык."""
        self.eng.set_level("beginner")
        sent: list[str] = []
        original = self.eng.send

        def spy(line: str) -> None:
            sent.append(line)
            original(line)

        self.eng.send = spy
        try:
            self.eng.set_level(engine.FULL_LEVEL_KEY)
        finally:
            self.eng.send = original
        skill = [line for line in sent if "Skill Level" in line]
        self.assertTrue(skill, str(sent))
        self.assertEqual(skill[0], "setoption name Skill Level value %d"
                         % self.eng.option_bounds.get("Skill Level", (0, 20))[1], str(sent))
        elo = [line for line in sent if "UCI_Elo" in line]
        self.assertTrue(elo, str(sent))
        self.assertEqual(elo[0], "setoption name UCI_Elo value %d" % self.eng._elo_bounds()[1],
                         str(sent))
        self.eng.search(START, movetime_ms=200, multipv=1)
        best, _ = self.eng.wait_bestmove(20.0)
        self.assertIn(best, [m.uci() for m in rules.Position.starting().legal_moves()])
        line = self.eng.evaluate(UP_ROOK, movetime_ms=400)
        self.assertIsNotNone(line, self.eng.tail_log(8))
        self.assertGreater(line.centipawns(), 400,
                           "после возврата на полный уровень движок обязан видеть перевес")

    def test_потоки_и_память_меняются_на_лету(self):
        """Ресурсы движка меняются без перезапуска процесса и в пределах машины."""
        self.eng.set_threads(2)
        self.eng.set_hash(128)
        self.assertEqual((self.eng.threads, self.eng.hash_mb), (2, 128))
        self.eng.search(START, movetime_ms=200, multipv=1)
        best, _ = self.eng.wait_bestmove(20.0)
        self.assertTrue(best, "после смены ресурсов движок обязан считать ход")

        self.eng.set_threads(999)                    # запас не больше логических процессоров
        self.assertLessEqual(self.eng.threads, max(1, os.cpu_count() or 1))
        self.eng.set_hash(-5)                        # бессмыслицу движок не принимает
        self.assertEqual(self.eng.hash_mb, 1)
        self.assertLessEqual(self.eng.hash_mb, self.eng.option_bounds.get("Hash", (1, 1))[1])
        status = self.eng.poll()
        self.assertEqual(status.last_error, "")

    def test_произвольная_позиция_с_рокировками(self):
        fen = "r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1"
        self.eng.search(fen, depth=10, multipv=2)
        best, _ = self.eng.wait_bestmove(25.0)
        self.assertTrue(best)
        pos = rules.parse_fen(fen)
        self.assertIn(pos.resolve(best), pos.legal_moves())
        status = self.eng.poll()
        self.assertEqual(status.last_error, "")

    def test_движок_переживает_смену_позиции_без_ошибки(self):
        for fen in (START, MATE_IN_ONE, UP_ROOK):
            self.eng.search(fen, movetime_ms=120, multipv=1)
            best, _ = self.eng.wait_bestmove(15.0)
            self.assertTrue(best, fen)
        self.assertTrue(self.eng.alive)


if __name__ == "__main__":
    unittest.main(verbosity=2)
