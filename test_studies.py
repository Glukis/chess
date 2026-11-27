# -*- coding: utf-8 -*-
"""Тесты базы этюдов: чтение PGN, отбор годных этюдов, список и сверка с решением.

Запуск:
    py -X utf8 test_studies.py
База (Данные\\этюды.jsonl) не обязательна: без неё проверки базы пропускаются.
"""
from __future__ import annotations

import contextlib
import io
import unittest

import cli
import rules
import studies

#: запись как её отдаёт arves: теги, решение с вариантами, комментарием и значком,
#: итог в конце и служебная метка [/pgn] после записи
STUDY_RECORD = '''[Event "1-2 prize, Тестовый JT"]
[Site "arves.example"]
[Date "2026.01.01"]
[Round "1"]
[White "Gromov=M, Pervakov=O"]
[Black "(artistic studies)"]
[Result "1/2-1/2"]
[SetUp "1"]
[FEN "2b5/1n6/8/1pp5/8/3KR3/1P6/k7 w - - 0 1"]
[Source "тестовый.pgn"]

1. Kc2 Bf5+ 2. Kc1 (2... Bb1 3. b4 cxb4) Bb1 {красивая жертва} 3. b4 cxb4
4. Rb3 $1 Bd3 5. Rxd3 Nc5 6. Kc2 Nxd3 7. Kb3 Kb1 1/2-1/2
[/pgn]
'''

#: позиция, где матованной стороной являются чёрные
MATED_BLACK_FEN = "R5k1/5ppp/8/8/8/8/8/6K1 b - - 0 1"
#: позиция пата, когда очередь хода за чёрными
STALEMATE_BLACK_FEN = "k7/8/1Q6/K7/8/8/8/8 b - - 0 1"

BASE_AVAILABLE = studies.studies_available()


def side_counts(fen: str) -> tuple[int, int, int, int]:
    """Сколько фигур и пешек у белых и у чёрных (Stockfish берёт не больше 16 и 8)."""
    board = fen.split()[0]
    letters = [char for char in board if char.isalpha()]
    return (sum(1 for char in letters if char.isupper()),
            sum(1 for char in letters if char == "P"),
            sum(1 for char in letters if char.islower()),
            sum(1 for char in letters if char == "p"))


def sample_study(number: int = 1) -> studies.Study:
    """Этюд из тестовой записи (тот же номер, что у первого этюда базы)."""
    tags, movetext = next(studies.iter_pgn_records(STUDY_RECORD))
    study, reason = studies.study_from_record(tags, movetext, "тестовый.pgn", number)
    assert study is not None, reason
    return study


def mini_study(number: int, *, result: str, composers: str = "A B.",
               year: int = 1900, fen: str = MATED_BLACK_FEN,
               sans: tuple[str, ...] = ("Ra8+", "Kh7", "Ra7")) -> studies.Study:
    """Короткий этюд для проверок отбора: линии не играем, только поля."""
    return studies.Study(number=number, fen=fen, white_to_move=True,
                         composers=composers, year=year, tourney="Кубок N",
                         prize="1 prize", result=result, sans=list(sans),
                         uci=["a1a8", "g8h7", "a8a7"], pieces=6, pawns=3,
                         source="кубок-n.pgn")


class TestЧтениеPgn(unittest.TestCase):
    def test_служебные_метки_не_мешают(self):
        text = STUDY_RECORD.replace('\n\n1. Kc2', '\n[%evp 0,17,-11] [diagram] 1. Kc2')
        records = list(studies.iter_pgn_records(text))
        self.assertEqual(len(records), 1)
        tags, movetext = records[0]
        self.assertEqual(tags["Result"], "1/2-1/2")
        self.assertTrue(movetext.startswith("1. Kc2"))
        study, reason = studies.study_from_record(tags, movetext, "тест", 1)
        self.assertIsNotNone(study, reason)

    def test_несколько_записей_подряд(self):
        records = list(studies.iter_pgn_records(STUDY_RECORD + STUDY_RECORD))
        self.assertEqual(len(records), 2)

    def test_теги_следующей_записи_в_той_же_строке(self):
        text = STUDY_RECORD.rstrip().split("\n")
        joined = "\n".join(text[:5]) + "\n" + " ".join(text[5:])
        records = list(studies.iter_pgn_records(joined))
        self.assertEqual(len(records), 1)
        self.assertTrue(records[0][1].startswith("1. Kc2"))

    def test_запись_без_тела_не_годится(self):
        tags, _movetext = next(studies.iter_pgn_records(STUDY_RECORD))
        study, reason = studies.study_from_record(tags, "", "тест", 1)
        self.assertIsNone(study)
        self.assertIn("короче", reason)


