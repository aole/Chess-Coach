"""Manage personal opening trees independently of the shared book."""
from datetime import datetime
from pathlib import Path
import sqlite3
import time

import chess
from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout,
    QInputDialog, QLabel, QLineEdit, QMessageBox, QPushButton, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget,
)

from analysis_tab import read_pgn_file
from opening_graph import OpeningGraph, MoveButton
from repertoire import Deck, export_lines, key, parse_lines


def button(layout, title, action):
    control = QPushButton(title)
    control.clicked.connect(action)
    layout.addWidget(control)
    return control


def populate(combo, entries, selected):
    combo.blockSignals(True)
    combo.clear()
    for rep, name, white, description in entries:
        combo.addItem(f"{name}  ·  {'White' if white else 'Black'}", rep)
        combo.setItemData(combo.count() - 1, description, Qt.ToolTipRole)
    combo.setCurrentIndex(max(0, combo.findData(selected)))
    combo.blockSignals(False)


def dialog(parent, title):
    box = QDialog(parent)
    box.setWindowTitle(title)
    form = QFormLayout(box)
    buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
    buttons.accepted.connect(box.accept)
    buttons.rejected.connect(box.reject)
    return box, form, buttons


def accuracy(row):
    return f"{row[1]}/{row[0]}  ·  {row[1] / row[0]:.0%}" if row else 'New'


def tint(row):
    if not row:
        return '#afbdd1'
    ratio = row[1] / row[0]
    return '#61decb' if ratio >= .85 else '#ffd36d' if ratio >= .6 else '#ff8585'


class PersonalGraph(OpeningGraph):
    collection_name = 'this repertoire'

    def __init__(self, manager):
        super().__init__()
        self.manager = manager
        self.original = {}
        self.editable = True
        self.save_repertoire.hide()
        self.play.hide()
        self.analyze.hide()
        self.title.setTextFormat(Qt.PlainText)

    def save_lines(self, lines, position):
        self.manager.save(lines, position)

    def refresh(self):
        super().refresh()
        manager = self.manager
        self.title.setText(f"{manager.name}  ·  {len(self.lines)} lines")
        for target in self.view.widget().targets:
            if isinstance(target, MoveButton):
                board = self.board.copy(stack=False)
                if board.turn != manager.white:
                    board.push(target.chess_move)
                row = manager.stats.get(key(board))
                target.name = accuracy(row) if key(board) in manager.deck.questions else 'Unprepared'
                target.label_color = tint(row)
                target.setToolTip(target.name)
                target.update()


