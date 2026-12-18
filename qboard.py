import traceback
from pathlib import Path

import chess

from PyQt5.QtCore import Qt, QRectF, QVariantAnimation, QEasingCurve
from PyQt5.QtWidgets import QWidget
from PyQt5.QtGui import QColor, QPixmap, QPainter

ASSET_DIR = Path(__file__).resolve().parent
# Sprite columns are king, queen, bishop, knight, rook, pawn.
PIECE_IMAGE_INDEX = [0, 5, 3, 2, 4, 1, 0]

class QBoard(QWidget):
    def __init__(self, game):
        super().__init__()
        
        self.board = None
        self.flipped = False
        self.from_square = -1
        self.game = game
        self.mousePressListeners = []
        self.moveListeners = []
        self.text = None
        self.pending_moves = []
        self.animation = QVariantAnimation(self)
        self.animation.setDuration(150)
        self.animation.setStartValue(0.0)
        self.animation.setEndValue(1.0)
        self.animation.setEasingCurve(QEasingCurve.InOutQuad)
        self.animation.valueChanged.connect(lambda _: self.update())
        self.animation.finished.connect(self._finish_move)
        
        self.board_map = QPixmap(str(ASSET_DIR / 'chess_board.png'))
        self.piece_sheet = QPixmap(str(ASSET_DIR / 'chess_pieces.png'))
        self.sprite_width = self.piece_sheet.width() / 6
        self.sprite_height = self.piece_sheet.height() / 2
            
    def addMousePressListener(self, listener):
        self.mousePressListeners.append(listener)
        
    def addMoveListener(self, listener):
        self.moveListeners.append(listener)
        
    def setBoard(self, board, flipped=False):
        self._stop_animation()
        self.board = board
        self.flipped = flipped

    def animate_move(self, move):
        # Keep the pre-move pieces until landing, including any captured piece.
        self.pending_moves.append((self.board.copy(stack=False), move))
        if len(self.pending_moves) == 1:
            self.animation.start()

    def _finish_move(self):
        self.pending_moves.pop(0)
        if self.pending_moves:
            self.animation.start()
        self.update()

    def _stop_animation(self):
        self.animation.stop()
        self.pending_moves.clear()
        
    def paintEvent(self, e):
        painter = QPainter()
        painter.begin(self)
        
        board_size = min(self.width(), self.height())
        piece_size = board_size/8
        
        font = painter.font()
        font.setPixelSize(max(1, round(piece_size) - 4))
        painter.setFont(font)

        painter.drawPixmap(0, 0, board_size, board_size, self.board_map)
        if self.board:
            painter.setRenderHint(QPainter.SmoothPixmapTransform)
            self.paint_pieces(painter, self.board, self.flipped, piece_size)
            
        if self.text:
            painter.drawText(board_size//2-65, board_size//2-65, 130, 130, Qt.AlignCenter, self.text)
            
        painter.end()
        
    def paint_pieces(self, painter, board, flip, piece_size):
        def square_rect(square):
            file, rank = chess.square_file(square), chess.square_rank(square)
            x, y = (7 - file, rank) if flip else (file, 7 - rank)
            return QRectF(x * piece_size, y * piece_size, piece_size, piece_size)

        def draw_piece(p, rect):
            column = PIECE_IMAGE_INDEX[p.piece_type]
            row = 0 if p.color == chess.WHITE else 1
            source = QRectF(column * self.sprite_width, row * self.sprite_height,
                            self.sprite_width, self.sprite_height)
            painter.drawPixmap(rect, self.piece_sheet, source)

        move = board.peek() if board.move_stack else None
        slides = []
        if self.pending_moves:
            board, move = self.pending_moves[0]
            slides.append((move.from_square, move.to_square))
            if board.is_castling(move):
                rank = chess.square_rank(move.from_square)
                start, end = (7, 5) if board.is_kingside_castling(move) else (0, 3)
                slides.append((chess.square(start, rank), chess.square(end, rank)))

        if move:
            for square in (move.from_square, move.to_square):
                painter.fillRect(square_rect(square), QColor(255, 211, 45, 145))

        pieces = board.piece_map()
        moving = [(pieces.pop(start), start, end) for start, end in slides]
        for s, p in pieces.items():
            rect = square_rect(s)
            if s == self.from_square and self.mouseMovePos:
                rect.moveTo(self.mouseMovePos.x() - self.offset_x, self.mouseMovePos.y() - self.offset_y)
            draw_piece(p, rect)

        for p, start, end in moving:
            rect = square_rect(start)
            delta = square_rect(end).topLeft() - rect.topLeft()
            rect.translate(delta * self.animation.currentValue())
            draw_piece(p, rect)
        
    def _square_at(self, pos):
        size = min(self.width(), self.height())
        if not (0 <= pos.x() < size and 0 <= pos.y() < size):
            return -1
        column = pos.x() * 8 // size
        row = pos.y() * 8 // size
        if self.flipped:
            return chess.square(7 - column, row)
        return chess.square(column, 7 - row)

    def mousePressEvent(self, e):
        self._stop_animation()
        self.from_square = self._square_at(e.pos()) if self.game.can_move else -1
        if self.from_square >= 0:
            self.mouseMovePos = e.pos()
            piece_size = min(self.width(), self.height()) / 8
            self.offset_x = e.pos().x() % piece_size
            self.offset_y = e.pos().y() % piece_size

            for listener in self.mousePressListeners:
                listener.mousePressed(self.from_square)

        super().mousePressEvent(e)
        self.update()

    def mouseMoveEvent(self, e):
        self.mouseMovePos = e.pos()

        super().mouseMoveEvent(e)
        self.update()

    def mouseReleaseEvent(self, e):
        to_square = self._square_at(e.pos())
        if self.from_square >= 0 and to_square >= 0 and self.from_square != to_square:
            uci_move = chess.Move(self.from_square, to_square).uci()
            try:
                for listener in self.moveListeners:
                    listener.userMoved(uci_move)
            except Exception:
                traceback.print_exc()

        super().mouseReleaseEvent(e)
        self.from_square = -1
        self.update()

    def setText(self, text = None):
        self.text = text