class TestОсновнаяЛиния(unittest.TestCase):
    def test_варианты_комментарии_и_значки(self):
        tokens = studies.main_line_tokens(
            "1. e4 {заметка} (1. d4 Nf6 2. Nf3) e5 $1 2. Nf3 1-0")
        self.assertEqual(tokens, ["1", "e4", "e5", "2", "Nf3"])
        self.assertEqual(studies.san_tokens(tokens), ["e4", "e5", "Nf3"])

    def test_итог_обрывает_линию(self):
        tokens = studies.main_line_tokens("1. e4 e5 2. Nf3 Nc6 * 9. Qxd8")
        self.assertEqual(studies.san_tokens(tokens), ["e4", "e5", "Nf3", "Nc6"])

    def test_номера_ходов_без_точки(self):
        tokens = studies.main_line_tokens("1 Kc2 Bf5+ 2 Kc1 Bb1 1/2-1/2")
        self.assertEqual(studies.san_tokens(tokens), ["Kc2", "Bf5+", "Kc1", "Bb1"])

    def test_номера_с_точкой_и_многоточием(self):
        self.assertEqual(studies.san_tokens(["1.", "e4", "1...", "e5", "2...Nf6"]),
                         ["e4", "e5", "Nf6"])

    def test_голые_числа_не_считаются_ходом(self):
        self.assertEqual(studies.san_tokens(["12", "3.", "Nf6", "1", "1-0"]), ["Nf6"])


class TestЭтюдИзЗаписи(unittest.TestCase):
    def setUp(self):
        self.study = sample_study()

    def test_поля_из_тегов(self):
        study = self.study
        self.assertEqual(study.number, 1)
        self.assertEqual(study.result, "1/2-1/2")
        self.assertEqual(study.composers, "Gromov M., Pervakov O.")
        self.assertEqual(study.year, 2026)
        self.assertEqual(study.tourney, "Тестовый JT")
        self.assertEqual(study.prize, "1-2 prize")
        self.assertEqual(study.source, "тестовый.pgn")
        self.assertTrue(study.white_to_move)

    def test_решение_полное_и_играется(self):
        study = self.study
        self.assertEqual(study.plies, 14)
        self.assertEqual(study.sans[0], "Kc2")
        self.assertEqual(study.uci[0], "d3c2")
        self.assertEqual(len(study.uci), study.plies)
        self.assertEqual(studies.solution_moves(study.fen, study.sans)[2].game_result(),
                         "1/2-1/2")

    def test_материал_и_лёгкость(self):
        self.assertEqual((self.study.pieces, self.study.pawns), (8, 3))
        self.assertTrue(self.study.light)

    def test_цель_и_кто_решает(self):
        self.assertEqual(self.study.wish_phrase(), "ничья")
        self.assertTrue(self.study.solver_white)
        win = mini_study(2, result="1-0")
        self.assertEqual(win.wish_phrase(), "белые выигрывают")
        self.assertTrue(win.solver_white)
        loss = mini_study(3, result="0-1")
        self.assertEqual(loss.wish_phrase(), "чёрные выигрывают")
        self.assertFalse(loss.solver_white)

    def test_подписи_для_окна(self):
        study = self.study
        self.assertEqual(study.first_move(), "Kc2")
        self.assertEqual(study.solution_phrase(4), "1. Kc2 Bf5+ 2. Kc1 Bb1 ...")
        self.assertEqual(study.solution_phrase(40), "1. Kc2 Bf5+ 2. Kc1 Bb1 3. b4 cxb4 "
                                                    "4. Rb3 Bd3 5. Rxd3 Nc5 6. Kc2 Nxd3 "
                                                    "7. Kb3 Kb1")
        self.assertIn("этюд №1", study.card())
        self.assertIn("14 полуходов", study.card())
        self.assertEqual(study.brief(), "этюд №1 · Gromov M. · ничья · 14 полуходов")
        self.assertEqual(study.row_label(), "1. Gromov M., Pervakov O. (2026)")
        self.assertEqual(study.row_note(), "ничья · 8 фигур")
        self.assertIn("2026", study.search_text())
        self.assertIn("тестовый", study.search_text())

    def test_нетитог_не_заявлен(self):
        tags, movetext = next(studies.iter_pgn_records(STUDY_RECORD))
        tags["Result"] = "*"
        study, reason = studies.study_from_record(tags, movetext, "тест", 1)
        self.assertIsNone(study)
        self.assertIn("итог не заявлен", reason)

    def test_короткое_решение_отбрасывается(self):
        tags, _movetext = next(studies.iter_pgn_records(STUDY_RECORD))
        study, reason = studies.study_from_record(
            tags, "1. Ra8+ Kh7 1/2-1/2", "тест", 1)
        self.assertIsNone(study)
        self.assertIn("короче", reason)

    def test_решение_мимо_правил(self):
        tags, _movetext = next(studies.iter_pgn_records(STUDY_RECORD))
        study, reason = studies.study_from_record(
            tags, "1. Kc2 Bf5+ 2. Ke1 Bh3 3. Rh3 1/2-1/2", "тест", 1)
        self.assertIsNone(study)
        self.assertIn("не играется", reason)

    def test_круг_json(self):
        study = self.study
        self.assertEqual(studies.Study.from_json(study.to_json()), study)


