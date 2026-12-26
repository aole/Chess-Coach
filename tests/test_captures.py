import os
from pathlib import Path
import sys
import unittest
from unittest.mock import MagicMock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import chess
from PyQt5.QtWidgets import QApplication
from qboard import QBoard, captured_counts, material_balance


class CaptureTests(unittest.TestCase):
    def test_material_balance(self):
        board = chess.Board()
        self.assertEqual(material_balance(board), 0)
        for move in "e4 e5 Nf3 Nc6 Nxe5".split():
            board.push_san(move)
        self.assertEqual(material_balance(board), 1)
        board.push_san("Nxe5")
        self.assertEqual(material_balance(board), -2)
        board = chess.Board("4k3/P7/8/8/8/8/8/4K3 w - - 0 1")
        board.push_san("a8=Q")
        self.assertEqual(material_balance(board), 9)

    def test_en_passant_and_rewind(self):
        board = chess.Board()
        for move in "e4 a6 e5 d5 exd6 cxd6".split():
            board.push_san(move)
        counts = captured_counts(board)
        for color in chess.COLORS:
            self.assertEqual(counts[color][chess.PAWN], 1)
        board.pop()
        self.assertEqual(captured_counts(board)[chess.WHITE][chess.PAWN], 0)
        board.pop()
        self.assertEqual(captured_counts(board)[chess.BLACK][chess.PAWN], 0)

    def test_promotion_and_capture_of_promoted_piece(self):
        board = chess.Board()
        for move in "a4 h5 a5 h4 a6 h3 axb7 hxg2 bxa8=Q gxh1=Q".split():
            board.push_san(move)
        for pieces in captured_counts(board).values():
            self.assertEqual(pieces[chess.PAWN], 1)
            self.assertEqual(pieces[chess.ROOK], 1)
            self.assertEqual(pieces[chess.QUEEN], 0)
        board.push_san("Qxh1")
        self.assertEqual(captured_counts(board)[chess.BLACK][chess.QUEEN], 1)

    def test_fixed_borders_and_animation(self):
        app = QApplication.instance() or QApplication([])
        widget = QBoard(None)
        widget.resize(460, 460)
        board = chess.Board()
        widget.setBoard(board)
        _, _, border, size = widget._board_geometry()

        def scores():
            # Some headless Qt platforms have no fonts to rasterize.
            painter = MagicMock()
            painter.fontMetrics.return_value.horizontalAdvance.return_value = 12
            widget.paint_captures(painter, board, border, size)
            return [(call.args[2], call.args[0].y() < 0)
                    for call in painter.drawText.call_args_list if call.args[2].startswith("+")]

        def borders():
            image = widget.grab().toImage()
            return (image.copy(border, 0, size, border),
                    image.copy(border + size, border, border, size))

        empty = borders()
        board.push_san("e4")
        board.push_san("d5")
        move = board.parse_san("exd5")
        widget.animate_move(move)
        board.push(move)
        self.assertEqual(borders(), empty)
        widget.setBoard(board)
        top, right = borders()
        self.assertEqual(scores(), [("+1", True)])
        self.assertNotEqual(top, empty[0])
        self.assertEqual(right, empty[1])
        board.push_san("Qxd5")
        widget.flip()
        flipped = borders()
        # The black pawn icon remains, but White's +1 disappears after recapture.
        self.assertEqual(scores(), [])
        self.assertNotEqual(flipped[0], empty[0])
        self.assertNotEqual(flipped[1], right)
        widget.flip()
        self.assertEqual(borders(), flipped)
        board.remove_piece_at(chess.B1)
        self.assertEqual(scores(), [("+3", False)])