class Repertoires(QWidget):
    changed = pyqtSignal()
    train = pyqtSignal(int)
    notice = pyqtSignal(str)

    def __init__(self, library, book_moves=None):
        super().__init__()
        self.library = library
        self.book_moves = book_moves
        layout = QVBoxLayout(self)
        row = QHBoxLayout()
        layout.addLayout(row)
        self.combo = QComboBox()
        self.combo.setMinimumWidth(140)
        row.addWidget(self.combo, 1)
        self.combo.currentIndexChanged.connect(lambda: self.load())
        button(row, 'New', lambda: self.edit())
        self.actions = [
            button(row, 'Edit', lambda: self.edit(self.rep)),
            button(row, 'Delete', self.delete),
            button(row, 'Train', lambda: self.train.emit(self.rep))]
        self.actions[-1].setObjectName('primary')
        self.info = QLabel()
        self.info.setTextFormat(Qt.PlainText)
        self.info.setWordWrap(True)
        layout.addWidget(self.info)
        self.graph = PersonalGraph(self)
        layout.addWidget(self.graph, 1)
        controls = self.graph.controls
        self.gaps = button(controls, 'Gaps', self.find_gaps)
        self.gaps.setToolTip('Find book moves with no prepared reply when the opponent is to move')
        self.graph.position_changed.connect(self.update_gaps)
        self.actions.extend([button(controls, 'Import PGN', self.import_pgn),
                             button(controls, 'Export PGN', self.export_pgn),
                             button(controls, 'Statistics', self.statistics)])
        self.reload()

    def update_gaps(self):
        self.gaps.setEnabled(self.book_moves is not None and self.graph.board.turn != self.white)

    def find_gaps(self):
        board = self.graph.board.copy()
        missing = {}
        for move in self.book_moves(board):
            san = board.san(move)
            board.push(move)
            if key(board) not in self.deck.questions and not board.is_game_over():
                missing[san] = move
            board.pop()
        if not missing:
            QMessageBox.information(self, 'Gaps', 'No unprepared book moves here.')
            return
        san, ok = QInputDialog.getItem(self, 'Gaps', 'Add an opponent move, then drag your response',
                                       sorted(missing), 0, False)
        if ok:
            path = tuple(board.move_stack) + (missing[san],)
            self.save(self.graph.lines | {path}, path)

    @property
    def rep(self):
        return self.combo.currentData()

    def reload(self, selected=None):
        populate(self.combo, self.library.entries(), selected or self.rep)
        self.load()
        self.changed.emit()

    def load(self, position=()):
        rep = self.rep
        for action in self.actions:
            action.setEnabled(rep is not None)
        self.graph.setVisible(rep is not None)
        if rep is None:
            self.info.setText("Create a repertoire, then drag moves here, import PGN or save lines from Openings or Analyze.")
            return
        _, self.name, self.white, description = self.library.entries()[self.combo.currentIndex()]
        lines = self.library.lines(rep)
        self.deck = Deck(lines, self.white)
        self.stats = self.library.stats(rep)
        due = sum(p not in self.stats or self.stats[p][3] <= time.time() for p in self.deck.questions)
        attempts = hits = 0
        for pos in self.deck.questions:
            count, correct = self.stats.get(pos, (0, 0))[:2]
            attempts += count
            hits += correct
        score = accuracy((attempts, hits)) if attempts else 'No attempts'
        self.info.setText(f"{len(self.deck.questions)} positions  ·  {due} due or new  ·  "
                          f"{score}  ·  Drag to add moves. {description}")
        self.graph.setEnabled(True)
        self.graph.flip.blockSignals(True)
        self.graph.flip.setChecked(not self.white)
        self.graph.flip.blockSignals(False)
        self.graph.rebuild(lines, position)

    def save(self, lines, position=()):
        try:
            self.library.save(self.rep, lines)
        except sqlite3.Error as error:
            QMessageBox.warning(self, 'Cannot save repertoire', str(error))
            return
        self.load(position)
        self.changed.emit()
        self.notice.emit(f'Saved to {self.name}')

    def edit(self, rep=None, white=True):
        box, form, buttons = dialog(self, "Edit repertoire" if rep else "New repertoire")
        name, description = QLineEdit(), QLineEdit()
        side = QComboBox()
        side.addItems(['White', 'Black'])
        if rep:
            name.setText(self.name)
            description.setText(self.combo.currentData(Qt.ToolTipRole))
            white = self.white
            side.setEnabled(False)
        side.setCurrentIndex(int(not white))
        form.addRow('Name', name)
        form.addRow('Play as', side)
        form.addRow('Description', description)
        form.addRow(buttons)
        while box.exec_():
            try:
                rep = self.library.edit(rep, name.text(), side.currentIndex() == 0, description.text())
            except sqlite3.IntegrityError:
                QMessageBox.warning(self, "Repertoire", "That name is already in use.")
            except (ValueError, sqlite3.Error) as error:
                QMessageBox.warning(self, 'Repertoire', str(error))
            else:
                self.reload(rep)
                return rep

    def add(self, board, flipped):
        line = tuple(board.move_stack)
        if not line or board.root() != chess.Board():
            return
        box, form, buttons = dialog(self, "Add to repertoire")
        preview = QLabel(chess.Board().variation_san(line))
        preview.setWordWrap(True)
        form.addRow(preview)
        combo = QComboBox()
        populate(combo, self.library.entries(), self.rep)
        combo.addItem('+ Create new repertoire', None)
        form.addRow('Repertoire', combo)
        form.addRow(buttons)
        if not box.exec_():
            return
        rep = combo.currentData() or self.edit(white=not flipped)
        if rep:
            if rep != self.rep:
                self.combo.setCurrentIndex(self.combo.findData(rep))
            self.save(self.graph.lines | {line}, line)

    def delete(self):
        if QMessageBox.question(self, 'Delete repertoire', f'Delete {self.name} and all its training history?',
                                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes:
            try:
                self.library.delete(self.rep)
            except sqlite3.Error as error:
                QMessageBox.warning(self, 'Cannot delete repertoire', str(error))
                return
            self.reload()

    def import_pgn(self):
        path, _ = QFileDialog.getOpenFileName(self, 'Merge PGN into repertoire', '', 'PGN (*.pgn);;All files (*)')
        if path:
            try:
                self.save(self.graph.lines | parse_lines(read_pgn_file(path)))
            except (ValueError, OSError) as error:
                QMessageBox.warning(self, "Cannot import PGN", str(error))

    def export_pgn(self):
        if not self.graph.lines:
            QMessageBox.information(self, 'Export PGN', 'Add moves first.')
            return
        path, _ = QFileDialog.getSaveFileName(self, 'Export repertoire', 'repertoire.pgn', 'PGN (*.pgn)')
        if path:
            try:
                Path(path).write_text(export_lines(self.graph.lines, self.name, self.white), encoding='utf-8')
            except OSError as error:
                QMessageBox.warning(self, 'Cannot export PGN', str(error))

    def statistics(self):
        box = QDialog(self)
        box.setWindowTitle(self.name + ' · Training statistics')
        box.resize(820, 480)
        layout = QVBoxLayout(box)
        table = QTableWidget(len(self.deck.questions), 5)
        table.setHorizontalHeaderLabels(['Position', 'Responses', 'Accuracy', 'Last practiced', 'Due'])
        table.setEditTriggers(table.NoEditTriggers)
        layout.addWidget(table)
        for i, (pos, line) in enumerate(self.deck.questions.items()):
            row = self.stats.get(pos)
            board = chess.Board(pos + ' 0 1')
            answers = ', '.join(sorted(board.san(m) for m in self.deck.moves[pos]))
            dates = [datetime.fromtimestamp(t).strftime('%Y-%m-%d %H:%M') for t in row[2:4]] if row else ['—', 'Now']
            for j, value in enumerate([chess.Board().variation_san(line) or 'Start', answers, accuracy(row), *dates]):
                table.setItem(i, j, QTableWidgetItem(value))
        table.resizeColumnsToContents()
        table.setColumnWidth(0, 250)
        table.setSortingEnabled(True)
        box.exec_()
