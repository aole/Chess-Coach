"""Browse completed games from Chess.com's public monthly archives."""

import json
import re
from datetime import datetime, timezone
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from PyQt5.QtCore import QObject, QRunnable, QThreadPool, pyqtSignal
from PyQt5.QtWidgets import (
    QAbstractItemView, QComboBox, QHeaderView, QHBoxLayout, QLabel, QLineEdit,
    QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)


def fetch_archive(username, month):
    path = month or "archives"
    request = Request(
        f"https://api.chess.com/pub/player/{username.lower()}/games/{path}",
        headers={"User-Agent": "Chess-Coach/1.0 (desktop PGN viewer)"},
    )
    with urlopen(request, timeout=15) as response:
        data = json.load(response)

    if not month:
        months = {
            url[-7:] for url in data["archives"]
            if re.search(r"/\d{4}/(0[1-9]|1[012])$", url)
        }
        return sorted(months, reverse=True)

    rows = []
    for game in sorted(data["games"], key=lambda g: g["end_time"], reverse=True):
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
            ended.strftime("%b %d %H:%M"), white["username"], black["username"],
            game["time_class"].title(), result, game["pgn"],
        ))
    return rows


class ArchiveSignals(QObject):
    finished = pyqtSignal(list, str)


class ArchiveRequest(QRunnable):
    def __init__(self, username, month):
        super().__init__()
        self.username = username
        self.month = month
        self.signals = ArchiveSignals()

    def run(self):
        try:
            rows = fetch_archive(self.username, self.month)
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
        header.setSectionResizeMode(QHeaderView.ResizeToContents)
        for column in (1, 2):
            header.setSectionResizeMode(column, QHeaderView.Stretch)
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
        self.request("")

    def load_month(self):
        self.request(self.month.currentText())

    def request(self, month):
        self.table.setRowCount(0)
        self.username.setEnabled(False)
        self.fetch.setEnabled(False)
        self.month.setEnabled(False)
        self.status.setText(f"Loading {self.player} {month}…")
        worker = ArchiveRequest(self.player, month)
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
            for j, value in enumerate(row[:-1]):
                self.table.setItem(i, j, QTableWidgetItem(value))
        if rows:
            self.table.selectRow(0)
            self.status.setText(f"{self.player} · {len(rows)} standard games")
        else:
            self.status.setText(error or f"No standard games for {self.player} this month.")
