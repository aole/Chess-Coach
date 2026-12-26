"""Browse completed games from Chess.com's public monthly archives."""

import io
import json
import re
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from paths import ASSET_DIR

import chess.pgn
from PyQt5.QtCore import QObject, QRunnable, Qt, QThreadPool, pyqtSignal
from PyQt5.QtGui import QColor, QFontMetrics
from PyQt5.QtWidgets import (
    QAbstractItemView, QComboBox, QHeaderView, QHBoxLayout, QLabel, QLineEdit,
    QPushButton, QStyle, QStyledItemDelegate, QStyleOptionViewItem,
    QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)


def player_label(name, rating):
    return f"({rating}) {name}" if rating and rating != "?" else name


def game_type(control):
    if "/" in control:
        return "Daily"
    base, _, increment = control.partition("+")
    if not base.isdigit() or (increment and not increment.isdigit()):
        return "—"
    seconds = int(base) + 40 * int(increment or 0)
    return "Bullet" if seconds < 180 else "Blitz" if seconds < 600 else "Rapid"


def extra_games(text, known_links):
    stream = io.StringIO(text)
    while True:
        start = stream.tell()
        headers = chess.pgn.read_headers(stream)
        if headers is None:
            break
        if headers.get("Variant", "Standard").lower() not in ("standard", "chess"):
            continue
        if headers.get("Link") in known_links or headers.get("Result", "*") == "*":
            continue
        try:
            ended = datetime.strptime(f"{headers['EndDate']} {headers['EndTime']}", "%Y.%m.%d %H:%M:%S")
        except (KeyError, ValueError):
            continue
        yield (
            ended.replace(tzinfo=timezone.utc),
            player_label(headers["White"], headers.get("WhiteElo")),
            player_label(headers["Black"], headers.get("BlackElo")),
            game_type(headers.get("TimeControl", "")),
            headers["Result"].replace("1/2-1/2", "½-½"),
            text[start:stream.tell()].strip(),
        )


CACHE_PATH = ASSET_DIR / "chess-com-cache.sqlite3"


class ArchiveCache:
    """Keep independent snapshots and HTTP validators for each public feed."""

    def __init__(self):
        self.offline = False

    def read(self, url, parse, month="", optional=False):
        cached = None
        try:
            with closing(sqlite3.connect(CACHE_PATH)) as db:
                db.execute("""CREATE TABLE IF NOT EXISTS feeds (
                    url TEXT PRIMARY KEY, etag TEXT, modified TEXT, checked TEXT, body BLOB
                )""")
                cached = db.execute(
                    "SELECT etag, modified, checked, body FROM feeds WHERE url=?", (url,)
                ).fetchone()
        except sqlite3.Error:
            pass  # A read-only installation can still browse online.

        headers = {"User-Agent": "Chess-Coach/1.0 (desktop PGN viewer)", "Cache-Control": "no-cache"}
        if cached:
            etag, modified, checked, body = cached
            # A snapshot taken during the month needs a final check after rollover.
            if self.offline or (month and checked > month):
                return parse(body)
            if etag:
                headers["If-None-Match"] = etag
            elif modified:
                headers["If-Modified-Since"] = modified
        elif optional:
            return []

        now = datetime.now(timezone.utc).strftime("%Y/%m")
        try:
            with urlopen(Request(url, headers=headers), timeout=15) as response:
                body = response.read()
                etag = response.headers.get("ETag")
                modified = response.headers.get("Last-Modified")
        except HTTPError as exc:
            exc.close()
            if exc.code != 304 or not cached:
                raise
            if checked == now:
                return parse(body)
        except (OSError, HTTPException):
            if not cached:
                raise
            self.offline = True
            return parse(cached[3])

        result = parse(body)
        try:
            with closing(sqlite3.connect(CACHE_PATH)) as db, db:
                db.execute("INSERT OR REPLACE INTO feeds VALUES (?, ?, ?, ?, ?)",
                           (url, etag, modified, now, body))
        except sqlite3.Error:
            pass
        return result


def archive_months(body):
    months = {
        url[-7:] for url in json.loads(body)["archives"]
        if re.search(r"/\d{4}/(0[1-9]|1[012])$", url)
    }
    return sorted(months, reverse=True)


