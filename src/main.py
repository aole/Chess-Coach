"""
Requires python-chess

"""

import traceback
import sys
import os
import random
import io
import re
import unicodedata
from pathlib import Path
from time import monotonic
from difflib import get_close_matches

from threading import Thread
from _thread import *
from paths import ASSET_DIR
from opening_graph import OpeningGraph
from repertoire import Library
from repertoire_tab import Repertoires
from training import Training
from engine_lines import EngineLines
from qboard import QBoard, SideButton, bind_move_keys, board_button
from theme import apply_dark_theme
from analysis_tab import AnalysisTab, parse_game, read_pgn_file
from chess_com import ChessComTab

from client import Client
from server import Server

import chess
import chess.engine
import chess.pgn
import chess.polyglot
import chess.svg

#import chess.uci
from PyQt5.QtCore import Qt, QTime, QTimer, QRectF, QSize, QSettings, QByteArray, pyqtSignal
from PyQt5.QtGui import QPixmap, QPainter, QImage, QIcon
from PyQt5.QtWidgets import QMessageBox, QPushButton, QComboBox
from PyQt5.QtWidgets import QApplication, QWidget, QAction, QMainWindow, QVBoxLayout, QHBoxLayout
from PyQt5.QtWidgets import QTabWidget, QFileDialog, QListWidget, QListWidgetItem, QLabel, QInputDialog, QLineEdit

class TabEmpty(QWidget):
    def __init__(self, parent, caption):
        super().__init__(parent)
        
        self.parent = parent
        
        self.layout = QVBoxLayout()
        self.setLayout(self.layout)
        
        if caption==None:
            caption = 'Empty Tab'
        self.label_caption = QLabel(caption)
        self.label_caption.setProperty("heading", True)
        self.layout.addWidget(self.label_caption)

    def closing(self):
        pass
        
class TabGame(TabEmpty):
    def __init__(self, parent, caption):
        super().__init__(parent, caption)
        
        self.can_move = True
        
        self.boardWidget = QBoard(self)
        self.layout.addWidget(self.boardWidget, 1)
    
class TabServer(TabEmpty):
    def __init__(self, parent, caption):
        super().__init__(parent, caption)
        
        self.list = QListWidget()
        self.layout.addWidget(self.list)
        
        self.client = None
        self.server = None
        
    def addUser(self, username):
        self.list.addItem(QListWidgetItem(username))
    
    def clearUsers(self):
        self.list.clear()
        
    def closing(self):
        if self.client:
            self.client.stop()
            self.client = None
        if self.server:
            self.server.stop()
            self.server = None
            
class CoordLearn(TabGame):
    def __init__(self, parent, caption, gametype, color):
        super().__init__(parent, caption)
        
        self.gametype = gametype
        self.color = color
        
        self.boardWidget.addMousePressListener(self)
        self.boardWidget.setBoard(chess.Board())
        self.boardWidget.flipped = color==1
        
        self.parent.add_message('**** Click anywhere on the board to start.')
        
        self.timer = QTime()
        self.timerStarted = False

    def mousePressed(self, square):
        if not self.timerStarted:
            self.timer.start()
            self.timerStarted = True
            
            self.score = 0
        
            self.rand8 = random.randrange(8)
            self.rand64 = random.randrange(64)
            
            if self.color == 2:
                self.boardWidget.flipped = random.randrange(2)
        else:
            if self.gametype == 0:
                if self.rand8 == square >> 3:
                    self.score += 1
                    self.rand8 = random.randrange(8)
                    if self.color == 2:
                        self.boardWidget.flipped = random.randrange(2)
                else:
                    self.parent.add_message('X: ' + chess.RANK_NAMES[square >> 3])
                    
            elif self.gametype == 1:
                if self.rand8 == square & 7:
                    self.score += 1
                    self.rand8 = random.randrange(8)
                    if self.color == 2:
                        self.boardWidget.flipped = random.randrange(2)
                else:
                    self.parent.add_message('X: ' + chess.FILE_NAMES[square & 7])
                    
            elif self.gametype == 2:
                if chess.SQUARES[self.rand64] == square:
                    self.score += 1
                    self.rand64 = random.randrange(64)
                    if self.color == 2:
                        self.boardWidget.flipped = random.randrange(2)
                else:
                    self.parent.add_message('X: ' + chess.SQUARE_NAMES[square])
            
        self.parent.add_message('Score: ' + str(self.score))
            
        if self.gametype == 0: # RANK
            self.parent.add_message('**** Find Rank: ' + chess.RANK_NAMES[self.rand8])
            self.boardWidget.setText(chess.RANK_NAMES[self.rand8])
        elif self.gametype == 1: # File
            self.parent.add_message('**** Find File: ' + chess.FILE_NAMES[self.rand8])
            self.boardWidget.setText(chess.FILE_NAMES[self.rand8])
        elif self.gametype == 2: # Square
            self.parent.add_message('**** Find Square: ' + chess.SQUARE_NAMES[self.rand64])
            self.boardWidget.setText(chess.SQUARE_NAMES[self.rand64])
        
    def elapsed(self):
        return self.timer.elapsed()
        
