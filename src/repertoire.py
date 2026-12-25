"""Personal opening lines, position-based practice and review scheduling."""
from collections import defaultdict
import io
import random
import sqlite3
import time

import chess
import chess.pgn


def key(board):
    # Keep castling and legal en passant rights, ignore move counters.
    return board.fen().rsplit(" ", 2)[0]


def leaves(lines):
    """Collapse duplicates and prefixes while preserving separate move orders."""
    ordered = sorted(set(lines), key=lambda line: tuple(m.uci() for m in line))
    return {line for i, line in enumerate(ordered) if line and
            (i + 1 == len(ordered) or ordered[i + 1][:len(line)] != line)}


def parse_lines(text):
    stream = io.StringIO(text)
    lines = set()
    while (game := chess.pgn.read_game(stream)) is not None:
        if (game.errors or not game.variations or type(game.board()) is not chess.Board
                or game.board().chess960 or game.board() != chess.Board()):
            raise ValueError("Use legal standard games from the initial position.")
        stack = [(game, ())]
        while stack:
            node, path = stack.pop()
            if not node.variations:
                lines.add(path)
            for child in node.variations:
                if not child.move:
                    raise ValueError("Null moves cannot be trained.")
                stack.append((child, path + (child.move,)))
    if not lines:
        raise ValueError("No games found.")
    return leaves(lines)


def export_lines(lines, name, white):
    game = chess.pgn.Game()
    game.headers["Event"] = name
    game.headers["White" if white else "Black"] = name
    for line in sorted(lines, key=lambda path: tuple(m.uci() for m in path)):
        node = game
        for move in line:
            node = node[move] if node.has_variation(move) else node.add_variation(move)
    return str(game) + "\n"


class Library:
    def __init__(self, path):
        self.db = sqlite3.connect(path)
        self.db.executescript("""
            PRAGMA foreign_keys = ON;
            CREATE TABLE IF NOT EXISTS repertoire(
                id INTEGER PRIMARY KEY, name TEXT UNIQUE COLLATE NOCASE,
                white INTEGER, description TEXT);
            CREATE TABLE IF NOT EXISTS line(
                rep INTEGER REFERENCES repertoire ON DELETE CASCADE,
                moves TEXT, PRIMARY KEY(rep, moves));
            CREATE TABLE IF NOT EXISTS review(
                rep INTEGER REFERENCES repertoire ON DELETE CASCADE,
                position TEXT, attempts INTEGER, correct INTEGER,
                last INTEGER, due INTEGER, streak INTEGER, PRIMARY KEY(rep, position));
        """)

    def entries(self):
        return self.db.execute("SELECT * FROM repertoire ORDER BY name COLLATE NOCASE").fetchall()

    def edit(self, rep, name, white, description):
        if not name.strip() or '"' in name:
            raise ValueError('Enter a name without double quotes.')
        with self.db:
            if rep is None:
                return self.db.execute("INSERT INTO repertoire VALUES(NULL,?,?,?)",
                                       (name.strip(), white, description)).lastrowid
            self.db.execute("UPDATE repertoire SET name=?, description=? WHERE id=?",
                            (name.strip(), description, rep))
            return rep

    def delete(self, rep):
        with self.db:
            self.db.execute("DELETE FROM repertoire WHERE id=?", (rep,))

    def lines(self, rep):
        return {tuple(map(chess.Move.from_uci, moves.split())) for moves, in
                self.db.execute("SELECT moves FROM line WHERE rep=?", (rep,))}

    def save(self, rep, lines):
        lines = leaves(lines)
        with self.db:
            self.db.execute("DELETE FROM line WHERE rep=?", (rep,))
            self.db.executemany("INSERT INTO line VALUES(?,?)",
                                ((rep, ' '.join(m.uci() for m in line)) for line in lines))
        return lines

    def stats(self, rep):
        return {pos: values for pos, *values in self.db.execute(
            "SELECT position, attempts, correct, last, due, streak FROM review WHERE rep=?", (rep,))}

    def record(self, rep, position, correct):
        now = int(time.time())
        with self.db:
            row = self.db.execute("SELECT attempts, correct, streak FROM review "
                                  "WHERE rep=? AND position=?", (rep, position)).fetchone()
            attempts, hits, streak = row or (0, 0, 0)
            streak = streak + 1 if correct else 0
            delay = min(30, 2 ** min(5, streak - 1)) * 86400 if correct else 600
            self.db.execute("INSERT OR REPLACE INTO review VALUES(?,?,?,?,?,?,?)",
                            (rep, position, attempts + 1, hits + correct, now, now + delay, streak))


class Deck:
    def __init__(self, lines, white):
        self.white = white
        self.moves = defaultdict(set)
        self.questions = {}
        self.paths = set()
        for line in lines:
            board = chess.Board()
            end = 0
            for i, move in enumerate(line):
                pos = key(board)
                self.moves[pos].add(move)
                if board.turn == white:
                    self.questions.setdefault(pos, line[:i])
                    end = i + 1
                board.push(move)
            if end:
                self.paths.add(line[:end])

    def question(self, mode, stats, previous=None):
        pool = list(self.questions)
        if mode == "Spaced repetition":
            pool = [p for p in pool if p not in stats or stats[p][3] <= time.time()]
        if len(pool) > 1 and previous in pool:
            pool.remove(previous)
        if not pool:
            return None
        if mode == "Weakest moves":
            # Smoothing keeps untested positions in rotation.
            weights = []
            for pos in pool:
                attempts, hits = stats.get(pos, (0, 0))[:2]
                weights.append(((attempts - hits + 1) / (attempts + 2)) ** 2)
            return random.choices(pool, weights)[0]
        return random.choice(pool)

    def opponent(self, board, source, book, target=None):
        if target is not None:
            return target[len(board.move_stack)] if len(board.move_stack) < len(target) else None
        saved = self.moves.get(key(board), set())
        prepared = []
        for move in saved:
            board.push(move)
            if key(board) in self.questions:
                prepared.append(move)
            board.pop()
        if source == "Entire opening book" and book:
            return random.choice(list(book))
        if source.startswith("Mixed") and book - saved and random.random() < .1:
            return random.choice(list(book - saved))
        return random.choice(prepared) if prepared else None
