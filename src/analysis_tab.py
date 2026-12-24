"""Full-game PGN review with White-relative Stockfish scores."""
import io
import math
from dataclasses import dataclass
from pathlib import Path

import chess.engine
import chess.pgn
from PyQt5.QtCore import QPointF, Qt, QThread, pyqtSignal
from PyQt5.QtGui import QColor, QPainter, QPen, QPolygonF
from PyQt5.QtWidgets import (
    QAbstractItemView, QFileDialog, QHBoxLayout, QHeaderView, QInputDialog, QLabel,
    QPlainTextEdit, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from paths import ASSET_DIR
from qboard import QBoard, bind_move_keys, board_button


def read_pgn_file(path):
    data = Path(path).read_bytes()
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("latin-1")


def parse_game(text):
    stream = io.StringIO(text.lstrip('\ufeff').strip())
    game = chess.pgn.read_game(stream)
    if game is None or game.errors or not game.variations:
        raise ValueError("Enter a PGN game with legal moves.")
    if chess.pgn.read_headers(stream) is not None:
        raise ValueError("Please provide one game at a time.")
    board = game.board()
    if type(board) is not chess.Board or board.chess960 or not board.is_valid():
        raise ValueError("Please use a valid standard chess position.")
    for move in game.mainline_moves():
        if board.is_game_over() or move not in board.legal_moves:
            raise ValueError("The PGN contains an invalid move.")
        board.push(move)
    return game


@dataclass
class Evaluation:
    cp: int
    label: str
    best: str
    line: str = ""

    @property
    def chances(self):
        # Bounded advantage proxy, in percentage points.
        return 100 / (1 + math.exp(-self.cp / 275))


def evaluate(engine, board):
    outcome = board.outcome()
    if outcome:
        if outcome.winner is None:
            return Evaluation(0, "Draw", "")
        return Evaluation(10000 if outcome.winner else -10000, "1-0" if outcome.winner else "0-1", "")
    info = engine.analyse(board, chess.engine.Limit(time=0.15))
    score = info["score"].white()
    cp = score.score(mate_score=10000)
    label = f"#{score.mate():+d}" if score.is_mate() else f"{cp / 100:+.2f}"
    line = info["pv"][:5]
    return Evaluation(cp, label, board.san(line[0]), board.variation_san(line))


class ReviewWorker(QThread):
    progress = pyqtSignal(int)
    ready = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(self, game):
        super().__init__()
        self.game = game

    def run(self):
        try:
            board = self.game.board()
            with chess.engine.SimpleEngine.popen_uci(str(ASSET_DIR / "stockfish.exe")) as engine:
                scores = [evaluate(engine, board)]
                for i, move in enumerate(self.game.mainline_moves(), 1):
                    if self.isInterruptionRequested():
                        return
                    board.push(move)
                    scores.append(evaluate(engine, board))
                    self.progress.emit(i)
            self.ready.emit(scores)
        except Exception as exc:
            self.failed.emit(str(exc))


class EvalGraph(QWidget):
    selected = pyqtSignal(int)

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(110)
        self.values = []
        self.index = 0
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip("Click or drag to review positions. White advantage above zero, Black below. Scale capped at ±5 pawns.")

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        mid = self.height() / 2
        width = self.width() - 38
        p.fillRect(self.rect(), QColor("#243349"))
        p.setPen(QColor("#dce5ef"))
        for y, label in [(14, "+5"), (int(mid)+4, "0"), (self.height()-5, "−5")]:
            p.drawText(6, y, label)
        p.setPen(QColor("#75849a"))
        p.drawLine(30, int(mid), self.width()-8, int(mid))
        if not self.values:
            return
        points = QPolygonF([
            QPointF(30 + i * width / max(1, len(self.values) - 1),
                    mid - (mid-6) * max(-1, min(1, value.cp / 500)))
            for i, value in enumerate(self.values)
        ])
        p.setPen(QPen(QColor("#61decb"), 2))
        p.drawPolyline(points)
        point = points[self.index]
        p.setPen(QPen(QColor("#ffc476"), 1))
        p.drawLine(QPointF(point.x(), 0), QPointF(point.x(), self.height()))
        p.setBrush(QColor("#ffc476"))
        p.drawEllipse(point, 4, 4)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.select_at(event.x())

    def mouseMoveEvent(self, event):
        if event.buttons() & Qt.LeftButton:
            self.select_at(event.x())

    def select_at(self, x):
        if self.values:
            fraction = (x-30) / max(1, self.width()-38)
            self.selected.emit(round(max(0, min(1, fraction)) * (len(self.values)-1)))


class PgnEdit(QPlainTextEdit):
    fileRequested = pyqtSignal(str)

    def canInsertFromMimeData(self, data):
        return data.hasUrls() or super().canInsertFromMimeData(data)

    def insertFromMimeData(self, data):
        if data.hasUrls():
            self.fileRequested.emit(data.urls()[0].toLocalFile())
        else:
            super().insertFromMimeData(data)


class AnalysisTab(QWidget):
    position_changed = pyqtSignal()
    can_move = False

    def __init__(self, openings, is_book_move):
        super().__init__()
        self.openings = openings
        self.is_book_move = is_book_move
        openings.book_changed.connect(self.update_book_moves)
        self.redo = []
        self.worker = None
        self.review_moves = []
        self.setAcceptDrops(True)
        layout = QVBoxLayout(self)
        entry = QHBoxLayout()
        layout.addLayout(entry)
        self.editor = PgnEdit()
        self.editor.setPlaceholderText("Paste PGN here or drop a .pgn file, then select Analyze game.")
        self.editor.setFixedHeight(80)
        self.editor.fileRequested.connect(self.load_file)
        entry.addWidget(self.editor, 1)
        actions = QVBoxLayout()
        entry.addLayout(actions)
        self.browse = QPushButton("Open PGN…")
        self.browse.clicked.connect(self.open_file)
        actions.addWidget(self.browse)
        self.run_button = QPushButton("Analyze game")
        self.run_button.setObjectName("primary")
        self.run_button.clicked.connect(self.start_or_cancel)
        actions.addWidget(self.run_button)
        self.status = QLabel("Review one game at a time. Only the main line is analyzed.")
        self.status.setTextFormat(Qt.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)

        body = QHBoxLayout()
        layout.addLayout(body, 1)
        left = QVBoxLayout()
        body.addLayout(left, 5)
        self.board = QBoard(self)
        self.board.addMoveListener(self)
        self.board.setBoard(chess.Board())
        self.board.setMinimumSize(240, 240)
        left.addWidget(self.board, 1)
        navigation = QHBoxLayout()
        left.addLayout(navigation)
        bind_move_keys(self, lambda: self.step(-1), lambda: self.step(1))
        navigation.addStretch()
        for title, delta in [("Start", None), ("Previous", -1), ("Next", 1)]:
            button = board_button(title.lower(), title)
            button.clicked.connect(lambda checked, step=delta: self.step(step))
            navigation.addWidget(button)
        flip = board_button("flip", "Flip board")
        flip.clicked.connect(self.board.flip)
        navigation.addWidget(flip)
        navigation.addStretch()
        self.return_button = QPushButton("Return to game")
        self.return_button.clicked.connect(lambda: self.select(self.graph.index))
        self.return_button.hide()
        left.addWidget(self.return_button)

        right = QVBoxLayout()
        body.addLayout(right, 6)
        self.summary = QLabel("Estimated accuracy   •   White —   /   Black —")
        self.summary.setProperty("heading", True)
        self.summary.setToolTip("Mean move accuracy = average of 100 × exp(−loss / 20). Loss is the mover's drop in estimated chances, in percentage points.")
        right.addWidget(self.summary)
        right.addWidget(QLabel("Evaluation from White’s side  ·  Click or drag to review moves"))
        self.graph = EvalGraph()
        self.graph.selected.connect(self.select)
        right.addWidget(self.graph, 1)
        self.table = QTableWidget(0, 5)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        self.table.setHorizontalHeaderLabels(["Move", "Eval", "Best", "Accuracy", "Moment"])
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.currentCellChanged.connect(self.show_position)
        self.table.cellClicked.connect(self.select)
        right.addWidget(self.table, 2)
        self.detail = QLabel("Select a move to see the resulting position. Previous shows the position before it.")
        self.detail.setWordWrap(True)
        self.detail.setMinimumHeight(3 * self.detail.fontMetrics().lineSpacing())
        right.addWidget(self.detail)
        self.editor.textChanged.connect(self.reset_review)

    def reset_review(self):
        self.can_move = False
        self.redo.clear()
        self.return_button.hide()
        self.review_moves = []
        self.table.setRowCount(0)
        self.graph.values = []
        self.graph.index = 0
        self.graph.update()
        self.board.setBoard(chess.Board(), self.board.flipped)
        self.board.update()
        self.position_changed.emit()
        self.summary.setText("Estimated accuracy   •   White —   /   Black —")
        self.status.setText("Select Analyze game to begin.")
        self.detail.clear()

    def dragEnterEvent(self, event):
        if not self.worker and event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):
        if not self.worker and event.mimeData().hasUrls():
            self.load_file(event.mimeData().urls()[0].toLocalFile())
            event.acceptProposedAction()

    def open_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "Open game", "", "PGN files (*.pgn)")
        if path:
            self.load_file(path)

    def load_file(self, path):
        if self.worker:
            return
        if Path(path).suffix.lower() != ".pgn":
            self.status.setText("Choose a local .pgn file.")
            return
        try:
            self.editor.setPlainText(read_pgn_file(path))
        except OSError as exc:
            self.status.setText(str(exc))

    def start_or_cancel(self):
        if self.worker:
            self.worker.requestInterruption()
            self.run_button.setEnabled(False)
            self.status.setText("Canceling…")
            return
        try:
            game = parse_game(self.editor.toPlainText())
        except ValueError as exc:
            self.status.setText(str(exc))
            return
        self.start_review(game)

    def start_review(self, game, *, start_at_end=False):
        self.reset_review()
        self.game = game
        self.start_at_end = start_at_end
        if start_at_end:
            self.board.setBoard(game.end().board(), self.board.flipped)
            self.board.update()
        self.total = sum(1 for _ in game.mainline_moves())
        self.editor.setReadOnly(True)
        self.browse.setEnabled(False)
        self.run_button.setText("Cancel")
        self.worker = ReviewWorker(game)
        self.worker.progress.connect(self.progress)
        self.worker.ready.connect(self.display)
        self.worker.failed.connect(self.failed)
        self.worker.finished.connect(self.finished)
        self.progress(0)
        self.worker.start()

    def progress(self, count):
        if self.run_button.isEnabled():
            self.status.setText(f"Stockfish is analyzing the game…   {count} / {self.total} half-moves")

    def failed(self, message):
        self.status.setText("Analysis failed. " + message)

    def finished(self):
        if not self.run_button.isEnabled():
            self.status.setText("Analysis canceled.")
        self.worker.deleteLater()
        self.worker = None
        self.editor.setReadOnly(False)
        self.browse.setEnabled(True)
        self.run_button.setText("Analyze game")
        self.run_button.setEnabled(True)

    def shutdown(self):
        if self.worker:
            self.worker.requestInterruption()
            self.worker.wait()

    def display(self, scores):
        if not self.run_button.isEnabled():
            return
        board = self.game.board()
        self.graph.values = scores
        self.review_moves = list(self.game.mainline_moves())
        self.board.setBoard(board.copy(), self.board.flipped)
        totals = {chess.WHITE: [], chess.BLACK: []}
        rows = [("Start", scores[0].label, "", "", "")]
        misses = critical = 0
        for i, move in enumerate(self.review_moves, 1):
            before, after = scores[i-1], scores[i]
            played = board.san(move)
            prefix = f"{board.fullmove_number}." if board.turn else f"{board.fullmove_number}..."
            swing = (before.chances - after.chances) * (1 if board.turn else -1)
            loss = max(0, swing) if played != before.best else 0
            accuracy = 100 * math.exp(-loss / 20)
            totals[board.turn].append(accuracy)
            tags = []
            if loss >= 10:
                tags.append("Missed opportunity")
                misses += 1
            if abs(swing) >= 20 or after.label in ("1-0", "0-1"):
                tags.append("Critical")
                critical += 1
            rows.append((prefix + " " + played, after.label, before.best,
                         f"{accuracy:.1f}%", " · ".join(tags)))
            board.push(move)

        def average(color):
            values = totals[color]
            return f"{sum(values)/len(values):.1f}%" if values else "—"

        self.summary.setText(f"Estimated accuracy   •   White {average(True)}   /   Black {average(False)}")
        headers = self.game.headers
        white = headers["White"] if headers["White"] != "?" else "White"
        black = headers["Black"] if headers["Black"] != "?" else "Black"
        self.status.setText(f"{white} vs {black}   ·   {self.total} half-moves   ·   "
                            f"Missed opportunities {misses}   ·   Critical moments {critical}   ·   "
                            "Drag pieces to explore a variation.")
        self.table.setRowCount(len(rows))
        for i, row in enumerate(rows):
            for j, text in enumerate(row):
                item = QTableWidgetItem(text)
                if row[-1]:
                    item.setBackground(QColor("#493521"))
                    item.setForeground(QColor("#ffc476"))
                self.table.setItem(i, j, item)
        self.moments = [row[-1] for row in rows]
        self.update_book_moves()
        self.can_move = True
        self.select(self.total if self.start_at_end else next((i for i, row in enumerate(rows) if row[-1]), 0))

    def update_book_moves(self):
        if not self.review_moves:
            return
        board = self.game.board()
        branches = self.openings.continuations(board) or {}
        name = ""
        for row, move in enumerate(self.review_moves, 1):
            branch = branches.get(move)
            tags = self.moments[row]
            if branch or self.is_book_move(board, move):
                if branch and branch.name:
                    name = branch.name
                label = f"Book move · {name}" if name else "Book move"
                tags = f"{label} · {tags}" if tags else label
            item = self.table.item(row, 4)
            item.setText(tags)
            item.setToolTip(tags)
            branches = branch.children if branch else {}
            board.push(move)

    @property
    def exploring(self):
        return self.can_move and (bool(self.redo) or len(self.board.board.move_stack) > self.graph.index)

    def userMoved(self, uci_move):
        board = self.board.board
        if not self.can_move or board.is_game_over():
            return
        move = chess.Move.from_uci(uci_move)
        if board.piece_type_at(move.from_square) == chess.PAWN and chess.square_rank(move.to_square) in (0, 7):
            move.promotion = chess.QUEEN
            if move not in board.legal_moves:
                return
            choices = {chess.piece_name(piece).title(): piece for piece in
                       (chess.QUEEN, chess.ROOK, chess.BISHOP, chess.KNIGHT)}
            choice, ok = QInputDialog.getItem(self, "Promotion", "Promote to", list(choices), 0, False)
            if not ok:
                return
            move.promotion = choices[choice]
        if move not in board.legal_moves:
            return
        if not self.exploring:
            self.variation_base = board.copy(stack=False)
        self.redo.clear()
        board.push(move)
        self.show_variation()

    def step(self, delta):
        if delta is None:
            self.select(0)
        elif not self.exploring:
            self.select(self.graph.index + delta)
        elif delta < 0:
            if len(self.board.board.move_stack) == self.graph.index:
                self.select(max(0, self.graph.index - 1))
                return
            self.redo.append(self.board.board.pop())
            self.show_variation()
        elif self.redo:
            self.board.board.push(self.redo.pop())
            self.show_variation()

    def show_variation(self):
        self.return_button.show()
        board = self.board.board
        line = self.variation_base.variation_san(board.move_stack[self.graph.index:])
        self.detail.setText("Variation · " + (line or "Starting position of variation"))
        self.board.update()
        self.position_changed.emit()

    def select(self, index):
        if 0 <= index < self.table.rowCount():
            if self.table.currentRow() == index and self.exploring:
                self.show_position(index)
            else:
                self.table.setCurrentCell(index, 0)

    def show_position(self, row):
        if not 0 <= row < self.table.rowCount():
            return
        # Retain the full path for repetition detection and saving opening lines.
        board = self.board.board
        self.redo.clear()
        self.return_button.hide()
        while len(board.move_stack) > min(row, self.graph.index):
            board.pop()
        for move in self.review_moves[len(board.move_stack):row]:
            board.push(move)
        self.board.update()
        self.position_changed.emit()
        self.graph.index = row
        self.graph.update()
        scores = self.graph.values
        if row == 0:
            self.detail.setText(f"Starting position · Stockfish suggests {scores[0].line}")
        else:
            played = self.table.item(row, 0).text()
            self.detail.setText(f"{played}   ·   {scores[row-1].label} → {scores[row].label}\n"
                                f"Stockfish line before this move   {scores[row-1].line}\n"
                                f"After the move   {scores[row].line or scores[row].label}")

