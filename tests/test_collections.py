import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from PyQt5.QtCore import QSettings
from PyQt5.QtWidgets import QApplication, QMainWindow
from main import App


class GamesWindow(App):
    """Exercise the Games tab without starting Stockfish or opening user data."""

    def __init__(self, root):
        QMainWindow.__init__(self)
        self.settings = QSettings(str(root / "settings.ini"), QSettings.IniFormat)
        self.opening_names = {}
        self.setCentralWidget(self.create_games_tab(root / "games"))


class CollectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.folder = self.root / "games"
        self.folder.mkdir()
        self.game = '[White "Alice"]\n[Black "Bob"]\n[Result "1-0"]\n\n1. e4 e5 1-0\n\n'
        (self.folder / "games.pgn").write_text(self.game)

    def test_select_restore_and_fallback(self):
        other = self.folder / "Another.PGN"
        other.write_text(self.game.replace("Alice", "Carol"))
        (self.folder / "skip.txt").touch()
        window = GamesWindow(self.root)
        picker = window.collection
        self.assertEqual(picker.count(), 2)
        self.assertEqual(picker.currentText(), "games.pgn")
        picker.setCurrentIndex(1)
        picker.activated.emit(1)
        self.assertIn("Carol", window.games_list.item(0).text())
        self.assertEqual(GamesWindow(self.root).collection_path, other)
        other.unlink()
        self.assertEqual(GamesWindow(self.root).collection_path, self.folder / "games.pgn")

    def test_match_count_during_loading_and_after_filter_changes(self):
        window = GamesWindow(self.root)
        other = self.folder / "more.pgn"
        other.write_text(self.game * 2 + self.game.replace("Alice", "Carol"))
        with patch("main.monotonic", side_effect=[0, 0, 1]):
            window.populate_game_list_from_pgn(other)
        window.game_search.setText("Alice")
        self.assertEqual(window.game_count.text(), "1 of 1 game…")
        window.load_game_batch()
        self.assertEqual(window.game_count.text(), "2 of 3 games")
        window.game_search.setText("black win")
        self.assertEqual(window.game_count.text(), "0 of 3 games")
        window.game_search.setText("Bob")
        self.assertEqual(window.game_count.text(), "3 of 3 games")
        window.game_search.clear()
        self.assertEqual(window.game_count.text(), "3 games")

    def test_random_shadow_uses_only_visible_games(self):
        second = self.game.replace("Alice", "Carol").replace("1-0", "0-1")
        (self.folder / "games.pgn").write_text(self.game + second)
        window = GamesWindow(self.root)
        with patch.object(window, "open_shadow") as shadow, patch("main.random.choice", return_value=1) as choose:
            window.random_shadow.click()
            choose.assert_called_once_with([0, 1])
            self.assertEqual(shadow.call_args.args[0].headers["White"], "Carol")
            self.assertEqual(window.games_list.currentRow(), 1)
            window.game_search.setText("Bob white win")
            choose.return_value = 0
            window.random_shadow.click()
            choose.assert_called_with([0])
            self.assertEqual(shadow.call_args.args[0].headers["White"], "Alice")
            window.game_search.setText("Carol white win")
            self.assertFalse(window.random_shadow.isEnabled())
            window.random_shadow.click()
            self.assertEqual(shadow.call_count, 2)
            window.game_search.clear()
            self.assertTrue(window.random_shadow.isEnabled())

    def test_switch_and_open_while_loading(self):
        window = GamesWindow(self.root)
        other = self.folder / "more.pgn"
        other.write_text(self.game * 4)
        with patch("main.monotonic", side_effect=[0, 0, 1]):
            window.populate_game_list_from_pgn(other)
        self.assertTrue(window.collection_timer.isActive())
        self.assertFalse(window.random_shadow.isEnabled())
        with patch.object(window, "open_shadow") as shadow:
            window.on_list_dbl_click(window.games_list.item(0))
            shadow.assert_called_once()
        window.game_search.setText("Carol")
        window.load_game_batch()
        self.assertEqual(window.games_list.count(), 4)
        self.assertTrue(window.games_list.item(3).isHidden())
        with patch("main.monotonic", side_effect=[0, 0, 1]):
            window.populate_game_list_from_pgn(other)
        window.populate_game_list_from_pgn(self.folder / "games.pgn")
        self.assertEqual(window.games_list.count(), 1)
        self.assertFalse(window.collection_timer.isActive())
        self.assertTrue(window.random_shadow.isEnabled())