class TestЗаявленныйИтог(unittest.TestCase):
    def setUp(self):
        self.mated = rules.parse_fen(MATED_BLACK_FEN)
        self.stalemated = rules.parse_fen(STALEMATE_BLACK_FEN)

    def test_мат_чёрным_при_выигрыше_белых(self):
        self.assertTrue(self.mated.is_checkmate())
        self.assertEqual(studies.claim_conflicts("1-0", self.mated), "")

    def test_ничья_при_мате_не_годится(self):
        self.assertIn("мат", studies.claim_conflicts("1/2-1/2", self.mated))

    def test_выигрыш_чёрных_при_мате_чёрным_не_годится(self):
        self.assertIn("мат чёрным", studies.claim_conflicts("0-1", self.mated))

    def test_пат_при_заявленнном_выигрыше(self):
        self.assertTrue(self.stalemated.is_stalemate())
        self.assertIn("пат", studies.claim_conflicts("1-0", self.stalemated))
        self.assertEqual(studies.claim_conflicts("1/2-1/2", self.stalemated), "")


class TestОтборИСтраницы(unittest.TestCase):
    def setUp(self):
        self.pool = [
            mini_study(1, result="1/2-1/2", composers="Pervakov O.", year=2010),
            mini_study(2, result="1-0", composers="Minski M.", year=1926),
            mini_study(3, result="1-0", composers="Kaminer S.", year=1926),
            mini_study(4, result="1/2-1/2", composers="Dobrawa E.", year=1985),
        ]

    def test_фильтр_по_типу(self):
        self.assertEqual([s.number for s in
                          studies.filter_studies(self.pool, wish="win")], [2, 3])
        self.assertEqual([s.number for s in
                          studies.filter_studies(self.pool, wish="draw")], [1, 4])
        self.assertEqual(len(studies.filter_studies(self.pool, wish="any")), 4)

    def test_неизвестный_отбор_ничего_не_скрывает(self):
        """Непонятный фильтр = «все этюды»: окно не должно оставаться пустым."""
        self.assertEqual(len(studies.filter_studies(self.pool, wish="нет-такого")), 4)

    def test_фильтр_по_слову(self):
        self.assertEqual([s.number for s in
                          studies.filter_studies(self.pool, text="1926")], [2, 3])
        self.assertEqual([s.number for s in
                          studies.filter_studies(self.pool, text="pervakov")], [1])
        self.assertEqual([s.number for s in
                          studies.filter_studies(self.pool, text="кубок n")], [1, 2, 3, 4])
        self.assertEqual(studies.filter_studies(self.pool, text="нет такого автора"), [])

    def test_фильтр_слова_и_типа_вместе(self):
        self.assertEqual([s.number for s in
                          studies.filter_studies(self.pool, text="1926", wish="draw")], [])

    def test_страницы(self):
        self.assertEqual([s.number for s in studies.page_of(self.pool, 0, 2)], [1, 2])
        self.assertEqual([s.number for s in studies.page_of(self.pool, 2, 2)], [3, 4])
        self.assertEqual([s.number for s in studies.page_of(self.pool, 9, 2)], [3, 4])
        self.assertEqual([s.number for s in studies.page_of(self.pool, -3, 2)], [1, 2])
        self.assertEqual(studies.page_of([], 0, 5), [])
        self.assertEqual(studies.page_of(self.pool, 0, 0), [])

    def test_номер_и_соседи_по_кругу(self):
        self.assertEqual(studies.study_by_number(self.pool, 3).composers, "Kaminer S.")
        self.assertIsNone(studies.study_by_number(self.pool, 77))
        self.assertEqual(studies.next_study(self.pool, self.pool[3]).number, 1)
        self.assertEqual(studies.previous_study(self.pool, self.pool[0]).number, 4)
        self.assertEqual(studies.next_study(self.pool, None).number, 1)
        self.assertEqual(studies.previous_study(self.pool, None).number, 4)
        self.assertIsNone(studies.next_study([], None))

    def test_случайный_по_выбору(self):
        chosen = studies.random_study(self.pool, pick=0.0)
        self.assertEqual(chosen.number, 1)
        chosen = studies.random_study(self.pool, pick=0.999)
        self.assertEqual(chosen.number, 4)
        self.assertEqual(studies.random_study(self.pool, wish="draw", pick=0.5).number, 4)
        self.assertIsNone(studies.random_study([]))

    def test_пустой_список_не_ломает_окно(self):
        self.assertEqual(studies.filter_studies([]), [])
        self.assertIsNone(studies.study_by_number([], 1))
        self.assertIsNone(studies.previous_study([], None))


