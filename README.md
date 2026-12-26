# Chess Coach

Run `python src/main.py` from the project root with the dependencies in `requirements.txt` installed.

## Features

- **Chess.com** — Enter a public username and press **Enter** or **Fetch games**. The app remembers the last successful username and saves each month you open in `chess-com-cache.sqlite3`. Opening the tab shows the last player’s saved games while checking for new months and updates to the current month’s JSON and PGN feeds in the background. Unchanged feeds reuse saved data. Once checked after month-end, older months load locally. Completed standard games appear newest first, with each player’s rating before their name. Choose another month to browse older games. Double-click a game to analyze it or select **Shadow** to play along.
- **New game** — Choose **File → New** to play both sides on a fresh board.
- **Games** — Choose a PGN from the **Collection** dropdown. It lists files in the `games/` folder each time you open it. Chess Coach remembers your last collection and falls back to `games/games.pgn` if the file is missing. Search by player, opening, ECO code, or result (`white win`, `black win`, `tie`). Combine terms such as `Carlsen white win`. Search tolerates minor spelling mistakes. Hover over a game to see its opening and double-click to open a Shadow tab. Once the collection finishes loading, select **Random Shadow** beside search to play a random matching game. Clear the search to draw from the entire collection. Use **File → Load Games Collection** to replace the list with your own PGN collection.
- **Shadow** — Choose **Tools → Shadow → Open from Clipboard** or **Open from File** for a single PGN game. In each Shadow tab, choose **Play as White** or **Play as Black** before the first move. The app plays the other side.
- **Openings** — Drag a piece on the board or click a move on the right to explore the same opening branches. If a legal move is missing, you can confirm to save it and continue. Drag the top-right handle to resize it. Each branch shows how many lines follow that move. Use **Back** to try another reply or **Start** to return to the initial position. Select **Analyze** to open the current position in a new Analyze tab with Stockfish running. The tab keeps the move history and board orientation. Select **Practice line**, then choose **Play as White** or **Play as Black**. The app plays the other side.
- **Engine lines** — On any board, check **Analyze position** to run Stockfish continuously. Choose how many candidate moves to compare (default 3). Each line shows the full continuation, search depth, and evaluation from White’s perspective. Analysis follows the active board, including moves selected in PGN review, and pauses on tabs without a board. For games starting from the standard position, **+ Add** saves the moves so far and the suggested next move to Openings without playing it.
- **Edit openings** — Click **+ Add** beside an engine line to save just its first move at the current position. Existing moves show **In openings**. To delete a branch, navigate to its first move and choose **Remove line…**. Confirm to remove that move and every continuation below it. Edits are saved in `opening-edits.json` alongside the original, unchanged `ecoe.pgn`.
- **Tactics** — Work through tactical positions and compare your moves with the recorded solutions.
- **Coordinates** — Find ranks, files, and squares from either side of the board or try random orientations.
- **Move scoring** — See how Stockfish rates your non-book alternatives against the recorded moves and track your running score.
- **Thinking checklist** — Review checks, captures, threats, and king safety before making a move.
- **Position analysis** — Choose **File → Analyze Position** in a game tab to see Stockfish’s evaluation and suggested continuation.
- **Game analysis** — Choose **Tools → Analyze → Open from Clipboard** or **Open from File** to start reviewing a single PGN game. Each game opens in its own closable Analyze tab. You can also paste or drop a replacement PGN into an existing tab and select **Analyze game**.
- **Evaluation graph** — Drag across the graph or select a move in the table to see the position and Stockfish’s suggested line. The **Moment** column marks book moves and shows opening names when available. Chess.com games open with the searched player at the bottom. Evaluations remain White-relative.
- **Explore variations** — After analysis, drag pieces to try moves for either side. Use **Previous** and **Next** to undo and replay variation moves. Choose **Return to game** or select a recorded move to leave the variation. The original PGN and scores stay unchanged.
- **Board controls** — Ranks appear on the left and files along the bottom. Use the circular arrows to flip the board. Hover over a navigation icon to see its action. Use **←** and **→** to step through moves in games, training, reviews, and Openings. In games and training, **Start** and **End** jump to the first and latest positions. Playing a different move in a free game replaces the later moves. In training, return to **End** to resume play.
- **Server** — Create or join a server to see the list of connected users.

## Opening repertoires

1. Explore a line in **Openings** or play a variation in **Analyze**. Choose **+ Add to repertoire** to save all moves up to the board position. Select an existing repertoire or create one with a name, side and optional description. Lines must start from the standard initial position.
2. In **Repertoires**, drag to add moves or click a branch to explore it. **Remove line** removes the selected move and its continuations from this repertoire. On the opponent's turn, **Gaps** lists book moves with no prepared answer. Choose one and drag your reply.
3. Select **Train** or open **Training**, choose a repertoire and press **Start training**. Any saved answer for the position counts, even if you reached it by a different move order. Use the navigation arrows to review the current exercise and **End** to resume.

### Training modes

| Mode | What you practice |
| --- | --- |
| Random lines | Start from the initial board. The computer chooses randomly at each opponent branch with a prepared reply. |
| Random positions | Play one move from a randomly selected position. |
| Weakest moves | Practice individual positions with extra weight on frequent misses. |
| Spaced repetition | Practice new and due positions. A miss is due again in 10 minutes. Correct answers double the interval from 1 day up to 30 days. |
| Complete repertoire | Work through shuffled lines. If you choose another saved answer, the trainer can resume beyond that choice to cover the remaining continuation. |
| Survival | Play lines until the first miss, hint, reveal or skip. |

**Random lines** and **Survival** offer three choices for opponent moves. **Repertoire only** uses saved responses. **Entire opening book** draws from Openings and the Polyglot book, falling back to prepared moves when the book runs out. **Mixed** gives outside book moves a 10% chance when available. At an unprepared position, analyze, skip or choose **Add response** and play the move to save. These gaps cost no points.

Only the first attempt counts. **Hint** highlights a piece and **Reveal** lists the saved answers. Using either or skipping counts as a miss. **Retry** clears the hint and lets you try again without changing the score. **Statistics** shows accuracy and review dates by position. Branch labels show green at 85% or above, yellow at 60–84%, red below 60% and gray for new positions.

Repertoires and progress live in `repertoires.sqlite3` in the project root, separate from the shared opening book. **Import PGN** merges games and side variations into the selected repertoire. **Export PGN** saves its move tree as a single game with variations. Back up the database with Chess Coach closed to keep training history too.

## Shadow mode

![Chess Coach in Shadow mode with White to move after 17...Nf4 in Caruana vs. Solomon, alongside the move history and position checklist](images/shadow.png)