class QGame(TabGame):
    # widget type
    # SHADOW = range(2)

    mouseMovePos = None
    offset_x = offset_y = 0
    thread = None
    total_score = 0

    def __init__(self, parent, chess_game=None, caption=None, choose_side=False):
        super().__init__(parent, caption)

        self.boardWidget.addMoveListener(self)
        if chess_game==None:
            chess_game = chess.pgn.Game()
            self.board_type = 1
            self.boardWidget.board_type = 1
        else:
            self.board_type = 2
            self.boardWidget.board_type = 2
            
        self.node = chess_game
        self.board = chess_game.board()
        self.last_move = None
        self.history = []
        navigation = QHBoxLayout()
        self.layout.addLayout(navigation)
        navigation.addStretch()
        self.start_button = board_button("start", "Start")
        self.previous_button = board_button("previous", "Previous move (←)")
        self.next_button = board_button("next", "Next move (→)")
        self.end_button = board_button("end", "End")
        self.flip_button = board_button("flip", "Flip board")
        self.flip_button.clicked.connect(self.boardWidget.flip)
        for button, target in (
            (self.start_button, lambda: 0),
            (self.previous_button, lambda: len(self.board.move_stack) - 1),
            (self.next_button, lambda: len(self.board.move_stack) + 1),
            (self.end_button, lambda: len(self.history)),
        ):
            button.clicked.connect(lambda checked, index=target: self.seek(index()))
            navigation.addWidget(button)
        navigation.addWidget(self.flip_button)
        navigation.addStretch()
        bind_move_keys(self, self.previous_button.click, self.next_button.click)
        self.update_navigation()

        self.timer = QTime()
        self.side_buttons = []
        if choose_side:
            self.can_move = False
            self.boardWidget.setBoard(self.board)
            for color in chess.COLORS:
                button = SideButton(self.boardWidget, color)
                button.clicked.connect(lambda checked, side=color: self.start_side(side))
                self.side_buttons.append(button)
        else:
            self.start_side(chess_game.headers['Result'] != '0-1')

    def update_navigation(self):
        index = len(self.board.move_stack)
        self.start_button.setEnabled(index > 0)
        self.previous_button.setEnabled(index > 0)
        self.next_button.setEnabled(index < len(self.history))
        self.end_button.setEnabled(index < len(self.history))

    def seek(self, index):
        # Keep the recorded game node and scoring at the live position.
        while len(self.board.move_stack) > index:
            self.board.pop()
        for move in self.history[len(self.board.move_stack):index]:
            self.board.push(move)
        self.can_move = self.board_type == 1 or (
            index == len(self.history) and bool(self.node.variations)
            and self.board.turn == self.player_color)
        self.boardWidget.setBoard(self.board, self.boardWidget.flipped)
        self.update_navigation()
        self.parent.game_state_changed(self)

    def start_side(self, color):
        for button in self.side_buttons:
            button.hide()
            button.deleteLater()
        self.side_buttons.clear()
        self.player_color = color
        self.boardWidget.setBoard(self.board, color == chess.BLACK)
        self.boardWidget.update()
        self.can_move = self.board.turn == color
        if not self.can_move:
            self.play_opponent_move()
        self.prompt_move()

    def play_opponent_move(self):
        game_move = self.get_next_game_move()
        if game_move:
            self.parent.add_message('Opponent move: ' + self.board.san(game_move))
            self.make_move(game_move, animate=True)

    def prompt_move(self):
        if self.board_type == 2 and not self.node.variations:
            self.can_move = False
            self.parent.add_message('End of recorded game.')
            return
        self.parent.add_message('**** Make move for ' + chess.COLOR_NAMES[self.board.turn])
        self.timer.start()

    # moves = game.main_line()
    # print(self.board.variation_san(moves))

    def elapsed(self):
        return self.timer.elapsed() if self.timer.isValid() else 0

    '''
    def paintEvent(self, e):
        painter = QPainter()
        painter.begin(self)
        # paint board
        painter.drawPixmap(0, self.label_caption.height(), self.width, self.height, self.board_map)
        # paint last move
        if self.last_move:
            x = self.cx * ((7 - chess.square_file(self.last_move.from_square)) if self.flip_board else chess.square_file(self.last_move.from_square))
            y = self.cy * (chess.square_rank(self.last_move.from_square) if self.flip_board else (7 - chess.square_rank(self.last_move.from_square))) + self.label_caption.height()
            painter.drawRect(QRectF(x, y, self.cx, self.cy))
            x = self.cx * ((7 - chess.square_file(self.last_move.to_square)) if self.flip_board else chess.square_file(self.last_move.to_square))
            y = self.cy * (chess.square_rank(self.last_move.to_square) if self.flip_board else (7 - chess.square_rank(self.last_move.to_square))) + self.label_caption.height()
            painter.drawRect(QRectF(x, y, self.cx, self.cy))
        try:
            # paint pieces
            self.paint_pieces(self.board, self.flip_board)
        except Exception as ex:
            print(ex)
        painter.end()
    '''
    def get_next_game_move(self):
        if len(self.node.variations)<1:
            return None
            
        next_node = self.node.variations[0]
        self.node = next_node
        return next_node.move

    def compare_user_move_with_game(self, move):
        game_move = self.get_next_game_move()
        if game_move is None:
            return
            
        move_text = self.board.san(move)
        self.parent.add_message('Your move: '+move_text+', Game move: '+self.board.san(game_move))
        is_book_move = self.parent.is_book_move(self.board, move)
        if is_book_move:
            opening_name = self.parent.get_opening_name(self.board)
            self.parent.add_message(move_text+' (Book move '+opening_name+')')
        if move!=game_move and not is_book_move:
            board_copy = self.board.copy()
            self.thread = Thread(target=self.compare_moves, args=(board_copy, move, game_move))
            self.thread.start()
        self.make_move(game_move, animate=move != game_move)

    def make_move(self, move, animate=False):
        if animate:
            self.boardWidget.animate_move(move)
        self.last_move = move
        self.board.push(move)
        index = len(self.board.move_stack) - 1
        if index == len(self.history) or self.history[index] != move:
            self.history[index:] = [move]
        self.update_navigation()
        self.boardWidget.update()
        self.can_move = self.board.turn == self.player_color if self.board_type == 2 else True

        self.parent.game_state_changed(self)

    def compare_moves(self, board, user_move, game_move):
        # evaluate move score
        evaluation = self.parent.evaluate_moves(board, [user_move, game_move])
        score_diff = evaluation[user_move] - evaluation[game_move]
        self.parent.add_message('Move score ('+board.san(user_move)+' vs '+board.san(game_move)+'): '+ str(score_diff))
        self.total_score += score_diff
        self.parent.add_message('Game score: '+ str(self.total_score))

    def evaluate(self, board, move):
        # evaluate move score
        evaluation = self.parent.evaluate_board(board)[0]
        self.parent.add_message('Position Evaluation ('+move+') '+str(evaluation))

    # process user move
    def userMoved(self, uci_move):
        if not self.can_move:
            return
        move = chess.Move.from_uci(uci_move)

        # is it a legal move?
        if move in self.board.legal_moves:
            if self.board_type == 2:
                self.compare_user_move_with_game(move)
                if not self.can_move:
                    self.play_opponent_move()
                self.prompt_move()
            else:
                self.make_move(move)
                