class TestСверкаСРешением(unittest.TestCase):
    def setUp(self):
        self.study = sample_study()

    def test_решение_сыграно_целиком(self):
        match = studies.match_line(self.study, self.study.sans)
        self.assertTrue(match.solved)
        self.assertFalse(match.diverged)
        self.assertEqual(match.matched, 14)
        self.assertIn("сыграно целиком", match.phrase())
        self.assertEqual(match.short(), "решено целиком (14)")

    def test_совпадение_без_шаха_и_мата(self):
        bare = [san.strip("+#") for san in self.study.sans]
        self.assertTrue(studies.match_line(self.study, bare).solved)

    def test_расхождение_замечено(self):
        played = self.study.sans[:1] + ["Bd3"]          # второй полуход не по решению
        match = studies.match_line(self.study, played)
        self.assertTrue(match.diverged)
        self.assertFalse(match.solved)
        self.assertEqual(match.matched, 1)
        self.assertIn("свернули на 2-м полуходу", match.phrase())
        self.assertEqual(match.short(), "свернули на 2-м полуходу")

    def test_половина_решения_без_расхождения(self):
        match = studies.match_line(self.study, self.study.sans[:6])
        self.assertFalse(match.diverged)
        self.assertFalse(match.solved)
        self.assertEqual(match.short(), "сыграно 6 из 14")

    def test_линия_длиннее_решения(self):
        match = studies.match_line(self.study, self.study.sans + ["Ra4"])
        self.assertTrue(match.solved)
        self.assertTrue(match.complete)

    def test_пусто_и_пустое_решение(self):
        match = studies.match_line(self.study, [])
        self.assertEqual(match.phrase(), "по решению этюда: 0 из 14 полуходов")
        self.assertEqual(match.short(), "сыграно 0 из 14")
        empty = mini_study(5, result="1/2-1/2", sans=())
        self.assertEqual(studies.match_line(empty, ["e4"]).phrase(), "")

    def test_ожидается_следующий_полуход(self):
        self.assertEqual(studies.expected_san(self.study, []), "Kc2")
        self.assertEqual(studies.expected_san(self.study, self.study.sans[:2]), "Kc1")
        self.assertEqual(studies.expected_san(self.study, self.study.sans), "")
        move = studies.expected_move(self.study, [])
        self.assertEqual(move.uci(), "d3c2")
        self.assertEqual(studies.expected_move(self.study, self.study.sans[:3]).uci(), "f5b1")
        self.assertIsNone(studies.expected_move(self.study, self.study.sans))
        self.assertIsNone(studies.expected_move(self.study, ["Ra4"]))


