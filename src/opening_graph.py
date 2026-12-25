"""Explore the opening book one branching position at a time."""

import json

import chess
from PyQt5.QtCore import QEvent, QIODevice, QSaveFile, Qt, pyqtSignal
from PyQt5.QtGui import QColor, QPainter, QPainterPath, QPen
from PyQt5.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QSizePolicy,
    QMessageBox, QVBoxLayout, QWidget,
)

from qboard import QBoard, bind_move_keys, board_button, legal_board_move
from paths import ASSET_DIR


def encode_lines(lines):
    return sorted(' '.join(move.uci() for move in line) for line in lines)


def decode_lines(lines):
    result = set()
    for line in lines:
        board = chess.Board()
        for move in line.split():
            board.push_uci(move)
        if not board.move_stack:
            raise ValueError('Empty opening line')
        result.add(tuple(board.move_stack))
    return result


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
        painter.setPen(QColor(getattr(self, 'label_color', '#61decb')))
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


class PositionBoard(QWidget):
    def __init__(self, board, graph, parent):
        super().__init__(parent)
        self.preview = QBoard(graph)
        self.preview.setParent(self)
        self.preview.setBoard(board)
        self.preview.addMoveListener(graph)
        self.preview.setAccessibleName('Opening position')

    def resizeEvent(self, event):
        self.preview.setGeometry(self.rect().adjusted(3, 3, -3, -3))

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor('#39465a'))


class BoardGrip(QWidget):
    def __init__(self, canvas):
        super().__init__(canvas)
        self.setFixedSize(20, 20)
        self.setCursor(Qt.SizeBDiagCursor)
        self.setToolTip('Drag to resize the board')
        self.origin = None

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor('#61decb' if self.underMouse() or self.origin is not None
                                else '#afbdd1'))
        painter.drawRoundedRect(self.rect(), 4, 4)
        painter.setPen(QPen(QColor('#192231'), 2))
        for offset in (4, 9):
            painter.drawLine(offset, 5, 15, 16 - offset)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.origin = event.globalPos()
            self.start_size = self.parentWidget().current.width()
            self.update()

    def mouseMoveEvent(self, event):
        if self.origin is not None:
            delta = event.globalPos() - self.origin
            change = max((delta.x(), -delta.y()), key=abs)
            self.parentWidget().resize_board(self.start_size + change)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.origin = None
            self.update()