def archive_rows(body):
    data = json.loads(body)
    rows = []
    known_links = set()
    for game in data["games"]:
        link = re.search(r'^\[Link "([^"]+)"\]', game.get("pgn") or "", re.MULTILINE)
        if link:
            known_links.add(link[1])
        if game["rules"] != "chess" or not game.get("pgn"):
            continue
        white, black = game["white"], game["black"]
        result = "½-½"
        if white["result"] == "win":
            result = "1-0"
        elif black["result"] == "win":
            result = "0-1"
        ended = datetime.fromtimestamp(game["end_time"], timezone.utc)
        rows.append((
            ended, player_label(white["username"], white.get("rating")),
            player_label(black["username"], black.get("rating")),
            game["time_class"].title(), result, game["pgn"],
        ))

    return rows, known_links


def fetch_archive(username, month, latest=False, cache=None):
    cache = cache or ArchiveCache()
    url = f"https://api.chess.com/pub/player/{username.lower()}/games/"
    if not month:
        return cache.read(url + "archives", archive_months)

    url += month
    rows, known_links = cache.read(url, archive_rows, month)

    # Retain a previously downloaded export even when this is no longer the latest month.
    def parse_export(body):
        return list(extra_games(body.decode("utf-8-sig"), known_links))

    try:
        rows.extend(cache.read(url + "/pgn", parse_export, month, optional=not latest or cache.offline))
    except (OSError, HTTPException, ValueError):
        pass  # Keep the regular archive available if the export is offline.
    rows.sort(key=lambda row: row[0], reverse=True)
    return [(row[0].strftime("%b %d %H:%M"), *row[1:]) for row in rows]


class ArchiveSignals(QObject):
    finished = pyqtSignal(list, str)


class ArchiveRequest(QRunnable):
    def __init__(self, username, month, latest, cache):
        super().__init__()
        self.username = username
        self.month = month
        self.latest = latest
        self.cache = cache
        self.signals = ArchiveSignals()

    def run(self):
        try:
            rows = fetch_archive(self.username, self.month, self.latest, self.cache)
        except HTTPError as exc:
            error = {
                404: "Month unavailable." if self.month else "Chess.com username not found.",
                429: "Too many requests. Please try again later.",
            }.get(exc.code, f"Chess.com returned HTTP {exc.code}. Please try again.")
        except (OSError, HTTPException):
            error = "Could not reach Chess.com. Check your connection and try again."
        except (ValueError, KeyError, TypeError, OverflowError):
            error = "Could not read the Chess.com archive."
        else:
            self.signals.finished.emit(rows, "")
            return
        self.signals.finished.emit([], error)


class PlayerDelegate(QStyledItemDelegate):
    """Keep the rating neutral and the result visible even on selected rows."""

    def paint(self, painter, option, index):
        color = index.data(Qt.UserRole)
        if not color:
            return super().paint(painter, option, index)

        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        rating, space, name = opt.text.rpartition(" ")
        opt.text = rating
        style = opt.widget.style()
        style.drawControl(QStyle.CE_ItemViewItem, opt, painter, opt.widget)
        rect = style.subElementRect(QStyle.SE_ItemViewItemText, opt, opt.widget)
        margin = style.pixelMetric(QStyle.PM_FocusFrameHMargin, opt, opt.widget) + 1
        rect.adjust(margin + opt.fontMetrics.horizontalAdvance(rating + space), 0, -margin, 0)
        if rect.width() > 0:
            painter.save()
            painter.setFont(opt.font)
            painter.setPen(color)
            painter.drawText(rect, Qt.AlignLeft | Qt.AlignVCenter,
                             opt.fontMetrics.elidedText(name, Qt.ElideRight, rect.width()))
            painter.restore()


