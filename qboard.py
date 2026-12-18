import traceback
from pathlib import Path

import chess

from PyQt5.QtCore import Qt, QRectF
from PyQt5.QtWidgets import QWidget
from PyQt5.QtGui import QPixmap, QPainter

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
        
        self.board_map = QPixmap(str(ASSET_DIR / 'chess_board.png'))
        self.piece_sheet = QPixmap(str(ASSET_DIR / 'chess_pieces.png'))
        self.sprite_width = self.piece_sheet.width() / 6
        self.sprite_height = self.piece_sheet.height() / 2
            
    def addMousePressListener(self, listener):
        self.mousePressListeners.append(listener)
        
    def addMoveListener(self, listener):
        self.moveListeners.append(listener)
        
    def setBoard(self, board, flipped=False):
        self.board = board
        self.flipped = flipped
        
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
        last_move = self.game.get_last_move()
        
        for s in chess.SQUARES:
            x = piece_size * ((7 - chess.square_file(s)) if flip else chess.square_file(s))
            y = piece_size * (chess.square_rank(s) if flip else (7 - chess.square_rank(s)))
            
            p = board.piece_at(s)
            if p:
                if s == self.from_square and self.mouseMovePos:
                    x = self.mouseMovePos.x() - self.offset_x
                    y = self.mouseMovePos.y() - self.offset_y
                    
            rect = QRectF(x, y, piece_size, piece_size)
            if p:
                column = PIECE_IMAGE_INDEX[p.piece_type]
                row = 0 if p.color == chess.WHITE else 1
                source = QRectF(column * self.sprite_width, row * self.sprite_height,
                                self.sprite_width, self.sprite_height)
                painter.drawPixmap(rect, self.piece_sheet, source)
        
            if last_move and (last_move.from_square == s or last_move.to_square == s):
                painter.drawRect(rect)
                        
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
