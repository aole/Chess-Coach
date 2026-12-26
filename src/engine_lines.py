"""Continuous Stockfish analysis for the selected opening branch."""

from queue import Empty, Queue

import chess
import chess.engine
from PyQt5.QtCore import QThread, Qt, pyqtSignal
from PyQt5.QtWidgets import (
    QApplication, QCheckBox, QHBoxLayout, QLabel, QSpinBox, QTextBrowser, QVBoxLayout, QWidget,
)

from paths import ASSET_DIR


def format_lines(board, variations):
    lines = []
    for info in variations:
        if not info.get('pv') or 'score' not in info:
            continue
        score = info['score'].white()
        value = f'#{score.mate():+d}' if score.is_mate() else f'{score.score()/100:+.2f}'
        moves = board.variation_san(info['pv'])
        move = info['pv'][0]
        lines.append((move, board.san(move), value, info['depth'], moves))
    return lines


class OpeningEngine(QThread):
    updated = pyqtSignal(int, object)
    failed = pyqtSignal(int, str)

    def __init__(self, parent):
        super().__init__(parent)
        self.requests = Queue()

    def run(self):
        engine = search = None
        try:
            while True:
                try:
                    request = self.requests.get(timeout=0.2 if search else None)
                    while not self.requests.empty():
                        request = self.requests.get_nowait()
                except Empty:
                    request = None

                try:
                    if request is not None:
                        if search:
                            search.stop()
                            search = None
                        generation, board, count = request
                        if board is None:
                            if engine:
                                engine.quit()
                                engine = None
                            if generation is None:
                                return
                            continue
                        if engine is None:
                            engine = chess.engine.SimpleEngine.popen_uci(str(ASSET_DIR / 'stockfish.exe'))
                        search = engine.analysis(board, limit=None, multipv=min(count, board.legal_moves.count()))
                        previous = []
                    else:
                        # Consume queued updates, then render one snapshot for all ranks.
                        while not search.would_block():
                            if search.next() is None:
                                break
                        lines = format_lines(board, search.multipv)
                        if lines and lines != previous:
                            self.updated.emit(generation, lines)
                            previous = lines
                except (OSError, TimeoutError, chess.engine.EngineError, ValueError) as error:
                    if engine:
                        engine.close()
                    engine = search = None
                    if generation is None:
                        return
                    self.failed.emit(generation, str(error))
        finally:
            if engine:
                engine.close()


class EngineLines(QWidget):
    add_move = pyqtSignal(object, object)

    def __init__(self):
        super().__init__()
        self.board = chess.Board()
        self.children = None
        self.latest = []
        self.latest_board = None
        self.generation = 0
        self.worker = OpeningEngine(self)
        self.worker.updated.connect(self.display)
        self.worker.failed.connect(self.show_error)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        heading = QLabel('Engine lines')
        heading.setProperty('heading', True)
        layout.addWidget(heading)
        controls = QHBoxLayout()
        self.analyze = QCheckBox('Analyze position')
        self.count = QSpinBox()
        self.count.setRange(1, 256)
        self.count.setValue(3)
        self.count.setKeyboardTracking(False)
        controls.addWidget(self.analyze)
        controls.addStretch()
        controls.addWidget(QLabel('Lines'))
        controls.addWidget(self.count)
        layout.addLayout(controls)
        self.results = QTextBrowser()
        self.results.setOpenLinks(False)
        self.results.anchorClicked.connect(self.add_suggestion)
        self.results.setToolTip('Positive scores favor White. # indicates mate.')
        self.results.setPlaceholderText('Enable analysis to see Stockfish continuations.')
        layout.addWidget(self.results)
        self.analyze.toggled.connect(self.refresh)
        self.count.valueChanged.connect(self.refresh)

    def set_position(self, board, children):
        self.children = children
        if self.latest and self.board == board and self.board.move_stack == board.move_stack:
            self.render_lines()
            return
        self.board = board.copy()
        self.refresh()

    def add_suggestion(self, url):
        generation, uci = url.path().split('/')
        if generation == str(self.generation):
            self.add_move.emit(self.board, chess.Move.from_uci(uci))

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh()

    def hideEvent(self, event):
        super().hideEvent(event)
        self.stop()

    def stop(self):
        self.generation += 1
        if self.worker.isRunning():
            self.worker.requests.put((self.generation, None, 0))
        if self.latest:
            self.render_lines()
        else:
            self.results.clear()

    def refresh(self):
        if not self.isVisible() or not self.analyze.isChecked():
            self.stop()
            return
        if self.board.is_game_over():
            self.latest = []
            self.stop()
            self.results.setPlainText(f'Game over · {self.board.result()}')
            return
        self.generation += 1
        self.latest = []
        self.results.setPlainText('Analyzing…')
        if not self.worker.isRunning():
            self.worker.start()
        self.worker.requests.put((self.generation, self.board, self.count.value()))

    def display(self, generation, lines):
        if generation == self.generation and not QApplication.mouseButtons() & Qt.LeftButton:
            self.latest = lines
            self.latest_board = self.board
            self.render_lines()

    def render_lines(self):
        current = self.latest_board == self.board and self.latest_board.move_stack == self.board.move_stack
        html = [] if current else ['<p><b>Last analysis · Previous position</b></p>']
        for move, san, value, depth, moves in self.latest:
            action = ('' if not current or self.children is None else 'In openings' if move in self.children else
                      f'<a style="color:#61decb" href="{self.generation}/{move.uci()}">+ Add {san}</a>')
            html.append(f'<p><b style="color:#61decb">{value}</b>'
                        f' &nbsp; Depth {depth} &nbsp; {action}<br>{moves}</p>')
        scroll = self.results.verticalScrollBar()
        position = scroll.value()
        self.results.setHtml(''.join(html))
        scroll.setValue(position)

    def show_error(self, generation, message):
        if generation == self.generation:
            self.analyze.setChecked(False)
            self.results.setPlainText(f'Stockfish failed. {message}')

    def shutdown(self):
        self.generation += 1
        if self.worker.isRunning():
            self.worker.requests.put((None, None, 0))
            self.worker.wait()