class CollectionPicker(QComboBox):
    def __init__(self, directory):
        super().__init__()
        self.directory = directory
        self.setAccessibleName("Games collection")
        self.setPlaceholderText("No PGN files in games")
        self.setStyleSheet("""
            QComboBox { background: #293547; border: 1px solid #405069;
                        border-radius: 6px; padding: 5px 10px; }
            QComboBox:hover, QComboBox:focus { border-color: #52bcaf; }
        """)

    def refresh(self, selected=None):
        paths = sorted((p for p in self.directory.glob('*') if p.suffix.lower() == '.pgn' and p.is_file()),
                       key=lambda p: (p.name.lower() != 'games.pgn', p.name.lower()))
        self.clear()
        for path in paths:
            self.addItem(path.name, path)
        if selected and selected not in paths:
            self.addItem(f"{selected.name} (external)" if selected.is_file() else f"{selected.name} (loaded)", selected)
            paths.append(selected)
        self.setCurrentIndex(paths.index(selected) if selected else (0 if paths else -1))
        self.setToolTip(str(self.currentData() or self.directory))

    def showPopup(self):
        self.refresh(self.currentData())
        super().showPopup()


class GamePreview(chess.pgn.HeadersBuilder):
    """Read just enough of the main line to identify the opening."""
    def end_headers(self):
        self.moves = []
        self.headers.setdefault('White', '?')
        self.headers.setdefault('Black', '?')
        self.headers.setdefault('Result', '*')
        if self.headers.get('Opening') == '?':
            del self.headers['Opening']
        if self.headers['Result'] != '*' and (self.headers.get('Opening') or 'FEN' in self.headers):
            return chess.pgn.SKIP

    def visit_result(self, result):
        if self.headers['Result'] == '*':
            self.headers['Result'] = result

    def begin_variation(self):
        return chess.pgn.SKIP

    def begin_parse_san(self, board, san):
        if len(self.moves) >= 32 or 'FEN' in self.headers:
            return chess.pgn.SKIP

    def visit_move(self, board, move):
        self.moves.append(move)

    def handle_error(self, error):
        # A broken move should still leave the game searchable by header.
        pass

    def result(self):
        return self.headers, tuple(self.moves)


def search_words(text):
    text = unicodedata.normalize('NFKD', text.casefold())
    text = ''.join(c for c in text if not unicodedata.combining(c))
    return re.findall(r'\w+', text.replace("'", "").replace("’", ""))


RESULT_PATTERNS = {
    '1-0': r'\b(?:1-0|white(?:\s+(?:wins?|won|victory))?)\b',
    '0-1': r'\b(?:0-1|black(?:\s+(?:wins?|won|victory))?)\b',
    '1/2-1/2': r'\b(?:1/2-1/2|½-½|draws?|drawn|ties?|tied)\b',
}


def game_query(text):
    text = text.casefold()
    results = set()
    for result, pattern in RESULT_PATTERNS.items():
        text, count = re.subn(pattern, ' ', text)
        if count:
            results.add(result)
    return results, search_words(text)