class BranchCanvas(QWidget):
    """Keep the current move visible while the continuations scroll past."""
    chosen = pyqtSignal(object)
    size_chosen = pyqtSignal(int)

    def __init__(self, graph, branch):
        super().__init__()
        self.board = graph.board.copy()
        self.board_size = graph.board_size
        self.navigation = graph.navigation
        self.current = PositionBoard(self.board, graph, self)
        self.grip = BoardGrip(self)
        layout = QVBoxLayout(self)
        layout.setSpacing(8)
        layout.setAlignment(Qt.AlignVCenter)
        self.targets = []
        for move, child in sorted(branch.children.items(), key=lambda item: -item[1].lines):
            button = MoveButton(self.board, move, child)
            button.setMouseTracking(True)
            button.installEventFilter(self)
            button.clicked.connect(lambda checked, m=move: self.chosen.emit(m))
            layout.addWidget(button)
            self.targets.append(button)
        if not self.targets:
            end = QLabel('End of line')
            layout.addWidget(end)
            self.targets.append(end)

    def eventFilter(self, button, event):
        # A newly laid out row can briefly appear under a stationary pointer.
        if isinstance(button, MoveButton) and event.type() in (QEvent.MouseMove, QEvent.Leave):
            position = self.board
            if event.type() == QEvent.MouseMove:
                if self.current.preview.board is not self.board:
                    return False
                position = self.board.copy(stack=False)
                position.push(button.chess_move)
            self.current.preview.setBoard(position, self.current.preview.flipped)
        return super().eventFilter(button, event)

    def fitted_size(self, requested):
        viewport = self.parentWidget()
        # Leave space for the connectors and continuation labels.
        available_height = viewport.height() - self.navigation.height() - 8 - 16
        return max(70, min(requested, viewport.width() - 300, available_height))

    def resize_board(self, requested):
        self.board_size = self.fitted_size(requested)
        self.size_chosen.emit(self.board_size)
        self.center_node()

    def center_node(self):
        viewport = self.parentWidget()
        self.navigation.adjustSize()
        size = self.fitted_size(self.board_size)
        width = max(size, self.navigation.width())
        if self.current.minimumWidth() != size:
            self.current.setFixedSize(size, size)
        self.layout().setContentsMargins(width + 84, 8, 8, 8)
        top = (viewport.height() - size - 8 - self.navigation.height()) // 2
        self.current.move(8 + (width - size) // 2, top - self.y())
        self.navigation.move(8 + (width - self.navigation.width()) // 2, top + size + 8)
        self.grip.move(self.current.x() + size - 14, self.current.y() - 6)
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
    can_move = True
    book_changed = pyqtSignal()
    practice = pyqtSignal(object, str)
    position_changed = pyqtSignal()

    def __init__(self, board_size=420):
        super().__init__()
        self.board_size = board_size
        self.board = chess.Board()
        self.edits_file = ASSET_DIR / 'opening-edits.json'
        self.editable = False
        self.path = [Branch()]
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 6, 0, 0)
        controls = QHBoxLayout()
        self.controls = controls
        layout.addLayout(controls)
        self.start = board_button('start', 'Start')
        self.back = board_button('previous', 'Back (←)')
        self.future = []
        self.forward = board_button('next', 'Forward (→)')
        self.forward.clicked.connect(lambda: self.advance(self.future[-1]))
        bind_move_keys(self, self.back.click, self.forward.click)
        self.flip = board_button('flip', 'Flip board')
        self.flip.setCheckable(True)
        self.flip.setToolTip('Switch between White’s and Black’s perspectives')
        self.flip.toggled.connect(self.flip_board)
        self.play = QPushButton('Practice line')
        self.save_repertoire = QPushButton('+ Add to repertoire')
        self.analyze = QPushButton('Analyze')
        self.analyze.setToolTip('Open this position in a new Analyze tab with Stockfish on')
        self.remove = QPushButton('Remove line…')
        self.remove.setToolTip('Remove the current move and all its continuations')
        self.remove.clicked.connect(self.remove_line)
        self.play.setObjectName('primary')
        self.start.clicked.connect(self.reset)
        self.back.clicked.connect(self.go_back)
        self.play.clicked.connect(self.practice_line)
        controls.addStretch()
        controls.addWidget(self.remove)
        controls.addWidget(self.analyze)
        controls.addWidget(self.save_repertoire)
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
        # Keep the controls in the viewport when the branch canvas is replaced.
        self.navigation = QWidget(self.view.viewport())
        navigation = QHBoxLayout(self.navigation)
        navigation.setContentsMargins(0, 0, 0, 0)
        for button in (self.start, self.back, self.forward, self.flip):
            navigation.addWidget(button)
        self.navigation.hide()
        self.setEnabled(False)
        self.title.setText('Loading openings…')

    def set_book(self, openings):
        self.original = openings
        lines = set(openings)
        try:
            if self.edits_file.exists():
                edits = json.loads(self.edits_file.read_text(encoding='utf-8'))
                lines = (lines - decode_lines(edits['removed'])) | decode_lines(edits['added'])
            self.editable = True
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
            self.editable = False
            QMessageBox.warning(self, 'Opening edits', f'Editing disabled. Cannot read {self.edits_file}: {error}')
        self.rebuild(lines, ())
        self.setEnabled(True)

    def rebuild(self, lines, position):
        self.lines = lines
        root = Branch()
        for moves, name in self.original.items():
            if moves in lines:
                root.add(moves, name)
        for moves in sorted(lines - self.original.keys(), key=lambda line: tuple(m.uci() for m in line)):
            root.add(moves, 'Custom line')
        self.board.reset()
        self.future.clear()
        self.path = [root]
        for move in position:
            self.path.append(self.path[-1].children[move])
            self.board.push(move)
        self.refresh()
        self.book_changed.emit()

    def save_lines(self, lines, position):
        edits = {'added': encode_lines(lines - self.original.keys()),
                 'removed': encode_lines(self.original.keys() - lines)}
        data = json.dumps(edits, indent=2).encode('utf-8')
        file = QSaveFile(str(self.edits_file))
        if not file.open(QIODevice.WriteOnly) or file.write(data) != len(data) or not file.commit():
            QMessageBox.warning(self, 'Cannot save openings', file.errorString())
            return
        self.rebuild(lines, position)

    def continuations(self, board):
        if not self.editable or board.root() != chess.Board():
            return None
        node = self.path[0]
        for move in board.move_stack:
            node = node.children.get(move)
            if node is None:
                return {}
        return node.children

    def add_move(self, board, move):
        children = self.continuations(board)
        if children is None or move in children or move not in board.legal_moves:
            return
        line = tuple(board.move_stack) + (move,)
        self.save_lines(self.lines | {line}, tuple(self.board.move_stack))

    def remove_line(self):
        position = tuple(self.board.move_stack)
        if not self.editable or not position:
            return
        remaining = {line for line in self.lines if line[:len(position)] != position}
        count = len(self.lines) - len(remaining)
        prompt = (f'Remove {self.line.text()} and all its continuations?\n\n'
                  f'Opening lines affected: {count:,}')
        if QMessageBox.question(self, 'Remove line', prompt, QMessageBox.Yes | QMessageBox.No,
                                QMessageBox.No) != QMessageBox.Yes:
            return
        parent = position[:-1]
        if parent and not any(line[:len(parent)] == parent for line in remaining):
            remaining.add(parent)
        self.save_lines(remaining, parent)

    def reset(self):
        self.future.extend(reversed(self.board.move_stack))
        self.board.reset()
        self.path = self.path[:1]
        self.refresh()

    def go_back(self):
        self.future.append(self.board.pop())
        self.path.pop()
        self.refresh()

    def userMoved(self, uci_move):
        move = legal_board_move(self, self.board, uci_move)
        if move is None:
            return
        if move in self.path[-1].children:
            self.advance(move)
        elif self.editable:
            prompt = f'{move_label(self.board, move)} is outside {self.collection_name}. Add it and play it?'
            if QMessageBox.question(self, 'Add opening move', prompt, QMessageBox.Yes | QMessageBox.No,
                                    QMessageBox.No) == QMessageBox.Yes:
                line = tuple(self.board.move_stack) + (move,)
                self.save_lines(self.lines | {line}, line)

    def advance(self, move):
        if self.future and self.future[-1] == move:
            self.future.pop()
        else:
            self.future.clear()
        self.path.append(self.path[-1].children[move])
        self.board.push(move)
        self.refresh()

    collection_name = 'the opening book'

    def flip_board(self, flipped):
        preview = self.view.widget().current.preview
        preview.flipped = flipped
        preview.update()

    def practice_line(self):
        self.practice.emit(tuple(self.board.move_stack), self.title.text())

    def remember_board_size(self, size):
        self.board_size = size

    def refresh(self):
        self.forward.setEnabled(bool(self.future))
        branch = self.path[-1]
        self.remove.setEnabled(self.editable and bool(self.board.move_stack))
        for button in (self.start, self.back, self.play, self.save_repertoire):
            button.setEnabled(bool(self.board.move_stack))
        self.title.setText(branch.name or ('Opening variation' if self.board.move_stack
                                           else f'Openings · {branch.lines:,}'))
        self.line.setText(self.board.root().variation_san(self.board.move_stack)
                          or 'Drag a piece to play, or hover over a move to preview it and click to play.')
        old = self.view.takeWidget()
        if old:
            old.deleteLater()
        canvas = BranchCanvas(self, branch)
        canvas.size_chosen.connect(self.remember_board_size)
        canvas.chosen.connect(self.advance)
        self.view.setWidget(canvas)
        self.navigation.show()
        self.navigation.raise_()
        self.flip_board(self.flip.isChecked())
        canvas.center_node()
        self.position_changed.emit()
