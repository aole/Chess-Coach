"""Interactive repertoire practice. The live board stays separate from history previews."""
import random
import sqlite3

import chess
from PyQt5.QtCore import QTimer, pyqtSignal
from PyQt5.QtWidgets import QComboBox, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from qboard import QBoard, bind_move_keys, board_button, legal_board_move
from repertoire import Deck, key
from repertoire_tab import button, populate


class Training(QWidget):
    analyze = pyqtSignal(object, bool)
    saved = pyqtSignal(int)
    position_changed = pyqtSignal()
    drills = ('Random positions', 'Weakest moves', 'Spaced repetition')

    def __init__(self, library, book_moves):
        super().__init__()
        self.library = library
        self.book_moves = book_moves
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.exercise)
        self.active = self.can_move = self.gap = False
        self.board = chess.Board()
        layout = QVBoxLayout(self)
        controls = QHBoxLayout()
        layout.addLayout(controls)
        self.combo = QComboBox()
        controls.addWidget(self.combo, 1)
        self.mode = QComboBox()
        self.mode.addItems(['Random lines', *self.drills, 'Complete repertoire', 'Survival'])
        self.mode.setToolTip('Choose a training mode')
        controls.addWidget(self.mode)
        self.source = QComboBox()
        self.source.addItems(['Repertoire only', 'Entire opening book', 'Mixed · 10% outside'])
        self.source.setToolTip('Opponent moves for Random lines and Survival')
        controls.addWidget(self.source)
        self.start = button(controls, 'Start training', self.toggle)
        self.start.setObjectName('primary')
        self.combo.currentIndexChanged.connect(self.configure)
        self.mode.currentIndexChanged.connect(self.configure)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setProperty('heading', True)
        layout.addWidget(self.status)
        self.view = QBoard(self)
        self.view.addMoveListener(self)
        self.view.setMinimumSize(240, 240)
        layout.addWidget(self.view, 1)
        self.line = QLabel()
        self.line.setWordWrap(True)
        layout.addWidget(self.line)
        nav = QHBoxLayout()
        layout.addLayout(nav)
        self.score = QLabel()
        nav.addWidget(self.score, 1)
        self.nav = []
        for icon, title, step in [('start', 'Start', -100000), ('previous', 'Previous', -1),
                                  ('next', 'Next', 1), ('end', 'End', 100000)]:
            control = board_button(icon, title)
            control.clicked.connect(lambda checked, delta=step: self.seek(delta))
            nav.addWidget(control)
            self.nav.append(control)
        flip = board_button('flip', 'Flip board')
        flip.clicked.connect(self.view.flip)
        nav.insertWidget(nav.count()-1, flip)
        bind_move_keys(self, self.nav[1].click, self.nav[2].click)
        actions = QHBoxLayout()
        layout.addLayout(actions)
        self.hint = button(actions, 'Hint', lambda: self.help_move(False))
        self.reveal = button(actions, 'Reveal', lambda: self.help_move(True))
        self.retry = button(actions, 'Retry', self.retry_move)
        self.skip = button(actions, 'Skip', self.skip_question)
        self.inspect = button(actions, 'Analyze position', lambda: self.analyze.emit(
            self.view.board.copy(), self.view.flipped))
        self.add = button(actions, 'Add response', self.add_response)
        self.suggestions = QLabel()
        self.suggestions.setWordWrap(True)
        layout.addWidget(self.suggestions)
        self.reload()

    @property
    def rep(self):
        return self.combo.currentData()

    def reload(self, selected=None):
        entries = self.library.entries()
        before = self.rep
        populate(self.combo, entries, selected or before)
        if self.active and before == self.rep:
            lines = self.library.lines(before)
            if lines == self.lines:
                return
            if self.gap:
                self.lines = lines
                self.deck = Deck(lines, self.white)
                if key(self.board) in self.deck.questions:
                    self.gap = False
                    self.show_position('Response saved. Your move.')
                return
        self.configure()

    def configure(self):
        self.white = bool(self.library.entries()[self.combo.currentIndex()][2]) if self.rep else True
        self.board.reset()
        self.view.setBoard(self.board, not self.white)
        self.score.clear()
        self.finish('Select a mode and start training.' if self.rep else 'Create a repertoire first.')
        self.start.setEnabled(bool(self.rep))

    def finish(self, message):
        self.timer.stop()
        self.view.hint_square = None
        self.active = self.gap = self.waiting = False
        self.combo.setEnabled(True)
        self.mode.setEnabled(True)
        self.source.setEnabled(self.mode.currentText() in ('Random lines', 'Survival'))
        self.start.setText('Start training')
        self.show_position(message)

    def toggle(self):
        if self.active:
            self.finish('Training stopped.')
            return
        self.lines = self.library.lines(self.rep)
        self.deck = Deck(self.lines, self.white)
        if not self.deck.questions:
            self.finish('Add at least one move for your side in Repertoires.')
            return
        self.kind = self.mode.currentText()
        self.queue = [(line, 0) for line in self.deck.paths]
        random.shuffle(self.queue)
        self.previous = None
        self.total = self.hits = self.streak = 0
        self.active = True
        self.view.flipped = not self.white
        for item in (self.combo, self.mode, self.source):
            item.setEnabled(False)
        self.start.setText('Stop')
        self.exercise()

    def exercise(self):
        self.timer.stop()
        self.suggestions.clear()
        self.waiting = self.gap = False
        self.target = None
        self.board.reset()
        self.view.setBoard(self.board, self.view.flipped)
        if self.kind in self.drills:
            pos = self.deck.question(self.kind, self.library.stats(self.rep), self.previous)
            if pos is None:
                self.finish('All reviews complete. No positions due.')
                return
            self.previous = pos
            for move in self.deck.questions[pos]:
                self.board.push(move)
        elif self.kind == 'Complete repertoire':
            if not self.queue:
                self.finish('Repertoire complete.')
                return
            self.target, offset = self.queue.pop()
            for move in self.target[:offset]:
                self.board.push(move)
        self.advance()

    def advance(self):
        self.graded = False
        self.view.hint_square = None
        if self.board.is_game_over() or self.board.is_repetition(3):
            self.complete()
            return
        if self.board.turn != self.white:
            source = self.source.currentText() if self.kind != 'Complete repertoire' else 'Repertoire only'
            book = self.book_moves(self.board) if source != 'Repertoire only' else set()
            move = self.deck.opponent(self.board, source, book, self.target)
            if move is None:
                self.complete()
                return
            self.view.animate_move(move)
            self.board.push(move)
        if self.board.is_game_over() or self.board.is_repetition(3):
            self.complete()
        elif key(self.board) not in self.deck.questions:
            self.adding = False
            self.gap = True
            self.show_position('Unprepared position. Analyze, add a response or skip.')
        else:
            self.show_position('Your move')

    def complete(self):
        self.waiting = True
        self.show_position('Exercise complete')
        if self.isVisible():
            self.timer.start(900)

    def hideEvent(self, event):
        self.timer.stop()
        super().hideEvent(event)

    def showEvent(self, event):
        super().showEvent(event)
        if self.waiting and self.view.board is self.board:
            self.timer.start(900)

    def show_position(self, message):
        self.message = message
        if self.view.board is not self.board:
            self.view.setBoard(self.board, self.view.flipped)
        self.view.update()
        self.refresh()

    def refresh(self):
        board = self.view.board
        live = board is self.board
        self.status.setText(self.message if live else 'Reviewing moves. Return to End to resume.')
        self.line.setText(chess.Board().variation_san(board.move_stack))
        self.can_move = live and self.active and not self.waiting and (not self.gap or self.adding)
        for control in (self.hint, self.reveal, self.retry):
            control.setEnabled(self.can_move and not self.gap)
        self.skip.setEnabled(self.active and live and not self.waiting)
        self.add.setVisible(self.gap)
        self.suggestions.setVisible(self.gap and live)
        self.add.setEnabled(live and not self.can_move)
        self.inspect.setVisible(self.gap or not self.active)
        self.inspect.setEnabled(bool(board.move_stack))
        for i, control in enumerate(self.nav):
            control.setEnabled(bool(board.move_stack) if i < 2 else not live)
        if self.active or self.score.text():
            percent = f'{self.hits / self.total:.0%}' if self.total else '—'
            self.score.setText(f'{self.hits}/{self.total} correct   ·   {percent}   ·   Streak {self.streak}')
        self.position_changed.emit()

    def seek(self, delta):
        self.timer.stop()
        index = max(0, len(self.view.board.move_stack) + delta)
        board = self.board
        if index < len(board.move_stack):
            board = self.board.copy()
            while len(board.move_stack) > index:
                board.pop()
        elif self.waiting:
            self.timer.start(900)
        self.view.hint_square = None
        self.view.setBoard(board, self.view.flipped)
        self.refresh()

    def grade(self, correct):
        if self.graded:
            return True
        try:
            self.library.record(self.rep, key(self.board), correct)
        except sqlite3.Error as error:
            self.finish(f'Cannot save progress. {error}')
            return False
        self.graded = True
        self.total += 1
        self.hits += correct
        self.streak = self.streak + 1 if correct else 0
        if not correct and self.kind == 'Survival':
            self.finish(f'Survival over. Expected {self.answers()}.')
            return False
        return True

    def answers(self):
        return ', '.join(sorted(self.board.san(m) for m in self.deck.moves[key(self.board)]))

    def help_move(self, reveal):
        if self.grade(False):
            move = next(iter(self.deck.moves[key(self.board)]))
            self.view.hint_square = move.from_square
            self.show_position('Play ' + self.answers() if reveal else 'Move the highlighted piece.')

    def retry_move(self):
        self.view.hint_square = None
        self.show_position('Try again.')

    def skip_question(self):
        if self.gap or self.grade(False):
            if self.target:
                self.queue.insert(0, (self.target, len(self.board.move_stack)))
            self.exercise()

    def add_response(self):
        self.adding = True
        moves = sorted(self.board.san(m) for m in self.book_moves(self.board))
        self.suggestions.setText('Book replies  ·  ' + ', '.join(moves) if moves else 'No book replies available.')
        self.show_position('Play the response to save it in your repertoire.')

    def userMoved(self, uci_move):
        if not self.can_move:
            return
        move = legal_board_move(self, self.board, uci_move)
        if move is None:
            return
        if self.gap:
            line = tuple(self.board.move_stack) + (move,)
            try:
                self.lines = self.library.save(self.rep, self.library.lines(self.rep) | {line})
            except sqlite3.Error as error:
                self.show_position(f'Cannot save response. {error}')
                return
            self.board.push(move)
            self.deck = Deck(self.lines, self.white)
            self.gap = False
            self.saved.emit(self.rep)
            self.complete()
            return
        correct = move in self.deck.moves[key(self.board)]
        if not self.grade(correct):
            return
        if not correct:
            reason = 'Book move outside your repertoire' if move in self.book_moves(self.board) else 'Incorrect'
            self.show_position(f'{self.board.san(move)} · {reason}. Try again.')
            return
        self.view.hint_square = None
        self.board.push(move)
        if self.target and move != self.target[len(self.board.move_stack) - 1]:
            # Accept alternate answers. Resume the missed branch beyond this choice later.
            if len(self.board.move_stack) < len(self.target):
                self.queue.insert(0, (self.target, len(self.board.move_stack)))
            self.complete()
        elif self.kind in self.drills or self.target and len(self.board.move_stack) == len(self.target):
            self.complete()
        else:
            self.advance()