class GameListItem(QListWidgetItem):
    def __init__(self, pgn_offset, pgn_header, index='', moves=()):
        welo = pgn_header.get('WhiteElo', '')
        belo = pgn_header.get('BlackElo', '')
        super().__init__((str(index) + '. ' if index!='' else '') + '[' + pgn_header['Result'] + '] ' + pgn_header['White'] + ' ' + welo + ' vs ' + pgn_header['Black'] + ' ' + belo)
        self.offset = pgn_offset
        self.header = pgn_header
        self.index = index
        self.moves = moves

    def index_opening(self, book):
        opening = self.header.get('Opening', '')
        if not opening:
            for length in range(len(self.moves), 0, -1):
                opening = book.get(self.moves[:length], '')
                if opening:
                    break
        details = ' '.join([self.header.get('ECO', ''), opening,
                            self.header.get('Variation', ''), self.header.get('SubVariation', '')])
        self.setToolTip(details.strip())
        self.words = search_words(' '.join([self.header['White'], self.header['Black'], details]))
        self.outcome = self.header['Result'].replace('½', '1/2')

    def matches(self, results, terms):
        if results and self.outcome not in results:
            return False
        for term in terms:
            if not any(term in word for word in self.words):
                if len(term) < 4 or not get_close_matches(term, self.words, n=1, cutoff=0.8):
                    return False
        return True

class TacticsListItem(QListWidgetItem):
    def __init__(self, pgn_offset, pgn_header, index=''):
        super().__init__((str(index) + '. ' if index!='' else '') + '[' + pgn_header['Result'] + '] ' + pgn_header['White'] + ' vs ' + pgn_header['Black'])
        self.offset = pgn_offset
        self.header = pgn_header
        self.index = index

class CoordListItem(QListWidgetItem):
    # Caption, File/Rank/Position (0/1/2), White/Black/Both (0/1/2)
    def __init__(self, caption, gametype, color):
        super().__init__(caption)
        self.gametype = gametype
        self.color = color

# app dimension in pixels
DEFAULT_WIDTH  = 1200
DEFAULT_HEIGHT = 800
    