class ChessComTab(QWidget):
    open_requested = pyqtSignal(str, str, str)

    def __init__(self, settings):
        super().__init__()
        self.settings = settings
        layout = QVBoxLayout(self)
        controls = QHBoxLayout()
        layout.addLayout(controls)
        self.username = QLineEdit(settings.value("chesscom/username", "", type=str))
        self.username.setPlaceholderText("Chess.com username")
        self.fetch = QPushButton("Fetch games")
        self.month = QComboBox()
        self.month.setMinimumWidth(self.month.fontMetrics().horizontalAdvance("0000/00") + 54)
        self.month.setMinimumHeight(self.fetch.sizeHint().height())
        self.month.setStyleSheet("""
            QComboBox { background: #293547; border: 1px solid #405069;
                        border-radius: 6px; padding: 4px 10px; }
            QComboBox:hover { border-color: #52bcaf; }
        """)
        self.month.setEnabled(False)
        controls.addWidget(self.username, 1)
        controls.addWidget(self.fetch)
        controls.addWidget(self.month)
        self.username.returnPressed.connect(self.search)
        self.fetch.clicked.connect(self.search)
        self.month.activated.connect(self.load_month)

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["Ended (UTC)", "White", "Black", "Type", "Result"])
        self.table.verticalHeader().hide()
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.Fixed)
        font = header.font()
        font.setBold(True)
        metrics = QFontMetrics(font)
        for column, sample in ((0, "Sep 30 23:59"), (3, "Bullet"), (4, "½-½")):
            label = self.table.horizontalHeaderItem(column).text()
            width = max(metrics.horizontalAdvance(label), metrics.horizontalAdvance(sample))
            header.resizeSection(column, width + 28)
        for column in (1, 2):
            header.setSectionResizeMode(column, QHeaderView.Stretch)
            self.table.setItemDelegateForColumn(column, PlayerDelegate(self.table))
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.itemActivated.connect(lambda: self.open_selected("Analyze"))
        layout.addWidget(self.table)

        actions = QHBoxLayout()
        layout.addLayout(actions)
        self.status = QLabel("Enter a username to browse public games.")
        self.status.setWordWrap(True)
        actions.addWidget(self.status, 1)
        self.analyze = QPushButton("Analyze")
        self.shadow = QPushButton("Shadow")
        actions.addWidget(self.analyze)
        actions.addWidget(self.shadow)
        self.analyze.clicked.connect(lambda: self.open_selected("Analyze"))
        self.shadow.clicked.connect(lambda: self.open_selected("Shadow"))
        self.table.itemSelectionChanged.connect(self.update_actions)
        self.update_actions()

    def update_actions(self):
        selected = bool(self.table.selectedItems())
        self.analyze.setEnabled(selected)
        self.shadow.setEnabled(selected)

    def open_selected(self, mode):
        row = self.table.currentRow()
        if row >= 0 and self.table.selectedItems():
            self.open_requested.emit(mode, self.rows[row][-1], self.player)

    def search(self):
        self.player = self.username.text().strip()
        self.month.clear()
        self.month.setEnabled(False)
        self.table.setRowCount(0)
        if not re.fullmatch(r"[A-Za-z0-9_-]+", self.player):
            self.status.setText("Enter a valid Chess.com username.")
            return
        self.cache = ArchiveCache()
        self.request("")

    def load_month(self):
        self.request(self.month.currentText())

    def request(self, month):
        self.table.setRowCount(0)
        self.username.setEnabled(False)
        self.fetch.setEnabled(False)
        self.month.setEnabled(False)
        self.status.setText(f"Loading {self.player} {month}…")
        worker = ArchiveRequest(self.player, month, self.month.currentIndex() == 0, self.cache)
        worker.signals.finished.connect(self.show_games if month else self.show_months)
        QThreadPool.globalInstance().start(worker)

    def show_months(self, months, error):
        if not error:
            self.settings.setValue("chesscom/username", self.player)
        if months:
            self.month.addItems(months)
            self.load_month()
        else:
            self.show_games([], error or f"No completed games for {self.player}.")

    def show_games(self, rows, error):
        self.username.setEnabled(True)
        self.fetch.setEnabled(True)
        self.month.setEnabled(bool(self.month.count()))
        self.rows = rows
        self.table.setRowCount(len(rows))
        for i, row in enumerate(rows):
            winner = {"1-0": 1, "0-1": 2}.get(row[4])
            for j, value in enumerate(row[:-1]):
                item = QTableWidgetItem(value)
                if j in (0, 3, 4):
                    item.setTextAlignment(Qt.AlignCenter)
                elif winner and value.rpartition(" ")[2].casefold() == self.player.casefold():
                    item.setData(Qt.UserRole, QColor("#79edaa" if j == winner else "#ff9696"))
                self.table.setItem(i, j, item)
        if rows:
            self.table.selectRow(0)
            self.table.scrollToTop()
            self.status.setText(f"{self.player} · {len(rows)} standard games")
        else:
            self.status.setText(error or f"No standard games for {self.player} this month.")
        if not error and self.cache.offline:
            self.status.setText(self.status.text() + " · Offline, showing saved games")
