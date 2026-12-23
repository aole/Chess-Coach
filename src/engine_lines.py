"""Continuous Stockfish analysis for the selected opening branch."""

from queue import Empty, Queue

import chess
import chess.engine
from PyQt5.QtCore import QThread, pyqtSignal
from PyQt5.QtWidgets import (
    QCheckBox, QHBoxLayout, QLabel, QSpinBox, QTextBrowser, QVBoxLayout, QWidget,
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
        lines.append(f'<p><b style="color:#61decb">{value}</b>'
                     f' &nbsp; Depth {info["depth"]}<br>{moves}</p>')
    return ''.join(lines)


class OpeningEngine(QThread):
    updated = pyqtSignal(int, str)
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
                        previous = ''
                    else:
                        # Consume queued updates, then render one snapshot for all ranks.
                        while not search.would_block():
                            if search.next() is None:
                                break
                        html = format_lines(board, search.multipv)
                        if html and html != previous:
                            self.updated.emit(generation, html)
                            previous = html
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
    def __init__(self):
        super().__init__()
        self.board = chess.Board()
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
        self.results.setToolTip('Positive scores favor White. # indicates mate.')
        self.results.setPlaceholderText('Enable analysis to see Stockfish continuations.')
        layout.addWidget(self.results)
        self.analyze.toggled.connect(self.refresh)
        self.count.valueChanged.connect(self.refresh)

    def set_position(self, board):
        self.board = board.copy()
        self.refresh()

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh()

    def hideEvent(self, event):
        super().hideEvent(event)
        self.stop()

    def stop(self):
        self.generation += 1
        self.results.clear()
        if self.worker.isRunning():
            self.worker.requests.put((self.generation, None, 0))

    def refresh(self):
        if not self.isVisible() or not self.analyze.isChecked():
            self.stop()
            return
        if self.board.is_game_over():
            self.stop()
            self.results.setPlainText(f'Game over · {self.board.result()}')
            return
        self.generation += 1
        self.results.setPlainText('Analyzing…')
        if not self.worker.isRunning():
            self.worker.start()
        self.worker.requests.put((self.generation, self.board, self.count.value()))

    def display(self, generation, html):
        if generation == self.generation:
            scroll = self.results.verticalScrollBar()
            position = scroll.value()
            self.results.setHtml(html)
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