@unittest.skipUnless(BASE_AVAILABLE, "нет собранной базы этюдов")
class TestСобраннаяБаза(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pool = studies.load_studies()

    def test_база_не_пустая(self):
        self.assertGreater(len(self.pool), 1000)

    def test_каждый_этюд_легален_и_решается(self):
        for study in self.pool:
            with self.subTest(study=study.number):
                position = rules.parse_fen(study.fen)
                self.assertEqual(position.fen(), study.fen)
                self.assertEqual(studies.board_counts(study.fen), (study.pieces, study.pawns))
                self.assertLessEqual(study.pawns, 16)
                self.assertEqual(rules.fen_hard_problems(study.fen), [],
                                 "такой этюд должен играть обычный Stockfish")
                white, white_pawns, black, black_pawns = side_counts(study.fen)
                self.assertLessEqual(white, rules.PIECES_PER_SIDE_LIMIT)
                self.assertLessEqual(black, rules.PIECES_PER_SIDE_LIMIT)
                self.assertLessEqual(white_pawns, rules.PAWNS_PER_SIDE_LIMIT)
                self.assertLessEqual(black_pawns, rules.PAWNS_PER_SIDE_LIMIT)
                self.assertEqual(white + black, study.pieces)
                self.assertEqual(white_pawns + black_pawns, study.pawns)
                self.assertTrue(studies.MIN_PLIES <= study.plies <= studies.MAX_PLIES)
                self.assertIn(study.result, ("1-0", "0-1", "1/2-1/2"))
                played = studies.solution_moves(study.fen, study.sans)
                self.assertIsNotNone(played, "решение не играется")
                _uci, clean, finish = played
                self.assertEqual(clean, study.sans)
                self.assertEqual(studies.claim_conflicts(study.result, finish), "")

    def test_нет_повторов_и_номера_уникальны(self):
        fingerprints = {(study.fen, tuple(study.sans)) for study in self.pool}
        self.assertEqual(len(fingerprints), len(self.pool))
        numbers = [study.number for study in self.pool]
        self.assertEqual(numbers, list(range(1, len(self.pool) + 1)))

    def test_поиск_работает_на_настоящих_авторах(self):
        found = studies.filter_studies(self.pool, text="pervakov")
        self.assertTrue(found)
        draws = studies.filter_studies(self.pool, wish="draw")
        self.assertTrue(draws)
        light = studies.filter_studies(self.pool, wish="light")
        self.assertTrue(all(study.pieces <= studies.LIGHT_PIECES for study in light))

    def test_база_читается_заново_одинаково(self):
        again = studies.load_studies(refresh=True)
        self.assertEqual(len(again), len(self.pool))
        self.assertEqual(again[0].fen, self.pool[0].fen)


class TestКомандыТерминала(unittest.TestCase):
    def test_аргумент_команды(self):
        self.assertEqual(cli.study_command("этюд 12", "этюд", "study"), "12")
        self.assertEqual(cli.study_command("ЭТЮД   случайный", "этюд"), "случайный")
        self.assertEqual(cli.study_command("этюд", "этюд"), "")
        self.assertEqual(cli.study_command("этюды Minski", "этюды"), "Minski")
        self.assertIsNone(cli.study_command("этюды", "этюд"))
        self.assertIsNone(cli.study_command("e4", "этюд", "study"))

    def test_отбор_и_взятие_из_базы(self):
        book = cli.StudyBook()
        if not BASE_AVAILABLE:
            self.skipTest("нет собранной базы этюдов")
        self.assertIsNotNone(book.take("1"))
        self.assertIsNone(book.take("999999"))
        self.assertIsNone(book.take("не число"))
        self.assertIsNotNone(book.take("случайный"))
        book.search = "pervakov"
        self.assertTrue(book.items())
        self.assertTrue(all("pervakov" in study.search_text() for study in book.items()))

    def test_карточка_и_прогресс_выводятся_без_ошибки(self):
        if not BASE_AVAILABLE:
            self.skipTest("нет собранной базы этюдов")
        study = studies.study_by_number(studies.load_studies(), 1)
        record = rules.GameRecord(rules.parse_fen(study.fen))
        seen: dict = {}
        with contextlib.redirect_stdout(io.StringIO()) as out:
            cli.announce_study(study)
            cli.print_study_progress(study, record, seen)      # ни одного хода: молчим
            record.apply(record.position.parse_san(study.sans[0]))
            cli.print_study_progress(study, record, seen)
            cli.print_study_progress(study, record, seen)      # тот же итог — не повторяемся
        printed = out.getvalue()
        self.assertIn("этюд №1", printed)
        self.assertIn("этюд: по решению этюда: 1 из 14 полуходов", printed)
        self.assertEqual(printed.count("этюд: "), 1)
        self.assertIn("key", seen)


if __name__ == "__main__":
    unittest.main(verbosity=2)
