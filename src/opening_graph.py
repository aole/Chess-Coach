"""Explore the opening book one branching position at a time."""

import chess
from PyQt5.QtCore import QEvent, Qt, pyqtSignal
from PyQt5.QtGui import QColor, QPainter, QPainterPath, QPen
from PyQt5.QtWidgets import (
    QAbstractButton, QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QSizePolicy,
    QVBoxLayout, QWidget,
)

from qboard import QBoard


class Branch:
    def __init__(self):
        self.children = {}
        self.name = ''
        self.lines = 0

    def add(self, moves, name):
        node = self
        node.lines += 1
        for move in moves:
            node = node.children.setdefault(move, Branch())
            node.lines += 1
        node.name = name


def move_label(board, move):
    dots = '.' if board.turn else '...'
    return f'{board.fullmove_number}{dots} {board.san(move)}'


class MoveButton(QPushButton):
    def __init__(self, board, move, branch):
        super().__init__()
        self.setCursor(Qt.PointingHandCursor)
        self.setMinimumHeight(self.fontMetrics().height() + 22)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.chess_move = move
        self.label = move_label(board, move)
        self.name = branch.name
        self.count = f'{branch.lines:,}'
        self.setAccessibleName(f'{self.label} {self.name} {self.count}')
        self.setToolTip(self.name)

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        rect = self.rect().adjusted(14, 0, -14, 0)
        font = painter.font()
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(QColor('#61decb'))
        painter.drawText(rect, Qt.AlignLeft | Qt.AlignVCenter, self.label)
        rect.setLeft(rect.left() + painter.fontMetrics().horizontalAdvance(self.label) + 14)
        font.setBold(False)
        painter.setFont(font)
        painter.setPen(QColor('#afbdd1'))
        painter.drawText(rect, Qt.AlignRight | Qt.AlignVCenter, self.count)
        metrics = painter.fontMetrics()
        rect.setRight(rect.right() - metrics.horizontalAdvance(self.count) - 12)
        painter.setPen(self.palette().buttonText().color())
        painter.drawText(rect, Qt.AlignLeft | Qt.AlignVCenter,
                         metrics.elidedText(self.name, Qt.ElideRight, max(0, rect.width())))


class PositionThumbnail(QAbstractButton):
    def __init__(self, board, parent):
        super().__init__(parent)
        self.preview = QBoard(None)
        self.preview.setParent(self)
        self.preview.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.preview.setBoard(board)
        self.setEnabled(bool(board.move_stack))
        self.setAccessibleName('Current position. Go back one move' if self.isEnabled()
                               else 'Starting position')
        if self.isEnabled():
            self.setCursor(Qt.PointingHandCursor)
            self.setToolTip('Go back one move')

    def resizeEvent(self, event):
        self.preview.setGeometry(self.rect().adjusted(3, 3, -3, -3))

    def paintEvent(self, event):
        active = self.isEnabled() and (self.underMouse() or self.hasFocus())
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor('#61decb' if active else '#39465a'))


