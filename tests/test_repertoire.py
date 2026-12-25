import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))

import chess
from PyQt5.QtWidgets import QApplication, QInputDialog, QMessageBox
from repertoire import Deck, Library, export_lines, key, parse_lines
from repertoire_tab import Repertoires
from training import Training


class LibraryTests(unittest.TestCase):
    def test_roundtrip(self):
        lines = parse_lines("1. d4 d5 (1... Nf6 2. c4) 2. c4 *\n\n1. d4 d5 *")
        self.assertEqual(len(lines), 2)
        self.assertEqual(parse_lines(export_lines(lines, 'Play', True)), lines)
        with self.assertRaises(ValueError):
            parse_lines('[SetUp "1"]\n[FEN "8/8/8/3k4/8/8/8/4K3 w - - 0 1"]\n\n1. Kd2 *')

    def test_persistence(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "test.db"
            db = Library(path)
            rep = db.edit(None, 'A', True, 'Test')
            lines = parse_lines('1. e4 *')
            db.save(rep, lines)
            db.record(rep, 'position', True)
            db.edit(rep, 'B', True, '')
            db.db.close()
            db = Library(path)
            self.assertEqual(db.lines(rep), lines)
            self.assertEqual(db.entries()[0][1], 'B')
            self.assertEqual(db.stats(rep)['position'][:2], [1, 1])
            db.delete(rep)
            self.assertFalse(db.stats(rep))
            self.assertFalse(db.lines(rep))
            db.db.close()

    def test_transposition(self):
        lines = parse_lines('1. Nf3 d5 2. d4 Nf6 3. c4 *\n\n1. d4 Nf6 2. Nf3 d5 3. e3 *')
        deck = Deck(lines, True)
        board = chess.Board()
        for san in ['d4', 'Nf6', 'Nf3', 'd5']:
            board.push_san(san)
        self.assertEqual({board.san(m) for m in deck.moves[key(board)]}, {'c4', 'e3'})


class PracticeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.db = Library(':memory:')
        self.rep = self.db.edit(None, 'Slav', False, '')
        self.db.save(self.rep, parse_lines('1. d4 d5 (1... Nf6) 2. c4 c6 *'))
        self.tab = Training(self.db, lambda board: {chess.Move.from_uci('e2e4')} if not board.move_stack else set())
        self.manager = Repertoires(self.db, self.tab.book_moves)
        self.tab.saved.connect(self.manager.reload)
        self.manager.changed.connect(self.tab.reload)

    def tearDown(self):
        self.tab.close()
        self.manager.close()
        self.db.db.close()

    def test_branch_removal(self):
        graph = self.manager.graph
        graph.userMoved('d2d4')
        graph.userMoved('d7d5')
        with patch.object(QMessageBox, 'question', return_value=QMessageBox.Yes):
            graph.remove_line()
        self.assertEqual(self.db.lines(self.rep), parse_lines('1. d4 Nf6 *'))

    def test_add_missing_reply(self):
        with patch.object(QInputDialog, 'getItem', return_value=('e4', True)):
            self.manager.find_gaps()
        graph = self.manager.graph
        self.assertEqual(graph.board.peek().uci(), 'e2e4')
        self.assertFalse(self.manager.gaps.isEnabled())
        with patch.object(QMessageBox, 'question', return_value=QMessageBox.Yes):
            graph.userMoved('c7c5')
        self.assertTrue(parse_lines('1. e4 c5 *') <= self.db.lines(self.rep))

    def test_grading_and_navigation(self):
        t = self.tab
        t.toggle()
        self.assertTrue(t.view.flipped)
        t.userMoved('e7e4')
        self.assertEqual(t.total, 0)
        t.userMoved('e7e5')
        t.help_move(True)
        t.retry_move()
        t.seek(-1)
        self.assertFalse(t.can_move)
        t.seek(1)
        t.userMoved('d7d5')
        t.userMoved('c7c6')
        self.assertTrue(t.waiting)
        self.assertEqual((t.total, t.hits), (2, 1))
        t.exercise()
        t.userMoved('g8f6')
        self.assertTrue(t.waiting)
        self.assertEqual(t.hits, 2)

    def test_survival(self):
        t = self.tab
        t.mode.setCurrentText('Survival')
        t.toggle()
        t.userMoved('e7e5')
        self.assertFalse(t.active)
        self.assertEqual(t.total, 1)

    def test_drills(self):
        t = self.tab
        for mode in reversed(t.drills):
            t.mode.setCurrentText(mode)
            t.toggle()
            self.assertTrue(t.can_move)
            t.userMoved(next(iter(t.deck.moves[key(t.board)])).uci())
            self.assertTrue(t.waiting)
            t.toggle()

    def test_due_dates(self):
        t = self.tab
        t.mode.setCurrentText('Spaced repetition')
        with patch('repertoire.time.time', return_value=1000):
            t.toggle()
            t.skip_question()
            t.userMoved(next(iter(t.deck.moves[key(t.board)])).uci())
            t.exercise()
            self.assertFalse(t.active)
        with patch('repertoire.time.time', return_value=1601):
            t.toggle()
            self.assertTrue(t.can_move)
            self.assertEqual(self.db.stats(self.rep)[key(t.board)][1], 0)

    def test_coverage(self):
        t = self.tab
        t.mode.setCurrentText('Complete repertoire')
        t.toggle()
        while t.active and t.total < 8:
            t.userMoved('g8f6' if len(t.board.move_stack) == 1 else 'c7c6')
            t.exercise()
        self.assertFalse(t.active)
        self.assertEqual(t.total, 3)
        self.assertEqual(len(self.db.stats(self.rep)), 2)

    def test_book_gap(self):
        t = self.tab
        t.source.setCurrentText('Entire opening book')
        t.toggle()
        self.assertTrue(t.gap)
        t.add_response()
        t.userMoved('c7c5')
        self.assertEqual(t.total, 0)
        self.assertTrue(t.waiting)
        self.assertTrue(parse_lines('1. e4 c5 *') <= self.db.lines(self.rep))

    def test_mixed(self):
        t = self.tab
        t.source.setCurrentIndex(2)
        with patch('repertoire.random.random', return_value=.05):
            t.toggle()
        self.assertTrue(t.gap)

    def test_white(self):
        rep = self.db.edit(None, 'Queen pawn', True, '')
        self.db.save(rep, parse_lines('1. d4 d5 2. c4 *'))
        t = self.tab
        t.reload(rep)
        t.toggle()
        self.assertFalse(t.view.flipped)
        t.userMoved('d2d4')
        self.assertEqual(t.board.peek().uci(), 'd7d5')
        t.userMoved('c2c4')
        self.assertEqual(t.hits, 2)