class App(QMainWindow):
    openings_ready = pyqtSignal()

    def __init__(self):
        super().__init__()
        
        self.settings = QSettings('Chess Coach', 'Chess Coach')
        self.openings = {}
        self.opening_names = {}
        self.openings_ready.connect(self.populate_openings)
        
        self.init_ui()

        self.add_message('initializing opening book...')
        self.book = chess.polyglot.open_reader(str(ASSET_DIR / "book.bin"))

        self.thread = Thread(target=self.init_openings)
        self.thread.start()

        self.add_message('initializing engine...')
        self.engine = chess.engine.SimpleEngine.popen_uci(str(ASSET_DIR / "stockfish.exe"))
        self.engine_busy = False

        self.add_message('Ready')

        self.timer = QTimer()
        self.timer.timeout.connect(self.tick)
        self.timer.start(200)

    def init_openings(self):
        opening_file = open(ASSET_DIR / "ecoe.pgn")
        game = chess.pgn.read_game(opening_file)
        while game is not None:
            chess_board = game.board()
            line = chess_board.variation_san(game.mainline_moves())
            black_player_name = game.headers['Black'].strip()
            name = (' (' + black_player_name + ')') if black_player_name != '?' else ''
            self.openings[line] = (game.headers['White'] + name, game.mainline_moves())
            game = chess.pgn.read_game(opening_file)
        opening_file.close()
        self.openings_ready.emit()

    def get_opening_name(self, board):
        san = board.root().variation_san(board.move_stack)
        if san in self.openings:
            return '- '+self.openings[san][0]
        return ''

    def is_book_move(self, board, move):
        return any(move==x.move for x in self.book.find_all(board))

    def init_ui(self):
        self.statusBar()
        self.statusBar().showMessage('Ready')

        mm = self.menuBar()
        fm = mm.addMenu('&File')

        act = QAction("New", self)
        act.triggered.connect(self.new_game)
        fm.addAction(act)

        act = QAction("Load Games Collection...", self)
        act.triggered.connect(self.shadow)
        fm.addAction(act)

        act = QAction("Analyze Position", self)
        act.triggered.connect(self.analyze)
        fm.addAction(act)
        
        tools = mm.addMenu('&Tools')
        for mode in ("Analyze", "Shadow"):
            menu = tools.addMenu(mode)
            menu.addAction("Open from Clipboard", lambda checked=False, m=mode: self.open_game(m))
            menu.addAction("Open from File...", lambda checked=False, m=mode: self.open_game(m, from_file=True))

        mnuSever = mm.addMenu('&Server')
        
        act = QAction("&Create Server...", self)
        act.triggered.connect(self.createServer)
        mnuSever.addAction(act)

        act = QAction("&Join Server...", self)
        act.triggered.connect(self.joinServer)
        mnuSever.addAction(act)

        self.opening_graph = OpeningGraph(self.settings.value('openings/boardSize', 420, type=int))
        self.opening_graph.practice.connect(self.practice_opening)
        self.opening_graph.analyze.clicked.connect(self.analyze_opening)

        self.tactics_list = QListWidget()
        self.tactics_list.itemDoubleClicked.connect(self.on_tactics_list_dbl_click)

        self.coord_learn = QListWidget()
        self.coord_learn.itemDoubleClicked.connect(self.on_coord_learn_dbl_click)

        # tabs
        self.tabs = QTabWidget()
        self.tabs.setTabsClosable(True)

        self.tabs.currentChanged.connect(self.tab_changed)
        self.tabs.tabCloseRequested.connect(self.close_tab)

        self.tabs.addTab(self.create_games_tab(ASSET_DIR / "games"), "Games")

        self.chess_com = ChessComTab(self.settings)
        self.chess_com.open_requested.connect(self.open_pgn)
        self.tabs.addTab(self.chess_com, "Chess.com")

        self.tabs.addTab(self.opening_graph, "Openings")
        self.library = Library(ASSET_DIR / 'repertoires.sqlite3')
        self.repertoires = Repertoires(self.library, self.training_book)
        self.training = Training(self.library, self.training_book)
        self.tabs.addTab(self.repertoires, 'Repertoires')
        self.tabs.addTab(self.training, 'Training')
        self.opening_graph.save_repertoire.clicked.connect(
            lambda: self.repertoires.add(self.opening_graph.board, self.opening_graph.flip.isChecked()))
        self.repertoires.train.connect(self.open_training)
        self.repertoires.notice.connect(lambda message: self.statusBar().showMessage(message, 4000))
        self.repertoires.changed.connect(self.training.reload)
        self.training.saved.connect(self.repertoires.reload)
        self.training.analyze.connect(self.analyze_board)
        
        self.tabs.addTab(self.tactics_list, "Tactics")
        self.populate_tactics_list_from_pgn(ASSET_DIR / 'tactics.pgn')

        self.tabs.addTab(self.coord_learn, "Coordinates")
        self.populate_coord_learn_list()

        bar = self.tabs.tabBar()
        for index in range(self.tabs.count()):
            for side in (bar.LeftSide, bar.RightSide):
                bar.setTabButton(index, side, None)

        main_widget = QWidget()
        main_layout = QHBoxLayout(main_widget)

        game_msg_widget = QWidget()
        game_msg_layout = QVBoxLayout(game_msg_widget)

        game_msg_layout.addWidget(self.tabs, 4)
        self.log_heading = QLabel("Activity")
        self.log_heading.setProperty("heading", True)
        game_msg_layout.addWidget(self.log_heading)
        self.msg_list = QListWidget()
        self.msg_list.setObjectName("messages")
        game_msg_layout.addWidget(self.msg_list, 1)

        main_layout.addWidget(game_msg_widget, 2)

        moves_check_widget = QWidget()
        self.moves_check_widget = moves_check_widget
        moves_check_layout = QVBoxLayout(moves_check_widget)

        self.moves_list = QLabel()
        self.moves_list.setObjectName("moves")
        self.moves_list.setTextFormat(Qt.RichText)
        self.moves_list.hide()
        self.moves_list.setWordWrap(True)
        moves_check_layout.addWidget(self.moves_list)

        self.engine_lines = EngineLines()
        self.engine_lines.hide()
        self.opening_graph.position_changed.connect(self.update_engine_position)
        self.repertoires.graph.position_changed.connect(self.update_engine_position)
        self.training.position_changed.connect(self.update_engine_position)
        self.engine_lines.add_move.connect(self.opening_graph.add_move)
        moves_check_layout.addWidget(self.engine_lines, 2)

        heading = self.check_heading = QLabel("Position checklist")
        heading.setProperty("heading", True)
        moves_check_layout.addWidget(heading)
        self.check_list = QListWidget()
        self.check_list.setObjectName("checklist")
        self.check_list.setWordWrap(True)
        self.check_list.setTextElideMode(Qt.ElideNone)
        self.populate_check_list()
        moves_check_layout.addWidget(self.check_list, 2)

        main_layout.addWidget(moves_check_widget, 1)

        self.setCentralWidget(main_widget)

        geometry = self.settings.value('window/geometry')
        if not isinstance(geometry, QByteArray) or not self.restoreGeometry(geometry):
            self.resize(DEFAULT_WIDTH, DEFAULT_HEIGHT)
        self.setWindowTitle('Chess Coach')
        self.show()

    def tab_changed(self, index):
        tab = self.tabs.currentWidget()
        if hasattr(self, 'moves_check_widget'):
            reviewing = isinstance(tab, (AnalysisTab, Repertoires, Training))
            if tab is self.training:
                self.engine_lines.analyze.setChecked(False)
            elif tab is self.repertoires and tab.rep:
                tab.load(tuple(tab.graph.board.move_stack))
            show_engine = self.update_engine_position()
            self.check_heading.setVisible(not show_engine)
            self.check_list.setVisible(not show_engine)
            self.engine_lines.setVisible(show_engine)
            self.log_heading.setVisible(not reviewing)
            self.msg_list.setVisible(not reviewing)
            self.moves_list.hide()
            self.statusBar().clearMessage()
        if isinstance(tab, QGame):
            self.show_game_moves(tab)

    def close_tab(self, index):
        tab = self.tabs.widget(index)
        if isinstance(tab, AnalysisTab):
            tab.shutdown()
            self.tabs.removeTab(index)
            tab.deleteLater()
        elif isinstance(tab, TabEmpty):
            tab.closing()
            self.tabs.removeTab(index)

    def update_engine_position(self):
        tab = self.tabs.currentWidget()
        if tab is self.opening_graph:
            board = tab.board
        elif tab is self.repertoires:
            board = tab.graph.board
        elif tab is self.training:
            board = tab.view.board
        elif isinstance(tab, TabGame):
            board = tab.boardWidget.board
        elif isinstance(tab, AnalysisTab):
            board = tab.board.board
        else:
            return False
        self.engine_lines.set_position(board, self.opening_graph.continuations(board))
        return True

    def game_state_changed(self, qgame):
        if qgame is not self.tabs.currentWidget():
            return
        self.update_engine_position()
        self.show_game_moves(qgame)

    def show_game_moves(self, qgame):
        board = qgame.board.root()
        current = len(qgame.board.move_stack)
        moves = []
        for ply, move in enumerate(qgame.history, start=1):
            prefix = ""
            if board.turn == chess.WHITE:
                prefix = f"{board.fullmove_number}.&nbsp;"
            elif ply == 1:
                prefix = f"{board.fullmove_number}...&nbsp;"
            san = board.san_and_push(move)
            if ply == current:
                san = f'<b style="background-color: #61decb; color: #10151e">&nbsp;{san}&nbsp;</b>'
            token = prefix + san
            if ply > current:
                token = f'<span style="color: #8997ac">{token}</span>'
            moves.append(token)
        self.moves_list.setText(" ".join(moves))
        self.moves_list.setVisible(bool(moves))

    def analyze(self):
        tab = self.tabs.currentWidget()
        if isinstance(tab, QGame):
            board_copy = tab.board.copy()
            self.thread = Thread(target=self.analyze_board, args=(board_copy,))
            self.thread.start()

    def analyze_board(self, board):
        self.eval_msg = QListWidgetItem('Analyzing Position...')
        self.add_message(self.eval_msg)
        msg = self.evaluate_board(board)
        self.eval_msg = QListWidgetItem('... ('+str(msg[0])+') '+board.variation_san(msg[1]))
        self.add_message(self.eval_msg)

    def tick(self):
        tab = self.tabs.currentWidget()
        try:
            elapsed = tab.elapsed() / 1000
            seconds = int(elapsed)
            minutes = seconds/60.0
            seconds = seconds % 60
            hours = minutes/60.0
            minutes = minutes%60
            msg = "%02d:%02d:%02d" % (hours, minutes, seconds)
            self.statusBar().showMessage(msg)
        except Exception as ex:
            pass

    def populate_check_list(self):
        with open(ASSET_DIR / 'check_list.txt') as file:
            for line in file:
                text = line.rstrip().expandtabs(3)
                if text.startswith('----'):
                    section = QListWidgetItem(text.strip('- '))
                    section.setForeground(self.palette().link())
                    self.check_list.addItem(section)
                else:
                    self.check_list.addItem(text)

    def piece_location(self, piece):
        x = int((piece.pos().x() - self.mx) / self.cx)
        y = int((piece.pos().y() - self.my) / self.cy)
        return chess.FILE_NAMES[x], chess.RANK_NAMES[7 - y]

    def new_game(self):
        try:
            self.tabs.addTab(QGame(self), 'Game')
            self.tabs.setCurrentIndex(self.tabs.count()-1)
            self.add_message('New Game')
        except Exception as ex:
            print(ex)
            
    def create_games_tab(self, directory):
        games_tab = QWidget()
        games_layout = QVBoxLayout(games_tab)
        games_layout.setContentsMargins(0, 0, 0, 0)
        collection_row = QHBoxLayout()
        collection_row.addWidget(QLabel("Collection"))
        self.collection = CollectionPicker(directory)
        self.collection.activated.connect(lambda _: self.populate_game_list_from_pgn(self.collection.currentData()))
        collection_row.addWidget(self.collection, 1)
        self.game_count = QLabel()
        collection_row.addWidget(self.game_count)
        games_layout.addLayout(collection_row)
        self.collection_timer = QTimer(self)
        self.collection_timer.timeout.connect(self.load_game_batch)
        self.game_search = QLineEdit()
        self.game_search.setPlaceholderText("Search player, opening, white win, black win or tie")
        self.game_search.setClearButtonEnabled(True)
        self.game_search.textChanged.connect(self.filter_games)
        search_row = QHBoxLayout()
        search_row.addWidget(self.game_search, 1)
        self.random_shadow = QPushButton("Random Shadow")
        self.random_shadow.setToolTip("Shadow a random game from the current search results")
        self.random_shadow.setEnabled(False)
        self.random_shadow.clicked.connect(self.shadow_random_game)
        search_row.addWidget(self.random_shadow)
        games_layout.addLayout(search_row)
        self.games_list = QListWidget()
        self.matching_rows = []
        self.games_list.setUniformItemSizes(True)
        games_layout.addWidget(self.games_list)
        self.games_list.itemDoubleClicked.connect(self.on_list_dbl_click)
        self.restore_collection()
        return games_tab

    def restore_collection(self):
        saved = self.settings.value("games/collection", "games.pgn", type=str)
        path = self.collection.directory / saved
        if not path.is_file():
            self.collection.refresh()
            path = self.collection.currentData()
        if path:
            self.populate_game_list_from_pgn(path)

    def shadow(self):
        filename, _ = QFileDialog.getOpenFileName(self, 'Load Games Collection', str(self.collection.directory), 'PGN (*.pgn)')
        if filename:
            self.populate_game_list_from_pgn(Path(filename))

    def populate_openings(self):
        self.opening_names = {tuple(moves): name for name, moves in self.openings.values()}
        for row in range(self.games_list.count()):
            self.games_list.item(row).index_opening(self.opening_names)
        self.filter_games()
        self.opening_graph.set_book(self.opening_names)

    def filter_games(self):
        results, terms = game_query(self.game_search.text())
        self.matching_rows.clear()
        for row in range(self.games_list.count()):
            item = self.games_list.item(row)
            matches = item.matches(results, terms)
            item.setHidden(not matches)
            if matches:
                self.matching_rows.append(row)
        self.update_game_count()

    def update_game_count(self):
        total = self.games_list.count()
        loading = self.collection_timer.isActive()
        label = f"{total:,} {'game' if total == 1 else 'games'}"
        if self.game_search.text().strip():
            label = f"{len(self.matching_rows):,} of {label}"
        self.game_count.setText(label + ("…" if loading else ""))
        self.random_shadow.setEnabled(not loading and bool(self.matching_rows))

    def shadow_random_game(self):
        if self.matching_rows:
            self.games_list.setCurrentRow(random.choice(self.matching_rows))
            self.on_list_dbl_click(self.games_list.currentItem())

    def populate_game_list_from_pgn(self, file_name):
        try:
            self.pgn_file = io.StringIO(read_pgn_file(file_name))
        except OSError as error:
            self.collection.refresh(getattr(self, 'collection_path', None))
            QMessageBox.warning(self, "Load Games Collection", str(error))
            return
        self.collection_path = file_name
        self.collection.refresh(file_name)
        saved = file_name.name if file_name.parent == self.collection.directory else str(file_name)
        self.settings.setValue("games/collection", saved)
        self.games_list.clear()
        self.matching_rows.clear()
        self.game_search.clear()
        self.collection_timer.start(1)
        self.random_shadow.setEnabled(False)
        self.load_game_batch()

    def load_game_batch(self):
        # Yield between batches so filtering and switching work during large imports.
        deadline = monotonic() + 0.02
        query = game_query(self.game_search.text())
        while monotonic() < deadline:
            offset = self.pgn_file.tell()
            preview = chess.pgn.read_game(self.pgn_file, Visitor=GamePreview)
            if preview is None:
                self.collection_timer.stop()
                break
            
            header, moves = preview
            game = GameListItem(offset, header, self.games_list.count() + 1, moves)
            game.index_opening(self.opening_names)
            self.games_list.addItem(game)
            if game.matches(*query):
                self.matching_rows.append(self.games_list.count() - 1)
            else:
                game.setHidden(True)
        self.update_game_count()

    def populate_tactics_list_from_pgn(self, file_name):
        self.tactics_file = open(file_name)
        self.tactics_list.clear()
        index = 1
        while True:
            offset = self.tactics_file.tell()
            header = chess.pgn.read_headers(self.tactics_file)
            if header is None:
                break
            
            game = TacticsListItem(offset, header, index)
            self.tactics_list.addItem(game)
            index += 1
            
        self.update()

    def populate_coord_learn_list(self):
        self.coord_learn.addItem(CoordListItem('Rank (white)', 0, 0))
        self.coord_learn.addItem(CoordListItem('File (white)', 1, 0))
        self.coord_learn.addItem(CoordListItem('Position (white)', 2, 0))
        self.coord_learn.addItem(CoordListItem('Rank (black)', 0, 1))
        self.coord_learn.addItem(CoordListItem('File (black)', 1, 1))
        self.coord_learn.addItem(CoordListItem('Position (black)', 2, 1))
        self.coord_learn.addItem(CoordListItem('Random (both)', 2, 2))
        self.update()
        
    # Game list Double Clicked
    def on_list_dbl_click(self, selected_item):
        resume = self.pgn_file.tell()
        try:
            self.pgn_file.seek(selected_item.offset)
            selected_game = chess.pgn.read_game(self.pgn_file)
        finally:
            self.pgn_file.seek(resume)
        
        self.open_shadow(selected_game, selected_item.text())

    def open_game(self, mode, from_file=False):
        try:
            if from_file:
                path, _ = QFileDialog.getOpenFileName(self, mode + " game", "", "PGN files (*.pgn)")
                if not path:
                    return
                text = read_pgn_file(path)
            else:
                text = QApplication.clipboard().text()
        except OSError as exc:
            QMessageBox.warning(self, mode, str(exc))
            return
        self.open_pgn(mode, text)

    def open_pgn(self, mode, text, player=""):
        try:
            game = parse_game(text)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, mode, str(exc))
            return

        caption = f"{game.headers['White']} vs {game.headers['Black']}"
        flipped = bool(player) and game.headers["Black"].casefold() == player.casefold()
        if mode == "Shadow":
            self.open_shadow(game, caption, flipped)
        else:
            tab = AnalysisTab(self.opening_graph, self.is_book_move)
            tab.board.flipped = flipped
            tab.editor.setPlainText(text)
            self.show_game_tab(tab, "Analyze", caption)
            tab.start_review(game)

    def open_shadow(self, game, caption, flipped=False):
        tab = QGame(self, game, caption, choose_side=True)
        if flipped:
            tab.boardWidget.flip()
        self.engine_lines.analyze.setChecked(False)
        self.show_game_tab(tab, "Shadow", caption)
        self.add_message('Shadowing game: ' + caption)

    def show_game_tab(self, tab, mode, caption):
        if isinstance(tab, AnalysisTab):
            tab.position_changed.connect(self.update_engine_position)
            def allow_save():
                board = tab.board.board
                tab.save_repertoire.setEnabled(bool(board.move_stack) and board.root() == chess.Board())
            tab.position_changed.connect(allow_save)
            allow_save()
            tab.save_repertoire.clicked.connect(
                lambda: self.repertoires.add(tab.board.board, tab.board.flipped))
        index = self.tabs.addTab(tab, mode)
        self.tabs.setTabToolTip(index, caption)
        self.tabs.setCurrentIndex(index)

    # Tactics list Double Clicked
    def on_tactics_list_dbl_click(self, selected_item):
        self.tactics_file.seek(selected_item.offset)
        selected_game = chess.pgn.read_game(self.tactics_file)
        
        tab_caption = selected_item.text()[:7]+'...'
        self.engine_lines.analyze.setChecked(False)
        self.tabs.addTab(QGame(self, selected_game, selected_item.text()), tab_caption)
        # open the latest tab
        self.tabs.setCurrentIndex(self.tabs.count()-1)
        self.add_message('Tactics: '+selected_item.text())

    def analyze_opening(self):
        opening = self.opening_graph
        self.analyze_board(opening.board, opening.flip.isChecked(), opening.title.text())

    def training_book(self, board):
        moves = set(self.opening_graph.continuations(board) or {})
        moves.update(entry.move for entry in self.book.find_all(board))
        return moves

    def open_training(self, rep):
        self.training.reload(rep)
        self.tabs.setCurrentWidget(self.training)

    def analyze_board(self, board, flipped, title='Training position'):
        game = chess.pgn.Game.from_board(board)
        game.headers["Opening"] = title
        tab = AnalysisTab(self.opening_graph, self.is_book_move)
        tab.board.flipped = flipped
        tab.editor.setPlainText(str(game))
        tab.start_review(game, start_at_end=True)
        self.show_game_tab(tab, "Analyze", title)
        self.engine_lines.analyze.setChecked(True)

    def practice_opening(self, moves, name):
        game = chess.pgn.Game()
        game.add_line(moves)
        caption = f"{name} ({game.board().variation_san(moves)})"
        tab = QGame(self, game, caption, choose_side=True)
        tab.label_caption.setWordWrap(True)
        self.show_game_tab(tab, "Opening", caption)
        self.add_message('Opening: ' + caption)

    def on_coord_learn_dbl_click(self, selected_item):
        tab_caption = selected_item.text()
        self.tabs.addTab(CoordLearn(self, selected_item.text(), selected_item.gametype, selected_item.color), tab_caption)
        self.tabs.setCurrentIndex(self.tabs.count()-1)
        self.add_message('Learn: '+selected_item.text())
        
    def add_message(self, msg):
        #self.msg_list.addItem(msg)
        self.msg_list.insertItem(0, msg)

    def evaluate_board(self, board, time=1):
        # evaluate move score
        while self.engine_busy:
            pass
        self.engine_busy = True
        info = self.engine.analyse(board, chess.engine.Limit(time=time))
        self.engine_busy = False
        return info['score'].relative.score(mate_score=100000), info['pv']

    def evaluate_moves(self, board, moves_list):
        # evaluate move score
        while self.engine_busy:
            pass
            
        moves_score = {}
        self.engine_busy = True
        
        info = self.engine.analyse(board, chess.engine.Limit(time=1), multipv=len(moves_list), root_moves=moves_list)
        for i in range(len(info)):
            moves_score[info[i]['pv'][0]] = info[i]['score'].relative.score(mate_score=100000)
            
        self.engine_busy = False
        return moves_score

    def closeEvent(self, e):
        self.collection_timer.stop()
        self.settings.setValue('window/geometry', self.saveGeometry())
        self.settings.setValue('openings/boardSize', self.opening_graph.board_size)
        print('... quitting!')
        for index in range(self.tabs.count()):
            tab = self.tabs.widget(index)
            if isinstance(tab, AnalysisTab):
                tab.shutdown()
        self.engine_lines.shutdown()
        self.training.timer.stop()
        self.library.db.close()
        self.book.close()
        self.engine.quit()

    def createServer(self):
        ip_port, do = QInputDialog.getText(self, 'Create Server', 'IP:Port', QLineEdit.Normal, 'localhost:5555')
        if do:
            ip, port = ip_port.split(':')
            
            print('Creating server', ip_port)
            server = Server(ip, int(port))
            res = server.connect()
            print(res[1])
            if res[0]:
                start_new_thread(self.threaded_server, (server,))
            
                defuser = 'User'+str(random.randint(1000, 9999))
                username, do = QInputDialog.getText(self, 'Join Server as', 'Username', QLineEdit.Normal, defuser)
                if do:
                    print('Connecting as', username)
                    tab_caption = 'Server @'+ip_port
                    tab = TabServer(self, tab_caption)
                    tab.server = server
                    tab.client = Client(ip, int(port), username, tab)
                    self.tabs.addTab(tab, tab_caption)
                    self.tabs.setCurrentIndex(self.tabs.count()-1)
        
    def threaded_server(self, server):
        server.listen()
        
    def joinServer(self):
        ip_port, do = QInputDialog.getText(self, 'Join Server', 'IP:Port', QLineEdit.Normal, 'localhost:5555')
        if do:
            ip, port = ip_port.split(':')
        
            defuser = 'User'+str(random.randint(1000, 9999))
            username, do = QInputDialog.getText(self, 'Join Server as', 'Username', QLineEdit.Normal, defuser)
            if do:
                print('Connecting as', username)
                tab_caption = 'Joined @'+ip_port
                tab = TabServer(self, tab_caption)
                tab.client = Client(ip, int(port), username, tab)
                if tab.client.connected:
                    self.tabs.addTab(tab, tab_caption)
                    self.tabs.setCurrentIndex(self.tabs.count()-1)
                else:
                    print('Connection Failed!')
                    
if __name__ == '__main__':
    app = QApplication(sys.argv)
    apply_dark_theme(app)
    window = App()
    sys.exit(app.exec_())