class BranchCanvas(QWidget):
    """Keep the current move visible while the continuations scroll past."""
    chosen = pyqtSignal(object)

    def __init__(self, board, branch):
        super().__init__()
        self.board = board.copy()
        self.current = PositionThumbnail(self.board, self)
        layout = QVBoxLayout(self)
        layout.setSpacing(8)
        layout.setAlignment(Qt.AlignVCenter)
        self.targets = []
        for move, child in sorted(branch.children.items(), key=lambda item: -item[1].lines):
            button = MoveButton(board, move, child)
            button.installEventFilter(self)
            button.clicked.connect(lambda checked, m=move: self.chosen.emit(m))
            layout.addWidget(button)
            self.targets.append(button)
        if not self.targets:
            end = QLabel('End of line')
            layout.addWidget(end)
            self.targets.append(end)

    def eventFilter(self, button, event):
        if isinstance(button, MoveButton) and event.type() in (QEvent.Enter, QEvent.Leave):
            position = self.board
            if event.type() == QEvent.Enter:
                position = self.board.copy(stack=False)
                position.push(button.chess_move)
            self.current.preview.setBoard(position, self.current.preview.flipped)
            self.current.preview.update()
        return super().eventFilter(button, event)

    def center_node(self):
        viewport = self.parentWidget()
        size = max(64, min(208, viewport.width() // 3, viewport.height() - 22) // 8 * 8) + 6
        if self.current.width() != size:
            self.current.setFixedSize(size, size)
            self.layout().setContentsMargins(size + 84, 8, 8, 8)
        self.current.move(8, (viewport.height() - self.current.height()) // 2 - self.y())
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(QColor('#498b89'), 2))
        origin = self.current.geometry()
        x, y = origin.right(), origin.center().y()
        for target in self.targets:
            rect = target.geometry()
            path = QPainterPath()
            path.moveTo(x, y)
            path.cubicTo(x + 42, y, rect.left() - 42, rect.center().y(),
                         rect.left(), rect.center().y())
            painter.drawPath(path)


class BranchView(QScrollArea):
    def scrollContentsBy(self, dx, dy):
        super().scrollContentsBy(dx, dy)
        if self.widget():
            self.widget().center_node()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.widget():
            self.widget().center_node()


class OpeningGraph(QWidget):
    practice = pyqtSignal(object, str)
    position_changed = pyqtSignal(object)

    def __init__(self):
        super().__init__()
        self.board = chess.Board()
        self.path = [Branch()]
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 6, 0, 0)
        controls = QHBoxLayout()
        layout.addLayout(controls)
        self.start = QPushButton('Start')
        self.back = QPushButton('Back')
        self.flip = QPushButton('Flip')
        self.flip.setCheckable(True)
        self.flip.setToolTip('Switch between White’s and Black’s perspectives')
        self.flip.toggled.connect(self.flip_board)
        self.play = QPushButton('Practice line')
        self.play.setObjectName('primary')
        self.start.clicked.connect(self.reset)
        self.back.clicked.connect(self.go_back)
        self.play.clicked.connect(self.practice_line)
        controls.addWidget(self.start)
        controls.addWidget(self.back)
        controls.addWidget(self.flip)
        controls.addStretch()
        controls.addWidget(self.play)
        self.title = QLabel()
        self.title.setProperty('heading', True)
        self.line = QLabel()
        for label in (self.title, self.line):
            label.setWordWrap(True)
            layout.addWidget(label)
        self.view = BranchView()
        self.view.setFrameShape(QFrame.NoFrame)
        self.view.setWidgetResizable(True)
        layout.addWidget(self.view, 1)
        self.setEnabled(False)
        self.title.setText('Loading openings…')

    def set_book(self, openings):
        root = Branch()
        for moves, name in openings.items():
            root.add(moves, name)
        self.path = [root]
        self.setEnabled(True)
        self.reset()

    def reset(self):
        self.board.reset()
        self.path = self.path[:1]
        self.refresh()

    def go_back(self):
        self.board.pop()
        self.path.pop()
        self.refresh()

    def advance(self, move):
        self.path.append(self.path[-1].children[move])
        self.board.push(move)
        self.refresh()

    def flip_board(self, flipped):
        preview = self.view.widget().current.preview
        preview.flipped = flipped
        preview.update()

    def practice_line(self):
        self.practice.emit(tuple(self.board.move_stack), self.title.text())

    def refresh(self):
        branch = self.path[-1]
        for button in (self.start, self.back, self.play):
            button.setEnabled(bool(self.board.move_stack))
        self.title.setText(branch.name or ('Opening variation' if self.board.move_stack
                                           else f'Openings · {branch.lines:,}'))
        self.line.setText(self.board.root().variation_san(self.board.move_stack)
                          or 'Hover to preview a move. Click to explore its replies.')
        old = self.view.takeWidget()
        if old:
            old.deleteLater()
        canvas = BranchCanvas(self.board, branch)
        canvas.chosen.connect(self.advance)
        canvas.current.clicked.connect(self.go_back)
        self.view.setWidget(canvas)
        self.flip_board(self.flip.isChecked())
        canvas.center_node()
        self.position_changed.emit(self.board)
