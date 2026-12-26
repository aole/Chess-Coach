import io
import os
from threading import Event
from time import monotonic
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt5.QtCore import QSettings
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication

import chess_com as cc


def response(data, tag):
    stream = io.BytesIO((data if isinstance(data, str) else json.dumps(data)).encode())
    stream.headers = {"ETag": tag}
    return stream


def unchanged():
    return HTTPError("https://api.chess.com", 304, "Not Modified", {}, None)


def game(number):
    return {
        "rules": "chess", "end_time": 1704067200 + number, "time_class": "rapid",
        "white": {"username": "Player", "result": "win"},
        "black": {"username": "Opponent", "result": "resigned"},
        "pgn": f'[Link "https://www.chess.com/game/live/{number}"]\n'
               '[White "Player"]\n[Black "Opponent"]\n[Result "1-0"]\n'
               '[EndDate "2024.01.01"]\n[EndTime "00:00:02"]\n\n1. e4 1-0\n',
    }


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "cache.db"
        for name, value in (("CACHE_PATH", self.path), ("urlopen", unittest.mock.Mock())):
            mocked = patch.object(cc, name, value)
            mocked.start()
            self.addCleanup(mocked.stop)

    def test_independent_updates(self):
        month = "2099/01"
        cc.urlopen.side_effect = [
            response({"games": [game(1)]}, "json1"), response("", "pgn1"),
            unchanged(), unchanged(),
            unchanged(), response(game(2)["pgn"], "pgn2"),
            response({"games": [game(1), game(2)]}, "json2"), unchanged(),
        ]
        first = cc.fetch_archive("Player", month, True)
        self.assertEqual(first, cc.fetch_archive("PLAYER", month, True))
        self.assertEqual(len(first), 1)
        merged = cc.fetch_archive("player", month, True)
        self.assertEqual(len(merged), 2)
        self.assertEqual(merged[0][-1], game(2)["pgn"].strip())
        self.assertEqual(len(cc.fetch_archive("player", month, True)), 2)
        tags = [call.args[0].get_header("If-none-match") for call in cc.urlopen.call_args_list]
        self.assertEqual(tags, [None, None, "json1", "pgn1", "json1", "pgn1", "json1", "pgn2"])

    def test_rollover_and_player_isolation(self):
        cc.urlopen.side_effect = [response({"games": [game(1)]}, "first"),
                                  response({"games": [game(1), game(2)]}, "final"),
                                  response({"games": []}, "other")]
        with patch.object(cc, "datetime", wraps=cc.datetime) as clock:
            clock.now.return_value = cc.datetime(2024, 1, 10)
            self.assertEqual(len(cc.fetch_archive("player", "2024/01")), 1)
        self.assertEqual(len(cc.fetch_archive("player", "2024/01")), 2)
        self.assertEqual(len(cc.fetch_archive("Player", "2024/01")), 2)
        self.assertEqual(cc.urlopen.call_count, 2)
        self.assertEqual(cc.fetch_archive("other", "2024/01"), [])
        self.assertIsNone(cc.urlopen.call_args.args[0].get_header("If-none-match"))

    def test_index_and_offline_reuse(self):
        cc.urlopen.side_effect = [
            response({"archives": ["https://example.org/2099/01"]}, "index"),
            response({"games": [game(1)]}, "games"), unchanged(), OSError(),
        ]
        months = cc.fetch_archive("player", "")
        rows = cc.fetch_archive("player", months[0])
        self.assertEqual(cc.fetch_archive("player", ""), months)
        cache = cc.ArchiveCache()
        self.assertEqual(cc.fetch_archive("player", "", cache=cache), months)
        self.assertTrue(cache.offline)
        self.assertEqual(cc.fetch_archive("player", months[0], cache=cache), rows)
        self.assertEqual(cc.urlopen.call_count, 4)

    def make_tab(self):
        self.app = QApplication.instance() or QApplication([])
        settings = QSettings(str(self.path.with_suffix(".ini")), QSettings.IniFormat)
        tab = cc.ChessComTab(settings)
        self.addCleanup(tab.close)
        return tab

    def wait_for(self, condition):
        deadline = monotonic() + 3
        while not condition() and monotonic() < deadline:
            QTest.qWait(10)
        self.assertTrue(condition())

    def test_cached_preview_then_new_games(self):
        tab = self.make_tab()
        tab.show()
        self.assertFalse(cc.urlopen.called)
        cc.urlopen.side_effect = [
            response({"archives": ["https://example.org/2099/01"]}, "index"),
            response({"games": [game(1)]}, "games"), response("", "pgn"),
        ]
        tab.username.setText("Player")
        tab.fetch.click()
        self.wait_for(lambda: tab.active is None)
        self.assertEqual(tab.table.rowCount(), 1)
        tab.close()

        release = Event()
        def delayed(request, timeout):
            if request.full_url.endswith("/archives"):
                release.wait(3)
                raise unchanged()
            if request.full_url.endswith("/pgn"):
                raise unchanged()
            return response({"games": [game(1), game(2)]}, "new")

        cc.urlopen.side_effect = delayed
        reopened = self.make_tab()
        reopened.show()
        try:
            self.wait_for(lambda: reopened.table.rowCount() == 1)
            self.assertTrue(reopened.analyze.isEnabled())
            self.assertIn("Checking", reopened.status.text())
            self.assertEqual(reopened.player, "Player")
        finally:
            release.set()
        self.wait_for(lambda: reopened.active is None)
        self.assertEqual(reopened.table.rowCount(), 2)
        self.assertEqual(reopened.table.currentRow(), 1)
        reopened.hide()
        cc.urlopen.side_effect = [HTTPError("https://example.org", 429, "", {}, None)]
        reopened.show()
        self.wait_for(lambda: reopened.active is None)
        self.assertIn("Too many", reopened.status.text())
        self.assertEqual(reopened.table.rowCount(), 2)

    def test_manual_search_supersedes_background(self):
        tab = self.make_tab()
        tab.settings.setValue("chesscom/username", "Player")
        tab.username.setText("Player")
        with patch.object(cc.QThreadPool, "globalInstance") as pool:
            tab.show()
            background = pool.return_value.start.call_args.args[0]
            tab.username.setText("Other")
            tab.fetch.click()
            manual = pool.return_value.start.call_args.args[0]
            cc.urlopen.side_effect = [
                response({"archives": ["https://example.org/2099/01"]}, "index"),
                response({"games": [game(2)]}, "games"), response("", "pgn"),
                response({"archives": []}, "empty"),
            ]
            manual.run()
            background.run()
        self.assertEqual(tab.player, "Other")
        self.assertEqual(tab.table.rowCount(), 1)
        self.assertEqual(tab.settings.value("chesscom/username"), "Other")

    def test_interrupted_month_download_offline(self):
        tab = self.make_tab()
        tab.settings.setValue("chesscom/username", "Player")
        tab.username.setText("Player")
        cc.urlopen.side_effect = [
            response({"archives": ["https://example.org/2099/02", "https://example.org/2099/01"]}, "index"),
            response({"games": [game(1)]}, "saved"),
            response({"games": [game(2)]}, "other"),
            OSError(), OSError(),
        ]
        cc.fetch_archive("Player", "")
        cc.fetch_archive("Player", "2099/01")
        cc.fetch_archive("Other", "2099/02")
        tab.show()
        self.wait_for(lambda: tab.active is None)
        self.assertEqual(tab.month.currentText(), "2099/01")
        self.assertEqual(tab.rows[0][-1], game(1)["pgn"])
        self.assertIn("saved games", tab.status.text())
